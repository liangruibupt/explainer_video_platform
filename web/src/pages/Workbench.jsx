import { useEffect, useState } from 'react'
import { useNavigate, Link } from 'react-router-dom'
import { api, usePoll, isLive } from '../api.js'
import WorkCard from '../components/WorkCard.jsx'

const QUICK = [
  '为什么天空是蓝色的：瑞利散射原理',
  '用 5 页幻灯片讲清楚 TCP 三次握手',
  '电动车的电池管理系统（BMS）是怎么工作的',
  'Transformer 的注意力机制，一步一步讲',
  '复利的原理，以及为什么越早开始越好',
  '光合作用的两个阶段：光反应和暗反应',
]

const MODES = [
  { id: 'fast', label: '快速', hint: '约 2–3 分钟、约 $1：每段一次 Opus 写绘制代码，按画风统一检查一次' },
  { id: 'fine', label: '精细', hint: '约 11 分钟、约 $3.6：先做样张和设计约定（可人工确认），sub-agent 并行写分镜' },
]
const presetName = (presets, id) => (id === 'auto' ? '自动（按主题挑）'
  : (presets.find((p) => p.id === id) || {}).name || id)

export default function Workbench() {
  const nav = useNavigate()
  const [topic, setTopic] = useState('')
  const [seconds, setSeconds] = useState(60)
  const [ratio, setRatio] = useState('16:9')
  const [captions, setCaptions] = useState(true)
  const [music, setMusic] = useState('synth')
  const [illustrations, setIllustrations] = useState(0)
  const [clips, setClips] = useState(0)
  const [renderer, setRenderer] = useState('html')
  const [sampleReview, setSampleReview] = useState(false)
  const [mode, setMode] = useState('fast')
  const [stylePreset, setStylePreset] = useState('auto')
  const [presets, setPresets] = useState([])
  useEffect(() => { api('/presets').then(setPresets).catch(() => {}) }, [])
  const [musicChoices, setMusicChoices] = useState({ synth: '合成垫乐', none: '无音乐' })
  useEffect(() => { api('/music').then(setMusicChoices).catch(() => {}) }, [])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [jobs] = usePoll(() => api('/jobs'), 4000, (js) => js.some(isLive), [])

  const start = async () => {
    if (topic.trim().length < 2) { setErr('请先写一句想讲的主题'); return }
    setBusy(true); setErr(null)
    try {
      const j = await api('/jobs', {
        method: 'POST',
        body: JSON.stringify({ topic, seconds, ratio, captions, music, illustrations, clips, renderer,
                               ...(renderer === 'html' ? { mode, style_preset: stylePreset } : {}),
                               sample_review: renderer === 'html' && mode === 'fine' && sampleReview }),
      })
      nav(`/jobs/${j.id}`)
    } catch (e) { setErr(e.message); setBusy(false) }
  }

  const recent = (jobs || []).slice(0, 3)
  return (
    <div className="page">
      <div className="kicker">EXPLAINER STUDIO</div>
      <h1>把<span className="accent">原理</span>，讲成一支视频。</h1>
      <p className="sub">写一句主题。Opus 5.5 写分镜和绘制代码，代码逐帧画出画面，配上旁白、逐字字幕、音乐和音效。适合原理讲解、幻灯片式讲解，不做 AI 短剧。</p>

      <div className="composer">
        <textarea value={topic} onChange={(e) => setTopic(e.target.value)}
                  placeholder="想讲清楚什么？例如：为什么飞机能飞起来"
                  onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) start() }} />
        <div className="row">
          <label className="opt">时长
            <select value={seconds} onChange={(e) => setSeconds(+e.target.value)}>
              {[30, 45, 60, 90, 120].map((s) => <option key={s} value={s}>约 {s} 秒</option>)}
            </select>
          </label>
          <label className="opt">画幅
            <select value={ratio} onChange={(e) => setRatio(e.target.value)}>
              <option value="16:9">横屏 16:9</option>
              <option value="9:16">竖屏 9:16</option>
            </select>
          </label>
          <label className="opt">音乐
            <select value={music} onChange={(e) => setMusic(e.target.value)}>
              {Object.entries(musicChoices).map(([k, label]) => (
                <option key={k} value={k}>{label}</option>
              ))}
            </select>
          </label>
          <label className="opt" title="Qwen-Image 生成插图，用在合适的几段；GPU 从 0 启动约 8 分钟，与配音同时进行">AI 插图
            <select value={illustrations} onChange={(e) => setIllustrations(+e.target.value)}>
              <option value={0}>不用</option>
              <option value={2}>最多 2 张</option>
              <option value={4}>最多 4 张</option>
            </select>
          </label>
          <label className="opt" title="MiniMax H3 生成 5 秒实拍感镜头，作为合适段落的动态背景；GPU 从 0 启动约 12 分钟，与配音同时进行">AI 视频镜头
            <select value={clips} onChange={(e) => setClips(+e.target.value)}>
              <option value={0}>不用</option>
              <option value={1}>最多 1 段</option>
              <option value={2}>最多 2 段</option>
            </select>
          </label>
          <label className="opt" title="Remotion：每段用 video-shotcraft 动效卡写成 Remotion 场景，完成后可在动效编辑器里改文字、颜色和时长。3D 白模预演：把带真实尺寸的白模摆进布景，相机和动作卡到旁白的字，每段渲染成独立镜头，适合机械、建筑和过程演示">渲染方式
            <select value={renderer} onChange={(e) => setRenderer(e.target.value)}>
              <option value="html">Canvas 绘制（默认）</option>
              <option value="remotion">Remotion 动效卡（可在编辑器里改）</option>
              <option value="previs3d">3D 白模预演（真实尺寸，按镜头渲染）</option>
            </select>
          </label>
          <label className="toggle">
            <input type="checkbox" checked={captions} onChange={(e) => setCaptions(e.target.checked)} />
            <span />逐字字幕
          </label>
          {renderer === 'html' && mode === 'fine' && (
            <label className="toggle" title="设计样张做好后先停下，你看过样张和设计约定，点「通过」或写意见让它重做，再并行写其余分镜">
              <input type="checkbox" checked={sampleReview} onChange={(e) => setSampleReview(e.target.checked)} />
              <span />样张需人工确认
            </label>
          )}
          <button className="primary" disabled={busy} onClick={start}>
            {busy ? '提交中…' : '开始制作'} <span aria-hidden>→</span>
          </button>
        </div>
      </div>
      {renderer === 'html' && (
        <div className="canvas-opts">
          <div className="mode-row">
            <div className="seg" role="radiogroup" aria-label="Canvas 模式">
              {MODES.map((m) => (
                <button key={m.id} role="radio" aria-checked={mode === m.id}
                        className={mode === m.id ? 'on' : ''} onClick={() => setMode(m.id)}>{m.label}</button>
              ))}
            </div>
            <span className="muted">{MODES.find((m) => m.id === mode).hint}</span>
          </div>
          <div className="preset-head">画风 <span className="muted">{presetName(presets, stylePreset)}</span></div>
          <div className="preset-grid" role="radiogroup" aria-label="画风">
            <button role="radio" aria-checked={stylePreset === 'auto'}
                    className={`preset-card auto ${stylePreset === 'auto' ? 'on' : ''}`}
                    onClick={() => setStylePreset('auto')} title="按主题和分镜自动挑一个画风">
              <span className="thumb"><b>自动</b><small>按主题挑</small></span>
              <span className="name">自动</span>
            </button>
            {presets.map((p) => (
              <button key={p.id} role="radio" aria-checked={stylePreset === p.id}
                      className={`preset-card ${stylePreset === p.id ? 'on' : ''}`}
                      onClick={() => setStylePreset(p.id)} title={`${p.summary}（适合：${(p.best_for || []).join('、')}）`}>
                <span className="thumb">
                  {p.preview ? <img src={p.preview} alt="" loading="lazy" /> : <small>{p.id}</small>}
                </span>
                <span className="name">{p.name}</span>
              </button>
            ))}
          </div>
        </div>
      )}
      {err && <div className="error">{err}</div>}

      <div className="quick">
        <span>快捷开始</span>
        {QUICK.map((q) => <button key={q} className="chip" onClick={() => setTopic(q)}>{q}</button>)}
      </div>
      <p className="hint">一支 60 秒的视频大约需要 3–6 分钟：写分镜、配音、写绘制代码、逐帧渲染、合成。</p>

      <div className="section-head">
        <h2>最近作品</h2>
        <Link to="/works" className="more">查看全部 →</Link>
      </div>
      {recent.length === 0
        ? <div className="empty">还没有作品。写一个主题试试。</div>
        : <div className="grid">{recent.map((j) => <WorkCard key={j.id} job={j} />)}</div>}
    </div>
  )
}
