import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

# JOBAGENT_DATA lets tests point the app at a throwaway copy of your data.
DATA = Path(os.getenv("JOBAGENT_DATA", ROOT))
KB_DIR = DATA / "knowledge_base"


def _find_resume(folder: Path) -> Path:
    """The base resume is whichever .docx sits in base_resume/ (name it after yourself, e.g. Jane_Doe_Resume.docx)."""
    docs = sorted(p for p in folder.glob("*.docx") if not p.name.startswith(("~$", ".")))
    return docs[0] if docs else folder / "resume.docx"


BASE_RESUME = _find_resume(DATA / "base_resume")
APPLICATIONS_DIR = DATA / "applications"
PROFILE_REVIEW_DIR = DATA / "profile_review"
TRACKER_CSV = DATA / "tracker.csv"

# Heavy model: profile audit, resume tailoring (quality matters, latency is fine).
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
# Fast model: interactive steps like the intake interview (~1-2 s vs 15-90 s for flash on the free tier).
GEMINI_FAST_MODEL = os.getenv("GEMINI_FAST_MODEL", "gemini-3.5-flash-lite")
# Set JOBAGENT_NO_WORD=1 to skip MS Word (page count + PDF), e.g. in fast tests.
USE_WORD = os.getenv("JOBAGENT_NO_WORD") != "1"


def get_llm(fast: bool = False, temperature: float = 0.0, timeout: float = 60, max_retries: int = 2):
    from langchain_google_genai import ChatGoogleGenerativeAI

    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError("GOOGLE_API_KEY is not set. Copy .env.example to .env and add your key.")
    return ChatGoogleGenerativeAI(
        model=GEMINI_FAST_MODEL if fast else GEMINI_MODEL,
        temperature=temperature,
        timeout=timeout,
        max_retries=max_retries,
    )
