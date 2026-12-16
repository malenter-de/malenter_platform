# The project's own recipes; the justfile imports this file (its comment above
# `import? 'local.just'` says why they live apart).

# Ask every source for new, changed or withdrawn documents; writes nothing
sources:
    bash scripts/watch-sources.sh check
