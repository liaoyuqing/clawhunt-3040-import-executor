"""One-shot evidence capture: migration, tests and middleware facts.

Runs the same real commands used for the delivery evidence and writes their raw
output into docs/checks/.  Connection parameters are read from the environment;
nothing sensitive is written to disk or printed.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

CHECKS = Path(__file__).resolve().parent.parent / "docs" / "checks"


def run_step(args, log_name):
    CHECKS.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    body = (proc.stdout or "") + (proc.stderr or "")
    if body and not body.endswith("\n"):
        body += "\n"
    header = "# command: " + " ".join(args) + "\n" + "# exit code: " + str(proc.returncode) + "\n\n"
    (CHECKS / log_name).write_text(header + body, encoding="utf-8")
    print("# command: " + " ".join(args))
    print("# exit code: " + str(proc.returncode))
    print(body, end="")
    return proc.returncode


def main():
    py = sys.executable
    results = []
    results.append(run_step([py, "-m", "alembic", "upgrade", "head"], "migration.log"))
    results.append(run_step([py, "-m", "pytest", "-v", "--junitxml=docs/checks/pytest-junit.xml"], "pytest.log"))
    results.append(run_step([py, str(Path(__file__).resolve().parent / "report_env.py")], "redis-pg-info.log"))
    return 0 if all(code == 0 for code in results) else 1


if __name__ == "__main__":
    sys.exit(main())
