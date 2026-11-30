"""`python -m posthawk` (run from inside the PostHawk folder) does the same as start_posthawk.py."""
import sys
from pathlib import Path

from .launch import main

sys.exit(main(Path(__file__).resolve().parent.parent))
