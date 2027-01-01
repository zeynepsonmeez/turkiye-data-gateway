"""Sets up two scan accounts and checks object-level authorisation (BOLA) live.

Run by security/run.sh in a container on the stack's network:

    python accounts.py http://nginx:8080 /out

Writes /out/scan-accounts.json (the scan's session token and key, for the authenticated
scans; deleted by run.sh after redaction) and /out/bola.txt (the checks, no secrets).
Standard library only, so it needs nothing installed.
"""

import json
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path


def call(base: str, method: str, path: str, body=None, token=None) -> tuple[int, object]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 (fixed base)
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read()
        return error.code, json.loads(raw) if raw else None


def account(base: str, name: str) -> str:
    # A fresh address per run, so reruns never meet a locked or existing account.
    email = f"scan-{name}-{secrets.token_hex(4)}@example.com"
    password = secrets.token_urlsafe(24)
    status, _ = call(base, "POST", "/v1/auth/register", {"email": email, "password": password})
    assert status == 201, f"register {name}: {status}"
    status, session = call(base, "POST", "/v1/auth/login", {"email": email, "password": password})
    assert status == 200, f"login {name}: {status}"
    return session["access_token"]


def main() -> None:
    base, out = sys.argv[1], Path(sys.argv[2])
    token_a, token_b = account(base, "a"), account(base, "b")
    status, key = call(base, "POST", "/v1/me/keys", {"name": "scan"}, token_a)
    assert status == 201, f"create key: {status}"

    checks = []

    def check(label: str, got: int, expected: int) -> None:
        checks.append((label, got, expected))

    status, keys_b = call(base, "GET", "/v1/me/keys", token=token_b)
    check("B lists keys: A's key is not among them", status, 200)
    assert all(k["id"] != key["id"] for k in keys_b)
    status, _ = call(base, "DELETE", f"/v1/me/keys/{key['id']}", token=token_b)
    check("B revokes A's key by id", status, 404)
    status, _ = call(base, "DELETE", f"/v1/me/keys/{key['id'] + 100000}", token=token_b)
    check("B revokes a key id that does not exist (same answer)", status, 404)
    status, keys_a = call(base, "GET", "/v1/me/keys", token=token_a)
    check("A's key is still active afterwards", status, 200)
    assert any(k["id"] == key["id"] and k["revoked_at"] is None for k in keys_a)
    status, _ = call(base, "GET", "/v1/me/keys")
    check("No session at all", status, 401)

    lines = ["Object-level authorisation (OWASP API1), checked live against the stack", ""]
    lines += [
        f"{'pass' if got == expected else 'FAIL'}  {label}: HTTP {got} (expected {expected})"
        for label, got, expected in checks
    ]
    (out / "bola.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    secrets_out = {"token": token_a, "key": key["key"], "key_id": key["id"]}
    (out / "scan-accounts.json").write_text(json.dumps(secrets_out), encoding="utf-8")
    print("\n".join(lines))
    if any(got != expected for _, got, expected in checks):
        sys.exit(1)


if __name__ == "__main__":
    main()
