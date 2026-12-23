#!/bin/sh

ROUX_HOST_LIST=$ROUX_ROOT/lib/host/host.list

ROUX_HOST_PROGRAMS() {
	awk -F'|' -v need="$1" '
		function trim(s) { gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
		{ sub(/#.*/, ""); line = trim($0) }
		line == "" { next }
		line ~ /^\[.*\]$/ { section = line; next }
		section == "[program]" && (need == "" || trim($2) == need) { print trim($1) }
	' "$ROUX_HOST_LIST"
}

ROUX_HOST_MISSING() {
	for ROUX_HM_NAME in $(ROUX_HOST_PROGRAMS required); do
		[ "$1" = all ] || [ "$ROUX_HM_NAME" = "$1" ] || continue
		command -v "$ROUX_HM_NAME" >/dev/null 2>&1 || printf '%s\n' "$ROUX_HM_NAME"
	done
}

ROUX_HOST_ADVICE() {
	[ "$#" -gt 0 ] || return 0
	ROUX_HA_RELEASE=${ROUX_OS_RELEASE:-/etc/os-release}
	[ -r "$ROUX_HA_RELEASE" ] || ROUX_HA_RELEASE=/dev/null
	awk -F'|' -v want=" $* " '
		function trim(s) { gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
		function unquote(s) { s = trim(s); gsub(/^["\047]|["\047]$/, "", s); return s }
		FNR == NR {
			split($0, kv, "=")
			key = kv[1]
			value = substr($0, length(key) + 2)
			if (key == "ID" || key == "ID_LIKE" || key == "PRETTY_NAME" || key == "NAME") release[key] = unquote(value)
			next
		}
		{ sub(/#.*/, ""); line = trim($0) }
		line == "" { next }
		line ~ /^\[.*\]$/ { section = line; next }
		section == "[distro]" {
			distros++
			ids[distros] = " " trim($3) " "
			install[distros] = trim($4)
			label[distros] = trim($2)
		}
		section == "[program]" && index(want, " " trim($1) " ") {
			name = trim($1)
			for (column = 5; column <= NF; column++) package[name, column - 4] = trim($column)
		}
		END {
			count = split(trim(want), wanted, " ")
			names = tolower(release["ID"] " " release["ID_LIKE"])
			split(names, candidates, " ")
			family = 0
			for (c = 1; candidates[c] != "" && !family; c++)
				for (d = 1; d <= distros; d++)
					if (index(ids[d], " " candidates[c] " ")) { family = d; break }
			shown = release["PRETTY_NAME"] != "" ? release["PRETTY_NAME"] : release["NAME"]
			if (!family) {
				where = shown != "" ? shown "\047s package manager" : "your distribution\047s package manager"
				list = ""
				for (w = 1; w <= count; w++) list = list (w > 1 ? " " : "") wanted[w]
				printf "Install these programs with %s: %s\n", where, list
				exit
			}
			out = ""
			for (w = 1; w <= count; w++) {
				item = package[wanted[w], family]
				if (item == "" || item == "-" || index(" " out " ", " " item " ")) continue
				out = out (out == "" ? "" : " ") item
			}
			printf "On %s: %s %s\n", shown != "" ? shown : label[family], install[family], out
		}
	' "$ROUX_HA_RELEASE" "$ROUX_HOST_LIST"
}

ROUX_NOT_ROOT() {
	[ "$(id -u)" = 0 ] || return 0
	[ "$(stat -c %u "$ROUX_ROOT")" != 0 ] || return 0
	ROUX_DIE "Run ./roux as yourself, without sudo. It asks for permission by itself when it needs it"
}

ROUX_CAN_WRITE() {
	ROUX_CW_ROOT=$1
	shift
	for ROUX_CW in "$@"; do
		[ -e "$ROUX_CW" ] && [ ! -w "$ROUX_CW" ] || continue
		ROUX_DIE "$ROUX_CW belongs to $(stat -c %U "$ROUX_CW"), so Roux cannot write to it. If Roux ran with sudo before, take its files back with: sudo chown -R $(id -un) $ROUX_CW_ROOT"
	done
}

ROUX_HOST_USES() {
	ROUX_HU_MISSING=
	for ROUX_HU_NAME in $(awk -F'|' -v command="./roux $1" '
		$2 ~ /^ *optional *$/ && index($4 " ", command " ") { gsub(/ /, "", $1); print $1 }' "$ROUX_HOST_LIST"); do
		command -v "$ROUX_HU_NAME" >/dev/null 2>&1 || ROUX_HU_MISSING="$ROUX_HU_MISSING $ROUX_HU_NAME"
	done
	[ -n "$ROUX_HU_MISSING" ] || return 0
	printf '\033[1;31mError:\033[0m ./roux %s needs these programs:%s\n' "$1" "$ROUX_HU_MISSING" >&2
	ROUX_HOST_ADVICE $ROUX_HU_MISSING >&2
	return 1
}

ROUX_HOST_PRECHECK() {
	command -v awk >/dev/null 2>&1 || ROUX_DIE "Roux needs awk, which every Linux distribution provides; install it, then run ./roux setup"
	ROUX_HP_MISSING=$(ROUX_HOST_MISSING "$1" | tr '\n' ' ')
	[ -n "$ROUX_HP_MISSING" ] || return 0
	printf '\033[1;31mError:\033[0m Roux needs these programs before it can run: %s\n' "${ROUX_HP_MISSING% }" >&2
	ROUX_HOST_ADVICE $ROUX_HP_MISSING >&2
	printf 'Then run ./roux setup --check to check the host again.\n' >&2
	return 1
}
