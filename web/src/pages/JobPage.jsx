import { useEffect, useState } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { api, usePoll, isLive, fileUrl, canvasUrl, STATUS } from '../api.js'
import FeedbackButton from '../components/FeedbackButton.jsx'
import MotionVersions, { versionLive, versionUrl } from '../components/MotionVersions.jsx'
import ShotsTab from './previs/ShotsTab.jsx'
import { papi, withMock, isMockId } from './previs/mock.js'

const GALLERY = 'https://vincentwei1021.github.io/video-shotcraft/'
const cardLabel = (c) => (c === 'fallback/title-card' ? '标题卡（回退）' : c)
const presetLabel = (names, id) => (names[id] ? `${names[id]} ${id}` : id)
const secs = (s) => (s.started && s.ended ? `${Math.round(s.ended - s.started)}s` : '')

// ---------------------------------------------------------------- Canvas sub-agent flow
// research/facts.json, design/style.json + sample.json + sample_*.png, agents/g*.json,
// review/final.json (or global.json), eval/report.json; reloaded whenever the job changes.
const getJson = (id, dir, name) =>
  fetch(canvasUrl(id, dir, name)).then((r) => (r.ok ? r.json() : null)).catch(() => null)

function useCanvas(id, job) {
  const [cv, setCv] = useState(null)
  const on = !!(job?.canvas_agents || job?.fast_extras)  // fine flow, or fast with research/review
  const stamp = job ? `${job.status}:${job.updated}` : ''
  useEffect(() => {
    if (!on) return undefined
    let alive = true
    ;(async () => {
      const idx = await api(`/jobs/${id}/canvas`).catch(() => ({}))
      const has = (dir, name) => (idx[dir] || []).includes(name)
      const groups = (idx.agents || []).filter((n) => /^g\d+\.json$/.test(n))
        .sort((a, b) => parseInt(a.slice(1), 10) - parseInt(b.slice(1), 10))
      const [facts, style, sample, review, evalr, ...agents] = await Promise.all([
        has('research', 'facts.json') ? getJson(id, 'research', 'facts.json') : null,
        has('design', 'style.json') ? getJson(id, 'design', 'style.json') : null,
        has('design', 'sample.json') ? getJson(id, 'design', 'sample.json') : null,
        has('review', 'final.json') ? getJson(id, 'review', 'final.json')
          : has('review', 'global.json') ? getJson(id, 'review', 'global.json') : null,
        has('eval', 'report.json') ? getJson(id, 'eval', 'report.json') : null,
        ...groups.map((n) => getJson(id, 'agents', n)),
      ])
      const stills = (idx.design || []).filter((n) => /^sample_.*\.(png|jpe?g)$/.test(n))
      if (alive) setCv({ facts, style, sample, review, evalr, agents: agents.filter(Boolean), stills })
    })()
    return () => { alive = false }
  }, [id, on, stamp]) // eslint-disable-line react-hooks/exhaustive-deps
  return on ? cv : null
}

function StyleSummary({ style }) {
  if (!style) return null
  const theme = Object.entries(style.theme || {}).filter(([k, v]) => k !== 'font' && typeof v === 'string')
  return (
    <div className="cv-style">
      {theme.length > 0 && (
        <div className="cv-swatches">
          {theme.map(([k, v]) => <span key={k} className="cv-sw"><i style={{ background: v }} />{k} <code>{v}</code></span>)}
        </div>
      )}
      {style.theme?.font && <p className="muted">字体：{style.theme.font}</p>}
      {style.motifs?.length > 0 && (
        <ul className="cv-motifs">
          {style.motifs.map((m) => <li key={m.name}><b>{m.name}</b> <code>{m.helper}</code> {m.desc}</li>)}
        </ul>
      )}
      {style.notes && <p className="muted">{style.notes}</p>}
    </div>
  )
}

function SampleReview({ id, job, cv, onSent }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const send = async (action) => {
    setBusy(true); setErr(null)
    try {
      await api(`/jobs/${id}/sample-review`, { method: 'POST', body: JSON.stringify({ action, note }) })
      setNote(''); onSent()
    } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  const sample = cv?.sample || {}
  const left = 3 - (job.sample_feedback || []).length
  return (
    <div className="panel cv-review">
      <h3>样张待确认</h3>
      <p className="muted">
        样张分镜 {sample.scene || '—'}{sample.reason ? `（${sample.reason}）` : ''}
        {sample.rounds ? ` · 自查 ${sample.rounds} 轮` : ''}。通过后按这份设计约定并行写其余分镜；不满意就写下意见让它重做（还可重做 {Math.max(0, left)} 次）。
      </p>
      <div className="cv-stills">
        {(cv?.stills || []).map((n) => (
          <a key={n} href={`${canvasUrl(id, 'design', n)}?v=${job.updated}`} target="_blank" rel="noreferrer">
            <img src={`${canvasUrl(id, 'design', n)}?v=${job.updated}`} alt={n} className={job.ratio === '9:16' ? 'tall' : ''} />
          </a>
        ))}
        {!cv?.stills?.length && <div className="empty">样张图片还没有生成</div>}
      </div>
      <StyleSummary style={cv?.style} />
      {(job.sample_feedback || []).length > 0 && (
        <ol className="cv-feedback">{job.sample_feedback.map((f, i) => <li key={i}>第 {i + 1} 次意见：{f}</li>)}</ol>
      )}
      <textarea className="cv-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)}
                placeholder="不满意的地方，例如：标题再大一点；配色换成冷色；图示里少放几个字" />
      <div className="actions">
        <button className="btn cv-approve" disabled={busy} onClick={() => send('approve')}>通过</button>
        <button className="btn" disabled={busy || !note.trim() || left <= 0} onClick={() => send('revise')}>带意见重做</button>
      </div>
      {err && <div className="error">{err}</div>}
    </div>
  )
}

function Sources({ facts }) {
  if (!facts) return null
  const seen = new Set()
  const srcs = (facts.facts || []).filter((f) => f.source_url && !seen.has(f.source_url) && seen.add(f.source_url))
  return (
    <div className="panel cv-panel">
      <h3>资料来源</h3>
      {facts.summary && <p className="muted">{facts.summary}</p>}
      {srcs.length > 0
        ? <ol className="cv-sources">
            {srcs.map((f) => (
              <li key={f.source_url}>
                <a href={f.source_url} target="_blank" rel="noreferrer">{f.source_title || f.source_url}</a>
                {f.published && <span className="muted"> · {String(f.published).slice(0, 10)}</span>}
              </li>
            ))}
          </ol>
        : <p className="muted">{facts.searched ? '检索结果里没有可引用的来源。' : '没有联网检索，事实来自模型自身的知识。'}</p>}
      <p className="muted">{(facts.facts || []).length} 条事实{facts.error ? ` · 检索：${facts.error}` : ''}</p>
    </div>
  )
}

const GROUP_STATUS = { done: '完成', partial: '部分完成', failed: '失败', running: '进行中' }

function Groups({ agents }) {
  if (!agents?.length) return null
  return (
    <div className="panel cv-panel">
      <h3>sub-agent 分组</h3>
      <table className="cv-table">
        <thead><tr><th>组</th><th>分镜</th><th>轮次</th><th>状态</th><th>兜底</th></tr></thead>
        <tbody>
          {agents.map((g, k) => {
            const fb = Object.entries(g.scenes || {}).filter(([, v]) => v.fallback).map(([sid]) => sid)
            return (
              <tr key={k}>
                <td>g{k}</td><td>{(g.group || []).join('、')}</td>
                <td>{g.turns ?? '—'} 次调用{g.rounds ? ` · ${g.rounds} 轮` : ''}</td>
                <td>{GROUP_STATUS[g.status] || g.status || '—'}</td>
                <td>{fb.length ? fb.join('、') : '—'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

const KIND = { style_drift: '风格不一致', overlap: '重叠', clipped: '被裁切', empty: '画面空', unreadable: '看不清',
               boundary_jump: '段间跳变', wrong_content: '内容不符', caption_zone: '压字幕区' }

function ReviewIssues({ review }) {
  if (!review) return null
  const issues = review.issues || []
  return (
    <div className="panel cv-panel">
      <h3>统一检查</h3>
      {review.summary && <p className="muted">{review.summary}</p>}
      {review.errors_before > 0 && (
        <p className="muted">发现 {review.errors_before} 个 error，修复 {review.fixed}，剩余 {review.errors_left}</p>
      )}
      {issues.length === 0
        ? <p className="muted">没有问题。</p>
        : <ul className="cv-issues">
            {issues.map((i, k) => (
              <li key={k}>
                <span className={`pill ${i.severity === 'error' ? 'failed' : 'running'}`}>{i.severity}</span>
                <b>{i.scene}</b> {KIND[i.kind] || i.kind}：{i.detail}
                {i.fix && <span className="muted"> → {i.fix}</span>}
                {review.kept?.[i.scene] && <span className="muted"> （保留{review.kept[i.scene] === 'revised' ? '修改后' : '原'}版本）</span>}
              </li>
            ))}
          </ul>}
    </div>
  )
}

const fmt = (v) => (v == null ? '—' : typeof v === 'number' ? (Number.isInteger(v) ? v : v.toFixed(2)) : String(v))

function EvalReport({ evalr }) {
  if (!evalr?.checks?.length) return null
  const ok = evalr.checks.filter((c) => c.ok).length
  return (
    <div className="panel cv-panel">
      <h3>评估测试 <span className={`pill ${evalr.passed ? 'done' : 'failed'}`}>{evalr.passed ? '硬性检查通过' : '有未通过项'}</span></h3>
      <p className="muted">通过 {ok}/{evalr.checks.length} 项</p>
      <table className="cv-table">
        <thead><tr><th>检查项</th><th>结果</th><th>值</th><th>阈值</th><th>说明</th></tr></thead>
        <tbody>
          {evalr.checks.map((c) => (
            <tr key={c.name} className={c.ok ? '' : 'bad'}>
              <td><code>{c.name}</code></td><td>{c.ok ? '✓' : c.ok === false ? '✗' : '—'}</td>
              <td>{fmt(c.value)}</td><td>{fmt(c.threshold)}</td><td>{c.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function JobPage() {
  const { id } = useParams()
  const nav = useNavigate()
  // dev: the mock previs3d job (pages/previs/mocks) answers for its own id until part B lands
  const [job, error, setJob] = usePoll(() => (isMockId(id) ? withMock(() => papi(`/jobs/${id}`), 'job') : api(`/jobs/${id}`)), 2500, isLive, [id])
  const [tab, setTab] = useState('film')
  const [log, setLog] = useState(null)
  // versions (Remotion jobs): v1 = final.mp4, v2+ saved from the motion editor. The selected
  // version drives the main player, the download and which version the editor opens.
  const [vlist] = usePoll(() => api(`/jobs/${id}/versions`), 4000,
                          (vs) => Array.isArray(vs) && vs.some(versionLive), [id])
  const [picked, setPicked] = useState(null)
  const doneVersions = Array.isArray(vlist) ? vlist.filter((v) => v.status === 'done') : []
  const latest = doneVersions.length ? Math.max(...doneVersions.map((v) => v.n)) : 1
  const sel = picked && doneVersions.some((v) => v.n === picked) ? picked : latest
  const cv = useCanvas(id, job)
  const [presetNames, setPresetNames] = useState({})
  useEffect(() => {
    if (!job?.mode) return
    api('/presets').then((rows) => setPresetNames(Object.fromEntries(rows.map((r) => [r.id, r.name]))))
      .catch(() => {})
  }, [job?.mode])

  if (error && !job) return <div className="page"><div className="error">{error}</div></div>
  if (!job) return <div className="page"><p className="sub">加载中…</p></div>

  const remotion = ['remotion', 'previs3d'].includes(job.renderer) // previs3d is a Remotion project too: versions, motion editor
  const previs = job.renderer === 'previs3d'
  const tall = job.ratio === '9:16'
  const showLog = async () => {
    const r = await fetch(fileUrl(id, 'pipeline.log'))
    setLog(r.ok ? (await r.text()).slice(-6000) : '还没有日志')
  }
  const remove = async () => {
    if (!confirm('删除这个作品和它的所有文件？此操作无法撤销。')) return
    await api(`/jobs/${id}`, { method: 'DELETE' })
    nav('/works')
  }
  const remake = async () => {
    const j = await api('/jobs', {
      method: 'POST',
      body: JSON.stringify({ topic: job.topic, seconds: job.seconds, ratio: job.ratio,
                             captions: job.captions, music: job.music,
                             illustrations: job.illustrations || 0, clips: job.clips || 0,
                             renderer: job.renderer || 'html',
                             ...(job.mode ? { mode: job.mode, style_preset: job.style_preset || 'auto',
                                              sample_review: !!job.sample_review } : {}) }),
    })
    nav(`/jobs/${j.id}`)
  }

  return (
    <div className="page">
      <Link to="/works" className="back">← 作品集</Link>
      <div className="job-head">
        <h1 className="h1-sm">{job.topic}</h1>
        <span className={`pill ${job.status}`}>{STATUS[job.status]}</span>
        <span className={`pill mv-renderer ${remotion || previs ? 'remotion' : ''}`}
              title={previs ? '带真实尺寸的 3D 白模，按镜头驱动相机和动作，用 Remotion + three.js 渲染' : remotion ? '每段由 video-shotcraft 动效卡写成 Remotion 场景' : 'Canvas2D 逐帧绘制'}>
          {previs ? '3D 白模预演' : remotion ? 'Remotion 动效卡' : 'Canvas 绘制'}
        </span>
        {job.mode && (
          <span className={`pill mv-mode ${job.mode}`}
                title={job.mode === 'fine' ? '样张与设计约定 + sub-agent 并行写分镜' : job.fast_extras === false ? '旧流程（不检索、不统一检查）' : '每段一次 Opus 写绘制代码 + 统一检查一次'}>
            {job.mode === 'fine' ? '精细' : '快速'}{job.mode === 'fast' && job.fast_extras === false ? '（旧流程）' : ''}
          </span>
        )}
      </div>
      <p className="sub">
        {job.ratio === '9:16' ? '竖屏' : '横屏'} · 约 {job.seconds} 秒 · {job.captions ? '逐字字幕' : '无字幕'} · {({ synth: '合成垫乐', none: '无音乐', guqin: '古琴', ai: 'AI 音乐' })[job.music] || job.music}
        {job.duration ? ` · 成片 ${job.duration} 秒` : ''}
        {job.mode && ` · 画风 ${job.style_preset === 'auto' || !job.style_preset
          ? `自动${job.preset_id ? `（${presetLabel(presetNames, job.preset_id)}）` : ''}`
          : presetLabel(presetNames, job.preset_id || job.style_preset)}`}
      </p>
      {job.music === 'ai' && (job.music_source || job.music_style) && (
        <p className="muted">音乐：{job.music_source || '生成中'}{job.music_style ? ` · 风格「${job.music_style}」` : ''}</p>
      )}

      {previs && (
        <div className="al-tabs" role="tablist" style={{ margin: '0 0 14px' }}>
          <style>{'.al-tabs{display:flex;gap:6px}.al-tabs button{border:1px solid var(--line2);background:var(--card);border-radius:99px;padding:4px 14px;cursor:pointer;font-size:13px;color:var(--ink2)}.al-tabs button.on{background:var(--accent);border-color:var(--accent);color:#fff}'}</style>
          <button role="tab" className={tab === 'film' ? 'on' : ''} onClick={() => setTab('film')}>成片</button>
          <button role="tab" className={tab === 'shots' ? 'on' : ''} onClick={() => setTab('shots')}>镜头</button>
        </div>
      )}
      {previs && tab === 'shots' ? <ShotsTab job={job} /> : (
      <div className="job-grid">
        <div>
          {job.status === 'waiting_review' && (
            <SampleReview id={id} job={job} cv={cv}
                          onSent={() => api(`/jobs/${id}`).then(setJob).catch(() => {})} />
          )}
          {remotion && job.status === 'done' && doneVersions.length > 1 && (
            <div className="mv-pick">
              <span className="muted">版本</span>
              {doneVersions.map((v) => (
                <button key={v.n} className={`chip ${v.n === sel ? 'on' : ''}`}
                        onClick={() => setPicked(v.n)}
                        title={v.n === 1 ? '原片' : v.base ? `基于 v${v.base} 编辑` : '编辑器保存'}>
                  v{v.n}{v.n === 1 ? ' 原片' : ''}{v.n === latest && v.n !== 1 ? ' · 最新' : ''}
                </button>
              ))}
            </div>
          )}
          {job.status === 'done'
            ? <video key={sel} className={`player ${job.ratio === '9:16' ? 'tall' : ''}`}
                     src={remotion && sel !== 1 ? versionUrl(id, sel) : fileUrl(id, 'final.mp4')}
                     poster={fileUrl(id, 'poster.jpg')} controls />
            : job.status === 'waiting_review' ? null
            : <div className={`player waiting ${job.ratio === '9:16' ? 'tall' : ''}`}>
                {job.status === 'failed' ? '制作失败' : job.status === 'waiting_review' ? '样张待确认，确认后继续制作' : '正在制作，完成后在这里播放'}
              </div>}
          {job.status === 'failed' && <pre className="error pre">{job.error}</pre>}
          <div className="actions">
            {job.status === 'done' && (remotion && sel !== 1
              ? <a className="btn" href={versionUrl(id, sel)} download={`v${sel}.mp4`}>下载 v{sel}</a>
              : <a className="btn" href={fileUrl(id, 'final.mp4')} download>下载 MP4</a>)}
            {!isLive(job) && <button className="btn" onClick={remake}>用同一主题重做</button>}
            <button className="btn" onClick={showLog}>查看日志</button>
            {!isLive(job) && <button className="btn danger" onClick={remove}>删除</button>}
            {job.status === 'done' && <FeedbackButton target={{ kind: 'job', id }} />}
            {remotion && job.status === 'done' && (
              <Link className="btn mv-open" to={`/jobs/${id}/edit?version=${sel}`}>
                在动效编辑器中打开 v{sel}
              </Link>
            )}
          </div>
          {log && <pre className="log">{log}</pre>}
          {cv && <>
            <Sources facts={cv.facts} />
            {job.status !== 'waiting_review' && cv.style && (
              <div className="panel cv-panel"><h3>设计约定</h3><StyleSummary style={cv.style} /></div>
            )}
            <Groups agents={cv.agents} />
            <ReviewIssues review={cv.review} />
            <EvalReport evalr={cv.evalr} />
          </>}
          {remotion && job.status === 'done' && (
            <div className="panel mv-versions">
              <h3>版本</h3>
              <p className="muted">v1 是原片；在动效编辑器里每次「保存为新版本」都会渲染一个新版本，原片保留不变。点一个版本，上面的播放器、下载和「在动效编辑器中打开」都会换成它。</p>
              <MotionVersions id={id} list={vlist} selected={sel} onSelect={setPicked} />
            </div>
          )}
        </div>

        <div className="panel">
          <h3>制作步骤</h3>
          <ol className="steps">
            {job.steps.map((s) => (
              <li key={s.key} className={s.status}>
                <i />{s.label}{s.note && <em className="muted"> · {s.note}</em>}
                <span>{s.status === 'skipped' ? '跳过' : secs(s)}</span>
              </li>
            ))}
          </ol>
          {job.scenes?.length > 0 && <>
            <h3>分镜（{job.scenes.length} 段）</h3>
            <ol className="scenes">
              {job.scenes.map((s, i) => (
                <li key={s.id}>
                  <b>{i + 1}. {s.title || s.id}</b>
                  {s.illustration && <span className="pill soon">AI 插图</span>}
                  {s.clip && <span className="pill soon">AI 镜头</span>}
                  {s.frames && <span className="frames">{(s.frames / 30).toFixed(1)}s</span>}
                  {remotion && s.card && (
                    <a className="mv-card" href={GALLERY} target="_blank" rel="noreferrer"
                       title="在 video-shotcraft 镜头卡图库中查看">
                      动效卡 · {cardLabel(s.card)}
                    </a>
                  )}
                  <p>{s.narration}</p>
                </li>
              ))}
            </ol>
          </>}
        </div>
      </div>
      )}
    </div>
  )
}
