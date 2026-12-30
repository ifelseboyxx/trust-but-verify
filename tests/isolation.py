"""Import first in tests that run reviews, so they neither reach the developer's status displays nor name its Host."""

import atexit
import os
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/trust-but-verify/scripts"))
import process_exec

_folder = tempfile.TemporaryDirectory(prefix="agent-progress-tests-")
atexit.register(_folder.cleanup)
os.environ["AGENT_PROGRESS_DIR"] = _folder.name
for _var in process_exec.HOST_SESSION_ENV_VARS:
    os.environ.pop(_var, None)
