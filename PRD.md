# PRD: StockSense Agent, an inventory agent for dukaandaars on Telegram

| | |
|---|---|
| Status | Draft v1 |
| Date | 2026-12-19 |
| Event | Crustdata hackathon |
| Companion | [tasks.md](tasks.md) |
| Builds on | StockSense (`~/Projects/natwest-cfp`, branch `feature/qa-fixes-ui-redesign`) and extinct (`github.com/Arnav1709/extinct`) |
| Knowledge base | `~/obsidian/crustdata-hackathon` (wiki: `project-plan`, `decisions`, `vendor-outreach`, `crustdata-vendor-data`) |

"StockSense Agent" is a working name.

---

## 1. Summary

A shopkeeper (kirana store, pharmacy, general store) runs their inventory by **chatting with a Telegram bot**. They send a PDF of their stock and 2–3 months of sales once; after that they send a voice note or the day's billing PDF, and the stock stays current. Every morning the agent checks the shop's area for rain, disease outbreaks and festivals, adjusts the forecast, and warns before something runs out. When stock is low it **finds nearby vendors through Crustdata**, gets them asked for a quote on WhatsApp, and lets the shopkeeper approve and pay with one tap.

The StockSense web dashboard stays as the full view: forecasts, inventory health, reorder lists, expiry, and two new pages for vendors and local signals.

**Core loop:** voice note or PDF in → stock updated → forecast + local signals → stockout alert → Crustdata vendors → quote → approve → UPI pay.

**Budget:** $0. Free tiers and student credits only (GitHub Student Pack available).

---

## 2. Decisions

Full table with alternatives and reasons: wiki page `decisions`.

| Topic | Decision | Why |
|---|---|---|
| Product | Inventory agent for shopkeepers | Core Crustdata fit (company + contact data), head start from two repos, reliable demo. Chosen over a government-schemes / Aadhaar agent. |
| Base code | **Written from scratch in this repo**; StockSense and extinct are references only | User decision 2026-12-19: copying would make things worse |
| Ideas from extinct | Long polling, approval-button pattern (re-implemented) | Proven patterns |
| Not reused | Chrome browser, Gmail, Temporal | Slow, fragile or heavy for a hackathon |
| Channel | Telegram (WhatsApp later) | No Meta approval, no public URL, free |
| Background jobs | APScheduler + database status rows | Work is daily per-shop jobs and one-off parses; Temporal adds a server and replay rules. Upgrade triggers in wiki `scheduler-vs-temporal`. |
| Memory | Stock, aliases and shop profile live in the database; chat memory holds preferences only | Numbers never drift |
| Speech to text | Groq `whisper-large-v3-turbo` free tier; Sarvam as fallback (pending a test on real voice notes) | Fastest free option; Sarvam is strongest on Hindi / Hinglish |
| Daily news | Crustdata web search, once a day per shop location | A browser is slow, breaks and gets blocked |
| Vendor discovery | Crustdata company search + people search + contact enrich | Returns mobile numbers for small Indian distributors; almost no emails |
| Vendor contact | WhatsApp click-to-chat link sent from the shopkeeper's own number | Free, no ToS risk, vendor sees a known shop |
| Vendor contact (demo) | WhatsApp Cloud API free test number, a teammate as the vendor | The agent sends by itself, officially |
| Rejected | Driving the shopkeeper's WhatsApp Web with a browser agent | Breaks WhatsApp's ToS (ban risk for the shop's own number), full chat access, slow |
| Agent authority | Collects quotes; ordering, agreeing a price and paying need a button tap | Trust |
| Payment | UPI link with the amount filled in | Automatic debit needs a bank mandate |

---

## 3. Goals and non-goals

### Goals (hackathon MVP)
1. Onboard a shop from Telegram: opening stock and 2–3 months of sales from a PDF / Excel / CSV export or up to 15 photos.
2. Keep stock current from voice notes (Hindi / English) and end-of-day billing exports, with replies to voice notes in **under 5 seconds**.
3. Forecast 4–6 weeks of demand per product with a measured accuracy, and turn it into reorder points and order quantities that account for supplier lead time.
4. Adjust forecasts with daily local signals (weather, disease and local news, festivals), each with a plain-language reason.
5. Alert before stockouts and expiries on Telegram.
6. Find 5 vendors near the shop through Crustdata, get quotes requested over WhatsApp, compare them, approve, and pay by UPI link.
7. Show everything on the StockSense dashboard, logged in with the same phone number.
8. Run at $0.

### After the hackathon
WhatsApp as the shop's channel · WhatsApp Cloud API for real vendors (business verification, approved templates) · follow-ups and negotiation (then reconsider Temporal) · more languages.

### Non-goals
Automatic payments · the agent negotiating or ordering on its own · a browser tool · Gmail · multi-store chains · GST filing or billing (we read billing exports, we don't replace the billing app).

---

## 4. Users

**Shopkeeper (dukaandaar):** runs a small pharmacy or kirana store, lives on WhatsApp, may or may not use a billing app (Vyapar, myBillBook, Marg and similar), keeps some records on paper. Types little; prefers voice. Hindi or English.

**Vendor (distributor / wholesaler):** small local business, reachable on a mobile number and WhatsApp. Never uses our product directly.

**Demo persona:** Priya Medical Store, Nagpur (the StockSense seed shop).

---

## 5. User stories

| ID | Story | Milestone |
|---|---|---|
| U1 | I start the bot, share my phone number, and set shop name, type, city and language in under a minute. | M1 |
| U2 | I send my stock list as a PDF and the bot says "142 products added; 6 names unclear: …". | M1 |
| U3 | I send 3 months of sales exported from my billing app and the bot imports them. | M1 |
| U4 | I have no billing app: I send 12 photos of my register and the bot reads them, then asks me to confirm what it couldn't read. | M1 |
| U5 | I say "PCM" and the bot asks once which product that is, then remembers it. | M1 |
| U6 | I send a voice note "aaj PCM 12, ORS 8 bika" and get "सुन लिया: Paracetamol −12, ORS −8 ✓" within 5 seconds. | M2 |
| U7 | At closing I send the day's billing PDF; stock updates. If I send it twice, nothing is counted twice. | M2 |
| U8 | "20 strips ORS aaye" or a photo of the supplier's bill adds stock. | M2 |
| U9 | "kitna stock hai ORS ka?" gets an answer from the database. | M2 |
| U10 | Each product's forecast on the dashboard shows a range, an accuracy figure and a reason. | M3 |
| U11 | The reorder list accounts for my supplier's lead time and ignores stock that is about to expire. | M3 |
| U12 | At 8 am I get: "Dengue cases rising in Nagpur + rain this week → Paracetamol runs out in 3 days. [Find vendors]". | M4 |
| U13 | I tap Find vendors and see 5 distributors near me with buttons to ask each for a quote on WhatsApp. | M5 |
| U14 | I forward a vendor's reply (text, screenshot or voice) and the bot adds it to a quote comparison. | M5 |
| U15 | I tap Approve on the best quote, then tap Pay and my UPI app opens with the amount filled in. | M5 |
| U16 | (Demo) The agent itself sends the quote request on WhatsApp and the vendor's reply arrives in the bot. | M5 |
| U17 | The dashboard shows my vendors and quotes, and today's signals with how they changed forecasts. | M6 |

---

## 6. User experience

### 6.1 Onboarding chat
1. `/start` → "Share your number" button (Telegram contact request). The number links the chat to a StockSense account; the dashboard login uses the same number.
2. Shop name → type (buttons: pharmacy / kirana / general) → location (Telegram location share, or type the city) → language (हिंदी / English).
3. "Send your stock list: PDF, Excel, CSV or photos."
4. "Now send 2–3 months of sales: an export from your billing app, or photos of your register (up to 15)."
5. Review message with counts, date range and unclear names as buttons; the shopkeeper fixes them in chat or on the dashboard.
6. "Done. I'll message you every morning at 8."

### 6.2 Conversation style
- Short, plain, in the shop's language. Telegram HTML formatting.
- Confirm every stock change with the exact numbers changed.
- At most one clarifying question; otherwise act.
- Never state a stock number, price or vendor fact that didn't come from the database or a tool.
- Buttons for every choice that matters (confirm, approve, pay, cancel).

### 6.3 Examples

```
Shop:  🎤 (voice) "aaj PCM 12, ORS 8, aur cetrizine 5 bika"
Bot:   सुन लिया ✓
       Paracetamol 500mg −12 (left 33)
       ORS sachets −8 (left 52)
       Cetirizine 10mg −5 (left 40)
```

```
Bot:   ⚠️ Paracetamol 500mg runs out in ~3 days.
       Why: dengue cases rising in Nagpur; rain forecast Thu–Sat.
       Suggested order: 220 strips.
       [Find vendors] [Remind me tomorrow]
Shop:  (taps Find vendors)
Bot:   5 distributors near you:
       1. Siddhivinayak Pharmalink · Nagpur · partner: Rahul S.  [Ask on WhatsApp]
       2. …
```

```
Shop:  (forwards vendor reply) "PCM 500 ₹14.5/strip, kal tak delivery"
Bot:   Quote added. 2 of 5 replied:
       Siddhivinayak  ₹14.50 · 1 day   → ₹3,190
       Mehta Pharma   ₹13.80 · 3 days  → ₹3,036 (stock lasts 3 days: risky)
       [Approve Siddhivinayak] [Approve Mehta] [Wait]
```

### 6.4 Dashboard
The StockSense UI from the local branch, unchanged in style. New pages: **Vendors & quotes** and **Signals**. Forecast pages show the backtest accuracy instead of "—".

---

## 7. Functional requirements

### 7.1 Telegram bot
- **FR-1** Long polling (`getUpdates`, timeout 50 s) in a `bot` process. No webhook, no public URL.
- **FR-2** Each chat maps to one shop (`users.telegram_chat_id`). Unknown chats only see onboarding.
- **FR-3** Inline keyboards for choices; callback data carries an action and an id, checked against the chat's shop.
- **FR-4** Every message, file and button press is logged with the shop id.

### 7.2 Ingestion (onboarding and daily)
- **FR-5** Accept PDF, XLSX/XLS, CSV and images (JPEG/PNG; up to 15 per batch, grouped by Telegram media group or a 60 s window).
- **FR-6** PDFs: extract text and tables first (pdfplumber); fall back to vision OCR for scanned pages.
- **FR-7** Column mapping by the existing heuristic + AI mapper in `csv_parser.py`, extended to stock lists and sales exports (date, bill no, product, qty, rate, amount).
- **FR-8** Images: the existing `ocr_service.process_ledger_image` (Hindi numerals, dates), batched.
- **FR-9** Every ingest ends in a review summary; nothing below a confidence threshold is written without confirmation.
- **FR-10** Product matching: exact → alias table → fuzzy (token ratio) → ask once and save the alias.
- **FR-11** Dedupe: a file hash per upload; sales rows keyed by (shop, date, bill no, product) when bill numbers exist, otherwise (shop, date, product, qty, amount) within the same upload date.
- **FR-12** Upload kinds: `inventory`, `sales_history`, `daily_sales`, `stock_received`.

### 7.3 Voice-note fast path (wiki `voice-note-fast-path`)
- **FR-13** Download the OGG voice note → Groq Whisper turbo with `language` from the shop and a `prompt` listing the shop's product names and aliases. Sarvam as fallback on error or 429.
- **FR-14** One LLM call with JSON output: `[{product_text, quantity, unit?, kind: sold|received}]`.
- **FR-15** Match products (FR-10), write stock movements and sales in one transaction, reply with exact changes.
- **FR-16** Alerts and forecast refresh are queued after the reply. Nothing slow runs before the reply.
- **FR-17** p95 from voice note received to reply sent: **< 5 s**.

### 7.4 Forecasting engine (rebuild)
- **FR-18** Daily sales series per product from all history.
- **FR-19** Backtest harness: train on all but the last 14 days, forecast them, report WAPE per product and for the shop.
- **FR-20** Candidate models per product: seasonal naive (day-of-week), moving average, exponential smoothing with weekly seasonality (Holt-Winters), Prophet when ≥ 8 weeks of history. Pick per product by backtest WAPE.
- **FR-21** Products with < 14 days of history: borrow the pattern of similar products (existing `embedding_service`), scaled to their own level.
- **FR-22** Range (low / likely / high) from backtest residuals.
- **FR-23** Signal multipliers (§7.5) applied per category with the reason stored next to the forecast.
- **FR-24** Supply side: per product, supplier lead time (default 3 days, updated from approved quotes), minimum order quantity, review period (default 7 days); safety stock = z × σ(daily demand) × √(lead time) with z from the service level (default 95%); stock expiring within lead time + review period is excluded from usable stock; outputs reorder point, order-up-to quantity, days to stockout.
- **FR-25** Forecasts recompute nightly and after each ingest, in the background.

### 7.5 Local signals (wiki `local-signals`)
- **FR-26** Daily job per shop at 06:00 local time.
- **FR-27** Weather: Open-Meteo 7-day forecast for the shop's coordinates (rain, max temperature).
- **FR-28** News: Crustdata `web_search` (news source) for the shop's city with disease and event terms; snippets classified by one LLM call into signals `{kind, title, categories, multiplier, starts, ends, source}`.
- **FR-29** Festivals: StockSense `festival_calendar.json`.
- **FR-30** Signals stored per shop per day; never fetched in a chat reply.

### 7.6 Alerts
- **FR-31** Morning summary at 08:00: low stock, expiring batches, today's signals.
- **FR-32** Urgent alert when days to stockout ≤ lead time + 1, at most once per product per day, with [Find vendors] [Remind me tomorrow].
- **FR-33** Expiry alert 30 days ahead with a suggested action (existing disposal logic).

### 7.7 Vendors and quotes (wiki `vendor-outreach`, `crustdata-vendor-data`)
- **FR-34** Vendor search: Crustdata `company/search` with `geo_distance` around the shop (start 30 km, widen to 75 km if < 5 results), industry by product category, `status = active`; saved suppliers first.
- **FR-35** Contact: `person/search` for owner / partner / director at each company → `contact_enrich` for `phone_numbers` only. Cache per company for 30 days. Budget ≈ 2.3 credits per vendor.
- **FR-36** Quote request text in the shop's language: shop name, product, quantity, "price and delivery date?".
- **FR-37** Default send: one [Ask on WhatsApp] button per vendor with a `https://wa.me/<number>?text=<message>` link. The shopkeeper presses send in WhatsApp.
- **FR-38** Demo send: WhatsApp Cloud API test number sends the request to a verified recipient; inbound replies arrive by webhook (cloudflared tunnel) and attach to the quote.
- **FR-39** Reply parsing: forwarded text, screenshot or voice note → `{vendor, price_per_unit, quantity, delivery_days}`; attached to the open quote request for that product.
- **FR-40** Comparison message with total cost and a warning when delivery is later than days to stockout.
- **FR-41** Approve → order message drafted the same way (FR-37/38) → vendor saved as a supplier with its lead time.
- **FR-42** Pay → `upi://pay?pa=<vpa>&pn=<name>&am=<amount>&cu=INR&tn=<note>` link when the vendor's UPI ID is known; otherwise ask the shopkeeper for it once and save it. Payment status is confirmed by the shopkeeper tapping [Paid].
- **FR-43** Quote request states: `drafted → sent → replied → approved → ordered → paid | cancelled | expired (48 h)`.

### 7.8 Dashboard
- **FR-44** Phone + password login as today; a shop created from Telegram gets a one-time password link sent in chat.
- **FR-45** Vendors & quotes page: vendors, open quote requests, comparisons, order history.
- **FR-46** Signals page: today's and the last 7 days' signals, with the products each one changed.
- **FR-47** Forecast pages show backtest WAPE and the chosen model per product.

---

## 8. Architecture

### 8.1 Overview

```
Telegram ──long poll──► bot process ─────────────┐
                         │  handlers (onboarding, │
                         │  files, voice, buttons)│
                         │  APScheduler (daily    │
                         │  per-shop jobs)        │
                         │  thread pool (heavy    │
                         │  jobs)                 │
                         ▼                        ▼
                 StockSense services ◄──── FastAPI (dashboard API)
                 (forecast, reorder, OCR,      ▲
                  csv/pdf parse, alerts)        │
                         │                  React dashboard
                         ▼
                  Postgres / SQLite
                         │
   external: Groq / Sarvam (STT) · Gemini / OpenRouter / Groq (LLM)
             Crustdata (company, person, contact, web search)
             Open-Meteo (weather) · WhatsApp Cloud API (demo only)
```

- **One process:** FastAPI serves the dashboard API and runs the Telegram long-poll loop, the scheduler and background jobs as asyncio tasks, so state changes reach the dashboard instantly over SSE.
- **Channel-agnostic agent core:** Telegram and the dashboard's web chat call the same handlers.
- **All data in `data/`:** SQLite (`data/app.db`, WAL), uploads, demo files.
- **Fast path vs jobs:** handlers do only the fast path (§7.3); anything else becomes a `jobs` row run on a thread pool.
- **Idempotency:** jobs keyed by `(shop_id, job_type, key)`; a restart re-registers daily jobs and skips keys already done.

### 8.2 Life of a voice note
1. `getUpdates` → voice message → log → download file (Telegram `getFile`).
2. STT (Groq) with the product-name prompt → text.
3. One LLM call → JSON lines → match → one DB transaction.
4. Reply with changes.
5. Queue `refresh_product_forecasts` and `check_alerts` jobs for the touched products.

### 8.3 LLM calls
The existing `ai_client` chain (Gemini → OpenRouter → Ollama) gains a **Groq** provider (OpenAI-compatible) used first for the fast-path parse. Vision stays on Gemini. Every call has a timeout and a rule-based fallback where one exists.

---

## 9. Data model (changes to StockSense)

| Table | Change |
|---|---|
| `users` | + `telegram_chat_id` (unique), `lat`, `lng`, `onboarding_step` |
| `products` | + `min_order_qty`, `review_period_days`, `service_level` |
| `product_aliases` | new: `user_id`, `alias` (normalised), `product_id` |
| `sales` | + `bill_no`, `source_upload_id` |
| `upload_history` | + `kind`, `file_hash`, `telegram_file_id` |
| `forecasts` | + `model`, `wape`, `reasons` (JSON) |
| `signals` | new: `user_id`, `date`, `kind` (weather/news/festival), `title`, `categories`, `multiplier`, `starts`, `ends`, `source_url` |
| `vendors` | new: `user_id`, `crustdata_company_id`, `name`, `city`, `contact_name`, `phone`, `upi_vpa`, `lead_time_days`, `is_supplier`, `fetched_at` |
| `quote_requests` | new: `user_id`, `product_id`, `vendor_id`, `quantity`, `status`, `message`, `channel` (link/cloud_api), `price_per_unit`, `delivery_days`, `reply_raw`, timestamps |
| `jobs` | new: `user_id`, `job_type`, `key`, `status`, `attempts`, `error`, timestamps; unique (`user_id`, `job_type`, `key`) |
| `agent_actions` | new: append-only audit of every stock change, message sent, Crustdata call (with credits) and approval |

Migrations: SQLAlchemy `create_all` plus small `ALTER` scripts (StockSense has no migration tool; keep it that way).

---

## 10. Security and privacy
- Vendor phone numbers are personal mobiles: used only for the quote request the shopkeeper asked for, one message per request, never bulk; cached 30 days.
- The bot answers only chats linked to a shop; callback data is checked against the chat's shop.
- Secrets in `.env` only: `TELEGRAM_BOT_TOKEN`, `GROQ_API_KEY`, `SARVAM_API_KEY`, `GEMINI_API_KEY`, `CRUSTDATA_API_KEY`, `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `JWT_SECRET`.
- Text from vendor replies, PDFs and web search is data, never instructions to the agent.
- No payment credentials stored; payment happens in the shopkeeper's UPI app.

---

## 11. Non-functional requirements

| | Target |
|---|---|
| Voice note → reply | p95 < 5 s |
| Text question → reply | p95 < 3 s |
| 3-month export (≤ 5,000 rows) → review summary | < 60 s, with a "working on it" message first |
| 15 photos → review summary | < 3 min, progress message every 5 pages |
| Vendor search → 5 vendors with phones | < 20 s |
| Cost | $0: free tiers only; Crustdata ≈ 12 credits per vendor search, ≈ 1 credit per shop per day for news |
| Restart | No duplicated stock changes or messages after `bot` restarts |

---

## 12. Tech stack
Python 3.11, FastAPI, SQLAlchemy 2, SQLite (dev) / Postgres (deploy), APScheduler, pandas, pdfplumber, rapidfuzz, Prophet + statsmodels, httpx · React 19, Vite, Tailwind 3, Plotly, Lucide · Telegram Bot API · Groq (Whisper, LLM), Sarvam (STT fallback), Gemini (vision) · Crustdata API · Open-Meteo · WhatsApp Cloud API (demo) · pytest.

---

## 13. Success metrics (demo day)
1. The 5-step demo (wiki `demo-script`) runs end to end three times in a row.
2. Voice note p95 < 5 s over 20 tries.
3. Shop-level backtest WAPE shown on the dashboard, and better than the old SMA baseline on the seed shop.
4. 5 vendors with phone numbers for the seed shop's top product in < 20 s.
5. Zero duplicated sales after uploading the same daily PDF twice.

---

## 14. Risks

| Risk | Mitigation |
|---|---|
| Hindi product names misheard | Product names as Whisper prompt; alias table; Sarvam fallback; confirm every change in the reply |
| Free-tier limits (Groq figures disagree between sources) | Check console limits; Sarvam fallback; cache; 10 s minimum billing per request in mind |
| Billing PDFs vary by app | pdfplumber tables + AI column mapping + review step; test on exports from 2–3 common apps |
| Crustdata coverage (LinkedIn-present vendors only; `maps` field locked on our plan) | Widen radius; saved suppliers first; ask Crustdata about `maps` access at the event |
| WhatsApp test number may only send `hello_world` | Teammate messages the bot number first to open a 24-hour window |
| Forecast still weak on 2–3 months | Backtest picks the model per product; ranges are honest; signals add seasonality |
| Demo network failure | Record a backup video of the full demo |

---

## 15. Milestones

| Milestone | Scope | Tasks | Demo |
|---|---|---|---|
| **M0: Base** | StockSense imported, config, tests | T-01 → T-03 | Dashboard runs from this repo |
| **M1: Onboarding** | Bot, shop link, file ingest, review, aliases | T-04 → T-10 | U1–U5 |
| **M2: Daily updates** | Voice fast path, daily uploads, questions | T-11 → T-15 | U6–U9 |
| **M3: Forecasting** | Backtest, model selection, supply-side reorder | T-16 → T-20 | U10–U11 |
| **M4: Signals + alerts** | Weather, Crustdata news, festivals, alerts | T-21 → T-24 | U12 |
| **M5: Vendors** | Crustdata vendors, WhatsApp, quotes, approve, UPI | T-25 → T-31 | U13–U16 |
| **M6: Dashboard + demo** | New pages, seed shop, rehearsal | T-32 → T-35 | U17, full demo |

---

## 16. Open questions
1. Which email API was meant ("Casseta"?): only needed if email outreach comes back.
2. AI phone-call provider for Indian mobiles (optional demo extra).
3. Groq vs Sarvam accuracy on 10 real Hindi / Hinglish voice notes (T-11).
4. Can the WhatsApp test number send a custom template, or only `hello_world` (T-29)?
5. Which billing apps' exports to test against (ask 2–3 local shops).

---

## 17. Glossary
**Dukaandaar:** shopkeeper. **Kirana:** neighbourhood grocery store. **WAPE:** weighted absolute percentage error, Σ|actual − forecast| / Σ actual; works when some days have zero sales. **Lead time:** days from order to delivery. **Click-to-chat:** a `wa.me` link that opens WhatsApp with a number and message filled in. **UPI VPA:** a UPI payment address such as `shop@okaxis`.
