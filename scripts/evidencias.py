"""Genera en un solo paso las evidencias para el capítulo de resultados.

Ejecuta, en este orden:
  1. Datos del equipo y versiones de las librerías.
  2. Pruebas automatizadas (pytest), con reporte detallado y JUnit XML.
  3. Evaluación del modelo: métricas en prueba por cohortes, validación
     cruzada agrupada (5 pliegues) y coeficientes de la regresión logística.
  4. Mediciones de capacidad de respuesta (scripts/benchmark.py).

Todo queda en docs/evidencias/<fecha>/ y además se comprime en
docs/evidencias/evidencias-<fecha>.zip, que es el archivo que se envía.

Uso:
    python scripts/evidencias.py            # completo (tarda varios minutos)
    python scripts/evidencias.py --rapido   # benchmark reducido, para probar
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def paso(n: int, texto: str) -> None:
    print(f"\n[{n}/4] {texto}", flush=True)


def entorno(out: Path) -> None:
    libs = {}
    for name in ("streamlit", "pydantic", "scikit-learn", "pandas", "joblib", "pytest"):
        try:
            libs[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            libs[name] = "no instalada"
    data = {
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "sistema": f"{platform.system()} {platform.release()} ({platform.version()})",
        "procesador": platform.processor() or platform.machine(),
        "python": platform.python_version(),
        "librerias": libs,
    }
    (out / "entorno.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print("   ", data["sistema"], "· Python", data["python"])


def pruebas(out: Path) -> int:
    cmd = [sys.executable, "-m", "pytest", "-v", "-rA", f"--junitxml={out / 'pruebas.xml'}"]
    res = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (out / "pruebas.txt").write_text(res.stdout + "\n" + res.stderr, encoding="utf-8")
    ultima = [l for l in res.stdout.strip().splitlines() if l.strip()][-1:] or ["(sin salida)"]
    print("   ", ultima[0])
    return res.returncode


def modelo(out: Path) -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import GroupKFold, cross_val_score
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    from edutwin.analytics.features import FEATURE_LABELS, FEATURES
    from edutwin.analytics.training import DEFAULT_COHORTS, DEFAULT_TRAINING_SEED, build_dataset, train_model

    t0 = time.perf_counter()
    model = train_model()
    clf = model.pipeline.named_steps["clf"]
    coef = {
        f: {"etiqueta": FEATURE_LABELS[f], "coeficiente_estandarizado": round(float(c), 4)}
        for f, c in zip(FEATURES, clf.coef_[0])
    }

    data = build_dataset(DEFAULT_COHORTS, DEFAULT_TRAINING_SEED)
    X = data[FEATURES].to_numpy(dtype=float)
    y = data["objetivo"].to_numpy(dtype=int)
    groups = data["cohorte"].to_numpy()
    pipe = Pipeline([("scaler", StandardScaler()), ("clf", LogisticRegression(max_iter=1000))])
    aucs = cross_val_score(pipe, X, y, groups=groups, cv=GroupKFold(n_splits=5), scoring="roc_auc")

    result = {
        "version_modelo": model.version,
        "objetivo": "No entregar A04 a tiempo (1) frente a entregar a tiempo (0)",
        "cohortes": DEFAULT_COHORTS,
        "estudiantes": int(len(data)),
        "metricas_prueba_por_cohortes": model.metrics,
        "validacion_cruzada_agrupada": {
            "pliegues": 5,
            "roc_auc_por_pliegue": [round(float(a), 3) for a in aucs],
            "roc_auc_media": round(float(aucs.mean()), 3),
            "roc_auc_desviacion": round(float(aucs.std()), 3),
        },
        "intercepto": round(float(clf.intercept_[0]), 4),
        "coeficientes": coef,
        "segundos_entrenamiento_y_evaluacion": round(time.perf_counter() - t0, 1),
        "advertencia": "Métricas sobre datos sintéticos: miden qué tan bien el modelo recupera las reglas del simulador, no su validez con estudiantes reales.",
    }
    (out / "modelo.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    m = model.metrics
    print(f"    ROC-AUC prueba {m['roc_auc']} · validación cruzada {result['validacion_cruzada_agrupada']['roc_auc_media']}"
          f" ± {result['validacion_cruzada_agrupada']['roc_auc_desviacion']}")


def benchmark(out: Path, rapido: bool) -> int:
    cmd = [sys.executable, str(ROOT / "scripts" / "benchmark.py")]
    if rapido:
        cmd += ["--volumes", "500", "1000", "--reps", "2"]
    antes = set((ROOT / "docs" / "evidencias").glob("benchmark-*.csv"))
    res = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (out / "benchmark.txt").write_text(res.stdout + "\n" + res.stderr, encoding="utf-8")
    nuevos = set((ROOT / "docs" / "evidencias").glob("benchmark-*.csv")) - antes
    for f in nuevos:
        shutil.move(str(f), out / f.name)
    print("    listo" if res.returncode == 0 else "    ERROR: revise benchmark.txt")
    return res.returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rapido", action="store_true", help="benchmark reducido (solo para probar el script)")
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = ROOT / "docs" / "evidencias" / stamp
    out.mkdir(parents=True, exist_ok=True)

    paso(1, "Datos del equipo")
    entorno(out)
    paso(2, "Pruebas automatizadas")
    rc_tests = pruebas(out)
    paso(3, "Evaluación del modelo (puede tardar uno o dos minutos)")
    try:
        modelo(out)
    except Exception as exc:  # se registra y se sigue con lo demás
        (out / "modelo_error.txt").write_text(repr(exc), encoding="utf-8")
        print("    ERROR:", exc)
    paso(4, "Capacidad de respuesta" + (" (modo rápido)" if args.rapido else " (varios minutos)"))
    benchmark(out, args.rapido)

    zip_path = shutil.make_archive(str(out.parent / f"evidencias-{stamp}"), "zip", root_dir=out)
    print("\n" + "=" * 60)
    print("Archivo para enviar:", Path(zip_path).relative_to(ROOT))
    if rc_tests != 0:
        print("Atención: alguna prueba falló. Igual envíe el archivo; el detalle está en pruebas.txt.")
    print("=" * 60)


if __name__ == "__main__":
    main()
