<img src="assets/icon.svg" width="64" height="64" alt="">

# StockSense Agent

An inventory agent for Indian shopkeepers. They chat with a Telegram bot (or the web chat on the dashboard): send a stock list and 2–3 months of sales once, then voice notes or the day's billing PDF. Every morning it checks rain, local disease news and festivals, adjusts the forecast, warns before something runs out, finds nearby distributors through Crustdata, drafts the WhatsApp quote request and ends in a UPI pay link. See [PRD.md](PRD.md).

## Requirements

- Python 3.12 via [uv](https://docs.astral.sh/uv/), Node 26 + npm
- macOS `say` + `ffmpeg` only to regenerate the demo voice notes (the committed ones in `data/demo/` work everywhere)
- Docker Desktop for `make up`

Copy `.env.example` to `.env`. Every key is optional; a missing one switches that integration off or to its fallback. Set `DEMO_MODE=true` for the demo: recorded transcripts and vision output (`data/demo/recorded.json`), fixture news and fixture vendors when a key is missing or a call fails.

## Run

| Command | What it does |
|---|---|
| `make setup` | `uv sync` + `npm install` |
| `make demo` | Writes `data/demo/` and (re)builds the demo shop *Priya Medical Store, Nagpur*: 40 products, 90 days of sales, 2 saved suppliers, forecasts |
| `make dev` | API on :8000 (reload) + Vite on :5173; open http://localhost:5173. One Ctrl-C stops both |
| `make up` | `docker compose up --build`: API on 127.0.0.1:8000, dashboard (nginx) on http://127.0.0.1:8080. `./data` is mounted |
| `make test` | ruff, pytest, eslint, vite build |
| `make e2e` | Playwright walkthrough (needs `npx playwright install chromium` once) |

Run exactly one API process per bot token: it long-polls Telegram, and a second poller steals its updates. Keep the API on localhost; the dashboard has no login.

## Demo script

Open the **Live demo** page (chat on the left, stock bars and the activity feed on the right). The *Demo files* tray sends the files in `data/demo/` into the chat as if the shopkeeper had sent them.

1. **Ask**: tap the quick message “ORS ka kitna stock hai?” and get the stock and days left from the database.
2. **Voice note**: send `04_voice_sold.ogg` (“आज PCM 12, ORS 8 और सिट्रीज़िन 5 बिके”). The reply lists the three changes, the bars move to the top of *Stock levels*, and a stockout alert for Paracetamol follows with the dengue reason.
3. **Today's bills**: send `03_billing_today.pdf`. It is saved automatically (“38 बिल, 108 आइटम”). Send it again: nothing is added twice.
4. **Simulate 6 am signals**: weather, festival and local news signals appear in the feed and on the *Signals* page.
5. **Find vendors**: tap *विक्रेता ढूंढें* on the Paracetamol alert. Saved and cached vendors come first, so a rerun spends no Crustdata credits; each has a WhatsApp button with the quote request filled in.
6. **Vendor reply**: tap *विक्रेता का जवाब जोड़ें*, send `08_vendor_reply.png`, pick the vendor, then Approve → Confirm order → Pay. The last message has a `upi://pay` link; the *Vendors* page shows the QR.
7. **New shop**: *New blank shop*, type `/start`, answer the onboarding questions, send `01_inventory.pdf`, Confirm, send `02_sales_90d.xlsx`, Confirm. Also try `07_register_page.jpg` (a handwritten register photo) and the other voice notes.

*Reset demo shop* restores the starting state.

## Telegram

Set `TELEGRAM_BOT_TOKEN` and start the API. `/start` onboards a new shop (share your number, name, type, location, language, stock list, sales). With `DEMO_MODE=true`, `/start demo` links your chat to the demo shop instead, so alerts, vendor lists and pay links arrive in Telegram while the dashboard shows the same conversation. Another chat can take the demo shop over with `/start demo-<DEMO_LINK_CODE>` when that code is set. Vendor quote requests go out through `wa.me` links that open WhatsApp with the message ready.

## Free-tier limits

- **Groq allows 100 requests per day per model** (rolling 24 h). A voice note costs 2 (speech-to-text + parsing), a typed update usually 0 (rule parser first). On a 429 the app moves to the next model and skips the exhausted one until its reset: chat `qwen/qwen3.8-27b` → `openai/gpt-oss-120b` → `openai/gpt-oss-20b` → Gemini; speech `whisper-large-v3-turbo` → `whisper-large-v3`. With every model exhausted, `DEMO_MODE` still answers the demo files from `recorded.json`.
- **Crustdata** charges credits per call. Vendor searches are cached for 30 days per shop and product group, and the morning news search for a city and day.

## Measuring

`cd backend && uv run python -m scripts.latency_bench --voice 3` starts its own API on a temp database and reports p50/p95 reply times for text and voice through the HTTP API (each voice note costs 2 Groq requests). `uv run python -m app.features.forecasting.backtest --shop 1` prints forecast accuracy against the moving-average baseline.
