#!/bin/sh

ROUX_ICON_TOOL() {
	ROUX_IT_COMMAND=$1
	shift
	python3 -I "$ROUX_ROOT/lib/menu/icons.py" "$ROUX_IT_COMMAND" "$ROUX_ROOT" "$@"
}

# The shapes come from the MustardOS theme, and are kept so the menu can draw them without reading it again.
ROUX_ICON_SHAPES() {
	ROUX_IS_THEME=$ROUX_REPO_ROOT/internal/share/theme/MustardOS/glyph
	ROUX_IS_SAVED=$ROUX_ROOT/.state/icons.json
	[ -d "$ROUX_IS_THEME" ] || { [ -f "$ROUX_IS_SAVED" ]; return; }
	[ -f "$ROUX_IS_SAVED" ] && [ "$ROUX_IS_SAVED" -nt "$ROUX_IS_THEME" ] && [ "$ROUX_IS_SAVED" -nt "$ROUX_ROOT/lib/menu/icons.py" ] ||
		ROUX_ICON_TOOL read "$ROUX_IS_THEME" 2>/dev/null || [ -f "$ROUX_IS_SAVED" ]
}

ROUX_ICONS_COMMAND() {
	case "$#:${1:-}" in
		0:)
			ROUX_ICON_SHAPES || ROUX_DIE "The icons come from the MustardOS theme, so run ./roux setup first"
			ROUX_IC_FILE=$ROUX_WORKSPACE/icons/roux-icons.ttf
			mkdir -p "${ROUX_IC_FILE%/*}"
			ROUX_ICON_TOOL save "$ROUX_IC_FILE" || ROUX_DIE "Could not write the icon font"
			printf 'The icon font is %s\n\nRoux never installs it. If you install it yourself, the menu uses it.\n' "$ROUX_IC_FILE"
			! ROUX_ICON_TOOL installed || printf 'An earlier Roux installed it on this computer. ./roux icons remove takes it away.\n'
			;;
		1:remove)
			ROUX_ICON_TOOL remove || ROUX_DIE "Could not remove the icon font"
			printf 'The icon font is removed from this computer.\n'
			;;
		*) USAGE ;;
	esac
}
