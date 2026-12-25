"""Start both development services from Windows with one console."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent
BACK = ROOT / "backend"
FRONT = ROOT / "frontend"
PY = sys.executable


def main():
    subprocess.run([PY, "-m", "pip", "install", "--disable-pip-version-check", "-q",
                    "-r", "requirements.txt"], cwd=BACK, check=True)
    vite = FRONT / "node_modules/vite/bin/vite.js"
    if not vite.exists():
        subprocess.run(["npm.cmd", "ci", "--no-audit", "--no-fund"], cwd=FRONT, check=True)
    subprocess.run([PY, "-m", "alembic", "upgrade", "head"], cwd=BACK, check=True)
    services = []
    try:
        services.append(subprocess.Popen([PY, "-m", "uvicorn", "app.main:app",
                        "--host", "127.0.0.1", "--port", "8000", "--no-access-log"], cwd=BACK))
        services.append(subprocess.Popen(["node", str(vite)], cwd=FRONT))
        url = "http://127.0.0.1:5173/"
        for _ in range(120):
            if any(p.poll() is not None for p in services):
                raise SystemExit("Startup failed. Check ports 8000 and 5173.")
            try:
                with urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=2) as response:
                    if json.load(response).get("status") != "ok":
                        raise OSError("Backend not ready")
                with urllib.request.urlopen(url + "api/health", timeout=1) as response:
                    if response.status == 200 and json.load(response).get("status") == "ok":
                        break
            except (OSError, ValueError):
                pass
            time.sleep(.5)
        else:
            raise SystemExit("Health check timed out.")
        print("SocialScope", url, "Press Ctrl+C to stop.", flush=True)
        if not os.getenv("SOCIALSCOPE_NO_BROWSER"):
            webbrowser.open(url)
        while all(p.poll() is None for p in services):
            time.sleep(1)
        raise SystemExit("Service stopped.")
    except KeyboardInterrupt:
        pass
    finally:
        for process in services:
            if process.poll() is None:
                process.terminate()
            process.wait()


if __name__ == "__main__":
    main()


