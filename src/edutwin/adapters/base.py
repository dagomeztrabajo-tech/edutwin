"""Contrato común de los adaptadores de fuentes.

Un adaptador recibe un registro en el formato propio de su fuente y devuelve un
``NormalizedEvent``. No conoce el núcleo del gemelo ni la base de datos: solo
depende del contrato común y de un resolvedor de identificadores.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any, Protocol

from ..contracts import ENTITY_TYPE_BY_EVENT, NormalizedEvent, Trace

IdentityResolver = Callable[[str, str], "str | None"]

_EVENT_NAMESPACE = uuid.UUID("6f1c2a52-7d0e-4c55-9b67-0e5a3f1d2b10")


class AdapterError(ValueError):
    """El registro no puede traducirse al modelo común."""


class SourceAdapter(Protocol):
    source: str
    name: str
    version: str

    def to_event(self, raw: Mapping[str, Any], received_at: datetime) -> NormalizedEvent: ...


def make_event_id(source: str, source_record_id: str) -> str:
    """Identificador determinista: el mismo registro siempre produce el mismo id.

    Gracias a esto un registro reenviado se detecta como duplicado.
    """
    return str(uuid.uuid5(_EVENT_NAMESPACE, f"{source}:{source_record_id}"))


def raw_hash(raw: Mapping[str, Any]) -> str:
    payload = json.dumps(raw, sort_keys=True, ensure_ascii=False, default=str)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def require(raw: Mapping[str, Any], *fields: str) -> None:
    if not isinstance(raw, Mapping):
        raise AdapterError("el registro no es un objeto JSON")
    missing = [f for f in fields if raw.get(f) in (None, "")]
    if missing:
        raise AdapterError("faltan campos obligatorios: " + ", ".join(missing))


def build_event(
    *,
    adapter: SourceAdapter,
    raw: Mapping[str, Any],
    source_record_id: str,
    event_type: str,
    experience_id: str,
    entity_id: str,
    occurred_at: datetime,
    received_at: datetime,
    payload: dict[str, Any],
) -> NormalizedEvent:
    """Construye el evento; Pydantic valida el contrato al instanciarlo."""
    return NormalizedEvent(
        event_id=make_event_id(adapter.source, source_record_id),
        source=adapter.source,
        source_record_id=source_record_id,
        event_type=event_type,
        experience_id=experience_id,
        entity_type=ENTITY_TYPE_BY_EVENT.get(event_type, "desconocido"),
        entity_id=entity_id,
        occurred_at=occurred_at,
        received_at=received_at,
        payload=payload,
        trace=Trace(adapter=adapter.name, adapter_version=adapter.version, raw_hash=raw_hash(raw)),
    )


def resolve_student(resolver: IdentityResolver, source: str, source_id: Any) -> str:
    student_id = resolver(source, str(source_id))
    if student_id is None:
        raise AdapterError(f"el identificador '{source_id}' de la fuente '{source}' no tiene correspondencia")
    return student_id
