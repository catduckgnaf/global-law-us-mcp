"""entrypoint.sh update schedule, with python3, mcp-proxy and sleep replaced by stubs."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ENTRYPOINT = Path(__file__).resolve().parents[1] / "entrypoint.sh"
STUBS = {
    # Records the update.py command; the second update stops the entrypoint.
    "python3": 'echo "$2" >> "$TRACE"\n[ "$2" != update ] || [ "$(grep -c update "$TRACE")" -lt 2 ] || kill "$PPID"',
    "sleep": 'echo "sleep $1" >> "$TRACE"',
    "mcp-proxy": "exec /bin/sleep 60",
}


class UpdateSchedule(unittest.TestCase):
    def test_first_update_runs_a_minute_after_start_then_every_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in STUBS.items():
                stub = Path(tmp, name)
                stub.write_text(f"#!/bin/sh\n{body}\n")
                stub.chmod(0o755)
            trace = Path(tmp, "trace")
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "TRACE": str(trace),
                   "UPDATE_INTERVAL_HOURS": "1"}
            subprocess.run(["sh", str(ENTRYPOINT)], env=env, check=True, capture_output=True, timeout=30)
            self.assertEqual(trace.read_text().splitlines(),
                             ["init", "sleep 60", "update", *["sleep 60"] * 60, "update"])


if __name__ == "__main__":
    unittest.main()
