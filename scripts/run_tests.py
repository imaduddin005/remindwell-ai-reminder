"""Run every test, split over three processes to finish sooner. Each process has its own temporary database."""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
names = re.findall(r"def (test_\w+)", (ROOT / "tests" / "test_service.py").read_text(encoding="utf-8"))
running = [subprocess.Popen([sys.executable, "-W", "ignore", "-m", "unittest",
                             *["test_service.ServiceTests." + n for n in names[part::3]]],
                            cwd=ROOT / "tests", env={**os.environ, "PYTHONPATH": str(ROOT)},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
           for part in range(3)]
outputs = [process.communicate()[0] for process in running]
print("\n".join(outputs))
failed = any(process.returncode for process in running)
print(f"{len(names)} tests:", "FAILED" if failed else "all passed")
sys.exit(failed)
