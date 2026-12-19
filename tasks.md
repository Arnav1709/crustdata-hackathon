# Tasks: StockSense Agent implementation plan

Companion to [PRD.md](PRD.md). **Build rule (2026-12-19):** everything is written from scratch in this repo; StockSense and extinct are references, never copied. The active build plan is `.claude/runs/stocksense-agent/decomposition.md`. **PRD §N / FR-N / U-N** point there. Decisions and research behind them live in the Obsidian wiki (`~/obsidian/crustdata-hackathon`, start at `project-plan` and `decisions`).

## How to use this file

- Work **one task at a time, in order** within a milestone. Each task depends only on earlier ones (milestones M3 and M4 can run in parallel with M2 once M1 is done).
- A task is done only when **every acceptance check passes**. Write what was done, deviations and anything pending in `progress/T-NN_what_we_have_done.md`.
- If reality contradicts the plan (an API behaves differently, a free limit is lower), **stop and update this file, the PRD and the wiki** before improvising.
- Anything marked **verify** is an assumption about an outside API that must be checked when you get there.
- **$0 budget.** Every task that calls an outside API says which free tier it uses. Crustdata credits are logged in `agent_actions`.

### Template
```
### T-NN: Title
Goal · Depends · Files · Steps · Accept · Gotchas
```

### Target repo layout
```
crustdata-hackathon/
├── backend/                  # written from scratch (T-01)
│   ├── main.py               # FastAPI app (dashboard API)
│   ├── models/               # + alias, signal, vendor, quote_request, job, agent_action
│   ├── routers/              # + vendors.py, signals.py
│   ├── services/
│   │   ├── ai_client.py      # + Groq provider
│   │   ├── stt.py            # Groq Whisper → Sarvam fallback
│   │   ├── ingest.py         # PDF / Excel / CSV / image → rows, review summary
│   │   ├── matching.py       # product matching + aliases
│   │   ├── forecast_service.py  # rebuilt: backtest + per-product model choice
│   │   ├── reorder_point_calculator.py  # supply-side rules
│   │   ├── signals.py        # weather, Crustdata news, festivals
│   │   ├── crustdata.py      # company / person / contact / web search client
│   │   ├── vendors.py        # vendor search + contact cache
│   │   ├── quotes.py         # quote request state machine, reply parsing
│   │   └── whatsapp.py       # click-to-chat links + Cloud API (demo)
│   ├── bot/
│   │   ├── __main__.py       # python -m bot: long poll + scheduler + job pool
│   │   ├── telegram.py       # Bot API client (ported from extinct app/telegram.py)
│   │   ├── handlers/         # onboarding, files, voice, text, callbacks
│   │   ├── jobs.py           # jobs table runner (idempotent)
│   │   └── schedule.py       # daily per-shop jobs
│   ├── scripts/              # migrate.py, seed_demo_shop.py, stt_bench.py, backtest.py
│   └── tests/                # pytest + fixtures/ (sample PDFs, Excel, voice notes, images)
├── frontend/                 # written from scratch; design language inspired by StockSense
├── progress/                 # T-NN_what_we_have_done.md
├── docker-compose.yml        # api + bot + frontend
├── .env.example
├── PRD.md
└── tasks.md
```

### Milestones
| Milestone | Tasks | Demo |
|---|---|---|
| **M0: Base** | T-01 → T-03 | Skeleton runs from this repo |
| **M1: Onboarding** | T-04 → T-10 | U1–U5 |
| **M2: Daily updates** | T-11 → T-15 | U6–U9 |
| **M3: Forecasting** | T-16 → T-20 | U10–U11 |
| **M4: Signals + alerts** | T-21 → T-24 | U12 |
| **M5: Vendors** | T-25 → T-31 | U13–U16 |
| **M6: Dashboard + demo** | T-32 → T-35 | U17, full demo |

---

## Phase 0: Base (M0)

### T-01: Project skeleton (from scratch)
**Goal:** a new backend and frontend written in this repo, with nothing copied from natwest-cfp or extinct. Those repos are reference only.
**Depends:** none.
**Accept:** backend and frontend start; one command runs everything; all data lives under `data/`.

---

### T-02: Config, new env vars, test runner
**Goal:** one settings object for all new keys, and pytest running.
**Depends:** T-01.
**Files:** `backend/config.py`, `.env.example`, `backend/tests/conftest.py`, `backend/tests/test_smoke.py`, `backend/requirements.txt`.
**Steps:**
1. Add to `config.py` (pydantic-settings, as today): `TELEGRAM_BOT_TOKEN`, `GROQ_API_KEY`, `SARVAM_API_KEY`, `CRUSTDATA_API_KEY`, `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_VERIFY_TOKEN`, `DEMO_MODE` (bool), `MORNING_SUMMARY_HOUR` (8), `SIGNALS_HOUR` (6). All optional so the dashboard still runs without them.
2. Add deps: `pdfplumber`, `rapidfuzz`, `statsmodels`, `pytest`.
3. `conftest.py`: a SQLite in-memory session fixture and a seeded-shop fixture.

**Accept:** `pytest` exits 0. `python -c "from config import settings"` works with an empty `.env`.

---

### T-03: Schema changes
**Goal:** every table and column in PRD §9 exists.
**Depends:** T-02.
**Files:** `backend/models/*.py` (new: `alias.py`, `signal.py`, `vendor.py`, `quote_request.py`, `job.py`, `agent_action.py`), `backend/scripts/migrate.py`, `backend/tests/test_schema.py`.
**Steps:**
1. Add the new models and columns (PRD §9). Mirror the style of `models/product.py`.
2. `migrate.py`: `create_all` + idempotent `ALTER TABLE … ADD COLUMN` for new columns on existing tables (SQLite and Postgres).
3. Unique constraints: `users.telegram_chat_id`, `product_aliases(user_id, alias)`, `jobs(user_id, job_type, key)`.

**Accept:** `python scripts/migrate.py` runs twice on an existing seeded DB without error; `test_schema.py` inserts one row in each new table.

---

## Phase 1: Onboarding (M1)

### T-04: Telegram client and bot process
**Goal:** `python -m bot` long-polls Telegram and echoes, with logging.
**Depends:** T-02.
**Files:** `backend/bot/__main__.py`, `backend/bot/telegram.py`, `backend/tests/test_telegram.py`.
**Steps:**
1. Port `app/telegram.py` from extinct: `get_updates`, `send_message` (HTML), `send_chat_action`, `answer_callback_query`, `get_file` + download, inline keyboards.
2. Main loop: `getUpdates(offset, timeout=50)`, dispatch by update type, persist the last offset so a restart doesn't replay updates.
3. Add a `bot` service to `docker-compose.yml`.

**Accept:** message the bot → it replies; restart the process → old messages are not handled again. Tests mock HTTP.
**Gotchas:** never log the bot token (it is in every request URL).

---

### T-05: Shop linking and onboarding chat
**Goal:** U1. A new chat becomes a shop with name, type, location and language.
**Depends:** T-03, T-04.
**Files:** `backend/bot/handlers/onboarding.py`, `backend/tests/test_onboarding.py`.
**Steps:**
1. `/start` → "Share your number" (`request_contact` keyboard).
2. Existing `users.phone` → link `telegram_chat_id`. New → create the user with a random password and send a one-time dashboard login link (FR-44).
3. Steps stored in `users.onboarding_step`: name → type buttons → location (`request_location`, or a typed city geocoded with Open-Meteo's free geocoding API) → language buttons.
4. Unknown chats can only run onboarding.

**Accept:** a fresh chat completes onboarding in < 1 minute; `users` row has chat id, lat/lng, language; a second `/start` doesn't create a duplicate.

---

### T-06: Jobs table and runner
**Goal:** heavy work runs off the chat path, once.
**Depends:** T-03, T-04.
**Files:** `backend/bot/jobs.py`, `backend/tests/test_jobs.py`.
**Steps:**
1. `enqueue(user_id, job_type, key, payload)`: insert, or no-op if the key exists and is done.
2. Thread pool (4 workers) picks `pending` jobs; status `running → done | failed`, attempts ≤ 3 with backoff.
3. On start: reset `running` jobs older than 10 min to `pending`.

**Accept:** enqueueing the same key twice runs once; a job that raises is retried 3 times then `failed` with the error saved; killing the process mid-job and restarting completes it.

---

### T-07: File ingest: PDF, Excel, CSV
**Goal:** FR-5–FR-7. Stock lists and sales exports become rows.
**Depends:** T-06.
**Files:** `backend/services/ingest.py`, `backend/utils/csv_parser.py`, `backend/bot/handlers/files.py`, `backend/tests/test_ingest.py`, `backend/tests/fixtures/`.
**Steps:**
1. Telegram document → download → `upload_history` row (`kind`, `file_hash`) → enqueue `ingest_file`.
2. PDF: `pdfplumber` tables, else page text → table via one LLM call; Excel / CSV: existing `parse_csv`.
3. Extend the column mapper (heuristic + AI) to sales exports: date, bill no, product, qty, rate, amount; and stock lists: product, category, stock, unit cost, expiry, supplier.
4. Ask the kind when it is unclear ("Is this your stock list or past sales?" buttons).
5. Fixtures: at least one stock list PDF, one sales export PDF, one Excel; **verify** against real exports from 2–3 billing apps when available.

**Accept:** each fixture parses to the expected rows (golden files in tests); a "working on it" message is sent within 2 s; the same file sent twice is detected by hash.

---

### T-08: Photo ingest (up to 15 pages)
**Goal:** FR-8. Registers and catalog screenshots become rows.
**Depends:** T-07.
**Files:** `backend/services/ingest.py`, `backend/bot/handlers/files.py`, `backend/tests/test_ingest_images.py`.
**Steps:**
1. Group photos by Telegram `media_group_id`, or photos from one chat within 60 s; cap at 15 with a polite message beyond.
2. Run `ocr_service.process_ledger_image` per page in the job; progress message every 5 pages.
3. Merge pages, keep the per-row confidence.

**Accept:** a 12-photo fixture set produces one merged result and one summary; progress messages arrive; > 15 photos is refused with a clear message.
**Gotchas:** Gemini free-tier vision limits: process pages sequentially with retry on 429.

---

### T-09: Product matching and aliases
**Goal:** FR-10. One product, many names.
**Depends:** T-03.
**Files:** `backend/services/matching.py`, `backend/tests/test_matching.py`.
**Steps:**
1. Normalise (lowercase, strip strength/pack words, transliterate Devanagari to Latin for comparison).
2. Exact → alias table → `rapidfuzz.token_set_ratio` ≥ 88 → else "unmatched".
3. `save_alias(user_id, alias, product_id)`.

**Accept:** tests: "PCM" → Paracetamol after an alias is saved; "paracetamol 500" → "Paracetamol 500mg"; "पैरासिटामोल" → Paracetamol; an unknown name stays unmatched (no false match at 88).

---

### T-10: Review step and writing to the DB
**Goal:** FR-9, U2–U5. Nothing is written without a summary, and unclear names get asked once.
**Depends:** T-07, T-08, T-09.
**Files:** `backend/services/ingest.py`, `backend/bot/handlers/callbacks.py`, `backend/tests/test_review.py`.
**Steps:**
1. Summary: counts, date range, total value, unclear names (max 10 as buttons: pick a product, "new product", "skip").
2. [Confirm] writes products / sales / stock movements in one transaction, tagged with `source_upload_id`; sets `upload_history.status = verified`.
3. Unclear rows resolved by buttons save an alias.
4. Dedupe sales rows (FR-11).

**Accept:** U2–U5 pass with fixtures; confirming the same sales export twice adds no rows; `agent_actions` has one entry per write.

---

## Phase 2: Daily updates (M2)

### T-11: Speech to text with benchmark
**Goal:** FR-13. Pick Groq or Sarvam on evidence.
**Depends:** T-02.
**Files:** `backend/services/stt.py`, `backend/scripts/stt_bench.py`, `backend/tests/fixtures/voice/`, `backend/tests/test_stt.py`.
**Steps:**
1. `transcribe(ogg_bytes, language, vocab) -> text`: Groq `whisper-large-v3-turbo` with `prompt=vocab`; on error / 429 → Sarvam.
2. Record 10 real Hindi / Hinglish voice notes from teammates with product names and quantities; write the expected text.
3. `stt_bench.py`: latency and product-name accuracy per provider.
4. **Verify** free limits in the Groq console and Sarvam dashboard; record them in `progress/T-11` and the wiki.

**Accept:** bench report saved; chosen default recorded in the wiki `decisions` page; median latency < 1.5 s for the default.
**Gotchas:** Groq bills each request as at least 10 s of audio.

---

### T-12: Voice-note fast path
**Goal:** FR-14–FR-17, U6.
**Depends:** T-09, T-11.
**Files:** `backend/bot/handlers/voice.py`, `backend/services/ai_client.py`, `backend/services/updates.py`, `backend/tests/test_voice.py`.
**Steps:**
1. Add a Groq chat provider to `ai_client` (OpenAI-compatible) with a JSON-mode call and a 3 s timeout.
2. Handler: `send_chat_action(typing)` → download → STT → parse to `[{product_text, quantity, unit, kind}]` → match → one transaction → reply with exact changes and stock left.
3. Unmatched items: reply with buttons instead of guessing.
4. After replying, enqueue `refresh_forecasts` and `check_alerts` for touched products.
5. Log timings per stage.

**Accept:** 20 tries with the fixture notes: p95 < 5 s end to end; stock changes match expected; no forecast work before the reply.

---

### T-13: Daily billing upload
**Goal:** U7. The day's billing PDF / Excel updates stock without double counting.
**Depends:** T-10.
**Files:** `backend/services/ingest.py`, `backend/tests/test_daily_sales.py`.
**Steps:**
1. `kind = daily_sales`: skip the review step when ≥ 95% of rows match known products; otherwise ask about the rest.
2. Dedupe by bill no (or the fallback key); reply "38 bills, 112 items; 0 duplicates skipped".
3. Enqueue forecast refresh and alerts.

**Accept:** the same daily file twice → second reply says all rows were duplicates and stock is unchanged.

---

### T-14: Stock received
**Goal:** U8.
**Depends:** T-12.
**Files:** `backend/services/updates.py`, `backend/bot/handlers/files.py`, `backend/tests/test_received.py`.
**Steps:**
1. Voice / text with `kind = received` (from T-12's parser) adds stock.
2. Photo of a supplier bill → OCR → rows as `stock_received` → summary → confirm. New batches with expiry dates go to `product_batches`.

**Accept:** "20 strips ORS aaye" adds 20; a supplier-bill photo adds stock and batches after confirm.

---

### T-15: Questions in chat
**Goal:** U9. Answers come from the database.
**Depends:** T-12.
**Files:** `backend/bot/handlers/text.py`, `backend/services/answers.py`, `backend/tests/test_answers.py`.
**Steps:**
1. Classify text (one LLM call): stock question, update, help, other.
2. Stock questions: fixed query functions (stock of X, what runs out soon, what expires soon, today's sales) → reply from results only.
3. Anything else: short help message with examples.

**Accept:** each question type answers with numbers from the DB; a question about an unknown product asks which product.

---

## Phase 3: Forecasting rebuild (M3)

### T-16: Backtest harness and baseline
**Goal:** FR-19. Measure before changing anything.
**Depends:** T-01.
**Files:** `backend/services/backtest.py`, `backend/scripts/backtest.py`, `backend/tests/test_backtest.py`.
**Steps:**
1. Daily series per product from `sales` (zeros for days with no sales).
2. Hold out the last 14 days; WAPE per product and for the shop.
3. Run the current StockSense forecast (Prophet / SMA) as the baseline on the seed shop; save the numbers in `progress/T-16`.

**Accept:** `python scripts/backtest.py --shop 1` prints per-product WAPE and the shop total; test with a synthetic series checks the WAPE maths.

---

### T-17: Per-product model selection
**Goal:** FR-20–FR-22.
**Depends:** T-16.
**Files:** `backend/services/forecast_service.py`, `backend/tests/test_forecast_models.py`.
**Steps:**
1. Candidates: seasonal naive (weekday), 4-week moving average, Holt-Winters additive with weekly seasonality (`statsmodels`), Prophet when ≥ 8 weeks of data.
2. Pick per product by backtest WAPE; store `model` and `wape` on the forecast.
3. Ranges from backtest residual quantiles (10th / 90th).
4. Products with < 14 days: similar-product pattern from `embedding_service`, scaled to their own mean.

**Accept:** seed-shop WAPE better than the T-16 baseline (record both); every forecast row has a model, WAPE and range.

---

### T-18: Supply-side reorder rules
**Goal:** FR-24, U11.
**Depends:** T-17.
**Files:** `backend/services/reorder_point_calculator.py`, `backend/services/reorder_service.py`, `backend/tests/test_reorder.py`.
**Steps:**
1. Safety stock = z × σ(daily demand) × √(lead time); z from `service_level`.
2. Usable stock excludes batches expiring within lead time + review period.
3. Reorder point = forecast demand over lead time + safety stock; order-up-to = demand over lead time + review period + safety stock − usable stock; round up to `min_order_qty`.
4. Days to stockout from the daily forecast, not the average.

**Accept:** table-driven tests for each rule, including a product whose only stock expires next week (reorder triggered).

---

### T-19: Signal multipliers in forecasts
**Goal:** FR-23. Forecasts carry reasons.
**Depends:** T-17 (signals table from T-03; real signals come in M4).
**Files:** `backend/services/forecast_service.py`, `backend/tests/test_forecast_signals.py`.
**Steps:**
1. For each forecast day, multiply by active signals whose categories match the product; cap the combined multiplier (e.g. 2.0).
2. Store reasons as `[{signal_id, text, multiplier}]`.

**Accept:** a test signal "dengue, analgesics, ×1.25" raises Paracetamol's forecast by 25% for its dates and the reason text appears.

---

### T-20: Accuracy on the dashboard
**Goal:** FR-47, U10. No more "—".
**Depends:** T-17.
**Files:** `backend/routers/forecast.py`, `frontend/src/pages/dashboard/Forecasting.jsx`, `frontend/src/pages/dashboard/Overview.jsx`, i18n files.
**Steps:**
1. API returns WAPE (as "accuracy = 100 − WAPE%"), model name and reasons.
2. UI: accuracy stat card, model chip ("How this is calculated" card already exists), reasons in "What is moving demand".

**Accept:** seed shop shows an accuracy number on overview and forecasting pages in en and hi.

---

## Phase 4: Signals and alerts (M4)

### T-21: Crustdata client
**Goal:** one place for every Crustdata call, with credit logging.
**Depends:** T-02, T-03.
**Files:** `backend/services/crustdata.py`, `backend/tests/test_crustdata.py`.
**Steps:**
1. httpx client for `company/search`, `company/enrich`, `person/search`, `person/contact enrich`, `web/search` (**verify** endpoint paths and API version header in Crustdata's docs; the MCP used `2025-11-01`).
2. Log each call with credits spent to `agent_actions`.
3. Retries on 5xx; no retry on 402/403.

**Accept:** recorded-response tests for each call; a live smoke script runs one company search and prints credits.

---

### T-22: Daily signals job
**Goal:** FR-26–FR-30.
**Depends:** T-06, T-21.
**Files:** `backend/services/signals.py`, `backend/bot/schedule.py`, `backend/tests/test_signals.py`.
**Steps:**
1. APScheduler cron per shop at `SIGNALS_HOUR` → enqueue `signals:<date>`.
2. Open-Meteo 7-day forecast → rain / heat signals by rule (e.g. ≥ 10 mm rain on ≥ 2 days → umbrellas, raincoats, ORS ×1.2).
3. Crustdata web search (news) for "<city> dengue OR flu OR chickenpox OR outbreak OR festival", last 7 days → one LLM call classifies snippets into signals with categories and a multiplier (cap ×1.5 per signal).
4. Festivals from `festival_calendar.json`.
5. Save; enqueue forecast refresh.

**Accept:** running the job twice for the same date creates signals once; recorded fixtures produce the expected signals.
**Gotchas:** web search URLs may be opaque `google.com/goto` links (reported to Crustdata): keep the snippet as the source text.

---

### T-23: Morning summary
**Goal:** FR-31.
**Depends:** T-18, T-22.
**Files:** `backend/services/alert_service.py`, `backend/bot/schedule.py`, `backend/tests/test_morning.py`.
**Steps:**
1. Cron per shop at `MORNING_SUMMARY_HOUR` → enqueue `morning:<date>`.
2. Message: low stock (top 5 by days to stockout), expiring in 30 days, today's signals; buttons for the top item.

**Accept:** one message per shop per day even after a restart; content matches DB state in a fixture.

---

### T-24: Urgent stockout and expiry alerts
**Goal:** FR-32, FR-33, U12.
**Depends:** T-18, T-23.
**Files:** `backend/services/alert_service.py`, `backend/bot/handlers/callbacks.py`, `backend/tests/test_alerts.py`.
**Steps:**
1. `check_alerts` job (after updates and nightly): days to stockout ≤ lead time + 1 → alert with reasons and suggested quantity, max once per product per day.
2. Buttons: [Find vendors] (M5), [Remind me tomorrow] (snooze).
3. Expiry 30 days ahead with the existing disposal suggestion.

**Accept:** a voice note that drops stock below the threshold produces exactly one alert; snooze suppresses it until tomorrow.

---

## Phase 5: Vendors (M5)

### T-25: Vendor search
**Goal:** FR-34, U13.
**Depends:** T-21.
**Files:** `backend/services/vendors.py`, `backend/tests/test_vendors.py`.
**Steps:**
1. Saved suppliers for the product first.
2. Crustdata company search: `geo_distance` 30 km around the shop, industry by product category (map categories to industry keywords, e.g. medicines → pharmaceutical, wholesale), `basic_info.status = active`; widen to 75 km if < 5.
3. Save to `vendors` (cache 30 days by `crustdata_company_id`).

**Accept:** seed shop (Nagpur) returns ≥ 5 vendors for a medicine in < 10 s; a second search within 30 days spends no credits.

---

### T-26: Vendor contacts
**Goal:** FR-35.
**Depends:** T-25.
**Files:** `backend/services/vendors.py`, `backend/tests/test_vendor_contacts.py`.
**Steps:**
1. Person search at each company: titles owner, partner, director, proprietor, sales.
2. Contact enrich with `phone_numbers` only; keep the first mobile.
3. Company `website` field that is a `wa.me/<number>` link counts as a phone.
4. Vendors without a phone are shown last, marked "no number".

**Accept:** ≥ 3 of 5 seed-shop vendors get a phone; credits per vendor ≈ 2.3 (logged).
**Gotchas:** contact enrich needs the plan to allow it (it worked on our account on 2026-12-19). Numbers are personal: never show them outside the shop's own chat and dashboard.

---

### T-27: Quote requests by click-to-chat
**Goal:** FR-36, FR-37.
**Depends:** T-24, T-26.
**Files:** `backend/services/quotes.py`, `backend/services/whatsapp.py`, `backend/bot/handlers/callbacks.py`, `backend/tests/test_quotes.py`.
**Steps:**
1. [Find vendors] → list of 5 with [Ask on WhatsApp] URL buttons: `https://wa.me/<digits>?text=<urlencoded message>`.
2. `quote_requests` rows in `sent` when the list is shown (link channel).
3. Message in the shop's language with shop name, product, quantity, "price and delivery date?".

**Accept:** tapping a button on a phone opens WhatsApp with the vendor and the message filled in (manual check, screenshot in `progress/T-27`); rows created once per vendor.

---

### T-28: Quote replies and comparison
**Goal:** FR-39, FR-40, U14.
**Depends:** T-27.
**Files:** `backend/services/quotes.py`, `backend/bot/handlers/text.py`, `backend/bot/handlers/files.py`, `backend/tests/test_quote_replies.py`.
**Steps:**
1. Forwarded text / screenshot / voice note while a quote request is open → parse price per unit, quantity, delivery days, vendor (match by forwarded name or ask).
2. Comparison message: total cost, delivery, warning when delivery > days to stockout; [Approve <vendor>] buttons.
3. Open requests expire after 48 h.

**Accept:** three fixture replies (text, screenshot, voice) parse correctly; the comparison orders by total cost and shows the delivery warning.

---

### T-29: WhatsApp Cloud API for the demo
**Goal:** FR-38, U16. The agent sends and receives by itself, officially.
**Depends:** T-27.
**Files:** `backend/services/whatsapp.py`, `backend/routers/whatsapp_webhook.py`, `backend/tests/test_whatsapp.py`, `README.md`.
**Steps:**
1. Meta developer app → WhatsApp → test number; add the teammate's number as a verified recipient. **Verify** whether the test number can send a custom template or only `hello_world`.
2. Send: template (if allowed) or free-form inside the 24-hour window opened by the teammate messaging first.
3. Webhook (GET verify + POST messages) on the API; expose with a free cloudflared tunnel during the demo.
4. Inbound vendor message → attach to the open quote request → same flow as T-28.
5. Only active when `DEMO_MODE=true`.

**Accept:** live: the agent sends the request to the teammate's phone and the reply shows up in the bot's comparison within 10 s.

---

### T-30: Approve and order
**Goal:** FR-41.
**Depends:** T-28.
**Files:** `backend/services/quotes.py`, `backend/bot/handlers/callbacks.py`, `backend/tests/test_approve.py`.
**Steps:**
1. [Approve] → confirm message with exact quantity and total → [Confirm order] [Cancel].
2. Confirm → order message via the same channel as the quote; state `ordered`.
3. Save the vendor as a supplier for the product with its delivery days as `lead_time_days`.

**Accept:** nothing is sent before [Confirm order]; double-tapping does not send twice; lead time updates.

---

### T-31: UPI payment link
**Goal:** FR-42, U15.
**Depends:** T-30.
**Files:** `backend/services/quotes.py`, `backend/bot/handlers/callbacks.py`, `backend/tests/test_upi.py`.
**Steps:**
1. Vendor's UPI ID: ask the shopkeeper once ("Send the vendor's UPI ID"), save on the vendor.
2. [Pay ₹X] URL button with `upi://pay?pa=…&pn=…&am=…&cu=INR&tn=…`; [Paid] marks `paid`.

**Accept:** on an Android phone the button opens a UPI app with the amount filled in (manual check); amounts are formatted with two decimals; `paid` only after [Paid].
**Gotchas:** **verify** Telegram accepts `upi://` URLs in inline buttons; if not, send the link as a tap-able message or an `https://` redirect page on the API.

---

## Phase 6: Dashboard and demo (M6)

### T-32: API for vendors, quotes and signals
**Goal:** data for the new pages.
**Depends:** T-22, T-28.
**Files:** `backend/routers/vendors.py`, `backend/routers/signals.py`, `backend/schemas/*.py`, `backend/tests/test_routers_new.py`.
**Steps:** list vendors, quote requests with status and comparisons, order history; signals for today and the last 7 days with affected products. Auth as existing routers.
**Accept:** tests for each endpoint; another shop's data is never returned.

---

### T-33: Vendors & quotes and Signals pages
**Goal:** FR-45, FR-46, U17.
**Depends:** T-32.
**Files:** `frontend/src/pages/Vendors.jsx`, `frontend/src/pages/Signals.jsx`, `frontend/src/App.jsx`, `frontend/src/components/Layout/Layout.jsx`, i18n files.
**Steps:**
1. Mirror the Reorder page (supplier cards, table) and Alerts page (feed) with existing components (`Card`, `StatCard`, `Badge`, `Table`, `PageHeader`).
2. Sidebar entries under Operations.
3. en and hi strings for every visible text.

**Accept:** both pages render with seed data in light and dark themes and both languages; no new dependencies.

---

### T-34: Demo shop seed
**Goal:** a realistic shop that shows every feature.
**Depends:** T-20, T-25.
**Files:** `backend/scripts/seed_demo_shop.py`, `backend/tests/fixtures/demo/`.
**Steps:**
1. Priya Medical Store, Nagpur: ~40 products, 90 days of daily sales with weekday patterns, a few near-expiry batches, two saved suppliers.
2. Demo files: inventory PDF, 3-month sales export, a day's billing PDF, 3 voice notes, a vendor-reply screenshot.
3. A signals fixture (dengue + rain) for offline demos.

**Accept:** fresh DB → seed → dashboard shows accuracy, alerts and reorder list; demo files are ready in one folder.

---

### T-35: Demo rehearsal
**Goal:** PRD §13 success metrics.
**Depends:** all.
**Files:** `progress/T-35_what_we_have_done.md`, `README.md`.
**Steps:**
1. Run the wiki `demo-script` end to end three times in a row; time each step.
2. 20 voice notes for the p95 number.
3. Record a backup video.
4. Write the README "Demo" section.

**Accept:** every PRD §13 metric met and recorded; backup video saved.
