# -*- coding: utf-8 -*-
"""FWFT 读口可见性契约的唯一裁决实现。

出队席、波迹屏、导出摘要、综合哨同轮引用本模块对同一份仿真日志的裁决，
任何页面都不得自行另报可见性结论。

数据来源是 ``fwft_checker`` 每拍打印的 VT 行：激励在时钟沿活动区锁存，
输出在沿后 #1 采样，因此 VT 的 ``wr/wd/rd/sel`` 与 DUT 在该沿采样的激励
严格同拍，不存在“期望整体右移一拍”的空间。这里再用一份独立的 Python
参考队列逐拍复算，与 Verilog 监视器互相印证。
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import deque
from typing import Any

DEPTHS = {0: 8, 1: 16, 2: 32}

# VT seq=1 sel=0 rst=0 wr=0 wd=00 rd=0 cap=xx rdv=00 full=0 empty=1 lvl=0 qc=0 head=00
_VT_RE = re.compile(
    r"VT\s+seq=(?P<seq>\d+)\s+sel=(?P<sel>[012])\s+rst=(?P<rst>[01])\s+"
    r"wr=(?P<wr>[01])\s+wd=(?P<wd>[0-9a-fA-F]{2})\s+rd=(?P<rd>[01])\s+"
    r"cap=(?P<cap>[0-9a-fA-F]{2}|xx)\s+rdv=(?P<rdv>[0-9a-fA-F]{2}|xx)\s+"
    r"full=(?P<full>[01])\s+empty=(?P<empty>[01])\s+lvl=(?P<lvl>\d+)\s+"
    r"qc=(?P<qc>\d+)\s+head=(?P<head>[0-9a-fA-F]{2}|xx)"
)

_RESULT_RE = re.compile(
    r"CONTRACT_RESULT(?:\s+source=(\w+))?.*?fail=(\d+)\s+checks=(\d+)"
)
_SCENARIO_RE = re.compile(
    r"SCENARIO\s+cid=(\d+)\s+round=(\d+)\s+sel=(\d+)\s+seed=(-?\d+)"
)

CID_NAMES = {0: "写后立即读", 1: "连续写出", 2: "空读抑制", 3: "邻档切换"}


def _byte(token: str) -> int | None:
    return None if token == "xx" else int(token, 16)


def parse_vt(log: str) -> list[dict[str, Any]]:
    """从仿真日志提取全部 VT 节拍（按出现顺序）。"""
    rows: list[dict[str, Any]] = []
    for m in _VT_RE.finditer(log or ""):
        rows.append(
            {
                "seq": int(m.group("seq")),
                "sel": int(m.group("sel")),
                "rst": int(m.group("rst")),
                "wr": int(m.group("wr")),
                "wd": int(m.group("wd"), 16),
                "rd": int(m.group("rd")),
                "cap": _byte(m.group("cap")),
                "rdv": _byte(m.group("rdv")),
                "full": int(m.group("full")),
                "empty": int(m.group("empty")),
                "lvl": int(m.group("lvl")),
                "qc": int(m.group("qc")),
                "head": _byte(m.group("head")),
            }
        )
    return rows


def parse_contract_result(log: str) -> dict[str, int | str] | None:
    m = _RESULT_RE.search(log or "")
    if not m:
        return None
    return {
        "来源": m.group(1) or "contract",
        "检查器失败": int(m.group(2)),
        "检查项": int(m.group(3)),
    }


def parse_scenario(log: str) -> dict[str, Any] | None:
    m = _SCENARIO_RE.search(log or "")
    if not m:
        return None
    cid = int(m.group(1))
    return {
        "cid": cid,
        "类别": CID_NAMES.get(cid, f"cid{cid}"),
        "轮次": int(m.group(2)),
        "档位": int(m.group(3)),
        "种子": int(m.group(4)),
    }


def stable_fingerprint(core: Any) -> str:
    """对稳定核（不含墙钟时间/耗时）计算 sha256，取完整十六进制。"""
    blob = json.dumps(core, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def evaluate_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """用独立 Python 参考模型逐拍裁决，返回统一可见性结论。"""
    queues: dict[int, deque[int]] = {s: deque() for s in DEPTHS}
    violations: list[dict[str, Any]] = []
    write_visible_green: list[dict[str, Any]] = []
    write_visible_red: list[dict[str, Any]] = []
    order_green: list[dict[str, Any]] = []
    empty_read_beats = 0
    empty_read_suppressed = 0
    rule_counts = {
        "写后当拍可见": 0,
        "出队数据序": 0,
        "空读抑制": 0,
        "水位满空自洽": 0,
    }

    def add_violation(seq: int, reason: str, expected: Any, got: Any, sel: int) -> None:
        violations.append(
            {"seq": seq, "sel": sel, "规则": reason, "期望": expected, "实际": got}
        )

    for r in rows:
        seq, sel = r["seq"], r["sel"]
        if r["rst"] == 0:
            queues[sel].clear()
            # 复位拍 DUT 输出也必须已归零
            rule_counts["水位满空自洽"] += 1
            if r["lvl"] != 0 or r["empty"] != 1 or r["full"] != 0:
                add_violation(
                    seq, "复位自洽",
                    {"lvl": 0, "empty": 1, "full": 0},
                    {"lvl": r["lvl"], "empty": r["empty"], "full": r["full"]},
                    sel,
                )
            continue

        depth = DEPTHS.get(sel, 32)
        q = queues[sel]
        pre_count = len(q)

        rd_acc = 1 if (r["rd"] == 1 and pre_count > 0) else 0
        wr_acc = 1 if (r["wr"] == 1 and (pre_count < depth or rd_acc)) else 0

        # 空读抑制统计：rd_en=1 但参考队列拍前为空 -> 该读不得出队。
        # 注意同拍可能还有写：RTL 口径 do_rd = rd_en && !empty（按拍前空标志），
        # 空读被抑制的同时 do_wr 仍可入账；拍后水位因此可能为 1（即“空态同拍写+读”，
        # 写入即成为 FWFT 队头，下一拍方可读出）。
        if r["rd"] == 1:
            rule_counts["空读抑制"] += 1
            if pre_count == 0:
                empty_read_beats += 1
                empty_read_suppressed += 1
                expect_lvl_after = 1 if wr_acc else 0
                if r["lvl"] != expect_lvl_after:
                    add_violation(
                        seq, "空读抑制",
                        f"空读不得出队，拍后水位应为{expect_lvl_after}", r["lvl"], sel,
                    )
            elif not rd_acc:
                add_violation(seq, "空读抑制", "应可出队", rd_acc, sel)

        # 出队数据序：出队沿周期内读口呈现的 cap 必须是参考队头
        if rd_acc:
            rule_counts["出队数据序"] += 1
            expect_head = q[0]
            if r["cap"] is None or r["cap"] != expect_head:
                add_violation(
                    seq, "出队数据序", f"{expect_head:02X}",
                    None if r["cap"] is None else f"{r['cap']:02X}", sel,
                )
            elif len(order_green) < 12:
                order_green.append(
                    {"seq": seq, "sel": sel, "数据": f"{expect_head:02X}"}
                )

        # 推进参考模型（与 RTL do_wr/do_rd 同口径）
        wrote_head = False
        written_byte = r["wd"]
        if wr_acc:
            if pre_count == 0 and not rd_acc:
                wrote_head = True  # 本笔写入即新队头
            q.append(r["wd"])
        if rd_acc:
            q.popleft()

        # 水位 / 满 / 空同拍自洽
        rule_counts["水位满空自洽"] += 1
        if r["lvl"] != len(q):
            add_violation(seq, "水位", len(q), r["lvl"], sel)
        if r["empty"] != (1 if len(q) == 0 else 0):
            add_violation(seq, "空标志", int(len(q) == 0), r["empty"], sel)
        if r["full"] != (1 if len(q) == depth else 0):
            add_violation(seq, "满标志", int(len(q) == depth), r["full"], sel)

        # FWFT 可见性：以 DUT 沿后 empty 为准，rdv 必须等于更新后的队头/0
        rule_counts["写后当拍可见"] += 1
        if r["empty"] == 0:
            expect_rdv = q[0] if q else None
            if r["rdv"] is None or (expect_rdv is not None and r["rdv"] != expect_rdv):
                add_violation(
                    seq, "写后当拍可见",
                    None if expect_rdv is None else f"{expect_rdv:02X}",
                    None if r["rdv"] is None else f"{r['rdv']:02X}", sel,
                )
            elif wrote_head and r["rdv"] == written_byte:
                item = {
                    "seq": seq, "sel": sel,
                    "写数据": f"{written_byte:02X}", "读口当拍": f"{r['rdv']:02X}",
                }
                if len(write_visible_green) < 12:
                    write_visible_green.append(item)
            if wrote_head and r["rdv"] != written_byte:
                write_visible_red.append(
                    {
                        "seq": seq, "sel": sel,
                        "写数据": f"{written_byte:02X}",
                        "读口当拍": None if r["rdv"] is None else f"{r['rdv']:02X}",
                    }
                )
        elif r["rdv"] not in (0, None):
            add_violation(seq, "空态读口归零", "00", f"{r['rdv']:02X}", sel)

    fingerprint = stable_fingerprint(rows)
    ok = bool(rows) and not violations
    return {
        "结论": "绿" if ok else "红",
        "拍数": len(rows),
        "违规数": len(violations),
        "指纹": fingerprint,
        "规则核对": {
            "写后当拍可见": {
                "核对拍数": rule_counts["写后当拍可见"],
                "通过": not any(v["规则"] == "写后当拍可见" for v in violations),
                "写后即见绿证": write_visible_green,
                "写后晚拍红证": write_visible_red[:12],
            },
            "出队数据序": {
                "核对拍数": rule_counts["出队数据序"],
                "通过": not any(v["规则"] == "出队数据序" for v in violations),
                "顺序绿证": order_green,
            },
            "空读抑制": {
                "空读拍数": empty_read_beats,
                "抑制拍数": empty_read_suppressed,
                "通过": not any(v["规则"] in ("空读抑制",) for v in violations),
            },
            "水位满空自洽": {
                "核对拍数": rule_counts["水位满空自洽"],
                "通过": not any(v["规则"] in ("水位", "空标志", "满标志", "复位自洽") for v in violations),
            },
        },
        "违规": violations[:30],
        "同源": "backend.app.contract",
    }


def verdict_from_log(log: str) -> dict[str, Any]:
    """从完整仿真日志直接产出统一裁决（服务/整包共用入口）。"""
    rows = parse_vt(log)
    verdict = evaluate_rows(rows)
    result = parse_contract_result(log)
    scenario = parse_scenario(log)
    if result is not None:
        verdict["检查器失败"] = result["检查器失败"]
        verdict["检查项"] = result["检查项"]
        # Verilog 监视器自身计数与 Python 复算必须同向
        if result["检查器失败"] != 0 and verdict["结论"] == "绿":
            verdict["结论"] = "红"
            verdict["违规数"] += result["检查器失败"]
    if scenario is not None:
        verdict["场景"] = scenario
    return verdict
