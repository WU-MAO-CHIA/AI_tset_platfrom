"""Regenerate pip hash locks with uv from the repository's direct requirements."""

import argparse
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upgrade", action="store_true", help="Refresh transitive versions too")
    args = parser.parse_args()
    for folder in ("backend", "runner"):
        for source in sorted((ROOT / folder).glob("requirements*.in")):
            # Keep environment markers for Linux, Windows and other supported systems.
            minimum = "3.13" if source.name == "requirements-windows.in" else "3.11"
            subprocess.run(
                [
                    "uv", "pip", "compile", source.name,
                    "--output-file", source.with_suffix(".txt").name,
                    "--python-version", minimum, "--universal", "--no-build",
                    "--generate-hashes", "--no-strip-extras", "--no-annotate",
                    "--custom-compile-command", "python scripts/lock_requirements.py",
                    *(["--upgrade"] if args.upgrade else []),
                ],
                cwd=source.parent, check=True, stdout=subprocess.DEVNULL,
            )


if __name__ == "__main__":
    main()
