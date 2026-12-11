"""Create a local virtual environment and install the app dependencies."""
from pathlib import Path
import subprocess
import sys
import venv

PACKAGES = [
    "opencv-python",
    "pillow",
    "sounddevice",
    "numpy",
    "cv2-enumerate-cameras",
    "websockets",
    "aiortc",
    "matplotlib"
]


def run(command):
    print("\n>", " ".join(str(item) for item in command), flush=True)
    subprocess.run([str(item) for item in command], check=True)


def main():
    if sys.version_info < (3, 10):
        raise RuntimeError("Use Python 3.10 or newer to run this script.")

    project = Path(__file__).resolve().parent
    environment = project / ".venv"
    python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")

    if environment.exists():
        if not (environment / "pyvenv.cfg").is_file() or not python.exists():
            raise RuntimeError(
                f"{environment} exists but is not a complete virtual environment. "
                "Rename or remove that folder after checking its contents, then retry."
            )
        print(f"Reusing environment: {environment}")
    else:
        print(f"Creating environment: {environment}")
        venv.EnvBuilder(with_pip=True).create(environment)

    run([python, "-m", "pip", "install", "--upgrade", "pip"])
    run([python, "-m", "pip", "install", *PACKAGES])
    run([python, "-m", "pip", "check"])

    # Import checks do not open the camera, microphone, or a GUI window.
    run([python, "-c",
         "import tkinter, cv2, PIL, sounddevice, numpy, websockets, aiortc; "
         "from cv2_enumerate_cameras import enumerate_cameras; "
         "print('All required imports succeeded.')"])

    print("\nSetup complete.")
    print("Run your app with:")
    print(f'  "{python}" "{project / "main.py"}"')
    if sys.platform == "win32":
        print("In PowerShell, prefix that command with &.")
    print("No activation is necessary when using this interpreter directly.")


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as exc:
        print(f"\nSetup stopped: {exc}", file=sys.stderr)
        print("Check the error above, fix it, and rerun this script.", file=sys.stderr)
        print("Tkinter and native audio prerequisites cannot always be installed by pip.",
              file=sys.stderr)
        sys.exit(1)