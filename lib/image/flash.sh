#!/bin/sh

ROUX_FLASH_USAGE="Usage: ./roux flash [-c|--cookbook NAME] [-n|--no-verify] [-y|--yes] DEVICE|IMAGE TARGET, with TARGET a card such as /dev/sdd"

ROUX_FLASH() {
	ROUX_HOST_USES flash || exit 1
	ROUX_FL_VERIFY=verify
	ROUX_FL_YES=
	ROUX_FL_ARGS=
	while [ "$#" -gt 0 ]; do
		case "$1" in
			--no-verify) ROUX_FL_VERIFY= ;;
			--yes | -y) ROUX_FL_YES=1 ;;
			*) ROUX_FL_ARGS="$ROUX_FL_ARGS $1" ;;
		esac
		shift
	done
	ROUX_IMAGE_OPTIONS $ROUX_FL_ARGS
	set -- $ROUX_IO_REST
	[ "$#" -eq 2 ] || ROUX_DIE "$ROUX_FLASH_USAGE"
	ROUX_FL_TARGET=$2

	if [ -f "$1" ]; then
		ROUX_FL_IMAGE=$1
	else
		ROUX_CHECK_DEVICES "$1"
		ROUX_RELEASE_LOAD
		ROUX_FL_DEVICE=$(ROUX_DEVICE_TARGETS "$1")
		ROUX_FL_IMAGE=$ROUX_WORKSPACE/device/$(ROUX_IMAGE_PREFIX "$ROUX_IO_COOKBOOK")_${ROUX_FL_DEVICE}_${MUOS_VERSION}_${MUOS_CODENAME}.img
		[ -f "$ROUX_FL_IMAGE" ] || ROUX_DIE "No $ROUX_IO_COOKBOOK image for $ROUX_FL_DEVICE, so run ./roux image --cookbook $ROUX_IO_COOKBOOK $ROUX_FL_DEVICE"
	fi
	case "$ROUX_FL_IMAGE" in *.img | *.img.xz) ;; *) ROUX_DIE "$ROUX_FL_IMAGE is not an .img or .img.xz" ;; esac
	[ -b "$ROUX_FL_TARGET" ] || ROUX_DIE "$ROUX_FL_TARGET is not a block device. $ROUX_FLASH_USAGE"

	ROUX_FL_SIZE=$(python3 -I "$ROUX_ROOT/lib/image/flash.py" size "$ROUX_FL_IMAGE") || exit 1
	ROUX_FL_INFO=$(python3 -I "$ROUX_ROOT/lib/image/flash.py" check "$ROUX_FL_TARGET" "$ROUX_FL_SIZE") || exit 1

	printf '\n  Image   %s\n' "$ROUX_FL_IMAGE"
	printf '          %s, built %s\n' "$(numfmt --to=iec-i --suffix=B "$ROUX_FL_SIZE" | sed 's/[KMGT]/ &/')" "$(date -r "$ROUX_FL_IMAGE" '+%Y-%m-%d %H:%M')"
	printf '%s\n' "$ROUX_FL_INFO" | awk -F '\t' '
		$1 == "DISK" { printf "  Target  %s  %s  %s (%s)\n", $2, $3, $4, $5 }
		$1 == "PART" { printf "          %-12s %9s  %-12s %-6s %s\n", $2, $3, $4, $5, ($6 == "" ? "" : "mounted at " $6) }'
	printf '\n  Everything on %s will be replaced.\n\n' "$ROUX_FL_TARGET"

	if [ -z "$ROUX_FL_YES" ]; then
		[ -t 0 ] || ROUX_DIE "Not a terminal, so add --yes to flash without asking"
		printf 'Type the target (%s) to flash it: ' "$ROUX_FL_TARGET"
		read -r ROUX_FL_ANSWER || ROUX_FL_ANSWER=
		[ "$ROUX_FL_ANSWER" = "$ROUX_FL_TARGET" ] || ROUX_DIE "Nothing was written"
	fi

	for ROUX_FL_PART in $(printf '%s\n' "$ROUX_FL_INFO" | awk -F '\t' '$1 == "PART" && $6 != "" { print $2 }'); do
		ROUX_LOG "Unmounting $ROUX_FL_PART"
		udisksctl unmount --no-user-interaction -b "$ROUX_FL_PART" >/dev/null 2>&1 ||
			${ROUX_SUDO:-sudo} umount "$ROUX_FL_PART" ||
			ROUX_DIE "Could not unmount $ROUX_FL_PART"
	done

	ROUX_FL_GRANTED=
	if [ ! -w "$ROUX_FL_TARGET" ] || [ ! -r "$ROUX_FL_TARGET" ]; then
		ROUX_LOG "Asking for permission to write $ROUX_FL_TARGET"
		${ROUX_SUDO:-sudo} setfacl -m "u:$(id -un):rw" "$ROUX_FL_TARGET" || ROUX_DIE "Could not get write access to $ROUX_FL_TARGET"
		ROUX_FL_GRANTED=1
	fi

	ROUX_FL_START=$(date +%s)
	ROUX_FL_RC=0
	python3 -I "$ROUX_ROOT/lib/image/flash.py" write "$ROUX_FL_IMAGE" "$ROUX_FL_TARGET" $ROUX_FL_VERIFY || ROUX_FL_RC=$?
	[ -z "$ROUX_FL_GRANTED" ] || ${ROUX_SUDO:-sudo} setfacl -x "u:$(id -un)" "$ROUX_FL_TARGET" || :
	[ "$ROUX_FL_RC" = 0 ] || exit "$ROUX_FL_RC"

	ROUX_FL_TIME=$(($(date +%s) - ROUX_FL_START))
	if [ -n "$ROUX_FL_VERIFY" ]; then
		ROUX_OK "Flashed and verified $ROUX_FL_TARGET in $((ROUX_FL_TIME / 60))m$((ROUX_FL_TIME % 60))s; it is safe to remove"
	else
		ROUX_OK "Flashed $ROUX_FL_TARGET in $((ROUX_FL_TIME / 60))m$((ROUX_FL_TIME % 60))s (not verified); it is safe to remove"
	fi
}
