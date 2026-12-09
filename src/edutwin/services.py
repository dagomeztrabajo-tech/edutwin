"""Servicios de aplicación: única puerta de entrada para la interfaz.

La interfaz no accede a SQLite ni al núcleo directamente. Cada operación
pasa por aquí, donde se aplica la autorización y se coordinan los
componentes del patrón.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .adapters import build_adapters
from .analytics.features import FEATURES, extract_features
from .analytics.risk import DISCLAIMER, RiskModel, risk_level
from .analytics.training import DEFAULT_COHORTS, train_model
from .clock import from_iso, real_now, to_iso
from .experience import TARGET_ACTIVITY
from .feedback.rules import FeedbackItem, student_feedback, teacher_feedback
from .pipeline import IngestionPipeline, IngestResult
from .security import SYSTEM, Authorizer, PermissionDenied, Principal
from .simulation.catalog import DEFAULT_SEED, build_experience
from .simulation.generator import CLOSE_SIM_NOW, INITIAL_SIM_NOW, CourseSimulator, RawRecord
from .storage import Database, dumps, loads
from .twin.core import ON_TIME, TwinCore

PHASE_OPEN = "a04_abierta"
PHASE_CLOSED = "a04_cerrada"


class ServiceError(RuntimeError):
    """Operación no válida en el estado actual (no es un error de permisos)."""


class EduTwinService:
    def __init__(self, db_path: str | Path, model_path: str | Path, seed: int = DEFAULT_SEED) -> None:
        self.db = Database(db_path)
        self.model_path = Path(model_path)
        self.default_seed = seed
        self._model: RiskModel | None = None
        self._build()

    def _build(self) -> None:
        self.seed = int(self.db.get_setting("seed", str(self.default_seed)) or self.default_seed)
        self.exp = build_experience(self.seed)
        self.auth = Authorizer(self.db)
        self.core = TwinCore(self.db, self.exp)
        self._configure_adapters()

    def _configure_adapters(self) -> None:
        fmt = self.lms_format
        self.adapters = build_adapters(self.exp, fmt)
        self.pipeline = IngestionPipeline(self.db, self.exp, self.core, self.adapters)
        self.simulator = CourseSimulator(self.exp, self.seed, fmt)

    # ------------------------------------------------------------------
    # Configuración y ciclo de vida
    # ------------------------------------------------------------------
    @property
    def lms_format(self) -> str:
        return self.db.get_setting("lms_format", "moodle") or "moodle"

    @property
    def phase(self) -> str:
        return self.db.get_setting("phase", PHASE_OPEN) or PHASE_OPEN

    def sim_now(self):
        return self.core.sim_now()

    def is_initialized(self) -> bool:
        return self.db.get_setting("initialized") == "1"

    def initialize(self) -> list[IngestResult]:
        """Carga la historia del curso hasta el momento inicial de la simulación."""
        if self.is_initialized():
            return []
        self.db.set_setting("seed", str(self.seed))
        self.db.set_setting("sim_now", to_iso(INITIAL_SIM_NOW))
        self.db.set_setting("phase", PHASE_OPEN)
        results = self._ingest(self.simulator.initial_records(INITIAL_SIM_NOW))
        self.db.set_setting("initialized", "1")
        return results

    def reset(self, principal: Principal, seed: int | None = None) -> None:
        self.auth.require(principal, "admin")
        fmt = self.lms_format
        self.db.reset()
        self.db.set_setting("lms_format", fmt)
        if seed is not None:
            self.db.set_setting("seed", str(seed))
        self._build()
        self.initialize()

    def set_lms_format(self, principal: Principal, fmt: str) -> None:
        """Sustituye el adaptador del LMS (prueba de modificabilidad)."""
        self.auth.require(principal, "admin")
        self.db.set_setting("lms_format", fmt)
        self._configure_adapters()

    # ------------------------------------------------------------------
    # Ingesta y simulación
    # ------------------------------------------------------------------
    def _ingest(self, records: list[RawRecord]) -> list[IngestResult]:
        received_at = self.sim_now()
        return [self.pipeline.ingest(r.source, r.raw, received_at) for r in records]

    def ingest_raw(self, principal: Principal, source: str, raw: dict[str, Any]) -> IngestResult:
        self.auth.require(principal, "ingest_events")
        return self.pipeline.ingest(source, raw, self.sim_now())

    def run_scenario(self, principal: Principal, name: str, student_id: str, activity_id: str) -> list[tuple[RawRecord, IngestResult]]:
        self.auth.require(principal, "ingest_events")
        records = self.simulator.scenario(name, student_id, activity_id, self.sim_now())
        return list(zip(records, self._ingest(records)))

    def run_invalid(self, principal: Principal, kind: str, student_id: str) -> list[tuple[RawRecord, IngestResult]]:
        self.auth.require(principal, "ingest_events")
        records = self.simulator.invalid(kind, student_id, self.sim_now())
        return list(zip(records, self._ingest(records)))

    def close_target_activity(self, principal: Principal) -> list[IngestResult]:
        """Avanza la simulación hasta después del vencimiento de A04.

        El simulador recibe las intervenciones registradas por el docente y
        las tiene en cuenta: es el ciclo de retroalimentación supervisada.
        """
        self.auth.require(principal, "advance_simulation")
        if self.phase == PHASE_CLOSED:
            raise ServiceError(f"el plazo de {TARGET_ACTIVITY} ya fue cerrado")
        interventions = {r["student_id"]: from_iso(r["sim_time"]) for r in self.interventions()}
        self.db.set_setting("sim_now", to_iso(CLOSE_SIM_NOW))
        results = self._ingest(self.simulator.a04_outcome(interventions, INITIAL_SIM_NOW, CLOSE_SIM_NOW))
        self.db.set_setting("phase", PHASE_CLOSED)
        return results

    # ------------------------------------------------------------------
    # Consultas del gemelo
    # ------------------------------------------------------------------
    def source_stats(self) -> list[dict[str, Any]]:
        accepted = self.db.query(
            "SELECT source, COUNT(*) AS aceptados, SUM(applied) AS aplicados, MAX(occurred_at) AS ultimo FROM events GROUP BY source"
        )
        rejected = {r["source"]: r["n"] for r in self.db.query("SELECT source, COUNT(*) AS n FROM rejected_events GROUP BY source")}
        names = {"lms": "LMS simulado", "academic": "Sistema académico simulado", "iot": "IoT del laboratorio"}
        by_source = {r["source"]: r for r in accepted}
        rows = []
        for source, label in names.items():
            r = by_source.get(source, {})
            rows.append(
                {
                    "source": source,
                    "fuente": label,
                    "adaptador": f"{self.adapters[source].name} v{self.adapters[source].version}",
                    "aceptados": r.get("aceptados", 0),
                    "aplicados": r.get("aplicados") or 0,
                    "rechazados": rejected.get(source, 0),
                    "ultimo_evento": r.get("ultimo"),
                }
            )
        return rows

    def overview(self, principal: Principal) -> dict[str, Any]:
        self.auth.require(principal, "view_experience")
        rows = self.core.student_rows()
        summary = self.core.activity_summary()
        grades = self.db.query("SELECT grade FROM grades")
        totals = self.db.query_one("SELECT COUNT(*) AS n, SUM(applied) AS aplicados FROM events") or {}
        rejected = self.db.query_one("SELECT COUNT(*) AS n FROM rejected_events") or {}
        submissions = self.db.query_one("SELECT COUNT(*) AS n, SUM(on_time) AS a_tiempo FROM submissions") or {}
        return {
            "experiencia": {
                "id": self.exp.experience_id,
                "asignatura": self.exp.course_name,
                "periodo": self.exp.period,
                "docente": self.exp.teacher_name,
            },
            "inscritos": sum(1 for r in rows if r["inscrito"]),
            "estudiantes": len(rows),
            "actividades": len(self.exp.activities),
            "entregas": submissions.get("n") or 0,
            "entregas_a_tiempo": submissions.get("a_tiempo") or 0,
            "notas_registradas": len(grades),
            "promedio_notas": round(sum(g["grade"] for g in grades) / len(grades), 2) if grades else None,
            "eventos": totals.get("n") or 0,
            "eventos_aplicados": totals.get("aplicados") or 0,
            "rechazados": rejected.get("n") or 0,
            "version": self.core.version(),
            "sim_now": self.sim_now(),
            "fase": self.phase,
            "fuentes": self.source_stats(),
            "actividades_resumen": summary,
            "recientes": self.events(principal, limit=8),
        }

    def twin_state(self, principal: Principal) -> dict[str, Any]:
        self.auth.require(principal, "view_experience")
        return {
            "meta": self.core.meta(),
            "sim_now": self.sim_now(),
            "estudiantes": self.core.student_rows(),
            "actividades": self.core.activity_summary(),
            "recursos": self.core.resource_rows(),
            "cambios": self.core.recent_changes(40),
            "identidades": self.exp.identity_rows(),
        }

    def events(self, principal: Principal, source: str | None = None, applied: bool | None = None, limit: int = 200) -> list[dict[str, Any]]:
        self.auth.require(principal, "view_trace")
        sql = (
            "SELECT seq, event_id, source, source_record_id, event_type, entity_id, occurred_at, received_at,"
            " applied, state_version, note FROM events WHERE 1 = 1"
        )
        params: list[Any] = []
        if source:
            sql += " AND source = ?"
            params.append(source)
        if applied is not None:
            sql += " AND applied = ?"
            params.append(int(applied))
        sql += " ORDER BY seq DESC LIMIT ?"
        params.append(int(limit))
        return self.db.query(sql, tuple(params))

    def event_detail(self, principal: Principal, event_id: str) -> dict[str, Any] | None:
        self.auth.require(principal, "view_trace")
        row = self.db.query_one("SELECT * FROM events WHERE event_id = ?", (event_id,))
        if row is None:
            return None
        for key in ("payload", "trace", "raw"):
            row[key] = loads(row[key])
        row["cambios"] = self.core.changes_for_event(event_id)
        return row

    def rejected(self, principal: Principal, limit: int = 100) -> list[dict[str, Any]]:
        self.auth.require(principal, "view_trace")
        rows = self.db.query("SELECT * FROM rejected_events ORDER BY id DESC LIMIT ?", (int(limit),))
        for r in rows:
            r["raw"] = loads(r["raw"])
        return rows

    def audit_log(self, principal: Principal, limit: int = 100) -> list[dict[str, Any]]:
        self.auth.require(principal, "view_trace")
        return self.db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (int(limit),))

    def event_counts_by_type(self) -> dict[str, int]:
        return dict(Counter(r["event_type"] for r in self.db.query("SELECT event_type FROM events")))

    # ------------------------------------------------------------------
    # Analítica
    # ------------------------------------------------------------------
    def model_info(self) -> RiskModel | None:
        if self._model is None and self.model_path.exists():
            try:
                self._model = RiskModel.load(self.model_path)
            except Exception:  # modelo guardado con otra versión de las librerías
                self._model = None
        return self._model

    def train(self, principal: Principal, n_cohorts: int = DEFAULT_COHORTS) -> RiskModel:
        self.auth.require(principal, "run_analytics")
        model = train_model(n_cohorts=n_cohorts)
        model.save(self.model_path)
        self._model = model
        return model

    def run_predictions(self, principal: Principal) -> int:
        self.auth.require(principal, "run_analytics")
        if self.phase == PHASE_CLOSED:
            raise ServiceError(f"el plazo de {TARGET_ACTIVITY} ya venció: la estimación solo tiene sentido antes del vencimiento")
        model = self.model_info() or self.train(principal)
        as_of = self.sim_now()
        rows = {r["student_id"]: r for r in self.core.student_rows()}
        candidates = [f for f in extract_features(self.core, as_of) if rows[f["student_id"]][f"{TARGET_ACTIVITY}_estado"] != ON_TIME]
        probabilities = model.predict_proba(candidates)

        with self.db.transaction() as cur:
            cur.execute(
                "INSERT INTO prediction_runs (model_version, state_version, as_of, created_at, features) VALUES (?, ?, ?, ?, ?)",
                (model.version, self.core.version(), to_iso(as_of), to_iso(real_now()), dumps(FEATURES)),
            )
            run_id = int(cur.lastrowid)
            predictions = []
            for features, p in zip(candidates, probabilities):
                factors = model.explain(features)
                pred = {"student_id": features["student_id"], "probability": p, "level": risk_level(p), "factors": factors}
                predictions.append(pred)
                cur.execute(
                    "INSERT INTO predictions (run_id, student_id, probability, level, feature_values, factors) VALUES (?, ?, ?, ?, ?, ?)",
                    (run_id, pred["student_id"], round(p, 4), pred["level"], dumps({k: features[k] for k in FEATURES}), dumps(factors)),
                )
            items = teacher_feedback(self.exp, predictions, list(rows.values()), self.core.resource_rows(), as_of)
            now = to_iso(real_now())
            cur.executemany(
                "INSERT INTO feedback (run_id, audience, student_id, severity, title, message, rationale, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(run_id, i.audience, i.student_id, i.severity, i.title, i.message, i.rationale, now) for i in items],
            )
        return run_id

    def latest_run(self) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM prediction_runs ORDER BY run_id DESC LIMIT 1")

    def predictions(self, principal: Principal, run_id: int | None = None) -> list[dict[str, Any]]:
        self.auth.require(principal, "view_predictions")
        run = self.db.query_one("SELECT * FROM prediction_runs WHERE run_id = ?", (run_id,)) if run_id else self.latest_run()
        if run is None:
            return []
        names = {s.student_id: s.name for s in self.exp.students}
        outcome = {r["student_id"]: r[f"{TARGET_ACTIVITY}_estado"] for r in self.core.student_rows()}
        interventions = {r["student_id"] for r in self.interventions()}
        rows = self.db.query("SELECT * FROM predictions WHERE run_id = ? ORDER BY probability DESC", (run["run_id"],))
        for r in rows:
            r["nombre"] = names.get(r["student_id"], "")
            r["feature_values"] = loads(r["feature_values"])
            r["factors"] = loads(r["factors"])
            r["resultado_a04"] = outcome.get(r["student_id"])
            r["intervencion"] = r["student_id"] in interventions
        return rows

    def teacher_alerts(self, principal: Principal) -> list[dict[str, Any]]:
        self.auth.require(principal, "view_predictions")
        run = self.latest_run()
        if run is None:
            items = teacher_feedback(self.exp, [], self.core.student_rows(), self.core.resource_rows(), self.sim_now())
            return [asdict(i) | {"run_id": None} for i in items]
        return self.db.query(
            "SELECT run_id, audience, student_id, severity, title, message, rationale FROM feedback WHERE run_id = ?"
            " ORDER BY CASE severity WHEN 'alta' THEN 0 WHEN 'media' THEN 1 ELSE 2 END, id",
            (run["run_id"],),
        )

    def register_intervention(self, principal: Principal, student_id: str, kind: str, note: str = "") -> int:
        self.auth.require(principal, "register_intervention")
        if self.exp.student(student_id) is None:
            raise ServiceError(f"estudiante desconocido: {student_id}")
        if self.phase == PHASE_CLOSED:
            raise ServiceError(f"el plazo de {TARGET_ACTIVITY} ya venció")
        return self.db.execute(
            "INSERT INTO interventions (student_id, kind, note, registered_by, sim_time, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (student_id, kind, note.strip()[:300], principal.role, to_iso(self.sim_now()), to_iso(real_now())),
        )

    def interventions(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM interventions ORDER BY id")

    # ------------------------------------------------------------------
    # Vista del estudiante
    # ------------------------------------------------------------------
    def student_progress(self, principal: Principal, student_id: str) -> dict[str, Any]:
        self.auth.require(principal, "view_student_progress", target_student=student_id)
        detail = self.core.student_detail(student_id)
        items: list[FeedbackItem] = student_feedback(self.exp, detail, self.sim_now())
        return {**detail, "retroalimentacion": [asdict(i) for i in items]}


__all__ = ["EduTwinService", "ServiceError", "PermissionDenied", "Principal", "SYSTEM", "DISCLAIMER"]
