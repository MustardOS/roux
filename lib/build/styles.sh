#!/bin/sh

roux_rust_target() {
	case "$ROUX_ARCH" in
		armhf) printf '%s\n' armv7-unknown-linux-gnueabihf ;;
		*) printf '%s-unknown-linux-gnu\n' "$ROUX_ARCH" ;;
	esac
}

ninja_build() {
	if [ -n "${ROUX_JOB_POOL:-}" ]; then
		MAKEFLAGS="--jobserver-auth=fifo:$ROUX_JOB_POOL" ninja "$@"
	else
		ninja -j"$ROUX_JOBS" "$@"
	fi
}

cmake_build() {
	if [ -n "${ROUX_JOB_POOL:-}" ]; then
		MAKEFLAGS="--jobserver-auth=fifo:$ROUX_JOB_POOL" cmake --build "$@"
	else
		cmake --build "$@" --parallel "$ROUX_JOBS"
	fi
}

ROUX_PREFIX() {
	case "$KIND" in
		host) printf '%s' "$ROUX_HOST" ;;
		toolchain) printf '%s' "$ROUX_TOOLCHAIN" ;;
		*) printf '/usr' ;;
	esac
}

ROUX_DESTDIR() {
	case "$KIND" in
		target) printf '%s' "$PKG" ;;
		*) printf '' ;;
	esac
}

default_configure() {
	eval "set -- $OPTS"
	mkdir -p "$OBJ"
	case "$STYLE" in
		autotools)
			if [ "$KIND" = target ]; then
				(cd "$OBJ" && "$SRC/configure" \
					--build="$ROUX_BUILD_TRIPLET" \
					--host="$ROUX_TARGET" \
					--prefix=/usr \
					--sysconfdir=/etc \
					--localstatedir=/var \
					--libdir="$ROUX_LIBDIR" \
					--disable-static \
					--enable-shared \
					--disable-nls \
					--disable-doc \
					"$@")
			else
				(cd "$OBJ" && "$SRC/configure" --prefix="$(ROUX_PREFIX)" "$@")
			fi
			;;
		meson)
			if [ "$KIND" = target ]; then
				meson setup "$OBJ" "$SRC" \
					--cross-file "$ROUX_MESON_CROSS" \
					--prefix=/usr \
					--sysconfdir=/etc \
					--localstatedir=/var \
					--libdir="${ROUX_LIBDIR#/usr/}" \
					--buildtype=release \
					--wrap-mode=nodownload \
					-Ddefault_library=shared \
					"$@"
			else
				meson setup "$OBJ" "$SRC" --prefix="$(ROUX_PREFIX)" --libdir=lib --sysconfdir="$(ROUX_PREFIX)/etc" --buildtype=release --wrap-mode=nodownload "$@"
			fi
			;;
		cmake)
			if [ "$KIND" = target ]; then
				cmake -S "$SRC" -B "$OBJ" -G Ninja \
					-DCMAKE_TOOLCHAIN_FILE="$ROUX_CMAKE_CROSS" \
					-DCMAKE_INSTALL_PREFIX=/usr \
					-DCMAKE_INSTALL_LIBDIR="${ROUX_LIBDIR#/usr/}" \
					-DCMAKE_BUILD_TYPE=Release \
					-DBUILD_SHARED_LIBS=ON \
					"$@"
			else
				cmake -S "$SRC" -B "$OBJ" -G Ninja -DCMAKE_INSTALL_PREFIX="$(ROUX_PREFIX)" -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_BUILD_TYPE=Release "$@"
			fi
			;;
		libretro) cd "$SRC" || ROUX_DIE "$NAME has no source folder" ;;
		make | custom | none) ;;
		*) ROUX_DIE "$NAME has an unknown style $STYLE" ;;
	esac
}

default_build() {
	case "$STYLE" in
		autotools) make -C "$OBJ" $ROUX_MAKE_J ;;
		meson | cmake) ninja_build -C "$OBJ" ;;
		make) make -C "$SRC" $ROUX_MAKE_J ;;
		libretro) libretro_make ;;
		custom | none) ;;
	esac
}

default_install() {
	ROUX_DEST=$(ROUX_DESTDIR)
	case "$STYLE" in
		autotools) make -C "$OBJ" DESTDIR="$ROUX_DEST" install ;;
		meson | cmake) DESTDIR="$ROUX_DEST" ninja -C "$OBJ" install ;;
		make) make -C "$SRC" DESTDIR="$ROUX_DEST" PREFIX=/usr install ;;
		libretro) libretro_install ;;
		custom | none) ;;
	esac
}

libretro_c_flags() {
	[ -n "${LIBRETRO_C_FLAGS:-}" ] || return 0
	if grep -rqE --include='*.c' --include='*.cpp' --include='*.cc' --include='*.cxx' --include='*.hpp' --include='*.h' --include='*.inl' \
		'(^|[^A-Za-z0-9_])catch[[:space:]]*\(' "$SRC"; then
		printf 'Unwind tables: kept, as the source catches C++ exceptions\n' >&2
	else
		printf 'Unwind tables: left out of C code\n' >&2
		printf ' %s' "$LIBRETRO_C_FLAGS"
	fi
}

libretro_git() {
	git init -q --template= "$BLD" || ROUX_DIE "Could not prepare the version of $NAME"
	case "$VERSION" in
		*[!0-9a-f]*) ;;
		????????????????????????????????????????) printf '%s\n' "$VERSION" >"$BLD/.git/HEAD" ;;
	esac
}

ROUX_LIBRETRO_ENV() {
	unset CPP AS LD NM OBJDUMP READELF CFLAGS CXXFLAGS CPPFLAGS LDFLAGS
	[ -n "${LIBRETRO_MACHINE:-}" ] || ROUX_DIE "$NAME has no libretro settings for $ROUX_ARCH (LIBRETRO_ lines in config/arch/$ROUX_ARCH.conf)"
	LIBRETRO_CROSS=$ROUX_CROSS
	if [ -n "$ROUX_LAUNCHER" ]; then
		LIBRETRO_CROSS=$BLD/ccache/${ROUX_CROSS##*/}
		mkdir -p "$BLD/ccache"
		ln -sf "$(command -v ccache)" "${LIBRETRO_CROSS}gcc"
		ln -sf "$(command -v ccache)" "${LIBRETRO_CROSS}g++"
		CCACHE_PATH=${ROUX_CROSS%/*}
		export CCACHE_PATH
		unset CCACHE_BASEDIR
	fi
	libretro_git
	LIBRETRO_LEVEL=$ROUX_OPT_FLAGS
	[ "${OPTIMISE:-default}" != speed ] || LIBRETRO_LEVEL=$ROUX_SPEED_FLAGS
	CC="${LIBRETRO_CROSS}gcc --sysroot=$ROUX_SYSROOT $LIBRETRO_LEVEL -Wno-error=incompatible-pointer-types -Wno-error=implicit-function-declaration -Wno-error=int-conversion -Wno-error=implicit-int -Wno-error=return-mismatch${LIBRETRO_LINK_FLAGS:+ $LIBRETRO_LINK_FLAGS}$(libretro_c_flags)"
	CXX="${LIBRETRO_CROSS}g++ --sysroot=$ROUX_SYSROOT $LIBRETRO_LEVEL${LIBRETRO_LINK_FLAGS:+ $LIBRETRO_LINK_FLAGS}"
	AR=${ROUX_CROSS}ar
	RANLIB=${ROUX_CROSS}ranlib
	STRIP=${ROUX_CROSS}strip
	OBJCOPY=${ROUX_CROSS}objcopy
	PATH=${ROUX_CROSS%/*}:$PATH
	unset CMAKE_GENERATOR CMAKE_MAKE_PROGRAM
	export CC CXX AR RANLIB STRIP OBJCOPY PATH
}

libretro_phase() {
	LIBRETRO_PHASE=$BLD/libretro-phase.$$
	cat >"$LIBRETRO_PHASE"
	(
		set -e
		. "$LIBRETRO_PHASE"
	) || ROUX_DIE "$NAME failed in its build commands"
	while IFS= read -r LIBRETRO_LINE; do
		case "$LIBRETRO_LINE" in
			cd | "cd "*)
				set -- $LIBRETRO_LINE
				cd "${2:-$HOME}" || ROUX_DIE "$NAME could not follow $LIBRETRO_LINE"
				;;
		esac
	done <"$LIBRETRO_PHASE"
	rm -f "$LIBRETRO_PHASE"
}

libretro_arg() {
	case $1 in
		OVERRIDE_CC=*) printf '%s\n' "OVERRIDE_CC=$CC $LIBRETRO_ARCH_FLAGS" ;;
		OVERRIDE_CXX=*) printf '%s\n' "OVERRIDE_CXX=$CXX $LIBRETRO_ARCH_FLAGS" ;;
		OVERRIDE_LD=*) printf '%s\n' "OVERRIDE_LD=$CXX $LIBRETRO_ARCH_FLAGS" ;;
		CC=*) printf '%s\n' "CC=$CC $LIBRETRO_ARCH_FLAGS" ;;
		CXX=*) printf '%s\n' "CXX=$CXX $LIBRETRO_ARCH_FLAGS" ;;
		LD=*) printf '%s\n' "LD=$CXX $LIBRETRO_ARCH_FLAGS" ;;
		AR=*) printf '%s\n' "AR=$AR" ;;
		RANLIB=*) printf '%s\n' "RANLIB=$RANLIB" ;;
		STRIP=*) printf '%s\n' "STRIP=$STRIP" ;;
		WITH_DYNAREC=*) printf '%s\n' "WITH_DYNAREC=$LIBRETRO_DYNAREC" ;;
		LCPU=*) printf '%s\n' "LCPU=$LIBRETRO_LCPU" ;;
		HAVE_NEON=*) printf '%s\n' "HAVE_NEON=$LIBRETRO_NEON" ;;
		HAVE_LTCG=*) printf '%s\n' "HAVE_LTCG=$LIBRETRO_NEON" ;;
		*) printf '%s\n' "$1" ;;
	esac
}

libretro_make() {
	[ "$MAKEFILE" != none ] || return 0
	eval "set -- $OPTS"
	LIBRETRO_COUNT=$#
	while [ "$LIBRETRO_COUNT" -gt 0 ]; do
		set -- "$@" "$(libretro_arg "$1")"
		shift
		LIBRETRO_COUNT=$((LIBRETRO_COUNT - 1))
	done
	[ -z "$MAKE_TARGET" ] || set -- "$@" "$MAKE_TARGET"
	make $ROUX_MAKE_J -f "$MAKEFILE" "CC=$CC" "CXX=$CXX" "AR=$AR" "RANLIB=$RANLIB" "STRIP=$STRIP" "$@"
}

libretro_install() {
	LIBRETRO_DEST=$PKG/opt/muos/share/core
	mkdir -p "$LIBRETRO_DEST"
	for LIBRETRO_OUT in $OUTPUTS; do
		[ -f "$LIBRETRO_OUT" ] || ROUX_DIE "$NAME did not produce $LIBRETRO_OUT"
		case "$LIBRETRO_OUT" in
			*.so)
				LIBRETRO_GOT=$("$ROUX_CROSS"readelf -h "$LIBRETRO_OUT" | sed -n 's/^[[:space:]]*Machine:[[:space:]]*//p')
				[ "$LIBRETRO_GOT" = "$LIBRETRO_MACHINE" ] || ROUX_DIE "$NAME built $LIBRETRO_OUT for ${LIBRETRO_GOT:-no machine}, not $LIBRETRO_MACHINE"
				;;
		esac
		install -m 755 "$LIBRETRO_OUT" "$LIBRETRO_DEST/${LIBRETRO_OUT##*/}"
	done
	if [ -f "$FILES/manifest.json" ]; then
		install -Dm 644 "$FILES/manifest.json" "$PKG/opt/muos/share/info/manifest/libretro/$NAME.json"
	fi
}

kernel_make() {
	env -u CC -u CXX -u CPP -u LD -u AR -u CFLAGS -u CXXFLAGS -u CPPFLAGS -u LDFLAGS -u PKG_CONFIG_SYSROOT_DIR \
		PKG_CONFIG_LIBDIR="$ROUX_HOST/openssl3/lib/pkgconfig:$ROUX_HOST/lib/pkgconfig" \
		make -C "$SRC" O="$OBJ" ARCH="$ROUX_KERNEL_ARCH" CROSS_COMPILE="$ROUX_TOOLCHAIN/bin/$ROUX_TARGET-" \
		HOSTCFLAGS="-I$ROUX_HOST/openssl3/include -I$ROUX_HOST/include" HOSTLDFLAGS="-L$ROUX_HOST/openssl3/lib -L$ROUX_HOST/lib" \
		KCFLAGS="-Wno-error=implicit-function-declaration -Wno-error=incompatible-pointer-types -Wno-error=int-conversion" \
		$ROUX_MAKE_J "$@"
}

kernel_configure() {
	mkdir -p "$OBJ"
	cp "$FILES/defconfig" "$OBJ/.config"
	for ROUX_KC_DTS in "$FILES"/dts/*/*.dts; do
		[ -f "$ROUX_KC_DTS" ] || continue
		ROUX_KC_VENDOR=$(basename "$(dirname "$ROUX_KC_DTS")")
		ROUX_KC_DIR=$SRC/arch/$ROUX_KERNEL_ARCH/boot/dts/$ROUX_KC_VENDOR
		cp "$ROUX_KC_DTS" "$ROUX_KC_DIR/"
		printf 'dtb-y += %s.dtb\n' "$(basename "$ROUX_KC_DTS" .dts)" >>"$ROUX_KC_DIR/Makefile"
	done
	set -- "$FILES/fragment.config"
	[ ! -f "$FILES/roux.config" ] || set -- "$@" "$FILES/roux.config"
	(cd "$SRC" && sh scripts/kconfig/merge_config.sh -m -O "$OBJ" "$OBJ/.config" "$@")
	kernel_make olddefconfig
}

kernel_install() {
	mkdir -p "$PKG/boot/dtbs"
	cp "$OBJ/arch/$ROUX_KERNEL_ARCH/boot/Image" "$PKG/boot/Image"
	find "$OBJ/arch/$ROUX_KERNEL_ARCH/boot/dts" -name '*.dtb' -exec cp {} "$PKG/boot/dtbs/" \;
	kernel_make INSTALL_MOD_PATH="$PKG" INSTALL_MOD_STRIP=1 modules_install
	rm -f "$PKG"/lib/modules/*/build "$PKG"/lib/modules/*/source
}

kernel_module() {
	ROUX_KM_KERNEL=$1
	shift
	env -u CC -u CXX -u CPP -u LD -u AR -u CFLAGS -u CXXFLAGS -u CPPFLAGS -u LDFLAGS \
		make -C "$ROUX_KM_KERNEL/src" O="$ROUX_KM_KERNEL/obj" M="$SRC" ARCH="$ROUX_KERNEL_ARCH" \
		CROSS_COMPILE="$ROUX_TOOLCHAIN/bin/$ROUX_TARGET-" $ROUX_MAKE_J "$@"
}
