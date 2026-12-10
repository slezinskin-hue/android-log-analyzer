"""Where sessions live on disk: ``$ALA_HOME`` or ``~/.ala``, one folder per session."""

from __future__ import annotations

import os
import secrets
from datetime import datetime
from pathlib import Path


def data_dir() -> Path:
    root = Path(os.environ.get("ALA_HOME") or Path.home() / ".ala")
    root.mkdir(parents=True, exist_ok=True)
    return root


def sessions_dir() -> Path:
    path = data_dir() / "sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def new_session_dir(kind: str) -> tuple[str, Path]:
    """Create ``sessions/<id>`` where the id sorts by creation time."""
    session_id = f"{datetime.now():%Y%m%d-%H%M%S}-{kind}-{secrets.token_hex(2)}"
    path = sessions_dir() / session_id
    path.mkdir(parents=True)
    return session_id, path
