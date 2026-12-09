"""Modelo interpretable de riesgo académico (regresión logística).

La explicación de cada estimación es exacta para este modelo: la contribución
de cada variable es ``coeficiente × valor estandarizado`` en la escala de
log-odds. No se usan aproximaciones externas.

Limitación central: el modelo se entrena con cohortes sintéticas generadas por
reglas conocidas. Sus métricas describen qué tan bien recupera esas reglas, no
su validez sobre estudiantes reales.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.pipeline import Pipeline

from .features import FEATURE_LABELS, FEATURES

LEVEL_THRESHOLDS = (0.35, 0.65)

DISCLAIMER = (
    "Estimación sintética de apoyo. El modelo se entrenó con cohortes ficticias y no tiene validez "
    "predictiva sobre estudiantes reales. No debe usarse para calificar ni tomar decisiones automáticas; "
    "toda alerta requiere revisión del docente."
)


def risk_level(probability: float) -> str:
    low, high = LEVEL_THRESHOLDS
    if probability < low:
        return "bajo"
    if probability < high:
        return "medio"
    return "alto"


@dataclass
class RiskModel:
    pipeline: Pipeline
    version: str
    metrics: dict[str, Any]
    trained_at: str
    features: list[str] = field(default_factory=lambda: list(FEATURES))

    # --- coeficientes ----------------------------------------------------
    @property
    def coefficients(self) -> dict[str, float]:
        clf = self.pipeline.named_steps["clf"]
        return {f: round(float(c), 4) for f, c in zip(self.features, clf.coef_[0])}

    @property
    def intercept(self) -> float:
        return float(self.pipeline.named_steps["clf"].intercept_[0])

    # --- inferencia --------------------------------------------------------
    def _matrix(self, rows: list[dict[str, Any]]) -> np.ndarray:
        return np.array([[float(r[f]) for f in self.features] for r in rows], dtype=float)

    def predict_proba(self, rows: list[dict[str, Any]]) -> list[float]:
        if not rows:
            return []
        return [float(p) for p in self.pipeline.predict_proba(self._matrix(rows))[:, 1]]

    @staticmethod
    def _es(value: float, decimals: int = 2) -> str:
        """Número con coma decimal y sin ceros sobrantes (3 → «3», 40.512 → «40,51»)."""
        return f"{round(float(value), decimals):g}".replace(".", ",")

    def explain(self, row: dict[str, Any]) -> list[dict[str, Any]]:
        scaler = self.pipeline.named_steps["scaler"]
        clf = self.pipeline.named_steps["clf"]
        scaled = scaler.transform(self._matrix([row]))[0]
        factors = []
        for name, z, coef, mean in zip(self.features, scaled, clf.coef_[0], scaler.mean_):
            contribution = float(coef * z)
            position = "por encima" if row[name] > mean else "por debajo"
            factors.append(
                {
                    "variable": name,
                    "descripcion": FEATURE_LABELS[name],
                    "valor": row[name],
                    "referencia": round(float(mean), 2),
                    "contribucion": round(contribution, 3),
                    "efecto": "aumenta el riesgo" if contribution > 0 else "reduce el riesgo",
                    "explicacion": (
                        f"{FEATURE_LABELS[name]}: {self._es(row[name])}, {position} del promedio de entrenamiento "
                        f"({self._es(mean, 1)}); {'aumenta' if contribution > 0 else 'reduce'} la estimación."
                    ),
                }
            )
        factors.sort(key=lambda f: abs(f["contribucion"]), reverse=True)
        return factors

    # --- persistencia ------------------------------------------------------
    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "pipeline": self.pipeline,
                "version": self.version,
                "metrics": self.metrics,
                "trained_at": self.trained_at,
                "features": self.features,
            },
            path,
        )

    @classmethod
    def load(cls, path: str | Path) -> "RiskModel":
        data = joblib.load(path)
        return cls(**data)
