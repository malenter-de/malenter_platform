"""Write the glyph maps budget_pdf uses to repair fonts without a character map.

A PDF font embedded without a ToUnicode map gives a text extractor glyph
numbers instead of characters. Where the producer kept the font's own glyph
order (CID = GID, as LibreOffice writes Liberation Sans), the full font's
character map turns each glyph number back into its character. This script
reads that map from the installed font and writes it as JSON beside the
package code, so the package needs neither the font nor fontTools at run time.

Run: `uv run python scripts/glyph_maps.py` (`just glyph-maps`). Only the
blocks a German budget prints are kept: Latin up to Latin Extended-B,
general punctuation, currency signs and letterlike symbols.
"""

import json
import sys
from pathlib import Path

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "packages/budget_pdf/src/budget_pdf/glyphs"
FONTS = {
    # The family as a PDF names it after the subset prefix and before the
    # style, the installed file of each style, and its licence.
    "LiberationSans": {
        "files": [
            "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
            "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Bold.ttf",
            "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Italic.ttf",
            "/usr/share/fonts/liberation-sans-fonts/LiberationSans-BoldItalic.ttf",
        ],
        "licence": "SIL Open Font License 1.1",
    },
}
BLOCKS = [(0x0020, 0x024F), (0x2000, 0x206F), (0x20A0, 0x20CF), (0x2100, 0x215F)]


def glyph_map(path: str) -> tuple[str, dict[int, int]]:
    """Return a font's version and its map from glyph number to code point."""
    font = TTFont(path)
    mapping: dict[int, int] = {}
    for code, name in sorted(font["cmap"].getBestCmap().items()):
        if any(low <= code <= high for low, high in BLOCKS):
            mapping.setdefault(font.getGlyphID(name), code)
    return font["name"].getDebugName(5) or "unknown", mapping


def main() -> int:
    """Write one JSON file per family; refuse a family whose styles disagree."""
    for family, spec in FONTS.items():
        maps = [glyph_map(path) for path in spec["files"]]
        version, first = maps[0]
        for (_, other), path in zip(maps[1:], spec["files"][1:], strict=True):
            shared = first.keys() & other.keys()
            if any(first[g] != other[g] for g in shared):
                sys.stderr.write(f"{path}: glyph order differs from {spec['files'][0]}\n")
                return 1
        payload = {
            "family": family,
            "version": version,
            "licence": spec["licence"],
            "generated_by": "scripts/glyph_maps.py",
            "glyphs": {str(g): chr(c) for g, c in sorted(first.items())},
        }
        target = OUT / f"{family}.json"
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=0) + "\n", encoding="utf-8"
        )
        sys.stdout.write(f"{target.relative_to(ROOT)}: {len(first)} glyphs, {version}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
