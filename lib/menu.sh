#!/bin/sh

ROUX_MENU_LOGS() {
	UI_LOG_ROOT=$ROUX_WORKSPACE/log/roux
	UI_FROM_MENU=1
	mkdir -p "$UI_LOG_ROOT" "$ROUX_WORKSPACE/var"
}

ROUX_MENU_RUN() {
	ROUX_MR_TITLE=$1
	shift
	ROUX_MENU_LOGS
	if UI_RUN_ACTION "$ROUX_MR_TITLE" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" ${ROUX_PLATFORM:+-p "$ROUX_PLATFORM"} "$@"; then
		UI_MESSAGE "$ROUX_MR_TITLE" "Finished in $UI_ELAPSED.\n\nLog: $UI_ACTION_LOG"
	fi
	return 0
}

ROUX_MENU_SHOW() {
	ROUX_MENU_LOGS
	ROUX_MS_TITLE=$1
	shift
	printf '\033[H\033[2J\n  \033[1m%s\033[0m\n\n  Working, this can take a few seconds...\n' "$ROUX_MS_TITLE" >/dev/tty 2>/dev/null || :
	"$@" >"$ROUX_WORKSPACE/var/menu.txt" 2>&1 || :
	UI_TEXT_FILE "$ROUX_MS_TITLE" "$ROUX_WORKSPACE/var/menu.txt" top
	rm -f "$ROUX_WORKSPACE/var/menu.txt"
}

ROUX_MENU_PICK_DEVICES() {
	ROUX_MPD_TITLE=$1
	set --
	ROUX_MPD_ROWS=$(ROUX_DEVICE_ROWS)
	ROUX_MPD_IFS=$IFS
	IFS='
'
	for ROUX_MPD_ROW in $ROUX_MPD_ROWS; do
		ROUX_MPD_PLATFORM=$(printf '%s' "${ROUX_MPD_ROW%%|*}" | tr '[:upper:]' '[:lower:]')
		ROUX_MPD_REST=${ROUX_MPD_ROW#*|}
		set -- "$@" "${ROUX_MPD_REST%%|*}" "$ROUX_MPD_PLATFORM, rootfs on partition ${ROUX_MPD_REST#*|}" off
	done
	IFS=$ROUX_MPD_IFS
	UI_CHECKLIST "$ROUX_MPD_TITLE" "Space ticks a device, p ticks its whole platform, a ticks them all, Enter carries on." "$@" | tr '\n' ' '
}

ROUX_MENU_TOAST() {
	python3 -I "$ROUX_ROOT/lib/recipes.py" toast "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" \
		>"$UI_TOAST_FILE.new" 2>/dev/null || : >"$UI_TOAST_FILE.new"
	mv -f "$UI_TOAST_FILE.new" "$UI_TOAST_FILE"
}

ROUX_MENU_PACKAGE_UPDATES() {
	ROUX_MENU_LOGS
	ROUX_PU_REPORT=$ROUX_WORKSPACE/var/updates.txt
	while :; do
		ROUX_MENU_TOAST
		ROUX_PU_ROWS=$(python3 -I "$ROUX_ROOT/lib/recipes.py" pending "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" 2>/dev/null)
		ROUX_PU_CHECKED=$(sed -n 's/^Checked //p' "$UI_TOAST_FILE")
		set -- check "Check upstream for newer releases now"
		ROUX_PU_MINOR=$(printf '%s\n' "$ROUX_PU_ROWS" | grep -v '(new major)$' | cut -f 1 | tr '\n' ' ')
		[ -z "${ROUX_PU_MINOR% }" ] || set -- "$@" all "Update every recipe above that is not a new major version"
		[ ! -s "$ROUX_OUT_ROOT/updates.json" ] || set -- "$@" report "View saved check results" retry "Retry failed upstream checks"
		ROUX_PU_IFS=$IFS
		IFS='
'
		for ROUX_PU_ROW in $ROUX_PU_ROWS; do
			set -- "$@" "${ROUX_PU_ROW%%	*}" "${ROUX_PU_ROW#*	}"
		done
		IFS=$ROUX_PU_IFS
		if [ -n "$ROUX_PU_ROWS" ]; then
			ROUX_PU_TEXT="$(sed -n 2p "$UI_TOAST_FILE"), from the check on $ROUX_PU_CHECKED. Enter on a recipe shows it, with an update and build action."
		elif [ -s "$ROUX_OUT_ROOT/updates.json" ]; then
			ROUX_PU_TEXT="No pending updates. Open the report for failed, held or skipped checks."
		else
			ROUX_PU_TEXT="Upstream has not been checked yet."
		fi
		ROUX_PU=$(UI_MENU_CONTEXT=updates UI_MENU "Package updates" "$ROUX_PU_TEXT" "$@") || return 0
		case "$ROUX_PU" in
			retry) UI_RUN_ACTION "Retrying failed checks" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" updates --failed || : ;;
			check) UI_RUN_ACTION "Checking for updates" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" updates || : ;;
			report)
				ROUX_UPDATES_REPORT >"$ROUX_PU_REPORT" 2>&1 || :
				UI_TEXT_FILE "Recipe updates" "$ROUX_PU_REPORT" top
				rm -f "$ROUX_PU_REPORT"
				;;
			all)
				UI_CONFIRM "Update recipes" "Roux downloads each newer source and changes version and sha256 in these recipes: $ROUX_PU_MINOR\n\nPatches may need updating before they build. Update them now?" || continue
				# shellcheck disable=SC2086
				if UI_RUN_ACTION "Updating recipes" sh -c 'arch=$1; roux=$2; shift 2; for name; do "$roux" -a "$arch" bump "$name" || printf "Could not update %s\n" "$name"; done' \
					sh "$ROUX_ARCH" "$ROUX_ROOT/roux" $ROUX_PU_MINOR; then
					ROUX_PU_FAILED=$(sed -n 's/^[0-9:]*  Could not update //p' "$UI_ACTION_LOG" | tr '\n' ' ')
					ROUX_PU_DONE=
					for ROUX_PU_NAME in $ROUX_PU_MINOR; do
						case " $ROUX_PU_FAILED " in *" $ROUX_PU_NAME "*) ;; *) ROUX_PU_DONE="$ROUX_PU_DONE $ROUX_PU_NAME" ;; esac
					done
					[ -z "$ROUX_PU_FAILED" ] || UI_MESSAGE "Some recipes kept their version" "Could not update: $ROUX_PU_FAILED\n\nLog: $UI_ACTION_LOG"
					# shellcheck disable=SC2086
					[ -z "$ROUX_PU_DONE" ] || ! UI_CONFIRM "Recipes updated" "Updated:$ROUX_PU_DONE\n\nBuild them now?" ||
						ROUX_MENU_RUN "Building updated recipes" build $ROUX_PU_DONE
				fi
				;;
			*) ROUX_MENU_RECIPE "$ROUX_PU" ;;
		esac
	done
}

ROUX_MENU_COOKBOOK_ROWS() {
	ROUX_MCR_MODE=$2
	ROUX_MCR_NAME=$3
	ROUX_MCR_ROWS=$(ROUX_COOKBOOK rows "$1") || return 1
	set --
	ROUX_MCR_IFS=$IFS
	IFS='
'
	for ROUX_MCR_ROW in $ROUX_MCR_ROWS; do
		ROUX_MCR_GROUP=${ROUX_MCR_ROW%%	*}
		ROUX_MCR_REST=${ROUX_MCR_ROW#*	}
		ROUX_MCR_STATE=${ROUX_MCR_REST#*	}
		[ "$ROUX_MCR_MODE" != fresh ] || ROUX_MCR_STATE=off
		set -- "$@" "${ROUX_MCR_REST%%	*}" "$ROUX_MCR_GROUP" "$ROUX_MCR_STATE"
	done
	IFS=$ROUX_MCR_IFS
	ROUX_MCR_SELECTION=$(UI_CHECKLIST "Cookbook $ROUX_MCR_NAME" "Tick the emulators, applications and libretro cores to build. The MustardOS system is always included, and what the ticked packages need is added. / filters, such as gambatte." "$@") || return 1
	printf '%s' "$ROUX_MCR_SELECTION" | tr '\n' ' '
}

ROUX_MENU_COOKBOOK_SAVE() {
	ROUX_MCS_PICKS=$(ROUX_MENU_COOKBOOK_ROWS "$2" "$3" "$1") || return 1
	if [ -z "${ROUX_MCS_PICKS% }" ]; then
		UI_MESSAGE "Cookbook $1" "Nothing was ticked, so the cookbook was not saved."
		return 1
	fi
	# shellcheck disable=SC2086
	ROUX_MENU_SHOW "Cookbook $1" ROUX_COOKBOOK make "$1" $ROUX_MCS_PICKS
}

ROUX_MENU_COOKBOOK_PICK() {
	set --
	ROUX_MCP_ROWS=$(ROUX_COOKBOOK summary)
	ROUX_MCP_IFS=$IFS
	IFS='
'
	for ROUX_MCP_ROW in $ROUX_MCP_ROWS; do
		set -- "$@" "${ROUX_MCP_ROW%%	*}" "${ROUX_MCP_ROW#*	}"
	done
	IFS=$ROUX_MCP_IFS
	[ "$#" -gt 2 ] || { printf 'mustardos'; return 0; }
	UI_MENU "$ROUX_MCP_TITLE" "Which cookbook? mustardos builds everything." "$@"
}

ROUX_MENU_COOKBOOKS() {
	while :; do
		set -- new "Make a new cookbook"
		ROUX_MC_ROWS=$(ROUX_COOKBOOK summary)
		ROUX_MC_IFS=$IFS
		IFS='
'
		for ROUX_MC_ROW in $ROUX_MC_ROWS; do
			[ "${ROUX_MC_ROW%%	*}" = mustardos ] || set -- "$@" "${ROUX_MC_ROW%%	*}" "${ROUX_MC_ROW#*	}"
		done
		IFS=$ROUX_MC_IFS
		ROUX_MC=$(UI_MENU "Cookbooks" "A cookbook picks the emulators, applications and libretro cores an image carries, such as a single core to test. Cookbooks live in cookbooks/*.list." "$@") || return 0
		if [ "$ROUX_MC" = new ]; then
			ROUX_MC_NAME=$(UI_INPUT "New cookbook" "Name, in lower case letters, numbers and dashes, such as gb-only" "") || continue
			[ -n "$ROUX_MC_NAME" ] || continue
			ROUX_MENU_COOKBOOK_SAVE "$ROUX_MC_NAME" mustardos fresh || :
			continue
		fi
		while :; do
			ROUX_MCA=$(UI_MENU_CONTEXT=cookbook UI_MENU "Cookbook $ROUX_MC" "$(ROUX_COOKBOOK summary | sed -n "s/^$ROUX_MC	//p")." \
				show "What it includes" \
				edit "Change its packages" \
				image "Build device images from it" \
				remove "Delete it") || break
			case "$ROUX_MCA" in
				show) ROUX_MENU_SHOW "Cookbook $ROUX_MC" ROUX_COOKBOOK show "$ROUX_MC" ;;
				edit) ROUX_MENU_COOKBOOK_SAVE "$ROUX_MC" "$ROUX_MC" kept || : ;;
				image)
					ROUX_MC_DEVICES=$(ROUX_MENU_PICK_DEVICES "Which devices?")
					[ -z "${ROUX_MC_DEVICES% }" ] || ROUX_MENU_RUN "Building $ROUX_MC images" image --cookbook "$ROUX_MC" $ROUX_MC_DEVICES
					;;
				remove)
					if UI_CONFIRM "Cookbook $ROUX_MC" "Delete cookbooks/$ROUX_MC.list? Built packages are kept."; then
						ROUX_COOKBOOK remove "$ROUX_MC" >/dev/null
						break
					fi
					;;
			esac
		done
	done
}

ROUX_MENU_SET() {
	set --
	for ROUX_MS_FILE in "$ROUX_ROOT"/sets/*.list; do
		[ -f "$ROUX_MS_FILE" ] || continue
		ROUX_MS_NAME=$(basename "$ROUX_MS_FILE" .list)
		set -- "$@" "$ROUX_MS_NAME" "$(grep -cv '^[[:space:]]*\(#\|$\)' "$ROUX_MS_FILE") entries"
	done
	UI_MENU "$1" "Sets live in sets/*.list." "$@"
}

ROUX_MENU_TARGET() {
	set --
	for ROUX_MT_FILE in "$ROUX_ROOT"/config/platform/*.conf; do
		ROUX_MT_NAME=$(basename "$ROUX_MT_FILE" .conf)
		set -- "$@" "$ROUX_MT_NAME" "$(sed -n 's/^ROUX_ARCH=//p' "$ROUX_MT_FILE") · $(ROUX_DEVICE_ROWS | awk -F '|' -v p="$ROUX_MT_NAME" 'tolower($1)==p {printf "%s%s", sep,$2; sep=", "}')"
	done
	for ROUX_MT_FILE in "$ROUX_ROOT"/config/arch/*.conf; do
		ROUX_MT_NAME=$(basename "$ROUX_MT_FILE" .conf)
		set -- "$@" "$ROUX_MT_NAME" "architecture only, no platform"
	done
	ROUX_MT_PICK=$(UI_MENU "Architecture and platform" "Choose the platform listed beside your device. Choose an architecture alone for a generic package build." "$@") || return 0
	if [ -f "$ROUX_ROOT/config/platform/$ROUX_MT_PICK.conf" ]; then
		ROUX_PLATFORM=$ROUX_MT_PICK
		ROUX_ARCH=$(sed -n 's/^ROUX_ARCH=//p' "$ROUX_ROOT/config/platform/$ROUX_PLATFORM.conf")
	else
		ROUX_ARCH=$ROUX_MT_PICK
		ROUX_PLATFORM=
	fi
}

ROUX_LOCAL_SET() {
	ROUX_LS_FILE=$ROUX_ROOT/config/local.conf
	ROUX_LS_VALUE=$(printf '%s' "$2" | sed "s/'/'\\\\''/g")
	touch "$ROUX_LS_FILE"
	grep -v "^$1=" "$ROUX_LS_FILE" >"$ROUX_LS_FILE.new" || :
	printf "%s=\${%s:-'%s'}\n" "$1" "$1" "$ROUX_LS_VALUE" >>"$ROUX_LS_FILE.new"
	mv -f "$ROUX_LS_FILE.new" "$ROUX_LS_FILE"
}

ROUX_MENU_SETTINGS() {
	ROUX_MS_RESULT=$(UI_FORM "Builder settings" "Saved to config/local.conf. Environment variables still win for a single run. Compile jobs are shared by every package building at once." \
		ROUX_REPO_ROOT "Repositories folder" "$ROUX_REPO_ROOT" '' \
		ROUX_WORKSPACE "Workspace folder" "$ROUX_WORKSPACE" '' \
		ROUX_PARALLEL "Packages at once" "$ROUX_PARALLEL" '#' \
		ROUX_JOBS "Compile jobs" "$ROUX_JOBS" '#' \
		ROUX_CCACHE "ccache" "$ROUX_CCACHE" 'auto:When installed|1:Always|0:Never' \
		ROUX_CCACHE_SIZE "ccache size" "$ROUX_CCACHE_SIZE" '' \
		ROUX_RELEASE_TOOLCHAIN "Old builder toolchain" "$ROUX_RELEASE_TOOLCHAIN" 'roux:Roux|builder:Release builder' \
		ROUX_SELF_UPDATE "Update Roux on launch" "$ROUX_SELF_UPDATE" 'yes:Yes|no:No' \
		ROUX_RELEASE_VERSION "Release version" "$ROUX_RELEASE_VERSION" '' \
		ROUX_RELEASE_CODENAME "Release name" "$ROUX_RELEASE_CODENAME" '') || return 0
	ROUX_MS_IFS=$IFS
	IFS='
'
	for ROUX_MS_LINE in $ROUX_MS_RESULT; do
		ROUX_LOCAL_SET "${ROUX_MS_LINE%%=*}" "${ROUX_MS_LINE#*=}"
		eval "${ROUX_MS_LINE%%=*}=\${ROUX_MS_LINE#*=}"
	done
	IFS=$ROUX_MS_IFS
	ROUX_RELEASE_CODENAME=$(printf '%s' "$ROUX_RELEASE_CODENAME" | tr '[:lower:] ' '[:upper:]-')
	ROUX_LOCAL_SET ROUX_RELEASE_CODENAME "$ROUX_RELEASE_CODENAME"
	export ROUX_WORKSPACE ROUX_JOBS ROUX_RELEASE_VERSION ROUX_RELEASE_CODENAME
	UI_MESSAGE "Builder settings" "Saved to $ROUX_ROOT/config/local.conf"
}

ROUX_MENU_CREATE_RECIPE() {
	ROUX_NEW_GROUPS=
	for ROUX_NEW_DIR in "$ROUX_ROOT"/recipes/*; do
		[ -d "$ROUX_NEW_DIR" ] || continue
		ROUX_NEW_GROUPS=${ROUX_NEW_GROUPS:+$ROUX_NEW_GROUPS|}${ROUX_NEW_DIR##*/}
	done
	ROUX_NEW_STYLES=$(python3 -I "$ROUX_ROOT/lib/recipe.py" --archive-styles) || return 1
	set -- name "Package name" '' '' group "Category" "${ROUX_MR_GROUP:-custom}" "$ROUX_NEW_GROUPS" \
		version "Version" '' '' style "Build system" cmake "$ROUX_NEW_STYLES" \
		url "Archive URL" '' '' file "Archive filename (optional)" '' '' \
		sha256 "Archive SHA256" '' '' depends "Dependencies (space separated)" '' ''
	ROUX_NEW_PROMPT="Create a source archive recipe using the selected build system."
	while :; do
		ROUX_NEW_FIELDS=$(UI_FORM "Create recipe" "$ROUX_NEW_PROMPT" "$@") || return 0
		if ROUX_NEW_RESULT=$(printf '%s\n' "$ROUX_NEW_FIELDS" | python3 -I "$ROUX_ROOT/lib/recipe.py" --create "$ROUX_ROOT" 2>&1); then
			python3 "$ROUX_ROOT/lib/recipe.py" --cache "$ROUX_RECIPE_CACHE" "$ROUX_ROOT"
			UI_MESSAGE "Recipe created" "$ROUX_NEW_RESULT"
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

ROUX_MENU_RECIPES() {
	ROUX_MENU_LOGS
	ROUX_MR_GROUP=
	while :; do
		set -- :create "Create recipe" :category "Category: ${ROUX_MR_GROUP:-all}"
		ROUX_MR_ROWS=$(python3 -I "$ROUX_ROOT/lib/recipes.py" rows "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" "$ROUX_MR_GROUP")
		ROUX_MR_IFS=$IFS
		IFS='
'
		for ROUX_MR_ROW in $ROUX_MR_ROWS; do
			set -- "$@" "${ROUX_MR_ROW%%	*}" "${ROUX_MR_ROW#*	}"
		done
		IFS=$ROUX_MR_IFS
		ROUX_MR_PICK=$(UI_MENU "Recipes" "Enter shows a recipe, / filters by name, version, group or update." "$@") || return 0
		case "$ROUX_MR_PICK" in
			:create) ROUX_MENU_CREATE_RECIPE ;;
			:category)
				set -- :all "All recipes"
				for ROUX_MR_DIR in "$ROUX_ROOT"/recipes/*; do
					[ -d "$ROUX_MR_DIR" ] && set -- "$@" "${ROUX_MR_DIR##*/}" ""
				done
				ROUX_MR_CHOICE=$(UI_MENU "Recipe category" "Choose a category" "$@") || continue
				ROUX_MR_GROUP=${ROUX_MR_CHOICE#:all}
				;;
			*) ROUX_MENU_RECIPE "$ROUX_MR_PICK" ;;
		esac
	done
}

ROUX_MENU_RECIPE() {
	ROUX_RC_NAME=$1
	ROUX_RC_TEXT=$ROUX_WORKSPACE/var/recipe.txt
	while :; do
		ROUX_MENU_ACTIONS=1 python3 -I "$ROUX_ROOT/lib/recipes.py" show "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" "$ROUX_RC_NAME" \
			>"$ROUX_RC_TEXT" 2>"$ROUX_RC_TEXT.actions" || return 0
		ROUX_RC_ACTIONS=$(sed -n 's/^ACTIONS //p' "$ROUX_RC_TEXT.actions")
		set --
		for ROUX_RC_ACTION in $ROUX_RC_ACTIONS; do
			case "$ROUX_RC_ACTION" in
				view) set -- "$@" view "View recipe source" ;;
				check) set -- "$@" check "Check upstream for a newer version now" ;;
				update) set -- "$@" update "Update the recipe to the newer version" ;;
				build) set -- "$@" plan "Preview dependencies, rebuild reasons and estimated time" build "Build it, with everything it needs" ;;
			esac
		done

		ROUX_RC_PICK=$(UI_MENU_CONTEXT="recipe" UI_MENU "$ROUX_RC_NAME" "$(cat "$ROUX_RC_TEXT")" "$@") || break
		case "$ROUX_RC_PICK" in
			view) UI_TEXT_FILE "$ROUX_RC_NAME recipe" "$(sed -n 's/^FILE //p' "$ROUX_RC_TEXT.actions")" top ;;
			check)
				"$ROUX_ROOT/roux" -a "$ROUX_ARCH" updates "$ROUX_RC_NAME" >"$ROUX_RC_TEXT.check" 2>&1 || UI_TEXT_FILE "Could not check $ROUX_RC_NAME" "$ROUX_RC_TEXT.check" top
				;;
			update)
				ROUX_RC_WARN=
				grep -q "new major version" "$ROUX_RC_TEXT" && ROUX_RC_WARN="\n\nThis is a new major version, which may break what depends on it."
				UI_CONFIRM "Update $ROUX_RC_NAME" "Roux downloads the newer source, records its sha256, and changes version and sha256 in the recipe. Patches may need updating before it builds.$ROUX_RC_WARN\n\nUpdate it now?" || continue
				if UI_RUN_ACTION "Updating $ROUX_RC_NAME" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" bump "$ROUX_RC_NAME"; then
					UI_CONFIRM "$ROUX_RC_NAME updated" "$(sed -n 's/^[0-9:]*  //p' "$UI_ACTION_LOG" | grep -v '^Downloaded ' | tail -n 8)\n\nBuild it now?" &&
						ROUX_MENU_RUN "Building $ROUX_RC_NAME" build "$ROUX_RC_NAME"
				fi
				;;
			plan) ROUX_MENU_SHOW "Build plan for $ROUX_RC_NAME" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" ${ROUX_PLATFORM:+-p "$ROUX_PLATFORM"} plan "$ROUX_RC_NAME" ;;
			build) ROUX_MENU_RUN "Building $ROUX_RC_NAME" build "$ROUX_RC_NAME" ;;
		esac
	done
	rm -f "$ROUX_RC_TEXT" "$ROUX_RC_TEXT.actions" "$ROUX_RC_TEXT.check"
}

ROUX_MENU_PICK_ROWS() {
	ROUX_MP_ROWS=$1
	ROUX_MP_TITLE=$2
	ROUX_MP_TEXT=$3
	ROUX_MP_IFS=$IFS
	IFS='
'
	set --
	for ROUX_MP_ROW in $ROUX_MP_ROWS; do
		set -- "$@" "${ROUX_MP_ROW%%	*}" "${ROUX_MP_ROW#*	}"
	done
	IFS=$ROUX_MP_IFS
	[ "$#" -gt 0 ] || { UI_MESSAGE "$ROUX_MP_TITLE" "There is nothing to show yet."; return 1; }
	UI_MENU "$ROUX_MP_TITLE" "$ROUX_MP_TEXT" "$@"
}

ROUX_MENU_DEVICES() {
	ROUX_MENU_LOGS
	while :; do
		ROUX_MV_PICK=$(ROUX_MENU_PICK_ROWS "$(ROUX_INFO device-rows)" "Devices" "Enter shows a device: its layout, boot sources, base kit and last image.") || return 0
		ROUX_MENU_DEVICE "$ROUX_MV_PICK"
	done
}

ROUX_MENU_DEVICE() {
	ROUX_DV_NAME=$1
	ROUX_DV_LOWER=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')
	ROUX_DV_TEXT=$ROUX_WORKSPACE/var/device.txt
	while :; do
		ROUX_MENU_ACTIONS=1 ROUX_INFO device "$ROUX_DV_NAME" >"$ROUX_DV_TEXT" 2>"$ROUX_DV_TEXT.actions" || return 0
		set --
		for ROUX_DV_ACTION in $(sed -n 's/^ACTIONS //p' "$ROUX_DV_TEXT.actions"); do
			case "$ROUX_DV_ACTION" in
				image) set -- "$@" image "Build its image" ;;
				boot) set -- "$@" boot "Build its kernel and boot parts" ;;
				unpack) set -- "$@" unpack "Unpack its base kit's boot partition to compare" ;;
			esac
		done

		ROUX_DV_PICK=$(UI_MENU_CONTEXT="device" UI_MENU "$ROUX_DV_NAME" "$(cat "$ROUX_DV_TEXT")" "$@") || break
		case "$ROUX_DV_PICK" in
			image) ROUX_MENU_RUN "Building the $ROUX_DV_NAME image" image "$ROUX_DV_NAME" ;;
			boot) ROUX_MENU_RUN "Building the $ROUX_DV_NAME boot parts" boot build "$ROUX_DV_LOWER" ;;
			unpack) ROUX_MENU_RUN "Unpacking the $ROUX_DV_NAME boot partition" boot unpack "$ROUX_DV_LOWER" ;;
		esac
	done
	rm -f "$ROUX_DV_TEXT" "$ROUX_DV_TEXT.actions"
}

ROUX_MENU_BOOT() {
	ROUX_MENU_LOGS
	while :; do
		ROUX_MB_ROWS=$(printf 'all\tBuild the boot parts of every device\n'; ROUX_BOOT_LIST | tail -n +3 | sed -E 's/^([^ ]+) +/\1\t/')
		ROUX_MB_PICK=$(ROUX_MENU_PICK_ROWS "$ROUX_MB_ROWS" "Boot and kernels" \
			"Sources in boot/: Allwinner device trees and boot packages around the vendor kernels, and Rockchip kernels built from source. Output goes to workspace/boot.") || return 0
		if [ "$ROUX_MB_PICK" = all ]; then
			ROUX_MENU_RUN "Building every device's boot parts" boot build all
			continue
		fi
		while :; do
			set -- build "Build the boot parts into workspace/boot/$ROUX_MB_PICK"
			[ ! -d "$ROUX_ROOT/images/base/$ROUX_MB_PICK" ] || set -- "$@" unpack "Unpack the base kit's boot partition to compare"

			ROUX_MB_DO=$(UI_MENU "$ROUX_MB_PICK" "$(ROUX_BOOT_SHOW "$ROUX_MB_PICK" 2>&1)" "$@") || break
			case "$ROUX_MB_DO" in
				build) ROUX_MENU_RUN "Building the $ROUX_MB_PICK boot parts" boot build "$ROUX_MB_PICK" ;;
				unpack) ROUX_MENU_RUN "Unpacking the $ROUX_MB_PICK boot partition" boot unpack "$ROUX_MB_PICK" ;;
			esac
		done
	done
}

ROUX_MENU_DISK_MEASURE() {
	UI_RUN_ACTION "Measuring disk use" sh -c '"$1" -a "$2" disk >"$3"' sh "$ROUX_ROOT/roux" "$ROUX_ARCH" "$1"
}

ROUX_MENU_DISK() {
	ROUX_MENU_LOGS
	ROUX_DK_TEXT=$ROUX_WORKSPACE/var/disk.txt
	if ! ROUX_INFO disk --cached >"$ROUX_DK_TEXT" 2>/dev/null; then
		ROUX_MENU_DISK_MEASURE "$ROUX_DK_TEXT" || return 0
	fi
	while :; do
		ROUX_DK_PICK=$(UI_MENU "Disk use and cleanup" "$(sed -n '/^Measured/p;/^WHERE/,/^Free space/p' "$ROUX_DK_TEXT" | grep -v '^-')" \
			measure "Measure again" \
			sources "Remove unused sources: $(awk '$1 == "sources" { print $3, $4 }' "$ROUX_DK_TEXT")" \
			builds "Remove finished build trees: $(awk '$1 == "builds" { print $3, $4 }' "$ROUX_DK_TEXT")" \
			orphans "Remove leftovers of removed recipes: $(awk '$1 == "orphans" { print $3, $4 }' "$ROUX_DK_TEXT")" \
			base "Remove joined base images: $(awk '$1 == "base" { print $3, $4 }' "$ROUX_DK_TEXT")") || break
		case "$ROUX_DK_PICK" in
			measure)
				ROUX_MENU_DISK_MEASURE "$ROUX_DK_TEXT" || break
				continue
				;;
		esac
		ROUX_INFO tidy "$ROUX_DK_PICK" >"$ROUX_DK_TEXT.list" 2>&1 || :
		UI_CONFIRM "Remove $ROUX_DK_PICK" "$(grep -v '^Measur' "$ROUX_DK_TEXT.list" | head -n 14 | grep -v '^Nothing was removed')\n\nRemove these?" || continue
		ROUX_MENU_RUN "Removing $ROUX_DK_PICK" tidy "$ROUX_DK_PICK" --yes
		ROUX_MENU_DISK_MEASURE "$ROUX_DK_TEXT" || break
	done
	rm -f "$ROUX_DK_TEXT" "$ROUX_DK_TEXT.list"
}

ROUX_MENU_HISTORY() {
	ROUX_MENU_LOGS
	while :; do
		ROUX_HS_PICK=$(UI_MENU_CONTEXT="history" UI_MENU "Build history" "Every package Roux builds is recorded in output/history.tsv." \
			recent "The latest builds" \
			failed "Packages failing now, to open their logs" \
			slow "The slowest packages") || return 0
		case "$ROUX_HS_PICK" in
			recent | slow) ROUX_MENU_SHOW "Build history" ROUX_INFO history "$ROUX_HS_PICK" ;;
			failed)
				ROUX_HS_LOG=$(ROUX_MENU_PICK_ROWS "$(ROUX_INFO failed-rows)" "Failing packages" "Enter opens the package's log.") || continue
				UI_TEXT_FILE "$ROUX_HS_LOG" "$ROUX_HS_LOG"
				;;
		esac
	done
}

ROUX_MENU_BASE() {
	while :; do
		ROUX_MB_PICK=$(UI_MENU_CONTEXT=base UI_MENU "Base images" "Kits in images/base hold each device's stock partitions before the rootfs." \
			list "List the base images and their parts" \
			probe "Inspect a stock card or image" \
			trial "Create a first-boot image with your rootfs" \
			rip "Rip a stock card or image for a new device") || return 0
		case "$ROUX_MB_PICK" in
			list) ROUX_MENU_SHOW "Base images" ROUX_BASE_LIST ;;
			probe | trial)
				ROUX_MB_SRC=$(UI_INPUT "Stock source" "Path to the stock disk image (probe also accepts a readable card)" "") || continue
				ROUX_MB_PART=$(UI_INPUT "Stock rootfs" "Partition number or label (leave empty to detect)" "") || continue
				if [ "$ROUX_MB_PICK" = probe ]; then
					ROUX_MENU_SHOW "Stock partition layout" ROUX_BASE probe "$ROUX_MB_SRC" ${ROUX_MB_PART:+"$ROUX_MB_PART"}
				else
					ROUX_MB_FS=$(UI_INPUT "Trial rootfs" "Roux rootfs directory or standalone ext4 image" "") || continue
					ROUX_MB_DEST=$(UI_INPUT "Trial image" "New output image path (includes stock userdata)" "") || continue
					ROUX_MENU_RUN "Creating first-boot image" base trial "$ROUX_MB_SRC" "$ROUX_MB_FS" "$ROUX_MB_DEST" ${ROUX_MB_PART:+"$ROUX_MB_PART"}
				fi ;;
			rip)
				ROUX_MB_DEVICE=$(UI_INPUT "Rip a stock card" "Name for the new device, such as gkd-bubble" "") || continue
				[ -n "$ROUX_MB_DEVICE" ] || continue
				ROUX_MB_SRC=$(UI_INPUT "Rip a stock card" "Card or image to read, such as /dev/sdd" "") || continue
				[ -n "$ROUX_MB_SRC" ] || continue
				ROUX_MENU_RUN "Ripping $ROUX_MB_DEVICE" base rip "$ROUX_MB_DEVICE" "$ROUX_MB_SRC"
				;;
		esac
	done
}

ROUX_MENU_FLASH() {
	ROUX_MENU_LOGS
	ROUX_MF_ROWS=$(python3 -I "$ROUX_ROOT/tools/flash.py" images "$ROUX_WORKSPACE/device" 2>/dev/null)
	if [ -z "$ROUX_MF_ROWS" ]; then
		UI_MESSAGE "Flash a card" "There are no images in $ROUX_WORKSPACE/device yet. Build one with Build device images first."
		return 0
	fi
	ROUX_MF_DEVICES=$(printf '%s\n' "$ROUX_MF_ROWS" | awk -F '\t' '
		!($1 in count) { order[++n] = $1; newest[$1] = $3 ", " $4 ", " $5 }
		{ count[$1]++ }
		END { for (i = 1; i <= n; i++) printf "%s\t%s%s\n", order[i], newest[order[i]], (count[order[i]] > 1 ? " (" count[order[i]] " images)" : "") }')
	ROUX_MF_DEVICE=$(ROUX_MENU_PICK_ROWS "$ROUX_MF_DEVICES" "Flash a card" "Which device? Only devices with a built image are listed.") || return 0
	ROUX_MF_IMAGES=$(printf '%s\n' "$ROUX_MF_ROWS" | awk -F '\t' -v device="$ROUX_MF_DEVICE" '$1 == device { n = split($2, path, "/"); printf "%s\t%s, %s, %s\n", path[n], $3, $4, $5 }')
	if [ "$(printf '%s\n' "$ROUX_MF_IMAGES" | wc -l)" -gt 1 ]; then
		ROUX_MF_IMAGE=$(ROUX_MENU_PICK_ROWS "$ROUX_MF_IMAGES" "Flash $ROUX_MF_DEVICE" "Which image? The newest is first.") || return 0
	else
		ROUX_MF_IMAGE=${ROUX_MF_IMAGES%%	*}
	fi
	ROUX_MF_IMAGE=$ROUX_WORKSPACE/device/$ROUX_MF_IMAGE
	ROUX_MF_SIZE=$(python3 -I "$ROUX_ROOT/tools/flash.py" size "$ROUX_MF_IMAGE" 2>/dev/null) || {
		UI_MESSAGE "Flash $ROUX_MF_DEVICE" "Could not read the size of $ROUX_MF_IMAGE."
		return 0
	}
	while :; do
		ROUX_MF_CARDS=$(python3 -I "$ROUX_ROOT/tools/flash.py" cards "$ROUX_MF_SIZE" 2>/dev/null)
		ROUX_MF_CARD=$(ROUX_MENU_PICK_ROWS "$(printf 'rescan\tLook for cards again\n%s' "$ROUX_MF_CARDS")" "Flash $ROUX_MF_DEVICE" \
			"Which card? Only removable, USB and SD disks that hold no host filesystem and fit the image ($(numfmt --to=iec-i --suffix=B "$ROUX_MF_SIZE" | sed 's/[KMGT]/ &/')) are listed.$([ -n "$ROUX_MF_CARDS" ] || printf '\n\nNo card found. Put one in the reader and choose Look for cards again.')") || return 0
		[ "$ROUX_MF_CARD" = rescan ] || break
	done
	ROUX_MF_INFO=$(python3 -I "$ROUX_ROOT/tools/flash.py" check "$ROUX_MF_CARD" "$ROUX_MF_SIZE" 2>&1) || {
		UI_MESSAGE "Flash $ROUX_MF_DEVICE" "$ROUX_MF_INFO"
		return 0
	}
	ROUX_MF_PARTS=$(printf '%s\n' "$ROUX_MF_INFO" | awk -F '\t' '$1 == "PART" { printf "  %s  %s  %s %s\\n", $2, $3, $4, $5 }')
	ROUX_MF_DISK=$(printf '%s\n' "$ROUX_MF_INFO" | awk -F '\t' '$1 == "DISK" { print $3 ", " $4 }')
	UI_CONFIRM "Flash $ROUX_MF_DEVICE" "Image: ${ROUX_MF_IMAGE##*/}\nCard: $ROUX_MF_CARD, $ROUX_MF_DISK\n${ROUX_MF_PARTS:+$ROUX_MF_PARTS}\nEverything on $ROUX_MF_CARD will be replaced. Flash it?" || return 0
	ROUX_MENU_RUN "Flashing $ROUX_MF_CARD" flash --yes "$ROUX_MF_IMAGE" "$ROUX_MF_CARD"
}

# Shows what each platform would build for these devices, with a time estimate, and asks to carry on.
ROUX_MENU_CONFIRM_PLAN() {
	ROUX_CP_BOOK=$1
	shift
	ROUX_CP_TEXT=
	for ROUX_CP_P in $(for ROUX_CP_D in "$@"; do ROUX_DEVICE_FIELD "$ROUX_CP_D" 1 | tr '[:upper:]' '[:lower:]'; done | sort -u); do
		ROUX_CP_LINE=$("$ROUX_ROOT/roux" -a "$ROUX_ARCH" -p "$ROUX_CP_P" plan --summary "@$ROUX_CP_BOOK" 2>&1 | tail -n 1)
		ROUX_CP_TEXT="$ROUX_CP_TEXT$ROUX_CP_P: $ROUX_CP_LINE\n"
	done
	UI_CONFIRM "Build $# image$([ "$#" -eq 1 ] || echo s)" "${ROUX_CP_TEXT}\nEach image then takes a few minutes. Carry on?"
}

ROUX_MENU_DO() {
	case "$1" in
		image | release)
			ROUX_MN_DEVICES=$(ROUX_MENU_PICK_DEVICES "Which devices?")
			[ -n "${ROUX_MN_DEVICES% }" ] || return 0
			ROUX_MCP_TITLE="Which cookbook?"
			ROUX_MN_BOOK=$(ROUX_MENU_COOKBOOK_PICK) || return 0
			ROUX_MENU_CONFIRM_PLAN "$ROUX_MN_BOOK" $ROUX_MN_DEVICES || return 0
			if [ "$1" = image ]; then
				ROUX_MENU_RUN "Building images" image --cookbook "$ROUX_MN_BOOK" $ROUX_MN_DEVICES
			else
				ROUX_MENU_RUN "Building release images" release --cookbook "$ROUX_MN_BOOK" $ROUX_MN_DEVICES
			fi
			;;
		set)
			ROUX_MN_SET=$(ROUX_MENU_SET "Which set?") || return 0
			ROUX_MENU_RUN "Building $ROUX_MN_SET" rootfs "$ROUX_MN_SET"
			;;
		overlay)
			ROUX_MN_SET=$(ROUX_MENU_SET "Overlay of which set?") || return 0
			ROUX_MENU_RUN "Building the $ROUX_MN_SET overlay" overlay "$ROUX_MN_SET"
			;;
		cookbooks) ROUX_MENU_COOKBOOKS ;;
		flash) ROUX_MENU_FLASH ;;
		toolchain) ROUX_MENU_RUN "Building the toolchain" toolchain ;;
		devices) ROUX_MENU_DEVICES ;;
		base) ROUX_MENU_BASE ;;
		boot) ROUX_MENU_BOOT ;;
		health) ROUX_MENU_SHOW "Health check" ROUX_INFO health ;;
		disk) ROUX_MENU_DISK ;;
		history) ROUX_MENU_HISTORY ;;
		repos)
			ROUX_MENU_REPO_FOLDER || return 0
			ROUX_MENU_RUN "Updating the repositories" repos
			;;
		setup)
			ROUX_MENU_REPO_FOLDER || return 0
			ROUX_MENU_LOGS
			if UI_RUN_ACTION "Setting up this workstation" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" setup; then
				UI_MESSAGE "This workstation is ready" "Roux checked this machine, built its own tools and fetched the MustardOS repositories in $UI_ELAPSED.\n\nNext, choose Build device images in the main menu. The first image also builds the cross toolchain and every package it needs, which takes a while; later builds reuse them.\n\nLog: $UI_ACTION_LOG"
			fi
			;;
		retry) ROUX_MENU_RUN "Retrying last failed build" retry ;;
		recipes) ROUX_MENU_RECIPES; ROUX_MENU_TOAST ;;
		updates)
			(
				UI_TOAST_BUSY=1
				export UI_TOAST_BUSY
				ROUX_MENU_PACKAGE_UPDATES
			)
			ROUX_MENU_TOAST
			;;
		target) ROUX_MENU_TARGET ;;
		settings) ROUX_MENU_SETTINGS ;;
	esac
}

ROUX_MENU_REPO_FOLDER() {
	[ -z "$ROUX_REPO_CHOSEN" ] || return 0
	if ! ROUX_REPO_FOUND; then
		ROUX_MRF=$(UI_INPUT "MustardOS repositories" "Folder to keep frontend, internal and language in, as git repositories" "$ROUX_REPO_ROOT") || return 1
		[ -z "$ROUX_MRF" ] || ROUX_REPO_ROOT=$(realpath -m -- "$ROUX_MRF")
	fi
	ROUX_LOCAL_SET ROUX_REPO_ROOT "$ROUX_REPO_ROOT"
	ROUX_REPO_CHOSEN=1
	export ROUX_REPO_ROOT ROUX_REPO_CHOSEN
}

ROUX_MENU_READY() {
	[ -f "$ROUX_OUT/stamp/host-tools" ] || return 1
	[ -n "$ROUX_REPO_ROOT" ] || return 1
	! sed -e 's/#.*//' "$ROUX_ROOT/config/repos.list" | while read -r ROUX_RD_NAME ROUX_RD_URL; do
		[ -z "$ROUX_RD_NAME" ] || [ -d "$ROUX_REPO_ROOT/$ROUX_RD_NAME/.git" ] || { echo missing; break; }
	done | grep -q missing
}

ROUX_MENU_GROUP() {
	ROUX_MG_TITLE=$1
	ROUX_MG_TEXT=$2
	shift 2
	while :; do
		ROUX_MG=$(UI_MENU_CONTEXT="$ROUX_MG_TITLE" UI_MENU "Roux › $ROUX_MG_TITLE" "$ROUX_MG_TEXT" "$@") || return 0
		ROUX_MENU_DO "$ROUX_MG"
	done
}

ROUX_MENU() {
	UI_DISK_PATH=$ROUX_OUT_ROOT
	UI_TOAST_FILE=$ROUX_WORKSPACE/var/updates.toast
	UI_TOAST_ACTION=ROUX_MENU_PACKAGE_UPDATES
	export UI_DISK_PATH UI_TOAST_FILE UI_TOAST_ACTION
	mkdir -p "$ROUX_WORKSPACE/var"
	ROUX_MENU_TOAST
	while :; do
		ROUX_MN_TARGET="Building for $ROUX_ARCH${ROUX_PLATFORM:+, platform $ROUX_PLATFORM}; Settings > Architecture and platform changes it."
		if ROUX_MENU_READY; then
			set -- image "Build device images" flash "Flash an image to a card"
		else
			ROUX_MN_TARGET="New here? Start with Get started: it checks this machine, builds Roux's own tools and fetches the MustardOS repositories.\n$ROUX_MN_TARGET"
			set -- setup "Get started: set up this workstation" image "Build device images" flash "Flash an image to a card"
		fi
		ROUX_MN=$(UI_MENU_CONTEXT=root UI_TUI root-menu "Roux" "$ROUX_MN_TARGET" "$@" \
			updates "Package updates" \
			packages "Recipes, cookbooks, sets and overlays" \
			system "Toolchain, base images, boot and kernels, release images" \
			info "Devices, health, disk use, build history" \
			settings "Builder settings, architecture and platform, repositories" \
			quit "Quit") || return 0
		case "$ROUX_MN" in
			packages)
				ROUX_MENU_GROUP "Packages" "Recipes build the packages; cookbooks and sets pick which go into an image." \
					recipes "Recipes" \
					retry "Retry last failed package build" \
					cookbooks "Cookbooks" \
					set "Build a package set" \
					overlay "Build an overlay"
				;;
			system)
				ROUX_MENU_GROUP "System" "The parts underneath every image, and full release builds." \
					release "Build, verify and shrink release images" \
					toolchain "Build the cross toolchain" \
					base "Base images" \
					boot "Boot and kernels"
				;;
			info)
				ROUX_MENU_GROUP "Information" "What Roux knows about devices, this machine and past builds." \
					devices "Devices" \
					health "Health check" \
					disk "Disk use and cleanup" \
					history "Build history"
				;;
			settings)
				ROUX_MENU_GROUP "Settings" "How and for what Roux builds." \
					setup "Set up this workstation" \
					settings "Builder settings" \
					target "Architecture and platform" \
					repos "Update the MustardOS repositories"
				;;
			quit) return 0 ;;
			*) ROUX_MENU_DO "$ROUX_MN" ;;
		esac
	done
}
