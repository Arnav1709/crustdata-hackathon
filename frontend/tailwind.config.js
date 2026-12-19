// Colours are RGB triplets in CSS vars (src/styles/index.css) so opacity modifiers work.
const v = (name) => `rgb(var(--${name}) / <alpha-value>)`
const tone = (name) => ({ DEFAULT: v(name), strong: v(`${name}-strong`), soft: v(`${name}-soft`) })

/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ['selector', '[data-theme="dark"]'],
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        bg: v('bg'),
        surface: { DEFAULT: v('surface'), 2: v('surface-2') },
        ink: v('ink'),
        fg: v('fg'),
        muted: v('muted'),
        accent: { DEFAULT: v('accent'), fg: v('accent-fg') },
        'on-fill': v('on-fill'),
        marigold: tone('marigold'),
        chili: tone('chili'),
        jade: tone('jade'),
        violet: tone('violet'),
        sky: tone('sky'),
      },
      fontSize: { 13: ['0.8125rem', { lineHeight: '1.25rem' }] },
      borderColor: { DEFAULT: v('ink') },
      borderWidth: { 1.5: '1.5px', 3: '3px' },
      borderRadius: { card: '14px', control: '10px' },
      fontFamily: {
        display: ['"Bricolage Grotesque"', 'Inter', '"Noto Sans Devanagari"', 'system-ui', 'sans-serif'],
        sans: ['Inter', '"Noto Sans Devanagari"', 'system-ui', '-apple-system', '"Segoe UI"', 'sans-serif'],
      },
      boxShadow: {
        'hard-xs': '2px 2px 0 0 var(--shadow)',
        'hard-sm': '3px 3px 0 0 var(--shadow)',
        hard: '4px 4px 0 0 var(--shadow)',
        'hard-lg': '6px 6px 0 0 var(--shadow)',
      },
      keyframes: {
        popIn: { from: { opacity: 0, transform: 'translateY(6px) scale(.97)' }, to: { opacity: 1, transform: 'none' } },
        fadeIn: { from: { opacity: 0 }, to: { opacity: 1 } },
        flash: { '0%': { backgroundColor: 'rgb(var(--marigold) / .45)' }, '100%': { backgroundColor: 'transparent' } },
        blink: { '0%, 80%, 100%': { opacity: 0.25, transform: 'translateY(0)' }, '40%': { opacity: 1, transform: 'translateY(-2px)' } },
        pulseDot: { '0%': { boxShadow: '0 0 0 0 rgb(var(--jade) / .55)' }, '100%': { boxShadow: '0 0 0 7px rgb(var(--jade) / 0)' } },
      },
      animation: {
        'pop-in': 'popIn 220ms cubic-bezier(.2,.9,.3,1.2) both',
        'fade-in': 'fadeIn 160ms ease-out both',
        flash: 'flash 1.4s ease-out',
        blink: 'blink 1.1s infinite ease-in-out',
        'pulse-dot': 'pulseDot 1.6s infinite',
      },
    },
  },
  plugins: [],
}
