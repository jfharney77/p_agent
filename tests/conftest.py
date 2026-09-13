import os
import sys
import tempfile
from pathlib import Path

# Keep test runs out of the real logs/ directory. Must be set before
# agent_logging creates its handlers (first import of graph/server).
os.environ.setdefault("AGENT_LOG_FILE", str(Path(tempfile.mkdtemp(prefix="agent-logs-")) / "agent.log"))

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
