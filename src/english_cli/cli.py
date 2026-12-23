import runpy
import shlex
import subprocess
import sys
from pathlib import Path


def _run_legacy(name: str) -> None:
    project_root = Path(__file__).resolve().parents[2]
    script = project_root / "scripts" / f"{name}.py"
    if not script.is_file():
        raise SystemExit(f"Legacy script not found: {script}")
    args = sys.argv[1:]
    subprocess.run([sys.executable, str(script), *args], check=False)


def dict_main() -> None:
    _run_legacy("dict")


def review_main() -> None:
    _run_legacy("review")


def reader_main() -> None:
    _run_legacy("reader")


def _dispatch(line: str) -> bool:
    """Dispatch one interactive command. Return False to exit."""
    try:
        parts = shlex.split(line)
    except ValueError as exc:
        print(f"Input error: {exc}")
        return True
    if not parts:
        return True

    command = parts[0].lower()
    args = parts[1:]
    if command in ("exit", "quit", "q"):
        return False
    if command in ("help", "?"):
        print_interactive_help()
        return True
    if command in ("clear", "cls"):
        print("\033c", end="")
        return True
    if command in ("stats", "status"):
        sys.argv = ["review", "--stats"]
        review_main()
        return True
    if command in ("start", "today"):
        sys.argv = ["review"]
        review_main()
        return True

    shortcuts = {
        "d": ("dict", []),
        "de": ("dict", ["-e"]),
        "dm": ("dict", ["-m"]),
        "ds": ("dict", ["-s"]),
        "dr": ("review", []),
    }
    if command in shortcuts:
        target, default_args = shortcuts[command]
        command_args = args + default_args
    else:
        target = command
        command_args = args

    aliases = {
        "dict": dict_main,
        "lookup": dict_main,
        "review": review_main,
        "reader": reader_main,
        "read": reader_main,
    }
    handler = aliases.get(target)
    if handler is None:
        print(f"Unknown command: {target}")
        print("Type 'help' for available commands.")
        return True

    sys.argv = [target, *command_args]
    try:
        handler()
    except KeyboardInterrupt:
        print("\nAction cancelled.")
    except SystemExit as exc:
        if exc.code not in (None, 0):
            print(f"Command exited with status {exc.code}.")
    return True


def print_interactive_help() -> None:
    print(
        "\nEnglish CLI - interactive terminal\n"
        "---------------------------------\n"
        "dict <word> [-e|-m|-s]  Look up a word\n"
        "d <word>               Quick definition lookup\n"
        "de <word>              Lookup with English examples\n"
        "dm <word>              Speak the meanings\n"
        "ds <word>              Speak the word\n"
        "review                 Start due-card recall\n"
        "dr                     Start due-card recall\n"
        "start / today          Start due-card recall\n"
        "review --stats         Show SRS statistics\n"
        "stats / status         Show SRS statistics\n"
        "reader <file> [flags]   Extract and triage vocabulary\n"
        "read <file> [flags]     Shortcut for reader\n"
        "clear                  Clear the terminal\n"
        "help                   Show this help\n"
        "exit / quit / q        Leave English CLI\n"
    )


def main() -> None:
    if len(sys.argv) > 1:
        command = sys.argv[1].lower()
        remaining = sys.argv[2:]
        if command in ("dict", "review", "reader"):
            sys.argv = [command, *remaining]
            {"dict": dict_main, "review": review_main, "reader": reader_main}[command]()
            return
        if command in ("help", "-h", "--help"):
            print_interactive_help()
            return
        sys.argv = [command, *remaining]
        _dispatch(" ".join(sys.argv))
        return

    print(
        "\nEnglish CLI\n"
        "Type 'help' for commands, 'd <word>' for a quick lookup,\n"
        "or 'exit' to return to your shell.\n"
    )
    while True:
        try:
            line = input("english-cli> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not _dispatch(line):
            return
