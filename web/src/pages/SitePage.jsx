import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, isLive, STATUS, usePoll } from '../api.js'
import { LicensePill, SITE_CSS, siteTypeLabel } from './SitesPage.jsx'

// One site job (docs/SITE_CONTRACT.md §9): steps, sample review, preview, evaluation,
// credits, deploy (with confirmation) and the scroll recording.

const fileUrl = (id, path) => `/api/sites/${id}/files/${path}`
const PAGE_CSS = `
.sp-frame{width:100%;aspect-ratio:16/9;border:1px solid var(--line2);border-radius:12px;background:#111;display:block}
.sp-wait{width:100%;aspect-ratio:16/9;border:1px dashed var(--line2);border-radius:12px;display:grid;place-items:center;color:var(--ink3)}
.sp-stills{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px;margin:8px 0}
.sp-stills img{width:100%;border-radius:8px;border:1px solid var(--line)}
.sp-note{width:100%;min-height:70px;border:1px solid var(--line2);border-radius:10px;padding:8px;background:#fff}
.sp-deploy{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.sp-url{font-family:var(--mono);font-size:12px;word-break:break-all}
.sp-video{width:100%;border-radius:12px;background:#000;margin-top:8px}
`

function secs(s) {
  if (!s.started) return ''
  const t = (s.ended || Date.now() / 1000) - s.started
  return t < 60 ? `${Math.round(t)}s` : `${Math.floor(t / 60)}m${Math.round(t % 60)}s`
}

function SampleReview({ id, job, files, onSent }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const stills = (files?.design || []).filter((n) => /\.(png|jpe?g|webp)$/i.test(n))
  const left = 3 - (job.sample_feedback || []).length
  const send = async (action) => {
    setBusy(true); setErr(null)
    try { await api(`/sites/${id}/sample-review`, { method: 'POST', body: JSON.stringify({ action, note }) }); setNote(''); onSent() } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  return (
    <div className="panel cv-panel">
      <h3>样张待确认</h3>
      <p className="muted">样板节和设计约定已经做好。看过截图后点「通过」继续写其余各节，或写意见让它重做（还能重做 {left} 次）。</p>
      {stills.length > 0
        ? <div className="sp-stills">{stills.map((n) => <a key={n} href={fileUrl(id, `design/${n}`)} target="_blank" rel="noreferrer"><img src={fileUrl(id, `design/${n}`)} alt={n} /></a>)}</div>
        : <p className="muted">没有找到样张截图，可以在下面的预览里看样板节。</p>}
      {(job.sample_feedback || []).length > 0 && <ol className="cv-feedback">{job.sample_feedback.map((f, i) => <li key={i}>第 {i + 1} 次意见：{f}</li>)}</ol>}
      <textarea className="sp-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)}
                placeholder="不满意的地方，例如：模型再大一点；文案栏放右边；灯光更暗" />
      <div className="actions">
        <button className="btn cv-approve" disabled={busy} onClick={() => send('approve')}>通过</button>
        <button className="btn" disabled={busy || !note.trim() || left <= 0} onClick={() => send('revise')}>带意见重做</button>
      </div>
      {err && <div className="error">{err}</div>}
    </div>
  )
}

const fmt = (v) => (v == null ? '—' : typeof v === 'number' ? (Number.isInteger(v) ? v.toLocaleString() : v.toFixed(2)) : String(v))

function EvalReport({ report }) {
  if (!report?.checks?.length) return null
  const ok = report.checks.filter((c) => c.ok).length
  return (
    <div className="panel cv-panel">
      <h3>评估测试 <span className={`pill ${report.passed ? 'done' : 'failed'}`}>{report.passed ? '硬性检查通过' : '有未通过项'}</span></h3>
      <p className="muted">通过 {ok}/{report.checks.length} 项</p>
      <table className="cv-table">
        <thead><tr><th>检查项</th><th>级别</th><th>结果</th><th>值</th><th>阈值</th><th>说明</th></tr></thead>
        <tbody>
          {report.checks.map((c) => (
            <tr key={c.name} className={c.ok === false ? 'bad' : ''}>
              <td><code>{c.name}</code></td><td>{c.level === 'soft' || c.level === 'advice' || c.hard === false ? '建议' : c.level === 'info' ? '参考' : '必须'}</td>
              <td>{c.ok ? '✓' : c.ok === false ? '✗' : '—'}</td>
              <td>{fmt(c.value)}</td><td>{fmt(c.threshold)}</td><td>{c.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Credits({ job }) {
  const rows = job.credits || []
  return (
    <div className="panel cv-panel">
      <h3>许可证与署名 {job.credits_url && <a className="more" href={job.credits_url} target="_blank" rel="noreferrer" style={{ font: '13px var(--sans)' }}>credits.html →</a>}</h3>
      {rows.length === 0
        ? <p className="muted">没有使用外部模型：场景全部由程序生成。</p>
        : <table className="cv-table">
            <thead><tr><th>模型</th><th>作者</th><th>许可证</th><th>署名</th></tr></thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.id} className={m.deploy_ok === false ? 'bad' : ''}>
                  <td>{m.url ? <a href={m.url} target="_blank" rel="noreferrer">{m.name || m.id}</a> : (m.name || m.id)}</td>
                  <td>{m.author_url ? <a href={m.author_url} target="_blank" rel="noreferrer">{m.author}</a> : (m.author || '—')}</td>
                  <td>{m.license_url ? <a href={m.license_url} target="_blank" rel="noreferrer"><LicensePill m={m} /></a> : <LicensePill m={m} />}</td>
                  <td className="muted">{m.attribution || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>}
    </div>
  )
}

function Deploy({ id, job, onChange }) {
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const dep = job.deploy
  const blocked = (job.credits || []).filter((m) => m.deploy_ok !== true)
  const go = async () => {
    const msg = '把这个网站公开部署到你的 AWS 账号？\n\n'
      + '· 上传 dist/ 到 S3 桶 evp-sites-<账号>-us-east-1 的这个网站目录\n'
      + '· 第一次部署会创建这个桶和一个 CloudFront 分发（所有网站共用）\n'
      + '· 部署后任何人都能通过链接访问\n\n确定部署？'
    if (!window.confirm(msg)) return
    setBusy(true); setErr(null)
    try { await api(`/sites/${id}/deploy`, { method: 'POST', body: JSON.stringify({ confirm: true }) }); onChange() } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  return (
    <div className="panel cv-panel">
      <h3>部署</h3>
      {blocked.length > 0 && <p className="error">不能部署：{blocked.map((m) => `${m.name || m.id}（${m.license || '许可证未知'}）`).join('、')} 的许可证不允许公开部署，只能本地预览。</p>}
      {dep?.status === 'done' && <p>已部署：<a className="sp-url" href={dep.url} target="_blank" rel="noreferrer">{dep.url}</a><br />
        <span className="muted">{dep.files} 个文件 · {(dep.bytes / 1e6).toFixed(1)} MB · CloudFront 刷新需要几分钟{dep.bucket_created ? '；新分发第一次生效约 5–15 分钟' : ''}</span></p>}
      {dep?.status === 'failed' && <p className="error">部署失败：{dep.error}</p>}
      <div className="sp-deploy">
        <button className="btn st-go" disabled={busy || job.status !== 'done' || blocked.length > 0 || dep?.status === 'running'} onClick={go}>
          {dep?.status === 'running' ? '部署中…' : dep?.status === 'done' ? '重新部署' : '部署到 S3 + CloudFront'}
        </button>
        <span className="muted">需要你确认后才会创建或改动 AWS 资源。</span>
      </div>
      {err && <div className="error">{err}</div>}
    </div>
  )
}

function Record({ id, job, onChange }) {
  const [seconds, setSeconds] = useState(job.record_seconds || 30)
  const [lib, setLib] = useState(false)
  const [err, setErr] = useState(null)
  const st = (job.steps || []).find((s) => s.key === 'record') || {}
  const go = async () => {
    setErr(null)
    try { await api(`/sites/${id}/record`, { method: 'POST', body: JSON.stringify({ seconds, to_library: lib }) }); onChange() } catch (e) { setErr(e.message) }
  }
  return (
    <div className="panel cv-panel">
      <h3>滚动录屏</h3>
      <p className="muted">按滚动顺序逐帧渲染，1920×1080、30 fps。软件渲染较慢，30 秒约需几分钟。</p>
      <div className="sp-deploy">
        <label className="opt">时长
          <select value={seconds} onChange={(e) => setSeconds(+e.target.value)}>
            {[15, 30, 45, 60, 90].map((s) => <option key={s} value={s}>{s} 秒</option>)}
          </select>
        </label>
        <label className="toggle"><input type="checkbox" checked={lib} onChange={(e) => setLib(e.target.checked)} /><span />导入素材库</label>
        <button className="btn" disabled={job.status !== 'done' || st.status === 'running'} onClick={go}>
          {st.status === 'running' ? '录屏中…' : job.recorded ? '重新录屏' : '录屏'}
        </button>
        {st.note && <span className="muted">{st.note}</span>}
      </div>
      {job.recorded && st.status !== 'running' && <>
        <video className="sp-video" src={`${fileUrl(id, 'record.mp4')}?t=${job.recorded.at}`} controls />
        <a className="btn" href={fileUrl(id, 'record.mp4')} download>下载 MP4</a>
        {job.recorded.library_id && <span className="muted"> 已导入素材库</span>}
      </>}
      {err && <div className="error">{err}</div>}
    </div>
  )
}

export default function SitePage() {
  const { id } = useParams()
  const nav = useNavigate()
  const busyExtra = (j) => isLive(j) || j?.deploy?.status === 'running' || (j?.steps || []).some((s) => s.key === 'record' && s.status === 'running')
  const [job, error, setJob] = usePoll(() => api(`/sites/${id}`), 2500, busyExtra, [id])
  const [files, setFiles] = useState(null)
  const [report, setReport] = useState(null)
  const [log, setLog] = useState(null)
  const [frameKey, setFrameKey] = useState(0)
  const refresh = () => api(`/sites/${id}`).then(setJob).catch(() => {})
  const stamp = job ? `${job.status}-${(job.steps || []).filter((s) => s.status === 'done').length}` : ''
  useEffect(() => {
    if (!job) return
    api(`/sites/${id}/files`).then(setFiles).catch(() => {})
    if ((job.steps || []).some((s) => s.key === 'evaluate' && ['done', 'failed'].includes(s.status))) {
      api(`/sites/${id}/files/eval/report.json`).then(setReport).catch(() => setReport(null))
    }
  }, [id, stamp]) // eslint-disable-line react-hooks/exhaustive-deps

  if (error && !job) return <div className="page"><div className="error">{error}</div></div>
  if (!job) return <div className="page"><p className="sub">加载中…</p></div>

  const showLog = async () => {
    const r = await fetch(fileUrl(id, 'pipeline.log'))
    setLog(r.ok ? (await r.text()).slice(-6000) : '还没有日志')
  }
  const remove = async () => {
    if (!window.confirm('删除这个网站和它的所有本地文件？已部署到 S3 的文件不会被删除。此操作无法撤销。')) return
    await api(`/sites/${id}`, { method: 'DELETE' })
    nav('/site')
  }
  const remake = async () => {
    const j = await api('/sites', { method: 'POST', body: JSON.stringify({
      topic: job.topic, brief: job.brief, site_type: job.site_type, style_preset: job.style_preset,
      sections: job.sections, assets: job.assets, sample_review: job.sample_review, record: job.record }) })
    nav(`/site/${j.id}`)
  }
  const type = job.site_type === 'auto'
    ? `自动${job.site_type_resolved ? `（${siteTypeLabel(job.site_type_resolved)}）` : ''}` : siteTypeLabel(job.site_type)

  return (
    <div className="page">
      <style>{SITE_CSS + PAGE_CSS}</style>
      <Link to="/site" className="back">← 3D 网站</Link>
      <div className="job-head">
        <h1 className="h1-sm">{job.title || job.topic}</h1>
        <span className={`pill ${job.status}`}>{STATUS[job.status] || job.status}</span>
        {job.local_only && <span className="pill" title="使用了只能本地预览的模型，或制作时选了仅本地">仅本地</span>}
      </div>
      <p className="sub">
        {job.title && job.title !== job.topic ? `${job.topic} · ` : ''}{type} · {job.sections} 节 · 风格 {job.style_preset === 'auto' ? `自动${job.preset_id ? `（${job.preset_id}）` : ''}` : job.style_preset}
        {' · '}{(job.assets || []).length ? `${job.assets.length} 个模型` : '程序化场景'}
        {job.dist ? ` · ${job.dist.files} 个文件 ${(job.dist.bytes / 1e6).toFixed(1)} MB` : ''}
      </p>

      <div className="job-grid">
        <div>
          {job.status === 'waiting_review' && <SampleReview id={id} job={job} files={files} onSent={refresh} />}
          {job.preview_url
            ? <>
                <iframe key={frameKey} className="sp-frame" src={job.preview_url} title="网站预览" />
                <div className="actions">
                  <a className="btn" href={job.preview_url} target="_blank" rel="noreferrer">新窗口打开</a>
                  <button className="btn" onClick={() => setFrameKey((k) => k + 1)}>重新加载</button>
                </div>
              </>
            : job.status === 'waiting_review' ? null
            : <div className="sp-wait">{job.status === 'failed' ? '制作失败' : '正在制作，打包后在这里预览'}</div>}
          {job.status === 'failed' && <pre className="error pre">{job.error}</pre>}
          <div className="actions">
            {!isLive(job) && <button className="btn" onClick={remake}>用同样的设置重做</button>}
            <button className="btn" onClick={showLog}>查看日志</button>
            {!busyExtra(job) && <button className="btn danger" onClick={remove}>删除</button>}
          </div>
          {log && <pre className="log">{log}</pre>}
          <EvalReport report={report} />
          {job.eval?.error && <p className="error">评估出错：{job.eval.error}</p>}
          <Credits job={job} />
          {job.status === 'done' && <Deploy id={id} job={job} onChange={refresh} />}
          {job.status === 'done' && <Record id={id} job={job} onChange={refresh} />}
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
          {job.brief && <><h3>要求</h3><p className="muted" style={{ whiteSpace: 'pre-wrap' }}>{job.brief}</p></>}
        </div>
      </div>
    </div>
  )
}
