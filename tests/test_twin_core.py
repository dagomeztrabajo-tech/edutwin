"""HU-10 a HU-12: actualización del estado, versionado, orden y trazabilidad."""

import random
from datetime import timedelta

from edutwin.twin.core import LATE, NO_RECORD, ON_TIME, PENDING

from .conftest import Env


def test_version_increments_once_per_applied_event(loaded_env):
    applied = loaded_env.db.query_one("SELECT COUNT(*) AS n FROM events WHERE applied = 1")["n"]
    assert loaded_env.core.version() == applied


def test_every_change_points_to_its_event(loaded_env):
    orphan = loaded_env.db.query_one(
        "SELECT COUNT(*) AS n FROM state_changes c LEFT JOIN events e ON e.event_id = c.event_id WHERE e.event_id IS NULL"
    )
    assert orphan["n"] == 0


def test_submission_never_creates_a_grade(env):
    [rec] = env.sim.scenario("entrega_tardia", "E005", "A01", env.now)
    env.ingest(rec)
    assert env.db.query("SELECT * FROM submissions")
    assert env.db.query("SELECT * FROM grades") == []


def test_pending_vs_no_record_distinction(env):
    env.load_course() if False else None
    row = {r["student_id"]: r for r in env.core.student_rows()}["E001"]
    assert row["A04_estado"] == PENDING  # plazo abierto
    assert row["A01_estado"] == NO_RECORD  # vencida y sin evento
    assert row["A01_nota"] is None


def test_late_submission_status(env):
    [rec] = env.sim.scenario("entrega_tardia", "E005", "A02", env.now)
    env.ingest(rec)
    assert {r["student_id"]: r for r in env.core.student_rows()}["E005"]["A02_estado"] == LATE


def test_out_of_order_event_is_logged_but_not_applied(env):
    sim, student = env.sim, env.exp.student("E005")
    due = env.exp.activity("A02").due_at
    newer = sim.lms_raw("submit", student, "A02", due - timedelta(hours=1), "lms-t-2")
    older = sim.lms_raw("submit", student, "A02", due + timedelta(hours=5), "lms-t-1")
    older["timecreated"] = int((due - timedelta(hours=10)).timestamp())
    assert env.pipeline.ingest("lms", newer, env.now).status == "applied"
    result = env.pipeline.ingest("lms", older, env.now)
    assert result.status == "no_change"
    assert "fuera de orden" in result.note
    row = env.db.query_one("SELECT applied FROM events WHERE source_record_id = 'lms-t-1'")
    assert row["applied"] == 0
    assert {r["student_id"]: r for r in env.core.student_rows()}["E005"]["A02_estado"] == ON_TIME


def test_final_state_is_independent_of_arrival_order():
    ordered, shuffled = Env(), Env()
    records = ordered.sim.initial_records()
    for r in records:
        ordered.ingest(r)
    mixed = list(records)
    random.Random(42).shuffle(mixed)
    for r in mixed:
        shuffled.ingest(r)
    assert ordered.core.projection_snapshot() == shuffled.core.projection_snapshot()


def test_resource_state_follows_latest_event(env):
    sim = env.sim
    t = env.now - timedelta(hours=2)
    env.pipeline.ingest("iot", sim.iot_raw("LAB-01", "occupied", t, "iot-t-1", "A04"), env.now)
    env.pipeline.ingest("iot", sim.iot_raw("LAB-01", "available", t + timedelta(hours=1), "iot-t-2", "A04"), env.now)
    rows = {r["resource_id"]: r for r in env.core.resource_rows()}
    assert rows["LAB-01"]["estado"] == "available"


def test_changes_are_queryable_by_event(env):
    [rec] = env.sim.scenario("calificacion_registrada", "E002", "A01", env.now)
    result = env.ingest(rec)
    changes = env.core.changes_for_event(result.event.event_id)
    assert changes and changes[0]["field"] == "calificacion"
