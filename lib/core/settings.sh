#!/bin/sh

ROUX_SETTING_ROWS() {
	[ -n "${ROUX_SETTING_TABLE:-}" ] || ROUX_SETTING_TABLE=$(ROUX_SETTING_PARSE)
	printf '%s\n' "$ROUX_SETTING_TABLE"
}

ROUX_SETTING_PARSE() {
	awk '
		/^\[.*\]$/ { section = substr($0, 2, length($0) - 2); label = ""; next }
		/^#/ { if (label == "") label = substr($0, 3); next }
		/^$/ { label = ""; next }
		/^[A-Z][A-Z0-9_]*=/ && label ~ /\(.*\)$/ {
			kind = label
			sub(/^.*\(/, "", kind); sub(/\)$/, "", kind)
			sub(/ \([^(]*\)$/, "", label)
			if (kind == "number") kind = "#"
			else if (kind == "device") kind = "@devices"
			else if (kind == "cookbook") kind = "@cookbooks"
			else if (kind != "text" && kind != "folder") { gsub(/ = /, ":", kind); gsub(/, /, "|", kind) }
			print section "|" substr($0, 1, index($0, "=") - 1) "|" label "|" kind
		}
	' "$ROUX_ROOT/config/settings.conf"
}

ROUX_SETTING_SECTIONS() {
	ROUX_SETTING_ROWS | awk -F '|' '!seen[$1]++ { print $1 }'
}

ROUX_SETTING_ABOUT() {
	awk -v wanted="[$1]" 'found && /^# / { print substr($0, 3); exit } $0 == wanted { found = 1 }' "$ROUX_ROOT/config/settings.conf"
}

ROUX_SETTING_KIND() {
	ROUX_SETTING_ROWS | awk -F '|' -v key="$1" '$2 == key { sub(/^[^|]*\|[^|]*\|[^|]*\|/, ""); print; exit }'
}

ROUX_SETTING_FORM_KIND() {
	case "$1" in
		text | folder) ;;
		@devices) ROUX_DEVICE_ROWS | awk -F '|' '{ printf "%s%s", sep, $2; sep = "|" }' ;;
		@cookbooks) (cd "$ROUX_ROOT/packages/cookbooks" && ls ./*.list) | sed 's#^\./##; s#\.list$##' | awk '{ printf "%s%s", sep, $0; sep = "|" }' ;;
		*) printf '%s' "$1" ;;
	esac
}

ROUX_SETTING_GET() {
	case "$1" in
		ROUX_TEMP) printf '%s' "$TMPDIR" ;;
		*) eval "printf '%s' \"\${$1:-}\"" ;;
	esac
}

ROUX_SETTING_PROBLEM() {
	ROUX_SP_KIND=$(ROUX_SETTING_KIND "$1")
	[ -n "$ROUX_SP_KIND" ] || { printf 'There is no setting named %s.' "$1"; return 0; }
	[ -n "$2" ] || return 0
	case "$ROUX_SP_KIND" in
		text) return 0 ;;
		folder) ROUX_STORAGE_USABLE "$2" || : ;;
		'#') case "$2" in *[!0-9]*) printf '%s must be a whole number.' "$1" ;; esac ;;
		*)
			ROUX_SP_CHOICES=$(ROUX_SETTING_FORM_KIND "$ROUX_SP_KIND" | tr '|' '\n' | sed 's/:.*//')
			printf '%s\n' "$ROUX_SP_CHOICES" | grep -qxF -e "$2" || printf '%s must be one of: %s.' "$1" "$(printf '%s' "$ROUX_SP_CHOICES" | tr '\n' ' ')"
			;;
	esac
}

ROUX_SETTING_STORE() {
	ROUX_SS_VALUE=$2
	[ "$1" != ROUX_RELEASE_CODENAME ] || ROUX_SS_VALUE=$(printf '%s' "$2" | tr '[:lower:] ' '[:upper:]-')
	ROUX_SAVE_SETTING "$ROUX_ROOT" "$1" "$ROUX_SS_VALUE"
}

ROUX_MENU_SETTING_SECTION() {
	set --
	while IFS='|' read -r ROUX_MS_SECTION ROUX_MS_KEY ROUX_MS_LABEL ROUX_MS_KIND; do
		[ "$ROUX_MS_SECTION" = "$ROUX_MS_PICK" ] || continue
		set -- "$@" "$ROUX_MS_KEY" "$ROUX_MS_LABEL" "$(ROUX_SETTING_GET "$ROUX_MS_KEY")" "$(ROUX_SETTING_FORM_KIND "$ROUX_MS_KIND")"
	done <<SETTING_ROWS
$(ROUX_SETTING_ROWS)
SETTING_ROWS
	ROUX_MS_RESULT=$(UI_FORM "$ROUX_MS_PICK" "$(ROUX_SETTING_ABOUT "$ROUX_MS_PICK")" "$@") || return 0
	ROUX_MS_CHANGES=
	while IFS= read -r ROUX_MS_LINE; do
		ROUX_MS_KEY=${ROUX_MS_LINE%%=*}
		[ -n "$ROUX_MS_KEY" ] && [ "${ROUX_MS_LINE#*=}" != "$(ROUX_SETTING_GET "$ROUX_MS_KEY")" ] || continue
		ROUX_MS_PROBLEM=$(ROUX_SETTING_PROBLEM "$ROUX_MS_KEY" "${ROUX_MS_LINE#*=}")
		[ -z "$ROUX_MS_PROBLEM" ] || { UI_MESSAGE "$ROUX_MS_PICK" "$ROUX_MS_PROBLEM Nothing was saved."; return 0; }
		ROUX_MS_CHANGES="$ROUX_MS_CHANGES$ROUX_MS_LINE
"
	done <<SETTING_RESULT
$ROUX_MS_RESULT
SETTING_RESULT
	[ -n "$ROUX_MS_CHANGES" ] || return 0
	while IFS= read -r ROUX_MS_LINE; do
		[ -z "$ROUX_MS_LINE" ] || ROUX_SETTING_STORE "${ROUX_MS_LINE%%=*}" "${ROUX_MS_LINE#*=}"
	done <<SETTING_CHANGES
$ROUX_MS_CHANGES
SETTING_CHANGES
	UI_MESSAGE "$ROUX_MS_PICK" "Saved. Roux restarts to use the new settings."
	ROUX_SETTINGS_RESTART
}

ROUX_SETTINGS_RESTART() {
	UI_RELEASE
	rm -rf "$ROUX_SESSION"
	for ROUX_MS_KEY in $(ROUX_SETTING_ROWS | cut -d '|' -f 2); do unset "$ROUX_MS_KEY"; done
	unset ROUX_SESSION ROUX_SESSION_KEY ROUX_REPO_CHOSEN UI_HELD UI_STATE UI_HOLD_OWNER
	exec "$ROUX_ROOT/roux" ${ROUX_ARCH_GIVEN:+-a "$ROUX_ARCH_GIVEN"} ${ROUX_PLATFORM_GIVEN:+-p "$ROUX_PLATFORM_GIVEN"}
}

ROUX_MENU_SETTINGS() {
	while :; do
		set --
		while IFS= read -r ROUX_MS_SECTION; do
			set -- "$@" "$ROUX_MS_SECTION" "$(ROUX_SETTING_ABOUT "$ROUX_MS_SECTION")"
		done <<SETTING_SECTIONS
$(ROUX_SETTING_SECTIONS)
SETTING_SECTIONS
		ROUX_MS_PICK=$(UI_MENU "Roux settings" "Choose a section. Changes are kept for this computer only." "$@") || return 0
		ROUX_MENU_SETTING_SECTION
	done
}

ROUX_SETTINGS() {
	case "${1:-list}" in
		list)
			ROUX_MS_PICK=
			while IFS='|' read -r ROUX_MS_SECTION ROUX_MS_KEY ROUX_MS_LABEL ROUX_MS_KIND; do
				[ "$ROUX_MS_SECTION" = "$ROUX_MS_PICK" ] || printf '%s\n' "$ROUX_MS_SECTION"
				ROUX_MS_PICK=$ROUX_MS_SECTION
				printf '  %-26s %-40s ' "$ROUX_MS_KEY" "$ROUX_MS_LABEL"
				ROUX_SETTING_GET "$ROUX_MS_KEY"
				printf '\n'
			done <<SETTING_ROWS
$(ROUX_SETTING_ROWS)
SETTING_ROWS
			;;
		set)
			[ "$#" -eq 3 ] || ROUX_DIE "Usage: ./roux settings set KEY VALUE"
			ROUX_MS_PROBLEM=$(ROUX_SETTING_PROBLEM "$2" "$3")
			[ -z "$ROUX_MS_PROBLEM" ] || ROUX_DIE "$ROUX_MS_PROBLEM"
			ROUX_SETTING_STORE "$2" "$3"
			ROUX_OK "Saved $2"
			;;
		reset)
			[ "$#" -eq 2 ] && [ -n "$(ROUX_SETTING_KIND "$2")" ] || ROUX_DIE "Usage: ./roux settings reset KEY, with a KEY from ./roux settings"
			ROUX_SETTING_STORE "$2" ""
			ROUX_OK "$2 is back to its default"
			;;
		*) ROUX_DIE "Usage: ./roux settings [set KEY VALUE | reset KEY]" ;;
	esac
}

ROUX_CHECK_SETTINGS() {
	ROUX_CT_BAD=
	ROUX_SETTING_ROWS >/dev/null
	for ROUX_CT_KEY in $(sed -n 's/^\([A-Z][A-Z0-9_]*\)=.*/\1/p' "$ROUX_ROOT/config/settings.conf"); do
		[ "$ROUX_CT_KEY" = ROUX_ARCH ] && continue
		case "$ROUX_SETTING_TABLE" in *"|$ROUX_CT_KEY|"*) ;; *) ROUX_CT_BAD="$ROUX_CT_BAD $ROUX_CT_KEY" ;; esac
	done
	[ -z "$ROUX_CT_BAD" ] || ROUX_DIE "These need a comment in config/settings.conf that says what they accept:$ROUX_CT_BAD"
	[ ! -r "$ROUX_ROOT/config/local.conf" ] || for ROUX_CT_KEY in $(sed -n 's/^\([A-Z][A-Z0-9_]*\)=.*/\1/p' "$ROUX_ROOT/config/local.conf"); do
		case "$ROUX_SETTING_TABLE" in *"|$ROUX_CT_KEY|"*) ;; *) continue ;; esac
		ROUX_CT_PROBLEM=$(ROUX_SETTING_PROBLEM "$ROUX_CT_KEY" "$(ROUX_SETTING_GET "$ROUX_CT_KEY")")
		[ -z "$ROUX_CT_PROBLEM" ] || ROUX_DIE "config/local.conf: $ROUX_CT_PROBLEM"
	done
	ROUX_OK "Every setting is described, and your own values are valid"
}
