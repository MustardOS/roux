#!/bin/sh

ROUX_EMU_DEVICE=qemu-x86_64
ROUX_EMU_PLATFORM=qemu
ROUX_EMU_ARCH=x86_64
ROUX_EMU_KERNEL=linux-qemu

ROUX_EMU_DIR() {
	printf '%s/emulation/%s' "$ROUX_WORKSPACE" "$1"
}

ROUX_EMU_SCREEN() {
	python3 -I "$ROUX_ROOT/lib/device/devicetree.py" get "$ROUX_ROOT" "$ROUX_EMU_DEVICE" "screen/$1" ||
		ROUX_DIE "device/$ROUX_EMU_DEVICE/settings.json has no screen/$1, so the QEMU screen size is unknown"
}

ROUX_EMU_RUNNING() {
	[ -s "$1/qemu.pid" ] || return 1
	ROUX_ER_PID=$(cat "$1/qemu.pid")
	[ -n "$ROUX_ER_PID" ] && kill -0 "$ROUX_ER_PID" 2>/dev/null
}

ROUX_EMU_USERDATA() {
	ROUX_EU_FILE=$1/userdata.img
	ROUX_EU_TMP=$ROUX_EU_FILE.new.$$
	[ -f "$ROUX_WORKSPACE/user/userdata.img" ] || ROUX_DIE "workspace/user/userdata.img is missing, so run ./roux base unpack first"
	rm -f "$ROUX_EU_TMP"
	: >"$ROUX_EU_TMP"
	chattr +C "$ROUX_EU_TMP" 2>/dev/null || :
	truncate -s "${ROUX_QEMU_USERDATA_MIB}M" "$ROUX_EU_TMP"
	dd if="$ROUX_WORKSPACE/user/userdata.img" of="$ROUX_EU_TMP" conv=notrunc status=none || ROUX_DIE "Could not write the ROMS disk"
	mv -f "$ROUX_EU_TMP" "$ROUX_EU_FILE"
	ROUX_LOG "Made a blank $ROUX_QEMU_USERDATA_MIB MiB ROMS disk; MustardOS sets it up on first boot"
}

ROUX_EMU_BUILD() {
	ROUX_EB_BOOK=$1
	ROUX_EB_DIR=$(ROUX_EMU_DIR "$ROUX_EB_BOOK")
	! ROUX_EMU_RUNNING "$ROUX_EB_DIR" || ROUX_DIE "QEMU is still running $ROUX_EB_BOOK, so close it first"
	"$ROUX_ROOT/roux" -a "$ROUX_EMU_ARCH" -p "$ROUX_EMU_PLATFORM" build "$ROUX_EMU_KERNEL" || ROUX_DIE "The $ROUX_EMU_KERNEL kernel did not build"
	"$ROUX_ROOT/roux" -a "$ROUX_EMU_ARCH" -p "$ROUX_EMU_PLATFORM" rootfs "$ROUX_EB_BOOK" || ROUX_DIE "The $ROUX_EB_BOOK rootfs did not build"
	ROUX_EB_KERNEL=$(ROUX_BOOT_PKG "" "$ROUX_EMU_ARCH" "$ROUX_EMU_KERNEL")
	[ -f "$ROUX_EB_KERNEL/boot/bzImage" ] || ROUX_DIE "The $ROUX_EMU_KERNEL kernel has no bzImage"
	ROUX_EB_TREE=$ROUX_OUT_ROOT/$ROUX_EMU_ARCH/platform/$ROUX_EMU_PLATFORM/rootfs/$ROUX_EB_BOOK
	mkdir -p "$ROUX_EB_DIR" "$ROUX_WORKSPACE/log/image"
	ROUX_EB_SIZE=$(ROUX_COOKBOOK option "$ROUX_EB_BOOK" "rootfs_size_$ROUX_EMU_PLATFORM")
	[ -n "$ROUX_EB_SIZE" ] || ROUX_EB_SIZE=$(ROUX_COOKBOOK option "$ROUX_EB_BOOK" rootfs_size)
	ROUX_EB_FREE=$(ROUX_COOKBOOK option "$ROUX_EB_BOOK" "rootfs_min_free_$ROUX_EMU_PLATFORM")
	[ -n "$ROUX_EB_FREE" ] || ROUX_EB_FREE=$(ROUX_COOKBOOK option "$ROUX_EB_BOOK" rootfs_min_free)
	ROUX_EB_PREFIX=$(ROUX_IMAGE_PREFIX "$ROUX_EB_BOOK")
	ROUX_EB_LOG=$ROUX_WORKSPACE/log/image/emulation-$ROUX_EB_BOOK.log
	ROUX_LOG "Making the QEMU disk for $ROUX_EB_BOOK"
	rm -f "$ROUX_EB_DIR/${ROUX_EB_PREFIX}_"*.img
	if ! ROUX_IMAGE_EMULATED=1 ROUX_IMAGE_KERNEL_DIR=$ROUX_EB_KERNEL ROUX_IMAGE_KERNEL_FILE=bzImage \
		ROUX_IMAGE_LOADER=$(ARCH_VALUE "$ROUX_ROOT" "$ROUX_EMU_ARCH" ARCH_DYNAMIC_LOADER) \
		ROUX_IMAGE_LIB32= ROUX_IMAGE_BOARD_ROOTFS= ROUX_IMAGE_COOKBOOK=$ROUX_EB_BOOK ROUX_IMAGE_NAME_PREFIX=$ROUX_EB_PREFIX \
		ROUX_IMAGE_ROOTFS_SIZE=$ROUX_EB_SIZE ROUX_IMAGE_ROOTFS_MIN_FREE=$ROUX_EB_FREE \
		ROUX_IMAGE_LIBPACK=$(ROUX_COOKBOOK option "$ROUX_EB_BOOK" libpack) \
		ROUX_SYSTEM_PYTHON sh "$ROUX_ROOT/lib/image/device-image.sh" "$ROUX_EB_TREE" "$ROUX_EB_DIR" "$ROUX_WORKSPACE" \
		"$ROUX_REPO_ROOT" "$(printf '%s' "$ROUX_EMU_DEVICE" | tr '[:lower:]' '[:upper:]')" "$ROUX_EMU_PLATFORM" >"$ROUX_EB_LOG" 2>&1; then
		tail -n 30 "$ROUX_EB_LOG" >&2
		ROUX_DIE "The QEMU disk did not build, the full log is $ROUX_EB_LOG"
	fi
	set -- "$ROUX_EB_DIR/${ROUX_EB_PREFIX}_"*.img
	[ -f "$1" ] || ROUX_DIE "The QEMU disk is missing from $ROUX_EB_DIR"
	mv -f "$1" "$ROUX_EB_DIR/rootfs.img"
	cp -f "$ROUX_EB_KERNEL/boot/bzImage" "$ROUX_EB_DIR/bzImage"
	[ -f "$ROUX_EB_DIR/userdata.img" ] || ROUX_EMU_USERDATA "$ROUX_EB_DIR"
	ROUX_OK "QEMU disks for $ROUX_EB_BOOK are in $ROUX_EB_DIR; start them with ./roux emulate run $ROUX_EB_BOOK"
}

ROUX_EMU_RUN() {
	ROUX_RN_BOOK=$1
	ROUX_RN_DIR=$(ROUX_EMU_DIR "$ROUX_RN_BOOK")
	for ROUX_RN_FILE in bzImage rootfs.img userdata.img; do
		[ -f "$ROUX_RN_DIR/$ROUX_RN_FILE" ] || ROUX_DIE "No QEMU disks for $ROUX_RN_BOOK yet, so run ./roux emulate build $ROUX_RN_BOOK"
	done
	! ROUX_EMU_RUNNING "$ROUX_RN_DIR" || ROUX_DIE "QEMU is already running $ROUX_RN_BOOK"
	ROUX_RN_WIDTH=$(ROUX_EMU_SCREEN width)
	ROUX_RN_HEIGHT=$(ROUX_EMU_SCREEN height)
	if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then
		set -- -accel kvm -cpu host
	else
		ROUX_WARN "No access to /dev/kvm, so QEMU emulates the CPU, which is much slower"
		set -- -accel tcg,thread=multi -cpu max
	fi
	if [ -S "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/pulse/native" ]; then
		set -- "$@" -audiodev pa,id=audio0 -device ich9-intel-hda -device hda-duplex,audiodev=audio0
	fi
	ROUX_RN_FWD=hostfwd=tcp:127.0.0.1:$ROUX_QEMU_SSH_PORT-:22,hostfwd=tcp:127.0.0.1:$ROUX_QEMU_WEB_PORT-:80,hostfwd=tcp:127.0.0.1:$ROUX_QEMU_SFTP_PORT-:2022
	if [ -z "${SDL_VIDEODRIVER:-}" ] && [ "${XDG_SESSION_TYPE:-}" = wayland ] && [ -n "${DISPLAY:-}" ]; then
		SDL_VIDEODRIVER=x11
		export SDL_VIDEODRIVER
	fi
	ROUX_VM_READY
	trap 'rm -f "$ROUX_RN_DIR/qemu.pid"' EXIT
	printf '%s\n' "$$" >"$ROUX_RN_DIR/qemu.pid"
	ROUX_LOG "Starting $ROUX_RN_BOOK in QEMU at ${ROUX_RN_WIDTH}x$ROUX_RN_HEIGHT; the console log is $ROUX_RN_DIR/console.log"
	ROUX_VM_DESKTOP qemu-system-x86_64 "$@" -name "MustardOS ($ROUX_RN_BOOK)" -machine q35 -smp "$ROUX_QEMU_CPUS" -m "$ROUX_QEMU_MEMORY_MIB" \
		-vga none -device "bochs-display,xres=$ROUX_RN_WIDTH,yres=$ROUX_RN_HEIGHT" -display "$ROUX_QEMU_DISPLAY" \
		-kernel "$ROUX_RN_DIR/bzImage" \
		-append "root=/dev/vda rootfstype=ext4 rw rootwait console=tty1 console=ttyS0 video=${ROUX_RN_WIDTH}x$ROUX_RN_HEIGHT@60" \
		-drive "file=$ROUX_RN_DIR/rootfs.img,if=virtio,format=raw" -drive "file=$ROUX_RN_DIR/userdata.img,if=virtio,format=raw" \
		-netdev "user,id=net0,$ROUX_RN_FWD" -device virtio-net-pci,netdev=net0 -device virtio-keyboard-pci \
		-serial "file:$ROUX_RN_DIR/console.log" -monitor none
}

ROUX_EMU_RESET() {
	ROUX_RS_DIR=$(ROUX_EMU_DIR "$1")
	! ROUX_EMU_RUNNING "$ROUX_RS_DIR" || ROUX_DIE "QEMU is still running $1, so close it first"
	[ -d "$ROUX_RS_DIR" ] || ROUX_DIE "No QEMU disks for $1 yet, so run ./roux emulate build $1"
	ROUX_EMU_USERDATA "$ROUX_RS_DIR"
}

ROUX_EMU_SHOW() {
	ROUX_SH_DIR=$(ROUX_EMU_DIR "$1")
	ROUX_SH_QEMU=$(ROUX_VM_TOOL version qemu-system-x86)
	ROUX_SH_ACCEL="KVM"
	[ -r /dev/kvm ] && [ -w /dev/kvm ] || ROUX_SH_ACCEL="CPU emulation (no access to /dev/kvm)"
	ROUX_SH_STATE="not built"
	[ ! -f "$ROUX_SH_DIR/rootfs.img" ] || ROUX_SH_STATE="built $(date -r "$ROUX_SH_DIR/rootfs.img" '+%Y-%m-%d %H:%M')"
	! ROUX_EMU_RUNNING "$ROUX_SH_DIR" || ROUX_SH_STATE="$ROUX_SH_STATE, running"
	cat <<EOF
Cookbook: $1, $ROUX_SH_STATE
Disks: $ROUX_SH_DIR
QEMU: $ROUX_SH_QEMU, inside Roux's VM
Acceleration: $ROUX_SH_ACCEL
Screen: $(ROUX_EMU_SCREEN width)x$(ROUX_EMU_SCREEN height), from device/$ROUX_EMU_DEVICE/settings.json
Processors: $ROUX_QEMU_CPUS, memory $ROUX_QEMU_MEMORY_MIB MiB, ROMS disk $ROUX_QEMU_USERDATA_MIB MiB
SSH: ssh -p $ROUX_QEMU_SSH_PORT root@127.0.0.1
Web dashboard: http://127.0.0.1:$ROUX_QEMU_WEB_PORT
SFTP: 127.0.0.1:$ROUX_QEMU_SFTP_PORT
Console log: $ROUX_SH_DIR/console.log
EOF
}

ROUX_EMULATE() {
	ROUX_EM_SUB=${1:-}
	[ "$#" -eq 0 ] || shift
	[ "$#" -le 1 ] || USAGE
	ROUX_EM_BOOK=${1:-$ROUX_IMAGE_COOKBOOK}
	[ -f "$ROUX_ROOT/packages/cookbooks/$ROUX_EM_BOOK.list" ] || [ "$ROUX_EM_BOOK" = mustardos ] || ROUX_DIE "No cookbook named $ROUX_EM_BOOK"
	case "$ROUX_EM_SUB" in
		build) ROUX_EMU_BUILD "$ROUX_EM_BOOK" ;;
		run) ROUX_EMU_RUN "$ROUX_EM_BOOK" ;;
		reset) ROUX_EMU_RESET "$ROUX_EM_BOOK" ;;
		show) ROUX_EMU_SHOW "$ROUX_EM_BOOK" ;;
		*) USAGE ;;
	esac
}
