import { BriefcaseBusiness } from 'lucide-react'
import './syncLoader.css'

export function SyncLoader({ progress, reconnecting }) {
  const { message, completed = 0, total = 0, kind } = progress || {}
  const measured = total > 0 && completed >= 0 && completed <= total
  const title = kind === 'agent' ? 'Submitting applications'
    : !kind ? 'Loading jobs'
    : /^Check(?:ed|ing) \d/.test(message || '') ? 'Matching your résumé' : 'Syncing jobs'
  return (
    <div className="sync-loader">
      <span className="sync-orbit" aria-hidden="true"><BriefcaseBusiness size={16} /></span>
      <div className="sync-info">
        <div className="sync-caption">
          <strong role="status">{title}</strong>
          <span>{reconnecting ? 'Reconnecting…' : message}</span>
          {measured && <b>{completed.toLocaleString()} / {total.toLocaleString()}</b>}
        </div>
        <div className="sync-track" role="progressbar" aria-label={title}
          aria-valuenow={measured ? completed : undefined} aria-valuemax={measured ? total : undefined}>
          <i style={measured ? { width: (100 * completed / total) + '%' } : undefined} />
        </div>
      </div>
    </div>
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
