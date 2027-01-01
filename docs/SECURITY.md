# Security assessment

**Result:** no known vulnerability remains open. The assessment found 12 security issues. All 12 are fixed, each has a regression test or a repeatable check, and the final scans are clean.

- **As of:** 1 January 2027, commit range up to `feature/security-review`.
- **Scope:** the API, the web app, nginx and the four deployed container images.
- **Method:** automated scanners, an external code review, and the project's own security tests.

| | |
|---|---|
| Automated tests | 286 backend, 138 of them in the security test files (authentication, rate limits, OWASP checks, concurrency, error handling), and 39 frontend; all pass in CI |
| Final scan | 0 injectable parameters (sqlmap), no ZAP alert above Low, 0 leaked secrets, 0 known vulnerable dependencies, 0 fixable high or critical image vulnerabilities |
| Issues found and fixed | 12 (3 high, 5 medium, 4 low) |
| Accepted risks | 6, each with a reason and a mitigation (section 5) |

## 1. Scope and method

**In scope:** the REST API (`/v1`), authentication and API keys, the web app, the nginx configuration, and the images `api`, `nginx`, `db` and `redis` as deployed by `docker-compose.yml`.

**Out of scope:** the upstream data sources, the host operating system and network of the eventual server, and TLS. TLS is added at deployment; see section 5.

| Layer | Tool (version) | What it checks |
|---|---|---|
| Static analysis | Bandit 1.9.4, Ruff `S` rules | Insecure patterns in Python code |
| Dependencies | pip-audit 2.10.1, npm audit (npm 11.21.3) | Known vulnerabilities in 86 Python and 280 JavaScript packages |
| Secrets | Gitleaks 8.30.1 | Credentials anywhere in the full git history |
| Images | Trivy 0.77.0 | Vulnerable OS and language packages in every deployed image |
| Dynamic, API | OWASP ZAP 2.17.1 API scan | Active attacks (injection, XSS, path traversal and more) against every operation in the OpenAPI schema |
| Dynamic, web | OWASP ZAP 2.17.1 baseline scan | Headers, CSP, cookies, information disclosure in the web app |
| SQL injection | sqlmap 1.10.12, level 3, risk 2 | Boolean, time-based, error-based and UNION injection in 20 parameters across 5 endpoints, including the login body |
| Logic and concurrency | pytest, external code review | Authorisation, authentication, rate limits, and races under parallel requests |

The dynamic scans ran with rate limits lifted (`docker-compose.loadtest.yml`). The first scan ran with the login limit still on, and its results were distorted by it. Section 4 explains how.

## 2. Final scan results

From `security/run.sh`, which regenerates `security/results/SUMMARY.md`:

| Tool | Result |
|---|---|
| Bandit | no issues |
| pip-audit | 0 known vulnerabilities in 86 packages |
| npm audit | 0 vulnerabilities in 280 packages, including development dependencies |
| Gitleaks | 0 leaks in the full history |
| Trivy `api`, `nginx`, `db`, `redis` | no fixable high or critical vulnerability |
| ZAP API scan | no High or Medium alerts; 1 Low, explained in section 4 |
| ZAP baseline scan | no High or Medium alerts; 2 Low, explained in sections 4 and 5 |
| sqlmap | 20 parameters in 5 endpoints tested, none injectable |

## 3. Findings and fixes

Severity follows the likely impact on this service if the issue were exploited.

| ID | Severity | Finding | Found by | Fix | Verified by |
|---|---|---|---|---|---|
| S-01 | High | **Account lockout could be bypassed.** The failed-login counter was read, incremented in Python and written back. With 30 parallel wrong passwords the counter ended at 2 and the account never locked. | External review, reproduced | One atomic `UPDATE` that increments and sets the lock in the same statement. PostgreSQL serialises updates to the row. | `test_parallel_wrong_passwords_lock_the_account`: 30 parallel requests, then the account is locked |
| S-02 | High | **IP rate limits could be bypassed with a forged header.** nginx appended the real address to the client's `X-Forwarded-For`, and uvicorn used the first entry. A client could choose the address it was rate-limited as. | Code review, reproduced against uvicorn | nginx overwrites `X-Forwarded-For` with the peer address. | Live: 70 requests, each with a different forged address, were counted under one address and refused from the 61st |
| S-03 | High | **Vulnerable packages in the images:** 299 fixable high or critical issues, including OpenSSL, curl, glibc and Kerberos. | Trivy | Newer base images (nginx 1.30, postgis 17-3.6, redis 8.2). Distribution security updates applied at build time. setuptools upgraded. | Trivy: 0 fixable high or critical; the CI `images` job fails on any new critical one |
| S-04 | Medium | **Validation errors echoed the submitted values,** including a rejected password. | Manual test | Errors are RFC 9457 problem details listing field locations and messages, never values. | `test_validation_errors_list_fields_without_echoing_values` |
| S-05 | Medium | **The API key cap (10) could be exceeded.** The handler counted, then inserted; parallel requests created 11 keys. | External review, reproduced | The user's row is locked (`SELECT … FOR UPDATE`) before counting. | `test_parallel_key_creation_respects_the_cap`: 30 parallel requests, exactly 10 created |
| S-06 | Medium | **Invalid API keys were not rate-limited.** They were rejected before the limiter ran, so guessing was bounded only by nginx. | External review | Failed key checks are limited per IP: 10 per minute, then 429. | `test_invalid_api_keys_are_rate_limited_per_ip`, live check |
| S-07 | Medium | **`/docs` loaded Swagger UI from a CDN without Subresource Integrity or a CSP.** | ZAP baseline | One pinned Swagger UI release with SHA-384 integrity. The page's CSP allows a single inline script by hash, without `unsafe-inline` or `unsafe-eval`. | `test_docs.py`; browser check with zero CSP violations; ZAP rescan |
| S-08 | Medium | **Vulnerable development dependencies:** tinypool (prototype pollution to RCE, critical) and @vitest/mocker (path traversal, moderate). These are test-only and never shipped. | npm audit | Vitest 4.1.12. | npm audit: 0 |
| S-09 | Low | **`Retry-After` was too short, and refused requests were counted.** A client that waited the advertised 60 s was refused again. | External review | Refused requests no longer count. `Retry-After` is solved from the sliding-window formula: 66 s in the reported case. | `test_retry_after_is_long_enough`, `test_refused_requests_do_not_count` |
| S-10 | Low | **The shared micro-cache served one client's `RateLimit-Remaining` to others.** | External review | nginx strips `RateLimit-*` from cached responses and restores them only for requests that bypass the cache. | Live: anonymous responses carry none; keyed responses carry their own |
| S-11 | Low | **Missing `Cross-Origin-Opener-Policy` and `Cross-Origin-Resource-Policy`.** | ZAP | Both set to `same-origin`. | ZAP rescan |
| S-12 | Low | **Tests silently reached the application database.** One endpoint used a second session dependency that tests did not override. | CI failure | One session dependency; a fixture fails any test that reaches the database without the test database. | Suite passes with a deliberately broken application database URL |

Three operational issues surfaced during the assessment. They affect availability, not confidentiality, but are recorded because they would have failed a deployment:

- **The PostGIS library and its extension scripts went out of sync.** Applying distribution updates upgraded only one of the two. PostGIS is now held at the image's version, and a migration runs `ALTER EXTENSION postgis UPDATE`.
- **Collation version mismatch after the database image upgrade** (glibc 2.31 → 2.41). Text indexes were rebuilt. New deployments start on the new image and are not affected.
- **nginx kept a recreated API container's old IP and returned 502.** nginx now resolves the upstream through Docker's DNS on each request.

## 4. False positives

Each alert below was investigated, and each explanation is backed by evidence.

**ZAP 40018, "SQL Injection", High, on `POST /v1/auth/login` (`password`).**
ZAP sent `ZAP AND 1=1 -- ` and `ZAP OR 1=1 -- ` and got different responses. The evidence shows this was throttling, not injection:

1. Replayed with the limit reset, both payloads and three others returned byte-identical responses: `401`, 41 bytes.
2. The scan had run with the general limits lifted but the login limit (10 per minute) still active. Some probes were therefore answered `429` and others `401`, and ZAP read that difference as manipulated results.
3. With the login limit also lifted, the same ZAP scan raised no injection alert; all 119 checks passed.
4. sqlmap, run independently with level 3 and risk 2, found neither JSON field of the login body injectable.
5. All queries go through SQLAlchemy with bound parameters; no SQL is built from strings.

**Trivy CVE-2025-47273, setuptools 70.3.0, High, in the `api` image.**
The report comes from the SBOM that pip ships in `pip/_vendor/bom.cdx.json`. pip vendors only `pkg_resources` from that release, and the vulnerability is in `setuptools.package_index`, which is not present. The installed setuptools is 84.2.1. The entry is recorded in `.trivyignore`.

**Bandit B311, "pseudo-random generator", Low, in `app/ingest/http.py`.**
`random.uniform` adds jitter to retry delays. It is not used for anything security-related. The line is annotated with the reason.

**ZAP 100001, "Unexpected Content-Type", Low.**
ZAP probed paths outside the API, such as cloud metadata endpoints (`/latest/meta-data/`). Those paths belong to the web app, which answers any unknown path with its HTML entry point so that client-side routes work. Paths under `/v1` answer with JSON or `application/problem+json`.

**ZAP 10096, "Timestamp Disclosure", Low.**
The match is a numeric constant inside the MapLibre library bundle. It is not a server timestamp.

## 5. Accepted risks

| Risk | Why it is accepted | Mitigation |
|---|---|---|
| **The lockout can be triggered by anyone who knows an e-mail address,** locking its owner out for 15 minutes. | Without a lockout, a distributed attacker could guess passwords at the rate of all their addresses combined. The lockout protects the account at the cost of a temporary denial of login. | The lock is temporary and returns the same message as a wrong password, so it reveals nothing. The per-IP login limit slows a single attacker. Next step: progressive delays and a notification to the user instead of a fixed lock. |
| **Registration reveals whether an e-mail address is registered** (`409`). | Without e-mail verification there is no way to hide this and still tell a user why registration failed. | 10 registrations per minute per IP in the API, 30 in nginx. Login does not reveal whether an address exists. |
| **`gosu` in the `db` image carries 30 Go standard library CVEs** (crypto/tls, net/http). | gosu runs once at container start to drop root, then `exec`s PostgreSQL. It opens no network connection and parses no certificate, so the vulnerable code is never reached. The gosu maintainers document this. | Scans skip `/usr/local/bin/gosu` explicitly. This is documented in `security/run.sh` and CI. |
| **No `Cross-Origin-Embedder-Policy`.** | It is needed only for features such as `SharedArrayBuffer`, which the app does not use, and `require-corp` would block the cross-origin map tiles. | COOP and CORP are set; the CSP restricts every origin. |
| **The dashboard session token is in `sessionStorage`,** readable by script. | An HttpOnly cookie would need CSRF protection and cookie handling for an API that is otherwise header-authenticated. | A strict CSP with no inline scripts and no HTML rendered from API data. The token lasts 12 hours, is revoked on logout and ends with the tab. |
| **No TLS yet, so no HSTS.** | TLS is terminated by nginx at deployment, together with HSTS. | Tracked in the deployment step. Until then the stack is for local use only. |

Known limitations, planned rather than accepted:

- No multi-factor authentication.
- No breached-password check (k-anonymity range queries).
- No audit log of security events beyond application logs.

## 6. OWASP API Security Top 10 (2023)

| Category | Controls in this service | Tests |
|---|---|---|
| API1 Broken object level authorisation | Every key query is scoped to the caller's user id. Another user's key answers `404`, exactly like a key that does not exist. | `test_a_user_cannot_see_or_revoke_another_users_key` |
| API2 Broken authentication | Argon2id passwords; NIST 800-63B policy; the same error and timing for an unknown e-mail and a wrong password; atomic lockout; 256-bit tokens and keys stored as SHA-256 and compared in constant time; keys only in a header; invalid keys rejected, never treated as anonymous | `test_accounts_integration.py`, `test_passwords_and_tokens.py`, `test_concurrency_integration.py` |
| API3 Broken object property level authorisation | Response models list their fields, so hashes and counters never leave the server. Request models forbid unknown fields, so clients cannot set server-controlled ones. | `test_responses_never_expose_internal_fields`, `test_clients_cannot_set_server_controlled_fields` |
| API4 Unrestricted resource consumption | Sliding-window limits per IP, per key and per day; strict login and key-check limits; at most 500 rows, offsets ≤ 10 000, windows ≤ 366 days, radii ≤ 500 km; 5 MB cap on upstream responses; nginx limits in front | `test_ratelimit.py`, `test_params.py`, rate limit tests |
| API5 Broken function level authorisation | Account endpoints need a session; an API key cannot manage the account; data endpoints are read-only. | `test_an_api_key_cannot_manage_the_account`, `test_data_endpoints_are_read_only` |
| API6 Unrestricted access to sensitive business flows | Registration and login limited per IP; the key cap is enforced under concurrency. | `test_login_is_rate_limited_per_ip`, `test_parallel_key_creation_respects_the_cap` |
| API7 Server-side request forgery | Upstream URLs are constants in the adapters; nothing a client sends becomes part of an upstream request; redirects are not followed. | `test_does_not_retry_or_follow_non_200` (redirect to `169.254.169.254`) |
| API8 Security misconfiguration | Only nginx is exposed; non-root containers; Redis requires a password; security headers, strict CSP, COOP and CORP; no CORS; RFC 9457 errors without internals; `no-store` on credentials; `/docs` with SRI | `test_security_owasp.py`, `test_docs.py`, `test_problems.py`, ZAP |
| API9 Improper inventory management | One versioned API (`/v1`), fully described by the OpenAPI schema, including every error response | `test_openapi_documents_error_responses` |
| API10 Unsafe consumption of APIs | Upstream data is untrusted: size caps, no redirects, defusedxml (no external entities or entity expansion), Pydantic validation per record, circuit breaker | `test_http.py`, `test_unexpected_or_hostile_xml_is_refused`, adapter tests |

The web app is also covered by the OWASP Top 10 (2021) where it applies:

| Category | Control |
|---|---|
| A02 Cryptographic failures | Argon2id; SHA-256 token storage; TLS at deployment |
| A03 Injection | Bound parameters only (sqlmap: 0 injectable); React escapes all text; CSP forbids inline scripts |
| A05 Security misconfiguration | Section 6, API8 |
| A06 Vulnerable and outdated components | pip-audit, npm audit and Trivy on every push |
| A07 Identification and authentication failures | Section 6, API2 |
| A08 Software and data integrity failures | SRI for the only third-party scripts; lock files; npm install scripts disabled |
| A09 Logging and monitoring failures | Ingestion failures, circuit state and unexpected errors are logged; a security audit log is planned |

## 7. How to reproduce

```bash
security/run.sh                                  # every scan, about 15 minutes
docker compose --profile test run --rm tests     # all backend tests, including security
```

On every push, CI runs the backend and frontend tests and two security jobs:

- `images` builds and scans every deployed image, and fails on a fixable critical vulnerability.
- `security` runs Gitleaks over the whole history, Bandit, pip-audit and npm audit.

Reviewed exceptions are recorded in `.trivyignore` and in this document, and nowhere else.
