"""Adaptador de los recursos IoT simulados del laboratorio.

Formato de entrada (ejemplo)::

    {"msg_id": "iot-000010", "device": "LAB-03", "course": "PROG1",
     "state": "busy", "ts": "2026-09-08T19:05:00Z", "ctx": {"activity": "A02"}}

Los eventos IoT se vinculan con un recurso y, si aplica, con una actividad.
Nunca se vinculan con un estudiante.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ..contracts import NormalizedEvent
from .base import AdapterError, build_event, require

_STATES = {"free": "available", "busy": "occupied", "maint": "maintenance"}


class LabIotAdapter:
    source = "iot"
    name = "lab-iot"
    version = "1.0"

    def __init__(self, experience_id: str, course_code: str) -> None:
        self.experience_id = experience_id
        self.course_code = course_code

    def to_event(self, raw: Mapping[str, Any], received_at: datetime) -> NormalizedEvent:
        require(raw, "msg_id", "device", "state", "ts")
        status = _STATES.get(str(raw["state"]))
        if status is None:
            raise AdapterError(f"estado de dispositivo desconocido: {raw['state']!r}")
        if raw.get("course") not in (None, self.course_code):
            raise AdapterError(f"el dispositivo reporta otro curso: {raw.get('course')}")
        text = str(raw["ts"]).replace("Z", "+00:00")
        try:
            occurred_at = datetime.fromisoformat(text)
        except ValueError:
            raise AdapterError("ts no está en formato ISO 8601") from None
        if occurred_at.tzinfo is None:
            raise AdapterError("ts debe incluir zona horaria")
        ctx = raw.get("ctx") or {}
        resource_id = str(raw["device"])
        payload = {"resource_id": resource_id, "status": status, "activity_id": ctx.get("activity")}

        return build_event(
            adapter=self,
            raw=raw,
            source_record_id=str(raw["msg_id"]),
            event_type="iot.resource_status",
            experience_id=self.experience_id,
            entity_id=resource_id,
            occurred_at=occurred_at,
            received_at=received_at,
            payload=payload,
        )
