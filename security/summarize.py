"""Summarises the outputs of security/run.sh into security/results/SUMMARY.md.

Every count is read from the tools' own output files; nothing is typed in by hand.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

OUT = Path(__file__).parent / "results"


def read_json(name: str):
    path = OUT / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def bandit() -> str:
    data = read_json("bandit.json")
    if data is None:
        return "not run"
    by = {}
    for issue in data.get("results", []):
        by[issue["issue_severity"]] = by.get(issue["issue_severity"], 0) + 1
    return ", ".join(f"{k.lower()}: {v}" for k, v in sorted(by.items())) or "no issues"


def pip_audit() -> str:
    data = read_json("pip-audit.json")
    if data is None:
        return "not run"
    deps = data.get("dependencies", [])
    vulns = sum(len(d.get("vulns", [])) for d in deps)
    return f"{vulns} known vulnerabilities in {len(deps)} packages"


def npm_audit() -> str:
    data = read_json("npm-audit.json")
    if data is None:
        return "not run"
    counts = data.get("metadata", {}).get("vulnerabilities", {})
    total = counts.get("total", 0)
    deps = data.get("metadata", {}).get("dependencies", {}).get("total", "?")
    return f"{total} vulnerabilities in {deps} packages (including dev)"


def gitleaks() -> str:
    data = read_json("gitleaks.json")
    return "not run" if data is None else f"{len(data)} leaks"


def trivy(image: str) -> str:
    data = read_json(f"trivy-{image}.json")
    if data is None:
        return "not run"
    by = {}
    for result in data.get("Results", []):
        for vuln in result.get("Vulnerabilities") or []:
            by[vuln["Severity"]] = by.get(vuln["Severity"], 0) + 1
    return ", ".join(f"{k.lower()}: {v}" for k, v in sorted(by.items())) or "no fixable high/critical"


def zap(name: str) -> str:
    data = read_json(f"zap/{name}.json")
    if data is None:
        return "not run"
    by = {}
    for site in data.get("site", []):
        for alert in site.get("alerts", []):
            risk = alert["riskdesc"].split(" ")[0]
            by[risk] = by.get(risk, 0) + 1
    order = ["High", "Medium", "Low", "Informational"]
    return ", ".join(f"{r.lower()}: {by[r]}" for r in order if r in by) or "no alerts"


def zap_alerts(name: str) -> list[str]:
    data = read_json(f"zap/{name}.json") or {}
    rows = []
    for site in data.get("site", []):
        for alert in site.get("alerts", []):
            risk = alert["riskdesc"].split(" ")[0]
            if risk != "Informational":
                rows.append(f"| {name} | {risk} | {alert['name']} | {alert.get('count', '?')} |")
    return rows


def text_lines(name: str) -> list[str]:
    path = OUT / name
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def bola() -> str:
    lines = [line for line in text_lines("bola.txt") if line.startswith(("pass", "FAIL"))]
    if not lines:
        return "not run"
    failed = sum(line.startswith("FAIL") for line in lines)
    return f"{len(lines) - failed} of {len(lines)} checks passed"


def signed_in_coverage() -> str:
    """How the account endpoints answered during the signed-in scan: 2xx proves it was."""
    counts = {}
    for line in text_lines("zap/signed-in-coverage.txt"):
        count, _method, status = line.split()
        counts[status[0] + "xx"] = counts.get(status[0] + "xx", 0) + int(count)
    if not counts:
        return "no requests to /v1/me seen: the scan was not signed in"
    return ", ".join(f"{k}: {v}" for k, v in sorted(counts.items()))


def sqlmap() -> str:
    path = OUT / "sqlmap" / "summary.txt"
    if not path.exists():
        return "not run"
    text = path.read_text(encoding="utf-8", errors="replace")
    targets = text.count("### ")
    vulnerable = len(re.findall(r"is vulnerable|appears to be .* injectable", text))
    clean = len(re.findall(r"does not seem to be injectable", text))
    return f"{targets} endpoints, {clean} parameters tested clean, {vulnerable} injectable"


def main() -> None:
    rows = [
        ("Bandit", "Python source (SAST)", bandit()),
        ("pip-audit", "Python dependencies", pip_audit()),
        ("npm audit", "JavaScript dependencies", npm_audit()),
        ("Gitleaks", "Secrets in the full git history", gitleaks()),
        *[("Trivy", f"Image `{i}`", trivy(i)) for i in ("api", "nginx", "db", "redis")],
        ("Trivy", "Image `certbot/certbot` (third party, unchanged)", trivy("certbot")),
        ("OWASP ZAP", "API scan (OpenAPI, active), anonymous", zap("api-scan")),
        ("OWASP ZAP", "API scan (OpenAPI, active), signed in", zap("api-scan-signed-in")),
        ("", "Account endpoint answers during the signed-in scan", signed_in_coverage()),
        ("OWASP ZAP", "Baseline scan (web app, passive)", zap("baseline")),
        ("sqlmap", "Login body, query and path parameters, account endpoints", sqlmap()),
        ("Live check", "Object-level authorisation between two accounts", bola()),
    ]
    lines = [
        "# Security scan summary",
        "",
        f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by `security/run.sh`.",
        "",
        "| Tool | Scope | Result |",
        "|---|---|---|",
        *[f"| {tool} | {scope} | {result} |" for tool, scope, result in rows],
        "",
        "## ZAP alerts above informational",
        "",
        "| Scan | Risk | Alert | Instances |",
        "|---|---|---|---:|",
        *(
            zap_alerts("api-scan") + zap_alerts("api-scan-signed-in") + zap_alerts("baseline")
            or ["| — | — | none | 0 |"]
        ),
        "",
    ]
    (OUT / "SUMMARY.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
