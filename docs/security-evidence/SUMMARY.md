# Security scan summary

Generated 2027-01-01 03:06 UTC by `security/run.sh`.

| Tool | Scope | Result |
|---|---|---|
| Bandit | Python source (SAST) | no issues |
| pip-audit | Python dependencies | 0 known vulnerabilities in 53 packages |
| npm audit | JavaScript dependencies | 0 vulnerabilities in 280 packages (including dev) |
| Gitleaks | Secrets in the full git history | 0 leaks |
| Trivy | Image `api` | no fixable high/critical |
| Trivy | Image `nginx` | no fixable high/critical |
| Trivy | Image `db` | no fixable high/critical |
| Trivy | Image `redis` | no fixable high/critical |
| Trivy | Image `certbot` | no fixable high/critical |
| OWASP ZAP | API scan (OpenAPI, active), anonymous | low: 1, informational: 5 |
| OWASP ZAP | API scan (OpenAPI, active), signed in | low: 1, informational: 3 |
|  | Account endpoint answers during the signed-in scan | 2xx: 11, 3xx: 5, 4xx: 138 |
| OWASP ZAP | Baseline scan (web app, passive) | low: 2, informational: 5 |
| sqlmap | Login body, query and path parameters, account endpoints | 7 endpoints, 24 parameters tested clean, 0 injectable |
| Live check | Object-level authorisation between two accounts | 5 of 5 checks passed |

## ZAP alerts above informational

| Scan | Risk | Alert | Instances |
|---|---|---|---:|
| api-scan | Low | Unexpected Content-Type was returned | 14 |
| api-scan-signed-in | Low | Unexpected Content-Type was returned | 14 |
| baseline | Low | Cross-Origin-Embedder-Policy Header Missing or Invalid | 3 |
| baseline | Low | Timestamp Disclosure - Unix | 1 |
