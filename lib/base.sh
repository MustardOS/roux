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

ROUX_BASE_RIP() {
	[ "$#" -ge 2 ] && [ "$#" -le 3 ] || ROUX_DIE "Usage: ./roux base rip DEVICE SRC [ROOTFS-PARTITION], with SRC a card such as /dev/sdd or a full disk image"
	ROUX_BR_NAME=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')
	ROUX_BR_KIT=$(ROUX_BASE_KIT "$1")
	ROUX_BR_OUT=$ROUX_WORKSPACE/rip/$ROUX_BR_NAME
	ROUX_BR_SOURCE=$2
	MTOOLS_SKIP_CHECK=1
	export MTOOLS_SKIP_CHECK
	[ ! -e "$ROUX_BR_KIT" ] || ROUX_DIE "$ROUX_BR_KIT already exists"
	[ -e "$ROUX_BR_SOURCE" ] || ROUX_DIE "No such card or image: $ROUX_BR_SOURCE"
	ROUX_BR_GRANTED=
	if [ ! -r "$ROUX_BR_SOURCE" ]; then
		[ -b "$ROUX_BR_SOURCE" ] || ROUX_DIE "Cannot read $ROUX_BR_SOURCE"
		ROUX_LOG "Asking for permission to read $ROUX_BR_SOURCE"
		${ROUX_SUDO:-sudo} setfacl -m "u:$(id -un):r" "$ROUX_BR_SOURCE" || ROUX_DIE "Could not get read access to $ROUX_BR_SOURCE"
		ROUX_BR_GRANTED=1
	fi
	rm -rf "${ROUX_BR_OUT:?}"
	mkdir -p "$ROUX_BR_OUT"
	ROUX_BR_PLAN=$(python3 -I "$ROUX_ROOT/tools/rip.py" plan "$ROUX_BR_SOURCE" ${3:+"$3"} 2>"$ROUX_BR_OUT/table.txt") || {
		cat "$ROUX_BR_OUT/table.txt"
		[ -z "$ROUX_BR_GRANTED" ] || ${ROUX_SUDO:-sudo} setfacl -x "u:$(id -un)" "$ROUX_BR_SOURCE"
		ROUX_DIE "Could not find the rootfs on $ROUX_BR_SOURCE"
	}
	sed 's/^# //' "$ROUX_BR_OUT/table.txt"
	set -- "$1" "$ROUX_BR_SOURCE" $ROUX_BR_PLAN
	python3 -I "$ROUX_ROOT/tools/rip.py" boot "$2" "$ROUX_BR_OUT" >/dev/null || :
	ROUX_LOG "Copying everything before the rootfs ($(($4 / 1048576)) MiB)"
	dd if="$2" of="$ROUX_BR_OUT/head.img" iflag=count_bytes count="$4" bs=4M conv=sparse status=none || ROUX_DIE "Could not copy the start of $2"
	ROUX_LOG "Copying the stock rootfs ($(($5 / 1048576)) MiB, sparse)"
	dd if="$2" of="$ROUX_BR_OUT/rootfs.img" iflag=skip_bytes,count_bytes skip="$4" count="$5" bs=4M conv=sparse status=none || ROUX_DIE "Could not copy the rootfs of $2"
	[ -z "$ROUX_BR_GRANTED" ] || ${ROUX_SUDO:-sudo} setfacl -x "u:$(id -un)" "$2"
	ROUX_LOG "Looking through the stock rootfs"
	ROUX_BR_RC=0
	python3 -I "$ROUX_ROOT/tools/rip.py" analyse "$ROUX_BR_OUT/rootfs.img" "$ROUX_BR_OUT/rootfs" >/dev/null 2>&1 || ROUX_BR_RC=$?
	ROUX_BR_NOTE=
	if [ "$ROUX_BR_RC" = 3 ]; then
		rm -rf "${ROUX_BR_OUT:?}/rootfs"
		ROUX_BR_FOUND=$(python3 -I "$ROUX_ROOT/tools/rip.py" embedded "$2" "$4" "$ROUX_BR_OUT") || ROUX_DIE "Partition $3 holds no system, and no system image was found in the boot partitions"
		ROUX_BR_PART=$(printf '%s' "$ROUX_BR_FOUND" | cut -d ' ' -f 1)
		ROUX_BR_OFFSET=$(printf '%s' "$ROUX_BR_FOUND" | cut -d ' ' -f 2)
		ROUX_BR_FILE=$(printf '%s' "$ROUX_BR_FOUND" | cut -d ' ' -f 3-)
		ROUX_LOG "Partition $3 is a data partition, so looking through $ROUX_BR_FILE on partition $ROUX_BR_PART instead"
		python3 -I "$ROUX_ROOT/tools/rip.py" analyse "$ROUX_BR_OUT/system.img" "$ROUX_BR_OUT/rootfs" >/dev/null || ROUX_DIE "Could not read the stock system image"
		rm -f "$ROUX_BR_OUT/system.img"
		mdel -i "$ROUX_BR_OUT/head.img@@$ROUX_BR_OFFSET" "$ROUX_BR_FILE" || ROUX_DIE "Could not take the stock system image out of the boot partition"
		ROUX_BR_NOTE="Partition $3 is a data partition (no /sbin/init, /bin/sh or /usr/lib). The stock system is the squashfs $ROUX_BR_FILE on partition $ROUX_BR_PART, mounted by the kernel's built-in initramfs; MustardOS needs a kernel command line that mounts its own rootfs instead. The base image's copy of partition $ROUX_BR_PART leaves it out."
	elif [ "$ROUX_BR_RC" != 0 ]; then
		ROUX_DIE "Could not read the stock rootfs"
	fi
	if [ "$6" = 1 ]; then
		python3 -I "$ROUX_ROOT/tools/basekit.py" split "$ROUX_BR_OUT/head.img" "$ROUX_BR_KIT" "$3" >/dev/null || ROUX_DIE "Could not make the base image"
		python3 -I "$ROUX_ROOT/tools/basekit.py" root "$ROUX_BR_KIT" "$ROUX_BR_OUT/root.json" || ROUX_DIE "Could not record how the bootloader finds the rootfs"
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
}

ROUX_BASE() {
	[ "$#" -gt 0 ] || ROUX_DIE "Usage: ./roux base list|new|rip|unpack|pack ..."
	ROUX_BA_ACTION=$1
	shift
	case "$ROUX_BA_ACTION" in
		list) ROUX_BASE_LIST ;;
		new) ROUX_BASE_NEW "$@" ;;
		unpack) ROUX_BASE_UNPACK "$@" ;;
		pack) ROUX_BASE_PACK "$@" ;;
		rip) ROUX_BASE_RIP "$@" ;;
		*) ROUX_DIE "Unknown base action $ROUX_BA_ACTION, use list, new, rip, unpack or pack" ;;
	esac
}
