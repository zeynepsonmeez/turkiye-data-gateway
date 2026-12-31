from datetime import UTC, datetime, timedelta, timezone

from app.api.params import BBox
from app.caching.keys import fingerprint


def test_spelling_and_order_do_not_change_the_key() -> None:
    a = fingerprint("quakes.list", {"min_mag": 3, "limit": 100, "until": None})
    b = fingerprint("quakes.list", {"limit": 100.0, "min_mag": 3.0})
    assert a == b


def test_equal_instants_in_different_offsets_share_a_key() -> None:
    utc = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    istanbul = utc.astimezone(timezone(timedelta(hours=3)))
    naive_utc = datetime(2026, 12, 31, 12, 0)

    keys = {fingerprint("r", {"since": t}) for t in (utc, istanbul, naive_utc)}
    assert len(keys) == 1


def test_parsed_bbox_is_part_of_the_key() -> None:
    a = fingerprint("r", {"bbox": BBox(25.5, 35.8, 44.8, 42.1)})
    b = fingerprint("r", {"bbox": BBox(25.50, 35.80, 44.80, 42.10)})
    c = fingerprint("r", {"bbox": BBox(25.5, 35.8, 44.8, 42.2)})
    assert a == b != c


def test_route_and_values_separate_entries() -> None:
    assert fingerprint("quakes.list", {"limit": 10}) != fingerprint("quakes.near", {"limit": 10})
    assert fingerprint("r", {"limit": 10}) != fingerprint("r", {"limit": 11})
