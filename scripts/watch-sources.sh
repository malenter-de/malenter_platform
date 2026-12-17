#!/usr/bin/env bash
# Ask every source of every instance (instances/*/sources/*.toml) for new,
# changed or withdrawn documents, against the state committed beside it.
#
#   check   print what changed; exit 1 when a discovery failed (`just sources`)
#   issue   keep one open issue per source that lists it; the weekly workflow
#           .github/workflows/sources.yml runs this with GH_TOKEN set
#
# The state is never written here: it is committed by whoever archives the
# originals (docs/development/sources.md), so an issue stays open, and the
# same documents stay reported, until they are archived.
set -euo pipefail

mode=${1:-check}
label=source-update
status=0

if [ "$mode" = issue ]; then
  gh label create "$label" --color FBCA04 \
    --description "A source offers new, changed or withdrawn documents" --force >/dev/null
fi

for toml in instances/*/sources/*.toml; do
  # A source that names its files itself, one address per date in a
  # [files] table, has nothing to discover and is left out. Every other
  # source is discovered, so a broken one still fails loudly here.
  if grep -q '^\[files\]' "$toml"; then
    continue
  fi
  state=${toml%.toml}.state.json
  report=$(mktemp)
  set +e
  uv run --locked --no-dev python -m malenter.discover "$toml" --state "$state" --report "$report"
  code=$?
  set -e
  case $code in
    0) continue ;;
    3) ;;
    *) echo "::error::discovery failed for $toml (exit $code)"; status=1; continue ;;
  esac
  [ "$mode" = issue ] || continue

  name=${toml#instances/}
  name=${name%.toml}
  title="Source changed: ${name/\/sources\//\/}"
  {
    cat "$report"
    echo
    echo "Found by the weekly run of \`.github/workflows/sources.yml\`."
    echo "How to archive the originals and close this issue: \`docs/development/sources.md\`."
  } >"$report.body"

  number=$(gh issue list --state open --label "$label" --json number,title \
    --jq ".[] | select(.title == \"$title\") | .number" | head -n1)
  if [ -z "$number" ]; then
    gh issue create --title "$title" --label "$label" --body-file "$report.body"
  elif ! diff -q <(gh issue view "$number" --json body --jq .body) "$report.body" >/dev/null; then
    # A comment, because an edited body notifies nobody.
    gh issue edit "$number" --body-file "$report.body" >/dev/null
    gh issue comment "$number" --body "The report changed on $(date -u +%F); the description is current."
  fi
done
exit $status
