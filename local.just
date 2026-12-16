# The project's own recipes. The template renders this file once and never
# touches it again, so everything a project invents lives here and the justfile
# stays byte-identical to the template's -- an update never has to merge around
# it. A recipe the justfile also defines cannot be overridden from here: just
# takes the importing file's definition. Pick a new name instead.

# === Data Pipeline ===
alias ana := analyze

# Project-specific: your analysis entry point
[group('data')]
analyze:
    @printf "\033[1m\033[93m⚠️  'analyze' target not implemented yet. Add it to local.just.\033[0m\n"

alias plt := plot

# Project-specific: regenerate figures
[group('data')]
plot:
    @printf "\033[1m\033[93m⚠️  'plot' target not implemented yet. Add it to local.just.\033[0m\n"

alias pip := pipeline

# Project-specific: chain the steps above into one reproducible run
[group('data')]
pipeline:
    @printf "\033[1m\033[93m⚠️  'pipeline' target not implemented yet. Combine your steps in local.just.\033[0m\n"

# === Sources ===

# Ask every source for new, changed or withdrawn documents; writes nothing
[group('data')]
sources:
    bash scripts/watch-sources.sh check

# === Budget ===

# Read budget PDFs and check every printed total; CSV files go to _workspace/budget_pdf
[group('data')]
budget-pdf +pdfs:
    uv run --locked python -m budget_pdf {{pdfs}} --out _workspace/budget_pdf

# Write the glyph maps budget_pdf repairs fonts with, from the fonts installed here
[group('data')]
glyph-maps:
    uv run --locked python scripts/glyph_maps.py
