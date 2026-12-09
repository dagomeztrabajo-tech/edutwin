"""HU-08 y HU-18: validación de eventos y rechazo de entradas incorrectas."""

import pytest

from edutwin.simulation.generator import INVALID_KINDS


def test_full_course_is_accepted(env):
    results = env.load_course()
    assert results and all(r.status == "applied" for r in results)


@pytest.mark.parametrize(
    "kind, stage",
    [
        ("campo_faltante", "adaptador"),
        ("estudiante_inexistente", "adaptador"),
        ("tipo_desconocido", "adaptador"),
        ("calificacion_fuera_de_rango", "contrato"),
        ("fecha_futura", "contrato"),
        ("actividad_inexistente", "semántica"),
    ],
)
def test_invalid_events_are_rejected_at_expected_stage(loaded_env, kind, stage):
    version = loaded_env.core.version()
    [record] = loaded_env.sim.invalid(kind, "E005", loaded_env.now)
    result = loaded_env.ingest(record)
    assert result.status == "rejected"
    assert result.stage == stage
    assert loaded_env.core.version() == version  # el estado no cambia
    stored = loaded_env.db.query("SELECT stage FROM rejected_events")
    assert stored[-1]["stage"] == stage


def test_duplicate_is_not_applied_twice(loaded_env):
    first, second = loaded_env.sim.invalid("duplicado", "E005", loaded_env.now)
    assert loaded_env.ingest(first).status == "applied"
    version = loaded_env.core.version()
    assert loaded_env.ingest(second).status == "duplicate"
    assert loaded_env.core.version() == version


def test_all_invalid_kinds_are_covered():
    assert set(INVALID_KINDS) == {
        "campo_faltante", "estudiante_inexistente", "calificacion_fuera_de_rango",
        "fecha_futura", "tipo_desconocido", "actividad_inexistente", "duplicado",
    }


def test_unknown_source_is_rejected(env):
    result = env.pipeline.ingest("erp", {"x": 1}, env.now)
    assert result.status == "rejected" and result.stage == "enrutamiento"


def test_sql_injection_text_is_stored_as_data(env):
    raw = {"log_id": "x'; DROP TABLE events; --", "userid": "user_1001", "courseid": "PROG1",
           "component": "resource", "action": "viewed", "objectid": "MAT-A01-01", "timecreated": 1785000000}
    result = env.pipeline.ingest("lms", raw, env.now)
    assert result.status == "applied"
    assert env.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 1


def test_rejection_reason_is_in_spanish(loaded_env):
    [record] = loaded_env.sim.invalid("calificacion_fuera_de_rango", "E005", loaded_env.now)
    result = loaded_env.ingest(record)
    assert "debe ser menor o igual a 5" in result.reason
    assert "Input should" not in result.reason
