import path from 'node:path'
import { test as base, expect } from '@playwright/test'

const SHOTS = process.env.E2E_SCREENSHOT_DIR || 'test-results/screenshots'
export const API = `http://127.0.0.1:${process.env.E2E_API_PORT || 8010}/api`

// Every test fails on a console error or an uncaught page error.
export const test = base.extend({
  page: async ({ page }, run) => {
    const errors = []
    page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
    page.on('pageerror', (e) => errors.push(e.message))
    // The suites read the English UI; the demo shop's own language is Hindi.
    await page.addInitScript(() => localStorage.getItem('ss.lang') || localStorage.setItem('ss.lang', 'en'))
    await run(page)
    expect(errors, 'console errors').toEqual([])
  },
})
export { expect }

// focus: a locator to bring into view first (the chat wall scrolls smoothly).
export async function shot(page, name, focus) {
  if (focus) await focus.scrollIntoViewIfNeeded()
  await page.waitForTimeout(400)
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) })
}

export const chatOf = (page) => page.getByRole('region', { name: 'Bot chat' })

// The newest bot bubble containing `text` (bubbles are the pop-in rows of the chat wall).
export const bubble = (page, text) => chatOf(page).locator('.animate-pop-in').filter({ hasText: text }).last()

export const sendDemoFile = (page, label) => page.getByRole('button', { name: `Send ${label} to the bot` }).click()

export async function say(page, text) {
  const box = chatOf(page).getByRole('textbox')
  await box.fill(text)
  await box.press('Enter')
}
