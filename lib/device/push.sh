#!/bin/sh

ROUX_PUSH_USAGE="Usage: ./roux push PACKAGE... [--to HOST], or ./roux push --undo [--to HOST]"

ROUX_PUSH() {
	ROUX_FP_HOST=${ROUX_PUSH_HOST:-}
	ROUX_PU_UNDO=0
	ROUX_PU_PACKAGES=
	while [ "$#" -gt 0 ]; do
		case "$1" in
			--to) [ "$#" -ge 2 ] || ROUX_DIE "$ROUX_PUSH_USAGE"; ROUX_FP_HOST=$2; shift ;;
			--undo) ROUX_PU_UNDO=1 ;;
			-*) ROUX_DIE "$ROUX_PUSH_USAGE" ;;
			frontend | internal) ROUX_DIE "Use ./roux frontend push for the frontend. internal is not pushed as a package" ;;
			*) [ -r "$ROUX_RECIPE_CACHE/$1.sh" ] || ROUX_DIE "No recipe named $1 (see ./roux list)"; ROUX_PU_PACKAGES="$ROUX_PU_PACKAGES $1" ;;
		esac
		shift
	done
	[ -n "$ROUX_PU_PACKAGES" ] || [ "$ROUX_PU_UNDO" -eq 1 ] || ROUX_DIE "$ROUX_PUSH_USAGE"
	[ -n "$ROUX_FP_HOST" ] || ROUX_DIE "Name the device with --to, such as --to root@192.168.0.10 or --to adb, or save it: ./roux settings set ROUX_PUSH_HOST root@192.168.0.10"
	case "$ROUX_FP_HOST" in
		-*) ROUX_DIE "$ROUX_PUSH_USAGE" ;;
		adb | adb:*) command -v adb >/dev/null 2>&1 || ROUX_DIE "adb is not installed" ;;
	esac

	ROUX_PU_BOARD=$(ROUX_FP_RUN 'cat /opt/muos/device/config/board/name' </dev/null | tr -d '\r\n') || ROUX_PU_BOARD=
	[ -n "$ROUX_PU_BOARD" ] || ROUX_DIE "Could not reach MustardOS on $ROUX_FP_HOST"
	if [ "$ROUX_PU_UNDO" -eq 1 ]; then
		ROUX_PUSH_REMOTE undo || ROUX_DIE "Could not undo the pushes on $ROUX_FP_HOST"
		return 0
	fi

	ROUX_PU_PLATFORM=$(sed -n 's/^DEVICE_PLATFORM=//p' "$ROUX_ROOT/device/$ROUX_PU_BOARD/device.conf" 2>/dev/null || :)
	[ -n "$ROUX_PU_PLATFORM" ] || ROUX_DIE "$ROUX_FP_HOST says it is a $ROUX_PU_BOARD, which Roux does not know"
	if [ "$ROUX_PLATFORM" != "$ROUX_PU_PLATFORM" ]; then
		[ -z "${ROUX_PLATFORM_GIVEN:-}" ] || ROUX_DIE "$ROUX_FP_HOST is a $ROUX_PU_BOARD, which needs -p $ROUX_PU_PLATFORM and not $ROUX_PLATFORM"
		ROUX_LOG "$ROUX_FP_HOST is a $ROUX_PU_BOARD, so building for $ROUX_PU_PLATFORM"
		rm -rf "$ROUX_SESSION"
		unset ROUX_SESSION ROUX_SESSION_KEY ROUX_ARCH ROUX_ARCH_GIVEN
		ROUX_SELF_UPDATE=no ROUX_REPO_UPDATE=no exec "$ROUX_ROOT/roux" -p "$ROUX_PU_PLATFORM" push $ROUX_PU_PACKAGES --to "$ROUX_FP_HOST"
	fi

	for ROUX_PU_P in $ROUX_PU_PACKAGES; do
		ROUX_UPDATE_KEEP "$ROUX_PU_P" || ROUX_DIE "$ROUX_PU_P installs nothing on the device"
	done
	ROUX_PU_WORK=$(mktemp -d "$TMPDIR/push.XXXXXX") || ROUX_DIE "Could not make a temporary folder"
	if ROUX_OUTSIDE; then
		ROUX_VM_RUN "$ROUX_ROOT/roux" push-pack "$ROUX_PU_WORK" $ROUX_PU_PACKAGES || { rm -rf "$ROUX_PU_WORK"; exit 1; }
	else
		ROUX_PUSH_PACK "$ROUX_PU_WORK" $ROUX_PU_PACKAGES
	fi
	if [ -z "$(find "$ROUX_PU_WORK/tree" ! -type d -print -quit)" ]; then
		rm -rf "$ROUX_PU_WORK"
		ROUX_DIE "Those packages left nothing to push"
	fi
	tar -C "$ROUX_PU_WORK/tree" --owner=0 --group=0 -cf "$ROUX_PU_WORK/push.tar" .
	ROUX_LOG "Pushing$ROUX_PU_PACKAGES to $ROUX_FP_HOST ($(du -h "$ROUX_PU_WORK/push.tar" | cut -f 1))"
	ROUX_PU_RC=0
	ROUX_FP_SEND "$ROUX_PU_WORK/push.tar" /opt/muos/.push.tar && ROUX_PUSH_REMOTE push || ROUX_PU_RC=$?
	if [ "$ROUX_PU_RC" -eq 0 ]; then
		ROUX_PU_FILE=$(cd "$ROUX_PU_WORK/tree" && find . -type f | LC_ALL=C sort | head -n 1)
		[ "$(sha256sum <"$ROUX_PU_WORK/tree/$ROUX_PU_FILE" | cut -d ' ' -f 1)" = "$(ROUX_FP_RUN "sha256sum '${ROUX_PU_FILE#.}'" </dev/null | cut -d ' ' -f 1)" ] || ROUX_PU_RC=1
	fi
	rm -rf "$ROUX_PU_WORK"
	[ "$ROUX_PU_RC" -eq 0 ] || ROUX_DIE "The push to $ROUX_FP_HOST failed"
	ROUX_OK "$ROUX_FP_HOST has the new$ROUX_PU_PACKAGES. ./roux push --undo puts the old files back"
}

ROUX_PUSH_PACK() {
	ROUX_PP_WORK=$1
	shift
	ROUX_BUILD_MANY "$@"
	mkdir "$ROUX_PP_WORK/tree"
	ROUX_COPY_PACKAGES "$ROUX_PP_WORK/tree" "$@"
}

ROUX_PUSH_REMOTE() {
	ROUX_FP_SEND "$ROUX_ROOT/lib/device/push-files.sh" /tmp/roux-push.sh &&
		ROUX_FP_RUN "sh /tmp/roux-push.sh $1; RC=\$?; rm -f /tmp/roux-push.sh; exit \$RC" </dev/null
}
