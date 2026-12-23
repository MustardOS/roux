#!/bin/sh

ROUX_FRONTEND() {
	ROUX_FE_DO=${1:-build}
	[ "$#" -eq 0 ] || shift
	case "$ROUX_FE_DO" in
		build) ROUX_BUILD_MANY frontend ;;
		push) ROUX_FRONTEND_PUSH "$@" ;;
		database) ROUX_FRONTEND_TOOL database "$@" ;;
		format) ROUX_FRONTEND_TOOL format "$@" ;;
		*) ROUX_DIE "Usage: ./roux frontend [build] | push [HOST] [-r|--reboot] | database | format [--check] [FILE]..." ;;
	esac
}

# Runs one of the frontend's own tools with the same toolchain and make variables as the build.
ROUX_FRONTEND_TOOL() {
	ROUX_LOAD_RECIPE frontend
	[ -d "$SRC" ] || ROUX_DIE "The frontend repository is not at $SRC, so run ./roux repos"
	[ -n "$ROUX_PLATFORM" ] || ROUX_DIE "The frontend is built for each platform, so pick one with -p PLATFORM"
	[ "$PLATFORM_VARIANT" -eq 0 ] || ROUX_PLATFORM_SYSROOT
	ROUX_TARGET_ENV
	ROUX_FRONTEND_ENV
	(
		cd "$SRC" || exit 1
		case "$1" in
			database)
				shift
				DEVICE=$ROUX_FRONTEND_DEVICE sh tooling/database.sh "$@"
				;;
			format)
				shift
				sh tooling/format.sh "$@"
				;;
		esac
	)
}

# The environment the frontend's Makefiles and external builds expect, which its old build.sh set up.
ROUX_FRONTEND_ENV() {
	CROSS_COMPILE=$ROUX_TOOLCHAIN/bin/$ROUX_TARGET-
	SYSROOT=${ROUX_SYSROOT:-$("${CROSS_COMPILE}gcc" -print-sysroot)}
	CC=${CROSS_COMPILE}gcc
	CXX=${CROSS_COMPILE}g++
	AR=${CROSS_COMPILE}ar
	LD=${CROSS_COMPILE}ld
	STRIP=${CROSS_COMPILE}strip
	CFLAGS="$ARCH_FRONTEND_CPU --sysroot=$SYSROOT -I$SYSROOT/usr/include"
	CPPFLAGS="--sysroot=$SYSROOT -I$SYSROOT/usr/include"
	CXXFLAGS=$CPPFLAGS
	LDFLAGS="--sysroot=$SYSROOT -L$SYSROOT/lib -L$SYSROOT/usr/lib -L$SYSROOT/usr/local/lib"
	PKG_CONFIG_SYSROOT_DIR=$SYSROOT
	PKG_CONFIG_LIBDIR="$SYSROOT/usr/lib/pkgconfig:$SYSROOT/usr/share/pkgconfig:$SYSROOT/usr/local/lib/pkgconfig"
	PKG_CONFIG=pkg-config
	command -v pkgconf >/dev/null 2>&1 && PKG_CONFIG=pkgconf
	XTOOL=$ROUX_OUT
	# mugl's 32-bit GLES client needs the armhf compiler, once ./roux -a armhf toolchain has built it.
	MUGL_CC32=$ROUX_OUT_ROOT/armhf/toolchain/bin/$(. "$ROUX_ROOT/config/arch/armhf.conf" && printf '%s' "$ROUX_TARGET")-gcc
	[ -x "$MUGL_CC32" ] || MUGL_CC32=
	INTERNAL_ROOT=$ROUX_REPO_ROOT/internal
	SDL_MAJOR=$ROUX_SDL_MAJOR
	PATH=$ROUX_TOOLCHAIN/bin:$PATH
	export CROSS_COMPILE SYSROOT CC CXX AR LD STRIP CFLAGS CPPFLAGS CXXFLAGS LDFLAGS PKG_CONFIG PKG_CONFIG_SYSROOT_DIR \
		PKG_CONFIG_LIBDIR XTOOL MUGL_CC32 INTERNAL_ROOT SDL_MAJOR PATH
	unset NM RANLIB OBJCOPY OBJDUMP READELF AS CPP PKG_CONFIG_PATH
}

ROUX_SSH() {
	mkdir -p "$ROUX_WORKSPACE/vm/home/.ssh"
	ssh -o "UserKnownHostsFile=\"$ROUX_WORKSPACE/vm/home/.ssh/known_hosts\" ~/.ssh/known_hosts" "$@"
}

ROUX_ADB() {
	mkdir -p "$ROUX_WORKSPACE/vm/home"
	HOME=$ROUX_WORKSPACE/vm/home adb "$@"
}

ROUX_FP_RUN() {
	case "$ROUX_FP_HOST" in
		adb) ROUX_ADB shell "$1" ;;
		adb:*) ROUX_ADB -s "${ROUX_FP_HOST#adb:}" shell "$1" ;;
		*) ROUX_SSH "$ROUX_FP_HOST" "$1" ;;
	esac
}

ROUX_FP_SEND() {
	case "$ROUX_FP_HOST" in
		adb) ROUX_ADB push "$1" "$2" >/dev/null ;;
		adb:*) ROUX_ADB -s "${ROUX_FP_HOST#adb:}" push "$1" "$2" >/dev/null ;;
		*) ROUX_SSH "$ROUX_FP_HOST" "cat >'$2'" <"$1" ;;
	esac
}

ROUX_FRONTEND_PUSH() {
	ROUX_FP_HOST=${ROUX_PUSH_HOST:-}
	ROUX_FP_REBOOT=0
	for ROUX_FP_ARG in "$@"; do
		case "$ROUX_FP_ARG" in
			--reboot) ROUX_FP_REBOOT=1 ;;
			-*) ROUX_DIE "Usage: ./roux frontend push [HOST | adb | adb:SERIAL] [-r|--reboot], not $ROUX_FP_ARG" ;;
			*) ROUX_FP_HOST=$ROUX_FP_ARG ;;
		esac
	done
	[ -n "$ROUX_FP_HOST" ] || ROUX_DIE "Name the device, such as root@192.168.0.10 or adb, or set ROUX_PUSH_HOST in config/local.conf"
	case "$ROUX_FP_HOST" in
		adb | adb:*) command -v adb >/dev/null 2>&1 || ROUX_DIE "adb is not installed" ;;
	esac

	ROUX_BUILD_MANY frontend
	ROUX_LOAD_RECIPE frontend
	ROUX_FP_TREE=$PKG/opt/muos/frontend
	[ -x "$ROUX_FP_TREE/module/muxfrontend" ] || ROUX_DIE "The frontend build has no module/muxfrontend in $ROUX_FP_TREE"

	ROUX_LOG "Pushing the frontend to $ROUX_FP_HOST"
	ROUX_FP_TAR=$(mktemp "$TMPDIR/roux-frontend.XXXXXX") || ROUX_DIE "Could not make a temporary file"
	tar -C "$ROUX_FP_TREE" --owner=0 --group=0 -cf "$ROUX_FP_TAR" . || { rm -f "$ROUX_FP_TAR"; ROUX_DIE "Could not pack the frontend"; }
	if ! ROUX_FP_SEND "$ROUX_ROOT/lib/device/frontend-push.sh" /tmp/roux-frontend-push.sh || ! ROUX_FP_SEND "$ROUX_FP_TAR" /tmp/roux-frontend.tar; then
		rm -f "$ROUX_FP_TAR"
		ROUX_DIE "Could not copy the frontend to $ROUX_FP_HOST"
	fi
	rm -f "$ROUX_FP_TAR"
	ROUX_FP_RUN 'sh /tmp/roux-frontend-push.sh </tmp/roux-frontend.tar; ROUX_FP_RC=$?; rm -f /tmp/roux-frontend-push.sh /tmp/roux-frontend.tar; exit $ROUX_FP_RC' ||
		ROUX_DIE "The push to $ROUX_FP_HOST failed"

	ROUX_FP_LOCAL=$(md5sum "$ROUX_FP_TREE/module/muxfrontend" | cut -d ' ' -f 1)
	ROUX_FP_REMOTE=$(ROUX_FP_RUN 'md5sum /opt/muos/frontend/module/muxfrontend' | cut -d ' ' -f 1)
	[ "$ROUX_FP_LOCAL" = "$ROUX_FP_REMOTE" ] || ROUX_DIE "The frontend on $ROUX_FP_HOST does not match the build (module/muxfrontend differs)"
	ROUX_OK "The frontend on $ROUX_FP_HOST matches the build"

	if [ "$ROUX_FP_REBOOT" -eq 1 ]; then
		ROUX_LOG "Rebooting $ROUX_FP_HOST through quit.sh, so the daemons start from the new files too"
		ROUX_FP_RUN '/opt/muos/script/mux/quit.sh reboot frontend >/dev/null 2>&1 &' || :
	else
		ROUX_LOG "Restarting the frontend on $ROUX_FP_HOST (daemons keep running; --reboot restarts them too)"
		ROUX_FP_RUN 'kill $(pidof muxfrontend) 2>/dev/null' || :
	fi
}
