import { useCallback, useEffect, useMemo, useState } from 'react'

const tabs = ['队册廊', '水位牌', '入队席', '出队席', '波迹屏', '综合哨', '演阵表', '机况条']

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    const t = await res.text()
    throw new Error(t || res.statusText)
  }
  return res.json()
}

function Badge({ ok, text }) {
  return <span className={`badge ${ok ? 'ok' : 'bad'}`}>{text}</span>
}

function Fp({ fp }) {
  if (!fp) return <span className="fp mono">指纹未生成</span>
  const full = String(fp)
  return (
    <span className="fp mono" title={full}>
      {full.length > 20 ? `${full.slice(0, 12)}…${full.slice(-8)}` : full}
    </span>
  )
}

// 出队席与波迹屏唯一可见性结论：直接渲染后端 backend.app.contract 的同一裁决对象，
// 前端不自行判定、不另报结论。
function VerdictCard({ verdict, title }) {
  if (!verdict) {
    return (
      <div className="verdict-card verdict-unknown">
        <div className="verdict-head">
          <span className="verdict-title">{title || '读口可见性'}</span>
          <Badge ok={false} text="本轮未裁决" />
        </div>
        <p className="note">尚未取得契约裁决；点「跑仿真」或刷新本面后由同一裁决源给出结论。</p>
      </div>
    )
  }
  const ok = verdict.结论 === '绿'
  const rules = verdict.规则核对 || {}
  const ruleItems = [
    ['写后当拍可见', rules.写后当拍可见?.通过, rules.写后当拍可见?.核对拍数],
    ['出队数据序', rules.出队数据序?.通过, rules.出队数据序?.核对拍数],
    ['空读抑制', rules.空读抑制?.通过, `空读 ${rules.空读抑制?.空读拍数 ?? 0} / 抑制 ${rules.空读抑制?.抑制拍数 ?? 0}`],
    ['水位满空自洽', rules.水位满空自洽?.通过, rules.水位满空自洽?.核对拍数],
  ]
  const greenEvidence = rules.写后当拍可见?.写后即见绿证 || []
  return (
    <div className={`verdict-card ${ok ? 'verdict-green' : 'verdict-red'}`}>
      <div className="verdict-head">
        <span className="verdict-title">{title || '读口可见性 · 同源同轮'}</span>
        <Badge ok={ok} text={ok ? '绿 · 写后当拍可见' : `红 · ${verdict.违规数 ?? 0} 违规`} />
      </div>
      <div className="verdict-meta">
        <span>裁决源 <b>backend.app.contract</b></span>
        <span>VT 拍数 <b>{verdict.拍数}</b></span>
        {verdict.检查器失败 !== undefined && (
          <span>监视器失败 <b className={verdict.检查器失败 ? 'bad-text' : 'ok-text'}>{verdict.检查器失败}</b>
            {verdict.检查项 !== undefined ? ` / ${verdict.检查项} 项` : ''}</span>
        )}
        <span className="verdict-fp">轮次指纹 <Fp fp={verdict.指纹} /></span>
      </div>
      <div className="rule-chips">
        {ruleItems.map(([name, passed, detail]) => (
          <span key={name} className={`rule-chip ${passed ? 'ok' : 'bad'}`} title={detail !== undefined ? `核对量：${detail}` : ''}>
            {passed ? '✓' : '✗'} {name}
            {detail !== undefined && <em>{detail}</em>}
          </span>
        ))}
      </div>
      {ok && greenEvidence.length > 0 && (
        <details className="green-evidence">
          <summary>写后当拍即见队头绿证（{greenEvidence.length} 条，展开节拍）</summary>
          <ul>
            {greenEvidence.slice(0, 6).map((e) => (
              <li key={`${e.seq}-${e.sel}-${e.写数据}`}>
                seq={e.seq} · R{[8, 16, 32][e.sel] ?? 32} · 写 <code>{e.写数据}</code>
                {' '}→ 读口当拍 <code>{e.读口当拍}</code>
              </li>
            ))}
          </ul>
        </details>
      )}
      {!ok && (verdict.违规 || []).length > 0 && (
        <details className="red-evidence" open>
          <summary>首批违规（红态证据）</summary>
          <ul>
            {verdict.违规.slice(0, 6).map((v, i) => (
              <li key={i}>seq={v.seq} · R{[8, 16, 32][v.sel] ?? 32} · {v.规则}：期望 {String(v.期望)} / 实际 {String(v.实际)}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

function ExportBundle({ bundle, onRefresh, busy }) {
  const files = bundle?.导出 || []
  return (
    <section className="export-bundle">
      <div className="export-bundle-head">
        <h3>七份导出 · 同轮勾齐</h3>
        <button className="btn ghost" disabled={busy} onClick={onRefresh}>刷新导出清单</button>
      </div>
      {!files.length && <p className="note">{bundle?.说明 || '尚未生成七份导出，请先运行 verify/run_pack.sh。'}</p>}
      {bundle?.包号 && (
        <p className="note">
          包号 <b className="mono">{bundle.包号}</b> · 生成 {bundle.生成时间} ·
          红绿对照 {bundle.红绿对照份数} 份 · 绿态指纹稳定：
          <Badge ok={!!bundle.绿态快照指纹稳定} text={bundle.绿态快照指纹稳定 ? '是' : '否'} />
        </p>
      )}
      <div className="export-list">
        {files.map((f) => (
          <div className={`export-row ${f.类型 === '红绿对照' ? 'cross' : 'snap'}`} key={f.文件名}>
            <div className="export-main">
              <span className={`export-type ${f.类型 === '红绿对照' ? 'cross' : 'snap'}`}>{f.类型}</span>
              <a className="export-name" href={f.下载} target="_blank" rel="noreferrer">{f.文件名}</a>
              {!f.存在 && <Badge ok={false} text="文件缺失" />}
            </div>
            <div className="export-meta">
              <span>{f.字节} B</span>
              {f.稳定指纹 && <Fp fp={f.稳定指纹} />}
              {f.红态时间戳 && <span className="ts">红 {f.红态时间戳}</span>}
              {f.绿态时间戳 && <span className="ts">绿 {f.绿态时间戳}</span>}
              {f.时间戳可分 !== undefined && (
                <Badge ok={!!f.时间戳可分} text={f.时间戳可分 ? '时间戳可分' : '时间戳不可分'} />
              )}
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}

function LevelGauge({ level, depth = 32 }) {
  const pct = Math.max(0, Math.min(100, ((Number(level) || 0) / depth) * 100))
  return (
    <div className="gauge-wrap">
      <div className="label">水位柱</div>
      <div className="gauge" aria-hidden="true">
        <div className="gauge-fill" style={{ height: `${pct}%` }} />
      </div>
      <div className="gauge-meta">{level ?? '-'} / {depth}</div>
    </div>
  )
}

export default function App() {
  const [tab, setTab] = useState('队册廊')
  const [busy, setBusy] = useState(false)
  const [flash, setFlash] = useState('')
  const [status, setStatus] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [level, setLevel] = useState(null)
  const [wave, setWave] = useState(null)
  const [limits, setLimits] = useState(null)
  const [synth, setSynth] = useState(null)
  const [drills, setDrills] = useState([])
  const [drillRows, setDrillRows] = useState([])
  const [exportText, setExportText] = useState('')
  const [bundle, setBundle] = useState(null)

  const loadBundle = useCallback(async () => {
    try {
      setBundle(await api('/api/export/bundle'))
    } catch (e) {
      setBundle({ 导出: [], 说明: String(e.message || e) })
    }
  }, [])

  const depthHint = useMemo(() => {
    const last = (wave?.节拍 || []).slice(-1)[0]
    if (!last) return 32
    if (last.深度档 === 0) return 8
    if (last.深度档 === 1) return 16
    return 32
  }, [wave])

  const refreshStatus = useCallback(async () => {
    setStatus(await api('/api/status'))
  }, [])

  const loadTab = useCallback(
    async (name) => {
      setBusy(true)
      setFlash('')
      try {
        if (name === '机况条' || name === '队册廊') await refreshStatus()
        if (name === '队册廊') setCatalog(await api('/api/catalog'))
        if (name === '水位牌' || name === '入队席' || name === '出队席') {
          setLevel(await api('/api/level'))
          setWave(await api('/api/wave'))
        }
        if (name === '波迹屏') setWave(await api('/api/wave'))
        if (name === '综合哨') {
          const r = await api('/api/limits')
          setLimits(r.门槛)
          await loadBundle()
        }
        if (name === '演阵表') {
          const d = await api('/api/drills')
          setDrills(d.演阵 || [])
        }
      } catch (e) {
        setFlash(String(e.message || e))
      } finally {
        setBusy(false)
      }
    },
    [refreshStatus, loadBundle],
  )

  useEffect(() => {
    loadTab(tab)
  }, [tab, loadTab])

  useEffect(() => {
    refreshStatus().catch(() => {})
  }, [refreshStatus])

  async function runSim() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/sim/run', { method: 'POST' })
      const verdict = r.仿真?.可见性 || null
      setLevel({
        水位: r.仿真?.末态水位,
        满: r.仿真?.末态满,
        空: r.仿真?.末态空,
        仿真通过: r.仿真?.通过,
        说明: r.仿真?.日志摘要,
        可见性: verdict,
        轮次指纹: verdict?.指纹 || null,
      })
      setWave({
        节拍: r.仿真?.节拍 || [],
        摘要: r.仿真?.日志摘要,
        通过: r.仿真?.通过,
        可见性: verdict,
        轮次指纹: verdict?.指纹 || null,
      })
      setLimits(r.门槛)
      setFlash(
        r.仿真?.通过 && verdict?.结论 === '绿'
          ? `仿真通过 · FWFT 可见性绿 · ${r.仿真?.耗时毫秒} ms · 指纹 ${String(verdict?.指纹 || '').slice(0, 12)}`
          : `仿真未过 · ${r.仿真?.日志摘要} · 可见性 ${verdict?.结论 || '未知'}`,
      )
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runSynth() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/synth/run', { method: 'POST' })
      setSynth(r.综合)
      setLimits(r.门槛)
      setFlash(r.综合?.通过 ? `综合通过 · 锁存告警 ${r.综合?.锁存告警}` : r.综合?.说明)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runDrill(code) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run', {
        method: 'POST',
        body: JSON.stringify({ 编号: code }),
      })
      setDrillRows((prev) => [r.结果, ...prev].slice(0, 20))
      setLimits(r.门槛)
      setFlash(`${r.结果.标题} · ${r.结果.核对通过 ? '核对通过' : '未过'}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runAllDrills() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run-all', { method: 'POST' })
      setDrillRows(r.明细 || [])
      setLimits(r.门槛)
      setFlash(`整批演阵 · 未过 ${r.未过条数} · 耗时 ${r.耗时毫秒} ms`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function exportSummary() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/export/summary')
      setExportText(r.正文 || '')
      setFlash(r.整包通过 ? '摘要已导出 · 门闩全过' : '摘要已导出 · 仍有门未过')
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  const headCopy = {
    队册廊: '三套环深入册。点开水位牌看柱位，再到波迹屏对节拍。',
    水位牌: '满、空与当前水位。左侧水位柱按最近仿真末态抬升。',
    入队席: '写口激励看水位是否抬升；满时不得再涨。',
    出队席: '读口当拍必须可见队头；本席结论与波迹屏共用 backend.app.contract 同一裁决与指纹。',
    波迹屏: '仿真节拍时间线与同源可见性裁决。深色板只出表格字段，不堆原始数据块。',
    综合哨: '综合锁存门闩与耗时预算；下方七份导出含红绿跨态对照与五份绿态指纹快照。',
    演阵表: '内置满空与水位演阵。跑完再回综合哨核对。',
    机况条: '服务计数、工具链就绪与最近整包轮次/红绿时间戳。确认仿真器、综合器都亮。',
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand-mark">
          <h1>环队</h1>
          <span>同步环形队列观测台</span>
        </div>
        <div className="live-chips">
          <span className={`chip ${status?.仿真器就绪 ? 'on' : 'off'}`}>
            仿真器 {status?.仿真器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className={`chip ${status?.综合器就绪 ? 'on' : 'off'}`}>
            综合器 {status?.综合器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className="chip">仿真 {status?.仿真次数 ?? 0}</span>
          <span className="chip">综合 {status?.综合次数 ?? 0}</span>
        </div>
      </header>

      <div className="workspace">
        <nav className="rail" aria-label="观测面">
          {tabs.map((name) => (
            <button
              key={name}
              type="button"
              className={tab === name ? 'on' : ''}
              onClick={() => setTab(name)}
            >
              {name}
            </button>
          ))}
        </nav>

        <main className="stage">
          <div className="stage-head">
            <div>
              <h2>{tab}</h2>
              <p>{headCopy[tab]}</p>
            </div>
            <div className="ops">
              {(tab === '水位牌' || tab === '入队席' || tab === '出队席' || tab === '波迹屏') && (
                <button className="btn" disabled={busy} onClick={runSim}>跑仿真</button>
              )}
              {tab === '综合哨' && (
                <>
                  <button className="btn" disabled={busy} onClick={runSynth}>跑综合</button>
                  <button className="btn ghost" disabled={busy} onClick={runSim}>跑仿真</button>
                </>
              )}
              {(tab === '波迹屏' || tab === '综合哨') && (
                <button className="btn ghost" disabled={busy} onClick={exportSummary}>导出队况摘要</button>
              )}
              {tab === '演阵表' && (
                <button className="btn" disabled={busy} onClick={runAllDrills}>跑全部演阵</button>
              )}
              <button className="btn ghost" disabled={busy} onClick={() => loadTab(tab)}>刷新本面</button>
            </div>
          </div>

          {tab === '队册廊' && (
            <div className="slot-grid">
              {(catalog?.实例 || []).map((p) => (
                <article className="slot" key={p.编号}>
                  <span className="code">{p.编号}</span>
                  <strong>{p.队名}</strong>
                  <dl>
                    <dt>深度</dt><dd>{p.深度}</dd>
                    <dt>位宽</dt><dd>{p.位宽}</dd>
                    <dt>几乎满线</dt><dd>{p.几乎满线}</dd>
                    <dt>几乎空线</dt><dd>{p.几乎空线}</dd>
                  </dl>
                  <p className="note">{p.说明}</p>
                </article>
              ))}
            </div>
          )}

          {(tab === '水位牌' || tab === '入队席' || tab === '出队席') && (
            <>
              <div className="layout-split">
                <LevelGauge level={level?.水位} depth={depthHint} />
                <div>
                  <div className="meter-row">
                    <div className="meter">
                      <span className="k">水位</span>
                      <span className="v">{level?.水位 ?? '-'}</span>
                    </div>
                    <div className="meter">
                      <span className="k">{tab === '出队席' ? '空' : '满'}</span>
                      <span className="v">{tab === '出队席' ? (level?.空 ?? '-') : (level?.满 ?? '-')}</span>
                    </div>
                    <div className="meter">
                      <span className="k">仿真</span>
                      <span className={`v ${level?.仿真通过 ? 'ok' : 'bad'}`}>
                        {level?.仿真通过 ? '通过' : '未过/未知'}
                      </span>
                    </div>
                  </div>
                  <p className="note">
                    {tab === '入队席' && '对照波迹屏里写使能=是的节拍，核对水位是否按入队上升。'}
                    {tab === '出队席' && '对照波迹屏里读使能=是的节拍，核对水位是否按出队下降；非空当拍队头必须已在 读数据 口。'}
                    {tab === '水位牌' && (level?.说明 || '尚未跑仿真时，打开本面会自动取水位。')}
                  </p>
                </div>
              </div>
              <VerdictCard
                verdict={level?.可见性}
                title={tab === '出队席' ? '出队席 · 读口可见性裁决（与波迹屏同轮同指纹）' : '水位/入队面 · 同源于契约裁决'}
              />
            </>
          )}

          {tab === '波迹屏' && (
            <>
              <VerdictCard verdict={wave?.可见性} title="波迹屏 · 读口可见性裁决（与出队席同轮同指纹）" />
              <p className="note">{wave?.摘要}</p>
              <div className="wave-board">
                <table>
                  <thead>
                    <tr>
                      <th>节拍</th>
                      <th>深度档</th>
                      <th>写</th>
                      <th>写数据</th>
                      <th>读</th>
                      <th>读数据</th>
                      <th>满</th>
                      <th>空</th>
                      <th>水位</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(wave?.节拍 || []).slice(-60).map((r) => (
                      <tr key={`${r.节拍}-${r.深度档}-${r.写数据}-${r.读数据}`}>
                        <td>{r.节拍}</td>
                        <td>{r.深度档}</td>
                        <td>{r.写使能}</td>
                        <td>{r.写数据}</td>
                        <td>{r.读使能}</td>
                        <td>{r.读数据}</td>
                        <td>{r.满}</td>
                        <td>{r.空}</td>
                        <td>{r.水位}</td>
                      </tr>
                    ))}
                    {!(wave?.节拍 || []).length && (
                      <tr><td colSpan={9}>尚未跑仿真，或节拍为空。</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
              {exportText && <div className="export-box">{exportText}</div>}
            </>
          )}

          {tab === '综合哨' && (
            <>
              {synth && (
                <div className="meter-row">
                  <div className="meter">
                    <span className="k">锁存告警</span>
                    <span className={`v ${synth.锁存告警 ? 'bad' : 'ok'}`}>{synth.锁存告警}</span>
                  </div>
                  <div className="meter">
                    <span className="k">综合耗时</span>
                    <span className="v">{synth.耗时毫秒} ms</span>
                  </div>
                </div>
              )}
              <table className="plain-table">
                <thead>
                  <tr>
                    <th>门闩</th>
                    <th>结果</th>
                    <th>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {limits &&
                    Object.entries(limits).map(([k, g]) => (
                      <tr key={k}>
                        <td>{k}</td>
                        <td><Badge ok={!!g.通过} text={g.通过 ? '通过' : '未过'} /></td>
                        <td>{g.说明}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
              <ExportBundle bundle={bundle} onRefresh={loadBundle} busy={busy} />
              {exportText && <div className="export-box">{exportText}</div>}
            </>
          )}

          {tab === '演阵表' && (
            <div className="twin">
              <table className="plain-table">
                <thead>
                  <tr>
                    <th>编号</th>
                    <th>标题</th>
                    <th>期望</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {drills.map((d) => (
                    <tr key={d.编号}>
                      <td>{d.编号}</td>
                      <td>
                        <div>{d.标题}</div>
                        <div className="note">{d.说明}</div>
                      </td>
                      <td>{d.期望}</td>
                      <td>
                        <button className="btn ghost" disabled={busy} onClick={() => runDrill(d.编号)}>
                          跑演阵
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div>
                <h2 style={{ margin: '0 0 0.55rem', fontSize: '1.1rem' }}>最近结果</h2>
                {!drillRows.length && <p className="note">尚未跑演阵。</p>}
                <table className="plain-table">
                  <thead>
                    <tr>
                      <th>编号</th>
                      <th>结果</th>
                      <th>说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    {drillRows.map((r, i) => (
                      <tr key={`${r.编号}-${i}`}>
                        <td>{r.编号}</td>
                        <td><Badge ok={!!r.核对通过} text={r.核对通过 ? '通过' : '未过'} /></td>
                        <td>{r.说明}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === '机况条' && status && (
            <>
              <div className="meter-row">
                <div className="meter"><span className="k">仿真次数</span><span className="v">{status.仿真次数}</span></div>
                <div className="meter"><span className="k">综合次数</span><span className="v">{status.综合次数}</span></div>
                <div className="meter"><span className="k">演阵次数</span><span className="v">{status.演阵次数}</span></div>
                <div className="meter"><span className="k">进程异常</span><span className={`v ${status.进程异常 ? 'bad' : 'ok'}`}>{status.进程异常}</span></div>
                <div className="meter">
                  <span className="k">仿真器</span>
                  <span className={`v ${status.仿真器就绪 ? 'ok' : 'bad'}`}>
                    {status.仿真器就绪 ? '就绪' : '未就绪'}
                  </span>
                </div>
                <div className="meter">
                  <span className="k">综合器</span>
                  <span className={`v ${status.综合器就绪 ? 'ok' : 'bad'}`}>
                    {status.综合器就绪 ? '就绪' : '未就绪'}
                  </span>
                </div>
              </div>
              {status.最近整包 ? (
                <section className="pack-panel">
                  <div className="pack-head">
                    <h3>最近整包 · {status.最近整包.包号}</h3>
                    <Badge ok={!!status.最近整包.整包通过} text={status.最近整包.整包通过 ? '整包通过' : '整包未过'} />
                  </div>
                  <div className="pack-grid">
                    <div><span className="k">生成时间</span><b>{status.最近整包.生成时间}</b></div>
                    <div><span className="k">仿真轮次</span><b>{status.最近整包.仿真轮次}（含红态对照 1）</b></div>
                    <div><span className="k">综合轮次</span><b>{status.最近整包.综合轮次}（与仿真交错）</b></div>
                    <div><span className="k">七份导出</span><b>{status.最近整包.七份导出}</b></div>
                    <div>
                      <span className="k">红绿对照时间戳</span>
                      <b className="ts">
                        红 {status.最近整包.红绿对照?.红态时间戳}　绿 {status.最近整包.红绿对照?.绿态时间戳}
                      </b>
                    </div>
                    <div>
                      <span className="k">时间戳可分</span>
                      <Badge ok={!!status.最近整包.红绿对照?.时间戳可分}
                             text={status.最近整包.红绿对照?.时间戳可分 ? '可分' : '不可分'} />
                    </div>
                  </div>
                  <p className="note">七份导出与绿态指纹在「综合哨」面下载查看；出队席与波迹屏引用同一契约裁决指纹。</p>
                </section>
              ) : (
                <p className="note">尚无整包记录：请在仓库根目录运行 <code>bash verify/run_pack.sh</code>。</p>
              )}
            </>
          )}

          {flash && <p className="flash">{flash}</p>}
        </main>
      </div>
    </div>
  )
}
