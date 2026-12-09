"""Adaptador del sistema académico simulado.

Formato de entrada (ejemplo)::

    {"registro": "ACA-000045", "codigo_estudiante": "UTS-26-005",
     "asignatura": "PROG1", "tipo": "CALIFICACION", "actividad": "A02",
     "valor": "4,2", "fecha": "2026-09-20 10:00:00"}

Usa coma decimal y fechas locales sin zona horaria, a propósito, para que su
formato sea distinto al del LMS y al del IoT.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ..clock import BOGOTA
from ..contracts import NormalizedEvent
from .base import AdapterError, IdentityResolver, build_event, require, resolve_student


class AcademicRecordAdapter:
    source = "academic"
    name = "academic-records"
    version = "1.0"

    def __init__(self, experience_id: str, course_code: str, resolver: IdentityResolver) -> None:
        self.experience_id = experience_id
        self.course_code = course_code
        self.resolver = resolver

    def to_event(self, raw: Mapping[str, Any], received_at: datetime) -> NormalizedEvent:
        require(raw, "registro", "codigo_estudiante", "asignatura", "tipo", "fecha")
        try:
            occurred_at = datetime.strptime(str(raw["fecha"]), "%Y-%m-%d %H:%M:%S").replace(tzinfo=BOGOTA)
        except ValueError:
            raise AdapterError("fecha debe tener el formato AAAA-MM-DD HH:MM:SS") from None
        student_id = resolve_student(self.resolver, "academic", raw["codigo_estudiante"])
        kind = str(raw["tipo"]).upper()

        if kind == "INSCRIPCION":
            event_type = "academic.enrollment"
            payload = {"student_id": student_id, "course_code": str(raw["asignatura"])}
            entity_id = student_id
        elif kind == "CALIFICACION":
            require(raw, "actividad", "valor")
            try:
                grade = float(str(raw["valor"]).replace(",", "."))
            except ValueError:
                raise AdapterError(f"valor de calificación no numérico: {raw['valor']!r}") from None
            if raw["asignatura"] != self.course_code:
                raise AdapterError(f"asignatura '{raw['asignatura']}' no reconocida")
            event_type = "academic.grade"
            activity_id = str(raw["actividad"])
            payload = {"student_id": student_id, "activity_id": activity_id, "grade": grade}
            entity_id = f"{student_id}:{activity_id}"
        else:
            raise AdapterError(f"tipo de registro académico no soportado: {raw['tipo']}")

        return build_event(
            adapter=self,
            raw=raw,
            source_record_id=str(raw["registro"]),
            event_type=event_type,
            experience_id=self.experience_id,
            entity_id=entity_id,
            occurred_at=occurred_at,
            received_at=received_at,
            payload=payload,
        )
