import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowDownWideNarrow,
  Bookmark,
  Check,
  ChevronDown,
  Columns3,
  Command,
  Inbox,
  Keyboard,
  LogOut,
  Palette,
  RefreshCw,
  Search,
  Settings2,
  SlidersHorizontal,
  UserRound,
  X,
} from 'lucide-react'
import { Auth, Profile } from './Account'
import { Appearance } from './Appearance'
import { Commands } from './Commands'
import { Filters } from './Filters'
import { clearFilters, experienceLevel, jobSource } from './jobFilters'
import { Pipeline } from './Pipeline'
import { Detail, JobRow } from './Jobs'
import { api } from './api'
import { useWorkspace } from './useWorkspace'
import { themes } from './themes'
import './App.css'

const pages = ['Inbox', 'Saved', 'Pipeline']
const icons = [Inbox, Bookmark, Columns3]
const sorts = { match: 'Best match', recent: 'Most recent', company: 'Company' }
const dateOf = (job) => new Date(job.posted_at || job.date_found).getTime()
const pipelineStages = ['Saved', 'Applied', 'Interviewing', 'Offer', 'Rejected']

function filterJobs(jobs, page, filters, settings, sort, now) {
  const query = filters.query.trim().toLowerCase()
  const result = jobs.filter((job) => {
    if (page === 'Saved' && job.status !== 'Saved') return false
    if (page === 'Pipeline' && !pipelineStages.includes(job.status)) return false
    if (filters.experience.length && !filters.experience.includes(experienceLevel(job))) return false
    if (filters.status && job.status !== filters.status) return false
    if (job.status === 'Dismissed' && !settings.dismissed && !filters.status) return false
    if ((filters.remote && !job.remote) || job.score < filters.minScore) return false
    if (filters.location && !job.location.toLowerCase().includes(filters.location.toLowerCase())) return false
    const date = dateOf(job)
    if (filters.days && date < now - filters.days * 86400000) return false
    if (filters.from && date < Date.parse(filters.from + 'T00:00:00')) return false
    if (filters.to && date > Date.parse(filters.to + 'T23:59:59.999')) return false
    return (
      !query ||
      [job.title, job.company, job.location, jobSource(job), job.snippet].some((term) =>
        term?.toLowerCase().includes(query),
      )
    )
  })
  if (sort === 'company') return result.sort((a, b) => a.company.localeCompare(b.company))
  if (sort === 'recent') return result.sort((a, b) => dateOf(b) - dateOf(a))
  return result.sort((a, b) => b.score - a.score || dateOf(b) - dateOf(a))
}

function accentStyle(value) {
  if (!value) return {}
  const [r, g, b] = value
    .slice(1)
    .match(/../g)
    .map((channel) => parseInt(channel, 16))
  const bright = 0.299 * r + 0.587 * g + 0.114 * b > 148
  return { '--accent': value, '--accent-ink': bright ? '#151617' : 'white' }
}

function Workspace({ user, setUser }) {
  useEffect(() => {
    if (!user?.id) return
    const interceptor = api.interceptors.request.use(
      (config) => {
        if (!config.headers.has('X-Workspace-Id')) config.headers.set('X-Workspace-Id', String(user.id))
        return config
      },
      undefined,
      { synchronous: true },
    )
    return () => api.interceptors.request.eject(interceptor)
  }, [user?.id])
  const [page, setPage] = useState('Inbox')
  const [filters, setFilters] = useState(clearFilters)
  const [selected, setSelected] = useState(null)
  const [sheet, setSheet] = useState(false)
  const [modal, setModal] = useState('')
  const [dismissal, setDismissal] = useState(null)
  const [toast, setToast] = useState('')
  const { jobs, settings, editSettings, editJob, busy, progress, incoming, reveal, start, reconnecting } =
    useWorkspace(user, setToast, setUser)
  const notify = setToast
  const [sortOverride, setSort] = useState('')
  const [now, setNow] = useState(Date.now)
  const search = useRef(null)
  const list = useRef(null)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60000)
    return () => clearInterval(timer)
  }, [])
  const sort = sortOverride || settings.sort
  const visible = useMemo(
    () => filterJobs(jobs, page, filters, settings, sort, now),
    [jobs, page, filters, settings, sort, now],
  )
  const pipeline = page === 'Pipeline'
  const job = visible.find((item) => item.id === selected) || (pipeline ? null : visible[0])
  const canSave = job && ['Saved', 'New', 'Dismissed'].includes(job.status)
  const today = new Date(now).toLocaleDateString('sv-SE')
  const due = jobs.filter(
    (item) => pipelineStages.includes(item.status) && item.follow_up && item.follow_up <= today,
  ).length
  const dismissed = dismissal && jobs.find((item) => item.id === dismissal.id && item.status === 'Dismissed')
  useEffect(() => {
    if (!dismissal) return
    const timer = setTimeout(() => setDismissal(null), 12000)
    return () => clearTimeout(timer)
  }, [dismissal])
  const filtered = Object.entries(filters).some(
    ([key, value]) => key !== 'query' && (Array.isArray(value) ? value.length : value),
  )
  const close = () => setModal('')
  const show = (name) => setModal(name === modal ? '' : name)

  useEffect(() => {
    if (!toast) return
    const timer = setTimeout(() => setToast(''), 4000)
    return () => clearTimeout(timer)
  }, [toast])
  useEffect(() => {
    if (!['account', 'sort'].includes(modal)) return
    function away(event) {
      if (!event.target.closest('.popover-wrap')) setModal('')
    }
    document.addEventListener('pointerdown', away)
    return () => document.removeEventListener('pointerdown', away)
  }, [modal])
  function navigate(next) {
    setPage(next)
    setSheet(false)
    setSelected(null)
    setFilters(clearFilters)
    setSort('')
    list.current?.scrollTo(0, 0)
    close()
  }
  function change(patch) {
    if (patch.sort) setSort('')
    editSettings(patch.theme && !patch.accent ? { ...patch, accent: '' } : patch)
  }
  function patch(values) {
    if (!job) return
    const index = visible.indexOf(job)
    if (values.status === 'Dismissed') setDismissal(job)
    const moving =
      values.status &&
      (values.status === 'Dismissed' ||
        (page === 'Saved' && values.status !== 'Saved') ||
        (pipeline && !pipelineStages.includes(values.status)))
    if (moving) {
      setSelected(pipeline ? null : (visible[index + 1]?.id ?? visible[index - 1]?.id))
      setSheet(false)
    }
    editJob(job, values)
  }
  function apply() {
    if (!job) return
    window.open(job.url, '_blank', 'noopener,noreferrer')
    if (!job.applied) patch({ status: 'Applied' })
  }
  function move(delta) {
    if (!visible.length) return
    const index = Math.min(visible.length - 1, Math.max(0, visible.indexOf(job) + delta))
    const next = visible[index]
    setSelected(next.id)
    if (pipeline) setSheet(true)
    list.current?.querySelector('[data-id="' + next.id + '"]')?.scrollIntoView({ block: 'nearest' })
  }
  function refresh() {
    if (user) void start()
    else show('auth')
  }
  function agentApply() {
    if (window.confirm('Submit applications for eligible saved jobs using your matching PDFs?'))
      void start('agent')
  }
  function signOut() {
    api
      .post('/auth/logout')
      .then(() => setUser(null))
      .catch(() => notify('Sign out failed. Try again.'))
  }
  const save = () => canSave && patch({ status: job?.status === 'Saved' ? 'New' : 'Saved' })
  const discard = () => patch({ status: job?.status === 'Dismissed' ? 'New' : 'Dismissed' })
  const focus = () => {
    setSheet(false)
    requestAnimationFrame(() => {
      if (pipeline) {
        const input = document.querySelector('input.pipeline-search')
        if (input instanceof HTMLInputElement) input.focus()
      } else search.current?.focus()
    })
  }
  const commands = [
    ...pages.map((name) => ['Go to ' + name, () => navigate(name)]),
    ['Search jobs', focus, '/'],
    ...(canSave ? [[job.status === 'Saved' ? 'Unsave job' : 'Save job', save, 'S']] : []),
    ...(job
      ? [
          [job.status === 'Dismissed' ? 'Restore job' : 'Dismiss job', discard, 'X'],
          ['Open application', apply, 'A'],
        ]
      : []),
    ...(user ? [['Sync jobs', refresh]] : []),
    ...(user?.agent_enabled ? [['Submit eligible saved applications via agent', agentApply]] : []),
    ['Appearance & layout', () => show('appearance')],
    [user ? 'Profile & preferences' : 'Sign in or create account', () => show(user ? 'profile' : 'auth')],
    ['Keyboard shortcuts', () => show('help'), '?'],
    ...themes.map((theme) => ['Theme · ' + theme.name, () => change({ theme: theme.id })]),
  ]
  useEffect(() => {
    function handle(event) {
      if ((user && !user.onboarded) || document.querySelector('dialog.pipeline-editor[open]')) return
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        if (!modal || modal === 'commands') show('commands')
        return
      }
      if (event.key === 'Escape') {
        if (modal) return close()
        if (dismissal) return setDismissal(null)
        if (document.activeElement === search.current) return search.current.blur()
        setSheet(false)
        if (pipeline) setSelected(null)
        return
      }
      if (
        modal ||
        event.target.closest('input,textarea,select,[contenteditable]') ||
        event.ctrlKey ||
        event.altKey ||
        event.metaKey
      )
        return
      const action = {
        j: () => move(1),
        ArrowDown: () => move(1),
        k: () => move(-1),
        ArrowUp: () => move(-1),
        s: save,
        x: discard,
        a: apply,
        '/': focus,
        '?': () => show('help'),
      }[event.key]
      if (typeof action === 'function') {
        event.preventDefault()
        if (!event.repeat || ['j', 'k', 'ArrowUp', 'ArrowDown'].includes(event.key)) action()
      }
    }
    window.addEventListener('keydown', handle)
    return () => window.removeEventListener('keydown', handle)
  })
  return (
    <div
      className="workspace"
      data-theme={settings.theme}
      data-density={settings.density}
      style={{ color: 'var(--text)', ...accentStyle(settings.accent) }}
    >
      <header className="topbar">
        <button className="wordmark" onClick={() => navigate('Inbox')}>
          <i aria-hidden="true">
            <b />
            <b />
            <b />
          </i>
          Ramlal
        </button>
        <nav>
          {pages.map((name, i) => {
            const Icon = icons[i]
            return (
              <button
                key={name}
                onClick={() => navigate(name)}
                aria-current={page === name ? 'page' : undefined}
              >
                <Icon />
                {name}
                {name === 'Pipeline' && due > 0 && (
                  <span className="reminder-count" title="Follow-ups due">
                    {due}
                  </span>
                )}
              </button>
            )
          })}
        </nav>
        <div className="tools">
          <button className="cmd-trigger" onClick={() => show('commands')} aria-label="Command palette">
            <Command /> K
          </button>
          <button
            className="icon-btn help"
            onClick={() => show('help')}
            title="Keyboard shortcuts (?)"
            aria-label="Keyboard shortcuts"
          >
            <Keyboard />
          </button>
          <button
            className="icon-btn"
            onClick={() => show('appearance')}
            title="Appearance & layout"
            aria-label="Appearance & layout"
          >
            <Settings2 />
          </button>
          {user ? (
            <div className="popover-wrap">
              <button className="avatar" onClick={() => show('account')} aria-label="Account">
                {user.name.slice(0, 1).toUpperCase()}
              </button>
              {modal === 'account' && (
                <div className="menu">
                  <strong>{user.email}</strong>
                  <button onClick={() => show('profile')}>
                    <UserRound />
                    Profile & preferences
                  </button>
                  <button onClick={() => show('appearance')}>
                    <Palette />
                    Appearance & layout
                  </button>
                  <button onClick={signOut}>
                    <LogOut />
                    Sign out
                  </button>
                </div>
              )}
            </div>
          ) : (
            <button className="login" onClick={() => show('auth')}>
              <UserRound /> Sign in
            </button>
          )}
        </div>
      </header>
      {pipeline ? (
        <>
          <Pipeline
            jobs={visible}
            signedIn={Boolean(user)}
            onEdit={editJob}
            agentApply={user?.agent_enabled ? agentApply : null}
            onSelect={(item) => {
              setSelected(item.id)
              setSheet(true)
            }}
          />
          {sheet && job && (
            <div
              className="tracker-scrim sheet"
              onClick={(e) => {
                if (e.target === e.currentTarget) {
                  setSheet(false)
                  setSelected(null)
                }
              }}
            >
              <Detail
                key={job.id}
                {...{ job, settings, patch, apply, notify }}
                signedIn={Boolean(user)}
                goBack={() => {
                  setSheet(false)
                  setSelected(null)
                }}
              />
            </div>
          )}
        </>
      ) : (
        <main className={sheet && job ? 'panes sheet' : 'panes'}>
          <section className="feed">
            <header className="feed-head">
              <div className="row">
                <h2>{page === 'Inbox' ? 'Job inbox' : page}</h2>
                <span className="count">{visible.length}</span>
                <div className="popover-wrap sort">
                  <button onClick={() => show('sort')}>
                    <ArrowDownWideNarrow size={15} />
                    {sorts[sort]}
                    <ChevronDown size={13} />
                  </button>
                  {modal === 'sort' && (
                    <div className="menu">
                      {Object.entries(sorts).map(([id, name]) => (
                        <button
                          key={id}
                          onClick={() => {
                            setSort(id)
                            close()
                          }}
                        >
                          {name}
                          {sort === id && <Check />}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
              <div className="row">
                <label className="search">
                  <Search size={16} />
                  <input
                    placeholder="Search jobs, companies…"
                    aria-label="Search jobs"
                    ref={search}
                    value={filters.query}
                    onChange={(e) => setFilters({ ...filters, query: e.target.value })}
                  />
                  {filters.query ? (
                    <button aria-label="Clear search" onClick={() => setFilters({ ...filters, query: '' })}>
                      <X size={15} />
                    </button>
                  ) : (
                    <kbd>/</kbd>
                  )}
                </label>
                <div className="popover-wrap">
                  <button
                    className="filter-open"
                    aria-pressed={Boolean(filtered)}
                    onClick={() => show('filters')}
                  >
                    <SlidersHorizontal size={15} />
                    Filters
                  </button>
                  {modal === 'filters' && (
                    <Filters {...{ filters, setFilters, settings, change, notify }} onClose={close} />
                  )}
                </div>
              </div>
              {filtered && (
                <button className="clear" onClick={() => setFilters(clearFilters)}>
                  Clear filters <X size={14} />
                </button>
              )}
            </header>
            {incoming.length > 0 && (
              <button
                className="fresh-jobs"
                onClick={() => {
                  reveal()
                  navigate('Inbox')
                }}
              >
                {incoming.length} new {incoming.length === 1 ? 'job' : 'jobs'} · Load matches
              </button>
            )}
            <div className="jobs" ref={list}>
              {visible.map((item) => (
                <JobRow
                  job={item}
                  key={item.id}
                  active={job.id === item.id}
                  settings={settings}
                  select={() => {
                    setSelected(item.id)
                    setSheet(true)
                  }}
                />
              ))}
              {!job && (
                <div className="empty">
                  {busy ? 'Loading jobs…' : 'No jobs in this view'}
                  {filtered || filters.query ? (
                    <button onClick={() => setFilters(clearFilters)}>Clear filters</button>
                  ) : (
                    <button onClick={() => (page === 'Inbox' ? refresh() : navigate('Inbox'))}>
                      {page === 'Inbox' ? 'Sync jobs' : 'Go to inbox'}
                    </button>
                  )}
                </div>
              )}
            </div>
          </section>
          {job ? (
            <Detail
              key={job.id}
              {...{ job, settings, patch, apply, notify }}
              signedIn={Boolean(user)}
              goBack={() => setSheet(false)}
            />
          ) : (
            <div className="empty">
              <Inbox size={32} />
              {busy ? 'Finding your matches…' : 'Choose a job to see the details'}
            </div>
          )}
        </main>
      )}
      <footer className="foot">
        {user ? (
          <button onClick={refresh} disabled={busy}>
            <RefreshCw size={14} className={busy ? 'spin' : ''} />
            {reconnecting ? 'Reconnecting…' : progress?.message || (busy ? 'Syncing…' : 'Sync jobs')}
          </button>
        ) : (
          <button onClick={() => show('auth')}>
            <span className="demo-dot" />
            Demo workspace · Sign in for live jobs
          </button>
        )}
        <div className="key-hints">
          <kbd>J</kbd>
          <kbd>K</kbd> Navigate <kbd>S</kbd> Save <kbd>X</kbd> Dismiss <kbd>A</kbd> Apply
          <button onClick={() => show('help')}>
            <kbd>?</kbd> Shortcuts
          </button>
        </div>
      </footer>
      {modal === 'auth' && <Auth onSuccess={setUser} onClose={close} />}
      {user && (modal === 'profile' || !user.onboarded) && (
        <Profile
          user={user}
          onUpdate={(next) => setUser((current) => (current?.id === next.id ? next : current))}
          onClose={user.onboarded ? close : null}
          onSignOut={signOut}
        />
      )}
      {modal === 'appearance' && <Appearance {...{ settings, change }} onClose={close} />}
      {['help', 'commands'].includes(modal) && (
        <Commands help={modal === 'help'} commands={commands} close={close} />
      )}
      {dismissed && (
        <aside className="dismissal" aria-label="Dismissal feedback">
          <div>
            <strong>Job dismissed</strong>
            <button
              onClick={() => {
                editJob(dismissed, { status: dismissal.status })
                setDismissal(null)
              }}
            >
              Undo
            </button>
            <button aria-label="Skip feedback" onClick={() => setDismissal(null)}>
              <X size={15} />
            </button>
          </div>
          <p>Why wasn’t it a fit?</p>
          {['Wrong stack', 'Too senior', 'Low pay', 'Not interested in company'].map((feedback) => (
            <button
              key={feedback}
              onClick={() => {
                editJob(dismissed, { feedback })
                setDismissal(null)
                notify(user ? 'Updating your recommendations…' : 'Feedback saved for this demo')
              }}
            >
              {feedback}
            </button>
          ))}
        </aside>
      )}
      {toast && (
        <div className="toast" role="status">
          {toast}
          <button onClick={() => setToast('')} aria-label="Close message">
            <X size={14} />
          </button>
        </div>
      )}
    </div>
  )
}

export default function App() {
  const [user, setUser] = useState(undefined)
  useEffect(() => {
    const controller = new AbortController()
    api
      .get('/me', { signal: controller.signal })
      .then(({ data }) => setUser(data))
      .catch(() => {
        if (!controller.signal.aborted) setUser(null)
      })
    return () => controller.abort()
  }, [])
  if (user === undefined) return null
  return <Workspace key={user?.id || 'guest'} {...{ user, setUser }} />
}
