"""Shared test setup: a throw-away SQLite file, a dummy Geniffy key, no rate limits."""
import os
import tempfile

os.environ["GENIFFY_API_KEY"] = os.environ.get("GENIFFY_API_KEY", "test_key_for_unit_tests")
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.NamedTemporaryFile(suffix='.db', delete=False).name}"
os.environ["DEMO_MODE"] = "true"
os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["ANTHROPIC_API_KEY"] = ""          # tests never call the real model
os.environ["GEMINI_API_KEY"] = ""
os.environ["Gemini_api_key"] = ""
os.environ["GENIFFY_BASE_URL"] = "http://127.0.0.1:9"   # nothing listens here -> "degraded" path
os.environ["GENIFFY_TIMEOUT_SECONDS"] = "1"
os.environ["PRIVATE_UPLOAD_DIR"] = tempfile.mkdtemp()
