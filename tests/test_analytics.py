"""HU-13 a HU-15: modelo interpretable, explicaciones y retroalimentación."""

import pytest

from edutwin.analytics.features import FEATURES, extract_features
from edutwin.analytics.training import build_dataset, train_model
from edutwin.security import Principal


@pytest.fixture(scope="module")
def small_model():
    return train_model(n_cohorts=12, base_seed=9000)


def test_features_use_only_state_information(loaded_env):
    rows = extract_features(loaded_env.core, loaded_env.now)
    assert len(rows) == 20
    assert set(rows[0]) == {"student_id", *FEATURES}


def test_train_test_split_by_cohort(small_model):
    m = small_model.metrics
    assert set(m["cohortes_entrenamiento"]).isdisjoint(m["cohortes_prueba"])
    assert 2026 not in m["cohortes_entrenamiento"] + m["cohortes_prueba"]  # la cohorte de demostración no se usa


def test_metrics_are_reported(small_model):
    for key in ("exactitud", "precision", "exhaustividad", "roc_auc", "matriz_confusion"):
        assert key in small_model.metrics


def test_coefficient_signs_are_coherent(small_model):
    c = small_model.coefficients
    assert c["actividades_no_a_tiempo"] > 0
    assert c["interacciones_lms"] < 0


def test_explanation_sums_to_linear_score(small_model, loaded_env):
    row = extract_features(loaded_env.core, loaded_env.now)[0]
    factors = small_model.explain(row)
    import math

    logit = small_model.intercept + sum(f["contribucion"] for f in factors)
    p = small_model.predict_proba([row])[0]
    assert abs(1 / (1 + math.exp(-logit)) - p) < 0.01


def test_dataset_label_is_binary():
    data = build_dataset(n_cohorts=2, base_seed=9100)
    assert set(data["objetivo"].unique()) <= {0, 1}


def test_predictions_are_stored_with_model_version(service, small_model):
    small_model.save(service.model_path)
    service._model = None
    run_id = service.run_predictions(Principal("docente"))
    rows = service.predictions(Principal("docente"), run_id)
    assert rows and all(0 <= r["probability"] <= 1 for r in rows)
    run = service.latest_run()
    assert run["model_version"] == small_model.version
    alerts = service.teacher_alerts(Principal("docente"))
    high = [a for a in alerts if a["severity"] == "alta"]
    assert all(a["title"].startswith("Revisión sugerida") and "Considere" in a["message"] for a in high)


def test_prediction_not_allowed_after_deadline(service, small_model):
    from edutwin.services import ServiceError

    small_model.save(service.model_path)
    service.close_target_activity(Principal("simulacion"))
    with pytest.raises(ServiceError):
        service.run_predictions(Principal("docente"))
