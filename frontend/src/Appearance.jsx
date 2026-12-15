import { useEffect, useRef } from 'react'
import { Bookmark, Check, Palette, RotateCcw, Trash2, X } from 'lucide-react'
import { defaults, themes } from './themes'
import './appearance.css'

const densities = ['Compact', 'Comfortable', 'Spacious']
const modules = [
  ['salary', 'Salary estimates'],
  ['breakdown', 'Match score breakdown'],
  ['metadata', 'Company details'],
  ['dismissed', 'Dismissed jobs'],
]

export function Appearance({ settings, change, onClose }) {
  const dialog = useRef(null)
  const preferences = { ...defaults, ...settings }
  const theme = themes.find((item) => item.id === preferences.theme) || themes[0]
  const accent = /^#[0-9a-f]{6}$/i.test(preferences.accent) ? preferences.accent : theme.accent
  const presets = Array.isArray(preferences.presets) ? preferences.presets : []

  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => element.close()
  }, [])

  return (
    <dialog
      className="appearance-dialog"
      ref={dialog}
      aria-labelledby="appearance-title"
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="appearance-content">
        <header className="appearance-heading">
          <div className="appearance-heading-icon">
            <Palette size={18} aria-hidden="true" />
          </div>
          <h2 id="appearance-title">Appearance & layout</h2>
          <button
            className="appearance-icon"
            type="button"
            aria-label="Close appearance settings"
            onClick={onClose}
          >
            <X size={18} />
          </button>
        </header>
        <div className="appearance-body">
          <section aria-labelledby="appearance-theme">
            <h3 id="appearance-theme">Color theme</h3>
            <div className="appearance-themes">
              {themes.map((item) => (
                <button
                  type="button"
                  className="appearance-theme"
                  aria-pressed={theme.id === item.id}
                  key={item.id}
                  onClick={() => change({ theme: item.id })}
                >
                  <span className="appearance-sample" data-theme={item.id} aria-hidden="true">
                    <i className="appearance-sample-nav" />
                    <i className="appearance-sample-bars" />
                    {item.id === theme.id && (
                      <span className="appearance-check">
                        <Check size={10} strokeWidth={3} />
                      </span>
                    )}
                  </span>
                  <span>{item.name}</span>
                </button>
              ))}
            </div>
            <div className="appearance-row appearance-accent-row">
              <label htmlFor="appearance-accent">Accent color</label>
              <div className="appearance-accent">
                {preferences.accent && (
                  <button
                    type="button"
                    className="appearance-icon"
                    aria-label="Reset accent to theme default"
                    onClick={() => change({ accent: '' })}
                  >
                    <RotateCcw size={14} />
                  </button>
                )}
                <label className="appearance-color" title="Choose accent color">
                  <input
                    type="color"
                    id="appearance-accent"
                    value={accent}
                    onChange={(e) => change({ accent: e.target.value })}
                  />
                  <span aria-hidden="true">{accent.toUpperCase()}</span>
                </label>
              </div>
            </div>
          </section>
          <section aria-labelledby="appearance-layout">
            <h3 id="appearance-layout">Workspace layout</h3>
            <div className="appearance-row">
              <span>List density</span>
              <div className="appearance-segment" role="group" aria-label="List density">
                {densities.map((item) => (
                  <button
                    type="button"
                    key={item}
                    aria-pressed={preferences.density === item.toLowerCase()}
                    onClick={() => change({ density: item.toLowerCase() })}
                  >
                    {item}
                  </button>
                ))}
              </div>
            </div>
            {modules.map(([key, label]) => (
              <label className="appearance-row appearance-module" key={key}>
                <span>{label}</span>
                <span className="appearance-toggle">
                  <input
                    type="checkbox"
                    role="switch"
                    checked={Boolean(preferences[key])}
                    onChange={(e) => change({ [key]: e.target.checked })}
                  />
                  <span aria-hidden="true" />
                </span>
              </label>
            ))}
            <label className="appearance-row">
              <span>Default sort</span>
              <select value={preferences.sort} onChange={(e) => change({ sort: e.target.value })}>
                <option value="match">Highest match</option>
                <option value="recent">Most recent</option>
                <option value="company">Company A–Z</option>
              </select>
            </label>
          </section>
          <section aria-labelledby="appearance-presets">
            <h3 id="appearance-presets">Saved filters</h3>
            {presets.length ? (
              <ul className="appearance-presets">
                {presets.map((preset, index) => (
                  <li key={preset.id || preset.name}>
                    <Bookmark size={14} />
                    <span>{preset.name}</span>
                    <button
                      type="button"
                      className="appearance-icon"
                      aria-label={'Remove saved filter ' + preset.name}
                      onClick={() => change({ presets: presets.filter((_, i) => i !== index) })}
                    >
                      <Trash2 size={14} />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="appearance-empty">Save a filter from the job list to see it here.</p>
            )}
          </section>
        </div>
      </div>
    </dialog>
  )
}
