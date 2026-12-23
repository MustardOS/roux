#!/bin/sh

ROUX_SOURCES_TOOL() {
	if ROUX_OUTSIDE && ROUX_VM_TOOL ready; then
		ROUX_CURL=curl ROUX_VM_RUN python3 -I "$ROUX_ROOT/lib/build/sources.py" "$@"
		return $?
	fi
	ROUX_ST_CURL=$ROUX_HOST/bin/curl
	"$ROUX_ST_CURL" --version >/dev/null 2>&1 || ROUX_ST_CURL=curl
	ROUX_CURL=$ROUX_ST_CURL python3 -I "$ROUX_ROOT/lib/build/sources.py" "$@"
}

ROUX_CHECK_SOURCES() {
	if [ "${1:-}" = --upstream ]; then
		shift
		ROUX_SOURCES_TOOL upstream "$ROUX_SOURCES" "$@"
		return $?
	fi
	[ "$#" -eq 0 ] || USAGE
	ROUX_CS_SUMMARY=$(mktemp)
	ROUX_CS_CODE=0
	ROUX_SOURCES_TOOL hosts "$ROUX_OUT_ROOT" "$ROUX_CS_SUMMARY" >/dev/null || ROUX_CS_CODE=$?
	cat "$ROUX_CS_SUMMARY"
	ROUX_SOURCES_TOOL status "$ROUX_SOURCES" "$ROUX_OUT_ROOT" "$ROUX_CS_SUMMARY" >/dev/null || ROUX_CS_CODE=$?
	cat "$ROUX_CS_SUMMARY"
	rm -f "$ROUX_CS_SUMMARY"
	return "$ROUX_CS_CODE"
}

ROUX_STARTUP_RUN() {
	ROUX_SR_DIR=$1
	rm -f "$ROUX_SR_DIR/host.failed"
	{ ROUX_HOST_CHECK check >"$ROUX_SR_DIR/host.txt" 2>&1 || : >"$ROUX_SR_DIR/host.failed"; } &
	ROUX_SR_HOST=$!
	[ -z "${ROUX_UPDATED:-}" ] || printf '%s\n\n' "$ROUX_UPDATED"
	printf '>>> Checking source hosts\n'
	ROUX_SOURCES_TOOL hosts "$ROUX_OUT_ROOT" "$ROUX_SR_DIR/hosts.txt" || :
	printf '\n>>> Checking this machine\n'
	wait "$ROUX_SR_HOST" || :
	cat "$ROUX_SR_DIR/host.txt"
	ROUX_SR_MACHINE=$(python3 -I "$ROUX_ROOT/lib/host/machine.py" 2>/dev/null) || :
	[ -z "$ROUX_SR_MACHINE" ] || printf '\n%s\n' "$ROUX_SR_MACHINE"
	printf '\n>>> Checking storage speed\n'
	python3 -I "$ROUX_ROOT/lib/host/storage.py" 2>/dev/null || :
	printf '\n>>> Checking recipe sources\n'
	ROUX_SOURCES_TOOL status "$ROUX_SOURCES" "$ROUX_OUT_ROOT" "$ROUX_SR_DIR/sources.txt" --quick || :
	printf '\n>>> Checking for package updates\n'
	python3 -I "$ROUX_ROOT/lib/build/recipes.py" toast "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" >"$ROUX_SR_DIR/updates.txt" 2>/dev/null || :
	cat "$ROUX_SR_DIR/updates.txt"
	return 0
}

ROUX_STARTUP_CHECK() {
	if [ "$ROUX_STARTUP_CHECK" != yes ]; then
		[ -z "${ROUX_UPDATED:-}" ] || UI_MESSAGE "Roux updated" "$ROUX_UPDATED"
		return 0
	fi
	ROUX_MENU_LOGS
	ROUX_SC_DIR=$ROUX_SESSION/startup
	mkdir -p "$ROUX_SC_DIR"
	UI_ACTION_COMMAND="./roux setup --check; ./roux check-sources"
	UI_FOLLOW_HOLD=1
	export UI_FOLLOW_HOLD
	UI_RUN_ACTION "Startup check" ROUX_STARTUP_RUN "$ROUX_SC_DIR" || :
	unset UI_ACTION_COMMAND UI_FOLLOW_HOLD
	unset ROUX_UPDATED
}
