#!/usr/bin/env bash
# Ask every source of every instance (instances/*/sources/*.toml) for new,
# changed or withdrawn documents — or a due manual check — against the state
# committed beside it. The election dates, council and direct votes an instance
# keeps by hand are asked too: whether they are due for a look.
#
#   check   print what changed; exit 1 when a discovery failed (`just sources`)
#   issue   keep one open issue per source that lists it; the weekly workflow
#           .github/workflows/sources.yml runs this with GH_TOKEN set
#
# The state is never written here: it is committed by whoever archives the
# originals (docs/development/sources.md), so an issue stays open, and the
# same documents stay reported, until they are archived.
set -euo pipefail
shopt -s nullglob

mode=${1:-check}
label=source-update
status=0
sources_root=${WATCH_SOURCES_ROOT:-instances}

if [ "$mode" = issue ]; then
  gh label create "$label" --color FBCA04 \
    --description "A source offers new, changed or withdrawn documents" --force >/dev/null
fi

# keep_issue <title> <body file>: one open issue of that title with that body.
keep_issue() {
  local title=$1 body=$2 number
  number=$(gh issue list --state open --label "$label" --json number,title \
    --jq ".[] | select(.title == \"$title\") | .number" | head -n1)
  if [ -z "$number" ]; then
    gh issue create --title "$title" --label "$label" --body-file "$body"
  elif ! diff -q <(gh issue view "$number" --json body --jq .body) "$body" >/dev/null; then
    # A comment, because an edited body notifies nobody.
    gh issue edit "$number" --body-file "$body" >/dev/null
    gh issue comment "$number" --body "The report changed on $(date -u +%F); the description is current."
  fi
}

sources=("$sources_root"/*/sources/*.toml)
if [ -n "${WATCH_CATALOGUE_ROOT:-}" ]; then
  sources+=(
    "$WATCH_CATALOGUE_ROOT"/country/publishers/*.toml
    "$WATCH_CATALOGUE_ROOT"/states/*/publishers/*.toml
  )
elif [ -z "${WATCH_SOURCES_ROOT:-}" ]; then
  sources+=(
    packages/*/src/*/data/catalogue/country/publishers/*.toml
    packages/*/src/*/data/catalogue/states/*/publishers/*.toml
  )
fi
if [ "${#sources[@]}" -eq 0 ]; then
  echo "::error::no source declarations found under $sources_root/*/sources/*.toml" >&2
  exit 1
fi

for toml in "${sources[@]}"; do
  state=${toml%.toml}.state.json
  report=$(mktemp)
  extra_args=()
  if [ -n "${WATCH_TODAY:-}" ]; then
    extra_args+=(--today "$WATCH_TODAY")
  fi
  set +e
  if [ -n "${WATCH_PYTHON:-}" ]; then
    "$WATCH_PYTHON" -m malenter.discover "$toml" --state "$state" --report "$report" "${extra_args[@]}"
  else
    uv run --locked --no-dev python -m malenter.discover "$toml" --state "$state" --report "$report" "${extra_args[@]}"
  fi
  code=$?
  set -e
  case $code in
    0) rm -f "$report"; continue ;;
    3) ;;
    4) echo "::error::discovery had errors for $toml (exit $code)" >&2; status=1 ;;
    *) echo "::error::discovery failed for $toml (exit $code)" >&2; rm -f "$report"; status=1; continue ;;
  esac
  if [ "$mode" != issue ]; then
    rm -f "$report"
    continue
  fi

  if [[ "$toml" == "$sources_root"/* ]]; then
    name=${toml#"$sources_root"/}
    name=${name%.toml}
    title="Source changed: ${name/\/sources\//\/}"
  else
    name=$(basename "$toml" .toml)
    title="Source changed: catalogue/$name"
  fi
  {
    cat "$report"
    echo
    echo "Found by the weekly run of \`.github/workflows/sources.yml\`."
    echo "How to archive the originals and close this issue: \`docs/development/sources.md\`."
  } >"$report.body"

  keep_issue "$title" "$report.body"
  rm -f "$report" "$report.body"
done

# What a person keeps by hand (an instance's coming elections, council and
# direct votes) is reported once it is due: checked too long ago, or its day
# has passed.
for file in \
  "$sources_root"/*/elections/coming.toml \
  "$sources_root"/*/elections/council.toml \
  "$sources_root"/*/elections/votes.toml; do
  echo "${file%/elections/*}"
done | sort -u | while read -r instance; do
  report=$(mktemp)
  args=(-m wahlen records --instance "$instance")
  [ -z "${WATCH_TODAY:-}" ] || args+=(--today "$WATCH_TODAY")
  if [ -n "${WATCH_PYTHON:-}" ]; then
    run=("$WATCH_PYTHON" "${args[@]}")
  else
    run=(uv run --locked --no-dev python "${args[@]}")
  fi
  if ! "${run[@]}" >"$report" 2>&1; then
    if [ "$mode" = issue ]; then
      {
        echo "Records kept by hand are due:"
        echo
        sed 's/^/- /' "$report"
        echo
        echo "Found by the weekly run of \`.github/workflows/sources.yml\`."
        echo "How to update them: \`docs/development/elections-records.md\`."
      } >"$report.body"
      keep_issue "Records due: ${instance#"$sources_root"/}/elections" "$report.body"
    else
      cat "$report"
    fi
  fi
  rm -f "$report" "$report.body"
done
exit $status
