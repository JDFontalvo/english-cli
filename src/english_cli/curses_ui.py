import curses
import platform
from typing import Callable


def mouse_supported() -> bool:
    return platform.system() != "Windows" and hasattr(curses, "ALL_MOUSE_EVENTS")


def run_curses(app: Callable, title: str) -> None:
    """Run a curses app on POSIX-like terminals; provide a clear Windows fallback."""
    if platform.system() == "Windows":
        raise RuntimeError(
            "Curses UI is not supported directly by Windows. "
            "Run this command inside WSL2 or use Windows Terminal with WSL."
        )
    curses.wrapper(app, title)
