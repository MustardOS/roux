#!/bin/sh

set -eu

RED='\033[31m'
GREEN='\033[32m'
YELLOW='\033[33m'
BLUE='\033[34m'
CYAN='\033[36m'
BOLD='\033[1m'
RESET='\033[0m'

GROW="${GROW:-./grow_rootfs.sh}"
RELEASE_CONF="${RELEASE_CONF:-$(dirname "$0")/../../config/release/release.conf}"
if [ -z "${VERSION:-}" ]; then
	. "$RELEASE_CONF"
	VERSION="${ROUX_RELEASE_VERSION:-$MUOS_VERSION}_${ROUX_RELEASE_CODENAME:-$MUOS_CODENAME}"
fi

BUFFER_MIB="${BUFFER_MIB:-12}"
EXFAT_MIB="${EXFAT_MIB:-4}"
LABEL="${LABEL:-ROMS}"
IMAGE_CONF="${IMAGE_CONF:-$(dirname "$0")/../../config/release/image.conf}"
ROOTFS_DIR="${ROOTFS_DIR:-.}"

printf "\n=============== %b%b MustardOS RootFS Grower (MURG) %b===============\n\n" "$BLUE" "$BOLD" "$RESET"

if [ ! -x "$GROW" ]; then
	printf "%bError%b Cannot execute '%b%s%b'\n" "$RED" "$RESET" "$BOLD" "$GROW" "$RESET" >&2
	exit 1
fi

if [ ! -r "$IMAGE_CONF" ]; then
	printf "%bError%b Cannot read '%b%s%b'\n" "$RED" "$RESET" "$BOLD" "$IMAGE_CONF" "$RESET" >&2
	exit 1
fi

printf "%b%b- Using Version%b     %s\n" "$BLUE" "$BOLD" "$RESET" "$VERSION"
printf "%b%b- Common Grow Args%b  buffer=%sMiB exfat=%sMiB label=%s\n\n" \
	"$BLUE" "$BOLD" "$RESET" "$BUFFER_MIB" "$EXFAT_MIB" "$LABEL"

SUCC=0
FAIL=0
FAILS=""

RUN_ONE() {
	IMG="$1"
	ROOTFS="$2"
	COMMON_ARGS="$3 $BUFFER_MIB $EXFAT_MIB $LABEL"

	if [ ! -r "$IMG" ]; then
		printf "%b%b- Skipping%b       %s\n" "$YELLOW" "$BOLD" "$RESET" "$IMG"
		printf "\t%bReason%b Missing image file\n" "$YELLOW" "$RESET"
		FAIL=$((FAIL + 1))
		FAILS="$FAILS\n$IMG (missing)"
		return 1
	fi

	printf "%b%b- Processing%b     %s\n" "$CYAN" "$BOLD" "$RESET" "$IMG"
	printf "\t%bRootFS%b   %s\n" "$BLUE" "$RESET" "$ROOTFS"
	printf "\t%bArgs%b     %s\n" "$BLUE" "$RESET" "$COMMON_ARGS"

	"$GROW" "$IMG" "$ROOTFS" $COMMON_ARGS
	RC=$?

	if [ "$RC" -eq 0 ]; then
		printf "\t%b%b- Completed OK%b\n" "$GREEN" "$BOLD" "$RESET"
		SUCC=$((SUCC + 1))
	else
		printf "\t%b%b- Failed%b Exit %d\n" "$RED" "$BOLD" "$RESET" "$RC"
		FAIL=$((FAIL + 1))
		FAILS="$FAILS\n$IMG (exit $RC)"
	fi

	printf "\n"
	return "$RC"
}

while IFS='|' read -r PLATFORM MODEL PART; do
	if [ "$#" -gt 0 ]; then
		WANTED=0
		for NAME in "$@"; do [ "$NAME" = "$MODEL" ] && WANTED=1; done
		[ "$WANTED" -eq 1 ] || continue
	fi
	RUN_ONE "$PLATFORM/MustardOS_${MODEL}_${VERSION}.img" "$ROOTFS_DIR/$PLATFORM-ROOTFS.img" "$PART" || :
done <<MODELS
$(grep -v '^[[:space:]]*\(#\|$\)' "$IMAGE_CONF")
MODELS

printf "=============== %b%b Summary %b===============\n" "$BLUE" "$BOLD" "$RESET"
printf "%b%b- Success%b %d\n" "$GREEN" "$BOLD" "$RESET" "$SUCC"

if [ "$FAIL" -eq 0 ]; then
	printf "%b%b- Failed%b  %d\n\n" "$GREEN" "$BOLD" "$RESET" "$FAIL"
else
	printf "%b%b- Failed%b  %d\n" "$RED" "$BOLD" "$RESET" "$FAIL"
	printf "%bFailures:%b%b\n\n" "$RED" "$RESET" "$FAILS"
fi
