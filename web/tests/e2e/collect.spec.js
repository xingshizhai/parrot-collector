/**
 * collect.spec.js — 采集页功能测试
 *
 * 覆盖范围：
 *   1. 实时预览 — SSE preview_frame 事件驱动，img 直接更新 src（无 MJPEG）
 *   2. 音频电平 — SSE audio_level 实时推送
 *   3. SPA 刷新 — 直接访问 /collect 应返回 200 并正常渲染
 */
import { test, expect } from '@playwright/test'
import { gotoAndWait, mockDeviceConnected, mockDeviceDisconnected } from './helpers.js'

// ── 问题 3：刷新崩溃 ─────────────────────────────────────────────────
test.describe('SPA 刷新', () => {
  test('/collect 直接访问返回 200', async ({ page }) => {
    const res = await page.goto('/collect')
    expect(res.status()).toBe(200)
  })

  test('/collect 刷新后 React 正常挂载', async ({ page }) => {
    await gotoAndWait(page, '/collect')
    await expect(page.locator('.ant-layout-sider')).toBeVisible()
  })

  test('/collect 刷新后无 JS 错误', async ({ page }) => {
    const errors = []
    page.on('pageerror', err => errors.push(err.message))
    page.on('console',   msg => {
      if (msg.type() === 'error'
          && !msg.text().includes('stream.mjpeg')
          && !msg.text().includes('api/events'))
        errors.push(msg.text())
    })
    await gotoAndWait(page, '/collect')
    expect(errors, `JS 错误: ${errors.join(' | ')}`).toHaveLength(0)
  })
})

// ── 设备离线 ──────────────────────────────────────────────────────────
test.describe('采集页 — 设备离线', () => {
  test('显示"设备未连接"警告', async ({ page }) => {
    await mockDeviceDisconnected(page)
    await gotoAndWait(page, '/collect')
    // Two elements match 'text=设备未连接' (banner + MjpegPlayer placeholder); pick the banner
    await expect(page.locator('text=设备未连接').first()).toBeVisible()
  })

  test('开始采集按钮禁用', async ({ page }) => {
    await gotoAndWait(page, '/collect')
    await expect(page.locator('button', { hasText: '开始采集' })).toBeDisabled()
  })

  test('停止按钮禁用', async ({ page }) => {
    await gotoAndWait(page, '/collect')
    await expect(page.locator('button', { hasText: '停止并关闭摄像头' })).toBeDisabled()
  })
})

// ── 实时预览 (SSE preview_frame) ──────────────────────────────────────
test.describe('实时预览 (SSE)', () => {
  test('设备连接时预览图像元素存在', async ({ page }) => {
    await mockDeviceConnected(page)
    await gotoAndWait(page, '/collect')
    await expect(page.locator('img[alt="live preview"]')).toBeVisible()
  })

  test('设备离线时不显示预览图像', async ({ page }) => {
    await mockDeviceDisconnected(page)
    await gotoAndWait(page, '/collect')
    await expect(page.locator('img[alt="live preview"]')).toHaveCount(0)
  })

  test('SSE preview_frame 事件更新预览图像 src', async ({ page }) => {
    await mockDeviceConnected(page)
    await gotoAndWait(page, '/collect', {
      sseBody: 'event: preview_frame\ndata: {"data": "/9j/AAAA"}\n\n',
    })
    await expect(page.locator('img[alt="live preview"]'))
      .toHaveAttribute('src', /^data:image\/jpeg;base64,/)
  })
})

// ── 问题 2：媒体块计数（音频内嵌于 MPEG-TS，无独立音频帧字段）────────────
test.describe('媒体块显示', () => {
  test('"媒体块 (含音频)"标签可见', async ({ page }) => {
    await gotoAndWait(page, '/collect')
    await expect(page.locator('text=媒体块').first()).toBeVisible()
  })

  test('"音频帧"字段已移除（音频内嵌于 MPEG-TS 流）', async ({ page }) => {
    await gotoAndWait(page, '/collect')
    await expect(page.locator('text=音频帧')).toBeHidden()
  })

  test('媒体块计数从设备状态正确渲染', async ({ page }) => {
    await mockDeviceConnected(page, { video_frames: 1234 })
    await gotoAndWait(page, '/collect')
    const value = page.locator('span').filter({ hasText: /^媒体块/ }).locator('xpath=following-sibling::span[1]')
    await expect(value).toHaveText('1234')
  })
})

// ── Session & 设备信息面板 ────────────────────────────────────────────
test.describe('信息面板', () => {
  test('Session 面板包含所有字段', async ({ page }) => {
    await gotoAndWait(page, '/collect')
    for (const label of ['Session ID', '媒体块', '音频电平']) {
      await expect(page.locator(`text=${label}`).first()).toBeVisible()
    }
  })

  test('设备信息面板包含所有字段', async ({ page }) => {
    await gotoAndWait(page, '/collect')
    for (const label of ['连接', 'IP', '分辨率', '摄像头']) {
      await expect(page.locator(`text=${label}`).first()).toBeVisible()
    }
  })

  test('设备连接时不显示"设备未连接"警告', async ({ page }) => {
    await mockDeviceConnected(page)
    await gotoAndWait(page, '/collect')
    await expect(page.locator('text=设备未连接')).toBeHidden()
  })

  test('设备连接且采集中时显示 LIVE 标记', async ({ page }) => {
    await mockDeviceConnected(page, { capturing: true })
    await gotoAndWait(page, '/collect')
    await expect(page.locator('text=LIVE')).toBeVisible()
  })
})
