#!/bin/sh

ROUX_SET_PACKAGES() {
	{
		ROUX_SET_EXPAND "$1"
		[ -z "$ROUX_PLATFORM" ] || ROUX_SET_SECTION "$1" "[packages@$ROUX_PLATFORM]" | sed 's/^/@/'
	} | awk '
		/^@-/ { gone[substr($0, 3)] = 1; next }
		/^@/ { name = substr($0, 2); order[++n] = name; kept[name] = 1; next }
		/^-/ { drop[substr($0, 2)] = 1; next }
		{ order[++n] = $0 }
		END { for (i = 1; i <= n; i++) if (!gone[order[i]] && (kept[order[i]] || !drop[order[i]]) && !seen[order[i]]++) print order[i] }'
}

ROUX_SET_SECTION() (
	ROUX_SET_FILE=$ROUX_ROOT/packages/sets/$1.list
	[ -r "$ROUX_SET_FILE" ] || ROUX_SET_FILE=$ROUX_ROOT/packages/cookbooks/$1.list
	[ -r "$ROUX_SET_FILE" ] || exit 0
	sed -e 's/#.*//' -e 's/[[:space:]]//g' "$ROUX_SET_FILE" | awk -v want="$2" '/^\[/ { on = $0 == want; next } on && $0 != ""'
)

ROUX_SET_EXPAND() {
	ROUX_SET_FILE=$ROUX_ROOT/packages/sets/$1.list
	[ -r "$ROUX_SET_FILE" ] || ROUX_SET_FILE=$ROUX_ROOT/packages/cookbooks/$1.list
	[ -r "$ROUX_SET_FILE" ] || ROUX_DIE "No package set named $1 in sets or cookbooks"
	awk '/^\[/ { section = $0; next } section == "" || section == "[packages]"' "$ROUX_SET_FILE" |
		sed -e 's/#.*//' -e 's/[[:space:]]//g' | grep -v '^$' | while read -r ROUX_SET_ITEM; do
		case "$ROUX_SET_ITEM" in
			@*) ROUX_SET_EXPAND "${ROUX_SET_ITEM#@}" ;;
			*) printf '%s\n' "$ROUX_SET_ITEM" ;;
		esac
	done
}

ROUX_PRUNE_RUNTIME() {
	ROUX_PR_ROOT=$1
	rm -rf "$ROUX_PR_ROOT/usr/include" "$ROUX_PR_ROOT/usr/share/man" "$ROUX_PR_ROOT/usr/share/info" \
		"$ROUX_PR_ROOT/usr/share/doc" "$ROUX_PR_ROOT/usr/share/gtk-doc" "$ROUX_PR_ROOT/usr/share/aclocal" \
		"$ROUX_PR_ROOT/usr/share/bash-completion" "$ROUX_PR_ROOT/usr/share/zsh" "$ROUX_PR_ROOT/usr/share/gettext" \
		"$ROUX_PR_ROOT/usr/lib/pkgconfig" "$ROUX_PR_ROOT/usr/share/pkgconfig" "$ROUX_PR_ROOT/usr/lib/cmake" \
		"$ROUX_PR_ROOT/usr/libexec/installed-tests" "$ROUX_PR_ROOT/usr/share/installed-tests" \
		"$ROUX_PR_ROOT/usr/man" "$ROUX_PR_ROOT/usr/share/i18n" "$ROUX_PR_ROOT/usr/bin/localedef" \
		"$ROUX_PR_ROOT/usr/lib/udev/hwdb.d" "$ROUX_PR_ROOT/usr/share/boost_predef" \
		"$ROUX_PR_ROOT/usr/lib/glib-2.0/include" "$ROUX_PR_ROOT/usr/lib/dbus-1.0/include" \
		"$ROUX_PR_ROOT/usr/lib/bash/loadables.h" "$ROUX_PR_ROOT/usr/lib/bash/Makefile.inc" \
		"$ROUX_PR_ROOT"/usr/lib/icu/*/*.inc "$ROUX_PR_ROOT"/usr/lib/python3.*/config-3.* "$ROUX_PR_ROOT/usr/bin/bashbug"
	find "$ROUX_PR_ROOT" -path "$ROUX_PR_ROOT/usr/bin/*-config" ! -name pw-config -delete
	find "$ROUX_PR_ROOT" \( -name '*.a' -o -name '*.la' -o -name '*.o' \) -type f -delete
	find "$ROUX_PR_ROOT" -depth -type d -empty -delete
}

ROUX_STRIP_RUNTIME() {
	python3 -I "$ROUX_ROOT/lib/build/elf.py" "$1" |
		xargs -0 -r -n 16 -P "$ROUX_JOBS" sh -c '
			for ROUX_SR_FILE do [ -w "$ROUX_SR_FILE" ] || chmod u+w "$ROUX_SR_FILE"; done
			exec "$0" --strip-unneeded "$@"
		' "$ROUX_TOOLCHAIN/bin/$ROUX_TARGET-strip" 2>/dev/null || :
}

ROUX_NEUTRAL_RUNTIME() {
	python3 -I "$ROUX_ROOT/lib/build/neutral.py" "$1" "$ROUX_ROOT" "$ROUX_WORKSPACE" "$ROUX_OUT_ROOT" \
		"${ROUX_REPO_ROOT:-}" "${ROUX_REPO_ROOT:-}/frontend" "${ROUX_REPO_ROOT:-}/internal"
}

ROUX_CHECK_ROOT() {
	[ -f "$1/etc/shadow" ] || return 0
	ROUX_CR_HASH=$(sed -n 's/^root:\([^:]*\):.*/\1/p' "$1/etc/shadow")
	ROUX_CR_SALT=$(printf '%s' "$ROUX_CR_HASH" | cut -d '$' -f 3)
	[ "$(openssl passwd -5 -salt "$ROUX_CR_SALT" root)" = "$ROUX_CR_HASH" ] ||
		ROUX_DIE "root's password in $1 is not root, which every MustardOS rootfs needs"
}

# Bump when ROUX_PRUNE_RUNTIME, ROUX_STRIP_RUNTIME or ROUX_NEUTRAL_RUNTIME change what they leave behind.
ROUX_RUNTIME_FORMAT=4

ROUX_COPY_RUNTIME() {
	if [ "${NO_STRIP:-0}" = 1 ]; then
		cp -a --reflink=auto --remove-destination "$PKG/." "$1/"
		return
	fi
	# Strip a private copy once per build, so overlays always land in set order and
	# neither the install tree nor its sysroot hardlinks are changed.
	ROUX_CR_CACHE=$ROUX_KIND_OUT/runtime/$NAME
	ROUX_CR_KEY="$ROUX_RUNTIME_FORMAT $(cat "$STAMP" 2>/dev/null) $(date -r "$STAMP" +%s%N 2>/dev/null)"
	mkdir -p "${ROUX_CR_CACHE%/*}"
	(
		flock 7
		[ "$(cat "$ROUX_CR_CACHE.key" 2>/dev/null)" != "$ROUX_CR_KEY" ] || exit 0
		rm -rf "$ROUX_CR_CACHE" "$ROUX_CR_CACHE.key" "$2/pkg" || exit 1
		cp -a --reflink=auto "$PKG" "$2/pkg" || exit 1
		ROUX_PRUNE_RUNTIME "$2/pkg" || exit 1
		if [ -d "$2/pkg" ]; then
			ROUX_STRIP_RUNTIME "$2/pkg"
			ROUX_NEUTRAL_RUNTIME "$2/pkg" || exit 1
		else
			mkdir "$2/pkg" || exit 1
		fi
		mv "$2/pkg" "$ROUX_CR_CACHE" || exit 1
		printf '%s\n' "$ROUX_CR_KEY" >"$ROUX_CR_CACHE.key"
	) 7>"$ROUX_CR_CACHE.lock" || ROUX_DIE "Could not prepare the runtime files of $NAME"
	cp -a --reflink=auto --remove-destination "$ROUX_CR_CACHE/." "$1/"
}

ROUX_ROOTFS_COPY() (
	ROUX_PACKAGE_VERSIONS=$2.packages.tsv
	: >"$ROUX_PACKAGE_VERSIONS"
	ROUX_COPY_PACKAGES "$2" $(ROUX_SET_PACKAGES "$1")
)

ROUX_COPY_PACKAGES() (
	ROUX_RC_DEST=$1
	shift
	ROUX_RC_STAGE=$(mktemp -d "$ROUX_RC_DEST.stage.XXXXXX")
	trap 'rm -rf "$ROUX_RC_STAGE"' EXIT
	for ROUX_RC_PKG in "$@"; do
		(
			ROUX_LOAD_RECIPE "$ROUX_RC_PKG"
			[ "${BUILD_ONLY:-0}" = 0 ] || exit 0
			[ -d "$PKG" ] || exit 0
			ROUX_COPY_RUNTIME "$ROUX_RC_DEST" "$ROUX_RC_STAGE"
			if [ -n "${ROUX_PACKAGE_VERSIONS:-}" ]; then
				printf '%s\t%s\n' "$NAME" "$VERSION" >>"$ROUX_PACKAGE_VERSIONS"
			fi
		)
	done
)

ROUX_LICENCES() {
	ROUX_LI_ROOT=$1
	shift
	python3 -I "$ROUX_ROOT/lib/build/licences.py" "$ROUX_LI_ROOT" "$ROUX_OUT_ROOT/licences" "$ROUX_SOURCES" "$ROUX_RECIPE_CACHE" \
		"${ROUX_REPO_ROOT:-}" "$ROUX_ROOT/packages/licences.list" "$@" || ROUX_DIE "Could not collect the licences"
}

ROUX_CHECK_SET() {
	# shellcheck disable=SC2046
	ROUX_CS_MISSING=$(ROUX_FRESH check-set $(ROUX_SET_PACKAGES "$1")) || ROUX_DIE "Could not check set $1"
	[ -z "$ROUX_CS_MISSING" ] || ROUX_DIE "Set $1 leaves out packages its members need at run time: $(printf '%s' "$ROUX_CS_MISSING" | tr '\n' ' ')"
}

ROUX_ROOTFS() {
	ROUX_RF_SET=$1
	ROUX_RF_ROOT=$(ROUX_ROOTFS_DIR "$ROUX_RF_SET")

	ROUX_COOKBOOK check "$ROUX_RF_SET" || ROUX_DIE "Fix packages/cookbooks/$ROUX_RF_SET.list first"
	ROUX_CHECK_SET "$ROUX_RF_SET"
	if ROUX_SET_PACKAGES "$ROUX_RF_SET" | grep -q '^libretro-'; then
		python3 -I "$ROUX_ROOT/lib/build/check-cores.py" "$ROUX_ROOT" "${ROUX_REPO_ROOT:-}" || ROUX_DIE "Fix the libretro cores above first"
	fi
	# shellcheck disable=SC2046
	ROUX_BUILD_MANY $(ROUX_SET_PACKAGES "$ROUX_RF_SET")

	ROUX_LOG "Assembling $ROUX_RF_SET"
	rm -rf "$ROUX_RF_ROOT"
	mkdir -p "$ROUX_RF_ROOT"

	ROUX_ROOTFS_COPY "$ROUX_RF_SET" "$ROUX_RF_ROOT"
	ROUX_COOKBOOK apply "$ROUX_RF_SET" "$ROUX_RF_ROOT" || ROUX_DIE "The $ROUX_RF_SET cookbook did not apply"
	python3 -I "$ROUX_ROOT/lib/build/catalogue.py" "$ROUX_RF_ROOT" "$ROUX_ROOT/packages/files" || ROUX_DIE "The core catalogue for $ROUX_RF_SET did not build"
	ROUX_LICENCES "$ROUX_RF_ROOT" $(ROUX_SET_PACKAGES "$ROUX_RF_SET")
	if [ -f "$ROUX_RF_ROOT/etc/inittab" ]; then
		for ROUX_RF_DIR in dev proc sys run; do mkdir -p "$ROUX_RF_ROOT/$ROUX_RF_DIR"; done
		install -d -m 1777 "$ROUX_RF_ROOT/tmp"
		install -d -m 0700 "$ROUX_RF_ROOT/root"
	fi
	ROUX_CHECK_ROOT "$ROUX_RF_ROOT"
	ROUX_LOG "Assembled $ROUX_RF_ROOT ($(du -sh "$ROUX_RF_ROOT" | cut -f 1))"
}

ROUX_BOARD_ROOTFS() {
	[ -n "$ROUX_BOARD" ] || ROUX_DIE "board-rootfs needs -b BOARD"
	ROUX_BR_SET=$1
	ROUX_BR_ROOT=$ROUX_BOARD_OUT/rootfs/$ROUX_BR_SET
	# shellcheck disable=SC2046
	ROUX_BR_PACKAGES=$(ROUX_FRESH board $(ROUX_SET_PACKAGES "$ROUX_BR_SET")) || ROUX_DIE "Could not check the $ROUX_BOARD packages"
	rm -rf "$ROUX_BR_ROOT"
	[ -n "$ROUX_BR_PACKAGES" ] || return 0
	# shellcheck disable=SC2086
	ROUX_BUILD_MANY $ROUX_BR_PACKAGES
	ROUX_LOG "Assembling the $ROUX_BOARD overlay for $ROUX_BR_SET: $(printf '%s' "$ROUX_BR_PACKAGES" | tr '\n' ' ')"
	mkdir -p "$ROUX_BR_ROOT"
	# shellcheck disable=SC2086
	ROUX_COPY_PACKAGES "$ROUX_BR_ROOT" $ROUX_BR_PACKAGES
	ROUX_COOKBOOK prune "$ROUX_BR_SET" "$ROUX_BR_ROOT" || ROUX_DIE "The $ROUX_BR_SET cookbook did not prune the $ROUX_BOARD overlay"
}

ROUX_ROOTFS_DIR() {
	if [ -n "$ROUX_PLATFORM" ]; then
		printf '%s/rootfs/%s' "$ROUX_PLATFORM_OUT" "$1"
	else
		printf '%s/rootfs/%s' "$ROUX_OUT" "$1"
	fi
}

ROUX_OVERLAY() {
	ROUX_OV_SET=$1
	ROUX_OV_TAR=$ROUX_OUT/$ROUX_OV_SET-${ROUX_PLATFORM:-$ROUX_ARCH}.tar.gz
	tar -C "$(ROUX_ROOTFS_DIR "$ROUX_OV_SET")" --owner=0 --group=0 -czf "$ROUX_OV_TAR" .
	ROUX_OK "Packed $ROUX_OV_TAR"
}

# Walk runtime dependencies in installation order. A stock MustardOS image
# already provides the built-in members of its set.
ROUX_PACKAGE_MEMBERS() (
	grep -Fxq -- "$1" "$ROUX_PK_STAGE/visited" && return 0
	printf '%s\n' "$1" >>"$ROUX_PK_STAGE/visited"
	ROUX_LOAD_RECIPE "$1"
	[ "$KIND" = target ] && [ "${BUILD_ONLY:-0}" = 0 ] || return 0
	for ROUX_PK_DEP in $DEPENDS; do
		ROUX_PACKAGE_MEMBERS "$ROUX_PK_DEP"
	done
	if [ "$1" != "$ROUX_PK_NAME" ]; then
		case "$RECIPE" in
			*/recipes/custom/*) ;;
			*) grep -Fxq -- "$1" "$ROUX_PK_STAGE/stock" && return 0 ;;
		esac
	fi
	printf '%s\n' "$1" >>"$ROUX_PK_STAGE/members"
)

ROUX_PACKAGE() (
	ROUX_PK_NAME=$1
	case "$1" in '' | */*) ROUX_DIE "Expected a package name" ;; esac
	ROUX_LOAD_RECIPE "$1"
	[ "$KIND" = target ] && [ "${BUILD_ONLY:-0}" = 0 ] || ROUX_DIE "$1 has no target runtime payload"
	ROUX_BUILD_MANY "$1"
	ROUX_PK_DIR=${ROUX_PLATFORM_OUT:-$ROUX_OUT}/packages
	mkdir -p "$ROUX_PK_DIR"
	ROUX_PK_DIR=$(CDPATH='' cd -- "$ROUX_PK_DIR" && pwd)
	ROUX_PK_STAGE=$(mktemp -d "$ROUX_PK_DIR/.stage.XXXXXX")
	trap 'rm -rf "$ROUX_PK_STAGE"' EXIT
	mkdir "$ROUX_PK_STAGE/root"
	: >"$ROUX_PK_STAGE/visited"
	ROUX_SET_PACKAGES mustardos >"$ROUX_PK_STAGE/stock"
	ROUX_PACKAGE_MEMBERS "$1"
	while IFS= read -r ROUX_PK_MEMBER; do
		ROUX_LOAD_RECIPE "$ROUX_PK_MEMBER"
		ROUX_COPY_RUNTIME "$ROUX_PK_STAGE/root" "$ROUX_PK_STAGE"
	done <"$ROUX_PK_STAGE/members"
	cd "$ROUX_PK_STAGE/root"
	find . -mindepth 1 -maxdepth 1 -print0 >"$ROUX_PK_STAGE/entries"
	[ -s "$ROUX_PK_STAGE/entries" ] || ROUX_DIE "$1 produced an empty runtime package"
	ROUX_PK_FILE="$ROUX_PK_NAME-${ROUX_PLATFORM:-$ROUX_ARCH}.tar.gz"
	tar --owner=0 --group=0 -czf "$ROUX_PK_STAGE/archive" --null -T "$ROUX_PK_STAGE/entries"
	mv -f "$ROUX_PK_STAGE/archive" "$ROUX_PK_DIR/$ROUX_PK_FILE"
	ROUX_OK "Packed $ROUX_PK_DIR/$ROUX_PK_FILE"
)
