import os from 'node:os'
import path from 'node:path'
import { defineConfig } from '@playwright/test'

const API_PORT = Number(process.env.E2E_API_PORT || 8010)
const WEB_PORT = Number(process.env.E2E_WEB_PORT || 5183)
const DATA_DIR = process.env.E2E_DATA_DIR || path.join(os.tmpdir(), 'stocksense-e2e')

// Keyless DEMO_MODE run: recorded transcripts/vision, fixture news and vendors, no Telegram poller.
const BLANK_KEYS = Object.fromEntries(
  ['TELEGRAM_BOT_TOKEN', 'GROQ_API_KEY', 'GEMINI_API_KEY', 'SARVAM_API_KEY', 'CRUSTDATA_API_KEY', 'WHATSAPP_TOKEN', 'DEMO_LINK_CODE'].map((k) => [k, '']),
)

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    viewport: { width: 1440, height: 900 },
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: `rm -rf "${DATA_DIR}" && mkdir -p "${DATA_DIR}" && cp -R ../data/demo "${DATA_DIR}/demo" && uv run python scripts/make_demo.py --preload && uv run uvicorn app.main:app --host 127.0.0.1 --port ${API_PORT}`,
      cwd: '../backend',
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      env: { ...BLANK_KEYS, DATA_DIR, DATABASE_URL: '', DEMO_MODE: 'true', ENABLE_BACKGROUND: 'true' },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `npx vite --host 127.0.0.1 --port ${WEB_PORT} --strictPort`,
      url: `http://127.0.0.1:${WEB_PORT}`,
      env: { API_TARGET: `http://127.0.0.1:${API_PORT}` },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
})
