#!/usr/bin/env python3
"""
orbshacker entry point.

    python orbshacker.py      opens the app
    python -m orbshacker      same thing

A faked copy of the built exe carries its config appended to the file; when
that is present this process is a fake game and only runs the timer.
"""

import os
import sys

# PyInstaller --noconsole leaves these as None.
for _name, _mode in (("stdout", "w"), ("stderr", "w"), ("stdin", "r")):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, _mode))


def main() -> None:
    from orbshacker.config import read_baked_config

    baked = read_baked_config()
    if baked is not None:
        from orbshacker.timer import run_timer
        run_timer(baked)
        return

    from orbshacker.gui import main as gui_main
    gui_main()


if __name__ == "__main__":
    main()
