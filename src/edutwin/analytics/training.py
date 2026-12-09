"""Entrenamiento y evaluación del modelo con cohortes sintéticas.

Cada cohorte es un curso completo generado con una semilla distinta y
procesado por el mismo canal de ingesta y el mismo núcleo que usa la
aplicación. Las variables se calculan antes del vencimiento de A04 y la
etiqueta se observa después: así no hay información futura en las variables.

Para evitar fugas entre conjuntos, la división entrenamiento/prueba se hace
por cohorte completa (``GroupShuffleSplit``), nunca por fila. Las semillas de
entrenamiento son distintas de la semilla de la experiencia de demostración.
"""

from __future__ import annotations

import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ..adapters import build_adapters
from ..clock import real_now, to_iso
from ..experience import TARGET_ACTIVITY
from ..pipeline import IngestionPipeline
from ..simulation.catalog import build_experience
from ..simulation.generator import CLOSE_SIM_NOW, INITIAL_SIM_NOW, CourseSimulator
from ..storage import Database
from ..twin.core import ON_TIME, TwinCore
from .features import FEATURES, extract_features
from .risk import RiskModel

MODEL_FAMILY = "logreg-1.0"
DEFAULT_COHORTS = 40
DEFAULT_TRAINING_SEED = 5000


def build_dataset(n_cohorts: int = DEFAULT_COHORTS, base_seed: int = DEFAULT_TRAINING_SEED) -> pd.DataFrame:
    rows = []
    for i in range(n_cohorts):
        seed = base_seed + i
        exp = build_experience(seed)
        sim = CourseSimulator(exp, seed)
        db = Database(":memory:")
        core = TwinCore(db, exp)
        pipe = IngestionPipeline(db, exp, core, build_adapters(exp))

        db.set_setting("sim_now", to_iso(INITIAL_SIM_NOW))
        for rec in sim.initial_records(INITIAL_SIM_NOW):
            pipe.ingest(rec.source, rec.raw, INITIAL_SIM_NOW)
        features = {f["student_id"]: f for f in extract_features(core, INITIAL_SIM_NOW)}

        for rec in sim.a04_outcome():
            pipe.ingest(rec.source, rec.raw, CLOSE_SIM_NOW)
        db.set_setting("sim_now", to_iso(CLOSE_SIM_NOW))
        for row in core.student_rows():
            sid = row["student_id"]
            rows.append(
                {
                    **features[sid],
                    "cohorte": seed,
                    "objetivo": int(row[f"{TARGET_ACTIVITY}_estado"] != ON_TIME),
                }
            )
        db.close()
    return pd.DataFrame(rows)


def train_model(
    n_cohorts: int = DEFAULT_COHORTS,
    base_seed: int = DEFAULT_TRAINING_SEED,
    test_fraction: float = 0.25,
) -> RiskModel:
    data = build_dataset(n_cohorts, base_seed)
    X = data[FEATURES].to_numpy(dtype=float)
    y = data["objetivo"].to_numpy(dtype=int)
    groups = data["cohorte"].to_numpy()

    splitter = GroupShuffleSplit(n_splits=1, test_size=test_fraction, random_state=42)
    train_idx, test_idx = next(splitter.split(X, y, groups))

    pipeline = Pipeline([("scaler", StandardScaler()), ("clf", LogisticRegression(max_iter=1000))])
    pipeline.fit(X[train_idx], y[train_idx])

    proba = pipeline.predict_proba(X[test_idx])[:, 1]
    pred = (proba >= 0.5).astype(int)
    y_test = y[test_idx]
    tn, fp, fn, tp = confusion_matrix(y_test, pred, labels=[0, 1]).ravel()
    metrics = {
        "umbral": 0.5,
        "exactitud": round(float(accuracy_score(y_test, pred)), 3),
        "precision": round(float(precision_score(y_test, pred, zero_division=0)), 3),
        "exhaustividad": round(float(recall_score(y_test, pred, zero_division=0)), 3),
        "f1": round(float(f1_score(y_test, pred, zero_division=0)), 3),
        "roc_auc": round(float(roc_auc_score(y_test, proba)), 3) if len(set(y_test)) > 1 else None,
        "matriz_confusion": {"vn": int(tn), "fp": int(fp), "fn": int(fn), "vp": int(tp)},
        "n_entrenamiento": int(len(train_idx)),
        "n_prueba": int(len(test_idx)),
        "cohortes_entrenamiento": sorted(int(g) for g in set(groups[train_idx])),
        "cohortes_prueba": sorted(int(g) for g in set(groups[test_idx])),
        "tasa_positivos": round(float(y.mean()), 3),
    }
    version = f"{MODEL_FAMILY}-c{n_cohorts}-s{base_seed}"
    return RiskModel(pipeline=pipeline, version=version, metrics=metrics, trained_at=to_iso(real_now()))
