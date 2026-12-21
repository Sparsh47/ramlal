export const clearFilters = {
  query: '',
  status: '',
  location: '',
  remote: false,
  experience: [],
  minScore: 0,
  days: 0,
  from: '',
  to: '',
}

export const experienceOptions = [
  ['intern', 'Internship'],
  ['entry', 'Entry · 0–2 yrs'],
  ['mid', 'Mid · 3–5 yrs'],
  ['senior', 'Senior · 6–9 yrs'],
  ['lead', 'Lead · 10+ yrs'],
  ['unknown', 'Not specified'],
]

// Read the lower end of a range. Require experience language in the description
// so a company's age, benefits or graduation date can't supply the requirement.
const years = /\b(\d{1,2})(?:\s*(?:[-–—]|to)\s*\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b/i
const requirement = new RegExp(
  years.source + "['’]?(?:\\s+of)?(?:\\s+[\\w-]+){0,4}\\s+(?:experience|exp)\\b",
  'i',
)
const requiredYears = new RegExp(
  String.raw`(?:\bexperience\s*[:–-]\s*|\b(?:minimum(?: of)?|at least)\s+)` + years.source,
  'i',
)
const cache = new WeakMap()

function classify({ title = '', snippet = '' }) {
  if (/\b(?:intern(?:ship)?|co[- ]?op)\b/i.test(title)) return 'intern'
  const match =
    title.match(years) ||
    snippet.match(requirement) ||
    snippet.match(requiredYears) ||
    snippet.match(/\b(\d{1,2})\+?\s*yoe\b/i)
  if (match) {
    const minimum = Number(match[1])
    if (minimum <= 2) return 'entry'
    if (minimum <= 5) return 'mid'
    if (minimum <= 9) return 'senior'
    return 'lead'
  }
  if (/\b(?:staff|principal|lead|director|head of|vp|distinguished)\b/i.test(title)) return 'lead'
  if (/\b(?:senior|sr)\b/i.test(title)) return 'senior'
  if (/\b(?:mid(?:dle)?[- ]level|intermediate|mid|ii)\b/i.test(title)) return 'mid'
  if (
    /\b(?:junior|jr|entry[- ]level|new[- ]grad(?:uate)?|graduate|freshers?|trainee)\b/i.test(title) ||
    /\bno (?:prior |previous )?experience (?:required|necessary|needed)\b/i.test(snippet)
  ) return 'entry'
  return 'unknown'
}

export function experienceLevel(job) {
  if (!cache.has(job)) cache.set(job, classify(job))
  return cache.get(job)
}

export function jobSource(job) {
  if (job.source === 'Simplify' && job.url?.startsWith('https://jobs.ashbyhq.com/')) {
    return 'Ashby via Simplify'
  }
  return job.source
}
