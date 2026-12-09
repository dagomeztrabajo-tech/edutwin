"""HU-04 a HU-07: generación sintética reproducible y coherente."""

from edutwin.simulation.catalog import build_experience
from edutwin.simulation.generator import CLOSE_SIM_NOW, INITIAL_SIM_NOW, CourseSimulator


def test_same_seed_same_course():
    a = CourseSimulator(build_experience(7), 7).initial_records()
    b = CourseSimulator(build_experience(7), 7).initial_records()
    assert [r.raw for r in a] == [r.raw for r in b]


def test_different_seed_different_course():
    a = CourseSimulator(build_experience(7), 7).initial_records()
    b = CourseSimulator(build_experience(8), 8).initial_records()
    assert [r.raw for r in a] != [r.raw for r in b]


def test_experience_has_expected_shape():
    exp = build_experience()
    assert len(exp.students) == 20
    assert [a.activity_id for a in exp.activities] == ["A01", "A02", "A03", "A04"]
    assert len(exp.resources) == 5
    assert len({s.name for s in exp.students}) == 20


def test_three_sources_with_distinct_formats():
    records = CourseSimulator(build_experience(), 2026).initial_records()
    by_source = {r.source: r.raw for r in records}
    assert set(by_source) == {"lms", "academic", "iot"}
    assert "timecreated" in by_source["lms"]
    assert "codigo_estudiante" in by_source["academic"]
    assert "device" in by_source["iot"]


def test_no_event_after_simulation_time():
    records = CourseSimulator(build_experience(), 2026).initial_records(INITIAL_SIM_NOW)
    assert all(r.occurred_at <= INITIAL_SIM_NOW for r in records)


def test_record_ids_are_unique_across_phases():
    sim = CourseSimulator(build_experience(), 2026)
    ids = [r.raw["log_id"] if r.source == "lms" else r.raw.get("registro") or r.raw.get("msg_id") for r in sim.initial_records()]
    ids += [r.raw["log_id"] if r.source == "lms" else r.raw["msg_id"] for r in sim.a04_outcome()]
    assert len(ids) == len(set(ids))


def test_a04_outcome_stays_within_window():
    records = CourseSimulator(build_experience(), 2026).a04_outcome()
    assert all(INITIAL_SIM_NOW < r.occurred_at <= CLOSE_SIM_NOW for r in records)


def test_intervention_never_lowers_on_time_submissions():
    exp = build_experience()
    students = [s.student_id for s in exp.students]

    def on_time(interventions):
        sim = CourseSimulator(exp, 2026)
        due = exp.activity("A04").due_at
        return {
            sim.exp.resolve_identity("lms", r.raw["userid"])
            for r in sim.a04_outcome(interventions)
            if r.source == "lms" and r.raw["action"] == "submitted" and r.occurred_at <= due
        }

    baseline = on_time({})
    with_all = on_time({sid: INITIAL_SIM_NOW for sid in students})
    assert baseline <= with_all
