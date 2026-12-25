"""Generate or verify ``web/haushalt/tests/helpers/row-meta.json`` from ``haushaltsrecht.state_forms``.

Usage:
    uv run python web/haushalt/scripts/gen-row-meta.py
    uv run python web/haushalt/scripts/gen-row-meta.py --check
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from haushaltsrecht import SCHLESWIG_HOLSTEIN

TARGET = Path(__file__).resolve().parents[1] / "tests/helpers/row-meta.json"


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    expected = (
        json.dumps(SCHLESWIG_HOLSTEIN.row_specs_payload(), ensure_ascii=False, indent="\t") + "\n"
    )
    if "--check" in args:
        if not TARGET.is_file() or TARGET.read_text(encoding="utf-8") != expected:
            print(
                f"{TARGET} is out of date; run `uv run python web/haushalt/scripts/gen-row-meta.py`",
                file=sys.stderr,
            )
            return 1
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(expected, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
