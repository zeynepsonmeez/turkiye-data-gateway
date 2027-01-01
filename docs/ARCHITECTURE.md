# Architecture

How Türkiye Data Gateway is built, and why. The [README](../README.md) has the overview;
[SECURITY.md](SECURITY.md), [PERFORMANCE.md](PERFORMANCE.md) and [DEPLOY.md](DEPLOY.md)
cover the assessment, the load tests and the server.

## Accounts, API keys and limits

The data endpoints work without an account. An API key raises the limits.

```bash
curl -X POST localhost:8080/v1/auth/register -H 'Content-Type: application/json' \
     -d '{"email": "you@example.com", "password": "a long passphrase you remember"}'
curl -X POST localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
     -d '{"email": "you@example.com", "password": "a long passphrase you remember"}'
# -> {"access_token": "tdgs_…", "token_type": "bearer", "expires_at": "…"}
curl -X POST localhost:8080/v1/me/keys -H "Authorization: Bearer tdgs_…" \
     -H 'Content-Type: application/json' -d '{"name": "laptop"}'
# -> {"key": "tdg_…", …}   shown once; store it now
curl localhost:8080/v1/quakes -H "X-API-Key: tdg_…"
```

| Caller | Limit |
|---|---|
| Anonymous | 60 requests per minute per IP |
| API key | 600 requests per minute and 10 000 per day per account, shared by its keys |
| Login and registration | 10 per minute per IP in the API, 30 per minute per IP in nginx |
| Account endpoints (`/v1/me`, logout) | 60 per minute per IP |

IP-based limits count an IPv4 address, or an IPv6 /64 (an IPv6 client usually has a whole
/64 and could otherwise use a new address for every request). Every response carries `RateLimit-Limit`, `RateLimit-Remaining`, `RateLimit-Reset` and `RateLimit-Policy`; a refusal is `429` with `Retry-After`. Responses served from the nginx micro-cache cost nothing and are not counted.

| Endpoint | Description |
|---|---|
| `POST /v1/auth/register` | Create an account. Passwords: 12–128 characters, not a common password, not containing the e-mail. |
| `POST /v1/auth/login` | Returns a bearer session token valid for 12 hours. |
| `POST /v1/auth/logout` | Revokes the current session token. |
| `GET /v1/me` | The signed-in account, its key count and limits. |
| `GET /v1/me/keys`, `POST /v1/me/keys`, `DELETE /v1/me/keys/{id}` | List, create (at most 10 active) and revoke API keys. |

How it is built (OWASP API Security Top 10):

- **API1, object level authorisation.** Every key query is scoped to the caller's user id. Another user's key answers `404`, exactly like a key that does not exist, so ids cannot be probed.
- **API2, authentication.** Passwords are hashed with Argon2id. The policy follows NIST SP 800-63B: length and a blocklist, no composition rules. Login gives the same error, in the same time, for an unknown e-mail and a wrong password (an unknown account is verified against a dummy hash), and locks the account for 15 minutes after 10 failures. The failure counter is updated atomically and the lock is re-read under a row lock before a successful login clears it, so parallel guesses cannot get past the limit. Session tokens and API keys are 256-bit random values stored only as SHA-256 hashes and compared in constant time. Keys are shown once, accepted only in the `X-API-Key` header (never in URLs, which end up in logs), and carry a fixed `tdg_` prefix so secret scanners can find leaked ones. An invalid key is rejected, never treated as anonymous.
- **Why opaque tokens and not JWTs.** Sessions are looked up on every request anyway, so a signed token would add key management and `alg` pitfalls and could not be revoked before it expires. An opaque token is revoked by logout immediately.
- **API4, resource consumption.** Sliding-window counters in Redis: unlike fixed windows they do not allow a double burst across a window boundary. If Redis is down the limiter fails open and nginx's coarse per-IP limits still apply.
- **Client addresses cannot be spoofed.** nginx overwrites `X-Forwarded-For` with the real peer address instead of appending to what the client sent. Before this, a client could send `X-Forwarded-For: <any address>` and be rate-limited as that address. Verified live: 70 requests, each with a different forged header, were counted under one address and refused from the 61st.
- Account responses are sent with `Cache-Control: no-store`.

Beyond the API itself:

- **Least privilege.** The API and the workers connect to PostgreSQL as `gateway_app`: rows only, no DDL, no `TRUNCATE`, no roles, no `COPY TO PROGRAM`. Only the migration step uses the owner. nginx and the application containers run as unprivileged users.
- **Only the configured host.** With `SERVER_NAME` set, nginx closes requests for any other `Host` without an answer, so a made-up header can neither create cache entries nor end up in a redirect.
- **No example secrets in production.** The API, the workers and migrations refuse to start with a placeholder password from `.env.example`.
- **Supply chain.** Python dependencies install from hash-pinned lock files (`--require-hashes`); npm install scripts are disabled; CI runs Gitleaks, Bandit, pip-audit, npm audit, ShellCheck and Trivy on every push.
- **Errors.** Every error is an RFC 9457 `application/problem+json` object. Validation errors never echo the submitted values.

The security assessment, with every finding, its fix and how it was verified, is in [SECURITY.md](SECURITY.md).

## Caching

Three layers, each with a job:

| Layer | Where | What it does |
|---|---|---|
| L1 micro-cache | nginx | Keeps public `/v1/` responses for 2 s with request coalescing (`proxy_cache_lock`), so a burst of identical requests reaches the API once. Requests carrying `Authorization` or `X-API-Key` bypass it. Header: `X-Micro-Cache`. |
| L2 response cache | Redis | The real cache, described below. Header: `X-Cache` (`HIT`, `MISS`, `STALE`, `BYPASS`). |
| Client | HTTP | `ETag` on every response, `304 Not Modified` for `If-None-Match`, and `Cache-Control: max-age, stale-while-revalidate`. |

The Redis layer:

- **Event-driven invalidation.** Keys carry a per-namespace version. When ingestion changes rows it increments the version, so every older entry stops being read immediately and expires on its own; nothing has to be found and deleted. A new earthquake is visible on the next request, not after a TTL.
- **Stampede protection.** On a miss one request takes a short Redis lock and queries the database; concurrent requests for the same key wait for its result. Tested with 50 threads against a real Redis: one database query.
- **Stale-while-revalidate.** After 30 s an entry is served stale for up to 5 minutes while a single background task refreshes it, so no client waits on a refresh. A failed refresh keeps the stale entry.
- **Normalised keys.** Keys are built from validated parameters, not the raw query string: unknown parameters, parameter order and spellings such as `3` vs `3.0` or `Z` vs `+03:00` map to the same entry. Clients cannot flood the cache with variants or plant entries for other requests (cache poisoning).
- **Fail-open.** With Redis down, requests are served from the database (`X-Cache: BYPASS`). Errors are never cached.
- **Two Redis instances.** Entries live in `redis-cache` (evicts least recently used, not persisted). Namespace versions, rate limit counters, locks and the task queue live in `redis`, which never evicts: a lost version would start again from 0 and serve entries written under the old numbers as current.

## Ingestion

Each source is an adapter with three steps: fetch, parse, store. Celery beat schedules them; a Redis lock keeps one run per source at a time.

- **Untrusted upstream data (OWASP API10).** Responses are size-capped, redirects are not followed, XML is parsed with defusedxml (no external entities or entity expansion), and every record is validated with Pydantic. Invalid records are dropped and counted; a malformed response never touches stored data.
- **Retries.** Timeouts, connection errors, 429 and 5xx are retried with exponential backoff and jitter; other errors are not.
- **Circuit breaker.** After 3 consecutive failures a source is skipped for 5 minutes, then retried; each failed trial doubles the pause, up to 2 hours. State lives in PostgreSQL, so every worker sees it.
- **Partial failure.** Sources that need several requests (İBB: one per station) store what succeeded and count the rest; a run fails only if every request fails, or if the source answers but no reading has values, so a silent outage still shows up in source health.
- **Time zones.** Every timestamp is stored and returned in UTC. Sources that publish local time (İBB) are converted from Europe/Istanbul.
- **Idempotent upserts.** Events are keyed by `(source, source_event_id)`. Unchanged rows are not rewritten, so a run reports only real inserts and updates.

nginx's configuration and the web app are baked into its image, so `docker compose up -d --build` applies changes to either.

## Web app

React, TypeScript and Vite in [`frontend/`](../frontend/). Maps use MapLibre with OpenFreeMap vector tiles (no API key); charts are drawn in SVG by hand, without a chart library.

- **Same origin.** nginx serves the built app at `/` and proxies `/v1`, so the browser never makes a cross-origin API call and no CORS configuration exists.
- **Content-Security-Policy.** Scripts and styles only from the site itself, no inline scripts or `eval`; tiles only from OpenFreeMap; nothing may frame the site. Verified with zero policy violations on every page.
- **Caching.** Hashed assets are cached for a year as immutable; `index.html` is revalidated on every load, so a deploy is picked up immediately. The map pages and MapLibre (~290 kB gzipped) load only when visited.
- **Responsive and accessible.** Works from 360 px wide without horizontal scrolling. Light and dark themes (following the system by default), Turkish and English. Native form controls, visible focus, a skip link, keyboard-readable charts with a hidden data table, and focus moved to the content on navigation.
- **Session handling.** The dashboard session token lives in `sessionStorage`: it survives a reload, not closing the tab. The CSP above is what limits the risk of script-readable storage.

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173, proxies the API on :8080
npm run lint && npm run typecheck && npm test
```
