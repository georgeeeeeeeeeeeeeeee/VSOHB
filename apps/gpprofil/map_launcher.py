import json
import os
from pathlib import Path
import subprocess


def launch_map(project_dir: Path, data_paths: dict | None = None):
    project_dir = Path(project_dir).resolve()
    executable = project_dir / "apps" / "gpprofil" / "MitNetz.exe"
    if not executable.is_file():
        raise FileNotFoundError(f"MitNetz-EXE nicht gefunden: {executable}")
    environment = os.environ.copy()
    environment["GPPROFIL_DATA_PATHS"] = json.dumps(data_paths or {}, ensure_ascii=False)
    return subprocess.Popen([str(executable)], cwd=str(project_dir), env=environment)