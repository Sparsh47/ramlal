import { useEffect, useRef, useState } from 'react'
import { Bell, Copy, FileText, LoaderCircle, Sparkles } from 'lucide-react'
import { api } from './api'
import './tools.css'

// A new job object from a sync or a different session invalidates the draft.
const drafts = new WeakMap()

const sampleBullets = {
  'Design systems': [
    'Worked on a library of reusable components.',
    'Built reusable components for a shared design system.',
  ],
  'Interaction design': [
    'Worked on keyboard navigation.',
    'Designed keyboard interactions for navigating product screens.',
  ],
  Figma: ['Used Figma to design product flows.', 'Mapped product flows in Figma.'],
  Prototyping: [
    'Made clickable prototypes for product workflows.',
    'Prototyped product workflows with interactive screens.',
  ],
  'User research': [
    'Talked to users about navigating the product.',
    'Interviewed users about product navigation.',
  ],
  Accessibility: [
    'Worked on making controls accessible.',
    'Designed accessible controls for keyboard users.',
  ],
  'Data visualization': ['Created charts for dashboards.', 'Visualized dashboard data with charts.'],
  'Usability testing': ['Tested onboarding with users.', 'Ran usability tests on the onboarding flow.'],
}

function sampleDraft(job) {
  const rewrites = job.analysis.matched_skills
    .map((skill) => sampleBullets[skill])
    .filter(Boolean)
    .slice(0, 3)
    .map(([original, rewrite]) => ({ original, rewrite }))
  const example = rewrites[0].rewrite
  const experience = example.charAt(0).toLowerCase() + example.slice(1)
  return {
    rewrites,
    resume_label: job.resume_label,
    outreach:
      'Hi ' +
      job.company +
      ' team,\n\nI’m interested in your ' +
      job.title +
      ' role. I ' +
      experience +
      ' Would it help if I shared a project that shows how I approached that work?',
  }
}

function CopyDraft({ text, label, notify }) {
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      notify(label + ' copied')
    } catch {
      notify('Select the text to copy it manually.')
    }
  }
  return (
    <button className="draft-copy" aria-label={'Copy ' + label.toLowerCase()} onClick={copy}>
      <Copy size={14} /> Copy
    </button>
  )
}

export function Tailor({ job, notify, signedIn }) {
  const [draft, setDraft] = useState(() => drafts.get(job))
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const request = useRef(null)

  useEffect(() => () => request.current?.abort(), [])

  async function generate() {
    const controller = new AbortController()
    request.current = controller
    setLoading(true)
    setError('')
    try {
      const result = signedIn
        ? (await api.post('/jobs/' + job.id + '/tailor', null, { signal: controller.signal })).data
        : sampleDraft(job)
      if (controller.signal.aborted) return
      drafts.set(job, result)
      setDraft(result)
    } catch (error) {
      const message = error.response?.data?.detail
      if (!controller.signal.aborted) {
        setError(typeof message === 'string' ? message : 'Could not prepare drafts. Try again.')
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }

  return (
    <section className="job-tools" aria-busy={loading}>
      <div className="match-label">
        <h3>
          <Sparkles size={17} /> Tailor application
        </h3>
        <span>
          <FileText size={14} />
          {!signedIn && 'Sample résumé · '}
          {draft?.resume_label || job.resume_label}
        </span>
      </div>
      {!draft && (
        <>
          <p>
            Get résumé bullet suggestions and a short introduction for {job.company} based on{' '}
            {signedIn ? 'your matched' : 'the sample'} résumé.
          </p>
          <button className="generate-draft" disabled={loading} onClick={generate}>
            {loading && <LoaderCircle className="spin" size={15} />}
            {loading ? 'Preparing drafts…' : 'Generate drafts'}
          </button>
          {error && <p role="alert">{error}</p>}
        </>
      )}
      {draft && (
        <>
          <h4>Résumé suggestions</h4>
          {draft.rewrites.length ? (
            draft.rewrites.map(({ original, rewrite }, index) => (
              <div className="bullet-suggestion" key={index}>
                <div>
                  <p className="source-bullet">{original}</p>
                  <p>{rewrite}</p>
                </div>
                <CopyDraft text={rewrite} label={'Bullet ' + (index + 1)} notify={notify} />
              </div>
            ))
          ) : (
            <p>There isn’t enough relevant experience in this résumé to suggest a rewrite.</p>
          )}
          <div className="outreach-title">
            <h4>Outreach note</h4>
            <CopyDraft text={draft.outreach} label="Outreach note" notify={notify} />
          </div>
          <p className="draft-message">{draft.outreach}</p>
        </>
      )}
    </section>
  )
}

function reminder(day) {
  const now = new Date()
  const today = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
  if (day === today) return 'Follow up today'
  if (day < today) return 'Follow-up overdue'
  const date = new Date(day + 'T12:00:00').toLocaleDateString(undefined, { dateStyle: 'long' })
  return 'Follow up on ' + date
}

export function Notes({ job, patch }) {
  // Keep only unsent keystrokes locally. After blur, render the optimistic
  // workspace value so a failed save restores the previous note.
  const [draft, setDraft] = useState(null)
  function save() {
    if (draft !== null && draft !== job.notes) patch({ notes: draft })
    setDraft(null)
  }
  return (
    <section className="job-tools">
      <label className="note-field">
        <span>Private notes</span>
        <textarea
          value={draft ?? job.notes ?? ''}
          rows={6}
          maxLength={20000}
          placeholder="Recruiter details, interview questions, next steps…"
          onChange={(event) => setDraft(event.target.value)}
          onBlur={save}
          onKeyDown={(event) => {
            if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
              event.preventDefault()
              event.currentTarget.blur()
            }
          }}
        />
      </label>
      <div className="tracking-dates">
        <label>
          Applied on
          <input
            type="date"
            value={job.applied_at?.slice(0, 10) || ''}
            onChange={(event) => patch({ applied_at: event.target.value || null })}
          />
        </label>
        <label>
          Follow-up date
          <input
            type="date"
            value={job.follow_up || ''}
            onChange={(event) => patch({ follow_up: event.target.value || null })}
          />
        </label>
      </div>
      {job.follow_up && (
        <p className="note-reminder" role="status">
          <Bell size={15} /> {reminder(job.follow_up)}
        </p>
      )}
    </section>
  )
}
