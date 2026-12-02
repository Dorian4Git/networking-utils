"""
Persistent disk storage for standalone CC ExamProfiles (`backend/data/exams/*.json`).
Allows custom CCs, imported reference solutions, and live ponderation tweaks
to survive backend restarts and uvicorn reloads.
"""

import json
import re
from pathlib import Path
from typing import Dict
from core.models import ExamProfile

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "exams"


def _safe_filename(exam_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\-.]", "_", exam_id.strip())
    return f"{cleaned or 'custom_exam'}.json"


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def save_exam_profile(profile: ExamProfile) -> None:
    d = ensure_data_dir()
    fpath = d / _safe_filename(profile.id)
    fpath.write_text(profile.model_dump_json(indent=2), encoding="utf-8")


def delete_saved_exam_profile(exam_id: str) -> bool:
    d = ensure_data_dir()
    fpath = d / _safe_filename(exam_id)
    if fpath.exists():
        fpath.unlink()
        return True
    return False


def load_all_saved_profiles() -> Dict[str, ExamProfile]:
    d = ensure_data_dir()
    loaded: Dict[str, ExamProfile] = {}
    for fpath in sorted(d.glob("*.json")):
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
            prof = ExamProfile.model_validate(raw)
            loaded[prof.id] = prof
        except Exception:
            continue
    return loaded

