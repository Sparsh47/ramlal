import { useEffect, useState } from 'react'
import {
  ArrowDownRight, ArrowRight, BriefcaseBusiness, Check, Clover, Gem, Headphones,
  Maximize2, Rocket, RotateCcw, X,
} from 'lucide-react'
import { Action, Modal } from './Controls'
import './syncLoader.css'

const icons = [Rocket, Clover, Headphones, Gem]
const names = ['Rocket', 'Clover', 'Headphones', 'Gem']

function shuffle() {
  const cards = [0, 1, 2, 3, 0, 1, 2, 3]
  for (let i = cards.length - 1; i > 0; i--) {
    const other = Math.floor(Math.random() * (i + 1))
    ;[cards[i], cards[other]] = [cards[other], cards[i]]
  }
  return cards
}

function usePairs() {
  const [cards, deal] = useState(shuffle)
  const [open, flip] = useState([])
  const [pairs, found] = useState([])
  const [moves, count] = useState(0)

  useEffect(() => {
    if (open.length !== 2) return
    const timer = setTimeout(() => flip([]), 850)
    return () => clearTimeout(timer)
  }, [open])

  function choose(index) {
    if (pairs.includes(cards[index]) || open.includes(index) || open.length === 2) return
    if (!open.length) return flip([index])
    count(moves + 1)
    if (cards[open[0]] === cards[index]) {
      found([...pairs, cards[index]])
      flip([])
    } else flip([...open, index])
  }

  function reset() {
    deal(shuffle())
    found([])
    flip([])
    count(0)
  }
  return { cards, open, pairs, moves, choose, reset }
}

function PairGame({ game }) {
  const { cards, open, pairs, moves, choose, reset } = game
  const won = pairs.length === icons.length
  return (
    <section className="pair-game" aria-label="Memory game">
      <div className="pair-header">
        <div>
          <h3>{won ? 'All pairs found!' : 'Match the pairs'}</h3>
          <p role="status">{won ? 'You finished in ' + moves + ' moves.' :
            !moves && !open.length ? 'Flip two cards to find a matching pair.' :
              pairs.length + ' of 4 pairs · ' + moves + (moves === 1 ? ' move' : ' moves')}</p>
        </div>
        <Action className="pair-reset" onClick={reset} aria-label={won ? 'Play again' : 'Shuffle cards'}>
          <RotateCcw size={15} />{won ? 'Play again' : 'Shuffle'}
        </Action>
      </div>
      <div className="pair-grid">
        {cards.map((value, index) => {
          const Icon = icons[value]
          const matched = pairs.includes(value)
          const face = open.includes(index) || matched
          return (
            <Action key={index} className="pair-card" data-face={face} data-matched={matched}
              aria-label={'Card ' + (index + 1) + (face ? ', ' + names[value] : ', face down') + (matched ? ', matched' : '')}
              aria-disabled={matched || open.includes(index) || open.length === 2} onClick={() => choose(index)}>
              {face ? <Icon size={28} /> : <span aria-hidden="true">?</span>}
              {matched && <Check className="pair-tick" size={14} />}
            </Action>
          )
        })}
      </div>
    </section>
  )
}

export function SyncLoader({ progress, reconnecting }) {
  const [minimized, minimize] = useState(false)
  const game = usePairs()
  const { message, completed = 0, total = 0, kind } = progress || {}
  const measured = total > 0 && completed >= 0 && completed <= total
  const matching = /^Check(?:ed|ing) [\d,]+/.test(message || '')
  const title = kind === 'agent' ? 'Submitting applications'
    : !kind ? 'Loading jobs' : matching ? 'Matching your résumé' : 'Checking job boards'
  const caption = reconnecting && !measured ? 'Reconnecting…'
    : message === 'Checking job boards…' ? 'Looking for open positions…'
    : matching && message.includes('·') ? message.split('·').at(-1).trim() : message
  const count = measured && <b>{completed.toLocaleString()} / {total.toLocaleString()}</b>
  const track = (
    <div className="sync-track" role="progressbar" aria-label={title}
      aria-valuenow={measured ? completed : undefined} aria-valuemax={measured ? total : undefined}>
      <i style={measured ? { width: (100 * completed / total) + '%' } : undefined} />
    </div>
  )
  if (kind === 'sync' && !minimized) return (
    <Modal className="sync-screen" aria-labelledby="sync-title" backdrop={false} close={() => minimize(true)}>
      <header>
        <div className="wordmark"><i aria-hidden="true"><b /><b /><b /></i>Ramlal</div>
        <Action className="sync-min" onClick={() => minimize(true)}>
          Run in background <ArrowDownRight size={16} />
        </Action>
      </header>
      <div className="sync-center">
        <div className="sync-stage">
          <span className="sync-orbit" aria-hidden="true"><BriefcaseBusiness size={20} /></span>
          Step {matching ? '2' : '1'} of 2
        </div>
        <h2 id="sync-title" role="status">{title}</h2>
        <div className="sync-meta"><span>{caption}</span>{count}</div>
        {track}
        <PairGame game={game} />
      </div>
    </Modal>
  )
  return (
    <div className="sync-loader">
      <span className="sync-orbit" aria-hidden="true"><BriefcaseBusiness size={16} /></span>
      <div className="sync-info">
        <div className="sync-caption">
          <strong role="status">{title}</strong>
          <span>{caption}</span>{count}
        </div>
        {track}
      </div>
      {kind === 'sync' && <Action aria-label="Expand sync" onClick={() => minimize(false)}><Maximize2 size={18} /></Action>}
    </div>
  )
}

const categories = {
  role: 'Target role or internship', work_mode: 'Work arrangement', location: 'Location',
  dealbreaker: 'Dealbreakers', experience: 'Experience range', evidence: 'Résumé evidence',
  score: 'Score of 7 or lower', payment: 'Application fees',
}

export function SyncReport({ report, close, showRecent }) {
  const { feeds, last_background, new_count, last_24h, daily_target, checked, updated_count, excluded } = report
  const { schedule_hours, background_kind, background_status, catalog_last_24h } = report
  const background = background_kind === 'cli' ? 'CLI' : 'Scheduled'
  const reasons = Object.entries(excluded || {}).sort((a, b) => Number(b[1]) - Number(a[1]))
  return (
    <Modal close={close} className="sync-report" aria-labelledby="sync-report-title">
      <section>
        <header><h2 id="sync-report-title">Sync details</h2>
          <Action aria-label="Close sync details" onClick={close}><X size={19} /></Action>
        </header>
        <div className="sync-daily">
          <strong>{last_24h} new {last_24h === 1 ? 'match' : 'matches'} in 24h</strong>
          <p>Goal of {daily_target} unique jobs. Each job counts once, when it first matches your profile.</p>
          {last_24h > 0 && <Action onClick={showRecent}>See recent matches <ArrowRight size={14} /></Action>}
        </div>
        <h3>Latest sync</h3>
        <p>{checked.toLocaleString()} checked · {updated_count} qualified · {new_count} new to you</p>
        {catalog_last_24h != null && <p>{catalog_last_24h.toLocaleString()} added to the shared catalog in the last 24h.</p>}
        {feeds?.total > 0 && <p>{feeds.refreshed} {feeds.refreshed === 1 ? 'feed' : 'feeds'} refreshed · {feeds.cached} cached · {feeds.unavailable} unavailable</p>}
        {report.social && <dl>{Object.entries(report.social).map(([site, counts]) =>
          <div key={site}><dt>{site}</dt><dd>{counts.checked} checked · {counts.qualified} qualified</dd></div>)}</dl>}
        <h3>Background sync</h3>
        <p>{schedule_hours === 0 ? 'Built-in timer off. Automatic sync on opening is still active.'
          : 'Built-in timer checks every ' + Math.min(4, schedule_hours) + (schedule_hours === 1 ? ' hour' : ' hours') + ' while below goal.'}</p>
        <p>{last_background ? background + ' sync ' + background_status + ' · ' + new Date(last_background).toLocaleString() :
          'No scheduled or CLI sync recorded since tracking began.'}</p>
        {reasons.length > 0 && <>
          <h3>Why jobs were excluded</h3>
          <p>Each listing is counted at its first failed check.</p>
          <dl>{reasons.map(([key, value]) =>
            <div key={key}><dt>{categories[key]}</dt><dd>{value.toLocaleString()}</dd></div>)}</dl>
        </>}
      </section>
    </Modal>
  )
}

export function JobSkeletons() {
  return (
    <div className="sync-skeletons" aria-hidden="true">
      {Array.from({ length: 6 }, (_, index) => (
        <div key={index}><i /><i /><i /><i /></div>
      ))}
    </div>
  )
}
