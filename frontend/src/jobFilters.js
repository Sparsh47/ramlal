// The API enforces this cutoff. Also screen older responses during deployment.
export const scoreCutoff = 7
export function inboxEligible(job) {
  return job.score > scoreCutoff && (job.recommended !== false || job.status === 'Dismissed')
}

export const clearFilters = {
  query: '', status: '', location: '', remote: false, minScore: 0, days: 0, from: '', to: '',
  boards: [], visa: '', pay: '', amount: '', currency: 'USD', period: 'year', employment: '', fresh: false, recentMatches: false,
}

export function normalizeFilters(values) {
  // Older presets can include retired controls. Only apply currently supported keys.
  const next = { ...clearFilters }
  for (const key of Object.keys(next)) next[key] = values[key] ?? next[key]
  return next
}

export function hasFilters(filters) {
  return Object.entries(filters).some(([key, value]) =>
    !['query', 'currency', 'period'].includes(key) && (Array.isArray(value) ? value.length : value),
  )
}

const platforms = [
  ['jobs.ashbyhq.com', 'Ashby'], ['greenhouse.io', 'Greenhouse'], ['lever.co', 'Lever'],
  ['myworkdayjobs.com', 'Workday'], ['smartrecruiters.com', 'SmartRecruiters'],
  ['wellfound.com', 'Wellfound'], ['linkedin.com', 'LinkedIn'], ['workable.com', 'Workable'],
  ['jobvite.com', 'Jobvite'], ['icims.com', 'iCIMS'], ['x.com', 'X'],
]

function boardFor(job) {
  let host = ''
  try { host = new URL(job.url).hostname } catch { /* Imported record without a domain. */ }
  const platform = platforms.find(([domain]) => host === domain || host.endsWith('.' + domain))?.[1]
  return platform || (job.source === 'GitLab' ? 'Greenhouse' : job.source === 'Legacy' ? host : job.source) || host || 'Employer site'
}

export function jobSource(job) {
  const board = boardFor(job)
  return job.source && job.source !== board && !['Legacy','GitLab'].includes(job.source)
    ? board + ' via ' + job.source : board
}

export function boardNames(job) {
  const board = boardFor(job)
  const channels = [job.source]
  if (job.source === 'LinkedIn posts') channels.push('LinkedIn')
  if (job.source === 'Simplify Internships') channels.push('Simplify')
  return [...new Set([board, ...channels.filter(name => name && !['Legacy', 'GitLab'].includes(name))])]
}

function sponsorship(text) {
  if (/\b(?:no (?:visa |immigration )?sponsorship|(?:cannot|unable to|do not|does not|will not|won’t|won't|can't|can’t|not able to) (?:offer |provide |support |require )?(?:visa |immigration )?sponsor|without (?:visa |employment )?sponsorship|sponsorship (?:is )?not (?:available|offered|provided|supported)|citizenship (?:is )?required|sponsorship:\s*(?:no|usonly)\b)/i.test(text)) return 'no'
  if (/\b(?:visa sponsorship (?:is )?(?:available|provided|offered|possible)|(?:provide|provides|offer|offers|support|supports) (?:work )?visa sponsorship|(?:we |will |can )sponsor (?:work )?visas?|sponsorship:\s*(?:yes|offers sponsorship|available)|visa sponsorship:\s*yes)\b/i.test(text)) return 'yes'
  return 'unknown'
}

const currencies = { '$':'USD', 'US$':'USD', 'CA$':'CAD', 'AU$':'AUD', '€':'EUR','£':'GBP','₹':'INR' }
const money = /(?:\b(?:US|CA|AU)?\$|\$|€|£|₹|\b(?:USD|EUR|INR|GBP|CAD|AUD)\b)\s*\d[\d,.]*\s*(?:k\b|lpa\b|lakhs?\b)?(?:\s*(?:-|–|—|to)\s*(?:(?:USD|INR|EUR|GBP|CAD|AUD|US|CA|AU)?[$€£₹]?)?\s*\d[\d,.]*\s*(?:k\b|lpa\b|lakhs?\b)?)?(?:\s*(?:\/|per\s+|a\s+)?(?:hr|hour|year|annum|month|week|day|annually)\b)?/i
function payInfo(job) {
  const listed = job.salary?.trim() || ''
  const salary = listed || job.snippet?.match(/(?:salary|pay range|base pay|compensation)\s*(?:range)?\s*(?:is|of|:)?\s*([^\n;]{1,90})/i)?.[1]?.match(money)?.[0] || ''
  const unit = salary.match(/(?:US|CA|AU)?\$|€|£|₹|\b(?:USD|EUR|INR|GBP|CAD|AUD)\b/i)?.[0]?.toUpperCase()
  const lakh = /\b(?:lakhs?|lpa)\b/i.test(salary) || /\dLPA\b/i.test(salary)
  const currency = currencies[unit] || unit || (lakh ? 'INR' : '')
  const period = /\b(?:hour|hr)/i.test(salary) ? 'hour' : /\b(?:month|mo\b)/i.test(salary) ? 'month'
    : /\b(?:day|daily|week)/i.test(salary) ? 'other' : 'year'
  const amounts = [...salary.matchAll(/(\d[\d,]*(?:\.\d+)?)\s*(k\b)?/gi)]
  const values = amounts.map(m => {
    const value = Number(m[1].replaceAll(',', ''))
    const thousands = m[2] || (value < 1000 && amounts.length === 2 && amounts[1][2])
    return value * (lakh ? 100000 : thousands ? 1000 : 1)
  })
  return { salary, currency, period, ceiling: Math.max(0, ...values) }
}

const facts = new WeakMap()
export function jobFacts(job) {
  if (!facts.has(job)) {
    const text = job.title + '\n' + (job.snippet || '')
    const employment = /\b(?:internship|intern|co-op)\b/i.test(job.title) || /job type: (?:intern|internship)/i.test(text) ? 'intern'
      : /\bpart[ -]?time\b/i.test(text) ? 'part'
      : /\b(?:contractor|contract|freelance)\b/i.test(text) ? 'contract'
      : /\bfull[ -]?time\b/i.test(text) ? 'full' : ''
    facts.set(job, { boards: boardNames(job), visa: sponsorship(text), employment, ...payInfo(job) })
  }
  return facts.get(job)
}

export function matchesDetails(job, filters, now = Date.now()) {
  if (filters.recentMatches && !(Date.parse(job.delivered_at) >= now - 86400000)) return false
  const info = jobFacts(job)
  if (filters.boards.length && !info.boards.some(name => filters.boards.includes(name))) return false
  if (filters.visa && info.visa !== filters.visa) return false
  if (filters.employment && info.employment !== filters.employment) return false
  if (filters.fresh && (job.stale || job.reposts >= 2)) return false
  if (filters.pay === 'listed' && !info.ceiling) return false
  if (filters.pay === 'minimum' && (!info.ceiling || info.currency !== filters.currency ||
      info.period !== filters.period || info.ceiling < Number(filters.amount))) return false
  return true
}

export function tenure(months) {
  if (months == null) return 'Not stated'
  if (!months) return '0 years'
  return [months >= 12 && Math.floor(months / 12) + ' yr', months % 12 && (months % 12) + ' mo'].filter(Boolean).join(' ')
}
