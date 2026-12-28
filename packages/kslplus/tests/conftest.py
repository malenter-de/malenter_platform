"""Makes the invented answers in ``_answer.py`` importable from every tier."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
