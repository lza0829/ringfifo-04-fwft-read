# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .catalog import DRILLS, INSTANCES
from .workspace import RingWorkspace

ROOT = Path(
    os.environ.get("环队目录")
    or os.environ.get("RINGFIFO_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
SIM_MS_LIMIT = float(
    os.environ.get("SIM_MS_LIMIT") or os.environ.get("仿真耗时上限毫秒") or 15000
)
SYNTH_MS_LIMIT = float(
    os.environ.get("SYNTH_MS_LIMIT") or os.environ.get("综合耗时上限毫秒") or 20000
)

app = FastAPI(title="环队")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = RingWorkspace(ROOT)


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


def _gates(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    sim = (extra or {}).get("仿真") or ws._last_sim
    synth = (extra or {}).get("综合") or ws._last_synth
    if sim is None:
        sim = {"通过": False, "失败条数": 1, "耗时毫秒": ws.stats.last_sim_ms}
    if synth is None:
        synth = {"通过": False, "锁存告警": 1, "耗时毫秒": ws.stats.last_synth_ms}
    fail_n = int((extra or {}).get("未过条数", sim.get("失败条数") or 0))
    faults = int((extra or {}).get("进程异常合计", ws.stats.process_faults))
    sim_ms = float(sim.get("耗时毫秒") or 0)
    synth_ms = float(synth.get("耗时毫秒") or 0)
    latch = int(synth.get("锁存告警") or 0)
    return {
        "进程异常": {"通过": faults == 0, "实际": faults, "上限": 0, "说明": "仿真/综合不得异常退出"},
        "仿真对拍": {
            "通过": bool(sim.get("通过")) and fail_n == 0,
            "实际": fail_n,
            "上限": 0,
            "说明": "波形节拍与期望水位须一致",
        },
        "锁存告警": {
            "通过": latch == 0 and bool(synth.get("通过")),
            "实际": latch,
            "上限": 0,
            "说明": "综合不得推断锁存",
        },
        "仿真耗时": {
            "通过": sim_ms <= SIM_MS_LIMIT,
            "实际毫秒": round(sim_ms, 2),
            "上限毫秒": SIM_MS_LIMIT,
            "说明": "单次仿真耗时",
        },
        "综合耗时": {
            "通过": synth_ms <= SYNTH_MS_LIMIT,
            "实际毫秒": round(synth_ms, 2),
            "上限毫秒": SYNTH_MS_LIMIT,
            "说明": "单次综合耗时",
        },
    }


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "环队"}


@app.get("/api/status")
def status():
    tools = ws.tool_status()
    pack = ws.latest_pack()
    return {
        "仿真次数": ws.stats.sim_count,
        "综合次数": ws.stats.synth_count,
        "演阵次数": ws.stats.drill_count,
        "进程异常": ws.stats.process_faults,
        "实例数": len(INSTANCES),
        "仿真器就绪": tools["仿真器"],
        "综合器就绪": tools["综合器"],
        "最近整包": (
            {
                "包号": pack.get("包号"),
                "生成时间": pack.get("生成时间"),
                "仿真轮次": pack.get("计数", {}).get("仿真轮次"),
                "综合轮次": pack.get("计数", {}).get("综合轮次"),
                "整包通过": pack.get("整包通过"),
                "红绿对照": pack.get("红绿对照"),
                "七份导出": pack.get("七份导出"),
            }
            if pack
            else None
        ),
        "说明": "环队观测台运行中。队册、水位、波迹与综合哨均可查看。",
    }


@app.get("/api/pack/latest")
def pack_latest():
    pack = ws.latest_pack()
    if pack is None:
        raise HTTPException(404, "尚无整包记录，请先运行 verify/pack.py")
    return pack


@app.get("/api/export/bundle")
def export_bundle():
    return ws.export_bundle()


@app.get("/api/export/file")
def export_file(name: str):
    p = ws.export_file(name)
    if p is None:
        raise HTTPException(404, "导出文件不存在或文件名非法")
    return FileResponse(str(p), filename=p.name)


@app.get("/api/catalog")
def catalog():
    return ws.catalog_view()


@app.get("/api/level")
def level():
    return ws.level_view()


@app.get("/api/wave")
def wave():
    return ws.wave_view()


@app.post("/api/sim/run")
def sim_run():
    sim = ws.run_sim()
    gates = _gates({"仿真": sim})
    return {"仿真": sim, "门槛": gates}


@app.post("/api/synth/run")
def synth_run():
    synth = ws.run_synth()
    gates = _gates({"综合": synth})
    return {"综合": synth, "门槛": gates}


@app.get("/api/limits")
def limits():
    return {"门槛": _gates({}), "工具": ws.tool_status()}


@app.get("/api/drills")
def drills():
    return {"演阵": DRILLS}


@app.post("/api/drill/run")
def drill_run(body: DrillBody):
    try:
        row = ws.run_drill(body.编号)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    gates = _gates({"未过条数": 0 if row["核对通过"] else 1})
    return {"结果": row, "门槛": gates}


@app.post("/api/drill/run-all")
def drill_all():
    batch = ws.run_all_drills()
    # 整批前确保综合也跑过，五门可同轮看
    if ws._last_synth is None:
        ws.run_synth()
    gates = _gates(
        {
            "未过条数": batch["未过条数"],
            "进程异常合计": batch["进程异常合计"],
            "仿真": ws._last_sim,
            "综合": ws._last_synth,
        }
    )
    batch["门槛"] = gates
    batch["整批通过"] = all(g["通过"] for g in gates.values())
    return batch


@app.get("/api/export/summary")
def export_summary():
    if ws._last_sim is None:
        ws.run_sim()
    if ws._last_synth is None:
        ws.run_synth()
    gates = _gates({})
    sim = ws._last_sim or {}
    synth = ws._last_synth or {}
    verdict = sim.get("可见性") or {}
    pack = ws.latest_pack()
    v_ok = verdict.get("结论") == "绿"
    lines = [
        "环队 · 队况摘要",
        f"时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"仿真：{'通过' if sim.get('通过') else '未过'} · 失败 {sim.get('失败条数')} · 耗时 {sim.get('耗时毫秒')} ms（上限 {SIM_MS_LIMIT:g} ms）",
        f"末态水位：{sim.get('末态水位')} · 满：{sim.get('末态满')} · 空：{sim.get('末态空')}",
        f"读口可见性（出队席/波迹屏同源同轮）：{verdict.get('结论', '未知')} · 拍数 {verdict.get('拍数')} · 违规 {verdict.get('违规数')} · 指纹 {str(verdict.get('指纹'))[:16]}",
        f"综合：{'通过' if synth.get('通过') else '未过'} · 锁存告警 {synth.get('锁存告警')} · 耗时 {synth.get('耗时毫秒')} ms（上限 {SYNTH_MS_LIMIT:g} ms）",
        "门闩：",
    ]
    for name, g in gates.items():
        lines.append(f"- {name}：{'过' if g['通过'] else '未过'} · {g['说明']}")
    if pack:
        c = pack.get("计数", {})
        lines.append(
            f"整包：{pack.get('包号')} · 仿真 {c.get('仿真轮次')} 轮 / 综合 {c.get('综合轮次')} 轮交错 · "
            f"三类激励轮次 {c.get('分类轮次')} · 整包{'通过' if pack.get('整包通过') else '未过'}"
        )
        lines.append(f"七份导出：{pack.get('七份导出')} 份 · 红绿对照 {pack.get('红绿对照')} 份 · 绿态指纹稳定={pack.get('绿态快照指纹稳定')}")
    lines.append("实例：")
    for inst in INSTANCES:
        lines.append(f"- 〔{inst['编号']}〕{inst['队名']} · 深{inst['深度']} · 位宽{inst['位宽']}")
    text = "\n".join(lines)
    return {
        "标题": "队况摘要",
        "正文": text,
        "行": [{"内容": ln} for ln in lines],
        "整包通过": all(g["通过"] for g in gates.values()) and v_ok,
        "可见性": verdict,
        "门槛": gates,
        "整包": pack,
    }


# 若前端已构建（frontend/dist），由同一服务托管观测台；容器化部署仍由 nginx 托管。
_DIST = ROOT / "frontend" / "dist"
if (_DIST / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(_DIST), html=True), name="frontend")
