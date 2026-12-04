import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ago, STATUS } from '../api.js'

// Cinematic 3D website generator: new-site form + recent sites (docs/SITE_CONTRACT.md §9).
// Routes (added at integration in main.jsx): /site (this page), /site/:id (SitePage).

export const SITE_TYPES = [
  { id: 'auto', label: '自动', hint: '按主题选网站类型' },
  { id: 'showcase', label: '展示', hint: '产品 / 设备 / 车辆展示：主角模型、部件标注、参数、对比' },
  { id: 'story', label: '叙事', hint: '科普 / 历史 / 原理：场景随章节变化，文字为主线' },
  { id: 'place', label: '漫游', hint: '建筑 / 空间 / 地点：相机穿行一个大场景' },
  { id: 'brand', label: '品牌', hint: '品牌 / 作品集首页：抽象几何、粒子，可以没有模型' },
]
export const siteTypeLabel = (id) => SITE_TYPES.find((t) => t.id === id)?.label || id || '—'

export const SITE_CSS = `
.st-block{margin:18px 0}
.st-block h3{font:600 15px var(--serif);margin:0 0 8px}
.st-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.st-preset{border:1px solid var(--line2);background:var(--card);border-radius:12px;padding:10px;cursor:pointer;text-align:left;display:flex;flex-direction:column;gap:6px}
.st-preset.on{border-color:var(--accent);box-shadow:0 0 0 2px var(--accent-soft)}
.st-preset b{font-size:13px}
.st-preset small{color:var(--ink3);font-size:11px;line-height:1.4}
.st-sw{display:flex;height:26px;border-radius:7px;overflow:hidden;border:1px solid var(--line)}
.st-sw i{flex:1}
.st-sw.auto{align-items:center;justify-content:center;background:repeating-linear-gradient(135deg,#e9e0d4 0 8px,#f3ece2 8px 16px);font-style:normal;font-size:12px;color:var(--ink2)}
.st-models{display:flex;flex-direction:column;gap:6px}
.st-model{display:grid;grid-template-columns:22px 56px 1fr auto auto;gap:10px;align-items:center;border:1px solid var(--line);background:var(--card);border-radius:10px;padding:6px 10px}
.st-model.on{border-color:var(--accent)}
.st-model img,.st-model .st-noimg{width:56px;height:40px;object-fit:cover;border-radius:6px;background:#e9e0d4}
.st-model .st-meta{font-size:12px;color:var(--ink2)}
.st-lic{font-size:11px;padding:1px 7px;border-radius:99px;border:1px solid var(--line2);white-space:nowrap}
.st-lic.ok{color:var(--ok);border-color:var(--ok)}
.st-lic.local{color:var(--warn);border-color:var(--warn)}
.st-lic.no{color:var(--bad);border-color:var(--bad)}
.st-tabs{display:flex;gap:6px;margin:0 0 10px}
.st-tabs button{border:1px solid var(--line2);background:var(--card);border-radius:99px;padding:3px 13px;cursor:pointer;font-size:13px;color:var(--ink2)}
.st-tabs button.on{background:var(--accent);border-color:var(--accent);color:#fff}
.st-form{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.st-form input[type=text],.st-form input[type=number],.st-form input:not([type]),.st-form select{border:1px solid var(--line2);background:#fff;border-radius:8px;padding:5px 9px}
.st-form input.wide{flex:1;min-width:280px}
.st-card{border:1px solid var(--line);background:var(--card);border-radius:12px;padding:12px;margin-top:10px;display:grid;grid-template-columns:160px 1fr;gap:14px}
.st-card img{width:160px;border-radius:8px}
.st-brief{width:100%;min-height:64px;border:1px solid var(--line2);border-radius:10px;padding:8px 10px;background:#fff;margin-top:8px}
.btn.st-go{background:var(--accent);border-color:var(--accent);color:#fff}
.btn.st-go:disabled{opacity:.5;cursor:default}
.st-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}
.st-item{border:1px solid var(--line);background:var(--card);border-radius:12px;padding:12px;text-decoration:none;display:flex;flex-direction:column;gap:4px}
.st-item b{font:600 15px var(--serif)}
`

const SIZE_AXES = [['', '不缩放'], ['length', '长'], ['height', '高'], ['width', '宽'], ['diameter', '直径']]

export function LicensePill({ m }) {
  if (!m) return null
  const cls = m.allowed === false ? 'no' : m.deploy_ok ? 'ok' : 'local'
  const tip = m.allowed === false ? '不允许导入' : m.deploy_ok ? '可以公开部署' : '只能本地预览，部署时会被拦下'
  return <span className={`st-lic ${cls}`} title={m.reason || tip}>{m.license || '许可证未知'}{m.deploy_ok ? '' : m.allowed === false ? ' · 不可导入' : ' · 仅本地'}</span>
}

function SizeFields({ size, setSize }) {
  return (
    <>
      <label className="opt">真实尺寸
        <select value={size.axis} onChange={(e) => setSize({ ...size, axis: e.target.value })}>
          {SIZE_AXES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      {size.axis && <label className="opt"><input type="number" min="0.01" step="0.01" style={{ width: 90 }}
                                                 value={size.value} onChange={(e) => setSize({ ...size, value: e.target.value })} /> 米</label>}
    </>
  )
}
const sizeBody = (s) => (s.axis && +s.value > 0 ? { axis: s.axis, value: +s.value } : null)

function SketchfabImport({ onDone }) {
  const [url, setUrl] = useState('')
  const [info, setInfo] = useState(null)
  const [size, setSize] = useState({ axis: '', value: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const look = async () => {
    setBusy(true); setErr(null); setInfo(null)
    try { setInfo(await api(`/sites/assets/sketchfab/info?url=${encodeURIComponent(url.trim())}`)) } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  const go = async () => {
    setBusy(true); setErr(null)
    try {
      const m = await api('/sites/assets/sketchfab', { method: 'POST', body: JSON.stringify({ url: url.trim(), real_size_m: sizeBody(size) }) })
      setInfo(null); setUrl(''); onDone(m)
    } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  return (
    <div>
      <div className="st-form">
        <input className="wide" value={url} onChange={(e) => setUrl(e.target.value)}
               placeholder="Sketchfab 模型链接，例如 https://sketchfab.com/3d-models/...-<uid>" />
        <button className="btn" disabled={busy || url.trim().length < 10} onClick={look}>查看许可证</button>
      </div>
      {info && (
        <div className="st-card">
          {info.thumbnail ? <img src={info.thumbnail} alt="" /> : <div />}
          <div>
            <b>{info.name}</b> <span className="muted">by {info.author}</span>
            <p style={{ margin: '6px 0' }}><LicensePill m={info} />
              {info.faces ? <span className="muted"> · {info.faces.toLocaleString()} 面</span> : null}
              {info.url && <> · <a href={info.url} target="_blank" rel="noreferrer">在 Sketchfab 查看</a></>}</p>
            {info.reason && <p className="muted">{info.reason}</p>}
            {!info.token && <p className="error">还没有配置 Sketchfab API token（设置或环境变量 SKETCHFAB_TOKEN），不能下载。</p>}
            {info.allowed && info.token && (
              <div className="st-form">
                <SizeFields size={size} setSize={setSize} />
                <button className="btn st-go" disabled={busy} onClick={go}>{busy ? '导入中…' : '下载并导入'}</button>
              </div>
            )}
            <p className="muted" style={{ fontSize: 12 }}>导入后会减面压缩（等于改作），署名里会写明「已修改」。</p>
          </div>
        </div>
      )}
      {err && <div className="error">{err}</div>}
    </div>
  )
}

function LibraryImport({ onDone }) {
  const [rows, setRows] = useState(null)
  const [size, setSize] = useState({ axis: '', value: '' })
  const [license, setLicense] = useState('')
  const [busy, setBusy] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { api('/sites/assets/library').then(setRows).catch((e) => setErr(e.message)) }, [])
  const go = async (id) => {
    setBusy(id); setErr(null)
    try { onDone(await api('/sites/assets/library', { method: 'POST', body: JSON.stringify({ asset_id: id, license, real_size_m: sizeBody(size) }) })) } catch (e) { setErr(e.message) }
    setBusy(null)
  }
  return (
    <div>
      <div className="st-form" style={{ marginBottom: 8 }}>
        <SizeFields size={size} setSize={setSize} />
        <label className="opt">许可证 <input value={license} onChange={(e) => setLicense(e.target.value)} placeholder="例如 CC0" /></label>
      </div>
      {rows && rows.length === 0 && <p className="muted">素材库里还没有 3D 模型。</p>}
      <div className="st-models">
        {(rows || []).map((m) => (
          <div key={m.id} className="st-model">
            <span />
            {m.thumb_url ? <img src={m.thumb_url} alt="" /> : <span className="st-noimg" />}
            <span>{m.name}</span><span />
            <button className="btn" disabled={!!busy} onClick={() => go(m.id)}>{busy === m.id ? '导入中…' : '导入'}</button>
          </div>
        ))}
      </div>
      {err && <div className="error">{err}</div>}
    </div>
  )
}

function UploadImport({ onDone }) {
  const [file, setFile] = useState(null)
  const [license, setLicense] = useState('')
  const [author, setAuthor] = useState('')
  const [size, setSize] = useState({ axis: '', value: '' })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const go = async () => {
    setBusy(true); setErr(null)
    const fd = new FormData()
    fd.append('file', file); fd.append('license', license); fd.append('author', author)
    if (size.axis && +size.value > 0) { fd.append('axis', size.axis); fd.append('value', size.value) }
    try {
      const r = await fetch('/api/sites/assets/upload', { method: 'POST', body: fd })
      const j = await r.json()
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : `${r.status}`)
      setFile(null); onDone(j)
    } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  return (
    <div className="st-form">
      <input type="file" accept=".glb,model/gltf-binary" onChange={(e) => setFile(e.target.files[0] || null)} />
      <label className="opt">许可证 <input value={license} onChange={(e) => setLicense(e.target.value)} placeholder="例如 CC Attribution" /></label>
      <label className="opt">作者 <input value={author} onChange={(e) => setAuthor(e.target.value)} /></label>
      <SizeFields size={size} setSize={setSize} />
      <button className="btn" disabled={!file || busy} onClick={go}>{busy ? '上传中…' : '上传 GLB'}</button>
      {err && <div className="error">{err}</div>}
    </div>
  )
}

function ModelPicker({ picked, setPicked }) {
  const [assets, setAssets] = useState(null)
  const [tab, setTab] = useState('sketchfab')
  const [err, setErr] = useState(null)
  const load = () => api('/sites/assets').then(setAssets).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])
  const toggle = (id) => setPicked((p) => (p.some((x) => x.id === id) ? p.filter((x) => x.id !== id)
    : [...p, { id, role: p.some((x) => x.role === 'hero') ? 'support' : 'hero' }]))
  const setRole = (id, role) => setPicked((p) => p.map((x) => (x.id === id ? { ...x, role } : role === 'hero' && x.role === 'hero' ? { ...x, role: 'support' } : x)))
  const confirmOwner = async (id, confirmed) => {
    try { await api(`/sites/assets/${id}/owner`, { method: 'POST', body: JSON.stringify({ confirmed }) }); load() } catch (e) { setErr(e.message) }
  }
  const added = (m) => { load(); if (m?.id) setPicked((p) => (p.some((x) => x.id === m.id) ? p : [...p, { id: m.id, role: p.some((x) => x.role === 'hero') ? 'support' : 'hero' }])) }
  return (
    <div className="st-block">
      <h3>模型 <span className="muted" style={{ font: '13px var(--sans)' }}>可以不选：只用程序生成的场景</span></h3>
      {assets && assets.length > 0 && (
        <div className="st-models" style={{ marginBottom: 12 }}>
          {assets.map((m) => {
            const sel = picked.find((x) => x.id === m.id)
            return (
              <div key={m.id} className={`st-model ${sel ? 'on' : ''}`}>
                <input type="checkbox" checked={!!sel} onChange={() => toggle(m.id)} aria-label={`选择 ${m.name}`} />
                {m.thumb_url ? <img src={m.thumb_url} alt="" /> : <span className="st-noimg" />}
                <span>
                  <b>{m.name}</b>{m.author && <span className="muted"> · {m.author}</span>}
                  <div className="st-meta">
                    {m.raw?.triangles ? `${m.raw.triangles.toLocaleString()} 三角形` : ''}
                    {m.web?.triangles ? ` → ${m.web.triangles.toLocaleString()}` : ''}
                    {m.real_size_m?.value ? ` · ${m.real_size_m.value} 米` : ''}
                    {m.parts ? ` · ${m.parts} 个部件` : ''}
                  </div>
                  {m.named_parts?.length > 0 && <div className="st-meta" title="视觉标注的部件">{m.named_parts.slice(0, 8).join('、')}</div>}
                  {m.needs_owner && (
                    <label className="st-meta" style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                      <input type="checkbox" checked={!!m.owner_confirmed} onChange={(e) => confirmOwner(m.id, e.target.checked)} />
                      我拥有这个模型的版权（勾选后才能部署）
                    </label>
                  )}
                </span>
                <LicensePill m={m} />
                <select disabled={!sel} value={sel?.role || 'support'} onChange={(e) => setRole(m.id, e.target.value)}>
                  <option value="hero">主角</option><option value="support">配角</option>
                </select>
              </div>
            )
          })}
        </div>
      )}
      {picked.some((x) => assets?.find((m) => m.id === x.id)?.deploy_ok === false) && (
        <p className="muted">选中的模型里有只能本地预览的许可证：网站可以做和预览，但不能部署。</p>
      )}
      <div className="st-tabs" role="tablist">
        {[['sketchfab', 'Sketchfab 链接'], ['library', '素材库'], ['upload', '上传 GLB']].map(([k, l]) => (
          <button key={k} role="tab" className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>
      {tab === 'sketchfab' && <SketchfabImport onDone={added} />}
      {tab === 'library' && <LibraryImport onDone={added} />}
      {tab === 'upload' && <UploadImport onDone={added} />}
      {err && <div className="error">{err}</div>}
    </div>
  )
}

export function PresetSwatch({ palette }) {
  const keys = ['bg', 'ink', 'accent', 'accent2', 'dim']
  return <span className="st-sw">{keys.filter((k) => palette?.[k]).map((k) => <i key={k} style={{ background: palette[k] }} />)}</span>
}

export default function SitesPage() {
  const nav = useNavigate()
  const [topic, setTopic] = useState('')
  const [brief, setBrief] = useState('')
  const [siteType, setSiteType] = useState('auto')
  const [preset, setPreset] = useState('auto')
  const [presets, setPresets] = useState([])
  const [sections, setSections] = useState(6)
  const [sampleReview, setSampleReview] = useState(false)
  const [record, setRecord] = useState(false)
  const [picked, setPicked] = useState([])
  const [sites, setSites] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  useEffect(() => {
    api('/sites/presets').then(setPresets).catch(() => {})
    api('/sites').then(setSites).catch(() => setSites([]))
  }, [])
  const start = async () => {
    if (topic.trim().length < 2) { setErr('先写一个主题'); return }
    setBusy(true); setErr(null)
    try {
      const j = await api('/sites', { method: 'POST', body: JSON.stringify({
        topic: topic.trim(), brief: brief.trim(), site_type: siteType, style_preset: preset,
        sections, sample_review: sampleReview, record, assets: picked }) })
      nav(`/site/${j.id}`)
    } catch (e) { setErr(e.message); setBusy(false) }
  }
  const cur = presets.find((p) => p.id === preset)
  return (
    <div className="page">
      <style>{SITE_CSS}</style>
      <div className="kicker">CINEMATIC 3D WEBSITE</div>
      <h1>把主题，做成一个<span className="accent">滚动的 3D 网站</span>。</h1>
      <p className="sub">写主题和要求，选模型（可以不选）。Opus 5.5 检索事实、规划每一节的镜头和文案，sub-agent 并行写各节，滚动时相机在场景和模型之间运动。产出是纯静态网站，可以预览、录屏，确认后一键部署。</p>

      <div className="composer">
        <textarea value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="网站讲什么？写一个主题" />
        <textarea className="st-brief" value={brief} onChange={(e) => setBrief(e.target.value)}
                  placeholder="补充要求（可选）：受众、重点、必须出现的内容、语气" />
        <div className="row">
          <label className="opt" title={SITE_TYPES.find((t) => t.id === siteType)?.hint}>网站类型
            <select value={siteType} onChange={(e) => setSiteType(e.target.value)}>
              {SITE_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}{t.id === 'auto' ? '（按主题选）' : ''}</option>)}
            </select>
          </label>
          <label className="opt">节数
            <select value={sections} onChange={(e) => setSections(+e.target.value)}>
              {[4, 5, 6, 7, 8, 9, 10].map((n) => <option key={n} value={n}>{n} 节</option>)}
            </select>
          </label>
          <label className="toggle" title="样板节做好后先停下，你看过样张，点「通过」或写意见重做，再并行写其余各节">
            <input type="checkbox" checked={sampleReview} onChange={(e) => setSampleReview(e.target.checked)} /><span />样张需人工确认
          </label>
          <label className="toggle" title="完成后按滚动顺序录一段 1920×1080 MP4，可以导入素材库给讲解视频用">
            <input type="checkbox" checked={record} onChange={(e) => setRecord(e.target.checked)} /><span />完成后录屏
          </label>
          <button className="primary" disabled={busy} onClick={start}>{busy ? '提交中…' : '开始制作'} <span aria-hidden>→</span></button>
        </div>
      </div>
      {err && <div className="error">{err}</div>}

      <div className="st-block">
        <h3>风格 <span className="muted" style={{ font: '13px var(--sans)' }}>{preset === 'auto' ? '自动：按主题和网站类型定' : cur?.name}</span></h3>
        <div className="st-grid" role="radiogroup" aria-label="风格预置">
          <button role="radio" aria-checked={preset === 'auto'} className={`st-preset ${preset === 'auto' ? 'on' : ''}`} onClick={() => setPreset('auto')}>
            <span className="st-sw auto"><em>自动</em></span><b>自动</b><small>按主题挑配色、光线和版式</small>
          </button>
          {presets.map((p) => (
            <button key={p.id} role="radio" aria-checked={preset === p.id} className={`st-preset ${preset === p.id ? 'on' : ''}`}
                    onClick={() => setPreset(p.id)} title={(p.best_for || []).length ? `适合：${p.best_for.join('、')}` : ''}>
              <PresetSwatch palette={p.palette} /><b>{p.name}</b><small>{p.summary}</small>
            </button>
          ))}
        </div>
      </div>

      <ModelPicker picked={picked} setPicked={setPicked} />

      <div className="section-head"><h2>最近的网站</h2></div>
      {sites && sites.length === 0 && <div className="empty">还没有网站。</div>}
      <div className="st-list">
        {(sites || []).map((s) => (
          <Link key={s.id} to={`/site/${s.id}`} className="st-item">
            <b>{s.title || s.topic}</b>
            <span className="muted">{siteTypeLabel(s.site_type_resolved || s.site_type)} · {s.sections} 节 · {ago(s.created)}</span>
            <span><span className={`pill ${s.status}`}>{STATUS[s.status] || s.status}</span>
              {s.deploy?.status === 'done' && <span className="pill done" style={{ marginLeft: 6 }}>已部署</span>}
              {s.local_only && <span className="pill" style={{ marginLeft: 6 }}>仅本地</span>}</span>
          </Link>
        ))}
      </div>
    </div>
  )
}
