"""Utilidades de tiempo.

Se usa un desfase fijo de UTC-5 (Colombia no tiene horario de verano) para no
depender de la base de datos de zonas horarias ``tzdata``, que no viene
instalada por defecto en Windows.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

BOGOTA = timezone(timedelta(hours=-5), "America/Bogota")


def bogota(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=BOGOTA)


def real_now() -> datetime:
    """Hora real del computador (se usa solo para registrar la ingesta)."""
    return datetime.now(BOGOTA)


def to_iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def from_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=BOGOTA)
    return parsed
