"""``python -m haushalt.proof``: every total of a release against the printed documents.

Exit codes: 0 every difference is explained, 1 one is not (or a finding is
stale, or a whole check compared nothing), 2 the proof could not run.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from haushalt.instance import InstanceConfigError, load_instance
from haushalt.proof.explanations import ProofConfigError
from haushalt.proof.report import markdown, summary
from haushalt.proof.run import ProofError, run_proof
from malenter.intake import IntakeError
from malenter.sandbox import SandboxError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m haushalt.proof", description=__doc__)
    parser.add_argument("--release", type=Path, required=True, help="release folder to check")
    parser.add_argument("--archive", type=Path, required=True, help="folder of the archived PDFs")
    parser.add_argument("--instance", type=Path, required=True, help="instances/<name>")
    parser.add_argument("--report", type=Path, help="write the tables to this Markdown file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the proof for one release folder and print the verdict."""
    args = _build_parser().parse_args(argv)
    try:
        outcome = run_proof(args.release, args.archive, load_instance(args.instance), args.instance)
    except (
        InstanceConfigError,
        ProofConfigError,
        ProofError,
        IntakeError,
        SandboxError,
        OSError,
        subprocess.CalledProcessError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if args.report:
        args.report.write_text(markdown(outcome), encoding="utf-8")
    print(summary(outcome))
    return 0 if outcome.passed else 1


if __name__ == "__main__":
    sys.exit(main())
