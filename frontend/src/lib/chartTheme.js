const read = (name) => {
  const v = getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim()
  return v ? `rgb(${v})` : undefined
}

// Call inside render (after theme change) so colours follow the current theme.
export function chartTheme() {
  return {
    ink: read('ink'),
    fg: read('fg'),
    muted: read('muted'),
    grid: read('muted') && read('muted').replace(')', ' / 0.25)'),
    surface: read('surface'),
    series: [read('jade'), read('marigold'), read('violet'), read('sky'), read('chili')],
    jade: read('jade'),
    marigold: read('marigold'),
    chili: read('chili'),
    violet: read('violet'),
    sky: read('sky'),
  }
}
