"""Server settings read from the environment. No feature logic lives here."""

import os
from pathlib import Path

DATA_DIR_ENV = "CYCLOTRON_DATA_DIR"


def data_dir() -> Path:
    """Return the folder holding the database and stored files, creating it if needed."""
    path = Path(os.environ.get(DATA_DIR_ENV, "data")).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    """Return the path of the SQLite database file."""
    return data_dir() / "cyclotron.db"
