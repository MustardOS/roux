#!/bin/sh
set -eu

MUSTARDOS_TREE=$1
OUTPUT_DIR=$2
WORKSPACE=$3
MUOS_REPO_ROOT=$4
DEVICE_NAME=$5
ROOTFS_PLATFORM=$6
export MUOS_REPO_ROOT

SCRIPT_ROOT=$ROUX_ROOT/release/script
IMAGE_TOOL=$SCRIPT_ROOT/image.py
. "$SCRIPT_ROOT/rootfs-tree.sh"
. "$SCRIPT_ROOT/settings.sh"
. "$ROUX_ROOT/config/release/release.conf"
MUOS_PROJECT_CONF=$ROUX_ROOT/config/release
MUOS_LOCAL_CONF=$ROUX_ROOT/config/local
[ ! -r "$MUOS_LOCAL_CONF/builder.conf" ] || . "$MUOS_LOCAL_CONF/builder.conf"
[ -z "${ROUX_RELEASE_VERSION:-}" ] || MUOS_VERSION=$ROUX_RELEASE_VERSION
[ -z "${ROUX_RELEASE_CODENAME:-}" ] || MUOS_CODENAME=$ROUX_RELEASE_CODENAME
export MUOS_VERSION MUOS_CODENAME MUOS_PROJECT_CONF MUOS_LOCAL_CONF
LOAD_SETTINGS
SIZE=${ROUX_IMAGE_ROOTFS_SIZE:-$(PLATFORM_SETTING ROOTFS_SIZE "$ROOTFS_PLATFORM")}
MIN_FREE=${ROUX_IMAGE_ROOTFS_MIN_FREE:-$(PLATFORM_SETTING ROOTFS_MIN_FREE "$ROOTFS_PLATFORM")}

INTERNAL_REPO=$MUOS_REPO_ROOT/internal
LIBPACK_STORE=$INTERNAL_REPO/device/common/pack
ROOTFS_IMAGE=$ROOTFS_PLATFORM.img
DEVICE_PACKAGE=$(printf '%s' "$DEVICE_NAME" | tr '[:upper:]' '[:lower:]')
IMAGE_NAME=${ROUX_IMAGE_NAME_PREFIX:-MustardOS}_${DEVICE_NAME}_${MUOS_VERSION}_${MUOS_CODENAME}.img

[ -f "$WORKSPACE/base/$DEVICE_PACKAGE.img" ] || { echo "No base image for $DEVICE_NAME in $WORKSPACE/base" >&2; exit 1; }

mkdir -p "$OUTPUT_DIR"
STAGE=$(mktemp -d "$OUTPUT_DIR/.image.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT
if [ "${ROUX_IMAGE_COOKBOOK:-mustardos}" != mustardos ]; then
	LIBPACK_STORE=$STAGE/libpack
	mkdir -p "$LIBPACK_STORE"
fi
trap 'exit 1' INT TERM HUP
DEVICE_IMAGE=$STAGE/$DEVICE_PACKAGE.img
EXT4=$STAGE/rootfs.ext4
MOUNT_POINT=$STAGE/tree
OPT=$MOUNT_POINT/opt/muos

printf '\nBuilding %s\n' "$IMAGE_NAME"
cp --reflink=auto "$WORKSPACE/base/$DEVICE_PACKAGE.img" "$DEVICE_IMAGE"
cp -a --reflink=auto "$MUSTARDOS_TREE" "$MOUNT_POINT"
if [ -n "${ROUX_IMAGE_BOARD_ROOTFS:-}" ] && [ -d "$ROUX_IMAGE_BOARD_ROOTFS" ]; then
	cp -a --reflink=auto --remove-destination "$ROUX_IMAGE_BOARD_ROOTFS/." "$MOUNT_POINT/"
	printf '\t- Added the board packages from %s\n' "$ROUX_IMAGE_BOARD_ROOTFS"
fi
INSTALL_DEVICE_TREE
if [ -n "${ROUX_IMAGE_LIB32:-}" ]; then
	install -m 644 "$ROUX_IMAGE_LIB32" "$OPT/share/lib32.sqfs"
	mkdir -p "$MOUNT_POINT/lib" "$MOUNT_POINT/usr/lib32"
	ln -sfn /usr/lib32/ld-linux-armhf.so.3 "$MOUNT_POINT/lib/ld-linux-armhf.so.3"
	printf '\t- Added the 32-bit library pack\n'
fi
for DIR in boot mmc sdcard usb; do mkdir -p "$MOUNT_POINT/mnt/$DIR"; done
for REQUIRED in init sbin/init bin/sh sbin/udevd lib/ld-linux-aarch64.so.1 opt/muos/script/init/sysinit opt/muos/frontend/module/muxfrontend; do
	[ -x "$MOUNT_POINT/$REQUIRED" ] || { echo "Missing boot executable /$REQUIRED" >&2; exit 1; }
done
sh "$OPT/script/system/rootfs.sh" install "$MOUNT_POINT"
INIT_SOURCE=$INTERNAL_REPO
if [ -n "${ROUX_IMAGE_COOKBOOK:-}" ] && [ -d "$INTERNAL_REPO/init" ]; then
	INIT_SOURCE=$STAGE/init-source
	mkdir -p "$INIT_SOURCE"
	cp -a --reflink=auto "$INTERNAL_REPO/init" "$INIT_SOURCE/init"
	python3 -I "$ROUX_ROOT/lib/cookbook.py" "${ROUX_RECIPE_CACHE:-}" init "$ROUX_IMAGE_COOKBOOK" "$INIT_SOURCE/init"
fi
CREATE_ARCHIVE 'initial user data' init "$INIT_SOURCE" "$OPT/share/archive/muos.init.zip"
CREATE_ARCHIVE 'RetroArch configuration' config "$OPT/share/info" "$OPT/share/archive/ra.config.zip"
CREATE_ARCHIVE 'name configuration' name "$OPT/share/info" "$OPT/share/archive/muos.name.zip"

LIBPACK_LIST=$INTERNAL_REPO/share/conf/libpack.list
if [ "${ROUX_IMAGE_LIBPACK:-yes}" = no ]; then
	rm -rf "$OPT/device/common/pack"
elif [ -f "$LIBPACK_LIST" ]; then
	printf '\t- Building compressed library pack\n'
	python3 -I "$SCRIPT_ROOT/libpack.py" "$MOUNT_POINT" "$LIBPACK_LIST" "$LIBPACK_STORE" "$(LIBPACK_NAME)"
	STAGE_PLATFORM_PACK "$OPT"
fi
if [ "$(PLATFORM_FIELD "$ROOTFS_PLATFORM" 3)" = yes ]; then
	if [ -d "$OPT/share/wasabi/cedar" ]; then
		cp -f "$OPT/share/wasabi/cedar/etc/cedarx.conf" "$MOUNT_POINT/etc/cedarx.conf"
		cp -f "$OPT/share/wasabi/cedar/etc/cedarc.conf" "$MOUNT_POINT/etc/cedarc.conf"
	fi
else
	rm -rf "$OPT/share/wasabi/cedar"
fi

git -C "$INTERNAL_REPO" rev-parse --short HEAD >"$STAGE/build.id"
cp "$STAGE/build.id" "$OPT/config/system/build"
printf '%s_%s\n' "$MUOS_VERSION" "$MUOS_CODENAME" >"$OPT/config/system/version"
if [ -n "${ROUX_IMAGE_KERNEL_DIR:-}" ]; then
	[ -f "$ROUX_IMAGE_KERNEL_DIR/boot/Image" ] || { echo "No Roux kernel in $ROUX_IMAGE_KERNEL_DIR" >&2; exit 1; }
	DEVICE_PACKAGE_DIR=$STAGE/package
	cp -a "$INTERNAL_REPO/device/$DEVICE_PACKAGE/package/." "$DEVICE_PACKAGE_DIR/"
	cp -f "$ROUX_IMAGE_KERNEL_DIR/boot/Image" "$DEVICE_PACKAGE_DIR/Image"
	rm -f "$DEVICE_PACKAGE_DIR/SHA256SUMS.sig"
	(cd "$DEVICE_PACKAGE_DIR" && find . -maxdepth 1 -type f ! -name SHA256SUMS | sed 's|^\./||' | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
	export DEVICE_PACKAGE_DIR
	rm -rf "$MOUNT_POINT/lib/modules"
	cp -a "$ROUX_IMAGE_KERNEL_DIR/lib/modules" "$MOUNT_POINT/lib/modules"
	printf '\t- Using the Roux-built kernel %s and its modules\n' "$(ls "$MOUNT_POINT/lib/modules")"
	if [ -n "${ROUX_IMAGE_COOKBOOK:-}" ]; then
		python3 -I "$ROUX_ROOT/lib/cookbook.py" "${ROUX_RECIPE_CACHE:-}" modules "$ROUX_IMAGE_COOKBOOK" "$MOUNT_POINT"
	fi
fi
PREPARE_KERNEL_MODULES
UPDATE_DEVICE_HEAD
python3 "$IMAGE_TOOL" resize "$DEVICE_IMAGE" "$((SIZE * 1048576))" >/dev/null
sh "$SCRIPT_ROOT/stamp.sh" "$DEVICE_IMAGE" "$MOUNT_POINT" "$DEVICE_PACKAGE"

ROOTFS_FS=$(python3 -I -c 'import json, sys; fs = json.load(open(sys.argv[1])).get("rootfs_filesystem", {}); print(fs.get("uuid", ""), fs.get("label", "ROOTFS"))' "$ROUX_ROOT/images/base/$DEVICE_PACKAGE/layout.json")
sh "$ROUX_ROOT/tools/rootfs-ext4.sh" "$MOUNT_POINT" "$EXT4" "$SIZE" "${ROOTFS_FS%% *}" "${ROOTFS_FS#* }"
CHECK_ROOTFS_FREE "$EXT4" "$MIN_FREE"
python3 "$IMAGE_TOOL" assemble "$DEVICE_IMAGE" "$EXT4" "$WORKSPACE/user/userdata.img" "$STAGE/$IMAGE_NAME" >/dev/null
MANIFEST="$IMAGE_NAME.$(date -u +%Y%m%dT%H%M%SZ).$$.manifest.json"
python3 -I "$ROUX_ROOT/lib/image_manifest.py" snapshot "$MOUNT_POINT" "$MUSTARDOS_TREE.packages.tsv" "$IMAGE_NAME" "$STAGE/$MANIFEST"
mv -f "$STAGE/$IMAGE_NAME" "$OUTPUT_DIR/$IMAGE_NAME"
python3 -I "$ROUX_ROOT/lib/image_manifest.py" publish "$STAGE/$MANIFEST" "$OUTPUT_DIR" "$IMAGE_NAME"
printf '\t- Image comparison manifest: %s/%s\n' "$OUTPUT_DIR" "$MANIFEST"
chmod 600 "$STAGE/build.id"
mv -f "$STAGE/build.id" "$WORKSPACE/var/build.id"
printf '\t- Wrote %s/%s\n' "$OUTPUT_DIR" "$IMAGE_NAME"
