"""HU-08, HU-09 y HU-17: traducción al modelo común e interoperabilidad."""

import pytest

from edutwin.adapters import AdapterError
from edutwin.contracts import NormalizedEvent
from edutwin.simulation.generator import INITIAL_SIM_NOW

from .conftest import Env


def _first(env, source, predicate=lambda r: True):
    return next(r for r in env.sim.initial_records() if r.source == source and predicate(r))


@pytest.mark.parametrize("source", ["lms", "academic", "iot"])
def test_each_source_produces_valid_normalized_event(env, source):
    rec = _first(env, source)
    event = env.adapters[source].to_event(rec.raw, INITIAL_SIM_NOW)
    assert isinstance(event, NormalizedEvent)
    assert event.source == source
    assert event.schema_version == "1.0"
    assert event.trace.raw_hash.startswith("sha256:")


def test_identifiers_are_resolved_to_canonical(env):
    lms = _first(env, "lms")
    aca = _first(env, "academic")
    e1 = env.adapters["lms"].to_event(lms.raw, INITIAL_SIM_NOW)
    e2 = env.adapters["academic"].to_event(aca.raw, INITIAL_SIM_NOW)
    assert e1.payload["student_id"].startswith("E")
    assert e2.payload["student_id"].startswith("E")


def test_academic_comma_decimal_is_parsed(env):
    rec = _first(env, "academic", lambda r: r.raw["tipo"] == "CALIFICACION")
    event = env.adapters["academic"].to_event(rec.raw, INITIAL_SIM_NOW)
    assert event.payload["grade"] == float(rec.raw["valor"].replace(",", "."))


def test_iot_utc_timestamp_is_aware(env):
    rec = _first(env, "iot")
    event = env.adapters["iot"].to_event(rec.raw, INITIAL_SIM_NOW)
    assert event.occurred_at.tzinfo is not None
    assert "student_id" not in event.payload  # IoT nunca se vincula con estudiantes


def test_missing_field_raises_adapter_error(env):
    raw = dict(_first(env, "lms").raw)
    raw.pop("userid")
    with pytest.raises(AdapterError, match="userid"):
        env.adapters["lms"].to_event(raw, INITIAL_SIM_NOW)


def test_unknown_identifier_raises_adapter_error(env):
    raw = dict(_first(env, "lms").raw, userid="user_9999")
    with pytest.raises(AdapterError, match="correspondencia"):
        env.adapters["lms"].to_event(raw, INITIAL_SIM_NOW)


def test_same_record_same_event_id(env):
    rec = _first(env, "lms")
    a = env.adapters["lms"].to_event(rec.raw, INITIAL_SIM_NOW)
    b = env.adapters["lms"].to_event(rec.raw, INITIAL_SIM_NOW)
    assert a.event_id == b.event_id


def test_xapi_and_moodle_produce_equivalent_events():
    """Interoperabilidad: dos formatos distintos del LMS, el mismo significado en el modelo común."""
    moodle, xapi = Env("moodle"), Env("xapi")
    m_events = [moodle.adapters["lms"].to_event(r.raw, INITIAL_SIM_NOW) for r in moodle.sim.initial_records() if r.source == "lms"]
    x_events = [xapi.adapters["lms"].to_event(r.raw, INITIAL_SIM_NOW) for r in xapi.sim.initial_records() if r.source == "lms"]
    assert len(m_events) == len(x_events) > 0
    for m, x in zip(m_events, x_events):
        assert (m.event_type, m.entity_id, m.occurred_at, m.payload) == (x.event_type, x.entity_id, x.occurred_at, x.payload)
