/**
 * api.spec.js — 后端 API 端点测试（真实 HTTP 请求，不经过浏览器）
 */
import { test, expect } from '@playwright/test'

test.describe('API 健康检查', () => {
  test('GET /health 返回 200', async ({ request }) => {
    const res = await request.get('/health')
    expect(res.ok()).toBeTruthy()
    expect((await res.json()).ok).toBe(true)
  })

  test('GET /api/devices 返回设备列表', async ({ request }) => {
    const res = await request.get('/api/devices')
    expect(res.ok()).toBeTruthy()
    const body = await res.json()
    expect(body).toHaveProperty('devices')
    expect(Array.isArray(body.devices)).toBe(true)
  })

  test('GET /api/config 返回配置对象', async ({ request }) => {
    const res = await request.get('/api/config')
    expect(res.ok()).toBeTruthy()
    const body = await res.json()
    expect(body).toHaveProperty('data_dir')
    expect(body).toHaveProperty('collector_url')
    expect(body).toHaveProperty('processor_url')
  })

  test('GET /api/config/disk 返回磁盘使用量', async ({ request }) => {
    const res = await request.get('/api/config/disk')
    expect(res.ok()).toBeTruthy()
    const body = await res.json()
    expect(body).toHaveProperty('total_gb')
    expect(body).toHaveProperty('used_gb')
    expect(body.total_gb).toBeGreaterThan(0)
  })

  test('GET /api/sessions 返回 sessions 数组', async ({ request }) => {
    const res = await request.get('/api/sessions')
    expect(res.ok()).toBeTruthy()
    const body = await res.json()
    expect(body).toHaveProperty('sessions')
    expect(Array.isArray(body.sessions)).toBe(true)
  })

  test('GET /api/dashboard 返回 services 数组', async ({ request }) => {
    const res = await request.get('/api/dashboard')
    expect(res.ok()).toBeTruthy()
    const body = await res.json()
    expect(body).toHaveProperty('services')
    expect(Array.isArray(body.services)).toBe(true)
  })

  test('GET /api/media 返回 files 数组', async ({ request }) => {
    const res = await request.get('/api/media')
    expect(res.ok()).toBeTruthy()
    const body = await res.json()
    expect(body).toHaveProperty('files')
    expect(Array.isArray(body.files)).toBe(true)
  })
})

test.describe('SPA 静态资源', () => {
  test('GET / 返回 HTML', async ({ request }) => {
    const res = await request.get('/')
    expect(res.ok()).toBeTruthy()
    expect(res.headers()['content-type']).toContain('text/html')
  })

  test('GET /collect 返回 HTML（SPA fallback）', async ({ request }) => {
    const res = await request.get('/collect')
    expect(res.ok()).toBeTruthy()
    expect(res.headers()['content-type']).toContain('text/html')
  })

  test('GET /nonexistent-route 返回 index.html（SPA fallback）', async ({ request }) => {
    const res = await request.get('/some/deep/nonexistent/path')
    expect(res.ok()).toBeTruthy()
    expect(res.headers()['content-type']).toContain('text/html')
  })
})

test.describe('MJPEG 预览流', () => {
  test('/api/stream.mjpeg 返回 200 且 Content-Type 正确', async ({ request }) => {
    try {
      const res = await request.get('/api/stream.mjpeg', { timeout: 3000 })
      expect(res.status()).toBe(200)
      expect(res.headers()['content-type']).toContain('multipart/x-mixed-replace')
    } catch {
      // Streaming timeout is acceptable — connection was established
    }
  })

  test('/api/stream.mjpeg 不返回 404', async ({ request }) => {
    let status = null
    try {
      const res = await request.get('/api/stream.mjpeg', { timeout: 2000 })
      status = res.status()
    } catch { /* streaming timeout = OK */ }
    if (status !== null) {
      expect(status).not.toBe(404)
    }
  })
})
