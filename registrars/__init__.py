"""IPO allotment registrar registry."""

from __future__ import annotations

from typing import Dict, List, Optional, Type

from .base import AllotmentRecord, BaseRegistrar, LogFn, PollResult, to_int
from .kfin import KFinRegistrar
from .mufg import MUFGRegistrar

REGISTRAR_CLASSES: Dict[str, Type[BaseRegistrar]] = {
    "kfin": KFinRegistrar,
    "mufg": MUFGRegistrar,
}

REGISTRAR_ALIASES: Dict[str, str] = {
    "kfin": "kfin",
    "kfintech": "kfin",
    "mufg": "mufg",
    "mufg-intime": "mufg",
    "mufgintime": "mufg",
    "linkintime": "mufg",
    "link-intime": "mufg",
    "intime": "mufg",
    "auto": "auto",
}


def normalize_registrar(value: Optional[str]) -> str:
    """Normalize a registrar name/alias to 'kfin', 'mufg', or 'auto'."""
    key = (value or "auto").strip().lower()
    if key not in REGISTRAR_ALIASES:
        valid = ", ".join(["auto", *REGISTRAR_CLASSES.keys()])
        raise ValueError(f"Unknown registrar '{value}'. Expected one of: {valid}")
    return REGISTRAR_ALIASES[key]


def get_registrars(
    choice: Optional[str], logger: Optional[LogFn] = None
) -> List[BaseRegistrar]:
    """Instantiate registrar backend(s) for the given choice ('kfin', 'mufg', or 'auto')."""
    normalized = normalize_registrar(choice)
    if normalized == "auto":
        return [cls(logger=logger) for cls in REGISTRAR_CLASSES.values()]
    return [REGISTRAR_CLASSES[normalized](logger=logger)]


__all__ = [
    "AllotmentRecord",
    "BaseRegistrar",
    "KFinRegistrar",
    "MUFGRegistrar",
    "PollResult",
    "REGISTRAR_CLASSES",
    "get_registrars",
    "normalize_registrar",
    "to_int",
]
