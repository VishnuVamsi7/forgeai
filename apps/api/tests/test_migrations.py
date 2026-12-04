"""Migration test: `alembic upgrade head` on a fresh temp SQLite file
creates all 8 tables; `alembic downgrade base` removes them."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, inspect

API_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "projects", "prds", "designs", "codegens",
    "gate_runs", "agent_runs", "comments", "usage_daily",
    "usage_ip_daily",  # Phase D (migration 0002)
}


def _run_alembic(db_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env.pop("GROQ_API_KEY", None)
    env.pop("GEMINI_API_KEY", None)
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(API_ROOT), env=env, capture_output=True, text=True, timeout=120,
    )


def test_migration_upgrade_and_downgrade():
    with tempfile.TemporaryDirectory(prefix="forgeai_v2_mig_") as tmp:
        db_path = Path(tmp) / "migrate.db"

        up = _run_alembic(db_path, "upgrade", "head")
        assert up.returncode == 0, up.stderr + up.stdout
        assert db_path.exists()
        engine = create_engine(f"sqlite:///{db_path}")
        assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES | {"alembic_version"}
        engine.dispose()

        down = _run_alembic(db_path, "downgrade", "base")
        assert down.returncode == 0, down.stderr + down.stdout
        engine = create_engine(f"sqlite:///{db_path}")
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
        engine.dispose()
