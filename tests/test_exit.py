import subprocess
import sys
from pathlib import Path

_CODE = """
import atexit, threading, time
import modalapistomp

atexit.register(print, "hook ran")
threading.Thread(target=time.sleep, args=(60,)).start()
modalapistomp.exit_now()
"""


def test_exit_runs_the_hooks_and_waits_for_nothing_else() -> None:
    root = Path(__file__).parent.parent
    result = subprocess.run([sys.executable, "-c", _CODE], cwd=root, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "hook ran" in result.stdout
