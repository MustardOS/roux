#!/bin/sh

UI_PROGRAM=${ROUX_ROOT:-$BUILDER_ROOT/..}/lib/tui.py
UI_LOG_KEEP=${UI_LOG_KEEP:-20}

UI_HOLD() {
	[ "${UI_HELD:-0}" != 1 ] || return 0
	[ -t 0 ] && [ -t 2 ] || return 0
	[ "${ROUX_TUI:-auto}" != plain ] || return 0
	UI_STTY=$(stty -g </dev/tty 2>/dev/null || :)
	stty -echo </dev/tty 2>/dev/null || :
	printf '\033[?1049h\033[?25l\033[H\033[2J' >&2
	UI_HELD=1
	UI_HOLD_OWNER=$$
	UI_STATE=$(mktemp "${XDG_RUNTIME_DIR:-${TMPDIR:-/tmp}}/roux-menu.XXXXXX")
	export UI_HELD UI_STATE
}

UI_RELEASE() {
	[ "${UI_HOLD_OWNER:-}" = "$$" ] || return 0
	printf '\033[?1003l\033[?1006l\033[?2026l\033[0m\033[H\033[2J\033[?25h\033[?1049l' >&2
	[ -z "${UI_STTY:-}" ] || stty "$UI_STTY" </dev/tty 2>/dev/null || :
	rm -f "$UI_STATE" "$UI_STATE.new" "$UI_STATE.stats"
	UI_HELD=0
	UI_HOLD_OWNER=
}

UI_TUI() {
	while :; do
		PATH="${ROUX_SYSTEM_PYTHON_DIR:+$ROUX_SYSTEM_PYTHON_DIR:}$PATH" python3 -I "$UI_PROGRAM" "$@"
		UI_TUI_CODE=$?
		[ "$UI_TUI_CODE" -eq 3 ] && [ -n "${UI_TOAST_ACTION:-}" ] || return "$UI_TUI_CODE"
		(
			UI_TOAST_BUSY=1
			export UI_TOAST_BUSY
			"$UI_TOAST_ACTION"
		) >/dev/null
	done
}

UI_MENU() {
	UI_TUI menu "$@"
}

UI_CHECKLIST() {
	UI_TUI checklist "$@"
}

UI_INPUT() {
	UI_TUI input "$@"
}

UI_CONFIRM() {
	UI_TUI confirm "$@"
}

UI_MESSAGE() {
	UI_TUI message "$@"
}

UI_TEXT_FILE() {
	UI_TUI view "$@"
}

UI_FORM() {
	UI_TUI form "$@"
}

UI_NOTIFY() {
	command -v notify-send >/dev/null 2>&1 || return 0
	[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || return 0
	case "$2" in
		0) notify-send -a MustardOS "$1 complete" "Finished in $UI_ELAPSED" 2>/dev/null || : ;;
		130) notify-send -a MustardOS "$1 cancelled" "Cleaned up after $UI_ELAPSED" 2>/dev/null || : ;;
		*) notify-send -u critical -a MustardOS "$1 failed" "Exit $2 after $UI_ELAPSED" 2>/dev/null || : ;;
	esac
	return 0
}

UI_LOG_SUMMARY() {
	awk '
		{ sub(/^[0-9:]+  /, "") }
		/^Specialising [^ ]+\.img$/ { release = 1 }
		/^Verified / { release = 1; built[++b] = $2 }
		/^Compressing: / { release = 1; compressed[++c] = $2 }
		END {
			if (!release) exit
			print ""
			print "Summary"
			printf "\tImages built and verified: %d\n", b
			printf "\tImages compressed: %d\n", c
		}' "$1"
}

UI_RUN_ACTION() {
	UI_ACTION_TITLE=$1
	shift
	UI_LOG_ROOT=${UI_LOG_ROOT:?}
	mkdir -p "$UI_LOG_ROOT"
	UI_ACTION_LOG=$UI_LOG_ROOT/$(date '+%Y-%m-%d_%H%M%S')_$(printf '%s' "$UI_ACTION_TITLE" | tr 'A-Z ' 'a-z-' | tr -cd 'a-z0-9-').log
	ln -sfn "${UI_ACTION_LOG##*/}" "$UI_LOG_ROOT/latest.log"
	UI_ACTION_STATUS=$UI_ACTION_LOG.status
	{
		printf '%s\n' "$UI_ACTION_TITLE"
		printf 'Started: %s\n' "$(date)"
		printf 'Command:'
		printf ' %s' "$@"
		printf '\n\n'
	} >"$UI_ACTION_LOG"
	: >"$UI_ACTION_STATUS"

	UI_CANCELLED=0
	UI_STARTED=$(date +%s)
	UI_OLD_TRAPS=$(trap)
	trap 'UI_CANCELLED=1' INT HUP TERM
	(
		trap - INT HUP TERM
		{
			if "$@"; then
				printf '0\n' >"$UI_ACTION_STATUS"
			else
				printf '%s\n' "$?" >"$UI_ACTION_STATUS"
			fi
		} 2>&1 | UI_TUI stamp >>"$UI_ACTION_LOG"
	) </dev/null &
	UI_ACTION_PID=$!
	UI_TUI follow "$UI_ACTION_TITLE" "$UI_ACTION_LOG" "$UI_ACTION_PID" || :
	[ "$UI_CANCELLED" -eq 0 ] || printf '\nCancelling, waiting for cleanup to finish...\n' >&2
	while kill -0 "$UI_ACTION_PID" 2>/dev/null; do
		wait "$UI_ACTION_PID" 2>/dev/null || :
	done
	trap - INT HUP TERM
	eval "$UI_OLD_TRAPS"

	UI_ELAPSED=$(($(date +%s) - UI_STARTED))
	UI_ELAPSED=$(printf '%dm %02ds' "$((UI_ELAPSED / 60))" "$((UI_ELAPSED % 60))")
	UI_ACTION_RESULT=$(cat "$UI_ACTION_STATUS" 2>/dev/null)
	[ -n "$UI_ACTION_RESULT" ] || UI_ACTION_RESULT=1
	[ "$UI_CANCELLED" -eq 0 ] || UI_ACTION_RESULT=130
	rm -f "$UI_ACTION_STATUS"
	if [ "$UI_CANCELLED" -eq 1 ]; then
		printf '\nCancelled: %s\n' "$(date)" >>"$UI_ACTION_LOG"
	else
		UI_LOG_SUMMARY "$UI_ACTION_LOG" >"$UI_ACTION_LOG.summary"
		cat "$UI_ACTION_LOG.summary" >>"$UI_ACTION_LOG"
		rm -f "$UI_ACTION_LOG.summary"
		printf '\nFinished: %s (exit %s, took %s)\n' "$(date)" "$UI_ACTION_RESULT" "$UI_ELAPSED" >>"$UI_ACTION_LOG"
	fi
	UI_NOTIFY "$UI_ACTION_TITLE" "$UI_ACTION_RESULT"

	find "$UI_LOG_ROOT" -maxdepth 1 -type f -name '*.log' -printf '%T@ %p\n' 2>/dev/null | sort -rn |
		tail -n +"$((UI_LOG_KEEP + 1))" | while IFS= read -r UI_OLD_LOG; do
			rm -f "${UI_OLD_LOG#* }"
		done

	case "$UI_ACTION_RESULT" in
		0)
			printf '%s complete in %s. Log: %s\n' "$UI_ACTION_TITLE" "$UI_ELAPSED" "$UI_ACTION_LOG" >&2
			return 0
			;;
		130)
			UI_MESSAGE "$UI_ACTION_TITLE cancelled" "The work was cancelled and its partial files cleaned up.\n\nLog: $UI_ACTION_LOG"
			[ "${UI_FROM_MENU:-0}" -eq 1 ] && return 0
			return 130
			;;
		*)
			UI_FAILED_LOG=$(sed -n 's/^[0-9:]*  Error: [^ ]* failed, the full log is //p' "$UI_ACTION_LOG" | head -n 1)
			if [ -n "$UI_FAILED_LOG" ] && [ -f "$UI_FAILED_LOG" ]; then
				UI_TEXT_FILE "${UI_FAILED_LOG##*/} at its first error (q for the whole action log)" "$UI_FAILED_LOG" error
			fi
			UI_TEXT_FILE "$UI_ACTION_TITLE failed after $UI_ELAPSED (exit $UI_ACTION_RESULT)" "$UI_ACTION_LOG"
			printf '%s failed with exit %s after %s. Log: %s\n' "$UI_ACTION_TITLE" "$UI_ACTION_RESULT" "$UI_ELAPSED" "$UI_ACTION_LOG" >&2
			return "$UI_ACTION_RESULT"
			;;
	esac
}
