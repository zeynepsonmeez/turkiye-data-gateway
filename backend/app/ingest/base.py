from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import ClassVar

import httpx
from sqlalchemy.orm import Session


class ParseError(Exception):
    """The source answered, but not with what we expected."""


@dataclass(frozen=True)
class ParseResult[T]:
    records: list[T]
    rejected: int = 0


@dataclass(frozen=True)
class SourceInfo:
    name: str
    title: str
    attribution: str
    interval_seconds: int
    homepage: str
    # Cache namespace whose version is bumped when this source changes data.
    cache_namespace: str
    notes: list[str] = field(default_factory=list)


class SourceAdapter[T, R = bytes](ABC):
    """One upstream source: fetch raw data (R), parse it into records (T), store them.

    R is the raw response, usually bytes; a source that needs several requests per run
    returns a richer object.

    Adapters keep their upstream URLs as constants. Nothing a client sends ever becomes
    part of an upstream request (OWASP API7, SSRF).
    """

    info: ClassVar[SourceInfo]

    @property
    def name(self) -> str:
        return self.info.name

    @abstractmethod
    def fetch(self, client: httpx.Client, now: datetime) -> R: ...

    @abstractmethod
    def parse(self, raw: R) -> ParseResult[T]: ...

    @abstractmethod
    def store(self, session: Session, records: list[T]) -> int:
        """Insert or update records; return how many rows changed."""
