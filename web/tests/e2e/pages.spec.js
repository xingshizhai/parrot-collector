/**
 * pages.spec.js — 各页面功能测试
 */
import { test, expect } from '@playwright/test'
import { gotoAndWait } from './helpers.js'

test.describe('仪表盘', () => {
  test('渲染 Ant Design 卡片', async ({ page }) => {
    await gotoAndWait(page, '/')
    await expect(page.locator('.ant-card').first()).toBeVisible()
  })
})

test.describe('媒体库', () => {
  test('渲染页面标题，无 JS 错误', async ({ page }) => {
    const errors = []
    page.on('pageerror', err => errors.push(err.message))
    await gotoAndWait(page, '/media')
    await expect(page.locator('h2').first()).toBeVisible()
    expect(errors).toHaveLength(0)
  })
})

test.describe('录制会话', () => {
  test('渲染表格或空状态，无 JS 错误', async ({ page }) => {
    const errors = []
    page.on('pageerror', err => errors.push(err.message))
    await gotoAndWait(page, '/sessions')
    // Either a table, empty state, or spinner — page must not be blank
    await expect(page.locator('.ant-table, .ant-empty, .ant-spin, .ant-card').first())
      .toBeVisible()
    expect(errors).toHaveLength(0)
  })
})

test.describe('系统设置', () => {
  test('显示 data_dir 字段', async ({ page }) => {
    await gotoAndWait(page, '/config')
    await expect(page.locator('text=数据目录').first()).toBeVisible()
  })

  test('显示磁盘使用量信息', async ({ page }) => {
    await gotoAndWait(page, '/config')
    // Disk usage is fetched async — wait a bit
    await expect(page.locator('text=/GB/').first()).toBeVisible({ timeout: 8000 })
  })

  test('保存按钮存在', async ({ page }) => {
    await gotoAndWait(page, '/config')
    // Ant Design inserts a space between 2-char Chinese labels: "保存" → "保 存"
    await expect(page.locator('button', { hasText: /保\s*存|Save/ }).first()).toBeVisible()
  })
})

test.describe('导航切换', () => {
  test('点击"采集"菜单跳转到 /collect', async ({ page }) => {
    await gotoAndWait(page, '/')
    await page.locator('.ant-menu-item', { hasText: '采集' }).click()
    await page.waitForURL('**/collect')
    // Two elements can match 'text=设备未连接' (banner + MjpegPlayer placeholder)
    await expect(page.locator('text=设备未连接').first()).toBeVisible()
  })

  test('点击"媒体库"菜单跳转到 /media', async ({ page }) => {
    await gotoAndWait(page, '/collect')
    await page.locator('.ant-menu-item', { hasText: '媒体库' }).click()
    await page.waitForURL('**/media')
    await expect(page.locator('h2').first()).toBeVisible()
  })

  test('点击"系统设置"菜单跳转到 /config', async ({ page }) => {
    await gotoAndWait(page, '/')
    await page.locator('.ant-menu-item', { hasText: '系统设置' }).click()
    await page.waitForURL('**/config')
    await expect(page.locator('text=数据目录').first()).toBeVisible()
  })
})
