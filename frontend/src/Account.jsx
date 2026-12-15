import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Download,
  FileText,
  LoaderCircle,
  LockKeyhole,
  Plus,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { api } from './api'
import './account.css'

function errorText(error) {
  const detail = error.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join(' ')
  return 'We couldn’t complete that request. Check your connection and try again.'
}

function AccountDialog({ children, title, onClose, busy = false, wide = false }) {
  const ref = useRef(null)
  const closeRef = useRef(onClose)
  const titleId = useId()
  useEffect(() => {
    closeRef.current = busy ? null : onClose
  }, [busy, onClose])
  useEffect(() => {
    const previous = document.activeElement
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const panel = ref.current
    panel.focus()
    function keydown(event) {
      if (event.key === 'Escape' && closeRef.current) {
        event.preventDefault()
        event.stopPropagation()
        closeRef.current()
      }
      if (event.key !== 'Tab') return
      const elements = Array.from(
        panel.querySelectorAll(
          'button:not(:disabled),input:not(:disabled),textarea:not(:disabled),select:not(:disabled),[tabindex="0"]',
        ),
      ).filter((el) => el.getClientRects().length)
      if (!elements.length) {
        event.preventDefault()
        return
      }
      const first = elements[0]
      const last = elements[elements.length - 1]
      if (event.shiftKey && (document.activeElement === first || document.activeElement === panel)) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', keydown, true)
    return () => {
      document.removeEventListener('keydown', keydown, true)
      document.body.style.overflow = previousOverflow
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus()
    }
  }, [])
  return (
    <div className="acct-scrim">
      <section
        ref={ref}
        className={'acct-panel' + (wide ? ' acct-wide' : '')}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <header className="acct-heading">
          <h2 id={titleId}>{title}</h2>
          {onClose && (
            <button
              className="acct-icon"
              aria-label="Close dialog"
              type="button"
              disabled={busy}
              onClick={onClose}
            >
              <X size={18} />
            </button>
          )}
        </header>
        {children}
      </section>
    </div>
  )
}

export function Auth({ onSuccess, onClose }) {
  const [create, setCreate] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')

  async function submit(event) {
    event.preventDefault()
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    try {
      const credentials = { email: email.trim(), password }
      const { data } = create
        ? await api.post('/auth/register', { ...credentials, name: name.trim() })
        : await api.post('/auth/login', credentials)
      onSuccess(data)
    } catch (err) {
      setError(errorText(err))
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  function switchMode(next) {
    if (create === next) return
    setCreate(next)
    setError('')
    setPassword('')
  }

  return (
    <AccountDialog
      title={create ? 'Create your account' : 'Sign in to your workspace'}
      onClose={onClose}
      busy={busy}
    >
      <div className="acct-switch" aria-label="Account access">
        <button type="button" disabled={busy} aria-pressed={!create} onClick={() => switchMode(false)}>
          Sign in
        </button>
        <button type="button" disabled={busy} aria-pressed={create} onClick={() => switchMode(true)}>
          Create account
        </button>
      </div>
      <form className="acct-form" onSubmit={submit}>
        {create && (
          <label>
            Name
            <input
              autoComplete="name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              maxLength={100}
            />
          </label>
        )}
        <label>
          Email
          <input
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete={create ? 'new-password' : 'current-password'}
            minLength={create ? 8 : undefined}
            maxLength={256}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          {create && <small>Use at least 8 characters.</small>}
        </label>
        {error && (
          <div className="acct-error" role="alert">
            {error}
          </div>
        )}
        <button className="acct-primary" disabled={busy} type="submit">
          {busy ? <LoaderCircle size={16} className="acct-spin" /> : <LockKeyhole size={15} />}{' '}
          {create ? 'Create account' : 'Sign in'}
        </button>
      </form>
    </AccountDialog>
  )
}

const listText = (value) => (value || []).join(', ')
const splitList = (value) => [
  ...new Set(
    value
      .split(/[,\n]/)
      .map((item) => item.trim())
      .filter(Boolean),
  ),
]

export function Profile({ user, onUpdate, onClose, onSignOut = undefined }) {
  const [step, setStep] = useState(user.onboarded || !user.resumes?.length ? 1 : 2)
  const [roles, setRoles] = useState(listText(user.preferences?.roles))
  const [locations, setLocations] = useState(listText(user.preferences?.locations))
  const [dealbreakers, setDealbreakers] = useState(listText(user.preferences?.dealbreakers))
  const [remote, setRemote] = useState(user.preferences?.remote || 'any')
  const [label, setLabel] = useState('')
  const [mode, setMode] = useState('file')
  const [file, setFile] = useState(null)
  const [text, setText] = useState('')
  const [adding, setAdding] = useState(!user.resumes?.length)
  const [deleting, setDeleting] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const pending = useRef(false)
  const input = useRef(null)
  const latestUser = useRef(user)
  useLayoutEffect(() => {
    latestUser.current = user
  }, [user])
  const [savingOnboarding, setSavingOnboarding] = useState(false)
  const setup = !user.onboarded
  const resumes = user.resumes || []

  async function run(action) {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await action()
    } catch (err) {
      setError(errorText(err))
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  function upload(event) {
    event.preventDefault()
    if (!label.trim()) {
      setError('Give this version a name.')
      return
    }
    if (mode === 'file' && (!file || file.size > 10 * 1024 * 1024)) {
      setError('Choose a PDF up to 10 MB.')
      return
    }
    if (mode === 'text' && !text.trim()) {
      setError('Paste your resume before saving.')
      return
    }
    void run(async () => {
      const form = new FormData()
      form.append('label', label.trim())
      if (mode === 'file') form.append('file', file)
      else form.append('text', text.trim())
      const { data } = await api.post('/resume', form)
      onUpdate(data.user)
      setAdding(false)
      setLabel('')
      setText('')
      setFile(null)
      if (input.current) input.current.value = ''
      setMessage('Resume saved.')
    })
  }

  function remove(id) {
    void run(async () => {
      const { data } = await api.delete('/resume/' + id)
      onUpdate(data)
      setDeleting(null)
      if (!data.resumes?.length) setAdding(true)
      setMessage('Resume removed.')
    })
  }

  function download(resume) {
    void run(async () => {
      const { data } = await api.get('/resume/' + resume.id, { responseType: 'blob' })
      const url = URL.createObjectURL(data)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = resume.filename || resume.label
      anchor.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 60000)
    })
  }

  function savePreferences(event) {
    event.preventDefault()
    void run(async () => {
      const preferences = {
        roles: splitList(roles),
        locations: splitList(locations),
        remote,
        dealbreakers: splitList(dealbreakers),
      }
      const previous = user.preferences
      onUpdate({ ...user, preferences })
      setSavingOnboarding(setup)
      try {
        const { data } = await api.put('/preferences', preferences)
        const current = latestUser.current
        if (current.id !== user.id) return
        // Preserve independently updated user fields while accepting the server's profile.
        onUpdate({
          ...data,
          ...(current.resumes !== user.resumes && { resumes: current.resumes }),
          ...(current.settings !== user.settings && { settings: current.settings }),
        })
        setMessage('Preferences saved.')
      } catch (err) {
        const current = latestUser.current
        if (current.id === user.id) onUpdate({ ...current, preferences: previous })
        throw err
      } finally {
        setSavingOnboarding(false)
      }
    })
  }

  function changeStep(next) {
    setStep(next)
    setError('')
    setMessage('')
  }

  return (
    <AccountDialog
      wide
      title={setup ? 'Set up your workspace' : 'Profile & preferences'}
      onClose={setup ? null : onClose}
      busy={busy}
    >
      {setup && !savingOnboarding && (
        <ol className="acct-steps" aria-label="Onboarding progress">
          <li aria-current={step === 1 ? 'step' : undefined}>
            <span>{step > 1 ? <Check size={12} /> : '1'}</span>Resume
          </li>
          <li aria-current={step === 2 ? 'step' : undefined}>
            <span>2</span>Preferences
          </li>
        </ol>
      )}
      {(!setup || step === 1) && (
        <section className="acct-section">
          <div className="acct-section-heading">
            <div>
              <h3>Resume versions</h3>
              <p>Add a version for each type of role you want to pursue.</p>
            </div>
            {!adding && (
              <button
                className="acct-secondary"
                type="button"
                disabled={busy}
                onClick={() => setAdding(true)}
              >
                <Plus size={14} /> Add version
              </button>
            )}
          </div>
          {resumes.length > 0 && (
            <ul className="acct-resumes">
              {resumes.map((resume) => (
                <li key={resume.id}>
                  <FileText size={19} className="acct-file-icon" />
                  <div className="acct-filename">
                    <strong>{resume.label}</strong>
                    <small>{resume.filename}</small>
                  </div>
                  {deleting === resume.id ? (
                    <>
                      <button className="acct-danger" disabled={busy} onClick={() => remove(resume.id)}>
                        Remove
                      </button>
                      <button
                        className="acct-icon"
                        aria-label="Cancel removal"
                        disabled={busy}
                        onClick={() => setDeleting(null)}
                      >
                        <X size={15} />
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        className="acct-icon"
                        aria-label={'Download ' + resume.label}
                        disabled={busy}
                        onClick={() => download(resume)}
                      >
                        <Download size={15} />
                      </button>
                      <button
                        className="acct-icon"
                        aria-label={'Remove ' + resume.label}
                        disabled={busy}
                        onClick={() => setDeleting(resume.id)}
                      >
                        <Trash2 size={15} />
                      </button>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
          {adding && (
            <form className="acct-form acct-resume-form" onSubmit={upload}>
              <label>
                Version name
                <input
                  placeholder="e.g. Backend engineering"
                  required
                  maxLength={100}
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                />
              </label>
              <div className="acct-switch" aria-label="Resume format">
                <button type="button" aria-pressed={mode === 'file'} onClick={() => setMode('file')}>
                  <Upload size={14} /> Upload PDF
                </button>
                <button type="button" aria-pressed={mode === 'text'} onClick={() => setMode('text')}>
                  <FileText size={14} /> Paste text
                </button>
              </div>
              {mode === 'file' ? (
                <label>
                  PDF file
                  <input
                    ref={input}
                    type="file"
                    accept=".pdf,application/pdf"
                    required
                    onChange={(e) => setFile(e.target.files?.[0] || null)}
                  />
                </label>
              ) : (
                <label>
                  Resume text
                  <textarea rows={6} required value={text} onChange={(e) => setText(e.target.value)} />
                </label>
              )}
              <div className="acct-actions">
                {resumes.length > 0 && (
                  <button
                    className="acct-secondary"
                    type="button"
                    disabled={busy}
                    onClick={() => setAdding(false)}
                  >
                    Cancel
                  </button>
                )}
                <button className="acct-secondary" type="submit" disabled={busy}>
                  <Plus size={14} /> Save version
                </button>
              </div>
            </form>
          )}
          {setup && (
            <button
              className="acct-primary acct-continue"
              type="button"
              disabled={busy || !resumes.length}
              onClick={() => changeStep(2)}
            >
              Continue <ArrowRight size={15} />
            </button>
          )}
        </section>
      )}
      {savingOnboarding && (
        <div className="acct-message" role="status">
          <Check size={16} /> Setup complete. Saving your matching preferences…
        </div>
      )}
      {!savingOnboarding && (!setup || step === 2) && (
        <section className="acct-section">
          <div className="acct-section-heading">
            <div>
              <h3>Job preferences</h3>
              <p>Separate multiple roles, locations, or dealbreakers with commas.</p>
            </div>
          </div>
          <form className="acct-form" onSubmit={savePreferences}>
            <label>
              Target roles
              <input
                placeholder="Backend engineer, Platform engineer"
                value={roles}
                onChange={(e) => setRoles(e.target.value)}
              />
            </label>
            <div className="acct-grid">
              <label>
                Locations
                <input
                  placeholder="e.g. Bengaluru, London"
                  value={locations}
                  onChange={(e) => setLocations(e.target.value)}
                />
              </label>
              <label>
                Work arrangement
                <select value={remote} onChange={(e) => setRemote(e.target.value)}>
                  <option value="any">Any arrangement</option>
                  <option value="remote">Remote</option>
                  <option value="hybrid">Hybrid</option>
                  <option value="onsite">On-site</option>
                </select>
              </label>
            </div>
            <label>
              Dealbreakers
              <textarea
                placeholder="e.g. Night shifts, frequent travel"
                rows={2}
                value={dealbreakers}
                onChange={(e) => setDealbreakers(e.target.value)}
              />
            </label>
            <div className="acct-actions">
              {setup && (
                <button
                  className="acct-secondary"
                  type="button"
                  disabled={busy}
                  onClick={() => changeStep(1)}
                >
                  <ArrowLeft size={14} /> Back
                </button>
              )}
              <button className="acct-primary" type="submit" disabled={busy}>
                {busy && <LoaderCircle className="acct-spin" size={15} />}{' '}
                {setup ? 'Start matching' : 'Save preferences'}
              </button>
            </div>
          </form>
        </section>
      )}
      {setup && onSignOut && (
        <button className="acct-secondary" type="button" disabled={busy} onClick={() => void run(onSignOut)}>
          Sign out
        </button>
      )}
      {error && (
        <div className="toast" role="alert">
          {error}
        </div>
      )}
      {message && (
        <div className="acct-message" role="status">
          <Check size={14} />
          {message}
        </div>
      )}
    </AccountDialog>
  )
}
