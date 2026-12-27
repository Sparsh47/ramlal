import { Action, Modal, TextBox } from './Controls'
import { useState } from 'react'
import { Search, X } from 'lucide-react'

const shortcuts = [
  ['Move through jobs', 'J / K', '↑ / ↓'],
  ['Save or unsave', 'S'],
  ['Dismiss or restore', 'X'],
  ['Open listing and mark applied', 'A'],
  ['Search jobs', '/'],
  ['Command palette', '⌘ / Ctrl K'],
  ['Keyboard shortcuts', '?'],
  ['Close or go back', 'Esc'],
]

export function Commands({ help, commands, close }) {
  const [query, setQuery] = useState('')
  const [index, setIndex] = useState(0)
  const options = commands.filter(([name]) => name.toLowerCase().includes(query.toLowerCase()))
  function run(item) {
    if (item) {
      close()
      item[1]()
    }
  }
  function onKey(event) {
    if (!options.length || help) return
    if (['ArrowDown', 'ArrowUp'].includes(event.key)) {
      event.preventDefault()
      const next = (index + (event.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length
      setIndex(next)
      event.currentTarget.querySelectorAll('.cmd-item')[next]?.scrollIntoView({ block: 'nearest' })
    }
    if (event.key === 'Enter' && event.target.tagName === 'INPUT') run(options[index])
  }
  return (
    <Modal className="commands" aria-label={help ? 'Keyboard shortcuts' : 'Command palette'}
      onKeyDown={onKey} close={close}>
      <div>
        <header>
          {help ? (
            <h2>Keyboard shortcuts</h2>
          ) : (
            <>
              <Search size={19} />
              <TextBox
                autoFocus
                aria-label="Find a command"
                placeholder="Find an action or switch themes…"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value)
                  setIndex(0)
                }}
              />
            </>
          )}
          <Action onClick={close} className="icon-btn" aria-label="Close">
            <X />
          </Action>
        </header>
        <section>
          {help ? (
            shortcuts.map(([name, ...keys]) => (
              <div className="shortcut" key={name}>
                <strong>{name}</strong>
                {keys.map((key) => (
                  <kbd key={key}>{key}</kbd>
                ))}
              </div>
            ))
          ) : options.length ? (
            options.map(([name, action, key], i) => (
              <Action
                className="cmd-item"
                key={name}
                aria-pressed={index === i}
                onClick={() => run([name, action])}
              >
                {name}
                {key && <kbd>{key}</kbd>}
              </Action>
            ))
          ) : (
            <p>No matching commands</p>
          )}
        </section>
      </div>
    </Modal>
  )
}
