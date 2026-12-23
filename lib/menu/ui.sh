#!/bin/sh

UI_PROGRAM=${ROUX_ROOT:-$BUILDER_ROOT/../..}/lib/menu/tui.py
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
	UI_STATE=$(mktemp "${UI_STATE_DIR:-$TMPDIR}/roux-menu.XXXXXX")
	export UI_HELD UI_STATE
}

UI_RELEASE() {
	[ "${UI_HOLD_OWNER:-}" = "$$" ] || return 0
	printf '\033[?1003l\033[?1006l\033[?2026l\033[0m\033[H\033[2J\033[?25h\033[?1049l' >&2
	[ -z "${UI_STTY:-}" ] || stty "$UI_STTY" </dev/tty 2>/dev/null || :
	rm -f "$UI_STATE" "$UI_STATE.new" "$UI_STATE.stats" "$UI_STATE.terminal"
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

# Explains a failed action and offers what to do next. Succeeds when the user wants to try again.
UI_FAILED_MENU() {
	UI_FM_LOGS=$(sed -n 's/^[0-9:]*  Error: \([^ ]*\) failed, the full log is /\1\t/p' "$UI_ACTION_LOG" | awk -F '\t' '!seen[$1]++' | head -n 8)
	UI_FM_WHY=$(sed -n 's/^[0-9:]*  Error: //p' "$UI_ACTION_LOG" | sed 's/, the full log is .*//' | awk '!seen[$0]++' | tail -n 6)
	[ -n "$UI_FM_WHY" ] || UI_FM_WHY=$(sed -n 's/^[0-9][0-9]:[0-9][0-9]:[0-9][0-9]  //p' "$UI_ACTION_LOG" | grep -v '^[[:space:]]*$' | tail -n 4)
	UI_FM_HINT=$(python3 -I "$ROUX_ROOT/lib/build/explain.py" "$ROUX_OUT_ROOT" --short "$UI_ACTION_LOG" 2>/dev/null) || UI_FM_HINT=
	UI_FM_REPORT=
	while :; do
		set -- again "Try again, keeping everything already finished"
		UI_FM_IFS=$IFS
		IFS='
'
		for UI_FM_ROW in $UI_FM_LOGS; do
			set -- "$@" "${UI_FM_ROW%%	*}" "Read why it failed"
		done
		IFS=$UI_FM_IFS
		set -- "$@" log "Read the whole log" report "Save a report to attach when asking for help"
		UI_FM_PICK=$(UI_MENU "$UI_ACTION_TITLE did not finish" "It stopped after $UI_ELAPSED.\n\n${UI_FM_WHY:-The log says why.}${UI_FM_HINT:+\n\n$UI_FM_HINT}${UI_FM_REPORT:+\n\n$UI_FM_REPORT}" "$@") || return 1
		case "$UI_FM_PICK" in
			again) return 0 ;;
			log) UI_TEXT_FILE "$UI_ACTION_TITLE" "$UI_ACTION_LOG" ;;
			report)
				UI_FM_REPORT=$(python3 -I "$ROUX_ROOT/lib/build/build_report.py" save "$ROUX_ROOT" "$ROUX_OUT_ROOT/diagnostics" "$UI_ACTION_LOG" 2>&1) || :
				;;
			*)
				UI_FM_LOG=$(printf '%s\n' "$UI_FM_LOGS" | awk -F '\t' -v name="$UI_FM_PICK" '$1 == name { print $2; exit }')
				[ ! -f "$UI_FM_LOG" ] || UI_TEXT_FILE "$UI_FM_PICK at its first error" "$UI_FM_LOG" error
				;;
		esac
	done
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
		if [ -n "${UI_ACTION_COMMAND:-}" ]; then
			printf 'Command: %s\n\n' "$UI_ACTION_COMMAND"
		else
			printf 'Command:'
			printf ' %s' "$@"
			printf '\n\n'
		fi
	} >"$UI_ACTION_LOG"
	: >"$UI_ACTION_STATUS"

	UI_CANCELLED=0
	UI_STARTED=$(date +%s)
	UI_OLD_TRAPS=$(trap)
	UI_CLOSING=0
	trap 'UI_CANCELLED=1' INT HUP
	trap 'UI_CANCELLED=1 UI_CLOSING=1' TERM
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
	printf 'title=%s\nlog=%s\npid=%s\nstart=%s\nsince=%s\n' "$UI_ACTION_TITLE" "$UI_ACTION_LOG" "$UI_ACTION_PID" \
		"$(sed 's/.*) //' "/proc/$UI_ACTION_PID/stat" 2>/dev/null | cut -d ' ' -f 20)" "$UI_STARTED" 2>/dev/null >"$ROUX_ROOT/.state/action" || :
	UI_TUI follow "$UI_ACTION_TITLE" "$UI_ACTION_LOG" "$UI_ACTION_PID" || :
	[ "$UI_CANCELLED" -eq 0 ] || printf '\nCancelling, waiting for cleanup to finish...\n' >&2
	while kill -0 "$UI_ACTION_PID" 2>/dev/null; do
		wait "$UI_ACTION_PID" 2>/dev/null || :
	done
	trap - INT HUP TERM
	eval "$UI_OLD_TRAPS"
	rm -f "$ROUX_ROOT/.state/action"
	[ "$UI_CLOSING" -eq 0 ] || exit 130

	UI_ELAPSED=$(($(date +%s) - UI_STARTED))
	UI_ELAPSED=$(printf '%dm %02ds' "$((UI_ELAPSED / 60))" "$((UI_ELAPSED % 60))")
	UI_ACTION_RESULT=$(cat "$UI_ACTION_STATUS" 2>/dev/null || :)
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
			[ "${UI_FROM_MENU:-0}" -eq 1 ] || printf '%s complete in %s. Log: %s\n' "$UI_ACTION_TITLE" "$UI_ELAPSED" "$UI_ACTION_LOG" >&2
			return 0
			;;
		130)
			UI_MESSAGE "$UI_ACTION_TITLE cancelled" "The work was cancelled and its partial files cleaned up.\n\nLog: $UI_ACTION_LOG"
			[ "${UI_FROM_MENU:-0}" -eq 1 ] && return 0
			return 130
			;;
		*)
			[ ! -s "${ROUX_ROOT:-/nonexistent}/.state/stopped" ] || UI_MESSAGE "$UI_ACTION_TITLE stopped" "$(cat "$ROUX_ROOT/.state/stopped")"
			rm -f "${ROUX_ROOT:-/nonexistent}/.state/stopped"
			if [ "${UI_FROM_MENU:-0}" -eq 1 ]; then
				if UI_FAILED_MENU; then
					UI_RUN_ACTION "$UI_ACTION_TITLE" "$@"
					return $?
				fi
				return "$UI_ACTION_RESULT"
			fi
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
