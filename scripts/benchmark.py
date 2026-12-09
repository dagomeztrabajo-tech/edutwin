"""Medición de capacidad de respuesta (HU-19).

Mide, para varios volúmenes de eventos sintéticos:
  * validación  = adaptador + contrato + reglas semánticas (sin tocar el estado)
  * actualización = aplicación del evento en el núcleo y persistencia
  * consulta    = lectura del estado completo de estudiantes
  * analítica   = cálculo de variables + estimación del modelo

Cada volumen se repite varias veces sobre una base de datos nueva. Se
reportan mediana y percentil 95 por evento (ms). Los resultados se guardan en
docs/evidencias/ junto con los datos del equipo donde se ejecutó.

Uso:
    python scripts/benchmark.py                # volúmenes 500, 2000, 5000; 5 repeticiones
    python scripts/benchmark.py --reps 3 --volumes 500 1000
"""

from __future__ import annotations

import argparse
import csv
import platform
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from edutwin.adapters import build_adapters  # noqa: E402
from edutwin.analytics.features import extract_features  # noqa: E402
from edutwin.analytics.risk import RiskModel  # noqa: E402
from edutwin.analytics.training import train_model  # noqa: E402
from edutwin.clock import to_iso  # noqa: E402
from edutwin.pipeline import IngestionPipeline  # noqa: E402
from edutwin.simulation.catalog import build_experience  # noqa: E402
from edutwin.simulation.generator import INITIAL_SIM_NOW, CourseSimulator  # noqa: E402
from edutwin.storage import Database  # noqa: E402
from edutwin.twin.core import TwinCore  # noqa: E402
from edutwin.validation import validate_semantics  # noqa: E402


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def make_records(volume: int):
    """Concatena cursos de una misma experiencia con semillas de simulador distintas."""
    exp = build_experience(2026)
    records, i = [], 0
    while len(records) < volume:
        records += CourseSimulator(exp, 2026 + 1000 * i).initial_records(INITIAL_SIM_NOW)
        i += 1
    return exp, records[:volume]


def run_once(volume: int, model: RiskModel) -> dict[str, list[float]]:
    exp, records = make_records(volume)
    db = Database(":memory:")
    db.set_setting("sim_now", to_iso(INITIAL_SIM_NOW))
    core = TwinCore(db, exp)
    pipeline = IngestionPipeline(db, exp, core, build_adapters(exp))
    times: dict[str, list[float]] = {"validacion": [], "actualizacion": [], "consulta": [], "analitica": []}

    for rec in records:
        t0 = time.perf_counter()
        event = pipeline.normalize(rec.source, rec.raw, INITIAL_SIM_NOW)
        errors = validate_semantics(event, exp)
        t1 = time.perf_counter()
        if not errors:
            core.apply(event, raw=rec.raw)
        t2 = time.perf_counter()
        times["validacion"].append((t1 - t0) * 1000)
        times["actualizacion"].append((t2 - t1) * 1000)

    for _ in range(20):
        t0 = time.perf_counter()
        core.student_rows()
        times["consulta"].append((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        rows = extract_features(core, INITIAL_SIM_NOW)
        model.predict_proba(rows)
        [model.explain(r) for r in rows]
        times["analitica"].append((time.perf_counter() - t0) * 1000)
    db.close()
    return times


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--volumes", type=int, nargs="+", default=[500, 2000, 5000])
    parser.add_argument("--reps", type=int, default=5)
    args = parser.parse_args()

    print("Entrenando un modelo pequeño para medir la analítica…")
    model = train_model(n_cohorts=12, base_seed=7000)
    env = {
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "sistema": f"{platform.system()} {platform.release()}",
        "procesador": platform.processor() or platform.machine(),
        "python": platform.python_version(),
    }
    print("Entorno:", env)

    rows = []
    for volume in args.volumes:
        merged: dict[str, list[float]] = {}
        for _ in range(args.reps):
            for k, v in run_once(volume, model).items():
                merged.setdefault(k, []).extend(v)
        for op, values in merged.items():
            row = {
                "volumen_eventos": volume,
                "operacion": op,
                "unidad": "ms por evento" if op in ("validacion", "actualizacion") else "ms por consulta (20 estudiantes)",
                "repeticiones": args.reps,
                "n_mediciones": len(values),
                "mediana_ms": round(statistics.median(values), 4),
                "p95_ms": round(percentile(values, 0.95), 4),
                "max_ms": round(max(values), 4),
            }
            rows.append(row)
            print(f"{volume:>6} eventos · {op:<13} mediana {row['mediana_ms']:.4f} ms · p95 {row['p95_ms']:.4f} ms")

    out_dir = ROOT / "docs" / "evidencias"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = out_dir / f"benchmark-{stamp}.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        f.write("# " + "; ".join(f"{k}={v}" for k, v in env.items()) + "\n")
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nResultados guardados en {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
