#!/bin/sh

ROUX_STAMP_CURRENT() {
	[ -z "${REPO:-}" ] || return 1
	[ -r "$STAMP" ] || return 1
	[ "$(cat "$STAMP")" = "$(ROUX_RECIPE_HASH)" ] || ROUX_FRESH moved "$NAME" 2>/dev/null || return 1
	for ROUX_SC_DEP in $DEPENDS $HOST_DEPENDS $EXTRA; do
		ROUX_SC_DEP=${ROUX_SC_DEP%%@*}
		[ ! "$(ROUX_STAMP_OF "$ROUX_SC_DEP")" -nt "$STAMP" ] || return 1
	done
	return 0
}

ROUX_PREPARE_SOURCE() {
	if [ -n "${REPO:-}" ]; then
		[ -d "$SRC" ] || ROUX_DIE "$NAME needs the $REPO repository at $SRC, so run ./roux repos"
		[ -z "$(ROUX_PATCHES)" ] || ROUX_DIE "$NAME builds from the $REPO repository, which Roux never patches"
		mkdir -p "$BLD"
		rm -rf "$OBJ"
		return 0
	fi
	[ ! -d "$BLD" ] || chmod -R u+w "$BLD"
	rm -rf "$BLD"
	mkdir -p "$BLD"
	[ -z "$FILE" ] || ROUX_EXTRACT "$ROUX_SOURCES/$FILE" "$SRC"
	mkdir -p "$SRC"

	for ROUX_PS_EXTRA in $EXTRA; do
		ROUX_PS_DEST=$SRC/${ROUX_PS_EXTRA#*@}
		ROUX_PS_EXTRA=${ROUX_PS_EXTRA%%@*}
		mkdir -p "$(dirname "$ROUX_PS_DEST")"
		(
			ROUX_LOAD_RECIPE "$ROUX_PS_EXTRA"
			ROUX_FETCH
			ROUX_EXTRACT "$ROUX_SOURCES/$FILE" "$ROUX_PS_DEST"
		)
	done

	ROUX_PATCHES | while read -r ROUX_PS_PATCH; do
		printf 'Applying %s\n' "${ROUX_PS_PATCH#"$ROUX_ROOT"/}"
		if [ "$STYLE" = libretro ]; then
			patch --binary -d "$SRC" -p1 --no-backup-if-mismatch <"$ROUX_PS_PATCH" || exit 1
		else
			patch -d "$SRC" -p1 --no-backup-if-mismatch <"$ROUX_PS_PATCH" || exit 1
		fi
	done
}

ROUX_FINISH_TARGET() {
	[ -d "$PKG" ] || return 0
	ROUX_FT_SYSTEMD=$(find "$PKG" \( -name 'libsystemd*' -o -name 'libelogind*' -o -name 'systemctl' -o -name 'systemd' -type f \) -print | head -n 1)
	[ -z "$ROUX_FT_SYSTEMD" ] || ROUX_DIE "$NAME installed systemd ($ROUX_FT_SYSTEMD), which is never part of MustardOS"
	rm -rf "$PKG/usr/lib/systemd" "$PKG/lib/systemd"
	find "$PKG" -name '*.la' -type f -delete
	if [ "${NO_SYSROOT:-0}" = 1 ]; then
		: >"$STAMP.files"
		return 0
	fi
	mkdir -p "$ROUX_SYSROOT"
	cp -a --remove-destination "$PKG/." "$ROUX_SYSROOT/"
	(cd "$PKG" && find . ! -type d | LC_ALL=C sort) >"$STAMP.files"
}

ROUX_PLATFORM_DEPS() (
	for ROUX_PSR_DEP in "$@"; do
		if [ -n "$ROUX_BOARD" ] && ROUX_IS_BOARD_VARIANT "$ROUX_PSR_DEP"; then
			ROUX_PSR_FROM=$ROUX_BOARD_OUT
		elif ROUX_IS_VARIANT "$ROUX_PSR_DEP"; then
			ROUX_PSR_FROM=$ROUX_PLATFORM_OUT
		else
			continue
		fi
		ROUX_LOAD_RECIPE "$ROUX_PSR_DEP"
		ROUX_PLATFORM_DEPS $DEPENDS
		[ "${NO_SYSROOT:-0}" = 1 ] || printf '%s %s\n' "$ROUX_PSR_FROM" "$ROUX_PSR_DEP"
	done
)

ROUX_PLATFORM_SYSROOT() {
	rm -rf "$ROUX_SYSROOT"
	mkdir -p "$ROUX_SYSROOT"
	cp -al "$ROUX_ARCH_SYSROOT/." "$ROUX_SYSROOT/"
	# Only declared dependencies have finished installing when builds run in parallel.
	ROUX_PSR_PACKAGES=$(ROUX_PLATFORM_DEPS $DEPENDS)
	printf '%s\n' "$ROUX_PSR_PACKAGES" | awk 'NF == 2 && !seen[$0]++' | while read -r ROUX_PSR_FROM ROUX_PSR_NAME; do
		[ -s "$ROUX_PSR_FROM/stamp/$ROUX_PSR_NAME.files" ] || continue
		cp -a --remove-destination "$ROUX_PSR_FROM/pkg/$ROUX_PSR_NAME/." "$ROUX_SYSROOT/"
	done
}

ROUX_BUILD_PHASE() {
	# Keep phase boundaries in the package log and announce them to the enclosing build.
	printf '>>> Phase: %s | %s\n' "$NAME" "$1"
	printf '>>> Phase: %s | %s\n' "$NAME" "$1" >&3
	ROUX_EVENT ">>> Phase: $NAME | $1"
}

ROUX_RUN_PHASES() {
	ROUX_BUILD_PHASE "Preparing sources and build environment"
	ROUX_JOBS=$(python3 -I "$ROUX_ROOT/lib/build/memory.py" "$ROUX_JOBS" build) || return 1
	ROUX_SHARE_JOBS
	if [ -n "$ROUX_JOB_POOL" ]; then
		printf 'Compile jobs: shared with the other packages\n'
	else
		printf 'Compile job limit: %s\n' "$ROUX_JOBS"
	fi
	[ "$PLATFORM_VARIANT" -eq 0 ] || ROUX_PLATFORM_SYSROOT
	ROUX_PREPARE_SOURCE
	rm -rf "$PKG"

	case "$KIND" in
		target) ROUX_TARGET_ENV ;;
		*) ROUX_HOST_ENV ;;
	esac
	[ "$STYLE" != libretro ] || ROUX_LIBRETRO_ENV

	ROUX_BUILD_PHASE "Configuring"
	if command -v do_configure >/dev/null 2>&1; then do_configure; else default_configure; fi
	ROUX_BUILD_PHASE "Compiling"
	if command -v do_build >/dev/null 2>&1; then do_build; else default_build; fi
	ROUX_BUILD_PHASE "Installing"
	if command -v do_install >/dev/null 2>&1; then do_install; else default_install; fi
	if command -v do_post_install >/dev/null 2>&1; then
		ROUX_BUILD_PHASE "Running post-install steps"
		do_post_install
	fi

	if [ "$KIND" = target ]; then
		ROUX_BUILD_PHASE "Finalising package"
		ROUX_FINISH_TARGET
	fi
}

ROUX_BUILD() {
	[ ! -e "$ROUX_SESSION/$1" ] || return 0
	ROUX_LOAD_RECIPE "$1"

	case " ${ROUX_CHAIN:-} " in
		*" $NAME "*) ROUX_DIE "Dependency loop through $NAME: ${ROUX_CHAIN:-}" ;;
	esac

	for ROUX_B_DEP in $HOST_DEPENDS $DEPENDS; do
		(
			ROUX_CHAIN="${ROUX_CHAIN:-} $1"
			ROUX_BUILD "$ROUX_B_DEP"
		)
	done

	ROUX_LOAD_RECIPE "$1"
	if ROUX_STAMP_CURRENT; then
		: >"$ROUX_SESSION/$1"
		return 0
	fi
	if [ -z "$ROUX_PLATFORM" ] && grep -q '^per_platform *= *yes' "$RECIPE"; then
		ROUX_DIE "$NAME is built for each platform, so build it with -p PLATFORM, such as ./roux -p PLATFORM build $NAME (./roux devices lists the platforms)"
	fi

	mkdir -p "${STAMP%/*}"
	exec 7>"$STAMP.lock"
	if ! flock -n 7; then
		ROUX_LOG "Waiting for another Roux to finish building $NAME"
		flock 7
	fi
	if ROUX_STAMP_CURRENT; then
		exec 7>&-
		: >"$ROUX_SESSION/$1"
		return 0
	fi

	case "$KIND" in
		meta)
			ROUX_RECIPE_HASH >"$STAMP"
			exec 7>&-
			: >"$ROUX_SESSION/$1"
			return 0
			;;
		source)
			ROUX_FETCH
			ROUX_RECIPE_HASH >"$STAMP"
			exec 7>&-
			: >"$ROUX_SESSION/$1"
			return 0
			;;
	esac

	ROUX_FETCH
	ROUX_LOG "Building $NAME ${VERSION:-} ($([ "$KIND" = host ] && echo host || echo "$ROUX_ARCH")$([ "$PLATFORM_VARIANT" -eq 1 ] && echo ", $ROUX_PLATFORM")$([ "$BOARD_VARIANT" -eq 1 ] && echo ", $ROUX_BOARD"))"
	ROUX_LOG "Package log: $NAME | $LOG"
	ROUX_LOG_FILE=$LOG
	ROUX_STARTED=$(date +%s)

	(exec 7>&-; set -e; ROUX_RUN_PHASES) 3>&1 >"$ROUX_LOG_FILE" 2>&1 &
	ROUX_RC=0
	wait "$!" || ROUX_RC=$?
	if [ "$ROUX_RC" -ne 0 ]; then
		ROUX_HISTORY failed "$(($(date +%s) - ROUX_STARTED))"
		tail -n 40 "$ROUX_LOG_FILE" >&2
		ROUX_DIE "$NAME failed, the full log is $ROUX_LOG_FILE"
	fi

	ROUX_RECIPE_HASH >"$STAMP"
	exec 7>&-
	: >"$ROUX_SESSION/$1"
	ROUX_HISTORY built "$(($(date +%s) - ROUX_STARTED))"
	ROUX_DROP_BUILD
	ROUX_LOG "Built $NAME in $(($(date +%s) - ROUX_STARTED))s"
}

# Kept for repositories, which build again in place, and for trees another recipe builds against.
ROUX_DROP_BUILD() {
	[ "${ROUX_KEEP_BUILDS:-no}" = no ] && [ -z "${REPO:-}" ] || return 0
	! grep -qsF "/build/$NAME\"" "$ROUX_RECIPE_CACHE"/*.sh || return 0
	chmod -R u+w "$BLD" 2>/dev/null || :
	rm -rf "$BLD" || ROUX_WARN "Could not remove the build folder $BLD"
}

ROUX_HISTORY() {
	printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" "$NAME" "${VERSION:-}" "$KIND" \
		"$([ "$KIND" = host ] && echo host || echo "$ROUX_ARCH")" "$([ "$PLATFORM_VARIANT" -eq 1 ] && echo "$ROUX_PLATFORM")" "$2" \
		>>"$ROUX_OUT_ROOT/history.tsv"
}

ROUX_CLEAN() {
	ROUX_LOAD_RECIPE "$1"
	mkdir -p "${STAMP%/*}"
	exec 7>"$STAMP.lock"
	flock 7
	if [ "$KIND" = target ] && [ -r "$STAMP.files" ]; then
		while IFS= read -r ROUX_CL_FILE; do
			rm -f "$ROUX_SYSROOT/${ROUX_CL_FILE#./}"
		done <"$STAMP.files"
	fi
	[ ! -d "$BLD" ] || chmod -R u+w "$BLD"
	rm -rf "$BLD" "$PKG" "$STAMP" "$STAMP.files" "$ROUX_KIND_OUT/runtime/$NAME" "$ROUX_KIND_OUT/runtime/$NAME.key"
	exec 7>&-
}

ROUX_BUILD_MANY() {
	if ROUX_OUTSIDE; then
		ROUX_VM_TELL
		ROUX_VM_RUN "$ROUX_ROOT/roux" build "$@" || exit 1
		return 0
	fi
	ROUX_LOG "Checking requested packages and dependencies"
	ROUX_FRESH mark "$@" || ROUX_DIE "Could not check which packages are current"
	set -- -- "$@"
	python3 "$ROUX_ROOT/lib/build/schedule.py" "$ROUX_RECIPE_CACHE" "${ROUX_PARALLEL:-1}" \
		"$ROUX_ROOT/roux" -a "$ROUX_ARCH" build-one "$@" || ROUX_DIE "Some packages did not build. Finished packages are kept, so the next run carries on from here"
}
