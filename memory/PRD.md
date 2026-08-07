# DaruBahi — Product Requirements Document

## Original Problem Statement
Mobile app for a liquor store's inventory & sales management. Smoothly add liquor
categories (Beer, Wine, Whisky, Rum, Desi) and, under each, brands with bottle sizes
and count of sale. Maintain a record of every sale and generate full reports per day
and per brand. Login/Signup must work perfectly; each shop owner has an individual
account. Shop types: Composite (FL+BB), Desi, Desi+Beer. Per-product daily entry
tracks previous/new/total stock, quantity sold, rate, amount, cost/unit, margin,
profit and remaining stock. Monthly report shows sales of month, total profit,
top 5 brands, and remaining stock.

## Architecture
- **Frontend:** Expo Router (React Native), Plus Jakarta Sans (bundled), warm amber
  "ledger" theme. Bottom tabs: Home, Catalog, Reports, More. Modal routes for Sell,
  Daily Entry, Add/Edit Product. Auth via JWT stored in secure storage.
- **Backend:** FastAPI + MongoDB (motor). All routes under `/api`. UUID string IDs,
  `_id` excluded from responses.
- **Auth:** Mobile + OTP via Twilio Verify. Dev fallback returns OTP in response if
  Twilio send fails. Reserved QA number `9999999999` always accepts OTP `123456`.

## User Personas
- **Shop Owner (primary):** Non-technical liquor retailer who records daily sales and
  checks day/month profit on a phone.

## Core Requirements (static)
1. OTP login/signup, one account per mobile number (shop).
2. Category + brand/product catalog with sizes, cost & selling price, stock.
3. Record sales (decrement stock, compute profit).
4. Daily stock entry (opening + added − sold − damaged = closing).
5. Daily & Monthly reports (totals, brand-wise, top 5, category-wise, remaining stock).

## Implemented (2026-07-01)
- Mobile OTP auth (Twilio + dev/QA fallback), shop setup, JWT session, logout.
- Categories (8 presets + custom), Products CRUD (soft delete), category filter.
- Sell Bottle flow with stepper + live amount/profit; stock validation.
- Daily Entry flow with live closing-stock calc; auto-records sale when sold>0.
- Dashboard (today/month sale & profit, bottles, low stock, top sellers, recent sales, FAB).
- Reports: Daily (brand-wise) and Monthly (top 5 brands, category profit, remaining stock/value).
- Full test coverage: backend 18/18 pytest, frontend E2E all green.

## Production hardening (2026-08-07)
- Fixed auth bypass: send-otp no longer echoes the OTP in the response in
  production; fails closed (503) instead if no SMS provider is configured.
- `JWT_SECRET` and a real `MONGO_URL` are now required and enforced at
  startup when `ENVIRONMENT=production` (refuses to boot otherwise).
- QA login bypass (`+919999999999` / `123456`) gated behind `ENABLE_QA_BYPASS`,
  off by default in production.
- Added OTP expiry (10 min) and rate limiting on send-otp/verify-otp.
- Added JWT revocation (`jti` denylist) + `/auth/logout` server call.
- CORS no longer combines wildcard origin with credentials; origins are
  configurable via `ALLOWED_ORIGINS`.
- Added a global exception handler so unhandled errors return a generic
  500 instead of leaking internals.
- Fixed a real bug: `delete_product` crashed (500) against the in-memory DB
  because its `update_one` returned a dict instead of an object with
  `.matched_count` — in-memory result objects now mirror pymongo's API.
- Added input length/range validation on all write endpoints.
- Reports/dashboard now query by date range instead of pulling full sale
  history where practical (top-sellers aggregation still scans all sales —
  noted as a follow-up once volume grows).
- Added `backend/.env.example`, a GitHub Actions test workflow, EAS
  `production` profile backend URL, iOS/Android bundle identifiers.
- See README's "Production checklist" for what must be set before a real
  Railway deploy.

## Go-to-market hardening round 2 (2026-08-07)
Treated as a real multi-tenant SaaS launch, not just a bug-fix pass:
- Sale edit/cancel shipped: `PUT`/`DELETE`/`GET /api/sales/{id}`, restoring
  or reallocating stock correctly, plus a `sale-detail` modal reachable by
  tapping a recent sale on the dashboard. Closes the #1 P1 backlog item.
- Expenses tracking shipped: `POST`/`GET`/`DELETE /api/expenses`,
  category breakdown, and `net_profit`/`total_expenses` folded into
  `/api/dashboard` and `/api/reports/monthly`. New `add-expense` modal,
  linked from the dashboard quick actions and the Reports monthly tab.
  Closes the #2 P1 backlog item.
- Rate limiting moved from an in-process dict to a `rate_limit_hits` Mongo
  collection — survives restarts and works across multiple instances,
  which the in-process version from round 1 did not.
- Added startup index creation (`ensure_indexes`) on real Mongo: unique
  indexes on phone/otp/jti, compound indexes for the hot query paths, and
  TTL indexes so `rate_limit_hits` and `revoked_tokens` self-clean instead
  of growing forever.
- Optional Sentry hook via `SENTRY_DSN` (degrades gracefully if the
  package isn't installed — see `requirements_prod.txt`).
- Added `legal/privacy-policy.md` and `legal/terms-of-service.md` as
  drafts matching actual app behavior — explicitly NOT final legal
  documents, need a real lawyer's review before publishing.
- Expanded README with a full go-live checklist covering what still
  requires the product owner's own accounts/actions: Mongo Atlas, Twilio,
  Railway env vars + deploy, app store developer accounts, device testing,
  legal sign-off. None of that is something code changes can satisfy.
- All 25 backend tests pass (21 from round 1 + 4 new: sale edit/cancel ×3,
  expenses CRUD + net profit ×1).

## Audit remediation round (2026-08-07)
A detailed manual audit (frontend/app/** + backend/server.py, all screens
and endpoints) came in as a severity-tagged test-case checklist. Cross-
checked against the two hardening rounds above first — several 🔴 items in
its "cross-cutting/infra" section (memory DB default, JWT secret fallback,
CORS, missing eas.json prod URL, missing bundle identifiers) were already
fixed in round 1 but not yet pushed, which is almost certainly why the
audit (run against the live GitHub repo) still flagged them. Fixed
everything genuinely new:
- **UTC/IST timezone bug (the most severe new finding):** dashboard and
  reports bucketed "today"/"this month" using UTC day boundaries. For an
  India-only user base, that flips "today" at 5:30 AM IST instead of local
  midnight — sales made 12:00–5:30 AM IST were silently attributed to the
  previous day/month. Added `SHOP_TZ_OFFSET_MINUTES` (default 330 = IST);
  `_date_key`/`_month_key`/`_day_bounds`/`_month_bounds` now bucket in
  local time while storage stays UTC. Covered by a new unit test.
- **Global 401 handling + `authed` state bug:** a token going invalid
  mid-session (expired/revoked) left the user stuck on a broken screen
  still "logged in"; worse, `AuthContext`'s `authed` flag was set `true`
  optimistically on token presence and never reset if `/auth/me` 401'd on
  boot, routing a returning user with a dead token to Setup instead of
  Login. Added a registerable unauthorized handler in `client.ts`, wired
  in `AuthContext` to clear the session and redirect via expo-router's
  imperative `router`.
- **Sale race condition:** `create_sale`/`update_sale` read `current_stock`
  then wrote it back in a separate step — two near-simultaneous sales
  could both pass a stale check and oversell. Switched to a single atomic
  conditional `update_one` (`current_stock: {"$gte": qty}` + `$inc`).
  Proven with a real concurrency test (10 threads, 5 stock → exactly 5
  succeed, 5 fail with 400, final stock is exactly 0).
- **Category dedup + delete:** "beer" vs "Beer" no longer creates a near-
  duplicate (case-insensitive match, returns canonical name); added
  `DELETE /api/categories/{name}` (custom only, presets blocked) with a
  long-press affordance on the Add Product screen.
- **Duplicate products:** two identical brand+size+category rows (no merge
  path, split stock/sales history) are now rejected on create/update.
- **Edit-of-deleted-product blank screen:** editing a soft-deleted/missing
  product silently rendered a blank form. Added `GET /api/products/{id}`;
  the frontend now shows an error and navigates back instead.
- **Soft warning for selling below cost:** confirm dialog on Add Product
  if cost/unit > selling price (allowed — loss-leaders happen — just no
  longer silent).
- **Stock entry history:** `GET /stock-entries` existed but nothing
  rendered it. Added a `stock-entry-history` screen, linked from More.
- All 32 backend tests pass (25 prior + 7 new: timezone bucketing,
  category dedup/delete, product dup/get-by-id, concurrent-sale race).

**Explicitly out of scope**, per the audit's own section 11 and this
session's judgment call — these are scope/product decisions, not bugs:
- No admin/platform-owner console (list/view/disable shops) — doesn't
  exist at all; every OTP-verified phone number is a fully independent
  shop owner with no higher authority in the system.
- No multi-user/staff (cashier) role per shop — one phone number, full
  access, by design so far.
- No shop-profile edit screen after initial setup (endpoint supports it
  via upsert, no screen calls it a second time).
- No report date-range picker / PDF export (existing P2 backlog item).

## Backlog / Remaining
- **P1 (if targeting real launch):** admin/platform console and/or
  multi-user staff roles, if either is actually expected — currently
  doesn't exist in any form; confirm whether this is required before
  positioning the product as launch-ready.
- **P2:** Date-range picker for reports; export/share report (PDF/CSV).
- **P2:** Employee role with restricted (no-reports) access.
- **P2:** Clean RN-web console warnings (shadow* → boxShadow, pointerEvents).
- **P2:** Top-sellers aggregation in `/dashboard` still scans full sale
  history — move to a Mongo aggregation pipeline once a shop's lifetime
  sale count gets large.
- **P2:** No self-service account/data deletion endpoint yet — referenced
  as a gap in `legal/privacy-policy.md`, worth adding before onboarding
  real users under a published privacy policy.
- **P2:** Shop-profile edit screen (change shop name/address/license after
  initial setup) — backend already supports it via upsert.

## Next Tasks
1. Push all commits to `origin/master` — nothing so far is live.
2. Provision real MongoDB + Twilio, set Railway env vars per README checklist.
3. Decide whether an admin console / staff roles are required before launch.
