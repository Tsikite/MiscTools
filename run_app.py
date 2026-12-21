"""Start the Streamlit app using this project's virtual environment."""

import subprocess
import sys
from pathlib import Path


def main():
    project = Path(__file__).resolve().parent
    python = project / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not python.is_file():
        sys.exit(f"Virtual environment Python not found: {python}")
    return subprocess.call(
        [str(python), "-m", "streamlit", "run", str(project / "app.py"), *sys.argv[1:]],
        cwd=project,
    )


if __name__ == "__main__":
    sys.exit(main())
