import { API, expect, shot, test } from './fixtures'

const ROUTES = ['/', '/overview', '/inventory', '/forecasts', '/reorder', '/vendors', '/signals', '/settings']

for (const [lang, theme] of [
  ['en', 'light'],
  ['hi', 'dark'],
]) {
  test(`every page renders in ${lang} / ${theme}`, async ({ page }) => {
    await page.addInitScript(([l, th]) => {
      localStorage.setItem('ss.lang', l)
      localStorage.setItem('ss.theme', th)
    }, [lang, theme])
    for (const route of ROUTES) {
      await page.goto(route)
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
      await page.waitForTimeout(600) // let live queries settle before the screenshot
      const name = route === '/' ? 'live' : route.slice(1)
      await shot(page, `pages-${lang}-${theme}-${name}`)
    }
  })
}

test.describe('bot link on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('forecasts open in the shop language, most urgent product first, no sideways scroll', async ({ page, request }) => {
    const shop = (await (await request.get(`${API}/shops`)).json()).find((s) => s.is_demo)
    await page.addInitScript(() => localStorage.removeItem('ss.lang'))
    await page.goto(`/forecasts?shop=${shop.id}`)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('मांग का अनुमान')
    const items = page.locator('section').filter({ has: page.getByRole('heading', { name: 'सामान', exact: true }) }).getByRole('button')
    await expect(items.first()).toHaveAttribute('aria-current', 'true')
    const days = (await items.getByText(/^[\d.]+ दिन$/).allTextContents()).slice(0, 4).map(parseFloat)
    expect(days).toHaveLength(4)
    expect(days).toEqual([...days].sort((a, b) => a - b))
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await shot(page, 'pages-phone-hi-forecasts')
  })
})
