#!/usr/bin/env bash
# Shared FTPS upload runner for static portals built under web/*/dist/.
# Plans incremental or full transfers via web/haushalt/scripts/deploy-sync.mjs
# (used as-is without copying it) and runs lftp with mandatory verified TLS,
# target-folder guards, and the password passed strictly via LFTP_PASSWORD.
#
# Usage:
#   scripts/deploy-upload.sh --check-secrets [--secret-prefix <PREFIX>]
#   scripts/deploy-upload.sh --dist <dir> --work-dir <dir> \
#       [--local-manifest <file>] [--stage-dir <dir>] [--planner <path>] \
#       [--github-output <file>] [--secret-prefix <PREFIX>] \
#       [--marker <regex>] [--full]
#
# Environment variables:
#   FTP_HOST        bare FTP host name (no scheme, no path, no spaces)
#   FTP_USER        FTP user limited to the portal's webspace folder
#   FTP_PASSWORD    FTP password (exported as LFTP_PASSWORD; never in argv)
#   FORCE_FULL      set to "true" to force a full upload (same as --full)
set -euo pipefail

CHECK_SECRETS_ONLY=0
DIST_DIR=""
LOCAL_MANIFEST=""
EXPLICIT_LOCAL_MANIFEST=0
STAGE_DIR=""
WORK_DIR=""
PLANNER="web/haushalt/scripts/deploy-sync.mjs"
GITHUB_OUT=""
SECRET_PREFIX="FTP"
TARGET_MARKER='_astro/\?'
PORTAL_ID=""
FORCE_FULL_FLAG="${FORCE_FULL:-false}"
FOREIGN_PATTERNS=()

usage() {
	cat >&2 <<'EOF'
Usage: scripts/deploy-upload.sh --check-secrets [--secret-prefix <PREFIX>]
       scripts/deploy-upload.sh --dist <dir> --work-dir <dir> [--local-manifest <file>]
                                [--stage-dir <dir>] [--planner <path>]
                                [--github-output <file>] [--secret-prefix <PREFIX>]
                                [--marker <regex>] [--portal-id <id>]
                                [--foreign <regex>]... [--full]
EOF
	exit 2
}

while [ "$#" -gt 0 ]; do
	case "$1" in
		--check-secrets)
			CHECK_SECRETS_ONLY=1
			shift
			;;
		--dist)
			[ "$#" -ge 2 ] || usage
			DIST_DIR="$2"
			shift 2
			;;
		--local-manifest)
			[ "$#" -ge 2 ] || usage
			LOCAL_MANIFEST="$2"
			EXPLICIT_LOCAL_MANIFEST=1
			shift 2
			;;
		--stage-dir)
			[ "$#" -ge 2 ] || usage
			STAGE_DIR="$2"
			shift 2
			;;
		--work-dir)
			[ "$#" -ge 2 ] || usage
			WORK_DIR="$2"
			shift 2
			;;
		--planner)
			[ "$#" -ge 2 ] || usage
			PLANNER="$2"
			shift 2
			;;
		--github-output)
			[ "$#" -ge 2 ] || usage
			GITHUB_OUT="$2"
			shift 2
			;;
		--secret-prefix)
			[ "$#" -ge 2 ] || usage
			SECRET_PREFIX="$2"
			shift 2
			;;
		--marker)
			[ "$#" -ge 2 ] || usage
			TARGET_MARKER="$2"
			shift 2
			;;
		--portal-id)
			[ "$#" -ge 2 ] || usage
			PORTAL_ID="$2"
			shift 2
			;;
		--foreign)
			[ "$#" -ge 2 ] || usage
			FOREIGN_PATTERNS+=("$2")
			shift 2
			;;
		--full)
			FORCE_FULL_FLAG="true"
			shift
			;;
		-h|--help)
			usage
			;;
		*)
			echo "Unknown argument: $1" >&2
			usage
			;;
	esac
done

host_secret="${SECRET_PREFIX}_HOST"
user_secret="${SECRET_PREFIX}_USER"
pass_secret="${SECRET_PREFIX}_PASSWORD"

check_required_secrets() {
	local missing=0
	if [ -z "${FTP_HOST:-}" ]; then
		echo "Repository secret ${host_secret} is not set." >&2
		missing=1
	fi
	if [ -z "${FTP_USER:-}" ]; then
		echo "Repository secret ${user_secret} is not set." >&2
		missing=1
	fi
	if [ -z "${FTP_PASSWORD:-}" ]; then
		echo "Repository secret ${pass_secret} is not set." >&2
		missing=1
	fi
	if [ "$missing" -ne 0 ]; then
		exit 1
	fi
	# Refuse anything other than a single-line bare host name before it reaches lftp.
	if [[ ! "${FTP_HOST}" =~ ^[A-Za-z0-9.-]+$ ]]; then
		echo "${host_secret} is not a bare host name (no ftp://, no path, no spaces, no newlines)." >&2
		exit 1
	fi
}

check_required_secrets
if [ "$CHECK_SECRETS_ONLY" -eq 1 ]; then
	exit 0
fi

[ -n "$DIST_DIR" ] || usage
[ -n "$WORK_DIR" ] || usage
if [ ! -d "$DIST_DIR" ]; then
	echo "Built dist directory does not exist: $DIST_DIR" >&2
	exit 1
fi
if [ ! -f "$PLANNER" ]; then
	echo "Deploy planner script not found: $PLANNER" >&2
	exit 1
fi
for required_cmd in lftp node getent grep tee; do
	if ! command -v "$required_cmd" >/dev/null 2>&1; then
		echo "Missing required tool on PATH: $required_cmd" >&2
		exit 1
	fi
done

host="$FTP_HOST"
user="$FTP_USER"
export LFTP_PASSWORD="$FTP_PASSWORD"

if ! getent hosts "$host" >/dev/null; then
	echo "${host_secret} does not resolve to an address." >&2
	exit 1
fi

mkdir -p "$WORK_DIR"
if [ -n "$PORTAL_ID" ]; then
	if [[ ! "$PORTAL_ID" =~ ^[a-z0-9-]+$ ]]; then
		echo "Invalid --portal-id (expected [a-z0-9-]+): $PORTAL_ID" >&2
		exit 1
	fi
	if [ ! -f "${DIST_DIR}/.portal-id" ]; then
		echo "Built dist directory is missing .portal-id required for --portal-id ${PORTAL_ID}: ${DIST_DIR}" >&2
		exit 1
	fi
	local_portal_id="$(tr -d '\r\n' < "${DIST_DIR}/.portal-id")"
	if [ "$local_portal_id" != "$PORTAL_ID" ]; then
		echo "Built ${DIST_DIR}/.portal-id (${local_portal_id}) does not match --portal-id (${PORTAL_ID})." >&2
		exit 1
	fi
fi
if [ -z "$LOCAL_MANIFEST" ]; then
	LOCAL_MANIFEST="${WORK_DIR}/deploy-manifest.json"
fi
if [ -z "$STAGE_DIR" ]; then
	STAGE_DIR="${WORK_DIR}/upload-stage"
fi
foreign_args=()
for pat in "${FOREIGN_PATTERNS[@]}"; do
	if [ -z "$pat" ] || [[ "$pat" == *$'\n'* ]] || [[ "$pat" == *$'\r'* ]]; then
		echo "Invalid --foreign regex pattern." >&2
		exit 1
	fi
	foreign_args+=(--foreign "$pat")
done
if [ "$EXPLICIT_LOCAL_MANIFEST" -eq 0 ] || [ ! -f "$LOCAL_MANIFEST" ]; then
	node "$PLANNER" manifest "$DIST_DIR" "$LOCAL_MANIFEST" "${foreign_args[@]}"
fi

# TLS is required and the server certificate is verified: credentials are never
# sent to a host that cannot prove its name. Any failed command aborts lftp.
LFTP_SETTINGS='set ftp:ssl-force true; set ftp:ssl-protect-data true; set ssl:verify-certificate true; set dns:max-retries 2; set dns:fatal-timeout 30; set net:max-retries 2; set net:timeout 20; set net:reconnect-interval-base 5; set cmd:fail-exit true'

ftp() {
	lftp --env-password -u "$user" -e "$LFTP_SETTINGS; $1; bye" "$host"
}

matches_foreign_pattern() {
	local candidate="$1"
	local pat
	for pat in "${FOREIGN_PATTERNS[@]}"; do
		if grep -Eq "$pat" <<<"$candidate"; then
			return 0
		fi
	done
	return 1
}

is_foreign_ancestor_dir() {
	local dir_with_slash="$1"
	local pat body prefix seg count i
	local -a segs
	for pat in "${FOREIGN_PATTERNS[@]}"; do
		[[ "$pat" == ^* ]] || continue
		body="${pat#^}"
		prefix=""
		IFS='/' read -ra segs <<<"$body"
		count="${#segs[@]}"
		for ((i = 0; i < count - 1; i++)); do
			seg="${segs[$i]}"
			[[ "$seg" =~ ^[A-Za-z0-9._-]+$ ]] || break
			prefix="${prefix}${seg}/"
			if [ "$prefix" = "$dir_with_slash" ]; then
				return 0
			fi
		done
	done
	return 1
}

folder_holds_only_foreign_entries() {
	local rel_prefix="$1"
	local list_text="$2"
	local entry clean full_rel sub_listing
	while IFS= read -r entry; do
		[ -n "$entry" ] || continue
		clean="${entry#./}"
		if [ -n "$rel_prefix" ]; then
			clean="${clean#"$rel_prefix"}"
		fi
		case "$clean" in
			""|"."|"./"|".."|"../") continue ;;
		esac
		full_rel="${rel_prefix}${clean}"
		if matches_foreign_pattern "$full_rel"; then
			continue
		fi
		if [[ "$clean" == */ ]] && is_foreign_ancestor_dir "$full_rel"; then
			# The caller tests this function in an `if`, where `set -e` is off: an
			# unreadable folder would pass for an empty one and be mirrored over.
			if ! sub_listing="$(ftp "cls -1 './${full_rel%/}'")"; then
				echo "Could not list ./${full_rel%/} in the target folder; aborting without modifying the webspace." >&2
				exit 1
			fi
			if ! folder_holds_only_foreign_entries "$full_rel" "$sub_listing"; then
				return 1
			fi
			continue
		fi
		return 1
	done <<<"$list_text"
	return 0
}

# Read the whole directory listing before matching so pipefail cannot turn a
# broken pipe from grep -q into a false negative.
listing="$(ftp "cls -1")"
# Nothing but the host placeholder page index.htm (a fresh All-Inkl webspace),
# or nothing but .portal-id (a first upload that broke off right after it, on a
# server that lists dotfiles), or nothing but --foreign paths (when another
# upload such as the calendar feeds runs first), is an empty folder. Whose
# .portal-id it is is still checked below.
id_listed=0
content="$listing"
if [ -n "$PORTAL_ID" ] && grep -qx '\.portal-id' <<<"$listing"; then
	id_listed=1
	content="$(grep -vx '\.portal-id' <<<"$listing" || true)"
fi
if [ "$content" = "index.htm" ]; then
	content=""
elif [ -n "$content" ] && [ "${#FOREIGN_PATTERNS[@]}" -gt 0 ] && ! grep -qx "$TARGET_MARKER" <<<"$content"; then
	content_no_placeholder="$(grep -vx 'index\.htm' <<<"$content" || true)"
	if [ -z "$content_no_placeholder" ] || folder_holds_only_foreign_entries "" "$content_no_placeholder"; then
		content=""
	fi
fi
remote_was_empty=0
if [ -z "$content" ]; then
	remote_was_empty=1
fi
if [ -n "$content" ] && ! grep -qx "$TARGET_MARKER" <<<"$content"; then
	echo "The target folder is not empty and holds no expected portal marker (${TARGET_MARKER}): refusing to mirror over it." >&2
	printf '%s\n' "$listing" | head -20 >&2
	exit 1
fi
if { [ -n "$content" ] || [ "$id_listed" -eq 1 ]; } && [ -n "$PORTAL_ID" ]; then
	remote_portal_file="${WORK_DIR}/remote-portal-id"
	portal_err_file="${WORK_DIR}/remote-portal-id.err"
	rm -f "$remote_portal_file" "$portal_err_file"
	if ! ftp "get ./.portal-id -o '$remote_portal_file'" >/dev/null 2>"$portal_err_file" || [ ! -f "$remote_portal_file" ]; then
		if ! all_listing="$(ftp "set ftp:list-options -a; cls -1a")"; then
			echo "Failed to download ./.portal-id and failed to list target folder; aborting without modifying the webspace." >&2
			cat "$portal_err_file" >&2
			exit 1
		fi
		if grep -qx '\.portal-id' <<<"$all_listing"; then
			echo "Failed to download ./.portal-id from target folder; aborting without modifying the webspace." >&2
			cat "$portal_err_file" >&2
			exit 1
		fi
		echo "The target folder is not empty and holds no ./.portal-id matching portal '${PORTAL_ID}': refusing to overwrite another portal's webspace." >&2
		exit 1
	fi
	remote_portal_id="$(tr -d '\r\n' < "$remote_portal_file")"
	rm -f "$remote_portal_file" "$portal_err_file"
	if [ "$remote_portal_id" != "$PORTAL_ID" ]; then
		echo "The target folder belongs to portal '${remote_portal_id}', not '${PORTAL_ID}': refusing to mirror over it." >&2
		exit 1
	fi
fi

remote_manifest="${WORK_DIR}/remote-deploy-manifest.json"
plan_env="${WORK_DIR}/deploy-plan.env"
lftp_script="${WORK_DIR}/deploy-upload.lftp"
lftp_log="${WORK_DIR}/deploy-upload.log"
rm -f "$remote_manifest" "$plan_env" "$lftp_script" "$lftp_log"

plan_args=(
	plan
	--dist "$DIST_DIR"
	--local-manifest "$LOCAL_MANIFEST"
	--stage-dir "$STAGE_DIR"
	--lftp-out "$lftp_script"
	--plan-env "$plan_env"
)
if [ -n "$GITHUB_OUT" ]; then
	plan_args+=(--github-output "$GITHUB_OUT")
fi
if [ "$FORCE_FULL_FLAG" = "true" ]; then
	plan_args+=(--full)
fi
if [ "${#foreign_args[@]}" -gt 0 ]; then
	plan_args+=("${foreign_args[@]}")
fi

if ftp "get ./.deploy-manifest.json -o '$remote_manifest'" && [ -f "$remote_manifest" ]; then
	plan_args+=(--remote-manifest "$remote_manifest" --remote-manifest-exists)
else
	rm -f "$remote_manifest"
	all_listing="$(ftp "set ftp:list-options -a; cls -1a")"
	if grep -qx '\.deploy-manifest\.json' <<<"$all_listing"; then
		echo "Warning: ./.deploy-manifest.json is present on the webspace but could not be downloaded; falling back to full upload and strict removal." >&2
		plan_args+=(--remote-manifest-exists)
	else
		echo "Note: ./.deploy-manifest.json could not be downloaded and was not listed by cls -1a; treating as no remote list and running full upload." >&2
	fi
fi

node "$PLANNER" "${plan_args[@]}"

PLAN_MODE=""
PLAN_SENT="0"
PLAN_NO_OP="false"
# shellcheck source=/dev/null
source "$plan_env"

if [ "$PLAN_NO_OP" = "true" ]; then
	echo "Remote webspace already matches ${DIST_DIR}; nothing to upload or delete."
	exit 0
fi

if [ -n "$GITHUB_OUT" ]; then
	echo "started=true" >> "$GITHUB_OUT"
fi

# On an empty (or placeholder-only) folder, write .portal-id first so an
# interrupted initial upload still identifies the folder on the next run.
if [ "$remote_was_empty" -eq 1 ] && [ -n "$PORTAL_ID" ]; then
	ftp "put '${DIST_DIR%/}/.portal-id' -o './.portal-id'"
fi

ftp "source '$lftp_script'" 2>&1 | tee "$lftp_log"

if [ "$PLAN_MODE" = "full" ]; then
	finish_args=(finish-full --sent "$PLAN_SENT" --lftp-log "$lftp_log")
	if [ -n "$GITHUB_OUT" ]; then
		finish_args+=(--github-output "$GITHUB_OUT")
	fi
	node "$PLANNER" "${finish_args[@]}"
fi
