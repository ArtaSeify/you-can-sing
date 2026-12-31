"""Starts the app from any folder. Pinning the app to the taskbar points here."""

import os
import runpy
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
os.chdir(root)
sys.path[0] = str(root)
runpy.run_module("youcansing", run_name="__main__", alter_sys=True)
