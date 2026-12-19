import { expect, shot, test } from './fixtures'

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
