"""Serve the app with throwaway data (data-test/), leaving real scores alone."""

import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
os.chdir(root)
sys.path.insert(0, str(root))
os.environ["YOUCANSING_DATA"] = str(root / "data-test")
main_models = root.parents[1] / "models"  # a working copy borrows the big model files
if root.parent.name == ".tools" and main_models.exists():
    os.environ.setdefault("YOUCANSING_MODELS", str(main_models))
os.environ.setdefault("PORT", "8738")
sys.argv.append("--serve")

from youcansing.__main__ import main  # noqa: E402

main()
