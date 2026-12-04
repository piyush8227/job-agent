"""Run the web app on throwaway data with a fake (slightly slow) Gemini, for browser tests.

    uv run python tests/serve_fake.py 8799
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from testdata import make_data_dir, use_as_temp  # noqa: E402

DATA = Path(os.environ["E2E_DATA"]) if os.getenv("E2E_DATA") else make_data_dir()
use_as_temp(DATA)
os.environ["JOBAGENT_DATA"] = str(DATA)
os.environ.setdefault("JOBAGENT_NO_WORD", "1")
os.environ.setdefault("GOOGLE_API_KEY", "test-key")

import fakes  # noqa: E402
import uvicorn  # noqa: E402

fakes.install()
fakes.install_browser()
fakes.Calls.delay = float(os.getenv("FAKE_DELAY", "0.7"))

from jobagent.server import app  # noqa: E402

if __name__ == "__main__":
    print("DATA", os.environ["JOBAGENT_DATA"], flush=True)
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8799, log_level="warning")
