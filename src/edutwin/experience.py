"""Definición de la experiencia educativa representada (entidad de interés).

La experiencia es la estructura base que el gemelo necesita para interpretar
los eventos: estudiantes inscritos, actividades con su fecha límite, recursos
de laboratorio y la tabla de correspondencia de identificadores.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

TARGET_ACTIVITY = "A04"  # actividad sobre la que se estima el riesgo


@dataclass(frozen=True)
class Student:
    student_id: str  # identificador canónico (E001…)
    name: str
    lms_user: str  # identificador en el LMS simulado
    academic_code: str  # identificador en el sistema académico simulado


@dataclass(frozen=True)
class Activity:
    activity_id: str
    name: str
    due_at: datetime
    weight: float
    requires_lab: bool


@dataclass(frozen=True)
class LabResource:
    resource_id: str
    name: str


@dataclass
class Experience:
    experience_id: str
    course_code: str
    course_name: str
    period: str
    teacher_name: str
    students: tuple[Student, ...]
    activities: tuple[Activity, ...]
    resources: tuple[LabResource, ...]
    start_at: datetime
    _students: dict[str, Student] = field(init=False, repr=False)
    _activities: dict[str, Activity] = field(init=False, repr=False)
    _resources: dict[str, LabResource] = field(init=False, repr=False)
    _identities: dict[tuple[str, str], str] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._students = {s.student_id: s for s in self.students}
        self._activities = {a.activity_id: a for a in self.activities}
        self._resources = {r.resource_id: r for r in self.resources}
        identities: dict[tuple[str, str], str] = {}
        for s in self.students:
            identities[("lms", s.lms_user)] = s.student_id
            identities[("academic", s.academic_code)] = s.student_id
        self._identities = identities

    # --- consultas -------------------------------------------------------
    def student(self, student_id: str) -> Student | None:
        return self._students.get(student_id)

    def activity(self, activity_id: str) -> Activity | None:
        return self._activities.get(activity_id)

    def resource(self, resource_id: str) -> LabResource | None:
        return self._resources.get(resource_id)

    def resolve_identity(self, source: str, source_id: str) -> str | None:
        """Traduce el identificador propio de una fuente al identificador canónico."""
        return self._identities.get((source, source_id))

    def identity_rows(self) -> list[dict[str, str]]:
        return [
            {"canonico": s.student_id, "lms": s.lms_user, "academico": s.academic_code}
            for s in self.students
        ]
