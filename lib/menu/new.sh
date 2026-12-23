#!/bin/sh

# Guided ways to add something, from ./roux new and the Packages menu.
ROUX_NEW() {
	ROUX_NW=${1:-}
	[ -n "$ROUX_NW" ] || ROUX_NW=$(UI_MENU_CONTEXT=new UI_MENU "Add something new" "Roux asks a few questions, then writes the files." \
		core "A libretro core, from its GitHub address" \
		package "A package, from its source archive or GitHub address" \
		device "A device Roux does not know yet") || return 0
	case "$ROUX_NW" in
		core) ROUX_NEW_CORE ;;
		package) ROUX_NEW_PACKAGE ;;
		device) ROUX_NEW_DEVICE ;;
	esac
}

ROUX_NEW_CORE() {
	ROUX_NC_URL=$(UI_INPUT "New core" "The core's GitHub address, such as https://github.com/libretro/gambatte-libretro" "") || return 0
	[ -n "$ROUX_NC_URL" ] || return 0
	ROUX_NC_SYSTEMS=$(python3 -I "$ROUX_ROOT/lib/build/add-core.py" --systems "$ROUX_REPO_ROOT") || {
		UI_MESSAGE "New core" "$ROUX_NC_SYSTEMS\n\nThe list of systems comes from the internal repository. Settings > Update the MustardOS repositories fetches it."
		return 0
	}
	ROUX_NC_SYSTEM=$(ROUX_MENU_PICK_ROWS "$ROUX_NC_SYSTEMS" "New core" "Which system does it play? / filters the list.") || return 0
	ROUX_MENU_LOGS
	UI_RUN_ACTION "Adding a core" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" add-core "$ROUX_NC_URL" "$ROUX_NC_SYSTEM" || return 0
	[ "$UI_ACTION_RESULT" = 0 ] || return 0
	ROUX_NC_NAME=$(sed -n 's/.*\.\/roux build \(libretro-[^ ]*\)$/\1/p' "$UI_ACTION_LOG" | tail -n 1)
	python3 "$ROUX_ROOT/lib/build/recipe.py" --cache "$ROUX_RECIPE_CACHE" "$ROUX_ROOT"
	[ -z "$ROUX_NC_NAME" ] || ! UI_CONFIRM "$ROUX_NC_NAME added" "Its recipe is in packages/recipes/libretro/${ROUX_NC_NAME#libretro-}. Check the display name and bios_required in packages/files/libretro/${ROUX_NC_NAME#libretro-}/manifest.json.\n\nBuild it now?" ||
		ROUX_MENU_RUN "Building $ROUX_NC_NAME" build "$ROUX_NC_NAME"
}

ROUX_NEW_VALUE() {
	printf '%s\n' "$ROUX_NEW_FOUND" | sed -n "s/^$1=//p"
}

ROUX_NEW_PACKAGE() {
	ROUX_NEW_URL=$(UI_INPUT "New package" "Address of its GitHub repository or source archive. Roux reads the version, checksum and build system from it. Leave it empty to fill everything in yourself." "") || return 0
	ROUX_NEW_FOUND=
	ROUX_NEW_PROMPT="Create a source archive recipe using the selected build system."
	if [ -n "$ROUX_NEW_URL" ]; then
		printf '\033[H\033[2J\n  \033[1mNew package\033[0m\n\n  Downloading and reading the source...\n' >/dev/tty 2>/dev/null || :
		if ROUX_NEW_FOUND=$(python3 -I "$ROUX_ROOT/lib/build/suggest.py" "$ROUX_SOURCES" "$ROUX_NEW_URL" 2>"$TMPDIR/suggest.$$"); then
			ROUX_NEW_PROMPT="Filled in from the source. Check each value, and add what it depends on."
		else
			ROUX_NEW_PROMPT="$(tail -n 1 "$TMPDIR/suggest.$$"). Fill in the rest yourself."
			ROUX_NEW_FOUND="url=$ROUX_NEW_URL"
		fi
		rm -f "$TMPDIR/suggest.$$"
	fi
	ROUX_NEW_GROUPS=
	for ROUX_NEW_DIR in "$ROUX_ROOT"/packages/recipes/*; do
		[ -d "$ROUX_NEW_DIR" ] || continue
		ROUX_NEW_GROUPS=${ROUX_NEW_GROUPS:+$ROUX_NEW_GROUPS|}${ROUX_NEW_DIR##*/}
	done
	ROUX_NEW_STYLES=$(python3 -I "$ROUX_ROOT/lib/build/recipe.py" --archive-styles) || return 1
	ROUX_NEW_STYLE=$(ROUX_NEW_VALUE style)
	set -- name "Package name" "$(ROUX_NEW_VALUE name)" '' group "Category" "${ROUX_MR_GROUP:-custom}" "$ROUX_NEW_GROUPS" \
		version "Version" "$(ROUX_NEW_VALUE version)" '' style "Build system" "${ROUX_NEW_STYLE:-cmake}" "$ROUX_NEW_STYLES" \
		url "Archive URL" "$(ROUX_NEW_VALUE url)" '' file "Archive filename (optional)" "$(ROUX_NEW_VALUE file)" '' \
		commit "Commit of the release (optional)" "$(ROUX_NEW_VALUE commit)" '' \
		sha256 "Archive SHA256" "$(ROUX_NEW_VALUE sha256)" '' depends "Dependencies (space separated)" '' ''
	while :; do
		ROUX_NEW_FIELDS=$(UI_FORM "New package" "$ROUX_NEW_PROMPT" "$@") || return 0
		if ROUX_NEW_RESULT=$(printf '%s\n' "$ROUX_NEW_FIELDS" | python3 -I "$ROUX_ROOT/lib/build/recipe.py" --create "$ROUX_ROOT" 2>&1); then
			python3 "$ROUX_ROOT/lib/build/recipe.py" --cache "$ROUX_RECIPE_CACHE" "$ROUX_ROOT"
			ROUX_NEW_NAME=$(basename "$ROUX_NEW_RESULT" .roux)
			! UI_CONFIRM "$ROUX_NEW_NAME added" "Its recipe is $ROUX_NEW_RESULT\n\nBuild it now?" || ROUX_MENU_RUN "Building $ROUX_NEW_NAME" build "$ROUX_NEW_NAME"
			return 0
		fi
		ROUX_NEW_PROMPT=$ROUX_NEW_RESULT
		# UI_FORM returns fields in display order. Keep every value for corrections.
		while IFS= read -r ROUX_NEW_LINE; do
			set -- "$@" "$1" "$2" "${ROUX_NEW_LINE#*=}" "$4"
			shift 4
		done <<ROUX_FORM_VALUES
$ROUX_NEW_FIELDS
ROUX_FORM_VALUES
	done
}

ROUX_NEW_DEVICE() {
	ROUX_ND_NAME=$(UI_INPUT "New device" "A short name for it, such as my-handheld" "") || return 0
	[ -n "$ROUX_ND_NAME" ] || return 0
	ROUX_ND_ROWS=
	for ROUX_ND_FILE in "$ROUX_ROOT"/device/platform/*/platform.conf; do
		ROUX_ND_ONE=$(basename "$(dirname "$ROUX_ND_FILE")")
		ROUX_ND_ROWS="$ROUX_ND_ROWS$(printf '%s\t%s' "$ROUX_ND_ONE" "$(ROUX_PLATFORM_DEVICES "$ROUX_ND_ONE")")
"
	done
	ROUX_ND_PLATFORM=$(ROUX_MENU_PICK_ROWS "$ROUX_ND_ROWS" "New device" "Which chip does it have? Pick the platform whose devices use the same one.") || return 0
	ROUX_MENU_SHOW "$ROUX_ND_NAME" "$ROUX_ROOT/roux" device add "$ROUX_ND_NAME" "$ROUX_ND_PLATFORM"
}
