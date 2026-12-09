#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在线同轮核对：对正在运行的环队服务（verify/run_service.sh）打全部门闩。

核对项（任一失败即退出码 1）：
  1. /api/health 正常；/api/status 显示最近整包通过且轮次达标（≥10 仿真 / ≥4 综合）
  2. /api/pack/latest 要求核对全过（含三类各≥3、交错、红绿可分、邻档禁串、预算）
  3. POST /api/sim/run 后：/api/level 与 /api/wave 与本次 sim 的 可见性 是同一裁决
     （同结论=绿、同指纹），且指纹与整包 legacy_verdict_指纹 跨进程一致
  4. /api/export/bundle 七份导出齐、均存在；01/02 为红绿对照且双时间戳可分；
     03-07 五份绿态快照指纹与 latest_pack 记录一致（64 位 sha256）
  5. 下载 export-01/02 正文，确实同时包含红态与绿态时间戳
  6. /api/export/summary 整包通过且可见性绿
  7. POST /api/drill/run-all 十二演阵全过、整批通过、门槛全绿、进程异常 0

用法：python3 verify/service_check.py [base_url]
"""
from __future__ import annotations

import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:13020"
TIMEOUT = 300


def parse_pack_ts(s: str) -> datetime | None:
    """pack.now_text() 产出 'YYYY-MM-DD HH:MM:SS.mmm'（毫秒三位，%f 可解析）。"""
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None

failures: list[str] = []
checks = 0


def ok(cond: bool, name: str, detail: str = "") -> bool:
    global checks
    checks += 1
    mark = "PASS" if cond else "FAIL"
    print(f"[SVC] {mark} {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        failures.append(f"{name}: {detail}")
    return cond


def get(path: str, timeout: int = TIMEOUT):
    url = BASE + path
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        ctype = resp.headers.get("Content-Type", "")
        return (json.loads(raw) if "json" in ctype else raw), resp.status


def post(path: str, body: dict | None = None, timeout: int = TIMEOUT):
    data = json.dumps(body or {}).encode("utf-8")
    req = urllib.request.Request(
        BASE + path, data=data, method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8")), resp.status


def wait_health(deadline_s: float = 60.0) -> None:
    t0 = time.time()
    last = ""
    while time.time() - t0 < deadline_s:
        try:
            h, _ = get("/api/health", timeout=10)
            if h.get("状态") == "正常":
                print(f"[SVC] 服务就绪 {BASE}（{time.time() - t0:.1f}s）")
                return
            last = str(h)
        except Exception as e:  # noqa: BLE001
            last = repr(e)
        time.sleep(1.0)
    print(f"[SVC] 服务在 {deadline_s:.0f}s 内未就绪：{last}", file=sys.stderr)
    raise SystemExit(2)


def main() -> int:
    wait_health()

    health, _ = get("/api/health")
    ok(health.get("状态") == "正常", "健康检查", str(health))

    status, _ = get("/api/status")
    pack_brief = status.get("最近整包")
    ok(pack_brief is not None, "status 携带最近整包", json.dumps(pack_brief, ensure_ascii=False)[:200] if pack_brief else "无")
    if pack_brief:
        ok(bool(pack_brief.get("整包通过")), "status 最近整包通过", str(pack_brief.get("包号")))
        ok(int(pack_brief.get("仿真轮次") or 0) >= 10, "整包仿真≥10轮", str(pack_brief.get("仿真轮次")))
        ok(int(pack_brief.get("综合轮次") or 0) >= 4, "整包综合≥4轮", str(pack_brief.get("综合轮次")))
        rg = pack_brief.get("红绿对照") or {}
        ok(bool(rg.get("时间戳可分")), "status 红绿时间戳可分", f"{rg.get('红态时间戳')} vs {rg.get('绿态时间戳')}")

    pack, _ = get("/api/pack/latest")
    checklist = pack.get("要求核对", {})
    for name, item in checklist.items():
        ok(bool(item.get("通过")), f"整包核对·{name}", json.dumps(item.get("实际"), ensure_ascii=False)[:160])
    counts = pack.get("计数", {})
    cc = counts.get("分类轮次", {})
    ok(cc.get("写后立即读", 0) >= 3, "WIR≥3轮", str(cc.get("写后立即读")))
    ok(cc.get("连续写出", 0) >= 3, "CW≥3轮", str(cc.get("连续写出")))
    ok(cc.get("空读抑制", 0) >= 3, "ER≥3轮", str(cc.get("空读抑制")))
    ok(counts.get("仿真轮次", 0) >= 10 and counts.get("综合轮次", 0) >= 4,
       "轮次总量（≥10仿真/≥4综合）", json.dumps(counts, ensure_ascii=False))
    rg = pack.get("红绿对照", {})
    red_ts, green_ts = rg.get("红态时间戳"), rg.get("绿态时间戳")
    red_dt, green_dt = parse_pack_ts(red_ts), parse_pack_ts(green_ts)
    ts_separable = bool(red_ts and green_ts and green_dt and red_dt and green_dt > red_dt)
    ok(ts_separable, "红绿双时间戳可分且绿晚于红",
       f"{red_ts} -> {green_ts}")
    pack_legacy_fp = pack.get("legacy_verdict_指纹")
    ok(bool(pack_legacy_fp) and len(pack_legacy_fp) == 64, "整包 legacy 指纹为 sha256", str(pack_legacy_fp)[:20])

    # ---- 同轮同结论：先暖综合哨，再触发服务同码仿真，然后分别读两个页面 ----
    synth_resp, _ = post("/api/synth/run")
    synth = synth_resp.get("综合", {})
    ok(bool(synth.get("通过")) and int(synth.get("锁存告警") or 0) == 0,
       "POST /api/synth/run 综合哨绿（0 锁存）",
       f"latch={synth.get('锁存告警')} rc={synth.get('综合器返回码')} ms={synth.get('耗时毫秒')}")

    sim_resp, _ = post("/api/sim/run")
    sim = sim_resp.get("仿真", {})
    sim_v = sim.get("可见性") or {}
    ok(bool(sim.get("通过")), "POST /api/sim/run 仿真通过", sim.get("日志摘要", ""))
    ok(sim_v.get("结论") == "绿", "服务仿真可见性裁决=绿", f"违规={sim_v.get('违规数')} fp={str(sim_v.get('指纹'))[:16]}")
    svc_fp = sim_v.get("指纹")
    ok(svc_fp == pack_legacy_fp, "服务仿真指纹与整包 legacy 指纹跨进程一致",
       f"service={str(svc_fp)[:16]} pack={str(pack_legacy_fp)[:16]}")
    gates = sim_resp.get("门槛", {})
    ok(all(g.get("通过") for g in gates.values()), "仿真响应五门全绿",
       json.dumps({k: g.get("通过") for k, g in gates.items()}, ensure_ascii=False))

    level, _ = get("/api/level")
    lv_v = level.get("可见性") or {}
    ok(lv_v.get("结论") == "绿" and lv_v.get("指纹") == svc_fp,
       "出队席 /api/level 与本轮仿真同结论同指纹",
       f"level={lv_v.get('结论')} {str(lv_v.get('指纹'))[:16]}")
    ok(level.get("轮次指纹") == svc_fp, "出队席轮次指纹字段一致", str(level.get("轮次指纹"))[:16])

    wave, _ = get("/api/wave")
    wv_v = wave.get("可见性") or {}
    ok(wv_v.get("结论") == "绿" and wv_v.get("指纹") == svc_fp,
       "波迹屏 /api/wave 与本轮仿真同结论同指纹",
       f"wave={wv_v.get('结论')} {str(wv_v.get('指纹'))[:16]}")
    ok(len(wave.get("节拍") or []) > 0, "波迹节拍非空", f"{len(wave.get('节拍') or [])} ROW")
    ok(level.get("轮次指纹") == wave.get("轮次指纹"), "出队席/波迹屏轮次指纹完全相同", svc_fp[:16])

    # ---- 七份导出 ----
    bundle, _ = get("/api/export/bundle")
    files = bundle.get("导出", [])
    ok(len(files) == 7, "导出清单恰为七份", f"实际 {len(files)}")
    by_name = {f["文件名"]: f for f in files}
    expected = [
        "export-01-红绿跨拍对照.md", "export-02-红绿同轮结论.json",
        "export-03-出队席绿态快照.json", "export-04-波迹屏绿态快照.json",
        "export-05-综合哨绿态快照.json", "export-06-整包轮次绿态快照.json",
        "export-07-队况摘要绿态快照.md",
    ]
    for name in expected:
        f = by_name.get(name)
        ok(f is not None and f.get("存在") and int(f.get("字节") or 0) > 0,
           f"导出存在且非空·{name}", f"{f.get('字节') if f else '缺失'} bytes")
    cross = [f for f in files if f.get("类型") == "红绿对照"]
    ok(len(cross) >= 2, "至少两份导出横跨红绿可分态", f"{[f['文件名'] for f in cross]}")

    manifest_fps = bundle.get("绿态快照指纹") or pack.get("绿态快照指纹") or {}
    green_names = [n for n in expected if n in ("export-03-出队席绿态快照.json",
                                                "export-04-波迹屏绿态快照.json",
                                                "export-05-综合哨绿态快照.json",
                                                "export-06-整包轮次绿态快照.json",
                                                "export-07-队况摘要绿态快照.md")]
    for n in green_names:
        fp = manifest_fps.get(n)
        ok(bool(fp) and len(fp) == 64, f"五份绿态指纹为sha256·{n}", str(fp)[:20])
    pack_fps = pack.get("绿态快照指纹") or {}
    for n in green_names:
        ok(manifest_fps.get(n) == pack_fps.get(n), f"bundle 与 latest_pack 绿态指纹一致·{n}",
           f"{str(manifest_fps.get(n))[:12]} vs {str(pack_fps.get(n))[:12]}")

    # 下载两份跨态导出正文，确认双时间戳都在且可分
    for name in ("export-01-红绿跨拍对照.md", "export-02-红绿同轮结论.json"):
        q = urllib.parse.urlencode({"name": name})
        text, _ = get(f"/api/export/file?{q}", timeout=30)
        if isinstance(text, str):
            body = text
        else:
            body = json.dumps(text, ensure_ascii=False)
        ok(red_ts in body and green_ts in body, f"导出正文含红/绿双时间戳·{name}",
           f"红{'在' if red_ts in body else '缺'} 绿{'在' if green_ts in body else '缺'}")

    # 03/04 快照内结论与指纹必须与页面同源同轮
    q = urllib.parse.urlencode({"name": "export-03-出队席绿态快照.json"})
    e03, _ = get(f"/api/export/file?{q}", timeout=30)
    ok(e03.get("可见性结论") == "绿" and e03.get("轮次指纹") == svc_fp,
       "export-03 出队席快照与在线出队席同轮同指纹", str(e03.get("轮次指纹"))[:16])
    q = urllib.parse.urlencode({"name": "export-04-波迹屏绿态快照.json"})
    e04, _ = get(f"/api/export/file?{q}", timeout=30)
    ok(e04.get("可见性结论") == "绿" and e04.get("轮次指纹") == svc_fp,
       "export-04 波迹屏快照与在线波迹屏同轮同指纹", str(e04.get("轮次指纹"))[:16])

    # ---- 摘要端点 ----
    summary, _ = get("/api/export/summary", timeout=300)
    ok(bool(summary.get("整包通过")), "/api/export/summary 整包通过", "")
    sv = summary.get("可见性") or {}
    ok(sv.get("结论") == "绿", "摘要内嵌可见性裁决绿", str(sv.get("指纹"))[:16])

    # ---- 十二演阵同批（内部会连跑 12 次服务同码仿真，稍慢） ----
    t0 = time.time()
    batch, _ = post("/api/drill/run-all", body={}, timeout=600)
    dt = time.time() - t0
    ok(int(batch.get("未过条数", -1)) == 0, "演阵 run-all 十二阵全过",
       f"未过={batch.get('未过条数')} 耗时={batch.get('耗时毫秒')}ms 墙钟={dt:.1f}s")
    ok(bool(batch.get("整批通过")), "演阵整批通过", "")
    bg = batch.get("门槛", {})
    ok(all(g.get("通过") for g in bg.values()), "演阵批门槛全绿",
       json.dumps({k: g.get("通过") for k, g in bg.items()}, ensure_ascii=False))
    ok(int(batch.get("进程异常合计") or 0) == 0, "演阵批进程异常=0", str(batch.get("进程异常合计")))
    failed_drills = [r["编号"] for r in batch.get("明细", []) if not r.get("核对通过")]
    ok(not failed_drills, "无失败演阵编号", json.dumps(failed_drills, ensure_ascii=False))

    print(f"\n[SVC] 核对 {checks} 项，失败 {len(failures)} 项。")
    if failures:
        print("[SVC] FAILURES:")
        for f in failures:
            print("  - " + f)
        return 1
    print("[SVC] 在线同轮核对全部通过：出队席/波迹屏/导出/综合哨同轮同结论。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
