#!/bin/sh

ROUX_BASE_TOOL=$ROUX_ROOT/tools/basekit.py

ROUX_BASE_KIT() {
	printf '%s/images/base/%s' "$ROUX_ROOT" "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')"
}

ROUX_BASE_EDIT() {
	printf '%s/base-edit/%s' "$ROUX_WORKSPACE" "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')"
}

ROUX_BASE_PRINT() {
	ROUX_BP_SUM=$(find "$1" -maxdepth 1 -type f -print | LC_ALL=C sort | xargs sha256sum | sed "s#  $1/#  #" | sha256sum)
	printf '%s' "${ROUX_BP_SUM%% *}"
}

ROUX_BASE_LIST() {
	{
		printf 'DEVICE\tPARTS\n'
		for ROUX_BL_KIT in "$ROUX_ROOT"/images/base/*/; do
			[ -f "$ROUX_BL_KIT/layout.json" ] || continue
			ROUX_BL_NAME=$(basename "$ROUX_BL_KIT")
			ROUX_BL_PARTS=$(cd "$ROUX_BL_KIT" && ls ./*.img.xz | sed 's#^\./##; s#\.img\.xz$##' | tr '\n' ' ')
			printf '%s\t%s\n' "$ROUX_BL_NAME" "${ROUX_BL_PARTS% }"
		done
	} | ROUX_INFO table
}

ROUX_BASE_NEW() {
	[ "$#" -ge 2 ] && [ "$#" -le 3 ] || ROUX_DIE "Usage: ./roux base new DEVICE IMAGE [ROOTFS-PARTITION]"
	ROUX_BN_KIT=$(ROUX_BASE_KIT "$1")
	[ ! -e "$ROUX_BN_KIT" ] || ROUX_DIE "$ROUX_BN_KIT already exists"
	[ -r "$2" ] || ROUX_DIE "Cannot read $2"
	python3 -I "$ROUX_BASE_TOOL" split "$2" "$ROUX_BN_KIT" "${3:-rootfs}" || ROUX_DIE "$2 could not be split"
	ROUX_LOG "Made $ROUX_BN_KIT"
	cat <<ROUX_BN_NEXT

Next, for $1:
  1. Add its line to config/release/image.conf: PLATFORM|$(printf '%s' "$1" | tr '[:lower:]' '[:upper:]')|<rootfs partition number>
  2. Give it a device folder in the internal repository (internal/device/$(basename "$ROUX_BN_KIT")).
  3. Check the partitions with ./roux base unpack $1, then build it with ./roux image $1.
ROUX_BN_NEXT
}

ROUX_BASE_UNPACK() {
	[ "$#" -eq 1 ] || ROUX_DIE "Usage: ./roux base unpack DEVICE|userdata"
	ROUX_BU_EDIT=$(ROUX_BASE_EDIT "$1")
	mkdir -p "$(dirname "$ROUX_BU_EDIT")"
	if [ "$1" = userdata ]; then
		mkdir -p "$ROUX_BU_EDIT"
		xz -dc "$ROUX_ROOT/images/user/userdata.img.xz" >"$ROUX_BU_EDIT/userdata.img" || ROUX_DIE "Could not unpack userdata"
	else
		ROUX_BU_KIT=$(ROUX_BASE_KIT "$1")
		[ -f "$ROUX_BU_KIT/layout.json" ] || ROUX_DIE "No base image for $1 in images/base (see ./roux base list)"
		python3 -I "$ROUX_BASE_TOOL" unpack "$ROUX_BU_KIT" "$ROUX_BU_EDIT" || ROUX_DIE "Could not unpack $1"
	fi
	ROUX_OK "Unpacked into $ROUX_BU_EDIT. Edit the .img files (or layout.json), then run ./roux base pack $1"
}

ROUX_BASE_PACK() {
	[ "$#" -eq 1 ] || ROUX_DIE "Usage: ./roux base pack DEVICE|userdata"
	ROUX_BK_EDIT=$(ROUX_BASE_EDIT "$1")
	[ -d "$ROUX_BK_EDIT" ] || ROUX_DIE "Nothing unpacked for $1, so run ./roux base unpack $1 first"
	if [ "$1" = userdata ]; then
		xz -9e -T1 -c "$ROUX_BK_EDIT/userdata.img" >"$ROUX_ROOT/images/user/userdata.img.xz.new" || ROUX_DIE "Could not pack userdata"
		mv -f "$ROUX_ROOT/images/user/userdata.img.xz.new" "$ROUX_ROOT/images/user/userdata.img.xz"
		ROUX_OK "Packed images/user/userdata.img.xz"
		return
	fi
	ROUX_BK_KIT=$(ROUX_BASE_KIT "$1")
	python3 -I "$ROUX_BASE_TOOL" pack "$ROUX_BK_EDIT" "$ROUX_BK_KIT" || ROUX_DIE "Could not pack $1"
	python3 -I "$ROUX_BASE_TOOL" join "$ROUX_BK_KIT" "$ROUX_BK_EDIT/.check.img" >/dev/null || ROUX_DIE "The packed base image for $1 does not join, see the message above"
	rm -f "$ROUX_BK_EDIT/.check.img"
	ROUX_OK "Packed $ROUX_BK_KIT"
}

ROUX_BASE_RIP() (
	[ "$#" -ge 2 ] && [ "$#" -le 3 ] || ROUX_DIE "Usage: ./roux base rip DEVICE SRC [ROOTFS-PARTITION], with SRC a card such as /dev/sdd or a full disk image"
	ROUX_BR_NAME=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')
	case "$ROUX_BR_NAME" in '' | [!a-z0-9]* | *[!a-z0-9._-]*) ROUX_DIE "Use a simple device name" ;; esac
	ROUX_BR_KIT=$(ROUX_BASE_KIT "$1")
	ROUX_BR_OUT=$ROUX_WORKSPACE/rip/$ROUX_BR_NAME
	ROUX_BR_SOURCE=$2
	MTOOLS_SKIP_CHECK=1
	export MTOOLS_SKIP_CHECK
	[ ! -e "$ROUX_BR_KIT" ] || ROUX_DIE "$ROUX_BR_KIT already exists"
	[ -e "$ROUX_BR_SOURCE" ] || ROUX_DIE "No such card or image: $ROUX_BR_SOURCE"
	ROUX_BR_GRANTED=
	trap '[ -z "$ROUX_BR_GRANTED" ] || ${ROUX_SUDO:-sudo} setfacl -x "u:$(id -un)" "$ROUX_BR_SOURCE"' EXIT
	trap 'exit 130' INT HUP TERM
	if [ ! -r "$ROUX_BR_SOURCE" ]; then
		[ -b "$ROUX_BR_SOURCE" ] || ROUX_DIE "Cannot read $ROUX_BR_SOURCE"
		ROUX_LOG "Asking for permission to read $ROUX_BR_SOURCE"
		${ROUX_SUDO:-sudo} setfacl -m "u:$(id -un):r" "$ROUX_BR_SOURCE" || ROUX_DIE "Could not get read access to $ROUX_BR_SOURCE"
		ROUX_BR_GRANTED=1
	fi
	mkdir -p "$ROUX_WORKSPACE/rip"
	if ! mkdir "$ROUX_BR_OUT" 2>/dev/null; then
		ROUX_BR_OUT=$(mktemp -d "$ROUX_BR_OUT.XXXXXX")
	fi
	ROUX_BR_PLAN=$(python3 -I "$ROUX_ROOT/tools/rip.py" plan "$ROUX_BR_SOURCE" ${3:+"$3"} 2>"$ROUX_BR_OUT/table.txt") || {
		cat "$ROUX_BR_OUT/table.txt"
		ROUX_DIE "Could not find the rootfs on $ROUX_BR_SOURCE"
	}
	sed 's/^# //' "$ROUX_BR_OUT/table.txt"
	set -- "$1" "$ROUX_BR_SOURCE" $ROUX_BR_PLAN
	python3 -I "$ROUX_ROOT/tools/rip.py" boot "$2" "$ROUX_BR_OUT" >/dev/null || ROUX_DIE "Could not inspect the stock boot configuration"
	ROUX_LOG "Copying everything before the rootfs ($(($4 / 1048576)) MiB)"
	dd if="$2" of="$ROUX_BR_OUT/head.img" iflag=count_bytes count="$4" bs=4M conv=sparse status=none || ROUX_DIE "Could not copy the start of $2"
	ROUX_LOG "Copying the stock rootfs ($(($5 / 1048576)) MiB, sparse)"
	dd if="$2" of="$ROUX_BR_OUT/rootfs.img" iflag=skip_bytes,count_bytes skip="$4" count="$5" bs=4M conv=sparse status=none || ROUX_DIE "Could not copy the rootfs of $2"
	if [ -n "$ROUX_BR_GRANTED" ]; then
		${ROUX_SUDO:-sudo} setfacl -x "u:$(id -un)" "$ROUX_BR_SOURCE" || ROUX_DIE "Could not release read access"
		ROUX_BR_GRANTED=
	fi
	ROUX_LOG "Looking through the stock rootfs"
	ROUX_BR_RC=0
	python3 -I "$ROUX_ROOT/tools/rip.py" analyse "$ROUX_BR_OUT/rootfs.img" "$ROUX_BR_OUT/rootfs" >/dev/null || ROUX_BR_RC=$?
	ROUX_BR_NOTE=
	ROUX_BR_PART=
	ROUX_BR_FILE=
	if [ "$ROUX_BR_RC" = 3 ]; then
		rm -rf "${ROUX_BR_OUT:?}/rootfs"
		ROUX_BR_FOUND=$(python3 -I "$ROUX_ROOT/tools/rip.py" embedded "$ROUX_BR_OUT/head.img" "$4" "$ROUX_BR_OUT") || ROUX_DIE "Partition $3 holds no system, and no system image was found in the boot partitions"
		ROUX_BR_PART=$(printf '%s' "$ROUX_BR_FOUND" | cut -d ' ' -f 1)
		ROUX_BR_OFFSET=$(printf '%s' "$ROUX_BR_FOUND" | cut -d ' ' -f 2)
		ROUX_BR_FILE=$(printf '%s' "$ROUX_BR_FOUND" | cut -d ' ' -f 3-)
		ROUX_LOG "Partition $3 is a data partition, so looking through $ROUX_BR_FILE on partition $ROUX_BR_PART instead"
		python3 -I "$ROUX_ROOT/tools/rip.py" analyse "$ROUX_BR_OUT/system.img" "$ROUX_BR_OUT/rootfs" >/dev/null || ROUX_DIE "Could not read the stock system image"
		rm -f "$ROUX_BR_OUT/system.img"
		mdel -i "$ROUX_BR_OUT/head.img@@$ROUX_BR_OFFSET" "$ROUX_BR_FILE" || ROUX_DIE "Could not take the stock system image out of the boot partition"
		ROUX_BR_NOTE="Partition $3 holds no full system (no C library). The stock system is the squashfs $ROUX_BR_FILE on partition $ROUX_BR_PART, which the stock boot loads from there. The base image's copy of partition $ROUX_BR_PART leaves it out."
	elif [ "$ROUX_BR_RC" != 0 ]; then
		ROUX_DIE "Could not read the stock rootfs"
	fi
	ROUX_BR_SCRUBBED=$(python3 -I "$ROUX_ROOT/tools/rip.py" scrub "$ROUX_BR_OUT/head.img" "$4" ${ROUX_BR_PART:+"$ROUX_BR_PART" "$ROUX_BR_FILE"}) || ROUX_DIE "Could not clean the boot partitions"
	if [ -n "$ROUX_BR_SCRUBBED" ]; then
		ROUX_LOG "Left out of the base image, as they belong to the stock system:"
		printf '%s\n' "$ROUX_BR_SCRUBBED" | sed 's/^/\t/'
		ROUX_BR_NOTE="${ROUX_BR_NOTE:+$ROUX_BR_NOTE
}Left out of the base image: $(printf '%s' "$ROUX_BR_SCRUBBED" | tr '\n' ';' | sed 's/;/; /g')"
	fi
	if [ "$6" = 1 ]; then
		python3 -I "$ROUX_ROOT/tools/basekit.py" from-rip "$ROUX_BR_OUT/head.img" "$ROUX_BR_KIT" "$3" "$ROUX_BR_OUT/root.json" || ROUX_DIE "Could not make the base image"
		ROUX_LOG "Made $ROUX_BR_KIT"
		find "$ROUX_BR_KIT" -name '*.xz' -size +95M | while read -r ROUX_BR_BIG; do
			ROUX_WARN "$(basename "$ROUX_BR_BIG") is $(($(stat -c %s "$ROUX_BR_BIG") / 1048576)) MiB, over GitHub's 100MB file limit. Trim it with ./roux base unpack $1 and ./roux base pack $1"
		done
	else
		ROUX_LOG "No base image: the rootfs is the last partition and the table has no room for a userdata partition after it"
	fi
	{ cat "$ROUX_BR_OUT/boot.txt" 2>/dev/null; [ -z "$ROUX_BR_NOTE" ] || printf '%s\n' "$ROUX_BR_NOTE"; cat "$ROUX_BR_OUT/rootfs/report.txt"; } >"$ROUX_BR_OUT/report.txt"
	rm -f "$ROUX_BR_OUT/head.img" "$ROUX_BR_OUT/rootfs.img" "$ROUX_BR_OUT/table.txt"
	cat "$ROUX_BR_OUT/report.txt"
	ROUX_OK "The report, boot files, stock modules, firmware and vendor libraries are in $ROUX_BR_OUT"
)

ROUX_BASE_NAME() {
	[ "$#" -eq 3 ] || ROUX_DIE "Usage: ./roux base name DEVICE PARTITION NAME, such as ./roux base name RK-G350-V 2 rootfs"
	ROUX_BN_KIT=$(ROUX_BASE_KIT "$1")
	[ -r "$ROUX_BN_KIT/layout.json" ] || ROUX_DIE "No base image at $ROUX_BN_KIT"
	python3 -I "$ROUX_ROOT/tools/basekit.py" name "$ROUX_BN_KIT" "$2" "$3" || ROUX_DIE "The partition was not renamed"
}

ROUX_BASE_BOOTFS() {
	[ "$#" -ge 3 ] || ROUX_DIE "Usage: ./roux base bootfs DEVICE PARTITION MIB [DROP]..., such as ./roux base bootfs TUI-SMPRO-S 1 32 partitions"
	ROUX_BF_KIT=$(ROUX_BASE_KIT "$1")
	[ -r "$ROUX_BF_KIT/layout.json" ] || ROUX_DIE "No base image at $ROUX_BF_KIT"
	shift
	ROUX_LOG "Rebuilding partition $1 of $ROUX_BF_KIT as a $2 MiB FAT labelled BOOT"
	python3 -I "$ROUX_ROOT/tools/basekit.py" bootfs "$ROUX_BF_KIT" "$1" "$2" BOOT "$@" || ROUX_DIE "The boot partition was not rebuilt"
}

ROUX_BASE() {
	[ "$#" -gt 0 ] || ROUX_DIE "Usage: ./roux base list|new|rip|probe|trial|unpack|pack|bootfs|name ..."
	ROUX_BA_ACTION=$1
	shift
	case "$ROUX_BA_ACTION" in
		list) ROUX_BASE_LIST ;;
		new) ROUX_BASE_NEW "$@" ;;
		unpack) ROUX_BASE_UNPACK "$@" ;;
		pack) ROUX_BASE_PACK "$@" ;;
		rip) ROUX_BASE_RIP "$@" ;;
		probe | trial) MTOOLS_SKIP_CHECK=1 python3 -I "$ROUX_ROOT/tools/rip.py" "$ROUX_BA_ACTION" "$@" ;;
		bootfs) ROUX_BASE_BOOTFS "$@" ;;
		name) ROUX_BASE_NAME "$@" ;;
		*) ROUX_DIE "Unknown base action $ROUX_BA_ACTION, use list, new, rip, probe, trial, unpack, pack, bootfs or name" ;;
	esac
}
