"""Canal de ingesta: fuente → adaptador → contrato → validación semántica → núcleo.

Cada etapa puede rechazar un registro. Los rechazos se guardan con su etapa y
su motivo para que la trazabilidad incluya también lo que no entró al gemelo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from .adapters import AdapterError, SourceAdapter
from .clock import BOGOTA, real_now, to_iso
from .contracts import NormalizedEvent, describe_validation_error
from .experience import Experience
from .storage import Database, dumps
from .twin.core import Change, TwinCore
from .validation import validate_semantics

STAGE_ROUTING = "enrutamiento"
STAGE_ADAPTER = "adaptador"
STAGE_CONTRACT = "contrato"
STAGE_SEMANTIC = "semántica"


@dataclass
class IngestResult:
    source: str
    status: str  # applied | no_change | duplicate | rejected
    event: NormalizedEvent | None = None
    stage: str | None = None
    reason: str | None = None
    version: int | None = None
    changes: list[Change] = field(default_factory=list)
    note: str | None = None

    @property
    def accepted(self) -> bool:
        return self.status != "rejected"


class IngestionPipeline:
    def __init__(self, db: Database, experience: Experience, core: TwinCore, adapters: dict[str, SourceAdapter]) -> None:
        self.db = db
        self.exp = experience
        self.core = core
        self.adapters = adapters

    def _reject(self, source: str, raw: Any, stage: str, reason: str, received_at: datetime) -> IngestResult:
        self.db.execute(
            "INSERT INTO rejected_events (source, stage, reason, raw, received_at, ingested_at) VALUES (?, ?, ?, ?, ?, ?)",
            (source, stage, reason, dumps(raw), to_iso(received_at.astimezone(BOGOTA)), to_iso(real_now())),
        )
        return IngestResult(source, "rejected", stage=stage, reason=reason)

    def normalize(self, source: str, raw: Any, received_at: datetime) -> NormalizedEvent:
        """Solo traduce y valida; no toca el estado (útil para medir tiempos y mostrar el resultado)."""
        adapter = self.adapters.get(source)
        if adapter is None:
            raise AdapterError(f"no hay un adaptador registrado para la fuente '{source}'")
        return adapter.to_event(raw, received_at)

    def ingest(self, source: str, raw: Any, received_at: datetime) -> IngestResult:
        if source not in self.adapters:
            return self._reject(source, raw, STAGE_ROUTING, f"no hay un adaptador para la fuente '{source}'", received_at)
        try:
            event = self.adapters[source].to_event(raw, received_at)
        except AdapterError as exc:
            return self._reject(source, raw, STAGE_ADAPTER, str(exc), received_at)
        except ValidationError as exc:
            return self._reject(source, raw, STAGE_CONTRACT, describe_validation_error(exc), received_at)

        errors = validate_semantics(event, self.exp)
        if errors:
            return self._reject(source, raw, STAGE_SEMANTIC, "; ".join(errors), received_at)

        result = self.core.apply(event, raw=raw)
        return IngestResult(
            source,
            result.status,
            event=event,
            version=result.version,
            changes=result.changes,
            note=result.note,
        )
