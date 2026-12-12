#!/bin/sh

ROUX_BOOT_ROOT=$ROUX_ROOT/boot

ROUX_BOOT_FIELD() {
	python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ""))' "$ROUX_BOOT_ROOT/$1/boot.json" "$2"
}

ROUX_BOOT_LIST_FIELD() {
	python3 -I -c 'import json, sys; print(" ".join(json.load(open(sys.argv[1])).get(sys.argv[2], [])))' "$ROUX_BOOT_ROOT/$1/boot.json" "$2"
}

ROUX_BOOT_DEVICES() {
	for ROUX_BD in "$ROUX_BOOT_ROOT"/*/boot.json; do
		[ -f "$ROUX_BD" ] || continue
		ROUX_BD=${ROUX_BD%/boot.json}
		printf '%s\n' "${ROUX_BD##*/}"
	done
}

ROUX_BOOT_LIST() {
	python3 -I -c '
import glob, json, os, sys
print("DEVICE\tCHIP\tKIND\tBUILDS")
for path in sorted(glob.glob(os.path.join(sys.argv[1], "*", "boot.json"))):
    with open(path, encoding="utf-8") as handle:
        boot = json.load(handle)
    kind = boot.get("kind", "")
    what = "kernel %s, device tree, bootloader" % boot["kernel"] if boot.get("kernel") else "device tree, boot package, boot image"
    print("\t".join((os.path.basename(os.path.dirname(path)), boot.get("chip", ""), kind, what)))
' "$ROUX_BOOT_ROOT" | ROUX_INFO table
}

ROUX_BOOT_CHECK() {
	[ -f "$ROUX_BOOT_ROOT/$1/boot.json" ] || ROUX_DIE "No boot sources for $1 in boot/ (see ./roux boot list)"
}

ROUX_BOOT_UNXZ() {
	for ROUX_BU in "$1"/*.xz; do
		[ -f "$ROUX_BU" ] || continue
		ROUX_BU_NAME=${ROUX_BU##*/}
		xz -dc "$ROUX_BU" >"$2/${ROUX_BU_NAME%.xz}"
	done
}

ROUX_BOOT_ALLWINNER() {
	ROUX_BA_SRC=$ROUX_BOOT_ROOT/$1
	ROUX_BA_WORK=$2/work
	mkdir -p "$ROUX_BA_WORK"
	ROUX_BOOT_UNXZ "$ROUX_BA_SRC" "$ROUX_BA_WORK"
	cp "$ROUX_BA_SRC/boot_package.cfg" "$ROUX_BA_SRC/bootimg.json" "$ROUX_BA_WORK/"
	ROUX_LOG "Compiling the $1 device tree"
	dtc -q -I dts -O dtb -o "$ROUX_BA_WORK/dtb.bin" "$ROUX_BA_SRC/device.dts" || ROUX_DIE "The $1 device tree did not compile"
	ROUX_LOG "Packing the boot package"
	(cd "$ROUX_BA_WORK" && "$ROUX_ROOT/tools/boot/dragonsecboot" -pack boot_package.cfg) >"$ROUX_BA_WORK/dragonsecboot.log" 2>&1 ||
		{ cat "$ROUX_BA_WORK/dragonsecboot.log" >&2; ROUX_DIE "dragonsecboot could not pack the $1 boot package"; }
	[ -s "$ROUX_BA_WORK/boot_package.fex" ] || ROUX_DIE "dragonsecboot made no boot package for $1"
	ROUX_LOG "Packing the boot image"
	mkdir -p "$ROUX_BA_WORK/bootimg"
	cp "$ROUX_BA_WORK/bootimg.json" "$ROUX_BA_WORK/bootimg/bootimg.json"
	cp "$ROUX_BA_WORK/kernel" "$ROUX_BA_WORK/bootimg/kernel"
	cp "$ROUX_BA_SRC/ramdisk.gz" "$ROUX_BA_WORK/bootimg/ramdisk"
	python3 -I "$ROUX_ROOT/tools/bootimg.py" pack "$ROUX_BA_WORK/bootimg" "$2/boot.img" >/dev/null
	cp "$ROUX_BA_WORK/boot_package.fex" "$ROUX_BA_WORK/dtb.bin" "$ROUX_BA_WORK/boot0.img" "$ROUX_BA_WORK/env.img" "$2/"
}

ROUX_BOOT_ROCKCHIP() {
	ROUX_BR_SRC=$ROUX_BOOT_ROOT/$1
	ROUX_BR_KERNEL=$(ROUX_BOOT_FIELD "$1" kernel)
	ROUX_BR_DTB=$(ROUX_BOOT_FIELD "$1" dtb)
	ROUX_BR_MODULES=$(ROUX_BOOT_LIST_FIELD "$1" module_recipes)
	ROUX_LOG "Building the $ROUX_BR_KERNEL kernel${ROUX_BR_MODULES:+ and $ROUX_BR_MODULES}"
	"$ROUX_ROOT/roux" -a aarch64 build "$ROUX_BR_KERNEL" $ROUX_BR_MODULES || ROUX_DIE "The $ROUX_BR_KERNEL kernel did not build"
	ROUX_BR_PKG=$(ROUX_STAMP_OF "$ROUX_BR_KERNEL")
	ROUX_BR_PKG=${ROUX_BR_PKG%/stamp/*}/pkg/$ROUX_BR_KERNEL
	mkdir -p "$2/boot" "$2/bootloader"
	ROUX_BOOT_UNXZ "$ROUX_BR_SRC" "$2/boot"
	for ROUX_BR_LOADER in $(ROUX_BOOT_LIST_FIELD "$1" loader); do
		mv "$2/boot/$ROUX_BR_LOADER" "$2/bootloader/"
	done
	for ROUX_BR_FILE in $(ROUX_BOOT_LIST_FIELD "$1" boot_files); do
		cp "$ROUX_BR_SRC/$ROUX_BR_FILE" "$2/boot/"
	done
	cp "$ROUX_BR_PKG/boot/Image" "$2/boot/Image"
	ROUX_BR_INTERNAL=${ROUX_REPO_ROOT:-}/internal/device/$1/package/$ROUX_BR_DTB
	if [ -f "$ROUX_BR_INTERNAL" ]; then
		cp "$ROUX_BR_INTERNAL" "$2/boot/"
	elif [ -f "$ROUX_BR_PKG/boot/dtbs/$ROUX_BR_DTB" ]; then
		cp "$ROUX_BR_PKG/boot/dtbs/$ROUX_BR_DTB" "$2/boot/"
	fi
	[ -f "$2/boot/$ROUX_BR_DTB" ] || ROUX_DIE "Neither the kernel nor boot/$1 has $ROUX_BR_DTB"
	rm -rf "${2:?}/lib"
	mkdir -p "$2/lib"
	cp -a "$ROUX_BR_PKG/lib/modules" "$2/lib/modules"
	ROUX_BR_RELEASE=$(ls "$2/lib/modules")
	mkdir -p "$2/lib/modules/$ROUX_BR_RELEASE/extra"
	[ ! -d "$ROUX_BR_SRC/modules" ] || ROUX_BOOT_UNXZ "$ROUX_BR_SRC/modules" "$2/lib/modules/$ROUX_BR_RELEASE/extra"
	for ROUX_BR_MOD in $ROUX_BR_MODULES; do
		ROUX_BR_MPKG=${ROUX_BR_PKG%/*}/$ROUX_BR_MOD
		find "$ROUX_BR_MPKG/lib/modules" -name '*.ko' -exec cp {} "$2/lib/modules/$ROUX_BR_RELEASE/extra/" \;
	done
	if command -v depmod >/dev/null 2>&1 || [ -x /sbin/depmod ]; then
		PATH="$PATH:/sbin:/usr/sbin" depmod -b "$2" "$ROUX_BR_RELEASE" 2>/dev/null || ROUX_LOG "depmod could not index the modules; the device's own depmod can"
	fi
}

ROUX_BOOT_BUILD() {
	[ "$#" -gt 0 ] || ROUX_DIE "Name the devices, or all (see ./roux boot list)"
	[ "$#" -eq 1 ] && [ "$1" = all ] && set -- $(ROUX_BOOT_DEVICES)
	for ROUX_BB in "$@"; do ROUX_BOOT_CHECK "$ROUX_BB"; done
	ROUX_BUILD host-dtc
	for ROUX_BB in "$@"; do
		ROUX_BB_OUT=$ROUX_WORKSPACE/boot/$ROUX_BB
		ROUX_BB_START=$(date +%s)
		ROUX_LOG "Building $ROUX_BB-boot"
		rm -rf "$ROUX_BB_OUT"
		mkdir -p "$ROUX_BB_OUT"
		case "$(ROUX_BOOT_FIELD "$ROUX_BB" kind)" in
			allwinner) ROUX_BOOT_ALLWINNER "$ROUX_BB" "$ROUX_BB_OUT" ;;
			rockchip) ROUX_BOOT_ROCKCHIP "$ROUX_BB" "$ROUX_BB_OUT" ;;
			*) ROUX_DIE "boot/$ROUX_BB/boot.json names no known kind" ;;
		esac
		rm -rf "$ROUX_BB_OUT/work"
		(cd "$ROUX_BB_OUT" && find . -type f ! -path './lib/*' | LC_ALL=C sort | xargs sha256sum) >"$ROUX_BB_OUT/SHA256SUMS"
		ROUX_LOG "Built $ROUX_BB-boot in $(($(date +%s) - ROUX_BB_START))s"
	done
	ROUX_OK "Boot parts are in $ROUX_WORKSPACE/boot"
}

ROUX_BOOT_UNPACK() {
	ROUX_BOOT_CHECK "$1"
	ROUX_BK_KIT=$ROUX_ROOT/images/base/$1
	[ -d "$ROUX_BK_KIT" ] || ROUX_DIE "$1 has no base kit to compare with"
	ROUX_BK_PART=$(ls "$ROUX_BK_KIT" | grep -E '^[0-9]+-boot\.img\.xz$' | head -n 1)
	[ -n "$ROUX_BK_PART" ] || ROUX_DIE "The $1 base kit has no boot partition"
	ROUX_BK_OUT=$ROUX_WORKSPACE/boot/$1/kit
	rm -rf "$ROUX_BK_OUT"
	mkdir -p "$ROUX_BK_OUT"
	xz -dc "$ROUX_BK_KIT/$ROUX_BK_PART" >"$ROUX_BK_OUT/boot.part"
	if head -c 8 "$ROUX_BK_OUT/boot.part" | grep -q ANDROID; then
		python3 -I "$ROUX_ROOT/tools/bootimg.py" unpack "$ROUX_BK_OUT/boot.part" "$ROUX_BK_OUT"
		rm -f "$ROUX_BK_OUT/boot.part"
	else
		mkdir -p "$ROUX_BK_OUT/files"
		mcopy -s -i "$ROUX_BK_OUT/boot.part" ::/ "$ROUX_BK_OUT/files/" || ROUX_DIE "The $1 boot partition is neither a boot image nor FAT"
		rm -f "$ROUX_BK_OUT/boot.part"
		ROUX_LOG "Copied the FAT boot partition's files"
	fi
	ROUX_OK "The $1 base kit's boot partition is unpacked in $ROUX_BK_OUT"
}

ROUX_BOOT_SHOW() {
	ROUX_BOOT_CHECK "$1"
	ROUX_BS_DIR=$ROUX_BOOT_ROOT/$1
	printf 'Chip      %s (%s)\n' "$(ROUX_BOOT_FIELD "$1" chip)" "$(ROUX_BOOT_FIELD "$1" kind)"
	printf 'From      %s\n' "$(ROUX_BOOT_FIELD "$1" from)"
	if [ -n "$(ROUX_BOOT_FIELD "$1" kernel)" ]; then
		printf 'Kernel    %s, recipes/kernel/%s.roux\n' "$(ROUX_BOOT_FIELD "$1" kernel)" "$(ROUX_BOOT_FIELD "$1" kernel)"
		printf 'Tree      %s\n' "$(ROUX_BOOT_FIELD "$1" dtb)"
	else
		printf 'Kernel    vendor zImage, %s command line:\n' "$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$ROUX_BS_DIR/bootimg.json")"
		printf '          %s\n' "$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["cmdline"])' "$ROUX_BS_DIR/bootimg.json")"
		printf 'Edit      boot/%s/device.dts, boot_package.cfg, bootimg.json\n' "$1"
	fi
	printf 'Pieces    %s\n' "$(cd "$ROUX_BS_DIR" && ls | tr '\n' ' ')"
	if [ -f "$ROUX_WORKSPACE/boot/$1/SHA256SUMS" ]; then
		printf 'Built     %s, in workspace/boot/%s\n' "$(date -r "$ROUX_WORKSPACE/boot/$1/SHA256SUMS" '+%Y-%m-%d %H:%M')" "$1"
	else
		printf 'Built     not yet\n'
	fi
	[ ! -d "$ROUX_ROOT/images/base/$1" ] || printf 'Base kit  images/base/%s\n' "$1"
}

ROUX_BOOT() {
	ROUX_BOOT_SUB=${1:-}
	[ "$#" -eq 0 ] || shift
	case "$ROUX_BOOT_SUB" in
		list) ROUX_BOOT_LIST ;;
		build) ROUX_BOOT_BUILD "$@" ;;
		show) [ "$#" -eq 1 ] || USAGE; ROUX_BOOT_SHOW "$1" ;;
		unpack) [ "$#" -eq 1 ] || USAGE; ROUX_BOOT_UNPACK "$1" ;;
		*) USAGE ;;
	esac
}
