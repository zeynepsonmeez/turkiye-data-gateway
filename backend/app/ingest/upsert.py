from collections.abc import Iterable, Mapping, Sequence

from sqlalchemy import func, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

BATCH_SIZE = 1000


def upsert_changed(
    session: Session,
    model: type,
    rows: Iterable[Mapping[str, object]],
    *,
    key: Sequence[str],
    constraint: str,
    columns: Sequence[str],
) -> int:
    """Insert or update rows by their natural key; return how many rows changed.

    Rows whose `columns` are identical to what is stored are not rewritten, so the count
    is only real inserts and updates, and it drives cache invalidation. Duplicate keys in
    the input are collapsed (the last one wins), since one statement cannot update the
    same row twice.
    """
    unique = {tuple(row[k] for k in key): row for row in rows}
    batch = list(unique.values())

    changed = 0
    for start in range(0, len(batch), BATCH_SIZE):
        stmt = insert(model).values(batch[start : start + BATCH_SIZE])
        excluded = stmt.excluded
        differs = [getattr(model, c).is_distinct_from(getattr(excluded, c)) for c in columns]
        stmt = stmt.on_conflict_do_update(
            constraint=constraint,
            set_={**{c: getattr(excluded, c) for c in columns}, "updated_at": func.now()},
            where=or_(*differs),
        ).returning(model.id)
        # rowcount is not reliable for multi-row upserts with psycopg 3; count RETURNING rows.
        changed += len(session.execute(stmt).all())
    return changed
