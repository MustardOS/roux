#!/bin/sh

ROUX_CONTROL() {
	python3 -I "$ROUX_ROOT/lib/run/control.py" "$1" "$ROUX_ROOT"
}

# Every run adds its main steps here, so another Roux can show them.
ROUX_EVENT() {
	[ -z "${ROUX_INSTANCE:-}" ] || printf '%s\n' "$*" 2>/dev/null >>"$ROUX_ROOT/.state/log" || :
}

# Keeps the terminal for a run of screens, so the command line does not show between them.
ROUX_SCREENS() {
	UI_STATE_DIR=$ROUX_ROOT/.state
	ROUX_ICONS=${ROUX_ICONS:-$(sed -n 's/^ROUX_ICONS=//p' "$ROUX_ROOT/config/local.conf" 2>/dev/null || :)}
	ROUX_KITCHEN=${ROUX_KITCHEN:-$(sed -n 's/^ROUX_KITCHEN=//p' "$ROUX_ROOT/config/local.conf" 2>/dev/null || :)}
	ROUX_FACTS=${ROUX_FACTS:-$(sed -n 's/^ROUX_FACTS=//p' "$ROUX_ROOT/config/local.conf" 2>/dev/null || :)}
	export ROUX_ICONS ROUX_KITCHEN ROUX_FACTS
	UI_HOLD
	unset UI_STATE_DIR
	trap UI_RELEASE EXIT
	trap 'exit 130' INT TERM
	ROUX_SN_CODE=0
	"$@" || ROUX_SN_CODE=$?
	trap - EXIT INT TERM
	UI_RELEASE
	return "$ROUX_SN_CODE"
}

ROUX_WATCH() {
	ROUX_WT_CODE=0
	ROUX_WT=$(ROUX_CONTROL view) || ROUX_WT_CODE=$?
	case "$ROUX_WT_CODE" in
		0) ;;
		2) UI_MESSAGE "Watch Roux" "$ROUX_WT"; return 0 ;;
		3) UI_MESSAGE "Watch Roux" "No other Roux is running."; return 0 ;;
		*) return 1 ;;
	esac
	{
		read -r ROUX_WT_TITLE
		read -r ROUX_WT_LOG
		read -r ROUX_WT_PID
		read -r ROUX_WT_SINCE
		read -r ROUX_WT_OUTPUT
	} <<ROUX_WATCH_VIEW
$ROUX_WT
ROUX_WATCH_VIEW
	ROUX_OUT_ROOT=$ROUX_WT_OUTPUT UI_DISK_PATH=$ROUX_WT_OUTPUT UI_FOLLOW_HOLD=1 UI_FOLLOW_WATCH=$ROUX_WT_SINCE \
		UI_TUI follow "Watching $ROUX_WT_TITLE" "$ROUX_WT_LOG" "$ROUX_WT_PID" || :
}

ROUX_STOP() {
	ROUX_ST_CODE=0
	ROUX_ST_ASK=$(ROUX_CONTROL ask) || ROUX_ST_CODE=$?
	case "$ROUX_ST_CODE" in
		0) ;;
		3) UI_MESSAGE "Stop Roux" "No other Roux is running."; return 0 ;;
		*) return 1 ;;
	esac
	if [ "${1:-}" != --yes ]; then
		[ -t 0 ] || ROUX_DIE "Add --yes to stop it without being asked"
		UI_CONFIRM "Stop the running Roux" "$ROUX_ST_ASK" || return 1
	fi
	if [ "${UI_HELD:-0}" = 1 ]; then
		printf '\033[H\033[2J\n  \033[1mStop Roux\033[0m\n\n  Stopping it and cleaning up...\n' >&2
	else
		printf 'Stopping it and cleaning up...\n' >&2
	fi
	ROUX_ST_CODE=0
	ROUX_ST_TEXT=$(ROUX_CONTROL stop) || ROUX_ST_CODE=$?
	UI_MESSAGE "Stop Roux" "$ROUX_ST_TEXT"
	return "$ROUX_ST_CODE"
}

# Succeeds once the other Roux has finished or been stopped, so this one can carry on.
ROUX_INSTANCE_MENU() {
	while :; do
		ROUX_IU_CODE=0
		ROUX_IU_TEXT=$(ROUX_CONTROL status) || ROUX_IU_CODE=$?
		case "$ROUX_IU_CODE" in
			0) ;;
			3) return 0 ;;
			*) return 1 ;;
		esac
		ROUX_IU=$(UI_MENU_CONTEXT=running UI_MENU_QUITS=1 UI_MENU "Roux is already running" "$ROUX_IU_TEXT\n\nOnly one Roux can run at a time." \
			watch "Watch what it is doing, without affecting it" \
			stop "Stop it and clean up" \
			again "Check again") || return 1
		case "$ROUX_IU" in
			watch) ROUX_WATCH || return 1 ;;
			stop) ! ROUX_STOP || return 0 ;;
		esac
	done
}

ROUX_ONE_INSTANCE() {
	[ -z "${ROUX_VM_INSIDE:-}" ] || return 0
	while :; do
		ROUX_OI_CODE=0
		ROUX_OI_TEXT=$(python3 -I "$ROUX_ROOT/lib/run/instance.py" "$ROUX_ROOT" "$$" "$@" 2>&1) || ROUX_OI_CODE=$?
		case "$ROUX_OI_CODE" in
			2)
				ROUX_INSTANCE=$$
				export ROUX_INSTANCE
				return 0
				;;
			1) ;;
			*) return 0 ;;
		esac
		if [ -t 0 ] && [ -t 1 ]; then
			ROUX_SCREENS ROUX_INSTANCE_MENU || exit 1
		else
			printf 'Roux is already running\n\n%s\n\nOnly one Roux can run at a time. ./roux watch shows what it is doing, and ./roux stop ends it and cleans up.\n' "$ROUX_OI_TEXT" >&2
			exit 1
		fi
	done
}

ROUX_INSTANCE_PLACES() {
	[ -z "${ROUX_VM_INSIDE:-}" ] && [ "${ROUX_INSTANCE:-}" = "$$" ] || return 0
	printf 'workspace=%s\noutput=%s\ntemp=%s\nmemory=%s\ndisk=%s\npause=%s\nsources=%s\n' "$ROUX_WORKSPACE" "$ROUX_OUT_ROOT" "$TMPDIR" \
		"$ROUX_MEMORY_RESERVE_MIB" "$ROUX_DISK_RESERVE_GIB" "$ROUX_PAUSE_MINUTES" "$ROUX_SOURCES" >>"$ROUX_ROOT/.state/running"
	[ -z "${ROUX_WAIT_IDLE:-}" ] || printf 'idle=%s\n' "$ROUX_WAIT_IDLE" >>"$ROUX_ROOT/.state/running"
	rm -f "$ROUX_ROOT/.state/stopped"
	setsid python3 "$ROUX_ROOT/lib/run/guard.py" "$ROUX_ROOT" "$$" </dev/null >/dev/null 2>&1 8>&- &
}
