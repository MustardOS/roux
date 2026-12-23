#!/bin/sh

# Builds run in Roux's VM: a small, pinned Debian system kept in workspace/vm, whatever this computer runs.

ROUX_VM_TOOL() {
	ROUX_MIRROR=${ROUX_MIRROR:-} ROUX_UPSTREAM=${ROUX_UPSTREAM:-1} python3 -I "$ROUX_ROOT/lib/vm/system.py" "$1" "$ROUX_WORKSPACE/vm" ${2:+"$2"} ${3:+"$3"}
}

ROUX_OUTSIDE() {
	[ -z "${ROUX_VM_INSIDE:-}" ]
}

ROUX_VM_BLOCKED() {
	printf '\033[1;31mError:\033[0m This computer does not let Roux start its VM (%s).\n' "$1" >&2
	if [ "$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2>/dev/null)" = 1 ]; then
		cat >&2 <<ROUX_DB_TEXT
Ubuntu asks for each program that may do this to be named. To allow Roux, once:

  printf 'abi <abi/4.0>,\nprofile roux "%s" flags=(unconfined) { userns, }\n' '$ROUX_ROOT/lib/vm/enter.py' | sudo tee /etc/apparmor.d/roux
  sudo apparmor_parser -r /etc/apparmor.d/roux
ROUX_DB_TEXT
	elif [ "$(cat /proc/sys/kernel/unprivileged_userns_clone 2>/dev/null)" = 0 ]; then
		printf '%s\n' "To allow it, once:" "" "  echo kernel.unprivileged_userns_clone=1 | sudo tee /etc/sysctl.d/roux.conf" "  sudo sysctl --system" >&2
	elif [ "$(cat /proc/sys/user/max_user_namespaces 2>/dev/null)" = 0 ]; then
		printf '%s\n' "To allow it, once:" "" "  echo user.max_user_namespaces=15000 | sudo tee /etc/sysctl.d/roux.conf" "  sudo sysctl --system" >&2
	else
		printf '%s\n' "It needs user namespaces, which some containers and locked-down systems turn off." >&2
	fi
}

ROUX_VM_ALLOWED() {
	ROUX_DA_WHY=$("$ROUX_ROOT/lib/vm/enter.py" --probe 2>&1) || {
		ROUX_VM_BLOCKED "$ROUX_DA_WHY"
		return 1
	}
}

ROUX_VM_READY() {
	! ROUX_VM_TOOL ready || return 0
	ROUX_VM_FREE
	ROUX_VM_ALLOWED && ROUX_VM_TOOL install || exit 1
}

# Runs a command inside the VM, which sees only Roux's own folders and the ones the command names.
ROUX_VM_RUN() (
	ROUX_VM_READY
	set -- -- "$@"
	for ROUX_DU_NAME in $(sed 's/#.*//' "$ROUX_ROOT/config/repos.list" | awk 'NF { print $1 }') tool signing; do
		set -- "$ROUX_REPO_ROOT/$ROUX_DU_NAME" "$@"
	done
	exec "$ROUX_ROOT/lib/vm/enter.py" ${ROUX_VM_WINDOW:+--desktop} "$ROUX_WORKSPACE/vm" "$ROUX_ROOT" "$ROUX_WORKSPACE" "$ROUX_SOURCES" "$ROUX_OUT_ROOT" \
		"$ROUX_CCACHE_DIR" "$TMPDIR" "${MUOS_SIGNING_ROOT:-}" "${MUOS_TOOLCHAIN_ROOT:-}" "$@"
)

# The same, lending it this session's screen and sound. Only the emulator needs them.
ROUX_VM_DESKTOP() (
	ROUX_VM_WINDOW=1
	ROUX_VM_RUN "$@"
)

# The emulator keeps using the VM while its window is open, so nothing may replace it then.
ROUX_VM_FREE() {
	for ROUX_VF_FILE in "$ROUX_WORKSPACE"/emulation/*/qemu.pid; do
		! ROUX_EMU_RUNNING "${ROUX_VF_FILE%/*}" || ROUX_DIE "QEMU is running in the VM, so close its window first"
	done
}

ROUX_VM_TELL() {
	ROUX_VM_READY
	[ -n "${ROUX_VM_TOLD:-}" ] || ROUX_LOG "Building inside Roux's VM, running $(ROUX_VM_TOOL name)"
	ROUX_VM_TOLD=1
	export ROUX_VM_TOLD
}

# Commands that build go inside. Those that reach a card, a device or the desktop stay out.
ROUX_VM_NEEDED() {
	ROUX_OUTSIDE || return 1
	case "$1 ${2:-}" in
		"base list" | "base rip" | "boot list" | "frontend push" | "emulate reset" | "emulate run" | "emulate show" | "emulate ") return 1 ;;
		"release " | "release run" | "release list" | "release help") return 1 ;;
	esac
	case "$1" in
		build | build-one | rebuild | retry | toolchain | fetch | fetch-all | package | rootfs | board-rootfs | lib32 | overlay | xtool | xtool-one) ;;
		image | test-image | verify | shrink | release | update | base | boot | frontend | emulate | push-pack) ;;
		updates | bump | sync | add-core | bisect | check-sources | sources-index | check-deps) ;;
		*) return 1 ;;
	esac
}

ROUX_VM_COMMAND() {
	case "${1:-}" in
		'') ROUX_VM_TOOL status ;;
		shell)
			shift
			if ROUX_OUTSIDE; then
				ROUX_VM_RUN "$ROUX_ROOT/roux" vm shell "$@"
				return $?
			fi
			[ "$#" -gt 0 ] || set -- env PS1='roux vm:\w\$ ' bash --norc
			"$@"
			;;
		update)
			[ "$#" -le 3 ] || USAGE
			ROUX_VM_FREE
			ROUX_VM_READY
			ROUX_VM_TOOL update "${2:-}" "${3:-}"
			;;
		check | undo)
			[ "$#" -eq 1 ] || USAGE
			ROUX_VM_TOOL "$1"
			;;
		reset)
			[ "$#" -eq 1 ] || USAGE
			ROUX_VM_FREE
			ROUX_VM_TOOL reset && ROUX_OK "Removed. The next build sets it up again from the packages it downloaded"
			;;
		*) USAGE ;;
	esac
}

# The recipes have not changed, so the original build times come back and nothing that used these tools rebuilds.
ROUX_TOOLS_REPAIR() {
	while read -r ROUX_TR_ARCH ROUX_TR_NAME ROUX_TR_STAMP ROUX_TR_TIME; do
		[ "$ROUX_TR_ARCH" != host ] || ROUX_TR_ARCH=$ROUX_ARCH
		[ -f "$ROUX_TR_STAMP" ] || ROUX_HOST_CHECKED=1 "$ROUX_ROOT/roux" -a "$ROUX_TR_ARCH" build-one "$ROUX_TR_NAME" </dev/null || return 1
	done <"$1"
	while read -r ROUX_TR_ARCH ROUX_TR_NAME ROUX_TR_STAMP ROUX_TR_TIME; do
		touch -d "@$ROUX_TR_TIME" "$ROUX_TR_STAMP" || return 1
	done <"$1"
	rm -f "$1"
}

# Roux's own tools use libraries of the system that built them, so check them after a move to another one.
ROUX_TOOLS_MOVED() {
	ROUX_TM_NOW=$(. /etc/os-release 2>/dev/null && printf '%s %s' "${ID:-}" "${VERSION_ID:-}") || ROUX_TM_NOW=
	ROUX_TM_FILE=$ROUX_OUT_ROOT/.system
	[ "$(cat "$ROUX_TM_FILE" 2>/dev/null || :)" != "$ROUX_TM_NOW" ] || return 0
	if [ -n "$(find "$ROUX_HOST_OUT/stamp" -type f -name 'host-*' ! -name '*.lock' -print -quit 2>/dev/null)" ]; then
		ROUX_LOG "Checking that Roux's own tools still run on $ROUX_TM_NOW"
		python3 -I "$ROUX_ROOT/lib/host/moved.py" "$ROUX_OUT_ROOT" "$ROUX_TM_FILE.repair" || ROUX_DIE "Could not check Roux's own tools"
		[ ! -f "$ROUX_TM_FILE.repair" ] || ROUX_TOOLS_REPAIR "$ROUX_TM_FILE.repair" || ROUX_DIE "Could not rebuild Roux's own tools"
	fi
	printf '%s\n' "$ROUX_TM_NOW" >"$ROUX_TM_FILE"
}
