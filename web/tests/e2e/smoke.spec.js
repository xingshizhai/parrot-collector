/**
 * smoke.spec.js — SPA load & navigation smoke tests
 *
 * 每个页面必须：
 *   1. 直接访问（模拟浏览器刷新）返回 HTTP 200
 *   2. React 正常挂载（侧边栏可见）
 *   3. 零 JS 控制台错误
 */
import { test, expect } from '@playwright/test'
import { gotoAndWait } from './helpers.js'

const PAGES = [
  { path: '/',         label: '仪表盘' },
  { path: '/collect',  label: '采集' },
  { path: '/media',    label: '媒体库' },
  { path: '/sessions', label: '录制会话' },
  { path: '/segments', label: '片段库' },
  { path: '/training', label: '训练' },
  { path: '/config',   label: '系统设置' },
]

for (const { path, label } of PAGES) {
  test(`${label} (${path}) — 直接访问返回 200`, async ({ page }) => {
    const res = await page.goto(path)
    expect(res.status(), `${path} 应返回 200`).toBe(200)
  })

  test(`${label} (${path}) — React 正常渲染，无 JS 错误`, async ({ page }) => {
    const errors = []
    page.on('pageerror', err => errors.push(err.message))
    // Ignore "Failed to fetch" for aborted SSE/MJPEG — not a real error
    page.on('console', msg => {
      if (msg.type() === 'error'
          && !msg.text().includes('stream.mjpeg')
          && !msg.text().includes('api/events'))
        errors.push(msg.text())
    })

    await gotoAndWait(page, path)

    await expect(page.locator('.ant-layout-sider')).toBeVisible()
    expect(errors, `${path} 存在 JS 错误: ${errors.join(' | ')}`).toHaveLength(0)
  })

  test(`${label} (${path}) — 当前菜单项高亮`, async ({ page }) => {
    await gotoAndWait(page, path)
    const active = page.locator('.ant-menu-item-selected')
    await expect(active).toBeVisible()
  })
}
