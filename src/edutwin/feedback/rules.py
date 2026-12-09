"""Reglas de retroalimentación.

La retroalimentación se separa de la estimación: el modelo calcula una
probabilidad y aquí se decide qué comunicar, a quién y con qué explicación.
Las alertas son recomendaciones de revisión; la decisión siempre es humana.

Decisión de diseño: al estudiante no se le muestra su probabilidad de riesgo.
Recibe retroalimentación basada en hechos observables (entregas, notas,
plazos), para evitar etiquetarlo con una estimación sintética.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..experience import TARGET_ACTIVITY, Experience
from ..twin.core import LATE, NO_RECORD, ON_TIME, PENDING


@dataclass
class FeedbackItem:
    audience: str  # docente | estudiante
    student_id: str | None
    severity: str  # alta | media | info
    title: str
    message: str
    rationale: str


def _num(value: float) -> str:
    return f"{round(float(value), 2):g}".replace(".", ",")


def _pct(value: float) -> str:
    return f"{value * 100:.0f} %"


def teacher_feedback(
    experience: Experience,
    predictions: list[dict[str, Any]],
    student_rows: list[dict[str, Any]],
    resources: list[dict[str, Any]],
    sim_now: datetime,
) -> list[FeedbackItem]:
    items: list[FeedbackItem] = []
    names = {s.student_id: s.name for s in experience.students}

    for p in sorted(predictions, key=lambda x: x["probability"], reverse=True):
        if p["level"] == "bajo":
            continue
        top = [f for f in p["factors"] if f["contribucion"] > 0][:2]
        reasons = "; ".join(
            f"{f['descripcion'].lower()} = {_num(f['valor'])} (promedio {_num(f.get('referencia', 0))})" for f in top
        ) or "combinación de variables"
        items.append(
            FeedbackItem(
                audience="docente",
                student_id=p["student_id"],
                severity="alta" if p["level"] == "alto" else "media",
                title=f"Revisión sugerida · {names.get(p['student_id'], p['student_id'])} ({p['student_id']})",
                message=(
                    f"Probabilidad estimada de no entregar a tiempo {TARGET_ACTIVITY}: {_pct(p['probability'])} "
                    f"(nivel {p['level']}). Considere verificar el caso y, si lo juzga pertinente, "
                    "registrar una intervención de acompañamiento."
                ),
                rationale=f"Factores que más aumentan la estimación: {reasons}.",
            )
        )

    previous = [a.activity_id for a in experience.activities if a.activity_id != TARGET_ACTIVITY and a.due_at <= sim_now]
    for row in student_rows:
        missing = [aid for aid in previous if row[f"{aid}_estado"] == NO_RECORD]
        if len(missing) >= 2:
            items.append(
                FeedbackItem(
                    audience="docente",
                    student_id=row["student_id"],
                    severity="media",
                    title=f"Entregas sin registrar · {row['nombre']} ({row['student_id']})",
                    message=f"No hay entregas registradas para {', '.join(missing)}.",
                    rationale="Regla: dos o más actividades vencidas sin ningún evento de entrega recibido.",
                )
            )

    lab_open = [a.activity_id for a in experience.activities if a.requires_lab and a.due_at > sim_now]
    for r in resources:
        if r["estado"] == "maintenance" and lab_open:
            items.append(
                FeedbackItem(
                    audience="docente",
                    student_id=None,
                    severity="info",
                    title=f"{r['resource_id']} en mantenimiento",
                    message=f"El recurso no está disponible y hay actividades con laboratorio abiertas ({', '.join(lab_open)}).",
                    rationale="Regla: recurso en mantenimiento mientras existe una actividad abierta que requiere laboratorio.",
                )
            )
    return items


def student_feedback(experience: Experience, detail: dict[str, Any], sim_now: datetime) -> list[FeedbackItem]:
    sid = detail["student_id"]
    items: list[FeedbackItem] = []
    for a in detail["actividades"]:
        estado = a["estado"]
        if estado == PENDING:
            days = (a["fecha_limite"] - sim_now).total_seconds() / 86400
            items.append(
                FeedbackItem(
                    "estudiante", sid, "media" if days <= 7 else "info",
                    f"{a['activity_id']} pendiente",
                    f"La entrega de «{a['actividad']}» vence en {max(0, days):.0f} día(s).",
                    "Regla: actividad con plazo abierto sin entrega registrada.",
                )
            )
        elif estado == NO_RECORD:
            items.append(
                FeedbackItem(
                    "estudiante", sid, "media",
                    f"{a['activity_id']} sin entrega registrada",
                    "No se recibió ninguna entrega para esta actividad. Si la entregaste por otro medio, consulta con el docente.",
                    "Regla: actividad vencida sin evento de entrega.",
                )
            )
        elif estado == LATE:
            items.append(
                FeedbackItem(
                    "estudiante", sid, "info",
                    f"{a['activity_id']} entregada después del plazo",
                    "Planificar con anticipación las próximas entregas puede ayudarte a evitar retrasos.",
                    "Regla: entrega registrada después de la fecha límite.",
                )
            )
    on_time = sum(1 for a in detail["actividades"] if a["estado"] == ON_TIME)
    if on_time and not items:
        items.append(
            FeedbackItem("estudiante", sid, "info", "Vas al día", "Todas tus entregas registradas llegaron a tiempo.", "Regla: sin pendientes ni retrasos.")
        )
    if detail["consultas"] + detail["participaciones"] < 5:
        items.append(
            FeedbackItem(
                "estudiante", sid, "info",
                "Poca actividad en la plataforma",
                "Revisar el material del curso y participar en los foros puede ayudarte a preparar las actividades.",
                "Regla: menos de 5 interacciones registradas en el LMS.",
            )
        )
    return items
