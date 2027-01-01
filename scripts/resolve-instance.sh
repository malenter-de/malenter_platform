#!/usr/bin/env bash
# Resolve the active instance directory under instances/.
#
# Rule (shared with malenter.instance.resolve_instance_dir):
# - If INSTANCE is set and non-empty, it must name one immediate folder under
#   instances/ (either "<name>" or "instances/<name>") that holds an
#   instance.toml; absolute paths, "..", nested paths and missing folders are
#   refused.
# - Otherwise, pick the sole immediate folder under instances/ holding an
#   instance.toml; with none or several, stop and say what to set.
#
# Usage:
#   scripts/resolve-instance.sh [--file] [--root <repo-root>]
set -euo pipefail

want_file=0
root=""
while [ $# -gt 0 ]; do
    case "$1" in
        --file)
            want_file=1
            shift
            ;;
        --root)
            if [ $# -lt 2 ]; then
                echo "Missing argument for --root" >&2
                exit 2
            fi
            root="$2"
            shift 2
            ;;
        *)
            echo "Unknown option: $1" >&2
            exit 2
            ;;
    esac
done

if [ -z "$root" ]; then
    root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi

instances_dir="$root/instances"
if [ ! -d "$instances_dir" ]; then
    echo "Instances directory not found: $instances_dir" >&2
    exit 1
fi
instances_real="$(cd "$instances_dir" && pwd -P)"

emit() {
    local name="$1"
    if [ "$want_file" -eq 1 ]; then
        printf 'instances/%s/instance.toml\n' "$name"
    else
        printf 'instances/%s\n' "$name"
    fi
}

raw="${INSTANCE:-}"
if [ -n "$raw" ]; then
    if [[ "$raw" == *$'\n'* || "$raw" == *$'\r'* ]]; then
        echo "Invalid INSTANCE: must be a single folder name under instances/" >&2
        exit 1
    fi
    if [[ "$raw" == /* || "$raw" == *".."* ]]; then
        echo "Invalid INSTANCE '$raw': absolute paths and '..' are refused; set INSTANCE to a folder name under instances/" >&2
        exit 1
    fi
    name="$raw"
    if [[ "$name" == instances/* ]]; then
        name="${name#instances/}"
    fi
    if [[ ! "$name" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
        echo "Invalid INSTANCE '$raw': must name a single folder under instances/" >&2
        exit 1
    fi
    candidate="$instances_dir/$name"
    if [ ! -d "$candidate" ]; then
        echo "Instance folder not found: instances/$name (check INSTANCE)" >&2
        exit 1
    fi
    candidate_real="$(cd "$candidate" && pwd -P)"
    if [[ "$candidate_real" != "$instances_real/"* ]]; then
        echo "Invalid INSTANCE '$raw': resolves outside instances/" >&2
        exit 1
    fi
    if [ ! -f "$candidate/instance.toml" ]; then
        echo "Instance folder instances/$name has no instance.toml (check INSTANCE)" >&2
        exit 1
    fi
    emit "$name"
    exit 0
fi

matches=()
for entry in "$instances_dir"/*; do
    [ -d "$entry" ] || continue
    [ -f "$entry/instance.toml" ] || continue
    entry_real="$(cd "$entry" && pwd -P)"
    [[ "$entry_real" == "$instances_real/"* ]] || continue
    matches+=("$(basename "$entry")")
done

if [ "${#matches[@]}" -eq 1 ]; then
    emit "${matches[0]}"
    exit 0
fi

if [ "${#matches[@]}" -eq 0 ]; then
    echo "No instance with instance.toml found under instances/; set INSTANCE=<name> to choose an instance folder." >&2
    exit 1
fi

IFS=', '
list="${matches[*]}"
echo "Multiple instances found under instances/ ($list); set INSTANCE=<name> to choose one." >&2
exit 1
