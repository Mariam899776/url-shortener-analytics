# Trimly

A URL shortener with click analytics, charts and abuse protection. Python (FastAPI), PostgreSQL, vanilla JS with hand-written SVG charts. No accounts: each link gets a private manage key.

Live: https://url-shortener-analytics-dx9i.vercel.app

![Analytics dashboard](docs/stats.png)

| Home | Mobile |
| --- | --- |
| ![Home](docs/home.png) | <img src="docs/mobile.png" width="260"> |

## Features

- **Short links** with random 6-character codes or custom aliases, optional expiry and max-click limit.
- **Analytics**: total clicks, unique visitors, last 24 hours, clicks per day (30-day chart), top referrers, browsers, operating systems and devices. The dashboard refreshes itself every 10 seconds.
- **Bot filtering**: crawlers and link-preview bots are counted separately and excluded from the charts.
- **Privacy**: visitor IPs are never stored. Unique visitors are counted with a salted hash that rotates daily.
- **Abuse protection** (see below).
- **Manage keys instead of accounts**: the creator gets a secret key (kept in the browser's local storage and in a private analytics link). Only that key can view stats or delete the link.
- **Admin page** at `/#/admin`: on a fresh deployment the first admin password is only accepted together with the `ADMIN_SETUP_TOKEN` environment variable, unless the request comes from the machine itself (a local run), so the first visitor from the internet cannot claim the page (PBKDF2-hashed, 200k iterations). After that, sessions use signed 8-hour tokens and login attempts are rate limited. See all links and totals, search, disable/enable links, delete links and their data. If the admin password is lost, set `ADMIN_RESET_TOKEN` on the deployment, open `/#/admin`, click "Forgot the password?", and enter that token with a new password: it replaces the old one and signs out every other session. Remove the variable afterwards.
- Fully documented API at `/api/docs` (OpenAPI).

![Admin page](docs/admin.png)

## Abuse protection

| Risk | Defence |
| --- | --- |
| Links to internal services (SSRF-style) | Rejects localhost, private/loopback/link-local IPs, `.local`/`.internal` hosts |
| Script and file URLs | Only `http` and `https` are accepted; no embedded credentials; length limit |
| Redirect loops and shortener chains | Rejects links to the service itself and to other public shorteners |
| Spam creation | Per-IP sliding-window rate limits (10 creates/min, 60/hour) |
| Hammering redirects | 300 redirects per minute per IP, `429` with `Retry-After` |
| Malicious links already created | Anyone can report a link; 3 distinct reporters disable it automatically |
| Squatting | Reserved aliases, case-insensitive uniqueness |
| Click-limit abuse and races | The click budget is enforced by one atomic SQL `UPDATE`, so concurrent visitors can never exceed `max_clicks` (covered by a test with 12 threads) |
| Extra bad domains | `BLOCKED_DOMAINS` environment variable (comma separated) |

## Architecture

```
Browser (SPA, hash routes)
   |  JSON            302
   v                   v
FastAPI  ---- rate limiter (in memory)
   |  SQLAlchemy
   v
PostgreSQL: links, clicks (indexed by link_id, ts), reports
```

Redirects answer first; the click is recorded in a background task, so analytics never slow the redirect down.

Design decisions and trade-offs:

- Clicks are stored as rows (one per human or bot click) and aggregated per request. It is simple and exact. For millions of clicks per link, pre-aggregate into hourly buckets.
- The rate limiter lives in process memory. That is fine for a single service. With many instances, move it to Redis.
- No user accounts keeps the demo friction-free. Ownership is a random 144-bit key stored only as a SHA-256 hash.

## Run locally

```bash
pip install -r requirements-dev.txt
python -m pytest -q                      # 44 tests
python scripts/seed_demo.py              # optional: demo link with 30 days of fake clicks
python -m uvicorn app.main:app --reload  # http://localhost:8000
```

Uses SQLite by default. Set `DATABASE_URL` for PostgreSQL. Other settings: `DB_SCHEMA`, `PUBLIC_BASE_URL`, `BLOCKED_DOMAINS`, `VISITOR_SALT`, `TRUST_PROXY`, `WEB_CONCURRENCY`.

## API

```bash
curl -X POST $HOST/api/links -H 'content-type: application/json' \
  -d '{"url":"https://example.com/long","alias":"demo","expires_in_days":7,"max_clicks":100}'
# -> {"code":"demo","short_url":"...","manage_token":"..."}

curl $HOST/api/links/demo/stats -H "x-manage-token: <token>"
curl -X DELETE $HOST/api/links/demo -H "x-manage-token: <token>"
curl -X POST $HOST/api/report -H 'content-type: application/json' -d '{"code":"demo","reason":"phishing"}'
```

## Tests

44 automated tests (pytest) run on every push with GitHub Actions: URL validation (including 18 hostile inputs), aliases, rate limiting, UA parsing, click recording, bot separation, token checks, expiry, report-based disabling, and the concurrent click-limit guarantee.

## Project layout

```
app/main.py        routes and redirect logic
app/security.py    URL validation, reserved aliases, rate limiter
app/admin.py       admin password, signed sessions, moderation endpoints
app/analytics.py   user-agent parsing, anonymous visitor ids, stats aggregation
app/db.py          SQLAlchemy models and engine setup
static/            single-page frontend (no build step)
tests/             pytest suite
scripts/           demo data seeder
```

## How this was built

I chose the idea, wrote the requirements and decided what shipped.
An AI assistant wrote a large part of the code with me, including most of the first drafts.
I reviewed every file, ran the app and the tests, and fixed what broke.
When something did not match what I wanted, I changed it or had it redone.
The limits above are things I ran into while testing, not guesses.
