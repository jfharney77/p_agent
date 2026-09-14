import os
import sys
import tempfile
from pathlib import Path

# Keep test runs out of the real logs/ and data/ directories. Must be set before
# agent_logging creates its handlers (first import of graph/server).
_TMP = Path(tempfile.mkdtemp(prefix="personalization-agent-tests-"))
os.environ.setdefault("AGENT_LOG_FILE", str(_TMP / "logs" / "agent.jsonl"))
os.environ.setdefault("PROFILE_DIR", str(_TMP / "profiles"))

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
