#!/bin/sh

ROUX_DEVICE_ROWS() {
	DEVICE_ROWS "$ROUX_ROOT"
}

ROUX_DEVICE_FIELD() {
	ROUX_DEVICE_ROWS | awk -F '|' -v device="$1" -v field="$2" 'toupper($2) == toupper(device) { print $field; exit }'
}

ROUX_BOARD_HAS_VARIANTS() {
	grep -qs "^\[options@$1\]" "$ROUX_ROOT"/packages/recipes/*/*.roux "$ROUX_ROOT"/packages/recipes/*/*/*.roux "$ROUX_ROOT"/packages/recipes/custom/*.roux && return 0
	for ROUX_BHV_DIR in "$ROUX_ROOT"/packages/patches/*/"$1" "$ROUX_ROOT"/packages/patches/libretro/*/"$1" "$ROUX_ROOT"/packages/files/*/"$1" "$ROUX_ROOT"/packages/files/libretro/*/"$1"; do
		[ -d "$ROUX_BHV_DIR" ] && return 0
	done
	return 1
}

ROUX_NO_DEVICE() {
	ROUX_ND_LIKE=$(ROUX_DEVICE_ROWS | awk -F '|' -v wanted="$1" '
		function plain(s) { s = tolower(s); gsub(/[^a-z0-9]/, "", s); return s }
		BEGIN { wanted = plain(wanted) }
		wanted != "" { name = plain($2); if (index(name, wanted) || index(wanted, name)) { found = found (count++ ? ", " : "") $2 } }
		END { print found }')
	ROUX_DIE "No device named $1 in device/ (see ./roux devices)${ROUX_ND_LIKE:+. Did you mean $ROUX_ND_LIKE?}"
}

ROUX_CHECK_DEVICES() {
	[ "$#" -gt 0 ] || ROUX_DIE "Name the devices, or all (see ./roux devices)"
	[ "$#" -eq 1 ] && [ "$1" = all ] && return 0
	for ROUX_CD in "$@"; do
		[ -n "$(ROUX_DEVICE_FIELD "$ROUX_CD" 2)" ] || ROUX_NO_DEVICE "$ROUX_CD"
	done
}

ROUX_DEVICE_TARGETS() {
	[ "$#" -gt 0 ] || ROUX_DIE "Name the devices, or all (see ./roux devices)"
	if [ "$#" -eq 1 ] && [ "$1" = all ]; then
		ROUX_DEVICE_ROWS | cut -d '|' -f 2
		return
	fi
	for ROUX_DT in "$@"; do
		ROUX_DT_NAME=$(ROUX_DEVICE_FIELD "$ROUX_DT" 2)
		[ -n "$ROUX_DT_NAME" ] || ROUX_NO_DEVICE "$ROUX_DT"
		printf '%s\n' "$ROUX_DT_NAME"
	done
}

ROUX_IMAGE_REPOS() {
	[ -d "$ROUX_REPO_ROOT/internal/.git" ] || ROUX_DIE "No MustardOS repositories in $ROUX_REPO_ROOT, so run ./roux setup"
}

ROUX_IMAGE_SETUP() {
	ROUX_IMAGE_REPOS
	ROUX_PREPARE_WORKSPACE
}

ROUX_IMAGE_OPTIONS() {
	ROUX_IO_KERNEL=$ROUX_IMAGE_KERNEL
	ROUX_IO_COOKBOOK=$ROUX_IMAGE_COOKBOOK
	ROUX_IO_REST=
	while [ "$#" -gt 0 ]; do
		case "$1" in
			--cookbook)
				[ "$#" -ge 2 ] || ROUX_DIE "--cookbook needs a name, from ./roux cookbook list"
				ROUX_IO_COOKBOOK=$2
				shift 2
				;;
			--kernel)
				[ "$#" -ge 2 ] || ROUX_DIE "--kernel needs stock or roux"
				ROUX_IO_KERNEL=$2
				shift 2
				;;
			*)
				ROUX_IO_REST="$ROUX_IO_REST $1"
				shift
				;;
		esac
	done
	case "$ROUX_IO_KERNEL" in stock | roux) ;; *) ROUX_DIE "--kernel is stock or roux, not $ROUX_IO_KERNEL" ;; esac
	[ "$ROUX_IO_COOKBOOK" = mustardos ] || [ -r "$ROUX_ROOT/packages/cookbooks/$ROUX_IO_COOKBOOK.list" ] ||
		ROUX_DIE "No cookbook named $ROUX_IO_COOKBOOK; ./roux cookbook list shows them"
}

ROUX_CHECK_NAMES() {
	ROUX_CN_COMMAND=$1
	shift
	case "$ROUX_CN_COMMAND:${1:-}" in
		release:run | release:list | release:help | *:) return 0 ;;
	esac
	case "$ROUX_CN_COMMAND" in
		build | rebuild | fetch | package)
			for ROUX_CN in "$@"; do
				[ -r "$ROUX_RECIPE_CACHE/$ROUX_CN.sh" ] || ROUX_DIE "No recipe named $ROUX_CN (see ./roux list)"
			done
			;;
		rootfs | overlay | board-rootfs)
			[ -r "$ROUX_ROOT/packages/sets/$1.list" ] || [ -r "$ROUX_ROOT/packages/cookbooks/$1.list" ] ||
				ROUX_DIE "No package set named $1 in sets or cookbooks"
			;;
		image | verify | shrink | release)
			(
				ROUX_IMAGE_OPTIONS "$@"
				ROUX_CHECK_DEVICES $ROUX_IO_REST
				case "$ROUX_CN_COMMAND" in image | release) ROUX_IMAGE_REPOS ;; esac
			) || exit 1
			;;
	esac
}

ROUX_IMAGE() {
	ROUX_IMAGE_MAKE "$@"
	[ -z "$ROUX_IM_BUILT" ] || ROUX_OK "Images are in $ROUX_WORKSPACE/device:$ROUX_IM_BUILT"
	[ -z "$ROUX_IM_FAILED" ] || ROUX_DIE "These images did not build:$ROUX_IM_FAILED. Finished work is kept, so try again with ./roux image --cookbook $ROUX_IO_COOKBOOK --kernel $ROUX_IO_KERNEL$ROUX_IM_FAILED"
}

ROUX_IMAGE_SPACE() {
	ROUX_IS_PREFIX=$(ROUX_IMAGE_PREFIX "$ROUX_IO_COOKBOOK")
	ROUX_IS_NEW=0
	for ROUX_IS_D in "$@"; do
		[ -f "$ROUX_WORKSPACE/device/${ROUX_IS_PREFIX}_${ROUX_IS_D}_${MUOS_VERSION}_${MUOS_CODENAME}.img" ] || ROUX_IS_NEW=$((ROUX_IS_NEW + 1))
	done
	ROUX_IS_SIDE=${ROUX_IMAGE_PARALLEL:-3}
	[ "$ROUX_IS_SIDE" -le "$#" ] || ROUX_IS_SIDE=$#
	ROUX_IS_NEED=$(((ROUX_IS_NEW + ROUX_IS_SIDE * 2) * ${ROOTFS_SIZE:-4096} / 1024))
	ROUX_IS_FREE=$(($(df -Pk "$ROUX_WORKSPACE" | awk 'NR == 2 { print $4 }') / 1048576 - ${ROUX_DISK_RESERVE_GIB:-20}))
	[ "$ROUX_IS_FREE" -ge 0 ] || ROUX_IS_FREE=0
	[ "$ROUX_IS_NEED" -gt "$ROUX_IS_FREE" ]
}

ROUX_IMAGE_PLATFORMS() {
	ROUX_IM_PLATFORMS=$(for ROUX_IM_D in "$@"; do ROUX_DEVICE_FIELD "$ROUX_IM_D" 1 | tr '[:upper:]' '[:lower:]'; done | sort -u)
}

# One platform or device failing leaves the others to finish. Sets ROUX_IM_BUILT and ROUX_IM_FAILED.
ROUX_IMAGE_MAKE() {
	ROUX_IMAGE_OPTIONS "$@"
	set -- $ROUX_IO_REST
	ROUX_CHECK_DEVICES "$@"
	ROUX_IM_DEVICES=$(ROUX_DEVICE_TARGETS "$@" | tr '\n' ' ')
	ROUX_IMAGE_SETUP
	ROUX_RELEASE_LOAD
	ROUX_IMAGE_PLATFORMS $ROUX_IM_DEVICES
	# shellcheck disable=SC2086
	! ROUX_IMAGE_SPACE $ROUX_IM_DEVICES || ROUX_WARN "These images need about $ROUX_IS_NEED GiB, and $ROUX_IS_FREE GiB is free beyond what Roux leaves for other programs. ./roux disk shows what can be removed"
	ROUX_IM_BAD=
	for ROUX_IM_P in $ROUX_IM_PLATFORMS; do
		ROUX_IM_START=$(date +%s)
		ROUX_LOG "Building $ROUX_IM_P-rootfs ($ROUX_IO_COOKBOOK cookbook)"
		if ! "$ROUX_ROOT/roux" -a "$ROUX_ARCH" -p "$ROUX_IM_P" rootfs "$ROUX_IO_COOKBOOK"; then
			ROUX_WARN "The $ROUX_IM_P system did not build, so its images are skipped"
			ROUX_IM_BAD="$ROUX_IM_BAD $ROUX_IM_P"
			continue
		fi
		ROUX_LOG "Built $ROUX_IM_P-rootfs in $(($(date +%s) - ROUX_IM_START))s"
		if ROUX_IMAGE_WANTS_LIB32 "$ROUX_IM_P"; then
			ROUX_IM_START=$(date +%s)
			ROUX_LOG "Building $ROUX_IM_P-lib32 (32-bit library pack)"
			if ! "$ROUX_ROOT/roux" -a armhf -p "$ROUX_IM_P" lib32; then
				ROUX_WARN "The $ROUX_IM_P 32-bit library pack did not build, so its images are skipped"
				ROUX_IM_BAD="$ROUX_IM_BAD $ROUX_IM_P"
				continue
			fi
			ROUX_LOG "Built $ROUX_IM_P-lib32 in $(($(date +%s) - ROUX_IM_START))s"
		fi
	done
	ROUX_IM_READY=
	ROUX_IM_FAILED=
	for ROUX_IM_D in $ROUX_IM_DEVICES; do
		if ROUX_IMAGE_PARTS "$ROUX_IM_D"; then
			ROUX_IM_READY="$ROUX_IM_READY $ROUX_IM_D"
		else
			ROUX_IM_FAILED="$ROUX_IM_FAILED $ROUX_IM_D"
		fi
	done
	# Each image is single threaded, so several devices are built side by side, each with its own log.
	mkdir -p "$ROUX_WORKSPACE/log/image"
	ROUX_IM_STATUS=$(mktemp -d "$ROUX_WORKSPACE/.images.XXXXXX")
	ROUX_IM_BATCH=0
	ROUX_IM_PIDS=
	for ROUX_IM_D in $ROUX_IM_READY; do
		ROUX_IMAGE_DEVICE "$ROUX_IM_D" "$ROUX_IM_STATUS/$ROUX_IM_D" &
		ROUX_IM_PIDS="$ROUX_IM_PIDS $!"
		ROUX_IM_BATCH=$((ROUX_IM_BATCH + 1))
		if [ "$ROUX_IM_BATCH" -ge "${ROUX_IMAGE_PARALLEL:-3}" ]; then
			wait $ROUX_IM_PIDS || :
			ROUX_IM_PIDS=
			ROUX_IM_BATCH=0
		fi
	done
	[ -z "$ROUX_IM_PIDS" ] || wait $ROUX_IM_PIDS || :
	ROUX_IM_BUILT=
	for ROUX_IM_D in $ROUX_IM_READY; do
		if [ "$(cat "$ROUX_IM_STATUS/$ROUX_IM_D" 2>/dev/null)" = 0 ]; then
			ROUX_IM_BUILT="$ROUX_IM_BUILT $ROUX_IM_D"
		else
			ROUX_IM_FAILED="$ROUX_IM_FAILED $ROUX_IM_D"
		fi
	done
	rm -rf "$ROUX_IM_STATUS"
}

ROUX_IMAGE_PARTS() {
	ROUX_IP_LOWER=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')
	case " $ROUX_IM_BAD " in *" $(ROUX_DEVICE_FIELD "$1" 1 | tr '[:upper:]' '[:lower:]') "*) return 1 ;; esac
	if ROUX_BOARD_HAS_VARIANTS "$ROUX_IP_LOWER"; then
		ROUX_LOG "Building the $ROUX_IP_LOWER board packages ($ROUX_IO_COOKBOOK cookbook)"
		"$ROUX_ROOT/roux" -a "$ROUX_ARCH" -b "$ROUX_IP_LOWER" board-rootfs "$ROUX_IO_COOKBOOK" || {
			ROUX_WARN "The $ROUX_IP_LOWER board packages did not build, so $1 is skipped"
			return 1
		}
	fi
	if ROUX_IMAGE_ROUX_KERNEL "$ROUX_IP_LOWER"; then
		[ "$ROUX_IO_KERNEL" = roux ] || ROUX_LOG "$1 has no stock kernel, so its image uses the Roux kernel"
		"$ROUX_ROOT/roux" -b "$ROUX_IP_LOWER" boot build "$ROUX_IP_LOWER" || {
			ROUX_WARN "The $ROUX_IP_LOWER boot files did not build, so $1 is skipped"
			return 1
		}
	elif [ "$ROUX_IO_KERNEL" = roux ]; then
		ROUX_LOG "$1 keeps its vendor kernel; Roux builds kernels from source only for devices whose boot.json names one"
	fi
}

ROUX_IMAGE_ROUX_KERNEL() {
	[ -n "$(ROUX_BOOT_FIELD "$1" kernel 2>/dev/null)" ] || return 1
	[ "$ROUX_IO_KERNEL" = roux ] && return 0
	ROUX_IRK_FILE=$(ROUX_BOOT_FIELD "$1" kernel_file 2>/dev/null)
	[ ! -f "$ROUX_ROOT/device/$1/files/package/${ROUX_IRK_FILE:-Image}" ]
}

# Platforms with PLATFORM_LIB32 get the 32-bit pack, unless the cookbook says lib32 = no.
ROUX_IMAGE_WANTS_LIB32() {
	ROUX_LIB32_OPTIONS "$1" >/dev/null || return 1
	[ "$(ROUX_COOKBOOK option "$ROUX_IO_COOKBOOK" lib32)" = yes ]
}

ROUX_IMAGE_DEVICE() {
	ROUX_ID_P=$(ROUX_DEVICE_FIELD "$1" 1 | tr '[:upper:]' '[:lower:]')
	ROUX_ID_LOWER=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')
	ROUX_ID_ARCH=$(sed -n 's/^ROUX_ARCH=//p' "$ROUX_ROOT/device/platform/$ROUX_ID_P/platform.conf")
	ROUX_ID_OUT=$ROUX_OUT_ROOT/${ROUX_ID_ARCH:-$ROUX_ARCH}
	ROUX_IMAGE_LOADER=$(ARCH_VALUE "$ROUX_ROOT" "${ROUX_ID_ARCH:-$ROUX_ARCH}" ARCH_DYNAMIC_LOADER)
	ROUX_IMAGE_KERNEL_DIR=
	ROUX_IMAGE_KERNEL_FILE=
	if ROUX_IMAGE_ROUX_KERNEL "$ROUX_ID_LOWER"; then
		ROUX_IMAGE_KERNEL_DIR=$ROUX_WORKSPACE/boot/$ROUX_ID_LOWER
		ROUX_IMAGE_KERNEL_FILE=$(ROUX_BOOT_FIELD "$ROUX_ID_LOWER" kernel_file)
	fi
	ROUX_IMAGE_KERNEL_FILE=${ROUX_IMAGE_KERNEL_FILE:-Image}
	ROUX_IMAGE_LIB32=
	if ROUX_IMAGE_WANTS_LIB32 "$ROUX_ID_P"; then
		ROUX_IMAGE_LIB32=$ROUX_OUT_ROOT/armhf/platform/$ROUX_ID_P/lib32.sqfs
	fi
	ROUX_IMAGE_ROOTFS_SIZE=$(ROUX_COOKBOOK option "$ROUX_IO_COOKBOOK" "rootfs_size_$ROUX_ID_P")
	[ -n "$ROUX_IMAGE_ROOTFS_SIZE" ] || ROUX_IMAGE_ROOTFS_SIZE=$(ROUX_COOKBOOK option "$ROUX_IO_COOKBOOK" rootfs_size)
	ROUX_IMAGE_NAME_PREFIX=$(ROUX_IMAGE_PREFIX "$ROUX_IO_COOKBOOK")
	ROUX_IMAGE_ROOTFS_MIN_FREE=$(ROUX_COOKBOOK option "$ROUX_IO_COOKBOOK" "rootfs_min_free_$ROUX_ID_P")
	[ -n "$ROUX_IMAGE_ROOTFS_MIN_FREE" ] || ROUX_IMAGE_ROOTFS_MIN_FREE=$(ROUX_COOKBOOK option "$ROUX_IO_COOKBOOK" rootfs_min_free)
	ROUX_IMAGE_COOKBOOK=$ROUX_IO_COOKBOOK
	ROUX_IMAGE_LIBPACK=$(ROUX_COOKBOOK option "$ROUX_IO_COOKBOOK" libpack)
	ROUX_IMAGE_BOARD_ROOTFS=$ROUX_ID_OUT/platform/$ROUX_ID_P/board/$ROUX_ID_LOWER/rootfs/$ROUX_IO_COOKBOOK
	ROUX_BOARD_HAS_VARIANTS "$ROUX_ID_LOWER" || ROUX_IMAGE_BOARD_ROOTFS=
	export ROUX_IMAGE_BOARD_ROOTFS ROUX_IMAGE_KERNEL_DIR ROUX_IMAGE_KERNEL_FILE ROUX_IMAGE_LOADER ROUX_IMAGE_LIB32 ROUX_IMAGE_ROOTFS_SIZE ROUX_IMAGE_NAME_PREFIX ROUX_IMAGE_COOKBOOK ROUX_IMAGE_ROOTFS_MIN_FREE ROUX_IMAGE_LIBPACK
	ROUX_ID_LOG=$ROUX_WORKSPACE/log/image/$1.log
	ROUX_ID_START=$(date +%s)
	ROUX_LOG "Building $1 image"
	if ROUX_SYSTEM_PYTHON sh "$ROUX_ROOT/lib/image/device-image.sh" "$ROUX_ID_OUT/platform/$ROUX_ID_P/rootfs/$ROUX_IO_COOKBOOK" \
		"$ROUX_WORKSPACE/device" "$ROUX_WORKSPACE" "$ROUX_REPO_ROOT" "$1" "$ROUX_ID_P" >"$ROUX_ID_LOG" 2>&1; then
		printf '0\n' >"$2"
		ROUX_LOG "Built $1 in $(($(date +%s) - ROUX_ID_START))s"
	else
		printf '1\n' >"$2"
		tail -n 30 "$ROUX_ID_LOG" >&2
		printf '\033[1;31mError:\033[0m %s failed, the full log is %s\n' "$1" "$ROUX_ID_LOG" >&2
	fi
}

ROUX_IMAGE_PREFIX() {
	if [ "$1" = mustardos ]; then
		printf 'MustardOS\n'
	else
		printf '%s\n' "$1" | awk -F- '{ for (i = 1; i <= NF; i++) $i = toupper(substr($i, 1, 1)) substr($i, 2) } 1' OFS=-
	fi
}

ROUX_RELEASE_IMAGES() {
	ROUX_IMAGE_OPTIONS "$@"
	ROUX_RI_KERNEL=$ROUX_IO_KERNEL
	ROUX_RI_COOKBOOK=$ROUX_IO_COOKBOOK
	set -- $ROUX_IO_REST
	ROUX_CHECK_DEVICES "$@"
	ROUX_RI_DEVICES=$(ROUX_DEVICE_TARGETS "$@" | tr '\n' ' ')
	if [ "$ROUX_CORE_REFRESH" != yes ]; then
		ROUX_LOG "Building the core versions in the recipes"
	elif [ "${ROUX_UPSTREAM:-0}" = 1 ]; then
		python3 -I "$ROUX_ROOT/lib/build/recipes.py" refresh-cores "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" "$ROUX_SOURCES" ||
			ROUX_DIE "Could not refresh the libretro recipes"
	else
		ROUX_LOG "Upstream access is disabled; building with pinned libretro sources"
	fi
	ROUX_LOG "Building, verifying and shrinking: $ROUX_RI_DEVICES"
	# shellcheck disable=SC2086
	ROUX_IMAGE_MAKE --kernel "$ROUX_RI_KERNEL" --cookbook "$ROUX_RI_COOKBOOK" $ROUX_RI_DEVICES
	ROUX_RI_GOOD=
	for ROUX_RI_D in $ROUX_IM_BUILT; do
		if "$ROUX_ROOT/roux" verify --cookbook "$ROUX_RI_COOKBOOK" "$ROUX_RI_D"; then
			ROUX_RI_GOOD="$ROUX_RI_GOOD $ROUX_RI_D"
		else
			ROUX_IM_FAILED="$ROUX_IM_FAILED $ROUX_RI_D"
		fi
	done
	if [ -n "$ROUX_RI_GOOD" ]; then
		# shellcheck disable=SC2086
		ROUX_SHRINK --cookbook "$ROUX_RI_COOKBOOK" $ROUX_RI_GOOD
		ROUX_OK "Release files for$ROUX_RI_GOOD are in $ROUX_WORKSPACE/compress and $ROUX_WORKSPACE/torrent"
	fi
	[ -z "$ROUX_IM_FAILED" ] || ROUX_DIE "These releases did not finish:$ROUX_IM_FAILED. Finished work is kept, so try again with ./roux release --cookbook $ROUX_RI_COOKBOOK --kernel $ROUX_RI_KERNEL$ROUX_IM_FAILED"
}

ROUX_VERIFY() {
	ROUX_IMAGE_OPTIONS "$@"
	set -- $ROUX_IO_REST
	ROUX_CHECK_DEVICES "$@"
	ROUX_RELEASE_LOAD
	ROUX_VF_PREFIX=$(ROUX_IMAGE_PREFIX "$ROUX_IO_COOKBOOK")
	set -- $(ROUX_DEVICE_TARGETS "$@")
	for ROUX_VF_D in "$@"; do
		ROUX_VF_IMAGE=$ROUX_WORKSPACE/device/${ROUX_VF_PREFIX}_${ROUX_VF_D}_${MUOS_VERSION}_${MUOS_CODENAME}.img
		[ -f "$ROUX_VF_IMAGE" ] || ROUX_DIE "No $ROUX_IO_COOKBOOK image for $ROUX_VF_D, so run ./roux image --cookbook $ROUX_IO_COOKBOOK $ROUX_VF_D"
		MUOS_REPO_ROOT=$ROUX_REPO_ROOT \
			ROUX_SYSTEM_PYTHON sh "$ROUX_ROOT/lib/release/verify.sh" "$ROUX_VF_IMAGE" "$(ROUX_DEVICE_FIELD "$ROUX_VF_D" 3)" ||
			ROUX_DIE "$ROUX_VF_D did not verify"
	done
}

ROUX_SHRINK() {
	ROUX_IMAGE_OPTIONS "$@"
	set -- $ROUX_IO_REST
	ROUX_CHECK_DEVICES "$@"
	ROUX_SH_PREFIX=$(ROUX_IMAGE_PREFIX "$ROUX_IO_COOKBOOK")
	set -- $(ROUX_DEVICE_TARGETS "$@")
	(
		ROUX_RELEASE_LOAD
		ROUX_CP_IMAGES=
		for ROUX_CP_D in "$@"; do
			ROUX_CP_IMAGE=$ROUX_WORKSPACE/device/${ROUX_SH_PREFIX}_${ROUX_CP_D}_${MUOS_VERSION}_${MUOS_CODENAME}.img
			[ -f "$ROUX_CP_IMAGE" ] || ROUX_DIE "No $ROUX_IO_COOKBOOK image for $ROUX_CP_D, so run ./roux image --cookbook $ROUX_IO_COOKBOOK $ROUX_CP_D"
			ROUX_CP_IMAGES="$ROUX_CP_IMAGES $ROUX_CP_IMAGE"
		done
		mkdir -p "$ROUX_WORKSPACE/compress" "$ROUX_WORKSPACE/torrent"
		# shellcheck disable=SC2086
		MUOS_VERSION=$MUOS_VERSION MUOS_CODENAME=$MUOS_CODENAME COMPRESS_LEVEL=${COMPRESS_LEVEL:-6} COMPRESS_JOBS=$ROUX_JOBS \
			RELEASE_ASSET_LIMIT=${RELEASE_ASSET_LIMIT:-2147483648} TORRENT_DIR=$ROUX_WORKSPACE/torrent \
			TRACKER_FILE=$ROUX_ROOT/config/trackers.list \
			ROUX_SYSTEM_PYTHON sh "$ROUX_ROOT/lib/release/compress.sh" "$ROUX_WORKSPACE/compress" "$ROUX_WORKSPACE/var/build.id" $ROUX_CP_IMAGES
	) || ROUX_DIE "Compression failed"
}

ROUX_DEVICE_ADD() {
	[ "$#" -eq 2 ] || ROUX_DIE "Usage: ./roux device add DEVICE PLATFORM, such as ./roux device add MY-HANDHELD a133"
	ROUX_DA_NAME=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')
	ROUX_DA_PLATFORM=$(printf '%s' "$2" | tr '[:upper:]' '[:lower:]')
	case "$ROUX_DA_NAME" in '' | platform | common | [!a-z0-9]* | *[!a-z0-9._-]*) ROUX_DIE "Use a simple device name" ;; esac
	[ -r "$ROUX_ROOT/device/platform/$ROUX_DA_PLATFORM/platform.conf" ] ||
		ROUX_DIE "No platform named $ROUX_DA_PLATFORM; pick one of: $(cd "$ROUX_ROOT/device/platform" && ls ./*/platform.conf | cut -d / -f 2 | tr '\n' ' ')"
	ROUX_DA_CONF=$ROUX_ROOT/device/$ROUX_DA_NAME/device.conf
	if [ -e "$ROUX_DA_CONF" ]; then
		[ "$(sed -n 's/^DEVICE_PLATFORM=//p' "$ROUX_DA_CONF")" = "$ROUX_DA_PLATFORM" ] || ROUX_DIE "$ROUX_DA_CONF already puts it on another platform"
	else
		mkdir -p "$ROUX_ROOT/device/$ROUX_DA_NAME"
		printf 'DEVICE_PLATFORM=%s\n' "$ROUX_DA_PLATFORM" >"$ROUX_DA_CONF"
		ROUX_OK "Wrote device/$ROUX_DA_NAME/device.conf"
	fi
	ROUX_DA_LEFT=
	if [ ! -f "$ROUX_ROOT/device/$ROUX_DA_NAME/base/layout.json" ]; then
		ROUX_DA_LEFT=1
		printf 'To do: a base kit from its stock card, with ./roux base rip %s /dev/sdX\n' "$ROUX_DA_NAME"
	fi
	ROUX_DA_LIKE=$(ROUX_DEVICE_ROWS | awk -F '|' -v p="$ROUX_DA_PLATFORM" -v d="$ROUX_DA_NAME" 'tolower($1) == p && tolower($2) != d { print tolower($2); exit }')
	if [ ! -e "$ROUX_ROOT/device/$ROUX_DA_NAME/settings.json" ]; then
		ROUX_DA_LEFT=1
		python3 -I "$ROUX_ROOT/lib/device/devicetree.py" new "$ROUX_ROOT" "$ROUX_DA_NAME" "${ROUX_DA_LIKE:-}" || ROUX_DIE "Could not write its settings"
		ROUX_OK "Wrote device/$ROUX_DA_NAME/settings.json${ROUX_DA_LIKE:+, copied from $ROUX_DA_LIKE}"
		printf 'To do: correct its screen, buttons, audio and battery in device/%s/settings.json\n' "$ROUX_DA_NAME"
	fi
	if [ ! -d "$ROUX_REPO_ROOT/internal/device/$ROUX_DA_NAME/control" ]; then
		ROUX_DA_LEFT=1
		printf 'To do: its button maps in %s/internal/device/%s/control%s\n' "$ROUX_REPO_ROOT" "$ROUX_DA_NAME" "${ROUX_DA_LIKE:+, starting from a copy of $ROUX_DA_LIKE}"
	fi
	[ -n "$ROUX_DA_LEFT" ] || ROUX_OK "Ready to build with ./roux image $ROUX_DA_NAME"
}
