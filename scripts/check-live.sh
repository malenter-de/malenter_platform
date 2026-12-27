#!/usr/bin/env bash
# End-to-end live verification for a deployed static budget portal.
# Used both as the post-deploy smoke test (.github/workflows/haushalt.yml) and
# as the daily scheduled health check (.github/workflows/live.yml).
#
# Usage:
#   scripts/check-live.sh <base-url> [expected-label]
#   scripts/check-live.sh --instance <instance-toml-or-dir> [--label <label>]
#                         [--population <label>] [--finance-stats <label>]
#                         [--http-url <http-url>]
#   scripts/check-live.sh <base-url> [--label <label>] [--population <label>]
#                         [--finance-stats <label>] [--http-url <http-url>]
#
# Environment overrides (mainly for fast local HTTP tests):
#   LIVE_CHECK_TIMEOUT       per-request timeout in seconds (default: 30)
#   LIVE_CHECK_RETRY_PAUSE   pause between retry attempts in seconds (default: 2;
#                            10 and 60 times that when the host gives no answer:
#                            it has stayed silent for more than a minute)
#   LIVE_CHECK_MAX_DURATION  overall time budget in seconds (default: 480, below
#                            the 10-minute workflow timeout so the summary always prints)
#
# Every request runs sequentially (never in parallel) with up to 3 attempts, and
# the sitemap sample shares one connection: shared hosting stops answering an
# address that opens some 60 connections in a row. All failures are
# collected and reported before exiting 1.
set -uo pipefail

TIMEOUT="${LIVE_CHECK_TIMEOUT:-30}"
RETRY_PAUSE="${LIVE_CHECK_RETRY_PAUSE:-2}"
MAX_DURATION="${LIVE_CHECK_MAX_DURATION:-480}"
MAX_ATTEMPTS=3
CERT_MIN_SECONDS=$((14 * 86400))
SITEMAP_SAMPLE_SIZE=40
DEADLINE_REPORTED=0

BASE_URL=""
INSTANCE_PATH=""
EXPECTED_LABEL=""
EXPECTED_POP_LABEL=""
EXPECTED_FS_LABEL=""
HTTP_CHECK_URL=""

usage() {
	cat >&2 <<'EOF'
Usage: scripts/check-live.sh <base-url> [expected-label]
       scripts/check-live.sh --instance <instance-toml-or-dir> [--label <label>] [--population <label>] [--finance-stats <label>] [--http-url <url>]
       scripts/check-live.sh <base-url> [--label <label>] [--population <label>] [--finance-stats <label>] [--http-url <url>]
EOF
	exit 2
}

read_site_from_instance() {
	local target="$1"
	if [ -d "$target" ]; then
		target="${target%/}/instance.toml"
	fi
	if [ ! -f "$target" ]; then
		echo "Instance file not found: $target" >&2
		exit 2
	fi
	if ! command -v python3 >/dev/null 2>&1; then
		echo "Missing required tool: python3 (needed to read [portal].site from $target)" >&2
		exit 2
	fi
	python3 - "$target" <<'PY'
import sys
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

path = Path(sys.argv[1])
data = tomllib.loads(path.read_text(encoding="utf-8"))
portal = data.get("portal")
if not isinstance(portal, dict):
    sys.stderr.write(f"{path}: missing required [portal] table\n")
    sys.exit(2)
site = portal.get("site")
if not isinstance(site, str) or not site.strip():
    sys.stderr.write(f"{path}: missing required [portal] entry \"portal.site\"\n")
    sys.exit(2)
site = site.strip().rstrip("/")
parsed = urlsplit(site)
if parsed.scheme not in {"http", "https"} or not parsed.netloc:
    sys.stderr.write(f"{path}: invalid URL in \"portal.site\": {site!r}\n")
    sys.exit(2)
print(site)
PY
}

while [ "$#" -gt 0 ]; do
	case "$1" in
		--instance)
			[ "$#" -ge 2 ] || usage
			INSTANCE_PATH="$2"
			shift 2
			;;
		--label)
			[ "$#" -ge 2 ] || usage
			EXPECTED_LABEL="$2"
			shift 2
			;;
		--population)
			[ "$#" -ge 2 ] || usage
			EXPECTED_POP_LABEL="$2"
			shift 2
			;;
		--finance-stats)
			[ "$#" -ge 2 ] || usage
			EXPECTED_FS_LABEL="$2"
			shift 2
			;;
		--http-url)
			[ "$#" -ge 2 ] || usage
			HTTP_CHECK_URL="$2"
			shift 2
			;;
		-h|--help)
			usage
			;;
		-*)
			echo "Unknown option: $1" >&2
			usage
			;;
		*)
			if [ -z "$BASE_URL" ]; then
				BASE_URL="$1"
			elif [ -z "$EXPECTED_LABEL" ]; then
				EXPECTED_LABEL="$1"
			else
				usage
			fi
			shift
			;;
	esac
done

if [ -z "$BASE_URL" ] && [ -n "$INSTANCE_PATH" ]; then
	BASE_URL="$(read_site_from_instance "$INSTANCE_PATH")" || exit 2
fi

[ -n "$BASE_URL" ] || usage
BASE_URL="${BASE_URL%/}"

for required_cmd in curl openssl timeout awk grep sed; do
	if ! command -v "$required_cmd" >/dev/null 2>&1; then
		echo "Missing required tool: $required_cmd" >&2
		exit 2
	fi
done

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

FAILURES=()
PASS_COUNT=0

pass() {
	PASS_COUNT=$((PASS_COUNT + 1))
	printf '[OK]   %s\n' "$1"
}

fail() {
	FAILURES+=("$1")
	printf '[FAIL] %s\n' "$1" >&2
}

skip() {
	printf '[SKIP] %s\n' "$1"
}

budget_exceeded() {
	if [ "$SECONDS" -ge "$MAX_DURATION" ]; then
		if [ "$DEADLINE_REPORTED" -eq 0 ]; then
			DEADLINE_REPORTED=1
			fail "Overall time budget (${MAX_DURATION}s) exceeded; stopping remaining requests"
		fi
		return 0
	fi
	return 1
}

effective_timeout() {
	local rem=$((MAX_DURATION - SECONDS))
	if [ "$rem" -le 0 ]; then
		printf '0\n'
		return
	fi
	awk -v t="$TIMEOUT" -v r="$rem" 'BEGIN { print (t + 0 < r + 0) ? t : r }'
}

# An error page is asked for again soon. A host that does not answer at all has
# stopped talking to this address for a minute or so: wait that out (20 s, then
# 40 s at the default pause) instead of reporting a page that is there.
retry_pause() {
	local status="$1" attempt="$2" factor=1
	[ "$status" = "000" ] && factor=$((attempt == 1 ? 10 : 60))
	awk -v p="$RETRY_PAUSE" -v f="$factor" 'BEGIN { print p * f }'
}

# Fetch a URL sequentially with timeout and up to MAX_ATTEMPTS retries.
# Sets global FETCH_STATUS to the HTTP code (or 000 on transport error).
FETCH_STATUS="000"
fetch_url() {
	local url="$1"
	local hdr_file="$2"
	local body_file="$3"
	shift 3

	local attempt=1
	local status="000"
	local rc=0
	local req_timeout=""

	while [ "$attempt" -le "$MAX_ATTEMPTS" ]; do
		: >"$hdr_file"
		: >"$body_file"
		if budget_exceeded; then
			FETCH_STATUS="000"
			return 1
		fi
		req_timeout="$(effective_timeout)"
		if [ "$req_timeout" = "0" ]; then
			budget_exceeded || true
			FETCH_STATUS="000"
			return 1
		fi
		rc=0
		status="$(curl -sS --connect-timeout 10 --max-time "$req_timeout" \
			-D "$hdr_file" -o "$body_file" -w '%{http_code}' "$@" "$url" 2>/dev/null)" || rc=$?
		if [ "$rc" -eq 0 ] && [ "$status" != "000" ] && [ "$status" != "429" ] && [[ ! "$status" =~ ^5[0-9][0-9]$ ]]; then
			FETCH_STATUS="$status"
			return 0
		fi
		if [ "$attempt" -lt "$MAX_ATTEMPTS" ] && [ "$RETRY_PAUSE" != "0" ]; then
			if budget_exceeded; then
				FETCH_STATUS="000"
				return 1
			fi
			sleep "$(retry_pause "$status" "$attempt")"
		fi
		attempt=$((attempt + 1))
	done

	FETCH_STATUS="$status"
	return 1
}

# Ask for many URLs over one kept-alive connection; sets BATCH_STATUS[url].
# A URL without an entry got no answer and is left to fetch_url.
declare -A BATCH_STATUS=()
fetch_batch() {
	local cfg="$TMP_DIR/batch.cfg"
	local url status limit
	limit=$((MAX_DURATION - SECONDS))
	[ "$limit" -gt 0 ] || return 0
	[ "$limit" -le 120 ] || limit=120
	: >"$cfg"
	for url in "$@"; do
		printf 'url = "%s"\noutput = "/dev/null"\n' "$url" >>"$cfg"
	done
	while read -r status url; do
		BATCH_STATUS["$url"]="$status"
	done < <(timeout "$limit" curl -sS --compressed --connect-timeout 10 --max-time "$(effective_timeout)" \
		-w '%{http_code} %{url}\n' -K "$cfg" 2>/dev/null)
}

# Fetch the leaf TLS certificate with per-attempt timeout and up to MAX_ATTEMPTS retries.
fetch_tls_cert() {
	local host="$1"
	local port="$2"
	local cert_file="$3"
	local raw_file="$TMP_DIR/tls_raw.txt"
	local attempt=1
	local req_timeout=""

	while [ "$attempt" -le "$MAX_ATTEMPTS" ]; do
		: >"$cert_file"
		: >"$raw_file"
		if budget_exceeded; then
			return 1
		fi
		req_timeout="$(effective_timeout)"
		if [ "$req_timeout" = "0" ]; then
			budget_exceeded || true
			return 1
		fi
		timeout "$req_timeout" openssl s_client -servername "$host" -connect "${host}:${port}" \
			</dev/null >"$raw_file" 2>/dev/null || true
		if openssl x509 -in "$raw_file" >"$cert_file" 2>/dev/null && [ -s "$cert_file" ]; then
			return 0
		fi
		if [ "$attempt" -lt "$MAX_ATTEMPTS" ] && [ "$RETRY_PAUSE" != "0" ]; then
			if budget_exceeded; then
				return 1
			fi
			sleep "$RETRY_PAUSE"
		fi
		attempt=$((attempt + 1))
	done

	return 1
}

# Read a response header from the last HTTP response block in hdr_file (case-insensitive).
get_header() {
	local hdr_file="$1"
	local want_name="$2"
	tr -d '\r' <"$hdr_file" | awk -v key="${want_name,,}" '
		/^HTTP\// { val = ""; next }
		{
			colon = index($0, ":")
			if (colon > 0) {
				name = tolower(substr($0, 1, colon - 1))
				if (name == key) {
					v = substr($0, colon + 1)
					sub(/^[ \t]+/, "", v)
					sub(/[ \t]+$/, "", v)
					val = v
				}
			}
		}
		END { print val }
	'
}

# Extract the budget release label from <section ... data-release-section> on /daten/ or /en/data/.
extract_release_label() {
	local body_file="$1"
	awk '
		{ gsub(/\r/, ""); doc = (NR == 1 ? $0 : doc " " $0) }
		END {
			if (match(doc, /<section[^>]*data-release-section[^>]*>.*<\/section>/)) {
				seg = substr(doc, RSTART, RLENGTH)
				sub(/<\/section>.*/, "", seg)
				if (match(seg, /[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+/)) {
					print substr(seg, RSTART, RLENGTH)
				}
			}
		}
	' "$body_file"
}

# Verify a fixed /daten/.../aktuell/... address against its labelled counterpart:
# HTTP 200 (never a redirect), identical body, matching Content-Type (UTF-8),
# CORS *, short Cache-Control (1..3600 s, never immutable), and common headers.
check_latest_alias() {
	local latest_path="$1"
	local labelled_path="$2"
	local labelled_hdr="$3"
	local labelled_body="$4"

	local hdr_file="$TMP_DIR/latest_$(printf '%s' "$latest_path" | tr '/.' '__').hdr"
	local body_file="$TMP_DIR/latest_$(printf '%s' "$latest_path" | tr '/.' '__').body"

	fetch_url "${BASE_URL}${latest_path}" "$hdr_file" "$body_file" --compressed || true
	if [ "$FETCH_STATUS" != "200" ]; then
		fail "GET $latest_path expected 200 (internal rewrite, no redirect), got $FETCH_STATUS"
		return
	fi
	pass "GET $latest_path -> 200"

	if [ -s "$labelled_body" ]; then
		if cmp -s "$labelled_body" "$body_file"; then
			pass "$latest_path: body matches $labelled_path"
		else
			fail "$latest_path: body differs from $labelled_path"
		fi
	fi

	check_common_headers "latest $latest_path" "$hdr_file"

	local latest_ct labelled_ct latest_cors latest_cc max_age
	latest_ct="$(get_header "$hdr_file" "Content-Type")"
	labelled_ct="$(get_header "$labelled_hdr" "Content-Type")"
	latest_cors="$(get_header "$hdr_file" "Access-Control-Allow-Origin")"
	latest_cc="$(get_header "$hdr_file" "Cache-Control")"

	if [ -n "$labelled_ct" ] && [ "${latest_ct,,}" = "${labelled_ct,,}" ] && [[ "${latest_ct,,}" == *"utf-8"* ]]; then
		pass "$latest_path: Content-Type matches $labelled_path ($latest_ct)"
	else
		fail "$latest_path: Content-Type expected '${labelled_ct:-<utf-8>}', got '${latest_ct:-<missing>}'"
	fi

	if [ "$latest_cors" = "*" ]; then
		pass "$latest_path: Access-Control-Allow-Origin *"
	else
		fail "$latest_path: Access-Control-Allow-Origin expected '*', got '${latest_cors:-<missing>}'"
	fi

	max_age="$(printf '%s\n' "${latest_cc,,}" | grep -oE 'max-age=[0-9]+' | head -n 1 | cut -d= -f2 || true)"
	if [[ "${latest_cc,,}" != *"immutable"* ]] && [ -n "$max_age" ] && [ "$max_age" -gt 0 ] && [ "$max_age" -le 3600 ]; then
		pass "$latest_path: short Cache-Control ($latest_cc)"
	else
		fail "$latest_path: Cache-Control expected short max-age (1..3600) without immutable, got '${latest_cc:-<missing>}'"
	fi
}

# Extract the newest 4-digit fiscal year from the page's plan-years navigation.
extract_newest_year() {
	local body_file="$1"
	grep -oE '<nav[^>]*class="plan-years[^"]*"[^>]*>.*</nav>' "$body_file" \
		| awk '{
			sub(/<\/nav>.*/, "")
			print
		}' \
		| grep -oE 'href="/[0-9]{4}/"' \
		| grep -oE '[0-9]{4}' \
		| sort -nr \
		| head -n 1 || true
}

# Check all common Requirement 1 security headers and (for compressible types) compression on a response.
check_common_headers() {
	local label="$1"
	local hdr_file="$2"
	local require_compression="${3:-yes}"

	local hsts xcto refp perm csp enc
	hsts="$(get_header "$hdr_file" "Strict-Transport-Security")"
	xcto="$(get_header "$hdr_file" "X-Content-Type-Options")"
	refp="$(get_header "$hdr_file" "Referrer-Policy")"
	perm="$(get_header "$hdr_file" "Permissions-Policy")"
	csp="$(get_header "$hdr_file" "Content-Security-Policy")"
	enc="$(get_header "$hdr_file" "Content-Encoding")"

	if [[ "$hsts" == *"max-age=31536000"* ]] && [[ "${hsts,,}" != *"includesubdomains"* ]] && [[ "${hsts,,}" != *"preload"* ]]; then
		pass "$label: Strict-Transport-Security ($hsts)"
	else
		fail "$label: Strict-Transport-Security expected max-age=31536000 without includeSubDomains/preload, got '${hsts:-<missing>}'"
	fi

	if [ "${xcto,,}" = "nosniff" ]; then
		pass "$label: X-Content-Type-Options nosniff"
	else
		fail "$label: X-Content-Type-Options expected nosniff, got '${xcto:-<missing>}'"
	fi

	if [ "${refp,,}" = "strict-origin-when-cross-origin" ]; then
		pass "$label: Referrer-Policy strict-origin-when-cross-origin"
	else
		fail "$label: Referrer-Policy expected strict-origin-when-cross-origin, got '${refp:-<missing>}'"
	fi

	if [[ "$perm" == *"camera=()"* ]] && [[ "$perm" == *"geolocation=()"* ]] && [[ "$perm" == *"microphone=()"* ]]; then
		pass "$label: Permissions-Policy ($perm)"
	else
		fail "$label: Permissions-Policy missing camera/geolocation/microphone restrictions, got '${perm:-<missing>}'"
	fi

	local script_src=""
	script_src="$(printf '%s\n' "$csp" | tr ';' '\n' | awk '/^[ \t]*script-src[ \t]/ { print; exit }')"
	if [[ "$csp" == *"default-src 'self'"* ]] \
		&& [[ "$script_src" == *"script-src 'self'"* ]] \
		&& [[ "$script_src" == *"'sha256-"* ]] \
		&& [[ "$script_src" != *"'unsafe-inline'"* ]] \
		&& [[ "$csp" == *"object-src 'none'"* ]] \
		&& [[ "$csp" == *"frame-ancestors 'none'"* ]]; then
		pass "$label: Content-Security-Policy present with script hashes"
	else
		fail "$label: Content-Security-Policy invalid or missing required directives: '${csp:-<missing>}'"
	fi

	if [ "$require_compression" = "yes" ]; then
		if [[ "${enc,,}" =~ (gzip|br|deflate) ]]; then
			pass "$label: Content-Encoding ($enc)"
		else
			fail "$label: Content-Encoding expected compressed response (gzip/br/deflate), got '${enc:-<missing>}'"
		fi
	fi
}

# Verify that every executable inline <script> in body_file is allowed by a
# matching 'sha256-...' hash inside the response's Content-Security-Policy.
check_page_csp_hashes() {
	local label="$1"
	local hdr_file="$2"
	local body_file="$3"

	local csp script_src
	csp="$(get_header "$hdr_file" "Content-Security-Policy")"
	script_src="$(printf '%s\n' "$csp" | tr ';' '\n' | awk '/^[ \t]*script-src[ \t]/ { print; exit }')"

	local script_dir="$TMP_DIR/inline_scripts"
	rm -rf "$script_dir"
	mkdir -p "$script_dir"

	awk -v outdir="$script_dir" '
		{ gsub(/\r/, ""); doc = (NR == 1 ? $0 : doc "\n" $0) }
		END {
			n = 0
			rest = doc
			while (match(rest, /<[Ss][Cc][Rr][Ii][Pp][Tt]([ \t\r\n][^>]*)?>/)) {
				tag = substr(rest, RSTART, RLENGTH)
				after = substr(rest, RSTART + RLENGTH)
				end_pos = match(after, /<\/[Ss][Cc][Rr][Ii][Pp][Tt][ \t\r\n]*>/)
				if (!end_pos) break
				body = substr(after, 1, RSTART - 1)
				rest = substr(after, RSTART + RLENGTH)
				low = tolower(tag)
				if (low ~ /[ \t\r\n]src[ \t\r\n]*=/) continue
				type = ""
				if (match(low, /[ \t\r\n]type[ \t\r\n]*=[ \t\r\n]*("[^"]*"|\047[^\047]*\047|[^ \t\r\n>]+)/)) {
					t = substr(low, RSTART, RLENGTH)
					sub(/^[ \t\r\n]*type[ \t\r\n]*=[ \t\r\n]*/, "", t)
					gsub(/^["\047]|["\047]$/, "", t)
					type = t
				}
				if (type != "" && type != "module" && type != "text/javascript" && type != "application/javascript") continue
				if (length(body) == 0) continue
				n++
				f = sprintf("%s/s_%03d.js", outdir, n)
				printf "%s", body > f
				close(f)
			}
		}
	' "$body_file"

	local count=0
	local missing=0
	local f digest token
	for f in "$script_dir"/s_*.js; do
		[ -f "$f" ] || continue
		count=$((count + 1))
		digest="$(openssl dgst -sha256 -binary "$f" | openssl base64 -A)"
		token="'sha256-${digest}'"
		if [[ "$script_src" != *"$token"* ]]; then
			fail "$label: Content-Security-Policy script-src missing hash $token for live inline script"
			missing=$((missing + 1))
		fi
	done

	if [ "$count" -gt 0 ] && [ "$missing" -eq 0 ]; then
		pass "$label: Content-Security-Policy script-src matches all $count inline script hash(es)"
	fi
}

# Extract links as "<group>\t<href>\t<text>" from <ul aria-labelledby="foot-project">
# and any accessibility / Barrierefreiheit link anywhere inside <nav id="footer-nav">.
extract_footer_links() {
	local body_file="$1"
	awk '
		{ gsub(/\r/, ""); doc = (NR == 1 ? $0 : doc " " $0) }
		END {
			# 1. Every link in <ul aria-labelledby="foot-project">...</ul>
			if (match(doc, /<ul[^>]*aria-labelledby="foot-project"[^>]*>.*<\/ul>/)) {
				seg = substr(doc, RSTART, RLENGTH)
				sub(/<\/ul>.*/, "", seg)
				while (match(seg, /<a[^>]*href="[^"]+"[^>]*>[^<]*<\/a>/)) {
					tag = substr(seg, RSTART, RLENGTH)
					seg = substr(seg, RSTART + RLENGTH)
					if (match(tag, /href="[^"]+"/)) {
						h = substr(tag, RSTART + 6, RLENGTH - 7)
						txt = tag
						sub(/^<a[^>]*>/, "", txt)
						sub(/<\/a>$/, "", txt)
						gsub(/[\t\r\n]+/, " ", txt)
						printf "foot-project\t%s\t%s\n", h, txt
					}
				}
			}
			# 2. Any accessibility / Barrierefreiheit link anywhere inside footer-nav
			if (match(doc, /<nav[^>]*id="footer-nav"[^>]*>.*<\/nav>/)) {
				nav = substr(doc, RSTART, RLENGTH)
				sub(/<\/nav>.*/, "", nav)
				while (match(nav, /<a[^>]*href="[^"]+"[^>]*>[^<]*<\/a>/)) {
					tag = substr(nav, RSTART, RLENGTH)
					nav = substr(nav, RSTART + RLENGTH)
					low = tolower(tag)
					if (index(low, "barrierefrei") > 0 || index(low, "accessibility") > 0) {
						if (match(tag, /href="[^"]+"/)) {
							h = substr(tag, RSTART + 6, RLENGTH - 7)
							txt = tag
							sub(/^<a[^>]*>/, "", txt)
							sub(/<\/a>$/, "", txt)
							gsub(/[\t\r\n]+/, " ", txt)
							printf "a11y\t%s\t%s\n", h, txt
						}
					}
				}
			}
		}
	' "$body_file"
}

echo "=== Live check: $BASE_URL ==="

# 1. Start page and key pages: HTTP 200 and one consistent release label.
HOME_HDR="$TMP_DIR/home.hdr"
HOME_BODY="$TMP_DIR/home.html"
fetch_url "$BASE_URL/" "$HOME_HDR" "$HOME_BODY" --compressed || true
if [ "$FETCH_STATUS" = "200" ]; then
	pass "GET / -> 200"
else
	fail "GET / expected 200, got $FETCH_STATUS"
fi

NEWEST_YEAR="$(extract_newest_year "$HOME_BODY")"
if [ -n "$NEWEST_YEAR" ]; then
	pass "Discovered newest fiscal year from /: $NEWEST_YEAR"
else
	fail "Could not discover newest fiscal year from / plan-years navigation"
fi

KEY_PATHS=("/" "/en/" "/daten/" "/en/data/" "/methode/" "/ki-fragen/" "/en/ask-ai/")
if [ -n "$NEWEST_YEAR" ]; then
	KEY_PATHS+=("/${NEWEST_YEAR}/")
fi

ACTIVE_LABEL="$EXPECTED_LABEL"
EN_BODY="$TMP_DIR/en.html"
DATEN_HDR="$TMP_DIR/daten.hdr"
DATEN_BODY="$TMP_DIR/daten.html"
: >"$EN_BODY"
: >"$DATEN_HDR"
: >"$DATEN_BODY"

for p in "${KEY_PATHS[@]}"; do
	hdr="$TMP_DIR/page_$(printf '%s' "$p" | tr '/' '_').hdr"
	body="$TMP_DIR/page_$(printf '%s' "$p" | tr '/' '_').html"
	if [ "$p" = "/" ]; then
		hdr="$HOME_HDR"
		body="$HOME_BODY"
		status="$FETCH_STATUS"
	else
		fetch_url "${BASE_URL}${p}" "$hdr" "$body" --compressed || true
		status="$FETCH_STATUS"
		if [ "$status" = "200" ]; then
			pass "GET $p -> 200"
		else
			fail "GET $p expected 200, got $status"
		fi
	fi

	if [ "$p" = "/en/" ]; then
		cp "$body" "$EN_BODY"
	elif [ "$p" = "/daten/" ]; then
		cp "$hdr" "$DATEN_HDR"
		cp "$body" "$DATEN_BODY"
	fi

	if [ "$status" = "200" ] && { [ "$p" = "/daten/" ] || [ "$p" = "/en/data/" ]; }; then
		found_label="$(extract_release_label "$body")"
		if [ -z "$found_label" ]; then
			fail "Page $p carries no release label in data-release-section"
		else
			if [ -z "$ACTIVE_LABEL" ]; then
				ACTIVE_LABEL="$found_label"
			fi
			if [ "$found_label" = "$ACTIVE_LABEL" ]; then
				pass "Page $p carries release label $found_label"
			else
				fail "Page $p carries release label $found_label (expected $ACTIVE_LABEL)"
			fi
		fi
	fi
done

# 2. Release data files: labelled manifest.json / api/v1/budget.json and fixed /daten/aktuell/ equivalents.
DATA_HDR="$TMP_DIR/manifest.hdr"
DATA_BODY="$TMP_DIR/manifest.json"
: >"$DATA_HDR"
: >"$DATA_BODY"

if [ -n "$ACTIVE_LABEL" ]; then
	manifest_url="${BASE_URL}/daten/${ACTIVE_LABEL}/manifest.json"
	fetch_url "$manifest_url" "$DATA_HDR" "$DATA_BODY" --compressed || true
	if [ "$FETCH_STATUS" = "200" ] && grep -qF "$ACTIVE_LABEL" "$DATA_BODY"; then
		pass "GET /daten/${ACTIVE_LABEL}/manifest.json -> 200 with label"
	else
		fail "GET /daten/${ACTIVE_LABEL}/manifest.json failed (HTTP $FETCH_STATUS or missing label $ACTIVE_LABEL)"
	fi

	budget_hdr="$TMP_DIR/budget.hdr"
	budget_body="$TMP_DIR/budget.json"
	fetch_url "${BASE_URL}/daten/${ACTIVE_LABEL}/api/v1/budget.json" "$budget_hdr" "$budget_body" --compressed || true
	if [ "$FETCH_STATUS" = "200" ] && grep -qF "$ACTIVE_LABEL" "$budget_body"; then
		pass "GET /daten/${ACTIVE_LABEL}/api/v1/budget.json -> 200 with label"
	else
		fail "GET /daten/${ACTIVE_LABEL}/api/v1/budget.json failed (HTTP $FETCH_STATUS or missing label $ACTIVE_LABEL)"
	fi

	check_latest_alias "/daten/aktuell/manifest.json" "/daten/${ACTIVE_LABEL}/manifest.json" "$DATA_HDR" "$DATA_BODY"
	check_latest_alias "/daten/aktuell/api/v1/budget.json" "/daten/${ACTIVE_LABEL}/api/v1/budget.json" "$budget_hdr" "$budget_body"

	latest_404_hdr="$TMP_DIR/latest_404.hdr"
	latest_404_body="$TMP_DIR/latest_404.body"
	fetch_url "${BASE_URL}/daten/aktuell/diesen-pfad-gibt-es-nicht.json" "$latest_404_hdr" "$latest_404_body" --compressed || true
	if [ "$FETCH_STATUS" = "404" ]; then
		pass "GET /daten/aktuell/diesen-pfad-gibt-es-nicht.json -> 404"
	else
		fail "GET /daten/aktuell/diesen-pfad-gibt-es-nicht.json expected 404, got $FETCH_STATUS"
	fi
else
	fail "Could not determine active release label to check manifest.json and api/v1/budget.json"
fi

# 3. Population and finance statistics releases (explicit flags or auto-discovered from /daten/).
POP_LABEL="$EXPECTED_POP_LABEL"
if [ -z "$POP_LABEL" ] && [ -s "$DATEN_BODY" ]; then
	POP_LABEL="$(grep -oE '/daten/bevoelkerung/[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+/' "$DATEN_BODY" \
		| grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+' | head -n 1 || true)"
fi
if [ -n "$POP_LABEL" ]; then
	pop_hdr="$TMP_DIR/pop.hdr"
	pop_body="$TMP_DIR/pop.json"
	fetch_url "${BASE_URL}/daten/bevoelkerung/${POP_LABEL}/api/v1/population.json" "$pop_hdr" "$pop_body" --compressed || true
	if [ "$FETCH_STATUS" = "200" ] && grep -qF "$POP_LABEL" "$pop_body"; then
		pass "GET /daten/bevoelkerung/${POP_LABEL}/api/v1/population.json -> 200 with label"
	else
		fail "GET /daten/bevoelkerung/${POP_LABEL}/api/v1/population.json failed (HTTP $FETCH_STATUS or missing label $POP_LABEL)"
	fi
	check_latest_alias "/daten/bevoelkerung/aktuell/api/v1/population.json" "/daten/bevoelkerung/${POP_LABEL}/api/v1/population.json" "$pop_hdr" "$pop_body"
fi

FS_LABEL="$EXPECTED_FS_LABEL"
if [ -z "$FS_LABEL" ] && [ -s "$DATEN_BODY" ]; then
	FS_LABEL="$(grep -oE '/daten/finanzstatistik/[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+/' "$DATEN_BODY" \
		| grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+' | head -n 1 || true)"
fi
if [ -n "$FS_LABEL" ]; then
	fs_hdr="$TMP_DIR/fs.hdr"
	fs_body="$TMP_DIR/fs.json"
	fetch_url "${BASE_URL}/daten/finanzstatistik/${FS_LABEL}/api/v1/finance-stats.json" "$fs_hdr" "$fs_body" --compressed || true
	if [ "$FETCH_STATUS" = "200" ] && grep -qF "$FS_LABEL" "$fs_body"; then
		pass "GET /daten/finanzstatistik/${FS_LABEL}/api/v1/finance-stats.json -> 200 with label"
	else
		fail "GET /daten/finanzstatistik/${FS_LABEL}/api/v1/finance-stats.json failed (HTTP $FETCH_STATUS or missing label $FS_LABEL)"
	fi
	check_latest_alias "/daten/finanzstatistik/aktuell/api/v1/finance-stats.json" "/daten/finanzstatistik/${FS_LABEL}/api/v1/finance-stats.json" "$fs_hdr" "$fs_body"
fi

# 4. Unknown path answers 404 with the portal's own 404 page.
NOTFOUND_HDR="$TMP_DIR/404.hdr"
NOTFOUND_BODY="$TMP_DIR/404.html"
fetch_url "${BASE_URL}/diesen-pfad-gibt-es-nicht/" "$NOTFOUND_HDR" "$NOTFOUND_BODY" --compressed || true
if [ "$FETCH_STATUS" = "404" ] && grep -q 'plan-years' "$NOTFOUND_BODY"; then
	pass "GET /diesen-pfad-gibt-es-nicht/ -> 404 with portal 404 page"
else
	fail "GET /diesen-pfad-gibt-es-nicht/ expected 404 with portal page (plan-years), got HTTP $FETCH_STATUS"
fi

# 5. HTTP -> HTTPS 301 redirect.
if [ -n "$HTTP_CHECK_URL" ]; then
	http_target="${HTTP_CHECK_URL%/}/"
	http_hdr="$TMP_DIR/http.hdr"
	http_body="$TMP_DIR/http.body"
	fetch_url "$http_target" "$http_hdr" "$http_body" || true
	loc="$(get_header "$http_hdr" "Location")"
	if [ "$FETCH_STATUS" = "301" ] && [[ "$loc" == https://* ]]; then
		pass "HTTP $http_target -> 301 $loc"
	else
		fail "HTTP $http_target expected 301 to https://, got HTTP $FETCH_STATUS Location='${loc:-<missing>}'"
	fi
elif [[ "$BASE_URL" == https://* ]]; then
	host_and_port="${BASE_URL#https://}"
	host_and_port="${host_and_port%%/*}"
	http_target="http://${host_and_port}/"
	http_hdr="$TMP_DIR/http.hdr"
	http_body="$TMP_DIR/http.body"
	fetch_url "$http_target" "$http_hdr" "$http_body" || true
	loc="$(get_header "$http_hdr" "Location")"
	if [ "$FETCH_STATUS" = "301" ] && [[ "$loc" == "https://${host_and_port}/"* ]]; then
		pass "HTTP $http_target -> 301 $loc"
	else
		fail "HTTP $http_target expected 301 to https://${host_and_port}/, got HTTP $FETCH_STATUS Location='${loc:-<missing>}'"
	fi
else
	skip "HTTP -> HTTPS 301 check (plain HTTP target without --http-url)"
fi

# 6. Requirement 1 headers on page (/), asset (/_astro/*), data file (/daten/<label>/manifest.json), and root machine file.
check_common_headers "page /" "$HOME_HDR"
for p in "${KEY_PATHS[@]}"; do
	if [ "$p" = "/" ]; then
		p_hdr="$HOME_HDR"
		p_body="$HOME_BODY"
	else
		p_hdr="$TMP_DIR/page_$(printf '%s' "$p" | tr '/' '_').hdr"
		p_body="$TMP_DIR/page_$(printf '%s' "$p" | tr '/' '_').html"
	fi
	if [ -s "$p_hdr" ] && [ -s "$p_body" ]; then
		check_page_csp_hashes "page $p" "$p_hdr" "$p_body"
	fi
done

page_ct="$(get_header "$HOME_HDR" "Content-Type")"
page_cc="$(get_header "$HOME_HDR" "Cache-Control")"
page_cors="$(get_header "$HOME_HDR" "Access-Control-Allow-Origin")"
daten_cors="$(get_header "$DATEN_HDR" "Access-Control-Allow-Origin")"

if [[ "${page_ct,,}" == *"utf-8"* ]]; then
	pass "page /: Content-Type declares UTF-8 ($page_ct)"
else
	fail "page /: Content-Type missing UTF-8, got '${page_ct:-<missing>}'"
fi
if [[ "${page_cc,,}" == *"no-cache"* ]]; then
	pass "page /: Cache-Control no-cache ($page_cc)"
else
	fail "page /: Cache-Control expected no-cache, got '${page_cc:-<missing>}'"
fi
if [ -z "$page_cors" ]; then
	pass "page /: no Access-Control-Allow-Origin on HTML"
else
	fail "page /: unexpected Access-Control-Allow-Origin '$page_cors' on HTML"
fi
if [ -z "$daten_cors" ]; then
	pass "page /daten/: no Access-Control-Allow-Origin on HTML"
else
	fail "page /daten/: unexpected Access-Control-Allow-Origin '$daten_cors' on HTML"
fi

# Asset under /_astro/: prefer a compressible text asset (.css/.js/.mjs/.svg) so a binary
# preload (e.g. .woff2) earlier in <head> does not trigger a false compression failure.
ASSET_PATH="$(grep -oE '/_astro/[^"'\''[:space:]>]+\.(css|m?js|svg)' "$HOME_BODY" | head -n 1 || true)"
asset_require_compression="yes"
if [ -z "$ASSET_PATH" ]; then
	ASSET_PATH="$(grep -oE '/_astro/[^"'\''[:space:]>]+' "$HOME_BODY" | head -n 1 || true)"
	asset_require_compression="no"
fi
if [ -n "$ASSET_PATH" ]; then
	ASSET_HDR="$TMP_DIR/asset.hdr"
	ASSET_BODY="$TMP_DIR/asset.body"
	fetch_url "${BASE_URL}${ASSET_PATH}" "$ASSET_HDR" "$ASSET_BODY" --compressed || true
	if [ "$FETCH_STATUS" = "200" ]; then
		pass "GET $ASSET_PATH -> 200"
		check_common_headers "asset $ASSET_PATH" "$ASSET_HDR" "$asset_require_compression"
		asset_cc="$(get_header "$ASSET_HDR" "Cache-Control")"
		if [[ "${asset_cc,,}" == *"max-age=31536000"* ]] && [[ "${asset_cc,,}" == *"immutable"* ]]; then
			pass "asset $ASSET_PATH: Cache-Control immutable ($asset_cc)"
		else
			fail "asset $ASSET_PATH: Cache-Control expected max-age=31536000 immutable, got '${asset_cc:-<missing>}'"
		fi
	else
		fail "GET $ASSET_PATH expected 200, got $FETCH_STATUS"
	fi
else
	fail "Could not find a /_astro/ asset reference on /"
fi

# Data file (/daten/<label>/manifest.json)
if [ -s "$DATA_HDR" ]; then
	check_common_headers "data manifest.json" "$DATA_HDR"
	data_ct="$(get_header "$DATA_HDR" "Content-Type")"
	data_cc="$(get_header "$DATA_HDR" "Cache-Control")"
	data_cors="$(get_header "$DATA_HDR" "Access-Control-Allow-Origin")"
	if [[ "${data_ct,,}" == *"utf-8"* ]]; then
		pass "data manifest.json: Content-Type declares UTF-8 ($data_ct)"
	else
		fail "data manifest.json: Content-Type missing UTF-8, got '${data_ct:-<missing>}'"
	fi
	if [[ "${data_cc,,}" == *"max-age=31536000"* ]] && [[ "${data_cc,,}" == *"immutable"* ]]; then
		pass "data manifest.json: Cache-Control immutable ($data_cc)"
	else
		fail "data manifest.json: Cache-Control expected max-age=31536000 immutable, got '${data_cc:-<missing>}'"
	fi
	if [ "$data_cors" = "*" ]; then
		pass "data manifest.json: Access-Control-Allow-Origin *"
	else
		fail "data manifest.json: Access-Control-Allow-Origin expected '*', got '${data_cors:-<missing>}'"
	fi
fi

# Root machine file (/glossar.json): no-cache + CORS * + UTF-8
ROOT_JSON_HDR="$TMP_DIR/glossar.hdr"
ROOT_JSON_BODY="$TMP_DIR/glossar.json"
fetch_url "${BASE_URL}/glossar.json" "$ROOT_JSON_HDR" "$ROOT_JSON_BODY" --compressed || true
if [ "$FETCH_STATUS" = "200" ]; then
	rj_cc="$(get_header "$ROOT_JSON_HDR" "Cache-Control")"
	rj_cors="$(get_header "$ROOT_JSON_HDR" "Access-Control-Allow-Origin")"
	rj_ct="$(get_header "$ROOT_JSON_HDR" "Content-Type")"
	if [[ "${rj_cc,,}" == *"no-cache"* ]]; then
		pass "root /glossar.json: Cache-Control no-cache"
	else
		fail "root /glossar.json: Cache-Control expected no-cache, got '${rj_cc:-<missing>}'"
	fi
	if [ "$rj_cors" = "*" ]; then
		pass "root /glossar.json: Access-Control-Allow-Origin *"
	else
		fail "root /glossar.json: Access-Control-Allow-Origin expected '*', got '${rj_cors:-<missing>}'"
	fi
	if [[ "${rj_ct,,}" == *"utf-8"* ]]; then
		pass "root /glossar.json: Content-Type declares UTF-8"
	else
		fail "root /glossar.json: Content-Type missing UTF-8, got '${rj_ct:-<missing>}'"
	fi
else
	fail "GET /glossar.json expected 200, got $FETCH_STATUS"
fi

# Compact plain-text briefs (/haushalt-kompakt.txt, /en/budget-brief.txt and their topic files):
# text/plain UTF-8, no-cache, CORS *, and explicit end-of-file marker.
check_brief_file() {
	local brief_path="$1"
	local brief_hdr="$2"
	local brief_body="$3"

	fetch_url "${BASE_URL}${brief_path}" "$brief_hdr" "$brief_body" --compressed || true
	if [ "$FETCH_STATUS" = "200" ] && [ -s "$brief_body" ]; then
		pass "GET $brief_path -> 200"
		local br_cc br_cors br_ct last_line expected_end
		br_cc="$(get_header "$brief_hdr" "Cache-Control")"
		br_cors="$(get_header "$brief_hdr" "Access-Control-Allow-Origin")"
		br_ct="$(get_header "$brief_hdr" "Content-Type")"
		if [[ "${br_cc,,}" == *"no-cache"* ]]; then
			pass "$brief_path: Cache-Control no-cache"
		else
			fail "$brief_path: Cache-Control expected no-cache, got '${br_cc:-<missing>}'"
		fi
		if [ "$br_cors" = "*" ]; then
			pass "$brief_path: Access-Control-Allow-Origin *"
		else
			fail "$brief_path: Access-Control-Allow-Origin expected '*', got '${br_cors:-<missing>}'"
		fi
		if [[ "${br_ct,,}" == *"text/plain"* ]] && [[ "${br_ct,,}" == *"utf-8"* ]]; then
			pass "$brief_path: Content-Type text/plain UTF-8 ($br_ct)"
		else
			fail "$brief_path: Content-Type expected text/plain with UTF-8, got '${br_ct:-<missing>}'"
		fi
		last_line="$(awk 'NF { line = $0 } END { gsub(/\r$/, "", line); print line }' "$brief_body")"
		if [[ "$brief_path" == /en/* ]]; then
			expected_end="End of file"
		else
			expected_end="Ende der Datei"
		fi
		if [ "$last_line" = "$expected_end" ]; then
			pass "$brief_path: ends with '$expected_end'"
		else
			fail "$brief_path: expected final line '$expected_end', got '${last_line:-<empty>}'"
		fi
	else
		fail "GET $brief_path expected 200 with non-empty body, got HTTP $FETCH_STATUS"
	fi
}

BRIEF_SEEN=""
BRIEF_QUEUE=("/haushalt-kompakt.txt" "/en/budget-brief.txt")
DE_REQUIRED_BRIEFS=(
	"/haushalt-schulden.txt"
	"/haushalt-steuern.txt"
	"/haushalt-aufgaben.txt"
	"/haushalt-themen.txt"
	"/haushalt-investitionen.txt"
	"/haushalt-nachtrag.txt"
	"/haushalt-begriffe.txt"
)
EN_REQUIRED_BRIEFS=(
	"/en/budget-debt.txt"
	"/en/budget-taxes.txt"
	"/en/budget-tasks.txt"
	"/en/budget-topics.txt"
	"/en/budget-investments.txt"
	"/en/budget-supplements.txt"
	"/en/budget-terms.txt"
)
FOUND_DE_OVERVIEW=0
FOUND_EN_OVERVIEW=0
FOUND_DE_UNITS=0
FOUND_EN_UNITS=0

idx=0
while [ "$idx" -lt "${#BRIEF_QUEUE[@]}" ]; do
	brief_path="${BRIEF_QUEUE[$idx]}"
	idx=$((idx + 1))
	case "$BRIEF_SEEN" in
		*"|${brief_path}|"*) continue ;;
	esac
	BRIEF_SEEN="${BRIEF_SEEN}|${brief_path}|"
	if [[ "$brief_path" == /haushalt-einheiten*.txt ]]; then
		FOUND_DE_UNITS=1
	elif [[ "$brief_path" == /en/budget-units*.txt ]]; then
		FOUND_EN_UNITS=1
	fi
	brief_hdr="$TMP_DIR/brief_$(printf '%s' "$brief_path" | tr '/.' '__').hdr"
	brief_body="$TMP_DIR/brief_$(printf '%s' "$brief_path" | tr '/.' '__').txt"
	check_brief_file "$brief_path" "$brief_hdr" "$brief_body"
	if [ "$brief_path" = "/haushalt-kompakt.txt" ] && [ -s "$brief_body" ]; then
		FOUND_DE_OVERVIEW=1
		for req_path in "${DE_REQUIRED_BRIEFS[@]}"; do
			BRIEF_QUEUE+=("$req_path")
		done
		while IFS= read -r linked_path; do
			[ -n "$linked_path" ] && BRIEF_QUEUE+=("$linked_path")
		done < <(grep -oE '/haushalt-[a-z0-9-]+\.txt' "$brief_body" | sort -u)
	elif [ "$brief_path" = "/en/budget-brief.txt" ] && [ -s "$brief_body" ]; then
		FOUND_EN_OVERVIEW=1
		for req_path in "${EN_REQUIRED_BRIEFS[@]}"; do
			BRIEF_QUEUE+=("$req_path")
		done
		while IFS= read -r linked_path; do
			[ -n "$linked_path" ] && BRIEF_QUEUE+=("$linked_path")
		done < <(grep -oE '/en/budget-[a-z0-9-]+\.txt' "$brief_body" | sort -u)
	fi
done

if [ "$FOUND_DE_OVERVIEW" -eq 1 ]; then
	if [ "$FOUND_DE_UNITS" -eq 1 ]; then
		pass "Overview /haushalt-kompakt.txt links German units brief file(s)"
	else
		fail "Overview /haushalt-kompakt.txt did not link any /haushalt-einheiten*.txt file"
	fi
fi
if [ "$FOUND_EN_OVERVIEW" -eq 1 ]; then
	if [ "$FOUND_EN_UNITS" -eq 1 ]; then
		pass "Overview /en/budget-brief.txt links English units brief file(s)"
	else
		fail "Overview /en/budget-brief.txt did not link any /en/budget-units*.txt file"
	fi
fi

# 7. Sitemap: 200, no-cache, deterministic sample of 40 entries all answer 200.
SITEMAP_HDR="$TMP_DIR/sitemap.hdr"
SITEMAP_BODY="$TMP_DIR/sitemap.xml"
fetch_url "${BASE_URL}/sitemap.xml" "$SITEMAP_HDR" "$SITEMAP_BODY" --compressed || true
if [ "$FETCH_STATUS" = "200" ]; then
	pass "GET /sitemap.xml -> 200"
	sm_cc="$(get_header "$SITEMAP_HDR" "Cache-Control")"
	if [[ "${sm_cc,,}" == *"no-cache"* ]]; then
		pass "/sitemap.xml: Cache-Control no-cache"
	else
		fail "/sitemap.xml: Cache-Control expected no-cache, got '${sm_cc:-<missing>}'"
	fi

	mapfile -t SITEMAP_URLS < <(
		grep -oE '<loc>[^<]+</loc>' "$SITEMAP_BODY" \
			| sed -e 's/^<loc>//' -e 's/<\/loc>$//' -e 's/&amp;/\&/g'
	)
	total_urls="${#SITEMAP_URLS[@]}"
	if [ "$total_urls" -eq 0 ]; then
		fail "/sitemap.xml contains no <loc> entries"
	else
		sample_indices=()
		if [ "$total_urls" -le "$SITEMAP_SAMPLE_SIZE" ]; then
			for ((i = 0; i < total_urls; i++)); do
				sample_indices+=("$i")
			done
		else
			for ((i = 0; i < SITEMAP_SAMPLE_SIZE; i++)); do
				idx=$(((i * (total_urls - 1)) / (SITEMAP_SAMPLE_SIZE - 1)))
				sample_indices+=("$idx")
			done
		fi
		sample_urls=()
		for idx in "${sample_indices[@]}"; do
			[[ "${SITEMAP_URLS[$idx]}" != "${BASE_URL}/"* ]] || sample_urls+=("${SITEMAP_URLS[$idx]}")
		done
		[ "${#sample_urls[@]}" -eq 0 ] || fetch_batch "${sample_urls[@]}"
		sm_ok=0
		for idx in "${sample_indices[@]}"; do
			url="${SITEMAP_URLS[$idx]}"
			if [[ "$url" != "${BASE_URL}/"* ]]; then
				fail "sitemap entry outside $BASE_URL: $url"
				continue
			fi
			if [ "${BATCH_STATUS[$url]:-}" = "200" ]; then
				sm_ok=$((sm_ok + 1))
				continue
			fi
			s_hdr="$TMP_DIR/sm.hdr"
			s_body="$TMP_DIR/sm.body"
			fetch_url "$url" "$s_hdr" "$s_body" --compressed || true
			if [ "$FETCH_STATUS" = "200" ]; then
				sm_ok=$((sm_ok + 1))
			else
				fail "sitemap entry $url expected 200, got $FETCH_STATUS"
			fi
		done
		pass "sitemap sample: $sm_ok/${#sample_indices[@]} entries returned 200 (from $total_urls total)"
	fi
else
	fail "GET /sitemap.xml expected 200, got $FETCH_STATUS"
fi

# 8. robots.txt names the sitemap.
ROBOTS_HDR="$TMP_DIR/robots.hdr"
ROBOTS_BODY="$TMP_DIR/robots.txt"
fetch_url "${BASE_URL}/robots.txt" "$ROBOTS_HDR" "$ROBOTS_BODY" --compressed || true
if [ "$FETCH_STATUS" = "200" ]; then
	if grep -qxE "Sitemap:[[:space:]]*${BASE_URL//./\\.}/sitemap\\.xml" < <(tr -d '\r' <"$ROBOTS_BODY"); then
		pass "robots.txt names Sitemap: ${BASE_URL}/sitemap.xml"
	else
		fail "robots.txt does not name Sitemap: ${BASE_URL}/sitemap.xml"
	fi
else
	fail "GET /robots.txt expected 200, got $FETCH_STATUS"
fi

# 9. TLS certificate valid for at least 14 more days.
if [[ "$BASE_URL" == https://* ]]; then
	host_port="${BASE_URL#https://}"
	host_port="${host_port%%/*}"
	if [[ "$host_port" == *:* ]]; then
		tls_host="${host_port%%:*}"
		tls_port="${host_port##*:}"
	else
		tls_host="$host_port"
		tls_port="443"
	fi
	cert_pem="$TMP_DIR/cert.pem"
	if fetch_tls_cert "$tls_host" "$tls_port" "$cert_pem"; then
		enddate="$(openssl x509 -in "$cert_pem" -noout -enddate 2>/dev/null || true)"
		if openssl x509 -in "$cert_pem" -noout -checkend "$CERT_MIN_SECONDS" >/dev/null 2>&1; then
			pass "TLS certificate valid >= 14 days ($enddate)"
		else
			fail "TLS certificate for $tls_host expires in less than 14 days ($enddate)"
		fi
	else
		fail "Could not retrieve TLS certificate from ${tls_host}:${tls_port}"
	fi
else
	skip "TLS certificate validity check (plain HTTP target)"
fi

# 10. Footer links to project page, legal notice, privacy and accessibility (read from page HTML).
mapfile -t RAW_FOOTER_ENTRIES < <(
	{
		extract_footer_links "$HOME_BODY"
		[ -s "$EN_BODY" ] && extract_footer_links "$EN_BODY"
	} | awk 'NF'
)
declare -A SEEN_FOOTER=()
FOOTER_URLS=()
has_project_link=0
has_imprint_link=0
has_privacy_link=0
has_accessibility_link=0

for entry in "${RAW_FOOTER_ENTRIES[@]}"; do
	IFS=$'\t' read -r grp raw txt <<<"$entry"
	combined_low="${raw,,} ${txt,,}"
	is_imprint=0
	is_privacy=0
	is_a11y=0
	if [[ "$combined_low" =~ (imprint|impressum|legal) ]]; then
		has_imprint_link=1
		is_imprint=1
	fi
	if [[ "$combined_low" =~ (privacy|datenschutz) ]]; then
		has_privacy_link=1
		is_privacy=1
	fi
	if [[ "$combined_low" =~ (barrierefrei|accessibility) ]]; then
		has_accessibility_link=1
		is_a11y=1
	fi
	if [ "$grp" = "foot-project" ] && { [[ "$combined_low" =~ (projekt|project) ]] || { [ "$is_imprint" -eq 0 ] && [ "$is_privacy" -eq 0 ] && [ "$is_a11y" -eq 0 ]; }; }; then
		has_project_link=1
	fi

	clean="${raw%%#*}"
	[ -n "$clean" ] || continue
	if [[ "$clean" == http://* || "$clean" == https://* ]]; then
		resolved="$clean"
	elif [[ "$clean" == /* ]]; then
		resolved="${BASE_URL}${clean}"
	else
		resolved="${BASE_URL}/${clean}"
	fi
	if [ -z "${SEEN_FOOTER[$resolved]+x}" ]; then
		SEEN_FOOTER["$resolved"]=1
		FOOTER_URLS+=("$resolved")
	fi
done

if [ "${#FOOTER_URLS[@]}" -eq 0 ]; then
	fail "Could not extract any project/legal/privacy/accessibility footer links from /"
else
	[ "$has_project_link" -eq 1 ] || fail "footer missing project page link in foot-project"
	[ "$has_imprint_link" -eq 1 ] || fail "footer missing legal notice (imprint) link in foot-project"
	[ "$has_privacy_link" -eq 1 ] || fail "footer missing privacy link in foot-project"
	[ "$has_accessibility_link" -eq 1 ] || fail "footer missing accessibility link in foot-project"
	for link in "${FOOTER_URLS[@]}"; do
		f_hdr="$TMP_DIR/footer.hdr"
		f_body="$TMP_DIR/footer.body"
		fetch_url "$link" "$f_hdr" "$f_body" -L --max-redirs 5 --compressed || true
		if [ "$FETCH_STATUS" = "200" ]; then
			pass "footer link $link -> 200"
		else
			fail "footer link $link expected 200, got $FETCH_STATUS"
		fi
	done
fi

echo "=== Summary: $PASS_COUNT passed, ${#FAILURES[@]} failed ==="
if [ "${#FAILURES[@]}" -gt 0 ]; then
	echo "Failures:" >&2
	for msg in "${FAILURES[@]}"; do
		printf '  - %s\n' "$msg" >&2
	done
	exit 1
fi
