import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from testdata import make_data_dir, use_as_temp  # noqa: E402

# must happen before anything imports jobagent.config
DATA = make_data_dir()
use_as_temp(DATA)  # nothing is left behind in the system temp folder
os.environ["JOBAGENT_DATA"] = str(DATA)
os.environ.setdefault("JOBAGENT_NO_WORD", "1")
os.environ.setdefault("GOOGLE_API_KEY", "test-key")

import pytest  # noqa: E402

import fakes  # noqa: E402

fakes.install()
fakes.install_browser()


@pytest.fixture
def data_dir() -> Path:
    return DATA
