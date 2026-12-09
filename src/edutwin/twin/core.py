"""Núcleo del gemelo digital.

Recibe eventos ya validados y normalizados, aplica reglas explícitas para
actualizar el estado de la experiencia y deja registro de qué evento produjo
cada cambio.

Reglas principales
------------------
* **Idempotencia:** un evento con un ``event_id`` ya registrado no modifica el
  estado (estado ``duplicate``).
* **Versionado:** cada evento que produce cambios incrementa en 1 la versión
  del estado; los cambios quedan en ``state_changes`` con esa versión.
* **Eventos fuera de orden:** para entregas, calificaciones y recursos gana el
  evento con ``occurred_at`` más reciente. Un evento más antiguo que el valor
  vigente se registra en la bitácora, pero no se aplica (``applied = 0``).
  Los contadores de participación son conmutativos y ``last_activity_at`` es
  un máximo, así que el orden de llegada no altera el resultado.
* **Sin inferencias entre fuentes:** una entrega del LMS nunca crea una
  calificación; la calificación solo proviene del sistema académico.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..clock import BOGOTA, from_iso, real_now, to_iso
from ..contracts import NormalizedEvent
from ..experience import Experience
from ..storage import Database, dumps, loads

ON_TIME = "Entregada a tiempo"
LATE = "Entregada tarde"
PENDING = "Pendiente (plazo abierto)"
NO_RECORD = "Sin entrega registrada"
NO_GRADE = "Sin registro"


@dataclass
class Change:
    entity_type: str
    entity_id: str
    field: str
    old: Any
    new: Any


@dataclass
class ApplyResult:
    status: str  # applied | no_change | duplicate
    version: int
    changes: list[Change] = field(default_factory=list)
    note: str | None = None


def _iso(dt: datetime) -> str:
    """Todas las fechas del estado se guardan en hora de Bogotá: así se pueden comparar como texto."""
    return to_iso(dt.astimezone(BOGOTA))


class TwinCore:
    def __init__(self, db: Database, experience: Experience) -> None:
        self.db = db
        self.exp = experience
        self.db.execute(
            "INSERT OR IGNORE INTO state_meta (experience_id, version) VALUES (?, 0)",
            (experience.experience_id,),
        )
        self._handlers = {
            "academic.enrollment": self._apply_enrollment,
            "lms.resource_viewed": self._apply_view,
            "lms.participation": self._apply_post,
            "lms.submission": self._apply_submission,
            "academic.grade": self._apply_grade,
            "iot.resource_status": self._apply_resource,
        }

    # ------------------------------------------------------------------
    # Escritura
    # ------------------------------------------------------------------
    def apply(self, event: NormalizedEvent, raw: Any = None) -> ApplyResult:
        with self.db.transaction() as cur:
            version = self._version(cur)
            if cur.execute("SELECT 1 FROM events WHERE event_id = ?", (event.event_id,)).fetchone():
                return ApplyResult("duplicate", version, note="evento ya procesado; no se aplica de nuevo")

            changes, note = self._handlers[event.event_type](cur, event)
            if changes:
                version += 1
                now = to_iso(real_now())
                cur.executemany(
                    "INSERT INTO state_changes (version, event_id, entity_type, entity_id, field, old_value, new_value, changed_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (version, event.event_id, c.entity_type, c.entity_id, c.field, dumps(c.old), dumps(c.new), now)
                        for c in changes
                    ],
                )
                cur.execute(
                    "UPDATE state_meta SET version = ?, updated_at = ?, last_event_id = ? WHERE experience_id = ?",
                    (version, _iso(event.occurred_at), event.event_id, self.exp.experience_id),
                )
            cur.execute(
                "INSERT INTO events (event_id, source, source_record_id, event_type, entity_type, entity_id, occurred_at,"
                " received_at, ingested_at, payload, trace, raw, applied, state_version, note)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event.event_id,
                    event.source,
                    event.source_record_id,
                    event.event_type,
                    event.entity_type,
                    event.entity_id,
                    _iso(event.occurred_at),
                    _iso(event.received_at),
                    to_iso(real_now()),
                    dumps(event.payload),
                    dumps(event.trace.model_dump()),
                    dumps(raw),
                    1 if changes else 0,
                    version,
                    note,
                ),
            )
        return ApplyResult("applied" if changes else "no_change", version, changes, note)

    @staticmethod
    def _version(cur: sqlite3.Cursor) -> int:
        return int(cur.execute("SELECT version FROM state_meta").fetchone()[0])

    # --- reglas por tipo de evento -----------------------------------------
    def _touch_activity(self, cur: sqlite3.Cursor, student_id: str, occurred: str, event_id: str, views: int = 0, posts: int = 0) -> list[Change]:
        row = cur.execute(
            "SELECT views, posts, last_activity_at FROM participation WHERE student_id = ?", (student_id,)
        ).fetchone()
        old_views, old_posts, old_last = (row[0], row[1], row[2]) if row else (0, 0, None)
        new_last = max(old_last, occurred) if old_last else occurred
        new_views, new_posts = old_views + views, old_posts + posts
        cur.execute(
            "INSERT INTO participation (student_id, views, posts, last_activity_at, last_event_id) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(student_id) DO UPDATE SET views = excluded.views, posts = excluded.posts,"
            " last_activity_at = excluded.last_activity_at, last_event_id = excluded.last_event_id",
            (student_id, new_views, new_posts, new_last, event_id),
        )
        changes = []
        if views:
            changes.append(Change("participation", student_id, "consultas", old_views, new_views))
        if posts:
            changes.append(Change("participation", student_id, "participaciones", old_posts, new_posts))
        if new_last != old_last:
            changes.append(Change("participation", student_id, "ultima_actividad", old_last, new_last))
        return changes

    def _apply_enrollment(self, cur: sqlite3.Cursor, ev: NormalizedEvent) -> tuple[list[Change], str | None]:
        sid = ev.payload["student_id"]
        if cur.execute("SELECT 1 FROM enrollments WHERE student_id = ?", (sid,)).fetchone():
            return [], "la inscripción ya estaba registrada"
        cur.execute(
            "INSERT INTO enrollments (student_id, occurred_at, event_id) VALUES (?, ?, ?)",
            (sid, _iso(ev.occurred_at), ev.event_id),
        )
        return [Change("enrollment", sid, "inscrito", False, True)], None

    def _apply_view(self, cur: sqlite3.Cursor, ev: NormalizedEvent) -> tuple[list[Change], str | None]:
        return self._touch_activity(cur, ev.payload["student_id"], _iso(ev.occurred_at), ev.event_id, views=1), None

    def _apply_post(self, cur: sqlite3.Cursor, ev: NormalizedEvent) -> tuple[list[Change], str | None]:
        return self._touch_activity(cur, ev.payload["student_id"], _iso(ev.occurred_at), ev.event_id, posts=1), None

    def _apply_submission(self, cur: sqlite3.Cursor, ev: NormalizedEvent) -> tuple[list[Change], str | None]:
        p = ev.typed_payload()
        sid, aid = p.student_id, p.activity_id  # type: ignore[attr-defined]
        occurred = _iso(ev.occurred_at)
        row = cur.execute(
            "SELECT submitted_at, on_time, occurred_at FROM submissions WHERE student_id = ? AND activity_id = ?",
            (sid, aid),
        ).fetchone()
        if row and row[2] >= occurred:
            return [], "evento fuera de orden: el estado ya tiene una entrega más reciente"
        activity = self.exp.activity(aid)
        assert activity is not None  # garantizado por la validación semántica
        submitted_at = p.submitted_at  # type: ignore[attr-defined]
        on_time = submitted_at <= activity.due_at
        cur.execute(
            "INSERT INTO submissions (student_id, activity_id, submitted_at, on_time, occurred_at, event_id)"
            " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(student_id, activity_id) DO UPDATE SET"
            " submitted_at = excluded.submitted_at, on_time = excluded.on_time,"
            " occurred_at = excluded.occurred_at, event_id = excluded.event_id",
            (sid, aid, _iso(submitted_at), int(on_time), occurred, ev.event_id),
        )
        old_label = (ON_TIME if row[1] else LATE) if row else None
        changes = [
            Change("submission", f"{sid}:{aid}", "fecha_entrega", row[0] if row else None, _iso(submitted_at)),
            Change("submission", f"{sid}:{aid}", "estado", old_label, ON_TIME if on_time else LATE),
        ]
        changes += self._touch_activity(cur, sid, occurred, ev.event_id)
        return changes, None

    def _apply_grade(self, cur: sqlite3.Cursor, ev: NormalizedEvent) -> tuple[list[Change], str | None]:
        sid, aid, grade = ev.payload["student_id"], ev.payload["activity_id"], float(ev.payload["grade"])
        occurred = _iso(ev.occurred_at)
        row = cur.execute(
            "SELECT grade, occurred_at FROM grades WHERE student_id = ? AND activity_id = ?", (sid, aid)
        ).fetchone()
        if row and row[1] >= occurred:
            return [], "evento fuera de orden: el estado ya tiene una calificación más reciente"
        if row and row[0] == grade:
            return [], "la calificación no cambió"
        cur.execute(
            "INSERT INTO grades (student_id, activity_id, grade, occurred_at, event_id) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(student_id, activity_id) DO UPDATE SET grade = excluded.grade,"
            " occurred_at = excluded.occurred_at, event_id = excluded.event_id",
            (sid, aid, grade, occurred, ev.event_id),
        )
        return [Change("grade", f"{sid}:{aid}", "calificacion", row[0] if row else None, grade)], None

    def _apply_resource(self, cur: sqlite3.Cursor, ev: NormalizedEvent) -> tuple[list[Change], str | None]:
        rid, status, aid = ev.payload["resource_id"], ev.payload["status"], ev.payload.get("activity_id")
        occurred = _iso(ev.occurred_at)
        row = cur.execute("SELECT status, activity_id, occurred_at FROM resources WHERE resource_id = ?", (rid,)).fetchone()
        if row and row[2] >= occurred:
            return [], "evento fuera de orden: el recurso ya tiene un estado más reciente"
        cur.execute(
            "INSERT INTO resources (resource_id, status, activity_id, occurred_at, event_id) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(resource_id) DO UPDATE SET status = excluded.status, activity_id = excluded.activity_id,"
            " occurred_at = excluded.occurred_at, event_id = excluded.event_id",
            (rid, status, aid, occurred, ev.event_id),
        )
        changes = []
        if not row or row[0] != status:
            changes.append(Change("resource", rid, "estado", row[0] if row else None, status))
        if not row or row[1] != aid:
            changes.append(Change("resource", rid, "actividad", row[1] if row else None, aid))
        if not changes:
            return [], "el recurso ya estaba en ese estado"
        return changes, None

    # ------------------------------------------------------------------
    # Lectura del estado
    # ------------------------------------------------------------------
    def version(self) -> int:
        row = self.db.query_one("SELECT version FROM state_meta WHERE experience_id = ?", (self.exp.experience_id,))
        return int(row["version"]) if row else 0

    def meta(self) -> dict[str, Any]:
        return self.db.query_one("SELECT * FROM state_meta WHERE experience_id = ?", (self.exp.experience_id,)) or {}

    def sim_now(self) -> datetime:
        value = self.db.get_setting("sim_now")
        return from_iso(value) if value else real_now()

    def submission_status(self, submission: dict[str, Any] | None, activity_id: str, sim_now: datetime | None = None) -> str:
        """Distingue entre 'todavía puede entregar' y 'no se ha recibido ninguna entrega'."""
        if submission:
            return ON_TIME if submission["on_time"] else LATE
        activity = self.exp.activity(activity_id)
        assert activity is not None
        now = sim_now or self.sim_now()
        return PENDING if activity.due_at > now else NO_RECORD

    def _index(self, table: str) -> dict[tuple[str, str], dict[str, Any]]:
        return {(r["student_id"], r["activity_id"]): r for r in self.db.query(f"SELECT * FROM {table}")}  # noqa: S608 (tabla fija)

    def student_rows(self) -> list[dict[str, Any]]:
        """Una fila por estudiante con participación, entregas y calificaciones."""
        now = self.sim_now()
        subs = self._index("submissions")
        grades = self._index("grades")
        part = {r["student_id"]: r for r in self.db.query("SELECT * FROM participation")}
        enrolled = {r["student_id"] for r in self.db.query("SELECT student_id FROM enrollments")}
        rows = []
        for s in self.exp.students:
            p = part.get(s.student_id, {})
            row: dict[str, Any] = {
                "student_id": s.student_id,
                "nombre": s.name,
                "inscrito": s.student_id in enrolled,
                "consultas": p.get("views", 0),
                "participaciones": p.get("posts", 0),
                "ultima_actividad": p.get("last_activity_at"),
            }
            for a in self.exp.activities:
                key = (s.student_id, a.activity_id)
                row[f"{a.activity_id}_estado"] = self.submission_status(subs.get(key), a.activity_id, now)
                g = grades.get(key)
                row[f"{a.activity_id}_nota"] = g["grade"] if g else None
            rows.append(row)
        return rows

    def student_detail(self, student_id: str) -> dict[str, Any]:
        rows = {r["student_id"]: r for r in self.student_rows()}
        base = rows.get(student_id)
        if base is None:
            raise KeyError(student_id)
        subs = self._index("submissions")
        activities = []
        for a in self.exp.activities:
            sub = subs.get((student_id, a.activity_id))
            activities.append(
                {
                    "activity_id": a.activity_id,
                    "actividad": a.name,
                    "fecha_limite": a.due_at,
                    "estado": base[f"{a.activity_id}_estado"],
                    "fecha_entrega": sub["submitted_at"] if sub else None,
                    "nota": base[f"{a.activity_id}_nota"],
                }
            )
        return {**base, "actividades": activities}

    def activity_summary(self) -> list[dict[str, Any]]:
        now = self.sim_now()
        subs = self.db.query("SELECT activity_id, on_time FROM submissions")
        grades = self.db.query("SELECT activity_id, grade FROM grades")
        n_students = len(self.exp.students)
        out = []
        for a in self.exp.activities:
            on_time = sum(1 for s in subs if s["activity_id"] == a.activity_id and s["on_time"])
            late = sum(1 for s in subs if s["activity_id"] == a.activity_id and not s["on_time"])
            values = [g["grade"] for g in grades if g["activity_id"] == a.activity_id]
            open_ = a.due_at > now
            out.append(
                {
                    "activity_id": a.activity_id,
                    "actividad": a.name,
                    "fecha_limite": a.due_at,
                    "plazo": "Abierto" if open_ else "Vencido",
                    "laboratorio": a.requires_lab,
                    "a_tiempo": on_time,
                    "tarde": late,
                    "pendientes": n_students - on_time - late if open_ else 0,
                    "sin_registro": 0 if open_ else n_students - on_time - late,
                    "notas_registradas": len(values),
                    "promedio": round(sum(values) / len(values), 2) if values else None,
                }
            )
        return out

    def resource_rows(self) -> list[dict[str, Any]]:
        current = {r["resource_id"]: r for r in self.db.query("SELECT * FROM resources")}
        rows = []
        for r in self.exp.resources:
            c = current.get(r.resource_id)
            rows.append(
                {
                    "resource_id": r.resource_id,
                    "nombre": r.name,
                    "estado": c["status"] if c else "sin datos",
                    "actividad": c["activity_id"] if c else None,
                    "desde": c["occurred_at"] if c else None,
                }
            )
        return rows

    def recent_changes(self, limit: int = 30) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT c.version, c.event_id, c.entity_type, c.entity_id, c.field, c.old_value, c.new_value, e.source, e.event_type"
            " FROM state_changes c JOIN events e ON e.event_id = c.event_id ORDER BY c.id DESC LIMIT ?",
            (limit,),
        )
        for r in rows:
            r["old_value"], r["new_value"] = loads(r["old_value"]), loads(r["new_value"])
        return rows

    def changes_for_event(self, event_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT version, entity_type, entity_id, field, old_value, new_value FROM state_changes WHERE event_id = ? ORDER BY id",
            (event_id,),
        )
        for r in rows:
            r["old_value"], r["new_value"] = loads(r["old_value"]), loads(r["new_value"])
        return rows

    def projection_snapshot(self) -> dict[str, list[dict[str, Any]]]:
        """Estado proyectado sin metadatos de eventos (útil para comparar estados en pruebas)."""
        return {
            "enrollments": self.db.query("SELECT student_id FROM enrollments ORDER BY student_id"),
            "participation": self.db.query(
                "SELECT student_id, views, posts, last_activity_at FROM participation ORDER BY student_id"
            ),
            "submissions": self.db.query(
                "SELECT student_id, activity_id, submitted_at, on_time FROM submissions ORDER BY student_id, activity_id"
            ),
            "grades": self.db.query("SELECT student_id, activity_id, grade FROM grades ORDER BY student_id, activity_id"),
            "resources": self.db.query("SELECT resource_id, status, activity_id FROM resources ORDER BY resource_id"),
        }
