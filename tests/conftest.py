from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from edutwin.adapters import build_adapters  # noqa: E402
from edutwin.clock import to_iso  # noqa: E402
from edutwin.pipeline import IngestionPipeline  # noqa: E402
from edutwin.simulation.catalog import build_experience  # noqa: E402
from edutwin.simulation.generator import INITIAL_SIM_NOW, CourseSimulator  # noqa: E402
from edutwin.storage import Database  # noqa: E402
from edutwin.twin.core import TwinCore  # noqa: E402


class Env:
    """Gemelo vacío en memoria, listo para recibir eventos."""

    def __init__(self, lms_format: str = "moodle", seed: int = 2026) -> None:
        self.exp = build_experience(seed)
        self.sim = CourseSimulator(self.exp, seed, lms_format)
        self.db = Database(":memory:")
        self.db.set_setting("sim_now", to_iso(INITIAL_SIM_NOW))
        self.core = TwinCore(self.db, self.exp)
        self.adapters = build_adapters(self.exp, lms_format)
        self.pipeline = IngestionPipeline(self.db, self.exp, self.core, self.adapters)
        self.now = INITIAL_SIM_NOW

    def ingest(self, record):
        return self.pipeline.ingest(record.source, record.raw, self.now)

    def load_course(self):
        return [self.ingest(r) for r in self.sim.initial_records(self.now)]


@pytest.fixture
def env() -> Env:
    return Env()


@pytest.fixture
def loaded_env() -> Env:
    e = Env()
    e.load_course()
    return e


@pytest.fixture
def service(tmp_path):
    from edutwin.services import EduTwinService

    svc = EduTwinService(tmp_path / "edutwin.db", tmp_path / "model.joblib")
    svc.initialize()
    yield svc
    svc.db.close()
