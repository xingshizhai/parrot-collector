/**
 * helpers.js — 共享测试工具
 */

/**
 * Parse raw SSE text (e.g. 'event: foo\ndata: {...}\n\n') into
 * [{event, data}, ...] so they can be dispatched programmatically.
 */
function parseSSEBody(sseBody) {
  const events = []
  const blocks = sseBody.split('\n\n').filter(Boolean)
  for (const block of blocks) {
    let eventType = 'message'
    let data = ''
    for (const line of block.split('\n')) {
      if (line.startsWith('event: ')) eventType = line.slice(7).trim()
      else if (line.startsWith('data: '))  data      = line.slice(6).trim()
    }
    events.push({ event: eventType, data })
  }
  return events
}

/**
 * 导航到页面并等待 React 渲染完成。
 *
 * 不使用 waitForLoadState('networkidle')，因为 SSE (/api/devices/events) 和
 * MJPEG (/api/stream.mjpeg) 长连接会导致 networkidle 永远不触发。
 *
 * Options:
 *   timeout   — ms to wait for sidebar (default 8000)
 *   sseBody   — raw SSE text to dispatch as audio_level events after mount.
 *               The text is parsed and each event is dispatched via a mocked
 *               EventSource (window.EventSource is replaced by addInitScript
 *               so the component never makes a real network request).
 *               Example: 'event: audio_level\ndata: {"level": -25.5}\n\n'
 */
export async function gotoAndWait(page, path, { timeout = 8000, sseBody = '' } = {}) {
  const sseEvents = sseBody ? parseSSEBody(sseBody) : []

  // Replace window.EventSource with a controllable mock before any page
  // scripts run. The mock instance is stored in window.__mockSSE so tests
  // can dispatch events into it after the component has mounted.
  // This prevents real SSE requests and avoids route.fulfill() limitations
  // with streaming responses.
  await page.addInitScript(() => {
    window.__mockSSE = null
    class MockEventSource extends EventTarget {
      constructor(url) {
        super()
        this.url = url
        this.readyState = 1  // OPEN
        window.__mockSSE = this
      }
      close() { this.readyState = 2 }
    }
    MockEventSource.CONNECTING = 0
    MockEventSource.OPEN      = 1
    MockEventSource.CLOSED    = 2
    window.EventSource = MockEventSource
  })

  // MJPEG still needs a route mock to avoid ERR_FAILED console errors.
  await page.route('**/api/stream.mjpeg', route => route.fulfill({
    status: 200, contentType: 'multipart/x-mixed-replace; boundary=mjpeg', body: '',
  }))

  await page.goto(path)
  await page.waitForLoadState('domcontentloaded')
  // Wait for the sidebar — reliable signal that React has mounted
  await page.waitForSelector('.ant-layout-sider', { timeout })

  // Dispatch queued SSE events into the mock EventSource instance.
  // Wait until the Collect page's useEffect has run (it creates the EventSource),
  // which guarantees addEventListener('audio_level', ...) is already registered.
  if (sseEvents.length > 0) {
    await page.waitForFunction(() => window.__mockSSE !== null, { timeout: 5000 })
    for (const { event, data } of sseEvents) {
      await page.evaluate(({ event, data }) => {
        window.__mockSSE.dispatchEvent(new MessageEvent(event, { data }))
      }, { event, data })
    }
  }
}

/** Mock device connected */
export function mockDeviceConnected(page, overrides = {}) {
  return page.route('/api/devices', route =>
    route.fulfill({
      status:      200,
      contentType: 'application/json',
      body:        JSON.stringify({
        devices: [{
          id: 'rk3568-1', name: 'RK3568 #1', type: 'rk3568',
          connected: true, address: '192.168.1.222',
          capturing: true, session_id: '20260502_120000',
          video_frames: 100,
          audio_level_db: -60.0, camera_open: true,
          ...overrides,
        }],
      }),
    })
  )
}

/** Mock device disconnected */
export function mockDeviceDisconnected(page) {
  return page.route('/api/devices', route =>
    route.fulfill({
      status:      200,
      contentType: 'application/json',
      body:        JSON.stringify({ devices: [] }),
    })
  )
}
