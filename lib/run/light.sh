#!/bin/sh

# Commands that only read, or only change the queue. They build nothing, so they also work while another Roux runs.
ROUX_LIGHT() {
	case "${1:-}" in
		explain | changes | queue | trophies | year | surprise | completion | complete) ;;
		*) return 0 ;;
	esac
	ROUX_LT_COMMAND=$1
	shift
	if [ "$ROUX_LT_COMMAND" = complete ] || [ "$ROUX_LT_COMMAND" = completion ]; then
		[ "$ROUX_LT_COMMAND" = complete ] && set -- words "$@" || set -- script "$@"
		exec python3 -I "$ROUX_ROOT/lib/extras/complete.py" "$@"
	fi
	ROUX_READ_SETTINGS "$ROUX_ROOT"
	ROUX_FIND_PLACES
	case "$ROUX_LT_COMMAND" in
		explain) [ $# -le 1 ] || ROUX_HELP explain; exec python3 -I "$ROUX_ROOT/lib/build/explain.py" "$ROUX_OUT_ROOT" "$@" ;;
		changes) [ $# -ge 1 ] || ROUX_HELP changes; exec python3 -I "$ROUX_ROOT/lib/image/changes.py" "$ROUX_WORKSPACE/manifest" "$@" ;;
		queue) ROUX_QUEUE "$@"; exit $? ;;
		trophies | year) [ $# -le 1 ] || ROUX_HELP "$ROUX_LT_COMMAND"; ROUX_RECORDS "$ROUX_LT_COMMAND" "$@"; exit $? ;;
		surprise) ROUX_SURPRISE_ME; exit $? ;;
	esac
}

ROUX_QUEUE() {
	python3 -I "$ROUX_ROOT/lib/run/waiting.py" "$ROUX_ROOT" "$ROUX_IDLE_MINUTES" "$@"
}

ROUX_RECORDS() {
	ROUX_RD_COMMAND=$1
	shift
	ROUX_CCACHE_BIN=$ROUX_OUT_ROOT/host/usr/bin/ccache python3 -I "$ROUX_ROOT/lib/extras/records.py" "$ROUX_RD_COMMAND" "$ROUX_OUT_ROOT" "$ROUX_WORKSPACE" "$@"
}

ROUX_SURPRISE_ME() {
	python3 -I "$ROUX_ROOT/lib/extras/surprise.py" "$ROUX_OUT_ROOT" "$ROUX_REPO_ROOT" "$@"
}
