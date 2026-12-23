from __future__ import annotations

import subprocess
from pathlib import Path

from .data import merge_json_objects, merge_known_words, write_known_words


def git_sync(repository: str | Path, message: str = "Update english-cli data") -> None:
    repo = Path(repository).expanduser().resolve()
    if not (repo / ".git").is_dir():
        raise RuntimeError(f"Not a Git repository: {repo}")

    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    )
    if not status.stdout.strip():
        print("Nothing to sync.")
        return
    subprocess.run(["git", "-C", str(repo), "commit", "-m", message], check=True)
    subprocess.run(["git", "-C", str(repo), "push"], check=True)


def merge_data_files(
    primary: str | Path,
    secondary: str | Path,
) -> tuple[set[str], dict[str, object]]:
    primary_path = Path(primary)
    secondary_path = Path(secondary)
    if primary_path.suffix == ".txt" or secondary_path.suffix == ".txt":
        known = merge_known_words(primary_path, secondary_path)
        write_known_words(primary_path, known)
        return known, {}
    merged = merge_json_objects(primary_path, secondary_path)
    return set(), merged
