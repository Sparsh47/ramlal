import { Action, ExternalLink, Picker } from './Controls'
import { Notes, Tailor } from './Tools'
import { jobSource, jobFacts, tenure } from './jobFilters'
import { useState } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  Bookmark,
  BriefcaseBusiness,
  Check,
  CircleDollarSign,
  Clock3,
  Copy,
  FileText,
  Globe2,
  MapPin,
  Minus,
  Sparkles,
  X,
} from 'lucide-react'
import {
  siAirbnb,
  siCanva,
  siDropbox,
  siGithub,
  siLinear,
  siNotion,
  siShopify,
  siSlack,
  siSpotify,
  siStripe,
  siVercel,
} from 'simple-icons'

const logos = {
  Linear: siLinear,
  Notion: siNotion,
  Vercel: siVercel,
  Airbnb: siAirbnb,
  Dropbox: siDropbox,
  Spotify: siSpotify,
  Slack: siSlack,
  Shopify: siShopify,
  GitHub: siGithub,
  Canva: siCanva,
}

export function Company({ company }) {
  const icon = logos[company]
  const light = ['Notion', 'GitHub', 'Linear', 'Spotify'].includes(company)
  const background =
    company === 'Stripe'
      ? '#645bff'
      : company === 'Figma'
        ? '#171719'
        : light
          ? '#fff'
          : icon
            ? '#' + icon.hex
            : 'var(--tint)'
  return (
    <span className="company-icon" style={{ background }} aria-hidden="true">
      {company === 'Stripe' ? (
        <svg viewBox="0 0 24 24" fill="white">
          <path d={siStripe.path} />
        </svg>
      ) : company === 'Figma' ? (
        <span className="figma-logo">
          <i />
          <i />
          <i />
          <i />
          <i />
        </span>
      ) : icon ? (
        <svg viewBox="0 0 24 24" fill={light ? (company === 'Spotify' ? '#1db954' : '#151619') : 'white'}>
          <path d={icon.path} />
        </svg>
      ) : (
        <strong>{company?.[0]?.toUpperCase() || '?'}</strong>
      )}
    </span>
  )
}

function posted(job) {
  const minutes = Math.max(0, Math.floor((Date.now() - Date.parse(job.posted_at || job.date_found)) / 60000))
  if (minutes < 60) return minutes ? minutes + 'm' : 'Just now'
  if (minutes < 1440) return Math.floor(minutes / 60) + 'h'
  return Math.floor(minutes / 1440) + 'd'
}

export function JobRow({ job, active, settings, select }) {
  return (
    <Action className="job-row" aria-current={active} data-id={job.id} onClick={select}>
      <Company company={job.company} />
      <span className="job-summary">
        <span className="row-company">
          {job.company}
          {job.status === 'Saved' ? (
            <Bookmark size={13} fill="currentColor" aria-label="Saved" />
          ) : (
            job.status !== 'New' && <small>{job.status}</small>
          )}
        </span>
        <strong>{job.title}</strong>
        <span className="row-tags">
          <span className="board-name">{jobSource(job)}</span><i />
          {job.remote ? 'Remote' : job.location || 'Location unspecified'}
          {settings.salary && jobFacts(job).salary && (
            <>
              <i /> {jobFacts(job).salary}
            </>
          )}
        </span>
      </span>
      <span className="row-side">
        <span className={job.score < 7 ? 'rating fair' : 'rating'}>{job.score.toFixed(1)}</span>
        <time title={job.posted_at || job.date_found}>{posted(job)}</time>
      </span>
    </Action>
  )
}

function Description({ job }) {
  return (
    <section className="description">
      <h3>About the role</h3>
      {job.snippet?.split(/\n/).map((part, index) => {
        const line = part.trim()
        if (!line) return null
        if (/^[-•*]\s/.test(line))
          return (
            <div className="bullet" key={index}>
              {line.slice(2)}
            </div>
          )
        if (
          /^(What you|Requirements|Responsibilities|Qualifications|About |Benefits)/i.test(line) &&
          line.length < 60
        )
          return <h3 key={index}>{line}</h3>
        return <p key={index}>{line}</p>
      })}
      {(!job.snippet || job.snippet.length < 200) && (
        <p>See the original listing for the full job description.</p>
      )}
      <ExternalLink href={job.url} target="_blank" rel="noreferrer">
        View original listing <ArrowUpRight size={15} />
      </ExternalLink>
    </section>
  )
}

function Breakdown({ job }) {
  const { matched_skills: matched = [], missing_skills: missing = [] } = job.analysis
  return (
    <div className="breakdown">
      <div className="match-heading">
        <div
          className="ring"
          style={{ background: `conic-gradient(var(--ring) ${job.score * 10}%, var(--track) 0)` }}
        >
          <div>
            <strong>{job.score.toFixed(1)}</strong>
            <small>/10</small>
          </div>
        </div>
        <div>
          <h3>{job.score >= 8 ? 'Strong match' : job.score >= 6 ? 'Good match' : 'Partial match'}</h3>
          <p>{job.reasons || 'No matching evidence is available yet.'}</p>
        </div>
      </div>
      {job.analysis.screened_revision != null && (
        <p className="tenure-match">
          Résumé · {tenure(job.analysis.resume_months)}
          <span>Role {job.analysis.inferred ? 'estimate' : job.analysis.maximum_months != null ? 'range' : 'minimum'} · {tenure(job.analysis.required_months)}
            {job.analysis.maximum_months != null && ' – ' + tenure(job.analysis.maximum_months)}</span>
        </p>
      )}
      {(matched.length > 0 || missing.length > 0) && (
        <div className="skills">
          {matched.map((skill) => (
            <span key={skill}>
              <Check size={13} />
              {skill}
            </span>
          ))}
          {missing.length > 0 && <small>Gaps</small>}
          {missing.map((skill) => (
            <span key={skill} className="gap" title="Missing from resume">
              <Minus size={13} />
              {skill}
            </span>
          ))}
        </div>
      )}
      {job.analysis.red_flags?.map((reason) => (
        <p className="warning" key={reason}>
          {reason}
        </p>
      ))}
    </div>
  )
}

export function Detail({ job, settings, patch, apply, goBack, notify, signedIn }) {
  const [tab, setTab] = useState('Overview')
  const age = posted(job)
  const saved = job.status === 'Saved'
  const dismissed = job.status === 'Dismissed'
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(job.url)
      notify('Job link copied')
    } catch {
      notify('Clipboard unavailable. Open the original listing to copy its link.')
    }
  }
  return (
    <article className="job-detail">
      <Action className="mobile-back" onClick={goBack}>
        <ArrowLeft size={16} /> Jobs
      </Action>
      <div className="detail-inner">
        <div className="detail-top">
          <Company company={job.company} />
          <div>
            <strong>{job.company}</strong>
            <span>
              <Clock3 size={13} />
              {job.posted_at ? 'Posted' : 'Found'} {age}
              {age !== 'Just now' && ' ago'}
            </span>
          </div>
          <Action
            className="icon-btn"
            onClick={copy}
            title="Copy listing link"
            aria-label="Copy listing link"
          >
            <Copy />
          </Action>
          <ExternalLink
            className="icon-btn"
            href={job.url}
            target="_blank"
            rel="noreferrer"
            aria-label="Original listing"
            title="Original listing"
          >
            <ArrowUpRight />
          </ExternalLink>
        </div>
        <h1>{job.title}</h1>
        <div className="metadata">
          {job.location && (
            <span>
              <MapPin />
              {job.location}
            </span>
          )}
          {job.remote && !/remote/i.test(job.location) && (
            <span>
              <Globe2 />
              Remote
            </span>
          )}
          {settings.salary && jobFacts(job).salary && (
            <span>
              <CircleDollarSign />
              {jobFacts(job).salary}
            </span>
          )}
          {job.stale && <span className="age-warning">Open 30+ days</span>}
          {job.reposts >= 2 && <span className="age-warning">Reposted {job.reposts} times</span>}
          {settings.metadata && jobFacts(job).visa !== 'unknown' && <span>
            {jobFacts(job).visa === 'yes' ? 'Visa sponsorship offered' : 'No visa sponsorship'}
          </span>}
          {jobSource(job) && (
            <span>
              <BriefcaseBusiness />
              {jobSource(job)}
            </span>
          )}
        </div>
        <div className="job-actions">
          <Action className="primary" onClick={apply}>
            {job.applied ? 'View listing' : 'Apply now'} <ArrowUpRight size={16} />
          </Action>
          {['Saved', 'New', 'Dismissed'].includes(job.status) && (
            <Action aria-pressed={saved} onClick={() => patch({ status: saved ? 'New' : 'Saved' })}>
              <Bookmark size={16} fill={saved ? 'currentColor' : 'none'} />
              {saved ? 'Saved' : 'Save'}
            </Action>
          )}
          <Action onClick={() => patch({ status: dismissed ? 'New' : 'Dismissed' })}>
            <X size={16} />
            {dismissed ? 'Restore' : 'Dismiss'}
          </Action>
          <Picker className="stage-control" label="Application status" value={job.status}
            options={['New','Saved','Applied','Interviewing','Offer','Rejected','Dismissed']}
            onPick={status => patch({ status })} />
        </div>
        {job.agent_failure_reason && <p className="warning">{job.agent_failure_reason}</p>}
        <div className="detail-tabs">
          {['Overview', 'Job description', 'Tailor', 'Notes'].map((name) => (
            <Action key={name} aria-pressed={tab === name} onClick={() => setTab(name)}>
              {name}
            </Action>
          ))}
        </div>
        {tab === 'Overview' && settings.breakdown && (
          <>
            <div className="match-label">
              <h3>
                <Sparkles size={17} />
                Match analysis
              </h3>
              {job.resume_label && (
                <span>
                  <FileText size={14} />
                  {job.resume_label}
                </span>
              )}
            </div>
            <Breakdown job={job} />
          </>
        )}
        {tab === 'Notes' ? (
          <Notes job={job} patch={patch} />
        ) : tab === 'Tailor' ? (
          <Tailor key={job.resume_id} {...{ job, notify, signedIn }} />
        ) : (
          <Description job={job} />
        )}
      </div>
    </article>
  )
}
