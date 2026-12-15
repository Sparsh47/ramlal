import { useEffect, useRef, useState } from 'react'
import { Bell, Bot, CalendarDays, ChevronDown, Columns3, FilePenLine, List, Search, X } from 'lucide-react'
import { Company } from './Jobs'
import './pipeline.css'

const stages = ['Saved', 'Applied', 'Interviewing', 'Offer', 'Rejected']

function todayLocal() {
  const now = new Date()
  return [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0'),
  ].join('-')
}

function dateInput(value) {
  return value?.slice(0, 10) || ''
}

function displayDate(value) {
  if (!value) return '—'
  const date = new Date(dateInput(value) + 'T12:00:00')
  return Number.isNaN(date.getTime())
    ? '—'
    : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

function isDue(job, today) {
  return Boolean(job.follow_up && dateInput(job.follow_up) <= today)
}

function StageSelect({ job, onEdit }) {
  return (
    <label className="pipeline-stage-select" data-stage={job.status}>
      <i aria-hidden="true" />
      <span>{job.status}</span>
      <ChevronDown size={12} />
      <select
        value={job.status}
        aria-label={'Stage for ' + job.title}
        onChange={(e) => onEdit(job, { status: e.target.value })}
      >
        {stages.map((stage) => (
          <option key={stage}>{stage}</option>
        ))}
      </select>
    </label>
  )
}

function JobLink({ job, onSelect }) {
  return (
    <button type="button" className="pipeline-job" onClick={() => onSelect(job)}>
      <Company company={job.company} />
      <span>
        <small>{job.company}</small>
        <strong>{job.title}</strong>
      </span>
    </button>
  )
}

function EditButton({ job, edit }) {
  return (
    <button
      className="pipeline-icon"
      type="button"
      onClick={() => edit(job.id)}
      title="Edit tracking details"
      aria-label={'Edit tracking for ' + job.title}
    >
      <FilePenLine size={15} />
    </button>
  )
}

function TrackingEditor({ job, onEdit, close }) {
  const dialog = useRef(null)
  const [note, setNote] = useState(job.notes || '')
  const [follow, setFollow] = useState(dateInput(job.follow_up))
  const [applied, setApplied] = useState(dateInput(job.applied_at))
  // Only write fields changed in this editor so that unrelated updates survive.
  const initial = useRef({ note, follow, applied })
  useEffect(() => {
    const el = dialog.current
    el.showModal()
    return () => el.close()
  }, [])
  function submit(event) {
    event.preventDefault()
    const before = initial.current
    const patch = {
      ...(note !== before.note && { notes: note }),
      ...(follow !== before.follow && { follow_up: follow || null }),
      ...(applied !== before.applied && { applied_at: applied || null }),
    }
    if (Object.keys(patch).length) onEdit(job, patch)
    close()
  }
  return (
    <dialog
      className="pipeline-editor"
      ref={dialog}
      aria-labelledby="tracker-title"
      onCancel={(event) => {
        event.preventDefault()
        close()
      }}
    >
      <form onSubmit={submit}>
        <header>
          <h2 id="tracker-title">Tracking details</h2>
          <button type="button" className="pipeline-icon" aria-label="Close tracking details" onClick={close}>
            <X size={17} />
          </button>
        </header>
        <p>
          {job.title} · {job.company}
        </p>
        <label>
          Private notes
          <textarea
            autoFocus
            rows={5}
            maxLength={20000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        <div className="pipeline-date-fields">
          <label>
            Applied date
            <input type="date" value={applied} onChange={(e) => setApplied(e.target.value)} />
          </label>
          <label>
            Follow-up date
            <input type="date" value={follow} onChange={(e) => setFollow(e.target.value)} />
          </label>
        </div>
        <footer>
          <button type="button" onClick={close}>
            Cancel
          </button>
          <button type="submit">Save changes</button>
        </footer>
      </form>
    </dialog>
  )
}

function FollowUp({ job, today }) {
  if (!job.follow_up) return <>—</>
  const due = isDue(job, today)
  return (
    <span className={'pipeline-follow' + (due ? ' due' : '')}>
      {due ? <Bell size={12} /> : <CalendarDays size={12} />}
      {due && (dateInput(job.follow_up) === today ? 'Due today' : 'Overdue')}
      {dateInput(job.follow_up) !== today && (
        <time dateTime={job.follow_up}>{displayDate(job.follow_up)}</time>
      )}
    </span>
  )
}

export function Pipeline({ jobs, onSelect, onEdit, agentApply, signedIn }) {
  const [view, setView] = useState('Board')
  const [query, setQuery] = useState('')
  const [dueOnly, setDueOnly] = useState(false)
  const [editing, setEditing] = useState(null)
  const [today, setToday] = useState(todayLocal)
  const [draggedStage, setDraggedStage] = useState('')
  useEffect(() => {
    const timer = window.setInterval(() => setToday(todayLocal()), 60000)
    return () => window.clearInterval(timer)
  }, [])
  const dueCount = jobs.filter((job) => isDue(job, today)).length
  const needle = query.trim().toLowerCase()
  const visible = jobs.filter(
    (job) =>
      (!dueOnly || isDue(job, today)) &&
      [job.title, job.company, job.notes, job.status].some((value) => value?.toLowerCase().includes(needle)),
  )
  const activeJob = jobs.find((job) => job.id === editing)

  function drop(event, stage) {
    event.preventDefault()
    setDraggedStage('')
    const id = event.dataTransfer.getData('application/x-pipeline-job')
    const job = jobs.find((item) => String(item.id) === id)
    if (job && job.status !== stage) onEdit(job, { status: stage })
  }

  return (
    <section className="pipeline-view" aria-label="Application pipeline">
      <header className="pipeline-head">
        <div>
          <h1>Application pipeline</h1>
          <span>
            {jobs.length} tracked {jobs.length === 1 ? 'role' : 'roles'}
          </span>
        </div>
        <div className="pipeline-mode" role="group" aria-label="Pipeline view">
          {['Board', 'Table'].map((mode) => (
            <button type="button" key={mode} aria-pressed={view === mode} onClick={() => setView(mode)}>
              {mode === 'Board' ? <Columns3 size={15} /> : <List size={15} />} {mode}
            </button>
          ))}
        </div>
      </header>
      <div className="pipeline-tools">
        <label className="pipeline-find">
          <Search size={15} />
          <input
            className="pipeline-search"
            aria-label="Search pipeline"
            placeholder="Search pipeline…"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <button
          type="button"
          className="pipeline-due-filter"
          aria-pressed={dueOnly}
          onClick={() => setDueOnly(!dueOnly)}
        >
          <Bell size={14} /> Due follow-ups <span>{dueCount}</span>
        </button>
        {signedIn && agentApply && jobs.some((j) => j.status === 'Saved') && (
          <button type="button" className="pipeline-agent" onClick={agentApply}>
            <Bot size={15} /> Apply to saved roles
          </button>
        )}
      </div>
      {view === 'Board' ? (
        <div className="pipeline-board">
          {stages.map((stage) => {
            const cards = visible.filter((job) => job.status === stage)
            return (
              <section
                className={'pipeline-column' + (draggedStage === stage ? ' drag-over' : '')}
                key={stage}
                aria-label={stage + ' stage'}
                data-stage={stage}
                onDragOver={(e) => {
                  if (e.dataTransfer.types.includes('application/x-pipeline-job')) {
                    e.preventDefault()
                    setDraggedStage(stage)
                  }
                }}
                onDragLeave={(e) => {
                  if (!(e.relatedTarget instanceof Node) || !e.currentTarget.contains(e.relatedTarget))
                    setDraggedStage('')
                }}
                onDrop={(e) => drop(e, stage)}
              >
                <h2>
                  <i aria-hidden="true" />
                  {stage}
                  <span>{cards.length}</span>
                </h2>
                {cards.map((job) => (
                  <article
                    className="pipeline-card"
                    key={job.id}
                    draggable
                    onDragStart={(e) => {
                      e.dataTransfer.setData('application/x-pipeline-job', String(job.id))
                      e.dataTransfer.effectAllowed = 'move'
                    }}
                    onDragEnd={() => setDraggedStage('')}
                  >
                    <JobLink job={job} onSelect={onSelect} />
                    {job.applied_at && <p className="pipeline-date">Applied {displayDate(job.applied_at)}</p>}
                    {job.notes && <p className="pipeline-note">{job.notes}</p>}
                    {job.follow_up && <FollowUp job={job} today={today} />}
                    <div className="pipeline-card-actions">
                      <StageSelect job={job} onEdit={onEdit} />
                      <EditButton job={job} edit={setEditing} />
                    </div>
                  </article>
                ))}
                {!cards.length && (
                  <p className="pipeline-no-cards">{needle || dueOnly ? 'No matches' : 'No roles yet'}</p>
                )}
              </section>
            )
          })}
        </div>
      ) : (
        <div className="pipeline-table-wrap">
          <table className="pipeline-table">
            <thead>
              <tr>
                {['Role', 'Stage', 'Applied', 'Follow-up', 'Private notes', 'Edit'].map((label) => (
                  <th scope="col" key={label}>
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visible.map((job) => (
                <tr key={job.id}>
                  <td>
                    <JobLink job={job} onSelect={onSelect} />
                  </td>
                  <td>
                    <StageSelect job={job} onEdit={onEdit} />
                  </td>
                  <td>{displayDate(job.applied_at)}</td>
                  <td>
                    <FollowUp job={job} today={today} />
                  </td>
                  <td>
                    <p className="pipeline-note">{job.notes || '—'}</p>
                  </td>
                  <td>
                    <EditButton job={job} edit={setEditing} />
                  </td>
                </tr>
              ))}
              {!visible.length && (
                <tr>
                  <td colSpan={6} className="pipeline-table-empty">
                    {jobs.length ? 'No roles match these filters.' : 'Save a job to start tracking it here.'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {activeJob && (
        <TrackingEditor key={activeJob.id} job={activeJob} onEdit={onEdit} close={() => setEditing(null)} />
      )}
    </section>
  )
}
