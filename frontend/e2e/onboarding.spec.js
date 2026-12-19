import { bubble, chatOf, expect, say, sendDemoFile, shot, test } from './fixtures'

test('blank shop onboards in the web chat: stock PDF, sales XLSX, done', async ({ page }) => {
  await page.goto('/live')
  await expect(page.getByTestId('live-dot')).toHaveAttribute('data-connected', 'true')
  await page.getByRole('button', { name: 'New blank shop' }).click()
  await expect(chatOf(page).getByText('Say namaste')).toBeVisible()

  await say(page, '/start')
  await chatOf(page).getByRole('button', { name: 'English' }).click()
  await expect(bubble(page, 'What kind of shop do you have?')).toBeVisible()
  await chatOf(page).getByRole('button', { name: /Medicine \/ pharmacy/ }).click()
  await expect(bubble(page, 'name and city')).toBeVisible()
  await say(page, 'Sharma Medicos, Pune')
  await expect(bubble(page, 'is set up!')).toBeVisible({ timeout: 10_000 })
  await shot(page, '13-onboarding-profile')

  await sendDemoFile(page, 'Stock list (PDF)')
  const stock = bubble(page, '40 products (0 known, 40 new)')
  await expect(stock).toBeVisible({ timeout: 30_000 })
  await shot(page, '14-onboarding-stock-review', stock)
  await stock.getByRole('button', { name: /Confirm/ }).click()
  await expect(bubble(page, 'Saved 40 products')).toBeVisible()

  await sendDemoFile(page, '90-day sales (Excel)')
  const sales = bubble(page, 'Sales history')
  await expect(sales).toContainText('90 days', { timeout: 30_000 })
  await sales.getByRole('button', { name: /Confirm/ }).click()
  await expect(bubble(page, 'forecast is ready')).toBeVisible({ timeout: 20_000 })
  // The forecast from the sales history reaches Stock levels: low stock first.
  await expect(page.locator('[data-testid^="stock-row-"]').first()).toContainText(/Dolo 650|Paracetamol 500mg/, { timeout: 10_000 })
  await shot(page, '15-onboarding-done', bubble(page, 'forecast is ready'))

  await page.goto('/inventory')
  await expect(page.getByText('Paracetamol 500mg').first()).toBeVisible()
  await shot(page, '16-onboarded-inventory')
})
