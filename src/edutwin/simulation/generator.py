"""Generadores de las tres fuentes sintéticas: LMS, sistema académico e IoT.

Cada fuente produce registros en su propio formato. La misma semilla genera
siempre el mismo curso, así los escenarios son reproducibles.

Nota sobre el compromiso simulado: cada estudiante ficticio tiene un nivel de
compromiso latente que solo conoce el simulador. Sirve para generar
comportamientos coherentes (quien participa más suele entregar a tiempo). El
gemelo digital nunca lee este valor: solo ve los eventos que llegan.
"""

from __future__ import annotations

import itertools
import random
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from ..adapters.lms_xapi import VERB_COMMENTED, VERB_SUBMIT, VERB_VIEWED
from ..clock import bogota
from ..experience import TARGET_ACTIVITY, Activity, Experience, Student

INITIAL_SIM_NOW = bogota(2026, 11, 16, 8, 0)  # una semana antes de la entrega de A04
CLOSE_SIM_NOW = bogota(2026, 11, 24, 8, 0)  # después de la fecha límite de A04

SCENARIOS: dict[str, str] = {
    "actividad_normal": "Actividad normal: el estudiante consulta material, participa y entrega",
    "entrega_tardia": "Entrega tardía: la entrega llega después de la fecha límite",
    "actividad_sin_entregar": "Actividad sin entregar: hay consultas de material pero ninguna entrega",
    "calificacion_registrada": "Calificación registrada en el sistema académico",
    "recurso_ocupado": "Recurso ocupado: un computador del laboratorio pasa a ocupado",
}

INVALID_KINDS: dict[str, str] = {
    "campo_faltante": "Registro LMS sin el identificador del usuario",
    "estudiante_inexistente": "Usuario LMS que no existe en la experiencia",
    "calificacion_fuera_de_rango": "Calificación 7,5 (la escala es de 0 a 5)",
    "fecha_futura": "Entrega con fecha posterior al momento de recepción",
    "tipo_desconocido": "Acción LMS no reconocida (quiz.attempted)",
    "actividad_inexistente": "Entrega de una actividad que no existe (A99)",
    "duplicado": "El mismo registro LMS enviado dos veces",
}


class ScenarioError(ValueError):
    """El escenario no puede generarse en el estado actual de la simulación."""


@dataclass
class RawRecord:
    source: str
    raw: dict[str, Any]
    occurred_at: datetime
    description: str = field(default="")


class CourseSimulator:
    def __init__(self, experience: Experience, seed: int, lms_format: str = "moodle") -> None:
        self.exp = experience
        self.seed = seed
        self.lms_format = lms_format
        rng = random.Random(f"engagement-{seed}")
        self.engagement: dict[str, float] = {
            s.student_id: round(rng.uniform(0.10, 0.95), 3) for s in experience.students
        }
        self._phase = "ini"
        self._seq = itertools.count(1)

    # ------------------------------------------------------------------
    # Identificadores de registro
    # ------------------------------------------------------------------
    def _start_phase(self, phase: str) -> None:
        """Cada fase tiene su propio contador: los ids no chocan entre fases."""
        self._phase = phase
        self._seq = itertools.count(1)

    def _rid(self, prefix: str) -> str:
        return f"{prefix}-{self.seed}-{self._phase}-{next(self._seq):06d}"

    @staticmethod
    def _live_rid(prefix: str) -> str:
        return f"{prefix}-live-{uuid.uuid4().hex[:12]}"

    # ------------------------------------------------------------------
    # Formatos propios de cada fuente
    # ------------------------------------------------------------------
    def lms_raw(
        self, kind: str, student: Student, obj: str, at: datetime, record_id: str, activity: str | None = None
    ) -> dict[str, Any]:
        at = at.replace(microsecond=0)
        if self.lms_format == "xapi":
            verb = {"view": VERB_VIEWED, "post": VERB_COMMENTED, "submit": VERB_SUBMIT}[kind]
            obj_type = {"view": "resource", "post": "forum", "submit": "assignment"}[kind]
            return {
                "id": record_id.replace("lms-", "stmt-", 1),
                "actor": {"account": {"name": student.lms_user, "homePage": "https://lms.simulado.local"}},
                "verb": {"id": verb},
                "object": {"id": f"urn:edutwin:{self.exp.course_code}:{obj}", "definition": {"type": obj_type}},
                "context": {"extensions": {"activity": activity}},
                "timestamp": at.isoformat(),
            }
        component, action = {"view": ("resource", "viewed"), "post": ("forum", "posted"), "submit": ("assign", "submitted")}[kind]
        return {
            "log_id": record_id,
            "userid": student.lms_user,
            "courseid": self.exp.course_code,
            "component": component,
            "action": action,
            "objectid": obj,
            "timecreated": int(at.timestamp()),
            "other": {"activity": activity} if kind == "post" else {},
        }

    def academic_raw(
        self, kind: str, student: Student, at: datetime, record_id: str, activity: str | None = None, grade: float | None = None
    ) -> dict[str, Any]:
        raw: dict[str, Any] = {
            "registro": record_id,
            "codigo_estudiante": student.academic_code,
            "asignatura": self.exp.course_code,
            "tipo": kind,
            "fecha": at.strftime("%Y-%m-%d %H:%M:%S"),
        }
        if kind == "CALIFICACION":
            raw["actividad"] = activity
            raw["valor"] = f"{grade:.1f}".replace(".", ",")
        return raw

    def iot_raw(self, resource_id: str, status: str, at: datetime, record_id: str, activity: str | None = None) -> dict[str, Any]:
        state = {"available": "free", "occupied": "busy", "maintenance": "maint"}[status]
        raw: dict[str, Any] = {
            "msg_id": record_id,
            "device": resource_id,
            "course": self.exp.course_code,
            "state": state,
            "ts": at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if activity:
            raw["ctx"] = {"activity": activity}
        return raw

    # ------------------------------------------------------------------
    # Línea de tiempo del curso
    # ------------------------------------------------------------------
    def _window(self, activity: Activity) -> tuple[datetime, datetime]:
        previous = [a.due_at for a in self.exp.activities if a.due_at < activity.due_at]
        start = max(previous) if previous else self.exp.start_at
        return start, activity.due_at

    @staticmethod
    def _random_between(rng: random.Random, start: datetime, end: datetime) -> datetime:
        seconds = max(1, int((end - start).total_seconds()))
        return (start + timedelta(seconds=rng.randint(0, seconds))).replace(microsecond=0)

    def _views(self, rng: random.Random, student: Student, activity: Activity, start: datetime, end: datetime, base: float, slope: float) -> list[RawRecord]:
        e = self.engagement[student.student_id]
        count = max(0, round(rng.gauss(base + slope * e, 1.3)))
        out = []
        for _ in range(count):
            at = self._random_between(rng, start, end)
            ref = f"MAT-{activity.activity_id}-{rng.randint(1, 4):02d}"
            out.append(RawRecord("lms", self.lms_raw("view", student, ref, at, self._rid("lms")), at))
        return out

    def _lab_sessions(self, activity: Activity) -> list[tuple[datetime, datetime, list[str], str | None]]:
        """Sesiones prácticas de una actividad con laboratorio (deterministas)."""
        if not activity.requires_lab:
            return []
        rng = random.Random(f"lab-{self.seed}-{activity.activity_id}")
        sessions = []
        for days_before, hour in ((7, 14), (3, 9)):
            start = (activity.due_at - timedelta(days=days_before)).replace(hour=hour, minute=0)
            ids = [r.resource_id for r in self.exp.resources]
            busy = rng.sample(ids, rng.randint(2, len(ids)))
            maintenance = rng.choice(ids) if rng.random() < 0.25 else None
            sessions.append((start, start + timedelta(hours=2), busy, maintenance))
        return sessions

    def _lab_records(self, start: datetime, end: datetime) -> list[RawRecord]:
        records = []
        for activity in self.exp.activities:
            for s_start, s_end, busy, maintenance in self._lab_sessions(activity):
                for offset, resource_id in enumerate(busy):
                    t_on = s_start + timedelta(minutes=offset)
                    t_off = s_end + timedelta(minutes=offset)
                    if start < t_on <= end:
                        records.append(RawRecord("iot", self.iot_raw(resource_id, "occupied", t_on, self._rid("iot"), activity.activity_id), t_on))
                    if start < t_off <= end:
                        records.append(RawRecord("iot", self.iot_raw(resource_id, "available", t_off, self._rid("iot"), activity.activity_id), t_off))
                if maintenance:
                    t_m = s_end + timedelta(minutes=30)
                    t_ok = s_end + timedelta(hours=20)
                    if start < t_m <= end:
                        records.append(RawRecord("iot", self.iot_raw(maintenance, "maintenance", t_m, self._rid("iot")), t_m))
                    if start < t_ok <= end:
                        records.append(RawRecord("iot", self.iot_raw(maintenance, "available", t_ok, self._rid("iot")), t_ok))
        return records

    def initial_records(self, until: datetime = INITIAL_SIM_NOW) -> list[RawRecord]:
        """Todo lo ocurrido en el curso hasta ``until`` (A01–A03 completas, A04 abierta)."""
        self._start_phase("ini")
        rng = random.Random(f"timeline-{self.seed}")
        records: list[RawRecord] = []
        start = self.exp.start_at

        for r in self.exp.resources:
            at = start + timedelta(minutes=1)
            records.append(RawRecord("iot", self.iot_raw(r.resource_id, "available", at, self._rid("iot")), at))

        for i, student in enumerate(self.exp.students):
            e = self.engagement[student.student_id]
            at = start + timedelta(hours=1, minutes=i)
            records.append(RawRecord("academic", self.academic_raw("INSCRIPCION", student, at, self._rid("aca")), at))

            for activity in self.exp.activities:
                w_start, w_end = self._window(activity)
                if activity.activity_id == TARGET_ACTIVITY:
                    # Preparación de A04 hasta el momento actual de la simulación.
                    records += self._views(rng, student, activity, w_start, min(w_end, until), 0.5, 3.5)
                    continue
                if activity.due_at > until:
                    continue
                records += self._views(rng, student, activity, w_start, w_end, 2.5, 4.0)
                for _ in range(max(0, round(rng.gauss(0.2 + 2.5 * e, 0.8)))):
                    t = self._random_between(rng, w_start, w_end)
                    raw = self.lms_raw("post", student, f"FORO-{activity.activity_id}", t, self._rid("lms"), activity.activity_id)
                    records.append(RawRecord("lms", raw, t))

                submitted = rng.random() < 0.45 + 0.52 * e
                late = submitted and rng.random() < 0.55 * (1 - e)
                if submitted:
                    if late:
                        t = activity.due_at + timedelta(hours=rng.uniform(2, 72))
                    else:
                        t = activity.due_at - timedelta(hours=rng.uniform(1, 96))
                    t = t.replace(microsecond=0)
                    raw = self.lms_raw("submit", student, activity.activity_id, t, self._rid("lms"))
                    records.append(RawRecord("lms", raw, t))

                graded_at = (activity.due_at + timedelta(days=6)).replace(hour=10, minute=0)
                if graded_at <= until:
                    if submitted:
                        grade = rng.gauss(1.6 + 3.2 * e, 0.45) - (0.5 if late else 0.0)
                        grade = round(min(5.0, max(0.0, grade)), 1)
                    else:
                        grade = 0.0  # el sistema académico registra 0,0 por no entrega
                    raw = self.academic_raw("CALIFICACION", student, graded_at, self._rid("aca"), activity.activity_id, grade)
                    records.append(RawRecord("academic", raw, graded_at))

        records += self._lab_records(start, until)
        records.sort(key=lambda r: r.occurred_at)
        return records

    def _history(self, until: datetime) -> dict[str, dict[str, Any]]:
        """Resume, por estudiante, lo ocurrido hasta ``until`` (recalculado de forma determinista)."""
        users = {s.lms_user: s.student_id for s in self.exp.students}
        history: dict[str, dict[str, Any]] = {s.student_id: {"on_time": 0, "last": None} for s in self.exp.students}
        fmt = self.lms_format
        self.lms_format = "moodle"  # formato conocido para leer los registros
        try:
            records = self.initial_records(until)
        finally:
            self.lms_format = fmt
        for rec in records:
            if rec.source != "lms":
                continue
            sid = users[rec.raw["userid"]]
            h = history[sid]
            h["last"] = rec.occurred_at if h["last"] is None else max(h["last"], rec.occurred_at)
            if rec.raw["action"] == "submitted":
                activity = self.exp.activity(rec.raw["objectid"])
                if activity and rec.occurred_at <= activity.due_at:
                    h["on_time"] += 1
        return history

    def a04_outcome(
        self,
        interventions: Mapping[str, datetime] | None = None,
        start: datetime = INITIAL_SIM_NOW,
        until: datetime = CLOSE_SIM_NOW,
    ) -> list[RawRecord]:
        """Lo que ocurre entre ``start`` y ``until``: preparación y entrega de A04.

        ``interventions`` asocia estudiantes con la fecha en que el docente
        registró una intervención. La intervención aumenta la probabilidad de
        entregar a tiempo y genera consultas adicionales de material: ese es el
        efecto observable que cierra el ciclo de retroalimentación supervisada.
        """
        history = self._history(start)
        self._start_phase("a04")
        interventions = interventions or {}
        activity = self.exp.activity(TARGET_ACTIVITY)
        assert activity is not None
        records: list[RawRecord] = []

        for student in self.exp.students:
            sid = student.student_id
            e = self.engagement[sid]
            # Generadores separados: la intervención no altera los demás sorteos.
            rng_outcome = random.Random(f"a04-{self.seed}-{sid}")
            rng_views = random.Random(f"a04-views-{self.seed}-{sid}")
            u = rng_outcome.random()
            records += self._views(rng_views, student, activity, start, activity.due_at, 0.5, 3.0)

            # Hábitos observables: entregas previas a tiempo y actividad reciente.
            habit = history[sid]
            p_on_time = 0.10 + 0.40 * e + 0.13 * habit["on_time"]
            if habit["last"] is None or (start - habit["last"]).days > 14:
                p_on_time -= 0.15
            p_on_time = min(0.95, max(0.03, p_on_time))
            if sid in interventions:
                p_on_time = min(0.97, p_on_time + 0.30)
                after = max(start, interventions[sid]) + timedelta(hours=12)
                for k in range(3):
                    t = min(after + timedelta(hours=10 * k), activity.due_at - timedelta(hours=1))
                    raw = self.lms_raw("view", student, f"MAT-{TARGET_ACTIVITY}-0{k + 1}", t, self._rid("lms"))
                    records.append(RawRecord("lms", raw, t))

            if u < p_on_time:
                t = activity.due_at - timedelta(hours=rng_outcome.uniform(2, 90))
            elif u < p_on_time + (1 - p_on_time) * 0.5:
                t = activity.due_at + timedelta(hours=rng_outcome.uniform(1, 7.5))
            else:
                t = None
            if t is not None and start < t <= until:
                t = t.replace(microsecond=0)
                records.append(RawRecord("lms", self.lms_raw("submit", student, TARGET_ACTIVITY, t, self._rid("lms")), t))

        records += self._lab_records(start, until)
        records.sort(key=lambda r: r.occurred_at)
        return records

    # ------------------------------------------------------------------
    # Escenarios interactivos para la demostración
    # ------------------------------------------------------------------
    def _student(self, student_id: str) -> Student:
        s = self.exp.student(student_id)
        if s is None:
            raise ScenarioError(f"estudiante desconocido: {student_id}")
        return s

    def _activity(self, activity_id: str) -> Activity:
        a = self.exp.activity(activity_id)
        if a is None:
            raise ScenarioError(f"actividad desconocida: {activity_id}")
        return a

    def scenario(self, name: str, student_id: str, activity_id: str, sim_now: datetime) -> list[RawRecord]:
        student = self._student(student_id)
        activity = self._activity(activity_id)
        rng = random.Random()
        aid = activity.activity_id

        if name == "actividad_normal":
            # Si el plazo ya venció, la entrega se fecha antes del vencimiento:
            # representa un registro que llega con retraso (fuera de orden).
            t_sub = sim_now - timedelta(minutes=10) if activity.due_at > sim_now else activity.due_at - timedelta(hours=2)
            t_view = t_sub - timedelta(hours=2)
            t_post = t_sub - timedelta(hours=1)
            return [
                RawRecord("lms", self.lms_raw("view", student, f"MAT-{aid}-01", t_view, self._live_rid("lms")), t_view, "Consulta de material"),
                RawRecord("lms", self.lms_raw("post", student, f"FORO-{aid}", t_post, self._live_rid("lms"), aid), t_post, "Participación en el foro"),
                RawRecord("lms", self.lms_raw("submit", student, aid, t_sub, self._live_rid("lms")), t_sub, "Entrega de la actividad"),
            ]
        if name == "entrega_tardia":
            t = activity.due_at + timedelta(hours=3)
            if t > sim_now:
                raise ScenarioError("la actividad todavía no ha vencido; no puede haber entrega tardía")
            return [RawRecord("lms", self.lms_raw("submit", student, aid, t, self._live_rid("lms")), t, "Entrega tardía")]
        if name == "actividad_sin_entregar":
            out = []
            for k in (3, 1):
                t = sim_now - timedelta(hours=k)
                out.append(RawRecord("lms", self.lms_raw("view", student, f"MAT-{aid}-0{k}", t, self._live_rid("lms")), t, "Consulta de material sin entrega"))
            return out
        if name == "calificacion_registrada":
            t = sim_now - timedelta(minutes=5)
            grade = round(rng.uniform(2.8, 4.9), 1)
            raw = self.academic_raw("CALIFICACION", student, t, self._live_rid("aca"), aid, grade)
            return [RawRecord("academic", raw, t, f"Calificación {grade:.1f}".replace(".", ","))]
        if name == "recurso_ocupado":
            t = sim_now - timedelta(minutes=5)
            resource = rng.choice(self.exp.resources).resource_id
            return [RawRecord("iot", self.iot_raw(resource, "occupied", t, self._live_rid("iot"), aid), t, f"{resource} pasa a ocupado")]
        raise ScenarioError(f"escenario desconocido: {name}")

    def invalid(self, kind: str, student_id: str, sim_now: datetime) -> list[RawRecord]:
        student = self._student(student_id)
        t = sim_now - timedelta(minutes=5)
        desc = INVALID_KINDS.get(kind, kind)

        if kind == "campo_faltante":
            raw = self.lms_raw("view", student, "MAT-A01-01", t, self._live_rid("lms"))
            raw.pop("actor" if self.lms_format == "xapi" else "userid")
            return [RawRecord("lms", raw, t, desc)]
        if kind == "estudiante_inexistente":
            ghost = Student("E999", "Inexistente", "user_9999", "UTS-26-999")
            return [RawRecord("lms", self.lms_raw("view", ghost, "MAT-A01-01", t, self._live_rid("lms")), t, desc)]
        if kind == "calificacion_fuera_de_rango":
            raw = self.academic_raw("CALIFICACION", student, t, self._live_rid("aca"), "A01", 4.0)
            raw["valor"] = "7,5"
            return [RawRecord("academic", raw, t, desc)]
        if kind == "fecha_futura":
            future = sim_now + timedelta(days=3)
            return [RawRecord("lms", self.lms_raw("submit", student, TARGET_ACTIVITY, future, self._live_rid("lms")), future, desc)]
        if kind == "tipo_desconocido":
            raw = self.lms_raw("view", student, "QUIZ-01", t, self._live_rid("lms"))
            if self.lms_format == "xapi":
                raw["verb"] = {"id": "http://adlnet.gov/expapi/verbs/attempted"}
            else:
                raw["component"], raw["action"] = "quiz", "attempted"
            return [RawRecord("lms", raw, t, desc)]
        if kind == "actividad_inexistente":
            return [RawRecord("lms", self.lms_raw("submit", student, "A99", t, self._live_rid("lms")), t, desc)]
        if kind == "duplicado":
            record = RawRecord("lms", self.lms_raw("view", student, "MAT-A01-02", t, self._live_rid("lms")), t, desc)
            return [record, RawRecord(record.source, dict(record.raw), t, desc + " (reenvío)")]
        raise ScenarioError(f"tipo de evento inválido desconocido: {kind}")
