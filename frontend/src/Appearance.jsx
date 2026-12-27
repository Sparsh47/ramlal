import { AccentField, Modal, Action, Field, Picker, Toggle } from './Controls'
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
  const preferences = { ...defaults, ...settings }
  const theme = themes.find((item) => item.id === preferences.theme) || themes[0]
  const accent = /^#[0-9a-f]{6}$/i.test(preferences.accent) ? preferences.accent : theme.accent
  const presets = Array.isArray(preferences.presets) ? preferences.presets : []


  return (
    <Modal className="appearance-dialog" aria-labelledby="appearance-title" close={onClose}>
      <div className="appearance-content">
        <header className="appearance-heading">
          <div className="appearance-heading-icon">
            <Palette size={18} aria-hidden="true" />
          </div>
          <h2 id="appearance-title">Appearance & layout</h2>
          <Action
            className="appearance-icon"
            type="button"
            aria-label="Close appearance settings"
            onClick={onClose}
          >
            <X size={18} />
          </Action>
        </header>
        <div className="appearance-body">
          <section aria-labelledby="appearance-theme">
            <h3 id="appearance-theme">Color theme</h3>
            <div className="appearance-themes">
              {themes.map((item) => (
                <Action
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
                </Action>
              ))}
            </div>
            <div className="appearance-row appearance-accent-row">
              <Field htmlFor="appearance-accent">Accent color</Field>
              <div className="appearance-accent">
                {preferences.accent && (
                  <Action
                    type="button"
                    className="appearance-icon"
                    aria-label="Reset accent to theme default"
                    onClick={() => change({ accent: '' })}
                  >
                    <RotateCcw size={14} />
                  </Action>
                )}
                <AccentField key={accent} value={accent} onPick={value => change({ accent: value })} />
              </div>
            </div>
          </section>
          <section aria-labelledby="appearance-layout">
            <h3 id="appearance-layout">Workspace layout</h3>
            <div className="appearance-row">
              <span>List density</span>
              <div className="appearance-segment" role="group" aria-label="List density">
                {densities.map((item) => (
                  <Action
                    type="button"
                    key={item}
                    aria-pressed={preferences.density === item.toLowerCase()}
                    onClick={() => change({ density: item.toLowerCase() })}
                  >
                    {item}
                  </Action>
                ))}
              </div>
            </div>
            {modules.map(([key, label]) => (
              <Field className="appearance-row appearance-module" key={key}>
                <span>{label}</span>
                <Toggle label={label} checked={Boolean(preferences[key])} onToggle={value => change({ [key]: value })} />
              </Field>
            ))}
            <Field className="appearance-row">
              <span>Default sort</span>
              <Picker label="Default sort" value={preferences.sort} onPick={sort => change({ sort })}
                options={[['match','Highest match'],['recent','Most recent'],['company','Company A–Z']]} />
            </Field>
          </section>
          <section aria-labelledby="appearance-presets">
            <h3 id="appearance-presets">Saved filters</h3>
            {presets.length ? (
              <ul className="appearance-presets">
                {presets.map((preset, index) => (
                  <li key={preset.id || preset.name}>
                    <Bookmark size={14} />
                    <span>{preset.name}</span>
                    <Action
                      type="button"
                      className="appearance-icon"
                      aria-label={'Remove saved filter ' + preset.name}
                      onClick={() => change({ presets: presets.filter((_, i) => i !== index) })}
                    >
                      <Trash2 size={14} />
                    </Action>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="appearance-empty">Save a filter from the job list to see it here.</p>
            )}
          </section>
        </div>
      </div>
    </Modal>
  )
}
