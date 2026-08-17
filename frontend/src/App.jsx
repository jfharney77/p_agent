import { useEffect, useState } from 'react'
import DellHome from './DellHome.jsx'

const DEFAULTS = {
  message: "My laptop won't power on after the update",
  service_tag: 'ABC1234',
  visit_id: 'v-20260814-001',
  begin_date: '2026-07-01',
  end_date: '2026-08-14',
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

  useEffect(() => {
    fetch('/api/health')
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth(null))
  }, [])

  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value })

  const argsSummary = (args) =>
    Object.entries(args)
      .map(([k, v]) => `${k}=${v}`)
      .join(', ')

  function handleEvent(ev, addLine) {
    if (ev.type === 'tool_call') {
      addLine({ kind: 'call', text: `Calling ${ev.name} (${argsSummary(ev.args)})` })
    } else if (ev.type === 'tool_result') {
      addLine(
        ev.rejected
          ? { kind: 'rejected', text: `${ev.name} rejected — already called once this session` }
          : { kind: 'result', text: `${ev.name} returned ${ev.chars.toLocaleString()} characters` }
      )
    } else if (ev.type === 'thinking_done') {
      addLine({ kind: 'result', text: 'Final answer received' })
    } else if (ev.type === 'counters') {
      setCounters(ev)
    } else if (ev.type === 'done') {
      setResult(ev)
    } else if (ev.type === 'error') {
      throw new Error(ev.detail)
    }
  }

  async function run(e) {
    e.preventDefault()
    setLoading(true)
    setError(null)
    setResult(null)
    setCounters(null)
    setActivity([{ kind: 'call', text: 'Waiting for the model — a cold load can take a few minutes' }])
    const addLine = (line) => setActivity((prev) => [...prev, line])
    try {
      const res = await fetch('/api/run/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(form),
      })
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
        `The agent run failed: ${err.message}. Check logs/agent.log for details, then try again.`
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
            ? `Connected — model: ${health.llm_provider}, tools: ${health.tool_source}`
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

        {activity.length > 0 && (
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
              {loading && <li className="pending">Working</li>}
            </ul>
          </div>
        )}

        {error && <p className="error">{error}</p>}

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
