# KuliahMap Kedah: Cloudflare Relaunch Plan

## Goal

Bring the public app back online on Cloudflare while preserving its existing API, data, admin workflows, and live-update behavior. Keep the current deployment available as a rollback until the Cloudflare release is verified.

## Current system

- React 18/Vite frontend, currently served by the Express app.
- Express API with SQLite, JWT authentication, bcrypt password hashes, Groq AI parsing, scheduled maintenance, and a `ws` WebSocket server.
- The checked-in SQLite database is approximately 180 KB.
- Existing deployment instructions target Fly.io and Docker. Cloudflare cannot run this Node server, SQLite file, `node-cron`, or `ws` server unchanged.
- A request to the documented Fly.io health URL could not resolve DNS from the inspection environment; this does not establish whether the deployment itself is down.

## Target architecture

| Concern | Cloudflare service |
|---|---|
| React static assets and SPA fallback | Cloudflare Pages |
| `/api/*` endpoints | Cloudflare Worker, using native Fetch handlers or a small Worker-compatible router |
| Relational application data | Cloudflare D1 |
| `/ws` live event feed | Durable Object with WebSocket support |
| 6-hour geocoding and daily stale-submission cleanup | Worker Cron Triggers |
| AI schedule parsing | Existing Groq API, with the key stored as a Worker secret |
| Uploaded media | Not required for the current app; consider R2 only if real file uploads are introduced |

Keep the current public API paths and response shapes so the frontend can move with minimal changes. Route `/api/*` and `/ws` through the same custom domain as the static app.

## Upgrade phases

### 1. Prepare and safeguard

- Confirm the Cloudflare account, domain/zone, production hostname, and available D1/Worker limits.
- Back up `backend/data/kuliahmap.db` and record counts for every table before migration.
- Inventory production secrets and configuration without copying secret values into the repository.
- Set up a staging hostname and Cloudflare environments; do not switch production DNS yet.

### 2. Build the Worker API and D1 schema

- Create versioned D1 migrations for `masjid`, `kuliah`, `admin`, `users`, `favorites`, and `reports`, including indexes and foreign-key behavior.
- Port each existing route, preserving validation, filtering, sorting, authorization, and error responses.
- Use D1 prepared statements and explicit transactions for multi-row imports and approval operations.
- Move JWT signing/verification to Web Crypto or a Worker-compatible implementation. Preserve existing token compatibility only if the signing algorithm and secret can be safely carried over; otherwise plan a one-time sign-in reset.
- Preserve password login during cutover. Verify existing bcrypt hashes in a Worker-compatible way and rehash on successful login if the chosen password-hashing scheme changes.
- Store `JWT_SECRET`, `ADMIN_PASSWORD`/bootstrap credentials, and `GROQ_API_KEY` as Cloudflare secrets. Remove production reliance on repository defaults and document secure first-admin setup.
- Add rate limits and request-size limits to login, registration, reports, and AI parsing; restrict CORS to the production and staging origins.

### 3. Migrate data

- Export the SQLite tables and import them into D1 with stable IDs and timestamps.
- Preserve foreign-key relationships and password hashes; do not run the existing seed routine over production data.
- Verify per-table row counts, uniqueness constraints, district totals, and representative records before enabling writes.
- Keep a dated, restorable SQLite backup and a repeatable import script until cutover is complete.

### 4. Restore realtime and scheduled work

- Implement the `/ws` endpoint with a Durable Object that accepts WebSocket connections and broadcasts the existing event types (`kuliah_update`, `new_submission`, and `geocode_update`).
- Preserve client reconnect behavior and the initial connected event; add a small compatibility test for the existing frontend hook.
- Replace `node-cron` with Cron Triggers for the six-hour geocoding and daily stale-pending cleanup.
- Respect Nominatim's usage policy with serialized requests, identify the application in the user agent, and log failures for retry rather than silently dropping them.

### 5. Deploy and cut over

- Build and test the Worker, D1 migrations, Durable Object, and Pages frontend in staging.
- Run API smoke tests for public reads, registration/login, favorites, submissions, admin approval, AI parsing, health, and WebSocket broadcasts.
- Import a fresh production database snapshot during a short write-free window; verify counts and critical reads.
- Deploy Pages and the Worker, then route the production hostname to Cloudflare and check HTTPS, SPA deep links, API responses, and live updates.
- Keep the prior host and backup intact during an observation period. Roll back DNS/routing if data checks, authentication, or realtime behavior regress.

## Release acceptance criteria

- Homepage, map, and deep links load over HTTPS on the production hostname.
- All documented API routes used by the frontend return compatible responses.
- Production data has matching table counts and valid relationships after migration.
- User and admin authentication work without default credentials or exposed secrets.
- Admin approval and bulk import persist correctly and emit the expected live events.
- WebSocket clients reconnect after a Worker/connection restart.
- Scheduled jobs run at their intended cadence and surface errors in Cloudflare logs.
- A tested restore/rollback procedure exists before the old deployment is retired.

## Inputs needed before implementation

- Cloudflare account access, domain/zone and desired production hostname.
- Decision on whether existing passwords and sessions must continue working unchanged; the migration supports password-hash preservation, but JWT continuity depends on the original production secret and signing settings being available.
- The authoritative production database and configuration. The repository database is small, but must not be assumed to contain the latest production records.
