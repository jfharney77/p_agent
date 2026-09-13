import { useEffect, useState } from 'react'
import DellHome from './DellHome.jsx'
import Profile from './Profile.jsx'

const DEFAULTS = {
  message: "My laptop won't power on after the update",
  service_tag: 'ABC1234',
  visit_id: 'v-20260814-001',
  begin_date: '2026-07-01',
  end_date: '2026-08-14',
}

const PHASES = {
  queued: 'Queued',
  loading_model: 'Loading the model. A first load can take a few minutes',
  thinking: 'Thinking',
  done: 'Done',
}

function phaseLabel(status) {
  if (!status) return 'Starting'
  if (status.phase === 'calling_tool') return `Calling ${status.tool}`
  return PHASES[status.phase] || status.phase
}

function formatElapsed(seconds) {
  const s = Math.floor(seconds)
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`
}

function modelSummary(health) {
  const model = health.model_status
  const name = health.llm_provider
  if (!model) return `Connected to ${name}.`
  if (model.state === 'ready') {
    return model.load_seconds != null
      ? `Model ready (${name}, loaded in ${formatElapsed(model.load_seconds)}).`
      : `Model ready (${name}).`
  }
  if (model.state === 'loading') {
    return `Loading the model (${name}, ${formatElapsed(model.elapsed)} so far). Runs started now wait for it.`
  }
  return `Model unavailable: ${model.error}`
}

export default function App() {
  const [form, setForm] = useState(DEFAULTS)
  const [health, setHealth] = useState(null)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(false)
  const [showTranscript, setShowTranscript] = useState(false)
  const [activity, setActivity] = useState([])
  const [counters, setCounters] = useState(null)
  const [status, setStatus] = useState(null)
  const [profileVersion, setProfileVersion] = useState(0)

  // Poll health while the model warms up so the hero shows when it is ready.
  const modelState = health?.model_status?.state
  useEffect(() => {
    let timer
    const load = () =>
      fetch('/api/health')
        .then((r) => r.json())
        .then(setHealth)
        .catch(() => setHealth(null))
    load()
    if (modelState === undefined || modelState === 'loading') {
      timer = setInterval(load, 3000)
    }
    return () => clearInterval(timer)
  }, [modelState])

  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value })

  const argsSummary = (args) =>
    Object.entries(args)
      .map(([k, v]) => `${k}=${v}`)
      .join(', ')

  function handleEvent(ev, addLine) {
    if (ev.type === 'status') {
      setStatus(ev)
    } else if (ev.type === 'tool_call') {
      addLine({ kind: 'call', text: `Calling ${ev.name} (${argsSummary(ev.args)})` })
    } else if (ev.type === 'tool_result') {
      addLine(
        ev.rejected
          ? { kind: 'rejected', text: `${ev.name} rejected: ${ev.detail.replace(/^ERROR:\s*/, '')}` }
          : { kind: 'result', text: `${ev.name} returned ${ev.chars.toLocaleString()} characters` }
      )
    } else if (ev.type === 'thinking_done') {
      addLine({ kind: 'result', text: 'Final answer received' })
    } else if (ev.type === 'counters') {
      setCounters(ev)
    } else if (ev.type === 'done') {
      setResult(ev)
      setProfileVersion((v) => v + 1)
    } else if (ev.type === 'error') {
      const err = new Error(ev.detail)
      err.code = ev.code
      throw err
    }
  }

  async function run(e) {
    e.preventDefault()
    setLoading(true)
    setError(null)
    setResult(null)
    setCounters(null)
    setStatus(null)
    setActivity([])
    const addLine = (line) => setActivity((prev) => [...prev, line])
    try {
      const res = await fetch('/api/run/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(form),
      })
      if (res.status === 422) {
        const body = await res.json().catch(() => null)
        const detail = body?.detail?.map?.((d) => d.msg.replace(/^Value error, /, '')).join('; ')
        throw new Error(`Check the session details: ${detail || 'some fields are invalid'}`)
      }
      if (!res.ok || !res.body) throw new Error(`Request failed (${res.status})`)
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const parts = buffer.split('\n\n')
        buffer = parts.pop()
        for (const part of parts) {
          const line = part.trim()
          if (!line.startsWith('data: ')) continue
          handleEvent(JSON.parse(line.slice(6)), addLine)
        }
      }
    } catch (err) {
      setError(
        err.code && err.code.startsWith('model_')
          ? err.message
          : `The agent run failed: ${err.message}. Check logs/agent.log for details, then try again.`
      )
    } finally {
      setLoading(false)
    }
  }

  return (
    <>
      <header className="masthead">
        <div className="masthead-inner">
          <img className="wordmark" src="/dell_logo.png" alt="Dell Technologies" />
          <nav>
            <a href="#">Products</a>
            <a href="#">Solutions</a>
            <a href="#">Services</a>
            <a href="#" className="active">Support</a>
          </nav>
          <span className="utility">Sign In</span>
        </div>
      </header>

      <section className="hero">
        <h1>Personalization Agent</h1>
        <p>
          {health
            ? `${modelSummary(health)} Tools: ${health.tool_source}.`
            : 'The agent service is offline. Start it with scripts/start_all.sh, then reload this page.'}
        </p>
      </section>

      <main>
        <div className="card">
          <h2>Run a support session</h2>
          <form onSubmit={run}>
            <label>
              Customer message
              <textarea value={form.message} onChange={set('message')} rows={3} required />
            </label>
            <div className="row">
              <label>
                Service tag
                <input value={form.service_tag} onChange={set('service_tag')} required />
              </label>
              <label>
                Visit ID
                <input value={form.visit_id} onChange={set('visit_id')} required />
              </label>
              <label>
                Begin date
                <input value={form.begin_date} onChange={set('begin_date')} required />
              </label>
              <label>
                End date
                <input value={form.end_date} onChange={set('end_date')} required />
              </label>
            </div>
            <button type="submit" className="primary" disabled={loading}>
              {loading ? 'Running' : 'Run agent'}
            </button>
          </form>
        </div>

        {(loading || activity.length > 0) && (
          <div className="card">
            <h2>Agent activity</h2>
            {counters && (
              <p className="muted">
                context_store calls: {counters.context_store_calls} · search calls:{' '}
                {counters.search_calls} · done: {String(counters.agent_done)}
              </p>
            )}
            <ul className="activity">
              {activity.map((line, i) => (
                <li key={i} className={line.kind}>
                  <span className="glyph">
                    {line.kind === 'result' ? '✓' : line.kind === 'rejected' ? '✕' : '·'}
                  </span>
                  {line.text}
                </li>
              ))}
              {loading && (
                <li className="pending">
                  {phaseLabel(status)}
                  {status && <span className="elapsed">{formatElapsed(status.elapsed)}</span>}
                </li>
              )}
            </ul>
          </div>
        )}

        {error && <p className="error">{error}</p>}

        <Profile serviceTag={form.service_tag} version={profileVersion} />

        {result && (
          <div className="card">
            <h2>Response</h2>
            <p className="muted">
              context_store calls: {result.context_store_calls} · search calls:{' '}
              {result.search_calls} · done: {String(result.agent_done)}
            </p>
            <div className="response">{result.response}</div>
            <button
              type="button"
              className="secondary"
              onClick={() => setShowTranscript(!showTranscript)}
            >
              {showTranscript ? 'Hide transcript' : 'Show transcript'}
            </button>
            {showTranscript && (
              <ul className="transcript">
                {result.transcript.map((m, i) => (
                  <li key={i}>
                    <span className="role">
                      {m.role}
                      {m.name ? ` — ${m.name}` : ''}
                    </span>
                    {m.tool_calls?.length > 0 && (
                      <span className="muted"> calls {m.tool_calls.map((c) => c.name).join(', ')}</span>
                    )}
                    <pre>{m.content}</pre>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </main>

      <DellHome />
    </>
  )
}
