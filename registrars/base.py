"""Shared base classes and result types for IPO allotment registrars."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional


LogFn = Callable[[str], None]


def to_int(value: Optional[str]) -> Optional[int]:
    """Parse a formatted integer string (e.g. '1,250') into an int, or None."""
    if value is None:
        return None
    digits = value.replace(",", "").strip()
    return int(digits) if digits.isdigit() else None


def find_field_ci(data: Dict[str, str], *candidates: str) -> Optional[str]:
    """Case-insensitive lookup returning the first matching field value."""
    lowered = {k.strip().lower(): v for k, v in data.items()}
    for key in candidates:
        val = lowered.get(key.lower())
        if val is not None:
            return val
    return None


@dataclass
class AllotmentRecord:
    """One allotment result entry returned by a registrar."""

    applicant_name: str = ""
    allotted: Optional[int] = None
    applied: Optional[int] = None
    status: str = ""
    category: str = ""
    note: str = ""
    raw_data: Dict[str, str] = field(default_factory=dict)


@dataclass
class PollResult:
    """Outcome of a single registrar check attempt."""

    registrar: str
    company_found: bool
    matched_company: str = ""
    records: List[AllotmentRecord] = field(default_factory=list)
    message: str = ""
    captcha_detected: bool = False

    @property
    def has_definitive_result(self) -> bool:
        """True when at least one record has a numeric allotted share count."""
        return any(r.allotted is not None for r in self.records)


class BaseRegistrar(ABC):
    """Interface implemented by each IPO registrar backend."""

    key: str = ""
    name: str = ""
    url: str = ""

    def __init__(self, logger: Optional[LogFn] = None) -> None:
        self.log: LogFn = logger or (lambda msg: print(msg, flush=True))

    @abstractmethod
    def check_allotment(
        self, driver, company_prefix: str, pan: str
    ) -> PollResult:
        """Load the registrar page, look up company_prefix + pan, and return a PollResult."""
