import { useEffect, useRef, useState } from 'react'
import { BookmarkPlus, CalendarDays, MapPin, X } from 'lucide-react'
import { clearFilters, experienceOptions } from './jobFilters'
import './filters.css'

const statuses = ['New', 'Saved', 'Applied', 'Interviewing', 'Offer', 'Rejected', 'Dismissed']
const periods = [
  [0, 'Any time'],
  [1, '24h'],
  [7, '7d'],
  [30, '30d'],
]

export function Filters({ filters, setFilters, settings, change, onClose, notify }) {
  const panel = useRef(null)
  const [draft, setDraft] = useState({ ...clearFilters, ...filters })
  const [range, setRange] = useState(Boolean(filters.from || filters.to))
  const [saving, setSaving] = useState(false)
  const [name, setName] = useState('')
  const presets = Array.isArray(settings.presets) ? settings.presets : []
  const invalidDates = draft.from && draft.to && draft.from > draft.to

  useEffect(() => {
    const wrapper = panel.current.parentElement
    function outside(event) {
      // The trigger shares a wrapper with the popover and handles its own toggle.
      if (!wrapper.contains(event.target)) onClose()
    }
    function escape(event) {
      if (event.key === 'Escape') {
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
    setDraft((current) => ({ ...current, ...patch }))
  }

  function apply(values) {
    setFilters({ ...clearFilters, ...values })
    onClose()
  }

  function submit(event) {
    event.preventDefault()
    if (invalidDates) return
    if (saving) {
      const title = name.trim()
      if (!title) return
      if (presets.some((preset) => preset.name.toLowerCase() === title.toLowerCase())) {
        notify('That filter name is already in use')
        return
      }
      change({ presets: [...presets, { name: title, filters: draft }] })
    }
    apply(draft)
  }

  return (
    <form className="job-filters" ref={panel} onSubmit={submit} role="dialog" aria-label="Filter jobs">
      <div className="job-filters-header">
        <strong>Filters</strong>
        <button type="button" onClick={() => apply(clearFilters)}>
          Clear all
        </button>
        <button type="button" onClick={onClose} aria-label="Close filters">
          <X size={16} />
        </button>
      </div>
      {presets.length > 0 && (
        <div className="job-filter-presets" aria-label="Saved filters">
          {presets.map((preset) => (
            <button key={preset.name} type="button" title={preset.name} onClick={() => apply(preset.filters)}>
              {preset.name}
            </button>
          ))}
        </div>
      )}
      <label className="job-filter-location">
        Location
        <span>
          <MapPin size={15} />
          <input
            maxLength={500}
            placeholder="City, region or country"
            value={draft.location}
            onChange={(event) => edit({ location: event.target.value })}
          />
        </span>
      </label>
      <label className="job-filter-row">
        Remote only
        <input
          type="checkbox"
          checked={draft.remote}
          onChange={(event) => edit({ remote: event.target.checked })}
        />
      </label>
      <label className="job-filter-row">
        Status
        <select value={draft.status} onChange={(event) => edit({ status: event.target.value })}>
          <option value="">Any status</option>
          {statuses.map((status) => (
            <option key={status} value={status}>
              {status}
            </option>
          ))}
        </select>
      </label>
      <div role="group" aria-label="Experience">
        <div className="job-filter-row">
          Experience
          <button
            type="button"
            className="job-filter-any"
            aria-pressed={!draft.experience.length}
            onClick={() => edit({ experience: [] })}
          >
            Any level
          </button>
        </div>
        <div className="job-filter-experience">
          {experienceOptions.map(([key, label]) => {
            const active = draft.experience.includes(key)
            return (
              <button
                type="button"
                key={key}
                aria-pressed={active}
                onClick={() => edit({
                  experience: active
                    ? draft.experience.filter((level) => level !== key)
                    : [...draft.experience, key],
                })}
              >
                {label}
              </button>
            )
          })}
        </div>
        <small>Uses minimum years, then the job title.</small>
      </div>
      <label>
        <span className="job-filter-row">
          Minimum score <output>{draft.minScore || 'Any'}</output>
        </span>
        <input
          type="range"
          min="0"
          max="10"
          step="0.5"
          value={draft.minScore}
          onChange={(event) => edit({ minScore: Number(event.target.value) })}
        />
      </label>
      <div role="group" aria-label="Date posted">
        Date posted
        <div className="job-filter-periods">
          {periods.map(([days, label]) => (
            <button
              key={days}
              type="button"
              aria-pressed={!range && draft.days === days}
              onClick={() => {
                setRange(false)
                edit({ days, from: '', to: '' })
              }}
            >
              {label}
            </button>
          ))}
          <button
            type="button"
            aria-pressed={range}
            aria-label="Custom date range"
            title="Custom date range"
            onClick={() => {
              setRange(true)
              edit({ days: 0 })
            }}
          >
            <CalendarDays size={15} />
          </button>
        </div>
        {range && (
          <div className="job-filter-dates">
            <label>
              From
              <input
                type="date"
                value={draft.from}
                onChange={(event) => edit({ from: event.target.value })}
              />
            </label>
            <label>
              To
              <input type="date" value={draft.to} onChange={(event) => edit({ to: event.target.value })} />
            </label>
          </div>
        )}
        {invalidDates && (
          <div className="job-filter-error" role="alert">
            Choose an end date on or after the start date.
          </div>
        )}
      </div>
      {saving && (
        <label>
          Filter name
          <input
            autoFocus
            required
            maxLength={100}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Remote · 8+ match"
          />
        </label>
      )}
      <div className="job-filter-actions">
        {saving ? (
          <button type="button" onClick={() => setSaving(false)}>
            Cancel
          </button>
        ) : (
          <button type="button" disabled={presets.length >= 100} onClick={() => setSaving(true)}>
            <BookmarkPlus size={15} /> Save filter
          </button>
        )}
        <button type="submit" disabled={Boolean(invalidDates || (saving && !name.trim()))}>
          {saving ? 'Save & apply' : 'Apply filters'}
        </button>
      </div>
    </form>
  )
}
