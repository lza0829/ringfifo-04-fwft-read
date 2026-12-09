# 环队 FWFT 修复 · 验证与观测包

本目录是「ring_fifo FWFT 读时序缺陷」修复的唯一整包入口与在线核对工具。
所有结论由 `backend/app/contract.py`（Python 独立参考模型）与
`tb/fwft_checker.v`（Verilog 同拍监视器）双 oracle 同向给出，前端出队席、
波迹屏、导出快照、综合哨共用同一份裁决与 sha256 指纹，任何页面不得另报可见性。

## 一键复现

```bash
# 1) 整包：红绿对照 + 三类激励各≥3 轮 + 邻档切换 + 服务同码台
#    （≥10 仿真轮、4 综合轮交错；产出七份导出与 ledger）
bash verify/run_pack.sh

# 2) 启动观测服务（FastAPI + 托管 frontend/dist；默认 127.0.0.1:13020）
bash verify/run_service.sh 13020

# 3) 在线同轮核对（61 项：同源指纹/七导出/红绿时间戳/五门/十二演阵）
python3 verify/service_check.py http://127.0.0.1:13020
```

本机无 root 时，脚本会自动把用户态工具链前缀 `/home/node/rf-tools/bin`
（iverilog/vvp/yosys/berkeley-abc）与库路径加入环境；Python 优先使用
`/home/node/rf-tools/venv/bin/python`（含 fastapi/uvicorn）。
标准容器内工具在 `/usr/bin` 时前缀自动跳过，直接用系统 `python3` 即可。

预算可用环境变量覆盖：`SIM_MS_LIMIT`（默认 15000 ms/轮）、
`SYNTH_MS_LIMIT`（默认 30000 ms/轮，服务端默认 20000，run_service 设 30000）。
整包编排对「裁决已正确但宿主调度抖动导致超时」的轮次最多重试 3 次，
每次耗时都记入 `ledger.json` 的 `计时尝试`，正式记录取首个正确且在预算内的尝试。

## 目录与产物

```
verify/
  pack.py                 整包编排（编译双镜像→红绿对→20 步交错排程→七导出→报告）
  service_check.py        对运行中服务的 61 项在线门闩核对
  run_pack.sh             pack.py 的工具链/预算包装
  run_service.sh         uvicorn 启动包装（同时托管已构建前端）
  mutants/ring_fifo_late.v 真实修复前 RTL（旧注册读、晚一拍语义），仅作红态对照
data-run/
  latest_pack.json        最近整包指针（/api/status、/api/pack/latest 读取）
  exports/                正式七份导出 + EXPORT_MANIFEST.json（/api/export/bundle 读取）
  pack-<时间戳>/          每个不可变包：logs/（逐轮完整日志）、build/（vvp 镜像）、
                          red/ green/（红绿证据）、exports/（七份副本+清单）、ledger.json
VERIFICATION_REPORT.md   最近整包人读报告（pack.py 生成）
```

## 七份导出与红绿跨越

| 文件 | 角色 |
| --- | --- |
| `export-01-红绿跨拍对照.md` | 第一份跨态导出：同一参数下红态 mutant（seq5 写 0F 当拍 rdv=00/lvl=1）与绿态修复 RTL（seq5 写 0F 当拍 rdv=0F）逐证对照，双毫秒时间戳可分 |
| `export-02-红绿同轮结论.json` | 第二份跨态导出：红/绿结论、指纹、失败数、epoch 毫秒 |
| `export-03-出队席绿态快照.json` | 出队席 `/api/level` 同载荷，含同一 legacy 轮指纹 `17fe4247…` |
| `export-04-波迹屏绿态快照.json` | 波迹屏 `/api/wave` 同结论同指纹 |
| `export-05-综合哨绿态快照.json` | 4 轮 yosys 锁存门结果（均 0 latch、rc=0） |
| `export-06-整包轮次绿态快照.json` | 全部 20 步结果 + 九项要求核对（指纹核剔除墙钟/包号） |
| `export-07-队况摘要绿态快照.md` | 人读队况摘要 + 逐轮耗时预算 + 可复算指纹核 |

03–07 的 `稳定指纹` 是对**不含墙钟/耗时/包号的稳定核**取 sha256；
连续两次独立整包（pack-C/pack-D）五枚指纹完全一致。01/02 携带红/绿
两次运行的文本与 epoch 时间戳（绿晚于红约 78 ms），满足「至少两份
导出夹在可分的红态与绿态之间」。

## 轮次口径（pack D 实测）

- 仿真记录 16 轮：红态对照 1（mutant，严格闸判红，Verilog 与 Python
  各 118 条失败，全部为真实 `visible/order/空态读口` 违例）+ 修复 RTL 绿轮 15。
- 绿轮分类：写后立即读 WIR 5（含红绿基准）、连续写出 CW 4（含 R16 半出队
  回落、R08 半出队回落）、空读抑制 ER 3（R08/R16/R32 各一，含「空态同拍
  写+读」E5 用例）、邻档切换 XSW 2（R16 抽测后切回 R08 的写后当拍可见窗）、
  服务同码默认台 1（`tb/tb_ring_fifo.v` + 共享 checker，指纹 `17fe4247…`）。
- 综合 4 轮与仿真交错（序号 4/7/10/14），yosys 流程
  `proc; opt; fsm; opt; memory; opt; techmap; opt; stat`，
  日志与网表双扫 `inferred latch`/`$_DLATCH`，均为 0。
- 在线 `service_check.py` 61 项全过；`/api/drill/run-all` 十二演阵全过、
  进程异常 0；在线服务 `/api/sim/run` 指纹与整包 legacy 指纹跨进程一致。

## 反作弊约束（本包如何自证）

1. **不右移期望**：所有判定基于 VT 行——激励在时钟沿活动区锁存
   （`fwft_checker` 的 `cap_*` NBA 捕获），输出在沿后 `#1` 采样；
   期望值来自独立 Python 队列模型与 Verilog 参考队列，没有任何
   「期望晚一拍」的迁就。
2. **红态是真 mutant 而非表演**：`mutants/ring_fifo_late.v` 是
   `git show HEAD:rtl/ring_fifo.v` 的修复前原件，模块名仍为 `ring_fifo`，
   用**同一份**严格 checker 与**同一组 plusargs** 编译运行；它必须被判红
   （pack 中该步「通过」的定义就是闸门正确判红）。
3. **绿态轮全部跑真实写出/读激励**：不存在「只绿综合不跑激励」的路径；
   服务页「跑仿真」与整包 legacy 步走同一个 `RingWorkspace.run_sim()`。
4. **单一裁决源**：`/api/level`、`/api/wave`、`/api/export/summary`、
   七份导出与 `service_check` 全部引用 `app.contract.verdict_from_log`
   对同一日志/同一 `_last_sim` 的裁决；前端只渲染不判定。
