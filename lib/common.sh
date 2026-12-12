#!/bin/sh

ROUX_RECIPE_VARS="OPTIMISE LTO RECIPE NAME VERSION SOURCE FILE SHA256 DEPENDS KIND STYLE OPTS SRCDIR EXTRA HOST_DEPENDS PLATFORM_OPTIONS BOARD_OPTIONS NO_STRIP BUILD_ONLY NO_SYSROOT REPO MAKEFILE MAKE_TARGET OUTPUTS"
ROUX_RECIPE_FUNCS="do_configure do_build do_install do_post_install"

ROUX_LOG() {
	printf '\033[1;33m>>>\033[0m %s\n' "$*"
}

ROUX_OK() {
	printf '\033[1;32m✓\033[0m %s\n' "$*"
}

ROUX_WARN() {
	printf '\033[1;33mWarning:\033[0m %s\n' "$*" >&2
}

ROUX_DIE() {
	printf '\033[1;31mError:\033[0m %s\n' "$*" >&2
	exit 1
}

# Repositories already beside Roux come first, otherwise they go in the workspace
ROUX_REPO_DEFAULT() {
	ROUX_RD_BESIDE=$(dirname "$ROUX_ROOT")
	if sed -e 's/#.*//' "$ROUX_ROOT/config/repos.list" | while read -r ROUX_RD_REPO ROUX_RD_URL; do
		[ -n "$ROUX_RD_REPO" ] && [ -d "$ROUX_RD_BESIDE/$ROUX_RD_REPO/.git" ] && { echo found; break; }
	done | grep -q found; then
		printf '%s\n' "$ROUX_RD_BESIDE"
	else
		printf '%s\n' "$ROUX_WORKSPACE/repos"
	fi
}

ROUX_REPO_FOUND() {
	[ "$(ROUX_REPO_DEFAULT)" != "$ROUX_WORKSPACE/repos" ]
}

ROUX_LOAD_CONFIG() {
	. "$ROUX_ROOT/config/roux.conf"
	[ ! -r "$ROUX_ROOT/config/local.conf" ] || . "$ROUX_ROOT/config/local.conf"
	ROUX_PLATFORM=${ROUX_PLATFORM:-}
	ROUX_BOARD=${ROUX_BOARD:-}
	if [ -n "$ROUX_BOARD" ]; then
		ROUX_BOARD_PLATFORM=$(sed -e 's/#.*//' "$ROUX_ROOT/config/release/image.conf" |
			awk -F '|' -v board="$ROUX_BOARD" 'tolower($2) == board { print tolower($1); exit }')
		[ -n "$ROUX_BOARD_PLATFORM" ] || ROUX_DIE "No board named $ROUX_BOARD in config/release/image.conf"
		[ -z "$ROUX_PLATFORM" ] || [ "$ROUX_PLATFORM" = "$ROUX_BOARD_PLATFORM" ] ||
			ROUX_DIE "$ROUX_BOARD belongs to platform $ROUX_BOARD_PLATFORM, not $ROUX_PLATFORM"
		ROUX_PLATFORM=$ROUX_BOARD_PLATFORM
	fi
	if [ -n "$ROUX_PLATFORM" ]; then
		ROUX_PLATFORM_CONF=$ROUX_ROOT/config/platform/$ROUX_PLATFORM.conf
		[ -r "$ROUX_PLATFORM_CONF" ] || ROUX_DIE "No platform named $ROUX_PLATFORM in config/platform"
		. "$ROUX_PLATFORM_CONF"
		# A platform names its own architecture, unless -a picked one built beside it, such as armhf on aarch64.
		if [ -n "${ROUX_ARCH_GIVEN:-}" ] && [ "$ROUX_ARCH_GIVEN" != "$ROUX_ARCH" ] &&
			[ "$(cat "$ROUX_ROOT/config/arch/$ROUX_ARCH_GIVEN.compat" 2>/dev/null)" = "$ROUX_ARCH" ]; then
			ROUX_ARCH=$ROUX_ARCH_GIVEN
		fi
	fi
	ROUX_ARCH_CONF=$ROUX_ROOT/config/arch/$ROUX_ARCH.conf
	[ -r "$ROUX_ARCH_CONF" ] || ROUX_DIE "No architecture named $ROUX_ARCH in config/arch"
	. "$ROUX_ARCH_CONF"
	# Where target libraries install: /usr/lib, or /usr/lib32 for the 32-bit side kept beside a 64-bit system.
	ROUX_LIBDIR=${ROUX_LIBDIR:-/usr/lib}

	ROUX_SOURCES=${ROUX_SOURCES:-$ROUX_ROOT/sources}
	ROUX_OUT_ROOT=${ROUX_OUT_ROOT:-$ROUX_ROOT/output}
	ROUX_OUT=$ROUX_OUT_ROOT/$ROUX_ARCH
	ROUX_WORKSPACE=$(realpath -m -- "${ROUX_WORKSPACE:-$ROUX_ROOT/workspace}")
	export ROUX_WORKSPACE
	ROUX_REPO_CHOSEN=
	[ -z "$ROUX_REPO_ROOT" ] || ROUX_REPO_CHOSEN=1
	ROUX_REPO_ROOT=$(realpath -m -- "${ROUX_REPO_ROOT:-$(ROUX_REPO_DEFAULT)}")
	export ROUX_REPO_ROOT ROUX_REPO_CHOSEN
	SQLITE_TMPDIR=${SQLITE_TMPDIR:-$ROUX_WORKSPACE}
	export SQLITE_TMPDIR
	ROUX_HOST_OUT=$ROUX_OUT_ROOT/host
	ROUX_HOST=$ROUX_HOST_OUT/usr
	ROUX_TOOLCHAIN=$ROUX_OUT/toolchain
	ROUX_ARCH_SYSROOT=$ROUX_TOOLCHAIN/$ROUX_TARGET/sysroot
	ROUX_SYSROOT=$ROUX_ARCH_SYSROOT
	ROUX_PLATFORM_OUT=
	[ -z "$ROUX_PLATFORM" ] || ROUX_PLATFORM_OUT=$ROUX_OUT/platform/$ROUX_PLATFORM
	ROUX_BOARD_OUT=
	[ -z "$ROUX_BOARD" ] || ROUX_BOARD_OUT=$ROUX_PLATFORM_OUT/board/$ROUX_BOARD
	ROUX_BOARD_NAMES=$(sed -e 's/#.*//' "$ROUX_ROOT/config/release/image.conf" | awk -F '|' 'NF >= 3 && $2 != "" { print tolower($2) }' | tr '\n' ' ')
	export ROUX_BOARD_NAMES
	ROUX_JOBS=${ROUX_JOBS:-$(nproc 2>/dev/null || echo 4)}
	export ROUX_MEMORY_RESERVE_MIB ROUX_MEMORY_PER_JOB_MIB ROUX_LOG_READ_KIB ROUX_LOG_HISTORY_LINES ROUX_LOG_HISTORY_MIB ROUX_MANIFEST_KEEP
	ROUX_JOBS=$(python3 -I "$ROUX_ROOT/lib/memory.py" "$ROUX_JOBS") || ROUX_DIE "Could not determine build capacity"
	if [ -n "${ROUX_WORKER_JOBS:-}" ] && [ "$ROUX_WORKER_JOBS" -lt "$ROUX_JOBS" ]; then
		ROUX_JOBS=$ROUX_WORKER_JOBS
	fi
	[ "$ROUX_PARALLEL" -le "$ROUX_JOBS" ] || ROUX_PARALLEL=$ROUX_JOBS
	[ "$ROUX_IMAGE_PARALLEL" -le "$ROUX_JOBS" ] || ROUX_IMAGE_PARALLEL=$ROUX_JOBS
	ROUX_MAKE_J=-j$ROUX_JOBS
	ROUX_BUILD_TRIPLET=${ROUX_BUILD_TRIPLET:-$(cc -dumpmachine 2>/dev/null || :)}

	export ROUX_RELEASE_VERSION ROUX_RELEASE_CODENAME
	export ROUX_ROOT ROUX_PLATFORM ROUX_PLATFORM_OUT ROUX_BOARD ROUX_BOARD_OUT ROUX_ARCH_SYSROOT ROUX_KERNEL_HEADERS ROUX_ARCH ROUX_SOURCES ROUX_OUT ROUX_HOST ROUX_TOOLCHAIN ROUX_SYSROOT ROUX_JOBS ROUX_TARGET ROUX_BUILD_TRIPLET

	mkdir -p "$ROUX_SOURCES" "$ROUX_HOST/bin" "$ROUX_OUT/log" "$ROUX_OUT/stamp" "$ROUX_HOST_OUT/log" "$ROUX_HOST_OUT/stamp"
	[ -z "$ROUX_PLATFORM_OUT" ] || mkdir -p "$ROUX_PLATFORM_OUT/log" "$ROUX_PLATFORM_OUT/stamp"
	[ -z "$ROUX_BOARD_OUT" ] || mkdir -p "$ROUX_BOARD_OUT/log" "$ROUX_BOARD_OUT/stamp"

	ROUX_RECIPE_CACHE=$ROUX_OUT/.recipes/${ROUX_PLATFORM:-all}${ROUX_BOARD:+@$ROUX_BOARD}
	python3 "$ROUX_ROOT/lib/recipe.py" --cache "$ROUX_RECIPE_CACHE" "$ROUX_ROOT" \
		"$ROUX_ROOT/config/roux.conf" "$ROUX_ROOT/config/local.conf" "$ROUX_ARCH_CONF" ${ROUX_PLATFORM_CONF:+"$ROUX_PLATFORM_CONF"} ||
		ROUX_DIE "A recipe could not be read"
	export ROUX_RECIPE_CACHE
	ROUX_SYSTEM_PYTHON_DIR=$ROUX_WORKSPACE/var/system-python
	if [ ! -x "$ROUX_SYSTEM_PYTHON_DIR/python3" ]; then
		ROUX_SP_FOUND=
		ROUX_SP_IFS=$IFS
		IFS=:
		for ROUX_SP_DIR in $PATH; do
			case "$ROUX_SP_DIR" in "$ROUX_OUT_ROOT"/* | "$ROUX_SYSTEM_PYTHON_DIR") continue ;; esac
			[ -x "$ROUX_SP_DIR/python3" ] && { ROUX_SP_FOUND=$ROUX_SP_DIR/python3; break; }
		done
		IFS=$ROUX_SP_IFS
		[ -n "$ROUX_SP_FOUND" ] || ROUX_DIE "The host needs python3"
		mkdir -p "$ROUX_SYSTEM_PYTHON_DIR"
		ln -sf "$ROUX_SP_FOUND" "$ROUX_SYSTEM_PYTHON_DIR/python3"
	fi
	export ROUX_SYSTEM_PYTHON_DIR
	PATH="$ROUX_HOST/bin:$ROUX_TOOLCHAIN/bin:$PATH"
	export PATH
}

ROUX_RELEASE_LOAD() {
	. "$ROUX_ROOT/config/release/release.conf"
	[ -z "${ROUX_RELEASE_VERSION:-}" ] || MUOS_VERSION=$ROUX_RELEASE_VERSION
	[ -z "${ROUX_RELEASE_CODENAME:-}" ] || MUOS_CODENAME=$ROUX_RELEASE_CODENAME
	case "$MUOS_VERSION" in '' | [!0-9]* | *[!A-Za-z0-9.-]*) ROUX_DIE "The release version $MUOS_VERSION must start with a number and use only letters, numbers, dots or hyphens" ;; esac
	case "$MUOS_CODENAME" in '' | *[!A-Z0-9-]*) ROUX_DIE "The release name $MUOS_CODENAME must use only capital letters, numbers or hyphens" ;; esac
	export MUOS_VERSION MUOS_CODENAME
}

ROUX_SYSTEM_PYTHON() {
	PATH="$ROUX_SYSTEM_PYTHON_DIR:$PATH" "$@"
}

ROUX_ALL_RECIPES() {
	for ROUX_AR_FILE in "$ROUX_RECIPE_CACHE"/*.sh; do
		[ -f "$ROUX_AR_FILE" ] || continue
		ROUX_AR_NAME=${ROUX_AR_FILE##*/}
		printf '%s\n' "${ROUX_AR_NAME%.sh}"
	done
}

ROUX_LOAD_RECIPE() {
	for ROUX_VAR in $ROUX_RECIPE_VARS; do unset "$ROUX_VAR"; done
	for ROUX_FUNC in $ROUX_RECIPE_FUNCS; do unset -f "$ROUX_FUNC" 2>/dev/null || :; done

	ROUX_PARSED_FILE=$ROUX_RECIPE_CACHE/$1.sh
	[ -r "$ROUX_PARSED_FILE" ] || ROUX_DIE "No recipe named $1"
	. "$ROUX_PARSED_FILE"
	FILES=$ROUX_ROOT/files/$1
	ROUX_PATCH_BASE=$ROUX_ROOT/patches/$1
	case "$RECIPE" in
		*/recipes/libretro/*/libretro-*.roux)
			FILES=$ROUX_ROOT/files/libretro/${1#libretro-}
			ROUX_PATCH_BASE=$ROUX_ROOT/patches/libretro/${1#libretro-}
			;;
	esac
	PATCH_DIRS="$ROUX_PATCH_BASE $ROUX_PATCH_BASE/$ROUX_ARCH"
	[ -z "$ROUX_PLATFORM" ] || PATCH_DIRS="$PATCH_DIRS $ROUX_PATCH_BASE/$ROUX_PLATFORM"
	[ -z "$ROUX_BOARD" ] || PATCH_DIRS="$PATCH_DIRS $ROUX_PATCH_BASE/$ROUX_BOARD"

	VERSION=${VERSION:-}
	SOURCE=${SOURCE:-}
	FILE=${FILE:-${SOURCE##*/}}
	SHA256=${SHA256:-}
	DEPENDS=${DEPENDS:-}
	HOST_DEPENDS=${HOST_DEPENDS:-}
	KIND=${KIND:-target}
	STYLE=${STYLE:-autotools}
	OPTS=${OPTS:-}
	SRCDIR=${SRCDIR:-}
	EXTRA=${EXTRA:-}

	PLATFORM_VARIANT=0
	BOARD_VARIANT=0
	ROUX_SYSROOT=$ROUX_ARCH_SYSROOT
	if [ "$KIND" = host ]; then
		ROUX_KIND_OUT=$ROUX_HOST_OUT
	elif [ -n "$ROUX_BOARD" ] && ROUX_IS_BOARD_VARIANT "$1"; then
		PLATFORM_VARIANT=1
		BOARD_VARIANT=1
		ROUX_KIND_OUT=$ROUX_BOARD_OUT
		ROUX_SYSROOT=$ROUX_BOARD_OUT/sysroot/$NAME
	elif [ -n "$ROUX_PLATFORM" ] && ROUX_IS_VARIANT "$1"; then
		PLATFORM_VARIANT=1
		ROUX_KIND_OUT=$ROUX_PLATFORM_OUT
		ROUX_SYSROOT=$ROUX_PLATFORM_OUT/sysroot/$NAME
	else
		ROUX_KIND_OUT=$ROUX_OUT
	fi
	BLD=$ROUX_KIND_OUT/build/$NAME
	SRC=$BLD/src
	if [ -n "${REPO:-}" ]; then
		SRC=$ROUX_REPO_ROOT/$REPO
	fi
	OBJ=$BLD/obj
	PKG=$ROUX_KIND_OUT/pkg/$NAME
	STAMP=$ROUX_KIND_OUT/stamp/$NAME
	LOG=$ROUX_KIND_OUT/log/$NAME.log
}

ROUX_STAMP_OF() {
	(
		ROUX_LOAD_RECIPE "$1"
		printf '%s' "$STAMP"
	)
}

ROUX_PATCHES() {
	for ROUX_PD in $PATCH_DIRS; do
		[ -d "$ROUX_PD" ] || continue
		find "$ROUX_PD/" -maxdepth 1 -type f -name '*.patch' | LC_ALL=C sort
	done
}

ROUX_RECIPE_HASH() {
	{
		[ "$KIND" = host ] || cat "$ROUX_ARCH_CONF"
		[ "$STYLE" != libretro ] || cat "$ROUX_ROOT/config/arch/$ROUX_ARCH.libretro"
		[ "$PLATFORM_VARIANT" -eq 0 ] || cat "$ROUX_PLATFORM_CONF"
		[ "$BOARD_VARIANT" -eq 0 ] || printf 'board %s\n' "$ROUX_BOARD"
		[ "$KIND" = host ] || printf '%s\n' "$ROUX_OPT_FLAGS" "$ROUX_SPEED_FLAGS" "$ROUX_LTO_FLAGS" "$ROUX_LINK_FLAGS"
		# Hash the recipe body, independent of the selected file location.
		tail -n +2 "$ROUX_PARSED_FILE"
		ROUX_PATCHES | while read -r ROUX_HASH_FILE; do
			cat "$ROUX_HASH_FILE"
		done
		[ ! -d "$FILES" ] || find "$FILES" -type f | LC_ALL=C sort | while read -r ROUX_HASH_FILE; do
			ROUX_HASH_REL=${ROUX_HASH_FILE#"$FILES"/}
			ROUX_HASH_TOP=${ROUX_HASH_REL%%/*}
			if [ "$ROUX_HASH_TOP" != "$ROUX_HASH_REL" ] && [ "$ROUX_HASH_TOP" != "${ROUX_PLATFORM:-}" ] &&
				[ -f "$ROUX_ROOT/config/platform/$ROUX_HASH_TOP.conf" ]; then
				continue
			fi
			if [ "$ROUX_HASH_TOP" != "$ROUX_HASH_REL" ] && [ "$ROUX_HASH_TOP" != "${ROUX_BOARD:-}" ]; then
				case " $ROUX_BOARD_NAMES " in *" $ROUX_HASH_TOP "*) continue ;; esac
			fi
			printf '%s\n' "$ROUX_HASH_REL"
			cat "$ROUX_HASH_FILE"
		done
	} | sha256sum | cut -d ' ' -f 1
}

ROUX_IS_BOARD_VARIANT() {
	ROUX_IBV_MEMO=$ROUX_BOARD_OUT/variants
	mkdir -p "$ROUX_BOARD_OUT"
	ROUX_IBV_HIT=$(sed -n "s/^$1 //p" "$ROUX_IBV_MEMO" 2>/dev/null | head -n 1)
	[ -z "$ROUX_IBV_HIT" ] || { [ "$ROUX_IBV_HIT" = 1 ]; return; }

	ROUX_IBV_RESULT=$(
		. "$ROUX_RECIPE_CACHE/$1.sh"
		ROUX_IBV=0
		[ "${BOARD_OPTIONS:-0}" = 1 ] && ROUX_IBV=1
		ROUX_IBV_PATCHES=$ROUX_ROOT/patches/$1
		ROUX_IBV_FILES=$ROUX_ROOT/files/$1
		case "$RECIPE" in
			*/recipes/libretro/*/libretro-*.roux)
				ROUX_IBV_PATCHES=$ROUX_ROOT/patches/libretro/${1#libretro-}
				ROUX_IBV_FILES=$ROUX_ROOT/files/libretro/${1#libretro-}
				;;
		esac
		[ ! -d "$ROUX_IBV_PATCHES/$ROUX_BOARD" ] || ROUX_IBV=1
		[ ! -d "$ROUX_IBV_FILES/$ROUX_BOARD" ] || ROUX_IBV=1
		if [ "$ROUX_IBV" -eq 0 ] && [ "$KIND" != host ]; then
			for ROUX_IBV_DEP in $DEPENDS; do
				if ROUX_IS_BOARD_VARIANT "$ROUX_IBV_DEP"; then
					ROUX_IBV=1
					break
				fi
			done
		fi
		printf '%s' "$ROUX_IBV"
	)
	printf '%s %s\n' "$1" "$ROUX_IBV_RESULT" >>"$ROUX_IBV_MEMO"
	[ "$ROUX_IBV_RESULT" = 1 ]
}

ROUX_IS_VARIANT() {
	ROUX_IV_MEMO=$ROUX_PLATFORM_OUT/variants
	mkdir -p "$ROUX_PLATFORM_OUT"
	ROUX_IV_HIT=$(sed -n "s/^$1 //p" "$ROUX_IV_MEMO" 2>/dev/null | head -n 1)
	[ -z "$ROUX_IV_HIT" ] || { [ "$ROUX_IV_HIT" = 1 ]; return; }

	ROUX_IV_RESULT=$(
		. "$ROUX_RECIPE_CACHE/$1.sh"
		ROUX_IV=0
		[ "${PLATFORM_OPTIONS:-0}" = 1 ] && ROUX_IV=1
		ROUX_IV_PATCHES=$ROUX_ROOT/patches/$1
		case "$RECIPE" in */recipes/libretro/*/libretro-*.roux) ROUX_IV_PATCHES=$ROUX_ROOT/patches/libretro/${1#libretro-} ;; esac
		[ ! -d "$ROUX_IV_PATCHES/$ROUX_PLATFORM" ] || ROUX_IV=1
		if [ "$ROUX_IV" -eq 0 ] && [ "$KIND" != host ]; then
			for ROUX_IV_DEP in $DEPENDS; do
				if ROUX_IS_VARIANT "$ROUX_IV_DEP"; then
					ROUX_IV=1
					break
				fi
			done
		fi
		printf '%s' "$ROUX_IV"
	)
	printf '%s %s\n' "$1" "$ROUX_IV_RESULT" >>"$ROUX_IV_MEMO"
	[ "$ROUX_IV_RESULT" = 1 ]
}

ROUX_FRESH() {
	ROUX_ARCH_CONF=$ROUX_ARCH_CONF ROUX_PLATFORM_CONF=${ROUX_PLATFORM_CONF:-} ROUX_HOST_OUT=$ROUX_HOST_OUT \
		ROUX_OPT_FLAGS=$ROUX_OPT_FLAGS ROUX_SPEED_FLAGS=$ROUX_SPEED_FLAGS ROUX_LTO_FLAGS=$ROUX_LTO_FLAGS \
		ROUX_LINK_FLAGS=$ROUX_LINK_FLAGS ROUX_PARALLEL=$ROUX_PARALLEL python3 -I "$ROUX_ROOT/lib/fresh.py" "$@"
}

ROUX_LIST() {
	python3 -I "$ROUX_ROOT/lib/recipes.py" list "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json"
}

ROUX_COOKBOOK() {
	python3 -I "$ROUX_ROOT/lib/cookbook.py" "$ROUX_RECIPE_CACHE" "$@"
}

ROUX_INFO() {
	ROUX_HOST_PLACES python3 -I "$ROUX_ROOT/lib/info.py" "$ROUX_OUT_ROOT" "$ROUX_WORKSPACE" "${ROUX_REPO_ROOT:-}" "$@"
}

ROUX_HOST_PLACES() {
	ROUX_CCACHE=$ROUX_CCACHE ROUX_OUT_ROOT=$ROUX_OUT_ROOT ROUX_SOURCES=$ROUX_SOURCES ROUX_WORKSPACE=$ROUX_WORKSPACE "$@"
}

ROUX_HOST_CHECK() {
	ROUX_HOST_PLACES python3 -I "$ROUX_ROOT/lib/host.py" "$1"
}

ROUX_UPDATES_REPORT() {
	python3 -I "$ROUX_ROOT/lib/recipes.py" report "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json"
}

ROUX_SYNC() {
	python3 -I "$ROUX_ROOT/lib/recipes.py" sync "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" "$@" "$ROUX_SOURCES"
}

ROUX_BUMP() {
	python3 -I "$ROUX_ROOT/lib/recipes.py" bump "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" "$1" "$ROUX_SOURCES"
}

ROUX_UPDATES() {
	python3 -I "$ROUX_ROOT/lib/recipes.py" check "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" "$@"
}

ROUX_TARGET_ENV() {
	ROUX_CROSS=$ROUX_TOOLCHAIN/bin/$ROUX_TARGET-
	ROUX_LAUNCHER=
	if [ "$ROUX_CCACHE" != 0 ] && command -v ccache >/dev/null 2>&1; then
		ROUX_LAUNCHER=ccache
		CCACHE_DIR=$ROUX_OUT_ROOT/ccache
		CCACHE_BASEDIR=$ROUX_OUT
		CCACHE_MAXSIZE=$ROUX_CCACHE_SIZE
		export CCACHE_DIR CCACHE_BASEDIR CCACHE_MAXSIZE
	elif [ "$ROUX_CCACHE" = 1 ]; then
		ROUX_DIE "ROUX_CCACHE=1 but ccache is not installed"
	fi
	CC="${ROUX_LAUNCHER:+$ROUX_LAUNCHER }${ROUX_CROSS}gcc --sysroot=$ROUX_SYSROOT"
	CXX="${ROUX_LAUNCHER:+$ROUX_LAUNCHER }${ROUX_CROSS}g++ --sysroot=$ROUX_SYSROOT"
	CPP="${ROUX_CROSS}gcc --sysroot=$ROUX_SYSROOT -E"
	AR=${ROUX_CROSS}gcc-ar
	AS=${ROUX_CROSS}as
	LD=${ROUX_CROSS}ld
	NM=${ROUX_CROSS}gcc-nm
	RANLIB=${ROUX_CROSS}gcc-ranlib
	STRIP=${ROUX_CROSS}strip
	OBJCOPY=${ROUX_CROSS}objcopy
	OBJDUMP=${ROUX_CROSS}objdump
	READELF=${ROUX_CROSS}readelf
	ROUX_BUILD_LTO_FLAGS=$(printf '%s\n' "$ROUX_LTO_FLAGS" | sed "s/-flto=auto/-flto=$ROUX_JOBS/g")
	ROUX_CODE_FLAGS=$ROUX_OPT_FLAGS
	[ "${OPTIMISE:-default}" != speed ] || ROUX_CODE_FLAGS=$ROUX_SPEED_FLAGS
	[ "${LTO:-0}" != 1 ] || ROUX_CODE_FLAGS="$ROUX_CODE_FLAGS $ROUX_BUILD_LTO_FLAGS"
	CFLAGS="$ROUX_CODE_FLAGS $ROUX_CPU_FLAGS"
	CXXFLAGS="$ROUX_CODE_FLAGS $ROUX_CPU_FLAGS"
	CPPFLAGS=
	LDFLAGS="$ROUX_LINK_FLAGS${LTO:+ $ROUX_BUILD_LTO_FLAGS $ROUX_CPU_FLAGS}"
	PKG_CONFIG=pkg-config
	PKG_CONFIG_SYSROOT_DIR=$ROUX_SYSROOT
	PKG_CONFIG_LIBDIR=$ROUX_SYSROOT/usr/lib/pkgconfig:$ROUX_SYSROOT/usr/share/pkgconfig
	if [ "$ROUX_LIBDIR" != /usr/lib ]; then
		PKG_CONFIG_LIBDIR=$ROUX_SYSROOT$ROUX_LIBDIR/pkgconfig:$PKG_CONFIG_LIBDIR
		LDFLAGS="$LDFLAGS -L$ROUX_SYSROOT$ROUX_LIBDIR -Wl,-rpath-link,$ROUX_SYSROOT$ROUX_LIBDIR"
	fi
	unset PKG_CONFIG_PATH
	export CC CXX CPP AR AS LD NM RANLIB STRIP OBJCOPY OBJDUMP READELF CFLAGS CXXFLAGS CPPFLAGS LDFLAGS
	export PKG_CONFIG PKG_CONFIG_SYSROOT_DIR PKG_CONFIG_LIBDIR
	ROUX_CROSS_FILES
}

ROUX_HOST_ENV() {
	unset CC CXX CPP AR AS LD NM RANLIB STRIP OBJCOPY OBJDUMP READELF CFLAGS CXXFLAGS CPPFLAGS
	unset PKG_CONFIG PKG_CONFIG_SYSROOT_DIR PKG_CONFIG_LIBDIR
	PKG_CONFIG_PATH=$ROUX_HOST/lib/pkgconfig:$ROUX_HOST/share/pkgconfig
	CPPFLAGS="-I$ROUX_HOST/include"
	LDFLAGS="-L$ROUX_HOST/lib -Wl,-rpath,$ROUX_HOST/lib"
	export PKG_CONFIG_PATH CPPFLAGS LDFLAGS
}

ROUX_CROSS_FILES() {
	mkdir -p "$BLD"
	ROUX_MESON_CROSS=$BLD/cross.meson
	ROUX_CMAKE_CROSS=$BLD/cross.cmake

	cat >"$ROUX_MESON_CROSS" <<CROSS_MESON
[binaries]
c = [$(ROUX_MESON_LIST $ROUX_LAUNCHER "${ROUX_CROSS}gcc")]
cpp = [$(ROUX_MESON_LIST $ROUX_LAUNCHER "${ROUX_CROSS}g++")]
ar = '${ROUX_CROSS}gcc-ar'
strip = '${ROUX_CROSS}strip'
nm = '${ROUX_CROSS}gcc-nm'
objcopy = '${ROUX_CROSS}objcopy'
pkg-config = 'pkg-config'
$(ROUX_NATIVE_TOOLS)

[built-in options]
c_args = [$(ROUX_MESON_LIST $CFLAGS "--sysroot=$ROUX_SYSROOT")]
cpp_args = [$(ROUX_MESON_LIST $CXXFLAGS "--sysroot=$ROUX_SYSROOT")]
c_link_args = [$(ROUX_MESON_LIST $LDFLAGS "--sysroot=$ROUX_SYSROOT")]
cpp_link_args = [$(ROUX_MESON_LIST $LDFLAGS "--sysroot=$ROUX_SYSROOT")]

[properties]
sys_root = '$ROUX_SYSROOT'
pkg_config_libdir = '$PKG_CONFIG_LIBDIR'
needs_exe_wrapper = true

[host_machine]
system = 'linux'
cpu_family = '$ROUX_MESON_CPU_FAMILY'
cpu = '$ROUX_MESON_CPU'
endian = 'little'
CROSS_MESON

	cat >"$ROUX_CMAKE_CROSS" <<CROSS_CMAKE
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR $ROUX_MESON_CPU_FAMILY)
set(CMAKE_C_COMPILER ${ROUX_CROSS}gcc)
set(CMAKE_C_COMPILER_LAUNCHER ${ROUX_LAUNCHER})
set(CMAKE_CXX_COMPILER_LAUNCHER ${ROUX_LAUNCHER})
set(CMAKE_CXX_COMPILER ${ROUX_CROSS}g++)
set(CMAKE_SYSROOT $ROUX_SYSROOT)
set(CMAKE_FIND_ROOT_PATH $ROUX_SYSROOT)
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
set(CMAKE_C_FLAGS_INIT "$CFLAGS")
set(CMAKE_CXX_FLAGS_INIT "$CXXFLAGS")
set(CMAKE_EXE_LINKER_FLAGS_INIT "$LDFLAGS")
set(CMAKE_SHARED_LINKER_FLAGS_INIT "$LDFLAGS")
CROSS_CMAKE
}

ROUX_NATIVE_TOOLS() {
	for ROUX_NATIVE_TOOL in glib-compile-resources glib-compile-schemas glib-mkenums glib-genmarshal gdbus-codegen; do
		[ ! -x "$ROUX_HOST/bin/$ROUX_NATIVE_TOOL" ] || printf "%s = '%s'\n" "$ROUX_NATIVE_TOOL" "$ROUX_HOST/bin/$ROUX_NATIVE_TOOL"
	done
}

ROUX_MESON_LIST() {
	ROUX_MESON_FIRST=1
	for ROUX_MESON_ITEM in "$@"; do
		[ "$ROUX_MESON_FIRST" -eq 1 ] || printf ', '
		printf "'%s'" "$ROUX_MESON_ITEM"
		ROUX_MESON_FIRST=0
	done
}
