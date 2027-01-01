# Security assessment

**Result:** within the scope and tests of section 1, no known finding is open. The assessment, in four rounds of review, found 31 issues: 3 high, 6 medium, 20 low and 2 informational. All are fixed, and each fix has a regression test or a repeatable check. Section 8 lists what was not tested; section 6 lists the risks that were accepted, and why.

| | |
|---|---|
| Assessment period | 31 December 2026 – 1 January 2027, in four rounds of code review |
| Tested commit | `27b7bf5` (branch `fix/third-review`) for the scans; `392e848` for the attack scenarios, rerun there after their output was made clearer. The later changes are listed in the README's verification table. The evidence in [`docs/security-evidence/`](security-evidence/) comes from these runs. |
| Environment | The full stack from `docker-compose.yml` on Docker Desktop 29 (Windows 11, WSL 2); the deployment path from `deploy/install.sh` on a clean Ubuntu 24.04 system |
| Test accounts | Created fresh by every run (`scan-a-…@example.com`, `scan-b-…@example.com`, random passwords), never reused |
| Rules of engagement | Only the local stack was attacked. The upstream sources (AFAD, TCMB, İBB) and any third-party service were out of bounds. |
| Automated tests | 331 backend tests, 169 of them in the security test files (authentication, authorisation, rate limits, OWASP checks, concurrency, errors, configuration, database role), and 54 frontend tests; all pass in CI |

The three most important results:

1. **Account protection held under concurrency.** Three races in the lockout, the key cap and the login lock (S-01, S-05) were reproduced with parallel requests and closed with database-level locking. A login timing difference that revealed registered accounts (S-23) was measured, fixed, and measured again.
2. **Least privilege throughout.** The application connects to the database as a role that can change rows but not the schema (S-15). nginx and the application run as unprivileged users (S-18). Quotas belong to accounts, not keys (S-13).
3. **Every deployed image is scanned on every push.** The CI gate caught a base image change that would have shipped four critical nginx vulnerabilities before it reached `main` (S-24).

## 1. Scope and method

**In scope:** the REST API (`/v1`), accounts, sessions and API keys, the web app, the nginx configuration including TLS, the deployment scripts, and every image the server runs: `api` (also used by the worker, the scheduler and migrations), `nginx`, `db`, `redis` (also `redis-cache`) and `certbot`.

**Out of scope:** the upstream data sources, and the operating system and network of the production server, which is provided only shortly before delivery (see section 8).

| Layer | Tool (version) | What it checks |
|---|---|---|
| Static analysis | Bandit 1.9.4, Ruff `S` rules, ShellCheck 0.11.0 | Insecure patterns in Python and in the shell scripts |
| Dependencies | pip-audit 2.10.1 (the hash-pinned lock file), npm audit (npm 11) | Known vulnerabilities in 53 Python and 280 JavaScript packages |
| Secrets | Gitleaks 8.30.1 | Credentials anywhere in the full git history, and in the evidence before it is committed |
| Images | Trivy 0.77.0 | Vulnerable OS and language packages in the five images the server runs |
| Dynamic, API | OWASP ZAP 2.17.1 API scan, twice: anonymous and signed in | Active attacks (injection, XSS, path traversal and more) against every operation in the OpenAPI schema |
| Dynamic, web | OWASP ZAP 2.17.1 baseline scan | Headers, CSP, cookies and information disclosure in the web app |
| SQL injection | sqlmap 1.10.12, level 3, risk 2 | Boolean, time-based, error-based and UNION injection in 24 parameters across 7 endpoints, including the login body and the signed-in key endpoints |
| Authorisation | `security/accounts.py` | Live object-level authorisation checks between two accounts |
| Attack scenarios | `security/scenarios.sh` | Quota reset, cache fragmentation, memory pressure, login timing, example secrets (section 4) |
| Logic and concurrency | pytest; code review in four rounds | Authorisation, authentication, rate limits, and races under parallel requests |

The dynamic scans run with the application's and nginx's rate limits lifted (`docker-compose.loadtest.yml`): throttled answers next to normal ones make scanners report injection that is not there (section 5). The signed-in scan leaves out logout, which would revoke the scan's own session. It counts only because the account endpoints answered it with 2xx while it ran: 11 times, including 9 keys created (`zap-signed-in-coverage.txt`). A scan answered only with 401 would have been discarded.

## 2. Results

From `security/run.sh`, which regenerates [`SUMMARY.md`](security-evidence/SUMMARY.md):

| Tool | Result |
|---|---|
| Bandit | no issues |
| pip-audit | 0 known vulnerabilities in 53 packages |
| npm audit | 0 vulnerabilities in 280 packages, including development dependencies |
| Gitleaks | 0 leaks in the full history |
| Trivy `api`, `nginx`, `db`, `redis`, `certbot` | no fixable high or critical vulnerability, with no exceptions in `.trivyignore` |
| ZAP API scan, anonymous and signed in | no High or Medium alerts; 1 Low each (section 5) |
| ZAP baseline scan | no High or Medium alerts; 2 Low (sections 5 and 6) |
| sqlmap | 24 parameters in 7 endpoints tested, none injectable |
| Object-level authorisation | 5 of 5 live checks passed |
| Attack scenarios | 5 of 5 passed (section 4) |

## 3. Findings

**Severity** combines likelihood and impact on this service. Likelihood asks what an attacker needs: nothing, an account, many addresses, or a position on the server. Impact asks what the attacker gains: data or accounts of others, the integrity of what is served, or availability.

| | Limited impact | Significant impact |
|---|---|---|
| **Easy: no account, one address** | Medium | High |
| **Hard: many addresses, a race, or another flaw first** | Low | Medium |

Informational findings are hardening with no direct exploit.

| ID | Severity | Finding | Fixed in | Kept fixed by |
|---|---|---|---|---|
| S-01 | Medium | Account lockout could be bypassed by parallel guesses | `7dfcadb`, `9dd573b` | CI: `test_parallel_wrong_passwords_lock_the_account`, `test_a_lock_set_while_the_password_is_verified_is_kept` |
| S-02 | High | IP rate limits could be bypassed with a forged `X-Forwarded-For` | `f749bda` | Every install: `deploy/smoke.sh` (forged header) |
| S-03 | High | 299 fixable high or critical vulnerabilities in the images | `da6e327`, `e86133f` | CI: Trivy on every image |
| S-04 | Low | Validation errors echoed the submitted values, passwords included | `6fbef10` | CI: `test_validation_errors_list_fields_without_echoing_values` |
| S-05 | Low | The API key cap could be exceeded by parallel requests | `7dfcadb` | CI: `test_parallel_key_creation_respects_the_cap` |
| S-06 | Low | Failed API key checks were not rate-limited in the application | `1fd7008` | CI: `test_invalid_api_keys_are_rate_limited_per_ip` |
| S-07 | Medium | `/docs` loaded Swagger UI without integrity checks, then allowed the whole CDN | `7a4c7fe`, `4b0b1f0` | CI: `test_docs_csp_allows_the_two_files_not_the_whole_cdn` |
| S-08 | Low | Vulnerable development dependencies | `5dff2cd` | CI: npm audit |
| S-09 | Info | `Retry-After` too short; refused requests counted | `1fd7008` | CI: `test_retry_after_is_long_enough`, `test_refused_requests_do_not_count` |
| S-10 | Low | The shared micro-cache served one client's `RateLimit-*` headers to others | `e97ea2b` | Every install: `deploy/smoke.sh` (no per-client headers on cached answers) |
| S-11 | Info | No `Cross-Origin-Opener-Policy` or `Cross-Origin-Resource-Policy` | `2b08ac8` | Every install: `deploy/smoke.sh` (COOP, CORP) |
| S-13 | Medium | API quotas belonged to keys, so more keys or a new key meant more quota | `ddb910e` | CI: `test_a_new_key_does_not_reset_the_quota`; script: quota scenario |
| S-14 | Medium | Memory pressure could evict rate limit counters, the task queue and cache versions | `9aaf19b` | CI: `test_evicting_entries_never_brings_back_an_old_one`; script: memory pressure scenario |
| S-15 | Medium | The application connected to the database as a superuser | `089f63f` | CI: `test_db_roles_integration.py` |
| S-16 | Low | The account endpoints had no application rate limit | `8748ec8` | CI: `test_account_endpoints_are_rate_limited_per_ip` |
| S-17 | Low | Production started with example passwords | `6b16f4d` | CI: `test_config.py`; script: example-secrets scenario |
| S-18 | Low | The nginx master process ran as root | `55b84fa`, `60d2a2a` | Rehearsal: `ps` in the container, Let's Encrypt flow |
| S-19 | Low | nginx answered any `Host` header | `5fa19d6` | Every install: `deploy/smoke.sh` (unknown host) |
| S-20 | Low | IPv6 clients could use a new address for every request | `4844905` | CI: `test_ip_limits_count_ipv6_per_64` |
| S-21 | Low | The API key list grew without bound | `dd61e1c` | CI: `test_the_key_list_stays_bounded` |
| S-22 | Low | npm install scripts ran, and Python dependencies were not pinned | `8d614f3`, `031a1d2` | CI: lock files match `pyproject.toml`; build with `--ignore-scripts` |
| S-23 | Low | Login timing revealed whether an e-mail address has an account | `b22980d` | Script: login timing scenario |
| S-24 | High | A base image change brought back critical vulnerabilities (caught by CI before merge) | `60d2a2a`, `848ee12` | CI: Trivy on every image |
| S-25 | Medium | A restore reset the cache versions and kept the old cache entries | `cfff319` | Once, live (entries before and after a restore) |
| S-26 | Low | Stampede protection gave up after two seconds | `4d9296d` | CI: `test_waits_for_a_computation_slower_than_two_seconds` and three more; `test_concurrent_misses_compute_once` |
| S-27 | Low | CI ran scanners and actions from movable tags, while this report said they were pinned | `833f779` | CI: the workflow itself (no movable reference left) |
| S-28 | Low | A source response with no valid records was recorded as a healthy run | `5f1041e` | CI: `test_a_bulletin_without_valid_currencies_fails` and two more |
| S-29 | Low | Unexpected errors during ingestion did not count as source failures | `e399abe` | CI: `test_an_unexpected_error_while_storing_counts_as_a_failure` |
| S-30 | Low | Nothing kept database backups out of git | `f3de397` | `.gitignore`; Gitleaks in CI |
| S-31 | Low | The example-password check did not look at the password variables themselves | `11e2bdf` | CI: `test_production_refuses_an_example_password_variable` |
| S-32 | Low | Base images were identified by tag only | `d086f26` | CI: every image builds from its pinned digest |

Of the 31 fixes, 24 are checked again by CI on every push, 4 by `deploy/smoke.sh` on every installation and 1 by a scenario script (`security/scenarios.sh`). Two were verified once and are not re-checked automatically: S-18 (nginx running unprivileged, seen in the rehearsal) and S-25 (the restore, tested live).

S-12 of the first version of this report was a test isolation problem, not a vulnerability. It is listed with the operational issues at the end of this section.

### S-01 Account lockout could be bypassed · Medium

- **Affected:** `POST /v1/auth/login`.
- **Found by:** code review, then reproduced.
- **Issue:** the failed-login counter was read, incremented in Python and written back, so 30 parallel wrong passwords left it at 2 and the account never locked. After that was fixed, a second race remained. The lock was checked before the password was verified, and a successful login cleared it unconditionally. A correct password in flight could therefore undo a lock set by parallel failures meanwhile.
- **Fix:** one atomic `UPDATE` increments the counter and sets the lock. Before a successful login clears the lock, it is re-read under a row lock (`SELECT … FOR UPDATE`).
- **Verified:**
  - `test_parallel_wrong_passwords_lock_the_account` (30 parallel requests).
  - `test_a_lock_set_while_the_password_is_verified_is_kept`, which reproduces the second race deterministically: it answers 200 without the fix and 401 with it.
- **Severity:** exploiting it needs parallel requests past the per-IP login limit, hence Medium rather than High.

### S-02 IP rate limits could be bypassed with a forged header · High

- **Affected:** every IP-based limit.
- **Found by:** code review, reproduced against uvicorn.
- **Issue:** nginx appended the peer address to the client's `X-Forwarded-For`, and uvicorn used the first entry. A client could therefore choose the address it was rate-limited as.
- **Fix:** nginx overwrites `X-Forwarded-For` with the peer address.
- **Verified:** live. 70 requests, each with a different forged address, were counted under one address and refused from the 61st.

### S-03 Vulnerable packages in the images · High

- **Found by:** Trivy.
- **Issue:** 299 fixable high or critical vulnerabilities, including OpenSSL, curl, glibc and Kerberos.
- **Fix:** newer base images (nginx 1.30, PostGIS 17-3.6, Redis 8.2), with distribution security updates applied at build time.
- **Verified:** Trivy reports 0 fixable high or critical vulnerabilities. The CI `images` job fails on any new critical one (see S-24).

### S-04 Validation errors echoed the submitted values · Low

- **Affected:** every endpoint with a body or parameters.
- **Found by:** manual test.
- **Issue:** FastAPI's default 422 response contained the rejected input, a rejected password included. Anything that logs responses would then store it.
- **Fix:** errors are RFC 9457 `application/problem+json` objects listing field locations and messages, never values.
- **Verified:** `test_validation_errors_list_fields_without_echoing_values`.

### S-05 The API key cap could be exceeded · Low

- **Affected:** `POST /v1/me/keys`.
- **Found by:** code review, then reproduced.
- **Issue:** the handler counted the active keys, then inserted a new one, so parallel requests created 11 keys.
- **Fix:** the user's row is locked (`SELECT … FOR UPDATE`) before counting.
- **Verified:** `test_parallel_key_creation_respects_the_cap`: 30 parallel requests create exactly 10 keys.

### S-06 Failed API key checks were not rate-limited · Low

- **Affected:** the `X-API-Key` header on every data endpoint.
- **Found by:** code review.
- **Issue:** an invalid key was rejected before the limiter ran, so guessing was bounded only by nginx.
- **Fix:** failed key checks count per IP: 10 per minute, then 429. A valid key keeps working from an address that has used up this limit, so one person's typos do not lock out everyone behind the same network address. Guessing a 256-bit key is not feasible either way; the limit bounds the database lookups such attempts cause.
- **Verified:** `test_invalid_api_keys_are_rate_limited_per_ip`.

### S-07 `/docs` loaded Swagger UI without integrity checks · Medium

- **Affected:** `GET /docs`.
- **Found by:** ZAP baseline scan; the second part by the second code review.
- **Issue:** the page loaded Swagger UI from a CDN without Subresource Integrity or a CSP. After that fix, the CSP still allowed every file on `cdn.jsdelivr.net`, so any package on the CDN could run on the page.
- **Fix:** one pinned Swagger UI release with SHA-384 integrity. The CSP names the two files by full URL and allows one inline script by hash, without `unsafe-inline` or `unsafe-eval`.
- **Verified:**
  - `test_docs.py`, including `test_docs_csp_allows_the_two_files_not_the_whole_cdn`.
  - A browser check with zero CSP violations.
  - A ZAP rescan.

### S-08 Vulnerable development dependencies · Low

- **Found by:** npm audit.
- **Issue:** two test-only packages, never shipped: tinypool (prototype pollution leading to remote code execution, critical) and @vitest/mocker (path traversal, moderate).
- **Fix:** Vitest 4.1.12.
- **Verified:** npm audit reports 0 vulnerabilities.

### S-09 `Retry-After` was too short · Info

- **Found by:** code review.
- **Issue:** a client that waited the advertised 60 s was refused again, and refused requests were counted against it.
- **Fix:** refused requests do not count. `Retry-After` is solved from the sliding-window formula: 66 s in the reported case.
- **Verified:** `test_retry_after_is_long_enough`, `test_refused_requests_do_not_count`.

### S-10 The micro-cache served other clients' rate limit headers · Low

- **Found by:** code review.
- **Issue:** a response stored in nginx's shared 2-second cache carried the `RateLimit-Remaining` of the client that filled it.
- **Fix:** nginx strips `RateLimit-*` from cached responses and adds them back only for requests that bypass the cache.
- **Verified:** live. Anonymous responses carry none; keyed responses carry their own.

### S-11 No COOP or CORP · Info

- **Found by:** ZAP.
- **Fix:** both headers set to `same-origin`.
- **Verified:** ZAP rescan.

### S-13 API quotas belonged to keys · Medium

- **Affected:** all requests made with an API key.
- **Found by:** the second code review.
- **Issue:** each key had its own minute and day quota. An account with 10 keys had ten times the quota: 6,000 requests a minute instead of 600. Revoking a key and creating a new one reset it.
- **Fix:** every key of an account shares one quota.
- **Verified:**
  - `test_daily_quota_applies_to_the_account` and `test_a_new_key_does_not_reset_the_quota`; both fail without the fix.
  - The quota scenario: `RateLimit-Remaining` keeps falling across three rotated keys.

### S-14 Memory pressure could evict counters, the queue and cache versions · Medium

- **Affected:** rate limiting, ingestion, and the correctness of cached answers.
- **Found by:** the second code review, extended.
- **Issue:** one Redis instance with `allkeys-lru` held everything. Under memory pressure, for example from many distinct queries, it could evict rate limit counters (a limit bypass) and the Celery queue (lost ingestion runs). It could also evict cache namespace versions. A lost version starts again from 0, and entries written under the old numbers would then be served as current data.
- **Fix:** entries live in `redis-cache` (`allkeys-lru`, not persisted). Counters, versions, locks and the queue live in `redis` (`noeviction`).
- **Verified:**
  - `test_a_lost_version_would_serve_old_entries_as_current` shows the failure.
  - `test_evicting_entries_never_brings_back_an_old_one` shows it cannot happen any more.
  - The memory pressure scenario: with the cache 1 MB above its use, 3,000 distinct requests evicted 2,411 entries, every version stayed, and every request was answered.

### S-15 The application connected as a database superuser · Medium

- **Affected:** the API, the worker and the scheduler.
- **Found by:** the second code review.
- **Issue:** the services used the owner role created by the PostgreSQL image, a superuser. An injection or a bug would have had the whole server at its disposal, including `COPY … TO PROGRAM`, which runs commands on the database host.
- **Fix:** migrations run as the owner. The services connect as `gateway_app`, which the migration step creates or updates: `SELECT`, `INSERT`, `UPDATE` and `DELETE` on the tables, nothing else.
- **Verified:**
  - `test_db_roles_integration.py`: rows can be changed; `CREATE`, `DROP`, `ALTER`, `TRUNCATE`, writes to the migration history, `CREATE ROLE` and `COPY TO PROGRAM` are refused.
  - Live: all three services report `current_user = gateway_app`, not a superuser, and ingestion runs cleanly.
- **Severity:** exploiting it needs another flaw first, but the impact is the database server, hence Medium.

### S-16 No application rate limit on the account endpoints · Low

- **Affected:** `/v1/me`, `/v1/me/keys`, `POST /v1/auth/logout`.
- **Found by:** the second code review.
- **Issue:** only nginx limited these endpoints; the application had no limit of its own on them.
- **Fix:** 60 per minute per IP, checked before the session lookup.
- **Verified:** `test_account_endpoints_are_rate_limited_per_ip`, `test_signed_out_requests_count_towards_the_account_limit`.

### S-17 Production started with example passwords · Low

- **Found by:** the second code review.
- **Issue:** nothing stopped a server from running with the passwords in `.env.example`. The first version of the fix had a flaw of its own, found while verifying it: it raised a pydantic validation error, which prints the settings it was given, the real passwords included, into the log.
- **Fix:** with `ENVIRONMENT=production`, the API, the worker and migrations stop with a plain error that names the setting, not its value.
- **Verified:**
  - `test_config.py`, which also checks that the error carries no password.
  - The example-secrets scenario.

### S-18 The nginx master process ran as root · Low

- **Found by:** the second code review.
- **Fix:** the official nginx image runs as its `nginx` user (uid 101), listening on 8080/8443 (published as 80/443). It writes only its pid, temporary files, the micro-cache and the entrypoint's output. A certbot deploy hook, stored with the certificate and run on every renewal, gives that user read access to the private key.
- **Verified:**
  - `ps` in the container shows `nginx` for the master and the workers.
  - The Let's Encrypt rehearsal (issue, serve, renew) passed with the unprivileged nginx.

### S-19 nginx answered any `Host` header · Low

- **Found by:** the second code review.
- **Issue:** a made-up `Host` created a new micro-cache entry for every value and would appear in the HTTP-to-HTTPS redirect.
- **Fix:** with `SERVER_NAME` set, requests for any other host are closed without an answer (444). The names used on the server itself and between containers (`localhost`, `127.0.0.1`, `nginx`) stay allowed.
- **Verified:**
  - Live: the configured name and the internal names answer 200; `evil.example` and `ci.test.evil.example` get no answer.
  - `deploy/smoke.sh` checks it on every installation.

### S-20 IPv6 clients could use a new address for every request · Low

- **Found by:** the second code review.
- **Issue:** IP limits counted single addresses, but an IPv6 client is usually given a whole /64.
- **Fix:** IPv6 addresses are counted per /64; IPv4-mapped addresses count as the IPv4 address. nginx's coarse limit in front still counts single addresses.
- **Verified:** `test_ip_limits_count_ipv6_per_64`.

### S-21 The API key list grew without bound · Low

- **Affected:** `GET /v1/me/keys`.
- **Found by:** the second code review.
- **Issue:** revoked keys are kept as a record, and the list had no limit, so a create-and-revoke loop grew the response indefinitely.
- **Fix:** the list returns every active key (at most 10) and the 20 most recently revoked.
- **Verified:** `test_the_key_list_stays_bounded`.

### S-22 Supply chain · Low

- **Found by:** the second code review.
- **Issue:** this report and a Dockerfile comment claimed that npm install scripts were off by default, which is not true. Python dependencies were installed from version ranges, so a build could pick up any new release.
- **Fix:**
  - `frontend/.npmrc` disables install scripts everywhere, and the image build passes `--ignore-scripts`.
  - Python dependencies install from hash-pinned lock files with `--require-hashes`.
  - CI fails if the lock files no longer match `pyproject.toml`, and pip-audit audits the lock file itself.
- **Verified:** the build, the 39 frontend tests and the 318 backend tests pass with scripts disabled and locked dependencies.

### S-23 Login timing revealed registered accounts · Low

- **Affected:** `POST /v1/auth/login`.
- **Found by:** the timing scenario.
- **Issue:** a wrong password for an existing account waited for the failed-login counter to be written; an unknown e-mail did not. Over 400 logins each, the medians were 62.0 and 59.4 ms, with a Mann-Whitney z of 6.47 (two-sided p < 0.001): a real difference.
- **Fix:** the counter is written in a background task after the same 401 has been sent.
- **Verified:** the same measurement on the tested commit gave 50.4 and 50.5 ms, z = 0.29 (two-sided p = 0.78), which is not distinguishable. The lockout tests pass unchanged.
- **Severity:** registration already reveals whether an address is registered (section 6), and login is limited to 10 per minute per IP, hence Low.

### S-24 A base image change brought back critical vulnerabilities · High, caught before merge

- **Found by:** CI (Trivy), on the branch.
- **Issue:** switching to `nginxinc/nginx-unprivileged:1.30-alpine` for S-18 brought nginx 1.30.6 with four critical CVEs. That image was three months old, and the nginx package comes from nginx's own repository, so `apk upgrade` could not fix it. The same scan run showed two more problems:
  - pip in the API image vendored urllib3 and msgpack with high CVEs;
  - the certbot release image carried 16 fixable high ones.
- **Fix:**
  - The official nginx image (1.30.9), run as its unprivileged user.
  - No pip in the runtime API image, which installs nothing at run time.
  - A thin certbot image (`docker/certbot`) with Alpine's updates and without pip, now scanned in CI like the rest.
- **Verified:** Trivy reports 0 fixable high or critical vulnerabilities in all five images, with no exceptions.
- **Severity:** High, because it would have shipped. It never reached `main`: the gate did its job.

### S-25 A restore reset the cache versions and kept the old entries · Medium

- **Affected:** `deploy/restore.sh`.
- **Found by:** the third code review, and worse than it reported.
- **Issue:** the script predated the Redis split (S-14). It flushed `redis`, which now holds the cache versions, the rate limit counters and the task queue, and left `redis-cache` with every entry computed from the data being replaced. With the versions back at 0, entries written under old numbers could be served as current: the failure S-14 closed, reopened by a restore.
- **Fix:** a restore flushes `redis-cache` only.
- **Verified:** live. There were 5 cache entries before a restore and 0 after, with the versions (2 and 13) and the counters unchanged.
- **Severity:** it serves wrong data, but only after an operator restores a backup, hence Medium.

### S-26 Stampede protection gave up after two seconds · Low

- **Affected:** the Redis response cache (`backend/app/caching/store.py`).
- **Found by:** the third code review.
- **Issue:** requests waiting for another request's computation gave up after a fixed 2 s and ran the query themselves. Every query here takes milliseconds, but a slow one would still have stampeded the database.
- **Fix:**
  - Waiters wait as long as the computing request's lock can live (10 s), and try the lock again each round, so if the holder fails without writing, one waiter takes over.
  - Whoever takes the lock re-reads the entry first. Without that, a waiter that took the lock just after the holder released it computed again; the real-Redis test caught this.
- **Verified:** four tests fail on the old code: a 5 s computation is waited for; a failed holder is replaced by one waiter at once; waiting ends only at the lock's lifetime; and 20 concurrent misses on a 3 s query against a real Redis compute once.

### S-27 Scanners and actions were not pinned in CI · Low

- **Found by:** the third code review.
- **Issue:** `security/run.sh` pinned every tool, but CI ran Trivy and Gitleaks from `latest`, Bandit and pip-audit from open version ranges, and GitHub Actions from movable major tags; the certbot image installed an unbounded setuptools. This report claimed the scanners were pinned.
- **Fix:**
  - Actions are pinned to commit SHAs and the runner to `ubuntu-24.04`; every scanner and package is pinned to an exact version.
  - Dependabot proposes updates to actions, base images and npm packages every week.
  - Base images stayed pinned to a release line, not a digest; S-32 pins them to digests as well.
- **Verified:** no movable reference is left in the workflow; CI passes.

### S-28 An empty source response was recorded as a healthy run · Low

- **Affected:** the AFAD, TCMB and İBB adapters.
- **Found by:** the third code review, for TCMB and İBB; AFAD had the same gap.
- **Issue:** a response that parsed but held no valid record was stored as a success. A format change would have shown as a healthy source while its data went stale.
- **Fix:** a TCMB bulletin with no valid currency, an İBB station list with no valid station, or an AFAD two-day window with no valid event now fails, and counts towards the circuit breaker. None of these is empty in normal operation.
- **Verified:** six tests, which fail on the old code. All three live sources still succeed.

### S-29 Unexpected ingestion errors did not count as failures · Low

- **Affected:** `backend/app/ingest/runner.py`.
- **Found by:** the third code review.
- **Issue:** only fetch and parse errors were recorded. A database error or a bug while storing escaped the runner, so the circuit breaker never counted it and `/v1/meta/sources` kept showing the last success.
- **Fix:** any exception rolls the run back and counts as a failure. Only its type is stored, because the message can hold SQL and data; the traceback goes to the log.
- **Verified:** `test_an_unexpected_error_while_storing_counts_as_a_failure`, which also checks that no message is stored. It fails on the old code.

### S-30 Nothing kept database backups out of git · Low

- **Found by:** while fixing S-25.
- **Issue:** `deploy/backup.sh` writes into `backups/` inside the checkout, and `.gitignore` did not list it. A `git add .` would have committed dumps with user accounts and password hashes.
- **Fix:** `backups/` is ignored.
- **Verified:** `git status` no longer lists the dumps. The history holds none (checked with `git log --all`).

### S-31 The example-password check missed the password variables · Low

- **Found by:** the fourth code review.
- **Issue:** S-17 checked the connection URLs for placeholder passwords, but not `POSTGRES_PASSWORD`, `REDIS_PASSWORD` and `APP_DB_PASSWORD`, which the containers read directly. Each of them also ends up in a checked URL, but only if the operator keeps the two consistent.
- **Fix:** in production, each of the three variables is checked on its own as well.
- **Verified:** `test_production_refuses_an_example_password_variable`. Live: with real URLs and `REDIS_PASSWORD=change-me-redis`, the API refuses to start, and it starts with real passwords.

### S-32 Base images were identified by tag only · Low

- **Found by:** the fourth code review, after the earlier rounds had noted it too.
- **Issue:** every Dockerfile named its base image by tag (`nginx:1.30-alpine` and the like). A tag can be moved, so two builds of the same source could start from different images.
- **Fix:** every `FROM` names the tag and its multi-architecture digest (`nginx:1.30-alpine@sha256:…`). Dependabot proposes new digests as pull requests, so updates are reviewed rather than silent. Builds still apply the distribution's security updates on top, so an image is reproducible in its base, not byte for byte.
- **Verified:** all images build from the pinned digests, and the tests and the nginx configuration check pass.

**Operational issues.** Found during the assessment, they affect availability rather than confidentiality, and would have failed a deployment:

- **The PostGIS library and its extension scripts went out of sync.** Distribution updates upgraded only one of the two. PostGIS is held at the image's version, and a migration runs `ALTER EXTENSION postgis UPDATE`.
- **Collation version mismatch after the database image upgrade** (glibc 2.31 → 2.41). Text indexes were rebuilt. New deployments start on the new image and are not affected.
- **nginx kept a recreated API container's old IP and returned 502.** nginx now resolves the upstream through Docker's DNS on each request.
- **Tests silently reached the application database** (the former S-12). One endpoint used a second session dependency that the tests did not override. There is now one session dependency, and a fixture fails any test that reaches a database other than the test database.
- **Three installer bugs found in rehearsals.** Reading `.env` before it existed, an unresolvable domain and a missing default route each stopped `deploy/install.sh` under `set -e` without a message. Each now gives a clear message or warning.
- **The worker and the scheduler stayed down after Docker restarted** (found locally). `unless-stopped` does not restart a container that was stopped, and the data went stale while every page kept answering. On the server every service now uses `restart: always`, and `deploy/smoke.sh` fails if the worker or the scheduler is not running (`05c46e5`).
- **Backups could silently never run** (third review). The installer wrote a cron file without checking for cron. It now installs and enables cron where needed and takes a test backup at once; backups and restores share a lock; and a restore that fails halfway starts the services again instead of leaving the site down (`07e4923`).
- **A failing page blanked the whole app** (third review). After a redeploy, an open tab asking for a page chunk that no longer exists lost even its navigation. An error boundary now keeps the layout and offers a reload; `tools/ui_check.py` checks it by blocking that chunk (`b337dc1`).

## 4. Attack scenarios

From `security/scenarios.sh` ([`scenarios.txt`](security-evidence/scenarios.txt)), against the stack with rate limits lifted:

| Scenario | What was done | Result |
|---|---|---|
| Quota reset by key rotation | 5 requests with a key, revoke it, create a new one, three times | `RateLimit-Remaining` kept falling across keys: pass (S-13) |
| Cache fragmentation | 20 variants of one query with junk parameters (`&x=1`, `&x=2`, …) | nginx's micro-cache missed each time, as its key is the raw URI; all 20 hit the same normalised Redis entry: pass |
| Memory pressure | Cache memory capped 1 MB above its use, then 3,000 distinct `/v1/quakes/near` queries | 2,411 entries evicted, every cache version kept, every request answered: pass (S-14) |
| Login timing | 400 failed logins for an existing account and 400 for unknown addresses, interleaved at random | Before the fix z = 6.47 (S-23); on the tested commit z = 0.29, p = 0.78: pass |
| Example secrets | Start the API with `ENVIRONMENT=production` and the example database password | Refused: `DATABASE_URL still has an example password`: pass (S-17) |

A different `Host` header per request cannot fragment the cache on a server, because nginx answers only its configured names (S-19).

## 5. False positives

Each alert below was investigated, and each explanation is backed by evidence.

**ZAP 40018, "SQL Injection", High, on `POST /v1/auth/login` (`password`).** This came from the first scan, which ran with the login limit still on. ZAP sent `ZAP AND 1=1 -- ` and `ZAP OR 1=1 -- ` and got different responses. The evidence shows this was throttling, not injection:

1. Replayed with the limit reset, both payloads and three others returned identical responses: `401`, 41 bytes.
2. Some probes had been answered `429` and others `401`, and ZAP read that difference as manipulated results.
3. With the login limit lifted as well, the same scan raised no injection alert. It stays clean in every later scan, signed in or not.
4. sqlmap (level 3, risk 2) found neither field of the login body injectable.
5. All queries go through SQLAlchemy with bound parameters; no SQL is built from strings.

**Bandit B311, "pseudo-random generator", Low, in `app/ingest/http.py`.** `random.uniform` adds jitter to retry delays. It is not used for anything security-related, and the line is annotated with the reason.

**ZAP 100001, "Unexpected Content-Type", Low, in both API scans.** ZAP probed paths outside the API, such as cloud metadata endpoints (`/latest/meta-data/`). Those paths belong to the web app, which answers any unknown path with its HTML entry point so that client-side routes work. Paths under `/v1` answer with JSON or `application/problem+json`.

**ZAP 10096, "Timestamp Disclosure", Low.** The match is a numeric constant inside the MapLibre library bundle, not a server timestamp.

**Gitleaks, `generic-api-key`, in the first copy of the evidence.** The match was `GPG_KEY` in the Python base image's configuration inside a full Trivy report. It is the public fingerprint of the key that signs Python releases. The evidence now keeps only Trivy's findings, and Gitleaks checks the copy before it can be committed.

**Earlier, Trivy CVE-2025-47273 (setuptools 70.3.0) in the `api` image.** This came from the SBOM that pip ships in `pip/_vendor`, not from an installed setuptools. It went away with pip itself (S-24), and `.trivyignore` is now empty.

## 6. Accepted risks

| Risk | Why it is accepted | Mitigation |
|---|---|---|
| **Anyone who knows an e-mail address can trigger its lockout,** locking the owner out for 15 minutes. | Without a lockout, a distributed attacker could guess passwords at the combined rate of all their addresses. | The lock is temporary and answers like a wrong password, so it reveals nothing. The per-IP login limit slows a single attacker. Planned: progressive delays and a notification instead of a fixed lock. |
| **Registration reveals whether an e-mail address is registered** (`409`). | Without e-mail verification there is no way to hide this and still tell a user why registration failed. | 10 registrations per minute per IP in the API, 30 in nginx. Login does not reveal it (S-23). |
| **Responses from nginx's micro-cache are not counted** by the application's limits. | They cost the API nothing: the limit protects the API, and these never reach it. | nginx's per-IP limit (20 per second) applies to every request. |
| **The limiter fails open** if the `redis` instance is unreachable or full (`noeviction` refuses writes). | Failing closed would turn a Redis outage into an API outage. | nginx's per-IP limits still apply. The instance holds only small counters with expiry times (128 MB), and the IPv6 /64 grouping keeps their number down. |
| **A query slower than 10 s is computed again by the waiting requests** (S-26). | The wait is bounded by the lock's lifetime, so that no request waits forever behind a stuck computation. | Queries take milliseconds here; a 10 s query would be a fault in itself, and the database statement would have to be fixed. |
| **During a slow first query, waiting requests hold an API thread for up to 10 s** (S-26). | Letting them give up sooner reopens the stampede the wait prevents. | Queries take milliseconds here. nginx already merges identical public requests in front of the API (`proxy_cache_lock`), so few requests wait in the API at all. |
| **A valid API key works from an address that used up its invalid-key limit** (S-06). | Blocking the address would lock out everyone behind it, such as a whole campus behind one NAT, because of one person's typos. | 256-bit keys cannot be guessed. The limit bounds the lookups such attempts cause. |
| **`gosu` in the `db` image carries Go standard library CVEs** (crypto/tls, net/http). | gosu runs once at container start to drop root, then `exec`s PostgreSQL. It opens no connection and parses no certificate, so the vulnerable code is never reached. | Scans skip `/usr/local/bin/gosu` explicitly, in `security/run.sh` and CI. |
| **Some containers start as root:** `db` and `redis` drop to their own users at start-up, and `certbot` stays root. | That is how the official images work. certbot must write its own files. | certbot has no ports and shares only the certificate volumes. The private key is readable by nginx's group and no one else. |
| **No `Cross-Origin-Embedder-Policy`** (the ZAP baseline alert). | It is needed only for features such as `SharedArrayBuffer`, which the app does not use, and `require-corp` would block the cross-origin map tiles. | COOP and CORP are set, and the CSP restricts every origin. |
| **The dashboard session token is in `sessionStorage`,** readable by script. | An HttpOnly cookie would need CSRF protection and cookie handling for an API that is otherwise header-authenticated. | A strict CSP with no inline scripts and no HTML rendered from API data. The token lasts 12 hours, is revoked on logout and ends with the tab. |

TLS is no longer an accepted risk. nginx terminates TLS 1.2 and 1.3 with Mozilla's intermediate profile. Let's Encrypt certificates are issued for a domain or the server's IP address, renewed automatically, and served with HSTS. Port 80 redirects to HTTPS. See [DEPLOY.md](DEPLOY.md).

Known limitations, planned rather than accepted: no multi-factor authentication, no breached-password check (k-anonymity range queries), no audit log of security events beyond application logs, and no password change or account deletion endpoints yet.

## 7. OWASP mapping

### OWASP API Security Top 10 (2023)

| Category | Controls in this service | Tests and evidence |
|---|---|---|
| API1 Broken object level authorisation | Every key query is scoped to the caller's user id. Another user's key answers `404`, exactly like a key that does not exist. | `test_a_user_cannot_see_or_revoke_another_users_key`; live check `bola.txt` (5 of 5) |
| API2 Broken authentication | Argon2id passwords; NIST 800-63B policy; the same error and timing for an unknown e-mail and a wrong password; lockout that holds under concurrency; 256-bit tokens and keys stored as SHA-256 and compared in constant time; keys only in a header; invalid keys rejected, never treated as anonymous | `test_accounts_integration.py`, `test_passwords_and_tokens.py`, `test_concurrency_integration.py`; timing scenario |
| API3 Broken object property level authorisation | Response models list their fields, so hashes and counters never leave the server. Request models forbid unknown fields, so clients cannot set server-controlled ones. | `test_responses_never_expose_internal_fields`, `test_clients_cannot_set_server_controlled_fields` |
| API4 Unrestricted resource consumption | Sliding-window limits per IP (IPv6 per /64), per account per minute and per day, on login, on failed key checks and on account endpoints; at most 500 rows, offsets ≤ 10 000, windows ≤ 366 days, radii ≤ 500 km; bounded key list; 5 MB cap on upstream responses; nginx per-IP limits in front. Cached answers from nginx are not counted (section 6). | `test_ratelimit.py`, `test_params.py`, account and quota tests; quota and memory pressure scenarios |
| API5 Broken function level authorisation | Account endpoints need a session; an API key cannot manage the account; data endpoints are read-only. | `test_an_api_key_cannot_manage_the_account`, `test_data_endpoints_are_read_only` |
| API6 Unrestricted access to sensitive business flows | The sensitive flows are account creation, login and key management: registration and login are limited per IP, keys are capped at 10 under concurrency, and the quota cannot be multiplied or reset through keys. | `test_login_is_rate_limited_per_ip`, `test_parallel_key_creation_respects_the_cap`, quota tests |
| API7 Server-side request forgery | Upstream URLs are constants in the adapters; nothing a client sends becomes part of an upstream request; redirects are not followed. | `test_does_not_retry_or_follow_non_200` (redirect to `169.254.169.254`) |
| API8 Security misconfiguration | Only nginx is exposed; nginx and the application run unprivileged; least-privilege database role; both Redis instances require a password; host allow-list; TLS with HSTS; security headers, strict CSP, COOP and CORP; no CORS; RFC 9457 errors without internals; `no-store` on credentials; no start with example secrets. Exceptions are in section 6. | `test_security_owasp.py`, `test_db_roles_integration.py`, `test_config.py`, `test_docs.py`, `test_problems.py`, ZAP, `deploy/smoke.sh` |
| API9 Improper inventory management | One versioned API (`/v1`), fully described by its OpenAPI schema including every error response. `/docs` and `/openapi.json` are public on purpose: this is a public API. `/health/live` and `/health/ready` reveal only `ok` or `unavailable` per dependency. | `test_openapi_documents_error_responses`, `test_health.py` |
| API10 Unsafe consumption of APIs | Upstream data is untrusted: size caps, no redirects, defusedxml (no external entities or entity expansion), Pydantic validation per record, circuit breaker | `test_http.py`, `test_unexpected_or_hostile_xml_is_refused`, adapter tests |

### OWASP Top 10 (2025)

| Category | How it applies here |
|---|---|
| A01 Broken Access Control | API1 and API5 above; the database role limits what the application itself can do (S-15); nginx answers only its own host names (S-19). |
| A02 Security Misconfiguration | API8 above. Configuration is in the repository and checked in CI: `nginx -t` in both TLS modes, the production compose file, ShellCheck. |
| A03 Software Supply Chain Failures | Hash-pinned Python lock files; npm lock file with install scripts disabled; base images pinned to a tag and its digest, with the distribution's security updates applied at build time; GitHub Actions pinned to commit SHAs; scanners pinned to exact versions in CI and `security/run.sh`; Dependabot proposes updates to all of these; pip-audit, npm audit and Trivy on every push; SRI for the only third-party scripts (S-07, S-22, S-24). |
| A04 Cryptographic Failures | Argon2id for passwords; tokens and keys from the OS CSPRNG, stored as SHA-256 and compared in constant time; TLS 1.2 and 1.3 only, forward-secret AEAD ciphers, HSTS; secrets generated by the installer and never committed (Gitleaks on the whole history). |
| A05 Injection | Bound parameters only (sqlmap: 24 parameters, 0 injectable); validated and normalised parameters; React escapes all text; a CSP without inline scripts; XML through defusedxml. |
| A06 Insecure Design | Limits designed against concrete abuse: sliding windows instead of fixed ones, quotas per account, races closed in the database, and a cache that cannot serve stale data as current (S-14). Threats and trade-offs are recorded in sections 3 and 6. |
| A07 Authentication Failures | API2 above. |
| A08 Software or Data Integrity Failures | SRI on `/docs`; lock files with hashes; cache integrity through non-evicted versions (S-14); upstream data validated before it is stored; idempotent upserts. |
| A09 Security Logging and Alerting Failures | Ingestion failures, circuit breaker state and unexpected errors are logged. Logs rotate (10 MB, five files per service). There is no security audit log or alerting yet; both are planned (section 6). |
| A10 Mishandling of Exceptional Conditions | Every error is an RFC 9457 problem with no internals; unexpected exceptions become a generic 500 and are logged; the cache and the limiter fail open by design; the circuit breaker isolates failing sources; a failed refresh keeps serving the stale entry. |

## 8. Not tested

- **The production server itself:** operating system hardening, SSH configuration, the provider's firewall. The server is provided shortly before delivery. `deploy/install.sh` checks what it can (ports, clock, reachability), and SSL Labs and `deploy/smoke.sh` are to be run against it then.
- **Let's Encrypt against the real CA.** The whole flow (issue, serve, renew) was rehearsed against Pebble, Let's Encrypt's test CA, not against production Let's Encrypt.
- **Sustained denial of service.** The load test ran 50 concurrent clients; floods beyond that, and slow-request attacks, were not tested.
- **Exhaustion of the `redis` instance,** where `noeviction` makes the limiter fail open (section 6), and flooding the Celery queue. No external input reaches the queue.
- **Manual browser testing for XSS and CSRF** beyond the automated scans and the CSP checks.
- **Backups:** the restore was tested, but not their encryption or off-site copies, which the deployment guide leaves to the operator.
- **Features that do not exist yet:** password change, account deletion, multi-factor authentication.

## 9. How to reproduce

```bash
security/run.sh                                  # every scan, about 20 minutes
security/scenarios.sh                            # the attack scenarios, about 10 minutes
docker compose --profile test run --rm tests     # all backend tests, including security
```

Both scripts write their outputs, with tokens and keys redacted, to [`docs/security-evidence/`](security-evidence/). The tool versions are fixed in `security/run.sh`.

On every push, CI runs the backend and frontend tests and two security jobs:

- `images` builds every image the server runs and scans it with Trivy, failing on a fixable critical vulnerability. It also checks the nginx configuration in both TLS modes and the production compose file.
- `security` runs Gitleaks over the whole history, ShellCheck, Bandit, pip-audit on the lock file and npm audit, and checks that the lock files match `pyproject.toml`.

Reviewed exceptions would be recorded in `.trivyignore` and in this document, and nowhere else. There are none at the moment.
