"""Validación semántica de eventos normalizados.

La validación estructural la hace el contrato (Pydantic). Aquí se comprueban
las reglas que dependen de la experiencia educativa: que el estudiante, la
actividad o el recurso existan y que el evento pertenezca a esta experiencia.
"""

from __future__ import annotations

from .contracts import NormalizedEvent
from .experience import Experience


def validate_semantics(event: NormalizedEvent, experience: Experience) -> list[str]:
    errors: list[str] = []
    if event.experience_id != experience.experience_id:
        errors.append(
            f"el evento pertenece a la experiencia '{event.experience_id}', no a '{experience.experience_id}'"
        )

    payload = event.payload
    student_id = payload.get("student_id")
    if student_id is not None and experience.student(student_id) is None:
        errors.append(f"el estudiante '{student_id}' no existe en la experiencia")

    activity_id = payload.get("activity_id")
    if activity_id is not None and experience.activity(activity_id) is None:
        errors.append(f"la actividad '{activity_id}' no existe en la experiencia")

    resource_id = payload.get("resource_id")
    if resource_id is not None and experience.resource(resource_id) is None:
        errors.append(f"el recurso '{resource_id}' no existe en el laboratorio")

    if event.event_type == "academic.enrollment" and payload.get("course_code") != experience.course_code:
        errors.append("la inscripción corresponde a otra asignatura")

    if event.occurred_at < experience.start_at.replace(month=1, day=1):
        errors.append("la fecha del evento es anterior al periodo académico")
    return errors
