"""Normalised cache keys.

A key is built only from an endpoint's declared, already-validated parameters, never from
the raw query string. Unknown parameters, their order and their spelling (`3` vs `3.0`,
`+03:00` vs `Z`) therefore map to the same entry, so a client cannot fill the cache with
junk variants or plant an entry under a key that other requests will read (cache
poisoning).
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime


def _canonical(value: object) -> object:
    if isinstance(value, datetime):
        moment = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        return moment.isoformat()
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return float(value)
    if is_dataclass(value) and not isinstance(value, type):
        return _canonical(asdict(value))
    if isinstance(value, Mapping):
        return {str(k): _canonical(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_canonical(v) for v in value]
    return str(value)


def fingerprint(route: str, params: Mapping[str, object]) -> str:
    """A stable digest of a route and its parameters; `None` values are left out."""
    payload = json.dumps(
        {
            "route": route,
            "params": {k: _canonical(v) for k, v in params.items() if v is not None},
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:32]
