#!/bin/sh

ROUX_MENU_QUEUED() {
	ROUX_QUEUE rows | wc -l
}

# Queues a build with the menu's own architecture and platform, so changing them later does not change it.
ROUX_MENU_QUEUE_ADD() {
	if ROUX_QA_TEXT=$(ROUX_QUEUE add -a "$ROUX_ARCH" "$@" 2>&1); then
		UI_MESSAGE "Build queue" "$(printf '%s\n' "$ROUX_QA_TEXT" | head -n 1)\n\nSystem > Build queue shows what is waiting, and starts it."
	else
		UI_MESSAGE "Build queue" "$ROUX_QA_TEXT"
	fi
}

ROUX_MENU_QUEUE_NEW() {
	ROUX_QN=$(UI_MENU_CONTEXT=queue-add UI_MENU "Add to the queue" "Choose what to build later." \
		image "Device images" \
		release "Release images" \
		set "A package set" \
		overlay "An overlay" \
		toolchain "The cross toolchain") || return 0
	ROUX_MENU_LATER=yes
	ROUX_MENU_DO "$ROUX_QN"
	ROUX_MENU_LATER=
}

ROUX_MENU_QUEUE_REMOVE() {
	set --
	ROUX_QR_IFS=$IFS
	IFS='
'
	for ROUX_QR_ROW in $(ROUX_QUEUE rows); do
		set -- "$@" "${ROUX_QR_ROW%%	*}" "${ROUX_QR_ROW#*	}" off
	done
	IFS=$ROUX_QR_IFS
	ROUX_QR_PICKS=$(UI_CHECKLIST "Take builds off the queue" "Tick the builds to remove." "$@") || return 0
	for ROUX_QR_PICK in $(printf '%s\n' "$ROUX_QR_PICKS" | sort -rn); do
		ROUX_QUEUE remove "$ROUX_QR_PICK" >/dev/null || :
	done
}

ROUX_MENU_QUEUE() {
	while :; do
		ROUX_MQ_ROWS=$(ROUX_QUEUE rows | awk -F '\t' 'NR == 1 { print "Waiting:" } NR <= 8 { print "  ./roux " $2 } END { if (NR > 8) print "  and " NR - 8 " more" }')
		if [ -n "$ROUX_MQ_ROWS" ]; then
			set -- run "Start when nobody is using this computer" now "Start now" add "Add a build" remove "Take builds off"
		else
			ROUX_MQ_ROWS="Nothing is waiting."
			set -- add "Add a build"
		fi
		ROUX_MQ=$(UI_MENU_CONTEXT=queue UI_MENU "Build queue" "$ROUX_MQ_ROWS" "$@") || return 0
		case "$ROUX_MQ" in
			run) ROUX_MENU_RUN "Running the queue" queue run ;;
			now) ROUX_MENU_RUN "Running the queue" queue run --now ;;
			add) ROUX_MENU_QUEUE_NEW ;;
			remove) ROUX_MENU_QUEUE_REMOVE ;;
		esac
	done
}
