import assert from 'node:assert/strict'
import test from 'node:test'
import { experienceLevel, jobSource } from '../src/jobFilters.js'

test('minimum required years take precedence over seniority labels', () => {
  for (const [snippet, level] of [
    ['0–2 years of relevant experience', 'entry'],
    ['2+ years of experience', 'entry'],
    ['3 to 5 yrs experience', 'mid'],
    ['Experience: 5–7 years', 'mid'],
    ['6+ years of professional software engineering experience', 'senior'],
    ['At least 9 years developing websites', 'senior'],
    ['10+ YOE', 'lead'],
    ['12 years’ experience', 'lead'],
  ]) assert.equal(experienceLevel({ title: 'Junior Engineer', snippet }), level, snippet)
})

test('internships and missing requirements have independent options', () => {
  for (const [title, level] of [
    ['Engineering Intern', 'intern'],
    ['Data Scientist, New Grad', 'entry'],
    ['Backend Engineer II', 'mid'],
    ['Sr. Data Engineer', 'senior'],
    ['Staff Engineer', 'lead'],
    ['Product Designer', 'unknown'],
    ['Engineering Manager (4–7 years)', 'mid'],
  ]) assert.equal(experienceLevel({ title, snippet: 'Founded 20 years ago.' }), level, title)
  assert.equal(experienceLevel({ title: 'Intern', snippet: '1 year of experience' }), 'intern')
})

test('Ashby links keep their syndication attribution', () => {
  assert.equal(jobSource({ source: 'Simplify', url: 'https://jobs.ashbyhq.com/team/abc' }), 'Ashby via Simplify')
  assert.equal(jobSource({ source: 'Wellfound' }), 'Wellfound')
})
