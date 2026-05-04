/**
 * helpers.js — 共享测试工具
 */

/**
 * 导航到页面并等待 React 渲染完成。
 *
 * 不使用 waitForLoadState('networkidle')，因为 SSE (/api/events) 和
 * MJPEG (/api/stream.mjpeg) 长连接会导致 networkidle 永远不触发。
 */
export async function gotoAndWait(page, path, { timeout = 8000 } = {}) {
  // Fulfill SSE/MJPEG with empty responses instead of aborting — avoids ERR_FAILED console errors
  await page.route('**/api/events', route => route.fulfill({
    status: 200, contentType: 'text/event-stream', body: '',
  }))
  await page.route('**/api/stream.mjpeg', route => route.fulfill({
    status: 200, contentType: 'multipart/x-mixed-replace; boundary=mjpeg', body: '',
  }))

  await page.goto(path)
  await page.waitForLoadState('domcontentloaded')
  // Wait for the sidebar — reliable signal that React has mounted
  await page.waitForSelector('.ant-layout-sider', { timeout })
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
          video_frames: 100, audio_frames: 0,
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
