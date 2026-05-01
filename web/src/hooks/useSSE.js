import { useEffect } from 'react'

export function useSSE(onEvent) {
  useEffect(() => {
    const es = new EventSource('/api/events')

    es.addEventListener('service_event', e => {
      try { onEvent(JSON.parse(e.data)) } catch {}
    })
    es.addEventListener('state', e => {
      try { onEvent({ _type: 'state', ...JSON.parse(e.data) }) } catch {}
    })

    return () => es.close()
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps
}
