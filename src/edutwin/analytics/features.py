"""Variables del modelo predictivo, calculadas solo a partir del estado del gemelo.

Condición estimada: que el estudiante **no entregue a tiempo la actividad A04**.
Horizonte: la estimación se hace con la información disponible hasta la fecha
actual de la simulación, antes del vencimiento de A04. Ninguna variable usa
información de A04 posterior a ese momento (evita fuga de información).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..clock import from_iso
from ..experience import TARGET_ACTIVITY
from ..twin.core import ON_TIME, TwinCore

FEATURES = ["actividades_no_a_tiempo", "promedio_notas", "interacciones_lms", "dias_sin_actividad"]

FEATURE_LABELS = {
    "actividades_no_a_tiempo": "Actividades previas sin entrega a tiempo",
    "promedio_notas": "Promedio de calificaciones registradas",
    "interacciones_lms": "Interacciones registradas en el LMS",
    "dias_sin_actividad": "Días desde la última actividad registrada",
}

MAX_INACTIVE_DAYS = 60.0


def extract_features(core: TwinCore, as_of: datetime) -> list[dict[str, Any]]:
    previous = [a.activity_id for a in core.exp.activities if a.activity_id != TARGET_ACTIVITY and a.due_at <= as_of]
    rows = []
    for row in core.student_rows():
        not_on_time = sum(1 for aid in previous if row[f"{aid}_estado"] != ON_TIME)
        grades = [row[f"{aid}_nota"] for aid in previous if row[f"{aid}_nota"] is not None]
        if row["ultima_actividad"]:
            days = (as_of - from_iso(row["ultima_actividad"])).total_seconds() / 86400
            days = min(MAX_INACTIVE_DAYS, max(0.0, days))
        else:
            days = MAX_INACTIVE_DAYS
        rows.append(
            {
                "student_id": row["student_id"],
                "actividades_no_a_tiempo": float(not_on_time),
                "promedio_notas": round(sum(grades) / len(grades), 3) if grades else 0.0,
                "interacciones_lms": float(row["consultas"] + row["participaciones"]),
                "dias_sin_actividad": round(days, 2),
            }
        )
    return rows
