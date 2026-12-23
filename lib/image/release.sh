#!/bin/sh

ROUX_RELEASE_DATA="rootfs"
ROUX_RELEASE_OUTPUT="device compress torrent log"

ROUX_PREPARE_WORKSPACE() {
	for ROUX_WS_DIR in $ROUX_RELEASE_DATA $ROUX_RELEASE_OUTPUT var; do
		mkdir -p "$ROUX_WORKSPACE/$ROUX_WS_DIR"
	done
	ROUX_SYNC_IMAGES
}

ROUX_RELEASE() {
	ROUX_RELEASE_LOAD
	ROUX_PREPARE_WORKSPACE
	ROUX_RL_REPO=${MUOS_REPO_ROOT:-}
	if [ -n "$ROUX_REPO_ROOT" ] && [ -n "$ROUX_RL_REPO" ] && [ "$ROUX_RL_REPO" != "$ROUX_REPO_ROOT" ]; then
		ROUX_LOG "The workspace builds from $ROUX_RL_REPO, not ROUX_REPO_ROOT ($ROUX_REPO_ROOT)"
	fi
	[ -n "$ROUX_RL_REPO" ] || export MUOS_REPO_ROOT="${MUOS_REPO_ROOT:-$ROUX_REPO_ROOT}"
	case "${ROUX_RELEASE_TOOLCHAIN:-roux}" in
		roux)
			[ -x "$ROUX_TOOLCHAIN/bin/$ROUX_TARGET-gcc" ] ||
				ROUX_DIE "The release builder uses the Roux toolchain, so run ./roux toolchain first, or set ROUX_RELEASE_TOOLCHAIN=builder"
			MUOS_TOOLCHAIN_ROOT=$ROUX_OUT
			XDIR=toolchain
			export MUOS_TOOLCHAIN_ROOT XDIR
			ROUX_LOG "The release builder uses the Roux toolchain ($ROUX_TARGET)"
			;;
		builder) ;;
		*) ROUX_DIE "ROUX_RELEASE_TOOLCHAIN must be roux or builder" ;;
	esac
	MUOS_ROUX_OUT=$ROUX_OUT
	export MUOS_ROUX_OUT
	MUOS_RELEASE_ROOT=$ROUX_WORKSPACE exec sh "$ROUX_ROOT/lib/release/build.sh" "$@"
}

ROUX_SETUP() {
	if [ "${1:-}" = --check ]; then
		ROUX_SU_CODE=0
		ROUX_HOST_CHECK check || ROUX_SU_CODE=1
		! ROUX_OUTSIDE || ROUX_VM_ALLOWED || ROUX_SU_CODE=1
		return "$ROUX_SU_CODE"
	fi
	ROUX_LOG "Workstation build budget: $ROUX_JOBS compile jobs across up to $ROUX_PARALLEL packages"
	ROUX_HOST_CHECK check || ROUX_DIE "Install the missing programs, then run ./roux setup again"
	! ROUX_OUTSIDE || ROUX_VM_ALLOWED || exit 1
	ROUX_REPO_ASK
	! ROUX_OUTSIDE || ROUX_VM_READY
	ROUX_LOG "Building Roux's own host tools into $ROUX_HOST"
	ROUX_BUILD_MANY host-tools
	ROUX_REPOS
	ROUX_OK "Ready. Build an image with ./roux image $ROUX_TEST_DEVICE (./roux devices lists every device)"
}

ROUX_REPO_ASK() {
	[ -z "$ROUX_REPO_CHOSEN" ] || return 0
	if ! ROUX_REPO_FOUND && [ -t 0 ] && [ -t 1 ]; then
		printf 'Where should the MustardOS repositories go? [%s] ' "$ROUX_REPO_ROOT"
		read -r ROUX_RP_ANSWER || ROUX_RP_ANSWER=
		[ -z "$ROUX_RP_ANSWER" ] || ROUX_REPO_ROOT=$(realpath -m -- "$ROUX_RP_ANSWER")
	fi
	ROUX_LOCAL_SET ROUX_REPO_ROOT "$ROUX_REPO_ROOT"
	ROUX_REPO_CHOSEN=1
}

ROUX_REPOS() {
	if [ -n "${1:-}" ]; then
		ROUX_REPO_ROOT=$(realpath -m -- "$1")
		ROUX_LOCAL_SET ROUX_REPO_ROOT "$ROUX_REPO_ROOT"
	else
		ROUX_REPO_ASK
	fi
	ROUX_REPO_CHOSEN=1
	export ROUX_REPO_ROOT ROUX_REPO_CHOSEN
	ROUX_LOG "The MustardOS repositories go in $ROUX_REPO_ROOT (saved in config/local.conf; ./roux repos DIR changes it)"
	mkdir -p "$ROUX_REPO_ROOT"
	sed -e 's/#.*//' "$ROUX_ROOT/config/repos.list" | while read -r ROUX_RP_NAME ROUX_RP_URL; do
		[ -n "$ROUX_RP_NAME" ] || continue
		ROUX_RP_DIR=$ROUX_REPO_ROOT/$ROUX_RP_NAME
		if [ ! -d "$ROUX_RP_DIR/.git" ]; then
			ROUX_LOG "Cloning $ROUX_RP_NAME"
			# Older file versions are fetched only when something asks for them, which saves several GiB.
			git clone --filter=blob:none "$ROUX_RP_URL" "$ROUX_RP_DIR" ||
				ROUX_DIE "Could not download $ROUX_RP_NAME from $ROUX_RP_URL. Check the internet connection, then run ./roux repos again"
		elif [ -n "$(git -C "$ROUX_RP_DIR" status --porcelain)" ]; then
			ROUX_LOG "Leaving $ROUX_RP_NAME alone, it has uncommitted changes"
		else
			ROUX_LOG "Updating $ROUX_RP_NAME"
			git -C "$ROUX_RP_DIR" pull --ff-only ||
				ROUX_WARN "Could not update $ROUX_RP_NAME, so Roux uses the copy in $ROUX_RP_DIR as it is"
		fi
	done
}

ROUX_SYNC_IMAGES() (
	ROUX_SI_RECORD=$ROUX_WORKSPACE/var/images.sha256
	mkdir -p "$ROUX_WORKSPACE/var" "$ROUX_WORKSPACE/base" "$ROUX_WORKSPACE/user"
	exec 9>"$ROUX_WORKSPACE/var/images.lock"
	flock -x 9
	touch "$ROUX_SI_RECORD"
	for ROUX_SI_KIT in "$ROUX_ROOT"/device/*/base/; do
		[ -f "$ROUX_SI_KIT/layout.json" ] || continue
		ROUX_SI_KIT=${ROUX_SI_KIT%/}
		ROUX_SI_NAME=$(basename "$(dirname "$ROUX_SI_KIT")").img
		ROUX_SI_TARGET=$ROUX_WORKSPACE/base/$ROUX_SI_NAME
		ROUX_SI_SUM=$(ROUX_BASE_PRINT "$ROUX_SI_KIT")
		if [ -f "$ROUX_SI_TARGET" ] && grep -qx "$ROUX_SI_SUM  base/$ROUX_SI_NAME" "$ROUX_SI_RECORD"; then
			continue
		fi
		if [ -z "${ROUX_SI_TOLD:-}" ]; then
			ROUX_LOG "Refreshing the shared base images in $ROUX_WORKSPACE/base: every device image starts as a copy of one, and only kits changed since the last run are rebuilt"
			ROUX_SI_TOLD=1
		fi
		ROUX_LOG "Rebuilding base/$ROUX_SI_NAME from its kit in device/${ROUX_SI_NAME%.img}/base"
		python3 -I "$ROUX_ROOT/lib/image/basekit.py" join "$ROUX_SI_KIT" "$ROUX_SI_TARGET" >/dev/null || return 1
		grep -vx ".*  base/$ROUX_SI_NAME" "$ROUX_SI_RECORD" >"$ROUX_SI_RECORD.new" || :
		printf '%s  %s\n' "$ROUX_SI_SUM" "base/$ROUX_SI_NAME" >>"$ROUX_SI_RECORD.new"
		mv -f "$ROUX_SI_RECORD.new" "$ROUX_SI_RECORD"
	done
	for ROUX_SI_FILE in "$ROUX_ROOT"/device/common/*.img.xz; do
		[ -f "$ROUX_SI_FILE" ] || continue
		ROUX_SI_GROUP=user
		ROUX_SI_NAME=$(basename "$ROUX_SI_FILE" .xz)
		ROUX_SI_TARGET=$ROUX_WORKSPACE/$ROUX_SI_GROUP/$ROUX_SI_NAME
		ROUX_SI_SUM=$(sha256sum "$ROUX_SI_FILE" | cut -d ' ' -f 1)
		if [ -f "$ROUX_SI_TARGET" ] && grep -qx "$ROUX_SI_SUM  $ROUX_SI_GROUP/$ROUX_SI_NAME" "$ROUX_SI_RECORD"; then
			continue
		fi
		ROUX_LOG "Unpacking $ROUX_SI_GROUP/$ROUX_SI_NAME"
		xz -dc "$ROUX_SI_FILE" >"$ROUX_SI_TARGET.new" || { rm -f "$ROUX_SI_TARGET.new"; return 1; }
		mv -f "$ROUX_SI_TARGET.new" "$ROUX_SI_TARGET"
		grep -vx ".*  $ROUX_SI_GROUP/$ROUX_SI_NAME" "$ROUX_SI_RECORD" >"$ROUX_SI_RECORD.new" || :
		printf '%s  %s\n' "$ROUX_SI_SUM" "$ROUX_SI_GROUP/$ROUX_SI_NAME" >>"$ROUX_SI_RECORD.new"
		mv -f "$ROUX_SI_RECORD.new" "$ROUX_SI_RECORD"
	done
)

