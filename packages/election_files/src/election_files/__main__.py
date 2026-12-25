"""Allow ``python -m election_files`` beside the ``election-files`` script."""

from __future__ import annotations

from election_files.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
