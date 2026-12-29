"""Builds the games project (every rule runs in the PLC) and optionally downloads it.

    python python/workflow_game_demo.py C:\\Temp\\game --download --trust-plc

Then play it in the browser: see "games run by the PLC" in the README. The download replaces the program in
the PLC, and the project switches PUT/GET on.
"""
from workflow_monitor_demo import SOURCES, main

if __name__ == "__main__":
    main("Games", sources=("Input.scl", "Rally.scl", "NightShift.scl", "Reversi.scl", "Main.scl"), tags=(), folder=SOURCES / "game" / "src", doc=__doc__)
