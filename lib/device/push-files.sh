#!/bin/sh
# Runs on the device for ./roux push. The first time a file is replaced, the original is kept, so
# undo returns the device to how it was before the first push however many follow.
set -eu

ROOT=${PUSH_ROOT:-}
TAR=$ROOT/opt/muos/.push.tar
STAGE=$ROOT/opt/muos/.push-stage
KEPT=$ROOT/opt/muos/.push-kept
ADDED=$ROOT/opt/muos/.push-added

case "$1" in
	push)
		trap 'rm -rf "$STAGE" "$TAR"' EXIT
		rm -rf "$STAGE"
		mkdir -p "$STAGE" "$KEPT"
		tar xof "$TAR" -C "$STAGE"
		rm -f "$TAR"
		COUNT=0
		find "$STAGE" ! -type d >"$KEPT.list"
		while IFS= read -r FILE; do
			PLACE=${FILE#"$STAGE"}
			DEST=$ROOT$PLACE
			if [ ! -e "$KEPT$PLACE" ] && [ ! -L "$KEPT$PLACE" ] && ! grep -qxF "$PLACE" "$ADDED" 2>/dev/null; then
				if [ -e "$DEST" ] || [ -L "$DEST" ]; then
					mkdir -p "$KEPT${PLACE%/*}"
					cp -a "$DEST" "$KEPT$PLACE"
				else
					printf '%s\n' "$PLACE" >>"$ADDED"
					case "$PLACE" in
						*_libretro.so) printf 'New core: %s. It shows in the core list after a ./roux update or a new image\n' "${PLACE##*/}" ;;
					esac
				fi
			fi
			mkdir -p "${DEST%/*}"
			mv -f "$FILE" "$DEST"
			COUNT=$((COUNT + 1))
		done <"$KEPT.list"
		rm -f "$KEPT.list"
		sync
		printf 'Files copied: %s\n' "$COUNT"
		;;
	undo)
		if [ ! -d "$KEPT" ] && [ ! -s "$ADDED" ]; then
			printf 'Nothing has been pushed to this device\n'
			exit 0
		fi
		COUNT=0
		if [ -d "$KEPT" ]; then
			find "$KEPT" ! -type d >"$KEPT.list"
			while IFS= read -r FILE; do
				mv -f "$FILE" "$ROOT${FILE#"$KEPT"}"
				COUNT=$((COUNT + 1))
			done <"$KEPT.list"
			rm -rf "$KEPT" "$KEPT.list"
		fi
		GONE=0
		if [ -s "$ADDED" ]; then
			while IFS= read -r PLACE; do
				rm -f "$ROOT$PLACE"
				GONE=$((GONE + 1))
			done <"$ADDED"
			rm -f "$ADDED"
		fi
		sync
		printf 'Old files put back: %s. New files removed: %s\n' "$COUNT" "$GONE"
		;;
esac
