import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { defaults } from './themes'
import { sampleJobs } from './sample'

const running = (run) => run && ['queued', 'running'].includes(run.status)

export function useWorkspace(user, notify, endSession) {
  const [jobs, setJobs] = useState(user ? [] : sampleJobs)
  const [incoming, setIncoming] = useState([])
  const [settings, setSettings] = useState({ ...defaults, ...user?.settings })
  const [loading, setLoading] = useState(Boolean(user))
  const [progress, setProgress] = useState(null)
  const [reconnecting, setReconnecting] = useState(false)
  const requests = useRef(new Map())
  const knownIds = useRef(new Set())
  const initial = useRef(true)
  const requestedRun = useRef(null)
  const lastFinished = useRef(null)
  const autoSync = useRef(Boolean(user?.onboarded))
  const [report, setReport] = useState(null)
  const generation = useRef(0)
  const revisions = useRef(new Map())
  const userId = user?.id
  const config = { headers: { 'X-Workspace-Id': String(userId) } }
  useEffect(() => {
    const queues = requests.current
    return () => {
      for (const queue of queues.values()) queue.pending.length = 0
      queues.clear()
    }
  }, [])

  // Overlay pending edits in issue order. A failed request removes only its own changes.
  function edit(key, original, changes, send, render) {
    if (!userId) {
      render({ ...original, ...changes })
      return
    }
    const queues = requests.current
    const queue = queues.get(key) || { confirmed: original, pending: [] }
    queues.set(key, queue)
    const repaint = () =>
      render(Object.assign({}, queue.confirmed, ...queue.pending.map((item) => item.changes)))
    queue.pending.push({ changes, send })
    repaint()
    if (queue.pending.length > 1) return
    async function drain() {
      while (queue.pending.length) {
        const next = queue.pending[0]
        try {
          const response = await next.send(queue.confirmed)
          queue.confirmed = { ...queue.confirmed, ...response.data }
        } catch {
          notify('Could not save your change. The previous value was restored.')
        }
        if (!queue.pending.length) return
        revisions.current.set(key, (revisions.current.get(key) || 0) + 1)
        queue.pending.shift()
        repaint()
      }
      queues.delete(key)
    }
    void drain()
  }

  function editJob(job, changes) {
    const local = { ...changes }
    if (changes.status) {
      local.applied = ['Applied', 'Interviewing', 'Offer', 'Rejected'].includes(changes.status)
      if (changes.status !== 'Dismissed') local.feedback = ''
      if (!local.applied && changes.status !== 'Dismissed') local.applied_at = null
      if (local.applied && !job.applied_at) local.applied_at = new Date().toISOString()
    }
    edit(
      job.id,
      job,
      local,
      () => api.patch('/jobs/' + job.id, changes, config),
      (updated) => setJobs((current) => current.map((item) => (item.id === job.id ? updated : item))),
    )
  }

  function editSettings(changes) {
    edit(
      'settings',
      settings,
      changes,
      (previous) => api.put('/settings', { ...previous, ...changes }, config),
      setSettings,
    )
  }

  const reveal = () => {
    for (const item of incoming) knownIds.current.add(item.id)
    setJobs((current) => [...incoming, ...current])
    setIncoming([])
  }
  const load = useCallback(
    async (signal) => {
      const started = new Map(revisions.current)
      const version = ++generation.current
      try {
        const { data } = await api.get('/jobs', { signal })
        if (signal.aborted || generation.current !== version) return
        const fresh = data.filter((item) => !knownIds.current.has(item.id))
        const showing = initial.current ? data : data.filter((item) => knownIds.current.has(item.id))
        setIncoming(initial.current ? [] : fresh)
        initial.current = !showing.length && !fresh.length
        knownIds.current = new Set(showing.map((item) => item.id))
        const pending = new Set(requests.current.keys())
        setJobs((current) => {
          const previous = new Map(current.map((item) => [item.id, item]))
          return showing.map((item) => {
            const edited = pending.has(item.id) || revisions.current.get(item.id) !== started.get(item.id)
            return edited ? previous.get(item.id) || item : item
          })
        })
      } catch (error) {
        if (!signal.aborted) {
          if (error.response?.status === 401) endSession(null)
          else notify('Could not load jobs. Try syncing again.')
        }
      } finally {
        if (!signal.aborted) setLoading(false)
      }
    },
    [notify, endSession],
  )

  const start = useCallback(async (kind = 'sync', trigger = 'manual', signal = undefined) => {
    if (kind === 'sync') {
      if (requestedRun.current) return
      // Ignore older snapshots until the server tells us which run to follow.
      requestedRun.current = 'pending'
    }
    setProgress({ kind, status: 'queued', message: 'Starting…' })
    try {
      const { data } = await api.post(kind === 'sync' ? '/sync' : '/agent-apply', null, {
        signal, params: kind === 'sync' ? { trigger } : undefined,
      })
      if (signal?.aborted) return
      if (kind === 'sync') {
        requestedRun.current = data.job_id
        setProgress({ kind, id: data.job_id, status: 'queued', message: 'Checking job boards…' })
      }
    } catch (error) {
      if (kind === 'sync') requestedRun.current = null
      if (signal?.aborted) return
      setProgress(null)
      notify(error.response?.data?.detail || 'Request failed. Please try again.')
    }
  }, [notify])

  useEffect(() => {
    if (!userId || !user.onboarded) return
    const controller = new AbortController()
    const { signal } = controller
    // Only an already-onboarded workspace needs a POST on mount. Finishing
    // onboarding queues its own sync. Defer past StrictMode's setup/cleanup.
    const opening = window.setTimeout(() => {
      if (!autoSync.current) return
      autoSync.current = false
      void start('sync', 'open', signal)
    }, 0)
    const events = new EventSource(api.defaults.baseURL + '/events?account=' + userId, {
      withCredentials: true,
    })
    const active = new Map()
    let retry
    const clearRetry = () => {
      window.clearInterval(retry)
      retry = undefined
    }
    events.onopen = () => {
      clearRetry()
      setReconnecting(false)
    }
    events.onerror = () => {
      setReconnecting(true)
      if (!retry)
        retry = window.setInterval(async () => {
          try {
            const { data } = await api.get('/events/latest', { signal, params: { account: userId } })
            if (!signal.aborted) {
              data.forEach(receive)
              if (!data.length) void load(signal)
            }
          } catch (error) {
            if (error.response?.status === 401 && !signal.aborted) endSession(null)
          }
        }, 6000)
    }
    events.addEventListener('session-ended', () => {
      events.close()
      endSession(null)
    })
    events.onmessage = (event) => receive(JSON.parse(event.data))
    function receive(run) {
      // A proxy can release buffered progress after polling saw completion.
      if (run.kind === 'sync' && run.id === lastFinished.current) {
        active.delete('sync')
        return
      }
      if (run.kind === 'sync' && requestedRun.current) {
        if (requestedRun.current !== run.id) return
        if (!running(run)) {
          requestedRun.current = null
          initial.current = true
          active.set(run.kind, run)
        }
      }
      if (run.kind === 'sync' && run.status === 'completed' && run.results?.daily_target) {
        setReport(run.results)
      }
      if (running(run)) {
        active.set(run.kind, run)
        if (!requestedRun.current || run.kind === 'sync') setProgress(run)
      } else {
        if (run.kind === 'sync') lastFinished.current = run.id
        const seen = active.delete(run.kind)
        if (!requestedRun.current) setProgress([...active.values()].at(-1) || null)
        if (seen || run.status === 'completed') void load(signal)
        if (seen || run.status === 'failed') notify(run.message)
      }
    }
    void load(signal)
    return () => {
      controller.abort()
      window.clearTimeout(opening)
      clearRetry()
      events.close()
    }
  }, [userId, user?.onboarded, load, notify, endSession, start])

  // Some reverse proxies buffer EventSource messages. Follow the exact job
  // returned by POST as a fallback, including quick runs between snapshots.
  useEffect(() => {
    if (!progress?.id || progress.id !== requestedRun.current) return
    const id = progress.id
    const controller = new AbortController()
    const { signal } = controller
    let timer
    async function poll() {
      try {
        const { data } = await api.get('/resume/status/' + id, { signal })
        if (signal.aborted || requestedRun.current !== id) return
        if (!running(data)) {
          lastFinished.current = id
          requestedRun.current = null
          initial.current = true
          if (data.status === 'completed' && data.daily_target) setReport(data)
          setProgress(null)
          notify(data.message)
          void load(new AbortController().signal)
          return
        }
        setProgress({ ...data, id, kind: 'sync' })
      } catch (error) {
        if (signal.aborted || requestedRun.current !== id) return
        if (error.response?.status === 401) return endSession(null)
        if (error.response?.status === 404) {
          requestedRun.current = null
          setProgress(null)
          notify('Sync status unavailable. Please try again.')
          return
        }
      }
      timer = window.setTimeout(poll, 3000)
    }
    timer = window.setTimeout(poll, 3000)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [progress?.id, endSession, notify, load])

  return {
    jobs,
    settings,
    editSettings,
    editJob,
    progress,
    report,
    reconnecting,
    busy: loading || running(progress),
    incoming,
    reveal,
    start,
  }
}
