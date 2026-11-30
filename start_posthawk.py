"""Opens PostHawk.

On Windows, double-click "Start PostHawk.bat" instead of this file.
Anywhere else:  python3 start_posthawk.py
Add --check to open it hidden and close it straight away (a quick "does it start?" test).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from posthawk.launch import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(ROOT))
