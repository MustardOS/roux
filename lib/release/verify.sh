#!/bin/sh
set -eu

. "$(dirname "$0")/../core/temp.sh"
ROUX_USE_TEMP "$(CDPATH='' cd "$(dirname "$0")/../.." && pwd)" || exit 1

if [ -z "${VERIFY_MOUNTS:-}" ]; then
	VERIFY_MOUNTS=1 exec unshare --user --map-root-user --mount sh "$0" "$@"
fi

SCRIPT_DIR=$(dirname "$0")
SCRIPT_DIR=$(CDPATH='' cd "$SCRIPT_DIR" && pwd)
IMAGE_TOOL=$SCRIPT_DIR/image.py
REPO_ROOT=${MUOS_REPO_ROOT:?MUOS_REPO_ROOT is required}
TREE_TOOL=$SCRIPT_DIR/tree-digest.sh
MOUNT_POINT=
MOUNTED=0

CLEAN_UP() {
	EXIT_STATUS=$?
	trap - EXIT HUP INT TERM
	[ "$MOUNTED" -eq 0 ] || umount "$MOUNT_POINT" >/dev/null 2>&1 || true
	[ -z "$MOUNT_POINT" ] || rmdir "$MOUNT_POINT" >/dev/null 2>&1 || true
	exit "$EXIT_STATUS"
}

FAIL() {
	printf 'Error: integrity verification failed: %s\n' "$*" >&2
	exit 1
}

TREE_DIGEST() {
	sh "$TREE_TOOL" "$1"
}

VERIFY_IMAGE() {
	IMAGE=$1
	PARTITION=$2
	[ -f "$IMAGE" ] || FAIL "image not found: $IMAGE"
	case "$PARTITION" in ''|*[!0-9]*) FAIL "invalid rootfs partition: $PARTITION" ;; esac

	LAYOUT=$(python3 "$IMAGE_TOOL" locate "$IMAGE" "$PARTITION") || FAIL "unable to locate partition $PARTITION in $IMAGE"
	[ "$LAYOUT" = "$(python3 "$IMAGE_TOOL" locate "$IMAGE" rootfs)" ] || FAIL "partition $PARTITION is not the rootfs partition in $(basename "$IMAGE")"
	OFFSET=${LAYOUT%% *}
	[ "$(stat -c '%s' "$IMAGE")" -eq "$(python3 "$IMAGE_TOOL" size "$IMAGE")" ] || FAIL "$(basename "$IMAGE") is not a complete disk image"
	MOUNT_POINT=$(mktemp -d)
	fuse2fs -o ro,fakeroot,offset="$OFFSET" "$IMAGE" "$MOUNT_POINT" >/dev/null 2>&1 || FAIL "unable to mount $(basename "$IMAGE")"
	MOUNTED=1

	INTEGRITY_DIR=$MOUNT_POINT/opt/muos/share/info/integrity
	MANIFEST=$INTEGRITY_DIR/manifest
	[ -f "$MANIFEST" ] || FAIL "release manifest is missing from $(basename "$IMAGE")"

	while IFS='|' read -r RECORD_TYPE CATEGORY FIELD_A FIELD_B FIELD_C; do
		case "$RECORD_TYPE" in
			meta | none | '') ;;
			tree)
				ACTUAL=$(TREE_DIGEST "$MOUNT_POINT$FIELD_A") || ACTUAL=
				if [ -z "$ACTUAL" ] || [ "$ACTUAL" != "$FIELD_B" ]; then
					FAIL "$CATEGORY tree differs in $(basename "$IMAGE")"
				fi
				;;
			file)
				[ -f "$MOUNT_POINT$FIELD_A" ] || FAIL "$CATEGORY file is missing in $(basename "$IMAGE")"
				ACTUAL=$(sha256sum "$MOUNT_POINT$FIELD_A")
				ACTUAL=${ACTUAL%% *}
				[ "$ACTUAL" = "$FIELD_B" ] || FAIL "$CATEGORY file differs in $(basename "$IMAGE")"
				;;
			raw)
				[ $(((FIELD_A + FIELD_B) * 512)) -le "$OFFSET" ] || FAIL "$CATEGORY boot component lies inside the rootfs of $(basename "$IMAGE")"
				ACTUAL=$(dd if="$IMAGE" bs=512 skip="$FIELD_A" count="$FIELD_B" 2>/dev/null | sha256sum)
				ACTUAL=${ACTUAL%% *}
				[ "$ACTUAL" = "$FIELD_C" ] || FAIL "$CATEGORY boot component differs in $(basename "$IMAGE")"
				;;
			*) FAIL "unknown manifest record '$RECORD_TYPE' in $(basename "$IMAGE")" ;;
		esac
	done <"$MANIFEST"

	DEVICE_PACKAGE_ROOT=$MOUNT_POINT/opt/muos/device/package
	[ -f "$DEVICE_PACKAGE_ROOT/SHA256SUMS" ] || FAIL "device package checksum manifest is missing in $(basename "$IMAGE")"
	(cd "$DEVICE_PACKAGE_ROOT" && sha256sum -c SHA256SUMS >/dev/null) || FAIL "device package checksum differs in $(basename "$IMAGE")"

	umount "$MOUNT_POINT"
	MOUNTED=0
	rmdir "$MOUNT_POINT"
	MOUNT_POINT=
	printf 'Verified %s\n' "$(basename "$IMAGE")"
}

[ -r "$TREE_TOOL" ] || FAIL "tree verifier is missing: $TREE_TOOL"
command -v awk >/dev/null 2>&1 || FAIL "awk is required"
command -v dd >/dev/null 2>&1 || FAIL "dd is required"
command -v fuse2fs >/dev/null 2>&1 || FAIL "fuse2fs is required"
command -v umount >/dev/null 2>&1 || FAIL "umount is required"
command -v python3 >/dev/null 2>&1 || FAIL "python3 is required"
command -v stat >/dev/null 2>&1 || FAIL "stat is required"
command -v sha256sum >/dev/null 2>&1 || FAIL "sha256sum is required"
[ "$(id -u)" -ne 0 ] || command -v umount >/dev/null 2>&1 || FAIL "umount is required"

if [ "$#" -eq 0 ] || [ $(( $# % 2 )) -ne 0 ]; then
	printf 'Usage: %s IMAGE PARTITION [IMAGE PARTITION...]\n' "$0" >&2
	exit 2
fi

trap CLEAN_UP EXIT HUP INT TERM
while [ "$#" -gt 0 ]; do
	VERIFY_IMAGE "$1" "$2"
	shift 2
done
trap - EXIT HUP INT TERM

printf 'All image integrity checks passed.\n'
