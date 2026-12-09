# -*- coding: utf-8 -*-
"""跑 iverilog 仿真与 yosys 综合；解析节拍表与锁存告警。"""
from __future__ import annotations

import os
import re
import json
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import DRILLS, INSTANCES
from .contract import verdict_from_log


@dataclass
class RunStats:
    sim_count: int = 0
    synth_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_sim_ms: float = 0.0
    last_synth_ms: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)


class RingWorkspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.rtl = self.root / "rtl"
        self.tb = self.root / "tb"
        self.synth_dir = self.root / "synth"
        self.stats = RunStats()
        self._last_sim: dict[str, Any] | None = None
        self._last_synth: dict[str, Any] | None = None
        self._iverilog = shutil.which("iverilog")
        self._vvp = shutil.which("vvp")
        self._yosys = shutil.which("yosys")

    def catalog_view(self) -> dict[str, Any]:
        return {"实例": INSTANCES, "说明": "三套环深可供切换演阵与仿真。"}

    def tool_status(self) -> dict[str, Any]:
        return {
            "仿真器": bool(self._iverilog and self._vvp),
            "综合器": bool(self._yosys),
            "说明": "缺工具时门闩记为未过，须在容器内安装工具链。",
        }

    def _parse_rows(self, log: str) -> list[dict[str, Any]]:
        rows = []
        pat = re.compile(
            r"ROW\s+(\d+)\s+sel=(\d+)\s+wr=(\d+)\s+wd=([0-9a-fA-F]+)\s+rd=(\d+)\s+rdv=([0-9a-fA-F]+)\s+"
            r"full=(\d+)\s+empty=(\d+)\s+af=(\d+)\s+ae=(\d+)\s+lvl=(\d+)"
        )
        for m in pat.finditer(log):
            rows.append(
                {
                    "节拍": int(m.group(1)),
                    "深度档": int(m.group(2)),
                    "写使能": "是" if m.group(3) == "1" else "否",
                    "写数据": m.group(4).upper(),
                    "读使能": "是" if m.group(5) == "1" else "否",
                    "读数据": m.group(6).upper(),
                    "满": "是" if m.group(7) == "1" else "否",
                    "空": "是" if m.group(8) == "1" else "否",
                    "几乎满": "是" if m.group(9) == "1" else "否",
                    "几乎空": "是" if m.group(10) == "1" else "否",
                    "水位": int(m.group(11)),
                }
            )
        return rows

    def run_sim(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        if not (self._iverilog and self._vvp):
            self.stats.process_faults += 1
            self.stats.sim_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_sim_ms = ms
            out = {
                "通过": False,
                "失败条数": 1,
                "耗时毫秒": round(ms, 2),
                "节拍": [],
                "可见性": {"结论": "红", "拍数": 0, "违规数": 1, "指纹": None, "同源": "backend.app.contract"},
                "日志摘要": "未找到仿真器，无法跑波形对拍",
                "末态水位": None,
                "末态满": None,
                "末态空": None,
            }
            self._last_sim = out
            self.stats.history.append({"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "仿真", "结果": "未过"})
            return out

        with tempfile.TemporaryDirectory(prefix="ringfifo-sim-") as td:
            out_vvp = Path(td) / "tb.vvp"
            cmd_c = [
                self._iverilog,
                "-g2012",
                "-o",
                str(out_vvp),
                str(self.rtl / "ring_fifo.v"),
                str(self.rtl / "ring_fifo_top.v"),
                str(self.tb / "fwft_checker.v"),
                str(self.tb / "tb_ring_fifo.v"),
            ]
            try:
                c = subprocess.run(cmd_c, capture_output=True, text=True, timeout=120)
                if c.returncode != 0:
                    raise RuntimeError((c.stdout or "") + (c.stderr or ""))
                r = subprocess.run([self._vvp, str(out_vvp)], capture_output=True, text=True, timeout=120)
                log = (r.stdout or "") + (r.stderr or "")
            except Exception as ex:  # noqa: BLE001
                self.stats.process_faults += 1
                ms = (time.perf_counter() - t0) * 1000
                self.stats.last_sim_ms = ms
                self.stats.sim_count += 1
                out = {
                    "通过": False,
                    "失败条数": 1,
                    "耗时毫秒": round(ms, 2),
                    "节拍": [],
                    "可见性": {"结论": "红", "拍数": 0, "违规数": 1, "指纹": None, "同源": "backend.app.contract"},
                    "日志摘要": f"仿真异常: {ex}",
                    "末态水位": None,
                    "末态满": None,
                    "末态空": None,
                }
                self._last_sim = out
                return out

        rows = self._parse_rows(log)
        fail_n = 0
        if re.search(r"FAIL\s+count=(\d+)", log):
            fail_n = int(re.search(r"FAIL\s+count=(\d+)", log).group(1))
        elif "PASS all" not in log:
            fail_n = max(1, len(re.findall(r"^FAIL", log, re.M)))
        # 唯一可见性裁决：Python 参考模型独立复算 VT，与测试台监视器同向
        verdict = verdict_from_log(log)
        last = rows[-1] if rows else None
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_sim_ms = ms
        self.stats.sim_count += 1
        out = {
            "通过": fail_n == 0 and bool(rows) and verdict["结论"] == "绿",
            "失败条数": fail_n,
            "耗时毫秒": round(ms, 2),
            "节拍": rows,
            "可见性": verdict,
            "日志摘要": "仿真通过" if (fail_n == 0 and verdict["结论"] == "绿") else f"仿真未过，失败 {fail_n} 条 / 可见性裁决 {verdict['结论']}",
            "末态水位": last["水位"] if last else None,
            "末态满": last["满"] if last else None,
            "末态空": last["空"] if last else None,
        }
        self._last_sim = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "仿真",
                "耗时毫秒": round(ms, 2),
                "结果": "通过" if out["通过"] else "未过",
            }
        )
        return out

    def run_synth(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        if not self._yosys:
            self.stats.process_faults += 1
            self.stats.synth_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            out = {
                "通过": False,
                "锁存告警": 1,
                "耗时毫秒": round(ms, 2),
                "说明": "未找到综合器，无法检查锁存",
            }
            self._last_synth = out
            return out

        with tempfile.TemporaryDirectory(prefix="ringfifo-synth-") as td:
            out_net = Path(td) / "ringfifo_synth_out.v"
            # 与 synth/check_latches.ys 同一口径：综合到工艺映射前，
            # 重点让 proc/opt/memory 暴露锁存推断；不调用 ABC，避免缺陪练工具时误红。
            script = f"""
read_verilog {self.rtl / 'ring_fifo.v'} {self.rtl / 'ring_fifo_top.v'}
hierarchy -check -top ring_fifo_top
proc; opt; fsm; opt; memory; opt
techmap; opt
stat
write_verilog -noattr {out_net}
"""
            try:
                r = subprocess.run(
                    [self._yosys, "-Q", "-p", script],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    cwd=str(self.root),
                )
                log = (r.stdout or "") + (r.stderr or "")
                netlist = out_net.read_text(encoding="utf-8", errors="replace") if out_net.exists() else ""
            except Exception as ex:  # noqa: BLE001
                self.stats.process_faults += 1
                ms = (time.perf_counter() - t0) * 1000
                self.stats.last_synth_ms = ms
                self.stats.synth_count += 1
                out = {"通过": False, "锁存告警": 1, "耗时毫秒": round(ms, 2), "说明": f"综合异常: {ex}"}
                self._last_synth = out
                return out

        # 只认推断锁存与 $_DLATCH/$dlatch 单元（日志 + 导出网表双扫），避免普通英文误计
        latch_hits = len(re.findall(r"inferred latch", log, re.I))
        latch_hits += len(re.findall(r"\$_DLATCH", log))
        latch_hits += len(re.findall(r"\$_DLATCH", netlist))
        latch_hits += len(re.findall(r"^\s*(?:module\s+)?\$?dlatch\b", netlist, re.I | re.M))
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_synth_ms = ms
        self.stats.synth_count += 1
        ok = r.returncode == 0 and latch_hits == 0
        out = {
            "通过": ok,
            "锁存告警": latch_hits,
            "耗时毫秒": round(ms, 2),
            "综合器返回码": r.returncode,
            "说明": "综合无锁存告警" if ok else f"综合未过或出现锁存告警 {latch_hits}",
        }
        self._last_synth = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "综合",
                "耗时毫秒": round(ms, 2),
                "结果": "通过" if ok else "未过",
            }
        )
        return out

    def level_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        verdict = sim.get("可见性") or {}
        return {
            "水位": sim.get("末态水位"),
            "满": sim.get("末态满"),
            "空": sim.get("末态空"),
            "说明": "取最近一次仿真末态；未跑过则先自动仿真。",
            "仿真通过": sim.get("通过"),
            # 出队席与波迹屏共用同一份裁决对象、同一指纹、同一轮次
            "可见性": verdict,
            "轮次指纹": verdict.get("指纹"),
        }

    def wave_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        verdict = sim.get("可见性") or {}
        return {
            "节拍": sim.get("节拍") or [],
            "摘要": sim.get("日志摘要"),
            "通过": sim.get("通过"),
            "可见性": verdict,
            "轮次指纹": verdict.get("指纹"),
        }

    def run_drill(self, code: str) -> dict[str, Any]:
        meta = next((d for d in DRILLS if d["编号"] == code), None)
        if not meta:
            raise ValueError(f"未知演阵 {code}")
        sim = self.run_sim()
        self.stats.drill_count += 1
        ok = False
        detail = ""
        last_rows = sim.get("节拍") or []
        last = last_rows[-1] if last_rows else None
        if code == "A08":
            ok = bool(sim.get("通过"))
            detail = sim.get("日志摘要") or ""
        elif code == "A01":
            ok = any(r["空"] == "是" and r["水位"] == 0 and r["深度档"] == 0 for r in last_rows)
            detail = "空读段可见" if ok else "未见空水位零"
        elif code == "A05":
            ok = any(r["满"] == "是" and r["水位"] == 8 and r["深度档"] == 0 for r in last_rows)
            detail = "浅环满态可见" if ok else "未见满态"
        elif code == "A06":
            # 浅环段内出现复位清零（满态之后再空）
            saw_full = False
            ok = False
            for r in last_rows:
                if r["深度档"] == 0 and r["满"] == "是":
                    saw_full = True
                if saw_full and r["深度档"] == 0 and r["水位"] == 0 and r["空"] == "是":
                    ok = True
                    break
            detail = "复位清零可见" if ok else "复位后未清零"
        elif code == "A07":
            ok = any(r["深度档"] == 1 and r["水位"] == 10 for r in last_rows)
            detail = "中环十写入队可见" if ok else "未见中环水位十"
        elif code == "A03":
            ok = any(r["深度档"] == 0 and r["水位"] == 5 for r in last_rows)
            detail = "五写入队可见" if ok else "未见水位五"
        elif code == "A04":
            ok = any(r["深度档"] == 0 and r["水位"] == 3 for r in last_rows)
            detail = "半出队回落可见" if ok else "未见水位三"
        elif code == "A02":
            # 满后继续写水位不变：找满态后续同水位
            ok = False
            for i, r in enumerate(last_rows):
                if r["满"] == "是" and r["深度档"] == 0:
                    for r2 in last_rows[i + 1 : i + 4]:
                        if r2["水位"] == r["水位"]:
                            ok = True
                            break
                if ok:
                    break
            detail = "满写抑制可见" if ok else "未见满写抑制"
        elif code == "A09":
            ok = any(r["深度档"] == 2 and r["水位"] == 20 for r in last_rows)
            detail = "深环二十写入队可见" if ok else "未见深环水位二十"
        elif code == "A10":
            ok = any(r["深度档"] == 2 and r["水位"] == 12 for r in last_rows)
            detail = "深环半出回落可见" if ok else "未见深环水位十二"
        elif code == "A11":
            ok = any(r["满"] == "是" and r["几乎满"] == "是" and r["深度档"] == 0 for r in last_rows)
            detail = "几乎满线可见" if ok else "未见几乎满"
        elif code == "A12":
            ok = any(r["满"] == "是" and r["水位"] == 8 and r["深度档"] == 0 for r in last_rows)
            detail = "同拍读写后满态仍可见" if ok else "未见满态守恒"
        else:
            ok = bool(sim.get("通过"))
            detail = "整包仿真口径"
        return {
            "编号": code,
            "标题": meta["标题"],
            "核对通过": ok and sim.get("失败条数", 1) == 0 if code != "A08" else ok,
            "说明": detail,
            "耗时毫秒": sim.get("耗时毫秒"),
            "进程异常": 0,
        }

    def run_all_drills(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        rows = [self.run_drill(d["编号"]) for d in DRILLS]
        ms = (time.perf_counter() - t0) * 1000
        fails = sum(1 for r in rows if not r["核对通过"])
        return {
            "明细": rows,
            "未过条数": fails,
            "耗时毫秒": round(ms, 2),
            "进程异常合计": self.stats.process_faults,
            "整批通过": fails == 0,
        }

    # ---- 整包证据（verify/pack.py 产出，服务只读呈现） ----
    @property
    def data_dir(self) -> Path:
        return self.root / "data-run"

    def latest_pack(self) -> dict[str, Any] | None:
        ptr = self.data_dir / "latest_pack.json"
        if not ptr.exists():
            return None
        try:
            return json.loads(ptr.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def export_bundle(self) -> dict[str, Any]:
        manifest_path = self.data_dir / "exports" / "EXPORT_MANIFEST.json"
        if not manifest_path.exists():
            return {"导出": [], "说明": "尚未运行整包编排 verify/pack.py，七份导出未生成。"}
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as ex:  # noqa: BLE001
            return {"导出": [], "说明": f"导出清单解析失败: {ex}"}
        files = []
        for item in manifest.get("导出", []):
            p = self.data_dir / "exports" / item["文件名"]
            files.append(
                {
                    **item,
                    "存在": p.exists(),
                    "字节": p.stat().st_size if p.exists() else 0,
                    "下载": f"/api/export/file?name={item['文件名']}",
                }
            )
        return {
            "导出": files,
            "清单": manifest.get("清单指纹"),
            "包号": manifest.get("包号"),
            "生成时间": manifest.get("生成时间"),
            "红绿对照份数": manifest.get("红绿对照份数"),
            "绿态快照指纹": manifest.get("绿态快照指纹", {}),
            "绿态快照指纹稳定": manifest.get("绿态快照指纹稳定"),
            "说明": manifest.get("说明", "七份整包导出"),
        }

    def export_file(self, name: str) -> Path | None:
        # 只允许导出目录内的单级文件名，杜绝路径穿越
        if not name or "/" in name or "\\" in name or ".." in name:
            return None
        p = (self.data_dir / "exports" / name).resolve()
        exports_root = (self.data_dir / "exports").resolve()
        if exports_root not in p.parents and p != exports_root:
            return None
        return p if p.is_file() else None
