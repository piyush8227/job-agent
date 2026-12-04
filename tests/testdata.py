"""Make a throwaway copy of the bundled sample data (a fictional candidate) so tests never touch real files."""

import atexit
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_data"


def make_data_dir() -> Path:
    d = Path(tempfile.mkdtemp(prefix="jobagent_test_"))
    shutil.copytree(SAMPLE / "knowledge_base", d / "knowledge_base")
    shutil.copytree(SAMPLE / "base_resume", d / "base_resume")
    (d / "applications").mkdir()
    (d / "profile_review").mkdir()
    (d / "tmp").mkdir()
    return d


def use_as_temp(d: Path) -> None:
    """Send every temp file this process makes into the throwaway data dir, and delete it all on exit."""
    tempfile.tempdir = str(d / "tmp")
    atexit.register(shutil.rmtree, d, ignore_errors=True)
