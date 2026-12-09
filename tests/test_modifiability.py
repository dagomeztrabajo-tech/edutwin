"""HU-17: sustituir el adaptador del LMS sin modificar el núcleo."""

from edutwin.security import Principal

from .conftest import Env


def test_same_course_same_state_with_either_lms_adapter():
    moodle, xapi = Env("moodle"), Env("xapi")
    moodle.load_course()
    xapi.load_course()
    assert moodle.core.projection_snapshot() == xapi.core.projection_snapshot()


def test_swap_adapter_at_runtime(service):
    researcher = Principal("investigador")
    before = service.core.version()
    service.set_lms_format(researcher, "xapi")
    assert service.adapters["lms"].name == "lms-xapi"
    results = service.run_scenario(Principal("simulacion"), "actividad_normal", "E007", "A04")
    assert all(r.status == "applied" for _, r in results)
    assert service.core.version() == before + len(results)
    assert "actor" in results[0][0].raw  # el registro llegó en formato xAPI
