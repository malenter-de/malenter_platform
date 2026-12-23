"""Register or update ``core.dataset`` entries from an instance's ``instance.toml``.

Command-line interface::

    python -m haushalt.register --instance <dir>

Delegates the dataset registration logic and CLI plumbing to
:mod:`malenter.register` while validating the full instance file through
:func:`haushalt.instance.load_instance`.
"""

from __future__ import annotations

from collections.abc import Sequence

from haushalt.instance import load_instance
from malenter.register import (
    RegisterAction,
    RegisterError,
    RegisterOutcome,
    RegisterResult,
    format_register_summary,
    register_datasets,
    run_register_cli,
)

__all__ = [
    "RegisterAction",
    "RegisterError",
    "RegisterOutcome",
    "RegisterResult",
    "format_register_summary",
    "main",
    "register_datasets",
]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m haushalt.register`` CLI."""
    return run_register_cli(
        argv,
        prog="python -m haushalt.register",
        load_instance=load_instance,
    )


if __name__ == "__main__":
    raise SystemExit(main())
