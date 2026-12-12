#!/bin/sh
set -eu

SCRIPT_ROOT=$(CDPATH='' cd "$(dirname "$0")" && pwd)
RELEASE_ROOT=${MUOS_RELEASE_ROOT:-$(CDPATH='' cd "$SCRIPT_ROOT/.." && pwd)}
. "$SCRIPT_ROOT/progress.sh"
. "$SCRIPT_ROOT/memory.sh"
. "$SCRIPT_ROOT/settings.sh"
. "$SCRIPT_ROOT/rootfs-tree.sh"
MUOS_REPO_ROOT=${MUOS_REPO_ROOT:?MUOS_REPO_ROOT is required}
MUOS_VERSION=${MUOS_VERSION:?MUOS_VERSION is required}
MUOS_CODENAME=${MUOS_CODENAME:?MUOS_CODENAME is required}
INTERNAL_REPO=$MUOS_REPO_ROOT/internal
FRONTEND_REPO=$MUOS_REPO_ROOT/frontend
SH_COMMAND=${SH_COMMAND:-$(command -v sh)}

RUN_ROOT() {
	if [ "$(id -u)" -eq 0 ]; then
		"$@"
	else
		sudo "$@"
	fi
}
STAMP_SCRIPT=$SCRIPT_ROOT/stamp.sh
IMAGE_TOOL=$SCRIPT_ROOT/image.py
BASE_DIR=$RELEASE_ROOT/base
USERDATA_IMAGE=$RELEASE_ROOT/user/userdata.img
BUILD_ID_FILE=$RELEASE_ROOT/var/build.id
BUILD_OWNER=${BUILD_OWNER:-${SUDO_USER:-$(id -un)}}
BUILD_GROUP=${BUILD_GROUP:-$(id -gn "$BUILD_OWNER")}
MOUNT_POINT=
MOUNTED=0
STAGE_DIRECTORY=
TREE_CACHE=
OPT_STAGE=

REQUIRE_CMDS() {
	for COMMAND_NAME in "$@"; do
		command -v "$COMMAND_NAME" >/dev/null 2>&1 || {
			printf "Error: the %s command is missing\n" "$COMMAND_NAME" >&2
			exit 1
		}
	done
}

NORMALISE_ROOTFS_OWNERSHIP() {
	RUN_ROOT chmod 0755 "$MOUNT_POINT"
	RUN_ROOT find "$MOUNT_POINT" -xdev \( ! -uid 0 -o ! -gid 0 \) -exec chown -h 0:0 {} +

	OWNERSHIP_LEFT=$(RUN_ROOT find "$MOUNT_POINT" -xdev \( ! -uid 0 -o ! -gid 0 \) -print | head -n 5)
	if [ -n "$OWNERSHIP_LEFT" ]; then
		printf "Error: the rootfs still has entries not owned by root:root:\n%s\n" "$OWNERSHIP_LEFT" >&2
		return 1
	fi
}

MOUNT_IMAGE() {
	MOUNT_IMAGE_PATH=$1
	MOUNT_POINT=$(mktemp -d)
	if ! RUN_ROOT mount -o loop,rw "$MOUNT_IMAGE_PATH" "$MOUNT_POINT"; then
		rmdir "$MOUNT_POINT"
		MOUNT_POINT=
		printf "Error: unable to mount image: %s\n" "$MOUNT_IMAGE_PATH" >&2
		return 1
	fi
	MOUNTED=1
}

UNMOUNT_IMAGE() {
	[ "$MOUNTED" -eq 1 ] || return 0
	RUN_ROOT umount "$MOUNT_POINT"
	MOUNTED=0
	rmdir "$MOUNT_POINT"
	MOUNT_POINT=
}

CLEAN_UP() {
	EXIT_STATUS=$?
	trap - EXIT HUP INT TERM
	if [ "$MOUNTED" -eq 1 ]; then
		RUN_ROOT umount "$MOUNT_POINT" >/dev/null 2>&1 || true
	fi
	[ -z "$MOUNT_POINT" ] || rmdir "$MOUNT_POINT" >/dev/null 2>&1 || true
	[ -z "$STAGE_DIRECTORY" ] || rm -rf "$STAGE_DIRECTORY"
	[ -z "$OPT_STAGE" ] || rm -rf "$OPT_STAGE"
	[ -z "$TREE_CACHE" ] || rm -f "$TREE_CACHE"
	exit "$EXIT_STATUS"
}

CLEAR_FREE_SPACE() {
	CLEAR_IMAGE=$1
	printf '\t- Clearing free space in %s\n' "${CLEAR_IMAGE##*/}"
	CLEAR_STATUS=0
	e2fsck -f -y -E discard "$CLEAR_IMAGE" >/dev/null 2>&1 || CLEAR_STATUS=$?
	[ "$CLEAR_STATUS" -le 1 ] || {
		printf "Error: unable to clear free space in %s (e2fsck status %s)\n" "$CLEAR_IMAGE" "$CLEAR_STATUS" >&2
		return 1
	}
	python3 "$IMAGE_TOOL" journal "$CLEAR_IMAGE" >/dev/null ||
		printf "Warning: the journal in %s was left as it is\n" "${CLEAR_IMAGE##*/}" >&2
}


RSYNC_SOURCE() {
	rsync -a --delete-delay \
		--exclude='.git/' \
		--exclude='.gitmodules' \
		--exclude='LICENSE' \
		--exclude='README.md' \
		--exclude='**/.gitkeep' \
		"$@"
}

LIBPACK_STORE=$INTERNAL_REPO/device/common/pack



# The whole of /opt/muos is assembled in a plain folder first, where writing is fast,
# so the image only receives the files that actually changed since the last build
BUILD_OPT_STAGE() {
	OPT_STAGE=$(mktemp -d "$(dirname "$ROOTFS_IMAGE")/.optstage.XXXXXX")
	OPT_ROOT=$OPT_STAGE/muos
	mkdir -p "$OPT_ROOT"

	printf '\t- Assembling MustardOS internals\n'
	for INTERNAL_DIRECTORY in config device frontend kiosk script share update; do
		RSYNC_SOURCE --exclude='device/common/pack/' "$INTERNAL_REPO/$INTERNAL_DIRECTORY" "$OPT_ROOT/"
	done
	PRINT_PROGRESS 1 6 'Assembled MustardOS internals'

	printf '\t- Assembling frontend\n'
	RSYNC_SOURCE "$FRONTEND_REPO/bin/" "$OPT_ROOT/frontend/"
	STAGE_PLATFORM_PACK "$OPT_ROOT"
	PRINT_PROGRESS 2 6 'Assembled frontend'

	printf '\t- Assembling emulators\n'
	EMULATOR_ROOT=${MUOS_ROUX_OUT:?MUOS_ROUX_OUT is required for the emulators}
	for EMULATOR_PKG in "$EMULATOR_ROOT/platform/$ROOTFS_PLATFORM/pkg/retroarch" "$EMULATOR_ROOT/platform/$ROOTFS_PLATFORM/pkg/ppsspp" \
		"$EMULATOR_ROOT/platform/$ROOTFS_PLATFORM/pkg/scummvm" "$EMULATOR_ROOT/pkg/mupen64plus" "$EMULATOR_ROOT/pkg/gliden64"; do
		[ -d "$EMULATOR_PKG/opt/muos" ] || {
			printf 'Error: emulator build missing: %s, so run ./roux -p %s rootfs emulator\n' "$EMULATOR_PKG" "$ROOTFS_PLATFORM" >&2
			return 1
		}
		rsync -a "$EMULATOR_PKG/opt/muos/" "$OPT_ROOT/"
	done

	INFO_SHARE=$INTERNAL_REPO/share/info
	CREATE_ARCHIVE 'initial user data' init "$INTERNAL_REPO" "$OPT_ROOT/share/archive/muos.init.zip"
	CREATE_ARCHIVE 'RetroArch configuration' config "$INFO_SHARE" "$OPT_ROOT/share/archive/ra.config.zip"
	CREATE_ARCHIVE 'name configuration' name "$INFO_SHARE" "$OPT_ROOT/share/archive/muos.name.zip"

	CEDAR_PLATFORM=${ROOTFS_IMAGE##*/}
	[ "$(PLATFORM_FIELD "${CEDAR_PLATFORM%.img}" 3)" = yes ] || rm -rf "$OPT_ROOT/share/wasabi/cedar"
	PRINT_PROGRESS 3 6 'Assembled release data'
}

# A freshly zipped archive differs only by its file date, so an identical one keeps
# the date already in the image and is skipped by the sync
KEEP_UNCHANGED_ARCHIVES() {
	for STAGED_ARCHIVE in "$OPT_ROOT"/share/archive/*.zip; do
		[ -f "$STAGED_ARCHIVE" ] || continue
		IMAGE_ARCHIVE=$MOUNT_POINT/opt/muos/share/archive/${STAGED_ARCHIVE##*/}
		[ -f "$IMAGE_ARCHIVE" ] || continue
		cmp -s "$STAGED_ARCHIVE" "$IMAGE_ARCHIVE" && touch -r "$IMAGE_ARCHIVE" "$STAGED_ARCHIVE"
	done
	return 0
}

PREPARE_ROOTFS() {
	printf "\nPreparing base rootfs: %s\n" "$ROOTFS_IMAGE"
	PRINT_PROGRESS 0 6 'Starting rootfs update'
	BUILD_OPT_STAGE

	MOUNT_IMAGE "$ROOTFS_IMAGE"
	mkdir -p "$MOUNT_POINT/opt/muos"
	KEEP_UNCHANGED_ARCHIVES

	printf '\t- Updating changed files in the rootfs\n'
	rsync -a --delete --inplace --itemize-changes "$OPT_ROOT/" "$MOUNT_POINT/opt/muos/" |
		awk '$1 ~ /^[<>c]/ { changed++ } $1 ~ /^\*deleting/ { deleted++ } END { printf "\t  %d files written, %d removed\n", changed, deleted }'
	rm -rf "$OPT_STAGE"
	OPT_STAGE=
	PRINT_PROGRESS 4 6 'Updated changed files'

	COMMON_ROOTFS_INSTALLER=$MOUNT_POINT/opt/muos/script/system/rootfs.sh
	if [ -f "$COMMON_ROOTFS_INSTALLER" ]; then
		printf '\t- Installing common rootfs configuration\n'
		sh "$COMMON_ROOTFS_INSTALLER" install "$MOUNT_POINT"
	fi

	LIBPACK_LIST=$INTERNAL_REPO/share/conf/libpack.list
	if [ -f "$LIBPACK_LIST" ]; then
		printf '\t- Building compressed library pack\n'
		python3 -I "$SCRIPT_ROOT/libpack.py" "$MOUNT_POINT" "$LIBPACK_LIST" "$LIBPACK_STORE" "$(LIBPACK_NAME)" || {
			printf "Error: unable to build the library pack for %s\n" "${ROOTFS_IMAGE##*/}" >&2
			return 1
		}
		chown -R "$BUILD_OWNER:$BUILD_GROUP" "$LIBPACK_STORE" 2>/dev/null || true
		STAGE_PLATFORM_PACK "$MOUNT_POINT/opt/muos"
	fi

	CEDAR_PLATFORM=${ROOTFS_IMAGE##*/}
	if [ "$(PLATFORM_FIELD "${CEDAR_PLATFORM%.img}" 3)" = yes ]; then
		CEDAR_RUNTIME="$MOUNT_POINT/opt/muos/share/wasabi/cedar"
		if [ -d "$CEDAR_RUNTIME" ]; then
			cp -f "$CEDAR_RUNTIME/etc/cedarx.conf" "$MOUNT_POINT/etc/cedarx.conf"
			cp -f "$CEDAR_RUNTIME/etc/cedarc.conf" "$MOUNT_POINT/etc/cedarc.conf"
		fi
	fi

	PREPARE_KERNEL_MODULES
	PRINT_PROGRESS 5 6 'Prepared kernel modules'

	NORMALISE_ROOTFS_OWNERSHIP
	UNMOUNT_IMAGE
	CLEAR_FREE_SPACE "$ROOTFS_IMAGE"
	PRINT_PROGRESS 6 6 'Rootfs update complete'
}

RESIZE_STAGE_ROOTFS() {
	RESIZE_IMAGE=$1
	RESIZE_BYTES=$2
	RESIZE_MODE=$3
	RESIZE_CURRENT=$(stat -c '%s' "$RESIZE_IMAGE")
	case "$RESIZE_MODE" in
		grow) [ "$RESIZE_BYTES" -gt "$RESIZE_CURRENT" ] || return 0 ;;
		shrink) [ "$RESIZE_BYTES" -lt "$RESIZE_CURRENT" ] || return 0 ;;
	esac
	e2fsck -fp "$RESIZE_IMAGE" >/dev/null 2>&1 || {
		printf 'Error: the rootfs filesystem failed its check before resizing\n' >&2
		return 1
	}
	[ "$RESIZE_MODE" = shrink ] || truncate -s "$RESIZE_BYTES" "$RESIZE_IMAGE"
	RESIZE_FORCE=
	[ "$RESIZE_MODE" = grow ] || RESIZE_FORCE=-f
	resize2fs $RESIZE_FORCE "$RESIZE_IMAGE" "$((RESIZE_BYTES / 1048576))M" >"$RESIZE_IMAGE.log" 2>&1 || {
		cat "$RESIZE_IMAGE.log" >&2
		rm -f "$RESIZE_IMAGE.log"
		printf 'Error: the rootfs content does not fit in %s MiB, so raise ROOTFS_SIZE in config/settings.conf\n' "$((RESIZE_BYTES / 1048576))" >&2
		return 1
	}
	rm -f "$RESIZE_IMAGE.log"
	[ "$RESIZE_MODE" = grow ] || truncate -s "$RESIZE_BYTES" "$RESIZE_IMAGE"
	e2fsck -fn "$RESIZE_IMAGE" >/dev/null 2>&1 || {
		printf 'Error: the rootfs filesystem is not clean after resizing to %s MiB\n' "$((RESIZE_BYTES / 1048576))" >&2
		return 1
	}
	printf '\t- Resized the rootfs from %s MiB to %s MiB\n' "$((RESIZE_CURRENT / 1048576))" "$((RESIZE_BYTES / 1048576))"
}

SPECIALISE_ROOTFS() {
	OUTPUT_IMAGE=$1
	IMAGE_NAME=${OUTPUT_IMAGE##*/}
	case "$IMAGE_NAME" in
		MustardOS_?*_*.img) DEVICE_NAME=${IMAGE_NAME#MustardOS_}; DEVICE_NAME=${DEVICE_NAME%%_*} ;;
		*) DEVICE_NAME= ;;
	esac
	DEVICE_IMAGE=$BASE_DIR/$(printf '%s' "$DEVICE_NAME" | tr '[:upper:]' '[:lower:]').img
	[ -f "$DEVICE_IMAGE" ] || { printf "Error: base image not found: %s\n" "$DEVICE_IMAGE" >&2; return 1; }
	[ -n "$DEVICE_NAME" ] || { printf "Error: unable to identify device image: %s\n" "$IMAGE_NAME" >&2; return 1; }
	DEVICE_PACKAGE=$(printf '%s' "${DEVICE_NAME%%_*}" | tr '[:upper:]' '[:lower:]')
	DEVICE_SOURCE=

	printf "\nSpecialising %s\n" "$IMAGE_NAME"
	ROOTFS_DIRECTORY=$(dirname "$ROOTFS_IMAGE")
	STAGE_DIRECTORY=$(mktemp -d "$ROOTFS_DIRECTORY/stage.XXXXXX")
	STAGE_ROOTFS=$STAGE_DIRECTORY/rootfs.img
	cp --reflink=auto --sparse=always "$ROOTFS_IMAGE" "$STAGE_ROOTFS"
	RESIZE_STAGE_ROOTFS "$STAGE_ROOTFS" "$ROOTFS_SIZE_BYTES" grow

	MOUNT_IMAGE "$STAGE_ROOTFS"
	INSTALL_DEVICE_TREE
	printf '%s' "$BUILD_ID" >"$MOUNT_POINT/opt/muos/config/system/build"
	NORMALISE_ROOTFS_OWNERSHIP

	UPDATE_DEVICE_HEAD || return 1

	MUOS_TREE_CACHE=$TREE_CACHE \
	MUOS_REPO_ROOT=$MUOS_REPO_ROOT \
		"$STAMP_SCRIPT" "$DEVICE_IMAGE" "$MOUNT_POINT" "$DEVICE_PACKAGE"

	NORMALISE_ROOTFS_OWNERSHIP
	UNMOUNT_IMAGE
	RESIZE_STAGE_ROOTFS "$STAGE_ROOTFS" "$ROOTFS_SIZE_BYTES" shrink
	CHECK_ROOTFS_FREE "$STAGE_ROOTFS" "$ROOTFS_MIN_FREE_MIB"
	CLEAR_FREE_SPACE "$STAGE_ROOTFS"
	HEAD_MOVED=$(python3 "$IMAGE_TOOL" resize "$DEVICE_IMAGE" "$ROOTFS_SIZE_BYTES") || {
		printf 'Error: unable to set the rootfs partition size in %s\n' "$IMAGE_NAME" >&2
		return 1
	}
	[ "$HEAD_MOVED" -eq 0 ] || printf '\t- Set the rootfs partition to %s MiB\n' "$((ROOTFS_SIZE_BYTES / 1048576))"
	ROOTFS_LAYOUT=$(python3 "$IMAGE_TOOL" locate "$DEVICE_IMAGE" "$ROOTFS_PARTITION") || {
		printf "Error: unable to locate partition %s in %s\n" "$ROOTFS_PARTITION" "$IMAGE_NAME" >&2
		return 1
	}
	[ "$ROOTFS_LAYOUT" = "$(python3 "$IMAGE_TOOL" locate "$DEVICE_IMAGE" rootfs)" ] || {
		printf "Error: partition %s is not the rootfs partition in %s\n" "$ROOTFS_PARTITION" "$IMAGE_NAME" >&2
		return 1
	}
	[ "$(stat -c '%s' "$DEVICE_IMAGE")" -eq "${ROOTFS_LAYOUT%% *}" ] || {
		printf "Error: device image %s must end where the rootfs partition starts\n" "$IMAGE_NAME" >&2
		return 1
	}
	[ "$(stat -c '%s' "$STAGE_ROOTFS")" -eq "${ROOTFS_LAYOUT##* }" ] || {
		printf "Error: the rootfs image does not match the rootfs partition size in %s\n" "$IMAGE_NAME" >&2
		return 1
	}
	mkdir -p "$(dirname "$OUTPUT_IMAGE")"
	python3 "$IMAGE_TOOL" assemble "$DEVICE_IMAGE" "$STAGE_ROOTFS" "$USERDATA_IMAGE" "$OUTPUT_IMAGE" >/dev/null || {
		printf "Error: unable to assemble %s\n" "$OUTPUT_IMAGE" >&2
		return 1
	}
	chown "$BUILD_OWNER:$BUILD_GROUP" "$OUTPUT_IMAGE" 2>/dev/null || true
	printf '\t- Assembled %s\n' "$OUTPUT_IMAGE"
	for STALE_IMAGE in "$(dirname "$OUTPUT_IMAGE")/MustardOS_${DEVICE_NAME}_"*.img; do
		[ -f "$STALE_IMAGE" ] && [ "$STALE_IMAGE" != "$OUTPUT_IMAGE" ] || continue
		rm -f "$STALE_IMAGE"
		printf '\t- Removed the older image %s\n' "${STALE_IMAGE##*/}"
	done
	"$SH_COMMAND" "$SCRIPT_ROOT/verify.sh" "$OUTPUT_IMAGE" "$ROOTFS_PARTITION"
	rm -rf "$STAGE_DIRECTORY"
	STAGE_DIRECTORY=
}

ROOTFS_PREPARE_ONLY=${ROOTFS_PREPARE_ONLY:-0}
ROOTFS_SKIP_PREPARE=${ROOTFS_SKIP_PREPARE:-0}
case "$ROOTFS_PREPARE_ONLY:$ROOTFS_SKIP_PREPARE" in
	0:0 | 0:1 | 1:0) ;;
	*) printf 'Error: invalid rootfs preparation mode\n' >&2; exit 1 ;;
esac
if [ "$ROOTFS_PREPARE_ONLY" -eq 1 ]; then
	[ "$#" -eq 2 ] || {
		printf "Usage: ROOTFS_PREPARE_ONLY=1 %s ROOTFS_IMAGE ROOTFS_PARTITION\n" "$0" >&2
		exit 1
	}
else
	[ "$#" -ge 3 ] || {
		printf "Usage: %s ROOTFS_IMAGE ROOTFS_PARTITION DEVICE_IMAGE...\n" "$0" >&2
		exit 1
	}
fi

ROOTFS_IMAGE=$1
ROOTFS_PARTITION=$2
shift 2

LOAD_SETTINGS
ROOTFS_PLATFORM=${ROOTFS_IMAGE##*/}
ROOTFS_PLATFORM=${ROOTFS_PLATFORM%.img}
ROOTFS_SIZE_BYTES=$(($(PLATFORM_SETTING ROOTFS_SIZE "$ROOTFS_PLATFORM") * 1048576))
ROOTFS_MIN_FREE_MIB=$(PLATFORM_SETTING ROOTFS_MIN_FREE "$ROOTFS_PLATFORM")

REQUIRE_CMDS awk chgrp chown cmp cp cut debugfs depmod dumpe2fs e2fsck find git grep mcopy mksquashfs mmd mount openssl python3 resize2fs rsync sed sha256sum sort stat strings touch tr truncate umount unzip zip
[ -x "$STAMP_SCRIPT" ] || { printf "Error: stamp worker is not executable: %s\n" "$STAMP_SCRIPT" >&2; exit 1; }
[ -x "$IMAGE_TOOL" ] || { printf "Error: image tool is not executable: %s\n" "$IMAGE_TOOL" >&2; exit 1; }
[ -x "$SCRIPT_ROOT/verify.sh" ] || { printf "Error: image verifier is not executable: %s\n" "$SCRIPT_ROOT/verify.sh" >&2; exit 1; }
[ -f "$ROOTFS_IMAGE" ] || { printf "Error: rootfs image not found: %s\n" "$ROOTFS_IMAGE" >&2; exit 1; }
case "$ROOTFS_PARTITION" in ''|*[!0-9]*) printf "Error: invalid rootfs partition: %s\n" "$ROOTFS_PARTITION" >&2; exit 1 ;; esac
if [ "$ROOTFS_PREPARE_ONLY" -eq 0 ]; then
	for DEVICE_IMAGE in "$@"; do
		BASE_CHECK=${DEVICE_IMAGE##*/MustardOS_}
		BASE_CHECK=$BASE_DIR/$(printf '%s' "${BASE_CHECK%%_*}" | tr '[:upper:]' '[:lower:]').img
		[ -f "$BASE_CHECK" ] || { printf "Error: base image not found: %s\n" "$BASE_CHECK" >&2; exit 1; }
	done
	[ -f "$USERDATA_IMAGE" ] || { printf "Error: userdata image not found: %s\n" "$USERDATA_IMAGE" >&2; exit 1; }
fi

BUILD_ID=$(git -c safe.directory="$INTERNAL_REPO" -C "$INTERNAL_REPO" rev-parse --short HEAD)
[ -n "$BUILD_ID" ] || { printf 'Error: unable to determine build ID\n' >&2; exit 1; }
TREE_CACHE=$(mktemp)
trap CLEAN_UP EXIT HUP INT TERM
PREPARE_MEMORY

if [ "$ROOTFS_SKIP_PREPARE" -eq 0 ]; then
	PREPARE_ROOTFS
fi
if [ "$ROOTFS_PREPARE_ONLY" -eq 1 ]; then
	printf '\nRootfs preparation complete: %s\n' "$ROOTFS_IMAGE"
	exit 0
fi
IMAGE_TOTAL=$#
IMAGE_CURRENT=0
PRINT_PROGRESS 0 "$IMAGE_TOTAL" 'Starting selected device images'
for DEVICE_IMAGE in "$@"; do
	SPECIALISE_ROOTFS "$DEVICE_IMAGE"
	IMAGE_CURRENT=$((IMAGE_CURRENT + 1))
	PRINT_PROGRESS "$IMAGE_CURRENT" "$IMAGE_TOTAL" "${DEVICE_IMAGE##*/} complete"
	CLEAR_MEMORY
done

printf '%s\n' "$BUILD_ID" >"$BUILD_ID_FILE"
chmod 0600 "$BUILD_ID_FILE"
RUN_ROOT chown "$BUILD_OWNER:$BUILD_GROUP" "$BUILD_ID_FILE"
printf '\nRootfs build complete: %s\n' "$BUILD_ID"
