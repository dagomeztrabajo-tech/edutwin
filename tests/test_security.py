"""HU-18: restricciones de acceso comprobadas con pruebas negativas."""

import pytest

from edutwin.security import PermissionDenied, Principal

STUDENT = Principal("estudiante", "E003")
TEACHER = Principal("docente")
SIM = Principal("simulacion")
RESEARCHER = Principal("investigador")


def test_student_cannot_ingest_events(service):
    with pytest.raises(PermissionDenied):
        service.run_scenario(STUDENT, "actividad_normal", "E003", "A04")


def test_student_cannot_see_other_student(service):
    with pytest.raises(PermissionDenied):
        service.student_progress(STUDENT, "E004")


def test_student_can_see_own_progress(service):
    data = service.student_progress(STUDENT, "E003")
    assert data["student_id"] == "E003"
    assert "probability" not in str(data["retroalimentacion"])


def test_student_cannot_see_predictions_or_traces(service):
    with pytest.raises(PermissionDenied):
        service.predictions(STUDENT)
    with pytest.raises(PermissionDenied):
        service.events(STUDENT)


def test_teacher_cannot_reset_or_swap_adapter(service):
    with pytest.raises(PermissionDenied):
        service.reset(TEACHER)
    with pytest.raises(PermissionDenied):
        service.set_lms_format(TEACHER, "xapi")


def test_simulation_role_cannot_register_interventions(service):
    with pytest.raises(PermissionDenied):
        service.register_intervention(SIM, "E001", "contacto")


def test_denied_attempts_are_audited(service):
    with pytest.raises(PermissionDenied):
        service.student_progress(STUDENT, "E004")
    last = service.db.query_one("SELECT * FROM audit_log ORDER BY id DESC LIMIT 1")
    assert last["allowed"] == 0 and last["role"] == "estudiante"


def test_unknown_role_is_rejected():
    with pytest.raises(ValueError):
        Principal("rector")
