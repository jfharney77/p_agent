import { useEffect, useState } from 'react'

const SERVICE_TAG = /^[A-Za-z0-9]{5,7}$/

const label = (name) => name.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())

const formatDate = (iso) =>
  new Date(iso).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })

async function call(url, options) {
  const res = await fetch(url, options)
  if (!res.ok) throw new Error(`Request failed (${res.status})`)
  return res.json()
}

// What the agent retains about this customer, with per-field removal.
export default function Profile({ serviceTag, version }) {
  const [profile, setProfile] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const valid = SERVICE_TAG.test(serviceTag)

  useEffect(() => {
    if (!valid) {
      setProfile(null)
      return
    }
    const timer = setTimeout(() => {
      call(`/api/profile/${serviceTag}`)
        .then((p) => {
          setProfile(p)
          setError(null)
        })
        .catch(() => setError("We couldn't load the saved profile. Check that the agent service is running, then reload."))
    }, 300)
    return () => clearTimeout(timer)
  }, [serviceTag, valid, version])

  async function update(url, failure) {
    setBusy(true)
    try {
      const res = await call(url, { method: 'DELETE' })
      setProfile(res.profile)
      setError(null)
    } catch {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  if (!valid || (!profile && !error)) return null

  return (
    <div className="card">
      <h2>What the agent knows about you</h2>
      {error && <p className="error">{error}</p>}
      {profile && profile.fields.length === 0 && (
        <p className="muted">The agent has not saved anything about service tag {profile.service_tag}.</p>
      )}
      {profile && profile.fields.length > 0 && (
        <>
          <p className="muted">
            Learned from your support history. Kept until {formatDate(profile.expires_at)},{' '}
            {profile.retention_days} days after your last visit. Removed items are not used or saved again.
          </p>
          <ul className="profile">
            {profile.fields.map((f) => (
              <li key={f.name}>
                <span className="profile-name">{label(f.name)}</span>
                <span className="profile-value">{f.value}</span>
                <button
                  type="button"
                  className="link"
                  disabled={busy}
                  onClick={() =>
                    update(
                      `/api/profile/${profile.service_tag}/fields/${f.name}`,
                      `We couldn't remove ${label(f.name).toLowerCase()}. Try again.`
                    )
                  }
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {profile && profile.suppressed.length > 0 && (
        <p className="muted">Not used: {profile.suppressed.map(label).join(', ')}.</p>
      )}
      {profile && (profile.fields.length > 0 || profile.suppressed.length > 0) && (
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() =>
            update(`/api/profile/${profile.service_tag}`, "We couldn't delete your profile. Try again.")
          }
        >
          Delete everything
        </button>
      )}
    </div>
  )
}
