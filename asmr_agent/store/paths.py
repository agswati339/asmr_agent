"""Filesystem locations. See brain/design.md#store-decided-2026-12-18."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "asmr_agent.db"
RUNS_DIR = PROJECT_ROOT / "runs"

IST = timezone(timedelta(hours=5, minutes=30))


def today_ist() -> str:
    """Today's run date in India time, as YYYY-MM-DD."""
    return datetime.now(IST).date().isoformat()


def run_dir(run_date: str, root: Path = RUNS_DIR) -> Path:
    return root / run_date


def video_path(run_date: str, version: int, root: Path = RUNS_DIR) -> Path:
    return run_dir(run_date, root) / f"v{version}.mp4"
