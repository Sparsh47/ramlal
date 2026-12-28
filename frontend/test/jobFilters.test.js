import assert from 'node:assert/strict'
import test from 'node:test'
import { clearFilters, hasFilters, inboxEligible, jobFacts, jobSource, matchesDetails, normalizeFilters, tenure } from '../src/jobFilters.js'

const matches = (job, prefs) => matchesDetails(job, { ...clearFilters, ...prefs })

test('legacy presets retain supported filters only', () => {
  const next = normalizeFilters({ experience: ['entry'], remote: true })
  assert.deepEqual(next, { ...clearFilters, remote: true })
  assert.equal(hasFilters(normalizeFilters({ experience: ['entry'] })), false)
  assert.equal(hasFilters({ ...next, remote: false, boards: ['X'] }), true)
  assert.equal(tenure(29), '2 yr 5 mo')
  assert.equal(tenure(0), '0 years')
  assert.equal(tenure(null), 'Not stated')
})

test('source badges and multi-board filtering include syndication', () => {
  const job = { source: 'Simplify', url: 'https://jobs.ashbyhq.com/team/abc' }
  assert.equal(jobSource(job), 'Ashby via Simplify')
  assert.equal(matches(job, { boards: ['Lever', 'Ashby'] }), true)
  assert.equal(matches(job, { boards: ['Simplify'] }), true)
  assert.equal(matches(job, { boards: ['X'] }), false)
  assert.equal(jobSource({ source: 'Wellfound' }), 'Wellfound')
  assert.equal(jobSource({ source: 'X', url: 'https://job-boards.greenhouse.io/acme/jobs/123' }), 'Greenhouse via X')
  assert.equal(jobSource({ url: 'https://fakelever.co/team' }), 'fakelever.co')
})

test('ambiguous authorization or mere mention does not imply sponsorship', () => {
  for (const [snippet, expected] of [
    ['Sponsorship: Offers Sponsorship', 'yes'],
    ['We offer visa sponsorship.', 'yes'],
    ['Sponsorship: No', 'no'],
    ['Visa sponsorship is not available', 'no'],
    ['We do not sponsor visas for this position', 'no'],
    ['Work authorization without sponsorship required.', 'no'],
    ['We cannot offer visa sponsorship', 'no'],
    ['Will you require visa sponsorship?', 'unknown'],
    ['Sponsorship: Other', 'unknown'],
    ['', 'unknown'],
  ]) assert.ok(matches({ snippet }, { visa: expected }), snippet)
})

test('minimum pay requires a comparable posted range and pay period', () => {
  const usd = { pay: 'minimum', amount: '150000' }
  assert.ok(matches({ salary: '$120k – $150k' }, usd))
  assert.ok(matches({ salary: 'USD 125,000 – 160,000 / year' }, usd))
  assert.ok(matches({ snippet: 'Base pay: $120,000 to $180,000 per year.' }, usd))
  assert.ok(matches({ salary: '₹12-18 LPA' }, { ...usd, currency: 'INR', amount: '1800000' }))
  assert.ok(matches({ salary: '€45.50/hr' }, { ...usd, currency: 'EUR', period: 'hour', amount: '45' }))
  for (const salary of ['£160k', 'CA$175,000', 'USD 155,000 per month', '$145K', 'Competitive', '']) {
    assert.equal(matches({ salary }, usd), false, salary)
  }
  assert.equal(matches({ salary: 'Competitive' }, { pay: 'listed' }), false)
  assert.equal(matches({ snippet: 'A $200,000 travel budget.' }, { pay: 'listed' }), false)
  assert.equal(jobFacts({ snippet: 'Salary: $45 per hour' }).period, 'hour')
})

test('job type and freshness combine with board and visa', () => {
  const job = { title: 'Software engineer', snippet: 'Full-time. Visa sponsorship available.', source: 'Lever' }
  const prefs = { employment: 'full', fresh: true, boards: ['Lever'], visa: 'yes' }
  assert.ok(matches(job, prefs))
  assert.equal(matches({ ...job, title: 'Engineering Intern' }, prefs), false)
  assert.equal(matches({ ...job, stale: true }, prefs), false)
  assert.equal(matches({ ...job, reposts: 2 }, prefs), false)
  assert.equal(matches({ ...job, source: 'Wellfound' }, prefs), false)
})

test('inbox cutoff excludes 7 even for old recommendations or cleared filters', () => {
  for (const score of [0, 6.9, 7, undefined]) assert.equal(inboxEligible({ score, recommended: true }), false)
  assert.ok(inboxEligible({ score: 7.1, recommended: true }))
  assert.equal(inboxEligible({ score: 9.9, recommended: false }), false)
})

test('recent matches use first delivery rather than the public posting date', () => {
  const now = Date.parse('2026-07-20T00:00:00Z')
  const filters = { ...clearFilters, recentMatches: true }
  const old = '2026-07-18T23:59:59Z'
  const recent = '2026-07-19T13:00:00Z'
  assert.equal(matchesDetails({ delivered_at: recent, posted_at: old }, filters, now), true)
  assert.equal(matchesDetails({ delivered_at: old, posted_at: recent }, filters, now), false)
  assert.equal(matchesDetails({ delivered_at: null }, filters, now), false)
})
