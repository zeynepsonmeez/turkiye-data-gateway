"""Cuts a Trivy JSON report down to its findings, for docs/security-evidence.

    python trivy_findings.py trivy-api.json trivy-api.findings.json
"""

import json
import sys

FIELDS = ("VulnerabilityID", "Severity", "PkgName", "InstalledVersion", "FixedVersion")


def main() -> None:
    source, target = sys.argv[1], sys.argv[2]
    with open(source, encoding="utf-8") as f:
        report = json.load(f)
    findings = [
        {"Target": result["Target"], **{k: vuln.get(k) for k in FIELDS}}
        for result in report.get("Results", [])
        for vuln in result.get("Vulnerabilities") or []
    ]
    with open(target, "w", encoding="utf-8") as f:
        json.dump({"ArtifactName": report.get("ArtifactName"), "Findings": findings}, f, indent=1)


if __name__ == "__main__":
    main()
