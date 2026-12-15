import { useEffect, useRef, useState } from 'react'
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
  const dialog = useRef(null)
  const [query, setQuery] = useState('')
  const [index, setIndex] = useState(0)
  const options = commands.filter(([name]) => name.toLowerCase().includes(query.toLowerCase()))
  useEffect(() => {
    const node = dialog.current
    node.showModal()
    return () => node.close()
  }, [])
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
      dialog.current.querySelectorAll('.cmd-item')[next]?.scrollIntoView({ block: 'nearest' })
    }
    if (event.key === 'Enter' && event.target.tagName === 'INPUT') run(options[index])
  }
  return (
    <dialog
      className="commands"
      ref={dialog}
      aria-label={help ? 'Keyboard shortcuts' : 'Command palette'}
      onKeyDown={onKey}
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close()
      }}
    >
      <div>
        <header>
          {help ? (
            <h2>Keyboard shortcuts</h2>
          ) : (
            <>
              <Search size={19} />
              <input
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
          <button onClick={close} className="icon-btn" aria-label="Close">
            <X />
          </button>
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
              <button
                className="cmd-item"
                key={name}
                aria-pressed={index === i}
                onClick={() => run([name, action])}
              >
                {name}
                {key && <kbd>{key}</kbd>}
              </button>
            ))
          ) : (
            <p>No matching commands</p>
          )}
        </section>
      </div>
    </dialog>
  )
}
