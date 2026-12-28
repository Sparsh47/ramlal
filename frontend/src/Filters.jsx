import { useEffect, useRef, useState } from 'react'
import { BookmarkPlus, CalendarDays, Check, ChevronDown, MapPin, Minus, Plus, X } from 'lucide-react'
import { Action, DateField, Field, Form, Picker, TextBox, Toggle } from './Controls'
import { boardNames, clearFilters, normalizeFilters, scoreCutoff } from './jobFilters'
import './filters.css'

const statuses = [['', 'Any status'], 'New', 'Saved', 'Applied', 'Interviewing', 'Offer', 'Rejected', 'Dismissed']
const periods = [[0, 'Any time'], [1, '24h'], [7, '7d'], [30, '30d']]
const visas = [['', 'Any policy'], ['yes', 'Offered'], ['no', 'Unavailable'], ['unknown', 'Not stated']]
const contracts = [['', 'Any type'], ['full', 'Full-time'], ['part', 'Part-time'], ['contract', 'Contract'], ['intern', 'Internship']]
const payOptions = [['', 'Any salary'], ['listed', 'Pay disclosed'], ['minimum', 'Set minimum']]

export function Filters({ inbox, jobs, filters, setFilters, settings, change, onClose, notify }) {
  const panel = useRef(null)
  const [draft, setDraft] = useState(() => normalizeFilters(filters))
  const [range, setRange] = useState(Boolean(filters.from || filters.to))
  const [saving, setSaving] = useState(false)
  const [name, setName] = useState('')
  const [expanded, setExpanded] = useState(Boolean(draft.boards.length))
  const presets = Array.isArray(settings.presets) ? settings.presets : []
  const boards = [...new Set([...jobs.flatMap(boardNames), ...draft.boards])].sort()
  const baseline = inbox ? scoreCutoff : 0
  const score = Math.max(baseline, draft.minScore)
  const invalidDates = draft.from && draft.to && draft.from > draft.to
  const invalidPay = draft.pay === 'minimum' && !(Number(draft.amount) > 0)

  useEffect(() => {
    const wrapper = panel.current.parentElement
    function outside(event) {
      if (!wrapper.contains(event.target)) onClose()
    }
    function escape(event) {
      if (event.key === 'Escape' && !panel.current?.querySelector('.ui-pop:popover-open')) {
        event.preventDefault()
        event.stopPropagation()
        wrapper.querySelector('button')?.focus()
        onClose()
      }
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    document.addEventListener('keydown', escape, true)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      document.removeEventListener('keydown', escape, true)
    }
  }, [onClose])

  function edit(patch) {
    setDraft(current => ({ ...current, ...patch }))
  }
  function apply(values) {
    setFilters(normalizeFilters(values))
    onClose()
  }
  function submit(event) {
    event.preventDefault()
    if (invalidDates || invalidPay) return
    if (saving) {
      const title = name.trim()
      if (!title) return
      if (presets.some(preset => preset.name.toLowerCase() === title.toLowerCase())) {
        notify('That filter name is already in use')
        return
      }
      // Older backend releases validate saved preset keys strictly.
      const filters = { ...draft }
      if (!filters.recentMatches) delete filters.recentMatches
      change({ presets: [...presets, { name: title, filters }] })
    }
    apply(draft)
  }
  function choice(key, label, options) {
    return <div className="job-filter-row">
      {label}
      <Picker label={label} value={draft[key]} options={options}
        onPick={value => edit({ [key]: value, ...(key === 'pay' ? { amount: '' } : {}) })} />
    </div>
  }

  return (
    <Form className="job-filters" ref={panel} onSubmit={submit} role="dialog" aria-label="Filter jobs">
      <div className="job-filters-header">
        <strong>Filters</strong>
        <Action onClick={() => apply(clearFilters)}>Clear all</Action>
        <Action onClick={onClose} aria-label="Close filters"><X size={16} /></Action>
      </div>
      {presets.length > 0 && (
        <div className="job-filter-presets" aria-label="Saved filters">
          {presets.map(preset => (
            <Action key={preset.name} title={preset.name} onClick={() => apply(preset.filters)}>{preset.name}</Action>
          ))}
        </div>
      )}
      <div role="group" aria-label="Job boards">
        <Action className="board-expand" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          Job boards <span>{draft.boards.length ? draft.boards.length + ' selected' : 'All boards'}</span>
          <ChevronDown size={15} />
        </Action>
        {expanded && <div className="board-options">
          {boards.map(board => {
            const active = draft.boards.includes(board)
            return <Action key={board} aria-pressed={active} onClick={() => edit({
              boards: active ? draft.boards.filter(b => b !== board) : [...draft.boards, board],
            })}>
              {active && <Check size={13} />}{board}
            </Action>
          })}
          {!boards.length && <small>Boards appear when your first matches arrive.</small>}
        </div>}
      </div>
      {choice('visa', 'Visa sponsorship', visas)}
      {choice('pay', 'Salary', payOptions)}
      {draft.pay === 'minimum' && (
        <div className="salary-options">
          <Picker label="Currency" value={draft.currency} options={['USD','INR','EUR','GBP','CAD','AUD']} onPick={currency => edit({ currency })} />
          <TextBox aria-label="Minimum salary" inputMode="numeric" value={draft.amount} placeholder="Amount"
            onChange={e => edit({ amount: e.target.value.replace(/\D/g,'').slice(0,10) })} />
          <Picker label="Pay period" value={draft.period} options={[['year','Year'],['month','Month'],['hour','Hour']]} onPick={period => edit({ period })} />
          <small>Includes ranges reaching your minimum in this currency and period.</small>
        </div>
      )}
      {choice('employment', 'Job type', contracts)}
      <Field className="job-filter-location">
        Location
        <span><MapPin size={15} />
          <TextBox maxLength={500} placeholder="City, region or country" value={draft.location}
            onChange={e => edit({ location: e.target.value })} />
        </span>
      </Field>
      <div className="job-filter-row">Remote only
        <Toggle label="Remote only" checked={draft.remote} onToggle={remote => edit({ remote })} />
      </div>
      <div className="job-filter-row">Matched in the last 24h
        <Toggle label="Matched in the last 24h" checked={draft.recentMatches} onToggle={recentMatches => edit({ recentMatches })} />
      </div>
      <div className="job-filter-row">Hide stale jobs and reposts
        <Toggle label="Hide stale jobs and reposts" checked={draft.fresh} onToggle={fresh => edit({ fresh })} />
      </div>
      {choice('status', 'Status', statuses)}
      <div className="job-filter-row">Minimum score
        <span className="score-stepper">
          <Action aria-label="Decrease score" disabled={score <= baseline} onClick={() => edit({ minScore: score - 0.5 > baseline ? score - 0.5 : 0 })}><Minus size={15}/></Action>
          <output>{score > baseline ? score : inbox ? `Above ${baseline}` : 'Any'}</output>
          <Action aria-label="Increase score" disabled={score >= 10} onClick={() => edit({ minScore: Math.min(10, score + 0.5) })}><Plus size={15}/></Action>
        </span>
      </div>
      <div role="group" aria-label="Date posted">
        Date posted
        <div className="job-filter-periods">
          {periods.map(([days, label]) => (
            <Action key={days} aria-pressed={!range && draft.days === days} onClick={() => {
              setRange(false)
              edit({ days, from: '', to: '' })
            }}>{label}</Action>
          ))}
          <Action aria-pressed={range} aria-label="Custom date range" onClick={() => { setRange(true); edit({ days: 0 }) }}>
            <CalendarDays size={15} />
          </Action>
        </div>
        {range && <div className="job-filter-dates">
          <Field>From<DateField label="From" value={draft.from} onPick={from => edit({ from })} /></Field>
          <Field>To<DateField label="To" value={draft.to} onPick={to => edit({ to })} /></Field>
        </div>}
        {invalidDates && <div className="job-filter-error" role="alert">Choose an end date on or after the start date.</div>}
      </div>
      {saving && <Field>Filter name
        <TextBox autoFocus required maxLength={100} value={name} onChange={e => setName(e.target.value)} placeholder="Remote · 8+ match" />
      </Field>}
      <div className="job-filter-actions">
        {saving ? <Action onClick={() => setSaving(false)}>Cancel</Action> :
          <Action disabled={presets.length >= 100} onClick={() => setSaving(true)}><BookmarkPlus size={15} /> Save filter</Action>}
        <Action type="submit" disabled={Boolean(invalidDates || invalidPay || (saving && !name.trim()))}>
          {saving ? 'Save & apply' : 'Apply filters'}
        </Action>
      </div>
    </Form>
  )
}
