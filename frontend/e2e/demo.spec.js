import { API, bubble, chatOf, expect, sendDemoFile, shot, test } from './fixtures'

// One preloaded demo shop shared by the steps, so they run in order.
test.describe.configure({ mode: 'serial' })

const meter = (page, name) => page.getByRole('meter', { name: `Stock of ${name}` })
const qty = async (page, name) => Number(await meter(page, name).getAttribute('aria-valuenow'))

test.beforeEach(async ({ page }) => {
  await page.goto('/live')
  await expect(page.getByTestId('live-dot')).toHaveAttribute('data-connected', 'true')
  await expect(meter(page, 'Paracetamol 500mg')).toBeVisible()
})

test('text question gets a numeric stock answer', async ({ page }) => {
  const started = Date.now()
  await chatOf(page).getByRole('button', { name: 'ORS ka kitna stock hai?' }).click()
  await expect(bubble(page, 'ORS sachets')).toContainText(/\d/, { timeout: 3_000 })
  expect(Date.now() - started).toBeLessThan(3_000)
  await shot(page, '01-text-question', bubble(page, 'ORS sachets'))
})

test('voice note updates stock bars and raises the Paracetamol alert', async ({ page }) => {
  const before = await qty(page, 'Paracetamol 500mg')
  await sendDemoFile(page, 'Voice: PCM 12, ORS 8, Cetirizine 5 sold')
  await expect(bubble(page, 'सुन लिया')).toContainText('Paracetamol 500mg −12', { timeout: 5_000 })
  await expect(meter(page, 'Paracetamol 500mg')).toHaveAttribute('aria-valuenow', String(before - 12))
  // The changed rows move to the top of Stock levels, the low one (Paracetamol) first, on screen.
  await expect(page.locator('[data-testid^="stock-row-"]').first()).toContainText('Paracetamol 500mg')
  await expect(meter(page, 'Paracetamol 500mg')).toBeInViewport()
  await expect(page.getByText(/Paracetamol 500mg .*→ .*left/).first()).toBeVisible()
  await shot(page, '02-voice-note-stock-bars')
  await expect(bubble(page, 'ख़त्म').filter({ hasText: 'Paracetamol 500mg' })).toBeVisible({ timeout: 15_000 })
  await shot(page, '03-stockout-alert', bubble(page, 'ख़त्म').filter({ hasText: 'Paracetamol 500mg' }))
})

test("today's bills auto-save, and a resend changes nothing", async ({ page }) => {
  await sendDemoFile(page, "Today's bills (PDF)")
  await expect(bubble(page, '38 बिल')).toContainText('0 डुप्लीकेट', { timeout: 15_000 })
  await shot(page, '04-billing-auto-saved', bubble(page, '38 बिल'))
  const after = await qty(page, 'Paracetamol 500mg')
  await sendDemoFile(page, "Today's bills (PDF)")
  await expect(bubble(page, 'मिल चुकी')).toContainText('दोबारा नहीं जोड़ा')
  await page.waitForTimeout(1_000)
  expect(await qty(page, 'Paracetamol 500mg')).toBe(after)
  await shot(page, '05-billing-duplicate', bubble(page, 'मिल चुकी'))
})

test('Simulate 6 am creates signal cards', async ({ page }) => {
  await page.getByRole('button', { name: 'Simulate 6 am signals' }).click()
  await expect(page.getByText(/Signal: .*×/).first()).toBeVisible({ timeout: 10_000 })
  await shot(page, '06-simulate-6am-feed')
  await page.goto('/signals')
  await expect(page.getByText('Dengue cases rising in Nagpur').first()).toBeVisible()
  await expect(page.getByText('Christmas').first()).toBeVisible()
  await shot(page, '07-signals-page')
})

test("today's bills → shortage message with vendor prices and WhatsApp links (0 credits)", async ({ page, request }) => {
  const short = bubble(page, 'ये जल्द ख़त्म हो सकते हैं')
  await expect(short).toBeVisible({ timeout: 15_000 })
  await expect(short).toContainText('Mahesh Traders')
  const wa = short.getByRole('link', { name: /💬/ })
  await expect(wa.first()).toHaveAttribute('href', /^https:\/\/wa\.me\/\d+\?text=/)
  await expect(short.getByRole('button', { name: /ऑर्डर/ }).first()).toBeVisible()
  const calls = await (await request.get(`${API}/events?types=crustdata.call`, { headers: { 'X-Shop-Id': '1' } })).json()
  expect(calls).toEqual([])
  await shot(page, '08-shortage-vendors', short)
})

test('order → pay page → "I\'ve paid" → order placed with ETA and WhatsApp link', async ({ page }) => {
  const short = bubble(page, 'ये जल्द ख़त्म हो सकते हैं')
  await short.getByRole('button', { name: /ऑर्डर/ }).first().click()
  const order = bubble(page, 'भुगतान करें')
  const payLink = order.getByRole('link', { name: /भुगतान करें/ })
  await expect(payLink).toHaveAttribute('href', /\/pay\/[A-Za-z0-9_-]+$/)
  await shot(page, '09-order-pay-link', order)
  const href = await payLink.getAttribute('href')
  await page.goto(new URL(href).pathname)
  await expect(page.getByRole('link', { name: /UPI/ })).toHaveAttribute('href', /^upi:\/\/pay\?pa=[^&]+@[^&]+&pn=.+&am=\d+\.\d{2}&cu=INR/)
  await shot(page, '10-pay-page')
  await page.getByRole('button', { name: /मैंने भुगतान कर दिया|I.ve paid/ }).click()
  await expect(page.getByText(/भुगतान हो गया|Paid ✓/).first()).toBeVisible()
  await shot(page, '11-paid')
  await page.goto('/live')
  const placed = bubble(page, 'का भुगतान हो गया')
  await expect(placed).toBeVisible({ timeout: 10_000 })
  await expect(placed.getByRole('link', { name: /WhatsApp|ऑर्डर भेजें/ }).first()).toHaveAttribute('href', /^https:\/\/wa\.me\//)
  await shot(page, '12-order-placed', placed)
})
