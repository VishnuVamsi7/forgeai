"""Root conftest — runs before any test module is collected.

Sets DATABASE_URL to a throwaway SQLite file BEFORE the app is
imported (app.db.session binds its engine at import time), strips any
LLM keys so tests run deterministically in template mode, and puts
the api root on sys.path so `import app...` works.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

_tmpdir = tempfile.mkdtemp(prefix="forgeai_v2_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmpdir}/test.db"
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("GEMINI_API_KEY", None)
