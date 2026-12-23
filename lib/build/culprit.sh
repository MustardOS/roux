#!/bin/sh

ROUX_BISECT_USAGE="Usage: ./roux bisect PACKAGE GOOD [BAD], then ./roux bisect good | bad | skip | stop"

ROUX_BISECT() {
	case "$#:${1:-}" in
		1:good | 1:bad | 1:skip | 1:stop | 2:* | 3:*) ;;
		*) ROUX_DIE "$ROUX_BISECT_USAGE" ;;
	esac
	ROUX_BI_CODE=0
	python3 -I "$ROUX_ROOT/lib/build/culprit.py" "$ROUX_RECIPE_CACHE" "$ROUX_SOURCES" "$@" || ROUX_BI_CODE=$?
	python3 "$ROUX_ROOT/lib/build/recipe.py" --cache "$ROUX_RECIPE_CACHE" "$ROUX_ROOT"
	case "$ROUX_BI_CODE" in
		0) [ "$1" != stop ] || return 0 ;;
		10) return 0 ;;
		*) return 1 ;;
	esac
	ROUX_BI_NAME=$(python3 -I "$ROUX_ROOT/lib/build/culprit.py" "$ROUX_RECIPE_CACHE" "$ROUX_SOURCES" name)
	if ! (ROUX_BUILD_MANY "$ROUX_BI_NAME"); then
		printf '\nThis commit does not build. Run ./roux bisect skip to try another, or bad if that is the fault.\n'
		return 1
	fi
	printf '\nBuilt. Try it, such as with ./roux push %s, then run one of:\n  ./roux bisect good   it works\n  ./roux bisect bad    it has the fault\n  ./roux bisect skip   it cannot be tested\n  ./roux bisect stop   put the recipe back\n' "$ROUX_BI_NAME"
}
