import { useId, useLayoutEffect, useRef, useState } from 'react'
import { CalendarDays, Check, ChevronDown, ChevronLeft, ChevronRight, Eye, EyeOff, Upload } from 'lucide-react'
import './controls.css'

// Keep native semantics, form submission, IME, autofill and keyboard activation.
export function Action({ className = '', type = 'button', ...props }) {
  return <button type={type === 'submit' ? 'submit' : 'button'} className={`ui-action ${className}`} {...props} />
}

export function TextBox({ className = '', ...props }) {
  const [reveal, setReveal] = useState(false)
  const field = <input className={`ui-text ${className}`} {...props} type={reveal ? 'text' : props.type} />
  if (props.type !== 'password') return field
  return (
    <span className="ui-password">
      {field}
      <Action aria-label={reveal ? 'Hide password' : 'Show password'} onClick={() => setReveal(!reveal)}>
        {reveal ? <EyeOff size={16} /> : <Eye size={16} />}
      </Action>
    </span>
  )
}

export function TextArea({ className = '', ...props }) {
  return <textarea className={`ui-text ui-multiline ${className}`} {...props} />
}

export function ExternalLink({ className = '', ...props }) {
  return <a className={`ui-link ${className}`} target="_blank" rel="noreferrer" {...props} />
}

export function Field({ children, ...props }) {
  return <label {...props}>{children}</label>
}

export function Form({ children, ...props }) {
  const [error, setError] = useState('')
  function invalid(event) {
    event.preventDefault()
    const field = event.target
    if (field !== event.currentTarget.querySelector('input:invalid, textarea:invalid')) return
    const name = field.getAttribute('aria-label') || field.labels?.[0]?.firstChild?.textContent?.trim()
    setError([name, field.validationMessage].filter(Boolean).join(' · '))
    field.focus()
  }
  return (
    <form {...props} onInvalid={invalid} onInput={() => setError('')}>
      {children}
      {error && <span role="alert" className="ui-error">{error}</span>}
    </form>
  )
}

export function Modal({ close, backdrop = true, ...props }) {
  const ref = useRef(null)
  useLayoutEffect(() => {
    const node = ref.current
    node.showModal()
    return () => node.close()
  }, [])
  return (
    <dialog ref={ref} {...props}
      onCancel={event => { event.preventDefault(); close() }}
      onClick={event => { if (backdrop && event.target === event.currentTarget) close() }} />
  )
}

export function Toggle({ checked, onToggle, label }) {
  return (
    <Action className="ui-switch" role="switch" aria-checked={checked} aria-label={label}
      onClick={() => onToggle(!checked)}><span /></Action>
  )
}

export function UploadField({ name, ...props }) {
  return (
    <span className="ui-upload">
      <Upload size={16} /> <span>{name || 'Choose or drop a PDF'}</span>
      <input type="file" {...props} />
    </span>
  )
}

export function AccentField({ value, onPick }) {
  const [draft, setDraft] = useState(value)
  return (
    <span className="ui-accent">
      <span style={{ background: value }} />
      <TextBox id="appearance-accent" aria-label="Accent color" maxLength={7} value={draft}
        onBlur={() => setDraft(value)}
        onChange={e => {
          const raw = e.target.value
          setDraft(raw)
          if (/^#?[a-f0-9]{6}$/i.test(raw)) onPick('#' + raw.replace('#', ''))
        }} />
    </span>
  )
}

// Popovers stay inside the parent dialog in the DOM, but paint above scroll containers.
function Popup({ label, display, children, className = '', role = 'listbox' }) {
  const [open, setOpen] = useState(false)
  const root = useRef(null)
  const trigger = useRef(null)
  const menu = useRef(null)
  const id = useId()
  const close = () => {
    setOpen(false)
    document.getElementById(id + '-trigger')?.focus({ preventScroll: true })
  }
  useLayoutEffect(() => {
    if (!open) return
    const node = menu.current
    node.showPopover()
    function position() {
      const rect = trigger.current.getBoundingClientRect()
      node.style.minWidth = rect.width + 'px'
      node.style.left = Math.max(8, Math.min(rect.left, innerWidth - node.offsetWidth - 8)) + 'px'
      const below = innerHeight - rect.bottom
      const above = below < node.scrollHeight + 18 && rect.top > below
      node.style.maxHeight = Math.min(350, (above ? rect.top : below) - 12) + 'px'
      node.style.top = (above ? rect.top - node.offsetHeight - 5 : rect.bottom + 5) + 'px'
    }
    position()
    const chosen = node.querySelector('[aria-selected=true], [aria-current=date]') || node.querySelector('button')
    chosen?.focus({ preventScroll: true })
    chosen?.scrollIntoView({ block: 'nearest' })
    function outside(e) {
      if (!root.current?.contains(e.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    window.addEventListener('scroll', position, true)
    window.addEventListener('resize', position)
    return () => {
      window.removeEventListener('scroll', position, true)
      window.removeEventListener('resize', position)
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      node.hidePopover()
    }
  }, [open])
  function key(event) {
    const keys = { ArrowDown: 1, ArrowUp: -1, ArrowRight: 1, ArrowLeft: -1 }
    if (event.key === 'Escape' && open) {
      event.preventDefault()
      event.stopPropagation()
      close()
    } else if (keys[event.key]) {
      event.preventDefault()
      event.stopPropagation()
      if (!open) return setOpen(true)
      const items = [...menu.current.querySelectorAll('button:not(:disabled)')]
      const step = role === 'dialog' && /Up|Down/.test(event.key) ? 7 : 1
      items[(items.indexOf(document.activeElement) + step * keys[event.key] + items.length) % items.length]?.focus()
    }
  }
  return (
    <span ref={root} className={`ui-picker ${className}`} onKeyDown={key}>
      <Action ref={trigger} id={id + '-trigger'} aria-label={label} className="ui-trigger" aria-haspopup={role}
        aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        {display}
      </Action>
      <span ref={menu} className="ui-pop" id={id} role={role} aria-label={label} popover="manual">
        {open && children(close)}
      </span>
    </span>
  )
}

export function Picker({ label, value, options, onPick, className = '' }) {
  const choices = options.map(option => typeof option === 'string' ? [option, option] : option)
  const active = choices.find(([key]) => key === value)
  return (
    <Popup label={label} className={className}
      display={<><span>{active?.[1] || value}</span><ChevronDown size={14} /></>}>
      {close => choices.map(([key, name]) => (
        <Action key={key} role="option" aria-selected={key === value} className="ui-option"
          onClick={() => { close(); onPick(key) }}>
          {name}{key === value && <Check size={15} />}
        </Action>
      ))}
    </Popup>
  )
}

function iso(day) {
  return [day.getFullYear(), String(day.getMonth()+1).padStart(2, '0'), String(day.getDate()).padStart(2, '0')].join('-')
}

function Month({ value, choose }) {
  const [cursor, setCursor] = useState(() => value ? new Date(value + 'T12:00:00') : new Date())
  const year = cursor.getFullYear()
  const month = cursor.getMonth()
  const start = new Date(year, month, 1).getDay()
  const today = iso(new Date())
  return (
    <span className="ui-calendar">
      <Action aria-label="Previous month" onClick={() => setCursor(new Date(year, month-1, 1))}><ChevronLeft size={16} /></Action>
      <strong>{cursor.toLocaleDateString('en', { month:'long', year:'numeric' })}</strong>
      <Action aria-label="Next month" onClick={() => setCursor(new Date(year, month+1, 1))}><ChevronRight size={16} /></Action>
      {['Su','Mo','Tu','We','Th','Fr','Sa'].map(day => <small key={day}>{day}</small>)}
      {Array.from({ length: 42 }, (_, i) => {
        const day = new Date(year, month, i - start + 1)
        const date = iso(day)
        return <Action key={date} aria-label={date} className={day.getMonth() !== month ? 'muted-day' : ''}
          aria-current={date === today ? 'date' : undefined} aria-pressed={date === value}
          onClick={() => choose(date)}>{day.getDate()}</Action>
      })}
      <Action className="ui-clear-date" onClick={() => choose('')}>Clear</Action>
      <Action className="ui-today" onClick={() => choose(today)}>Today</Action>
    </span>
  )
}

export function DateField({ label, value, onPick }) {
  return (
    <Popup label={label} role="dialog" className="ui-date"
      display={<><CalendarDays size={14} />{value || 'Set date'}</>}>
      {close => <Month value={value} choose={date => { close(); onPick(date) }} />}
    </Popup>
  )
}
