#!/bin/sh

ROUX_MENU_LOGS() {
	UI_LOG_ROOT=$ROUX_WORKSPACE/log/roux
	UI_FROM_MENU=1
	mkdir -p "$UI_LOG_ROOT" "$ROUX_WORKSPACE/var"
}

ROUX_MENU_RUN() {
	ROUX_MR_TITLE=$1
	shift
	[ "${ROUX_MENU_LATER:-}" != yes ] || { ROUX_MENU_QUEUE_ADD ${ROUX_PLATFORM:+-p "$ROUX_PLATFORM"} "$@"; return 0; }
	ROUX_MENU_LOGS
	if UI_RUN_ACTION "$ROUX_MR_TITLE" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" ${ROUX_PLATFORM:+-p "$ROUX_PLATFORM"} "$@"; then
		UI_MESSAGE "$ROUX_MR_TITLE" "Finished in $UI_ELAPSED.\n\n$(ROUX_MENU_TROPHIES)Log: $UI_ACTION_LOG"
	fi
	return 0
}

ROUX_MENU_TROPHIES() {
	[ "$ROUX_TROPHIES" = yes ] || return 0
	ROUX_MT_NEW=$(ROUX_RECORDS new 2>/dev/null) || return 0
	[ -z "$ROUX_MT_NEW" ] || printf '%s\n\n' "$ROUX_MT_NEW"
}

ROUX_MENU_SURPRISE() {
	while :; do
		ROUX_MS_CORE=$(ROUX_SURPRISE_ME --name) || return 0
		ROUX_MS_PICK=$(UI_MENU_CONTEXT=surprise UI_MENU "Surprise me" "$(ROUX_SURPRISE_ME --core "$ROUX_MS_CORE")" \
			build "Build it" \
			again "Pick another") || return 0
		[ "$ROUX_MS_PICK" = again ] || { ROUX_MENU_RUN "Building libretro-$ROUX_MS_CORE" build "libretro-$ROUX_MS_CORE"; return 0; }
	done
}

ROUX_MENU_CHANGES() {
	ROUX_MCH=$(ROUX_MENU_PICK_ROWS "$(python3 -I "$ROUX_ROOT/lib/image/changes.py" "$ROUX_WORKSPACE/manifest" --devices)" "What changed between images" "Compares a device's last two images.") || return 0
	ROUX_MENU_PAGE "What changed in $ROUX_MCH" python3 -I "$ROUX_ROOT/lib/image/changes.py" "$ROUX_WORKSPACE/manifest" "$ROUX_MCH"
}

ROUX_MENU_IMAGES() {
	[ "${ROUX_MENU_LATER:-}" != yes ] || { ROUX_MENU_QUEUE_ADD image --cookbook "$2" $3; return 0; }
	ROUX_MENU_LOGS
	UI_RUN_ACTION "$1" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" image --cookbook "$2" $3 || return 0
	[ "$UI_ACTION_RESULT" = 0 ] || return 0
	! UI_CONFIRM "Your images are ready" "Finished in $UI_ELAPSED. The images are in $ROUX_WORKSPACE/device.\n\nFlash one to a card now?" || ROUX_MENU_FLASH
}

ROUX_MENU_SHOW() {
	ROUX_MENU_READ top "$@"
}

ROUX_MENU_PAGE() {
	ROUX_COLOUR=1
	export ROUX_COLOUR
	ROUX_MENU_READ page "$@"
	unset ROUX_COLOUR
}

ROUX_MENU_READ() {
	ROUX_MENU_LOGS
	ROUX_MS_KIND=$1
	shift
	ROUX_MS_TITLE=$1
	shift
	printf '\033[H\033[2J\n  \033[1m%s\033[0m\n\n  Working, this can take a few seconds...\n' "$ROUX_MS_TITLE" >/dev/tty 2>/dev/null || :
	"$@" >"$ROUX_WORKSPACE/var/menu.txt" 2>&1 || :
	UI_TEXT_FILE "$ROUX_MS_TITLE" "$ROUX_WORKSPACE/var/menu.txt" "$ROUX_MS_KIND"
	rm -f "$ROUX_WORKSPACE/var/menu.txt"
}

ROUX_MENU_PICK_DEVICES() {
	ROUX_MPD_TITLE=$1
	ROUX_MPD_LAST=" $(cat "$ROUX_ROOT/.state/devices" 2>/dev/null || :) "
	set --
	ROUX_MPD_ROWS=$(ROUX_INFO device-rows | awk -F '\t' '{ n = split($2, f, /  +/); d = f[1]; for (i = 2; i <= n; i++) d = d ", " f[i]; print $1 "\t" d }')
	ROUX_MPD_IFS=$IFS
	IFS='
'
	for ROUX_MPD_ROW in $ROUX_MPD_ROWS; do
		ROUX_MPD_ON=off
		case "$ROUX_MPD_LAST" in *" ${ROUX_MPD_ROW%%	*} "*) ROUX_MPD_ON=on ;; esac
		set -- "$@" "${ROUX_MPD_ROW%%	*}" "${ROUX_MPD_ROW#*	}" "$ROUX_MPD_ON"
	done
	IFS=$ROUX_MPD_IFS
	ROUX_MPD_PICKS=$(UI_CHECKLIST "$ROUX_MPD_TITLE" "Each ticked device gets its own image. Devices on one platform share their packages, so ticking more of them adds little time. Your last choice is already ticked." "$@" | tr '\n' ' ')
	[ -z "${ROUX_MPD_PICKS% }" ] || printf '%s\n' "${ROUX_MPD_PICKS% }" >"$ROUX_ROOT/.state/devices"
	printf '%s' "$ROUX_MPD_PICKS"
}

ROUX_MENU_TOAST() {
	python3 -I "$ROUX_ROOT/lib/build/recipes.py" toast "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" \
		>"$UI_TOAST_FILE.new" 2>/dev/null || : >"$UI_TOAST_FILE.new"
	mv -f "$UI_TOAST_FILE.new" "$UI_TOAST_FILE"
}

ROUX_MENU_PACKAGE_UPDATES() {
	ROUX_MENU_LOGS
	ROUX_PU_REPORT=$ROUX_WORKSPACE/var/updates.txt
	while :; do
		ROUX_MENU_TOAST
		ROUX_PU_ROWS=$(python3 -I "$ROUX_ROOT/lib/build/recipes.py" pending "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" 2>/dev/null)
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
	ROUX_MCR_ON=${4:-}
	ROUX_MCR_ROWS=$(ROUX_COOKBOOK rows "$1" ${ROUX_MCR_ON:+"$ROUX_MCR_ON"}) || return 1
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
	ROUX_MCR_SELECTION=$(UI_CHECKLIST "Cookbook $ROUX_MCR_NAME${ROUX_MCR_ON:+ on $ROUX_MCR_ON}" "Tick the emulators, applications and libretro cores to build${ROUX_MCR_ON:+ for $ROUX_MCR_ON only}. The MustardOS system is always included, and what the ticked packages need is added. / filters, such as gambatte." "$@") || return 1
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

ROUX_MENU_COOKBOOK_PLATFORMS() {
	while :; do
		set --
		ROUX_MCF_ROWS=$(ROUX_COOKBOOK platforms "$ROUX_MC") || return 0
		ROUX_MCF_IFS=$IFS
		IFS='
'
		for ROUX_MCF_ROW in $ROUX_MCF_ROWS; do
			ROUX_MCF_NAME=${ROUX_MCF_ROW%%	*}
			ROUX_MCF_DEVICES=$(ROUX_PLATFORM_DEVICES "$ROUX_MCF_NAME")
			set -- "$@" "$ROUX_MCF_NAME" "${ROUX_MCF_ROW##*	}${ROUX_MCF_DEVICES:+ · $ROUX_MCF_DEVICES}"
		done
		IFS=$ROUX_MCF_IFS
		ROUX_MCF=$(UI_MENU "Platforms of $ROUX_MC" "Which platform gets different packages? The others keep the cookbook's own." "$@") || return 0
		ROUX_MCF_DO=edit
		case "$(printf '%s\n' "$ROUX_MCF_ROWS" | sed -n "s/^$ROUX_MCF	//p")" in
			changed*)
				ROUX_MCF_DO=$(UI_MENU "$ROUX_MC on $ROUX_MCF" "$(ROUX_COOKBOOK platform "$ROUX_MC" "$ROUX_MCF" | sed 1d | sed 's/^ *//' | paste -sd ',' | sed 's/,/, /g')" \
					edit "Change its packages" \
					reset "Use the cookbook's own packages") || continue
				;;
		esac
		case "$ROUX_MCF_DO" in
			edit)
				ROUX_MCF_PICKS=$(ROUX_MENU_COOKBOOK_ROWS "$ROUX_MC" kept "$ROUX_MC" "$ROUX_MCF") || continue
				if [ -z "${ROUX_MCF_PICKS% }" ]; then
					UI_MESSAGE "$ROUX_MC on $ROUX_MCF" "Nothing was ticked, so the cookbook was not saved."
					continue
				fi
				# shellcheck disable=SC2086
				ROUX_MENU_SHOW "$ROUX_MC on $ROUX_MCF" ROUX_COOKBOOK platform "$ROUX_MC" "$ROUX_MCF" --only $ROUX_MCF_PICKS
				;;
			reset) ROUX_MENU_SHOW "$ROUX_MC on $ROUX_MCF" ROUX_COOKBOOK platform "$ROUX_MC" "$ROUX_MCF" --reset ;;
		esac
	done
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
		ROUX_MC=$(UI_MENU "Cookbooks" "A cookbook picks the emulators, applications and libretro cores an image carries, such as a single core to test. Cookbooks live in packages/cookbooks/*.list." "$@") || return 0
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
				platform "Change its packages for one platform" \
				image "Build device images from it" \
				remove "Delete it") || break
			case "$ROUX_MCA" in
				show) ROUX_MENU_SHOW "Cookbook $ROUX_MC" ROUX_COOKBOOK show "$ROUX_MC" ;;
				edit) ROUX_MENU_COOKBOOK_SAVE "$ROUX_MC" "$ROUX_MC" kept || : ;;
				platform) ROUX_MENU_COOKBOOK_PLATFORMS ;;
				image)
					ROUX_MC_DEVICES=$(ROUX_MENU_PICK_DEVICES "Which devices?")
					[ -z "${ROUX_MC_DEVICES% }" ] || ROUX_MENU_IMAGES "Building $ROUX_MC images" "$ROUX_MC" "$ROUX_MC_DEVICES"
					;;
				remove)
					if UI_CONFIRM "Cookbook $ROUX_MC" "Delete packages/cookbooks/$ROUX_MC.list? Built packages are kept."; then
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
	for ROUX_MS_FILE in "$ROUX_ROOT"/packages/sets/*.list; do
		[ -f "$ROUX_MS_FILE" ] || continue
		ROUX_MS_NAME=$(basename "$ROUX_MS_FILE" .list)
		set -- "$@" "$ROUX_MS_NAME" "$(grep -cv '^[[:space:]]*\(#\|$\)' "$ROUX_MS_FILE") entries"
	done
	UI_MENU "$1" "Sets live in packages/sets/*.list." "$@"
}

ROUX_PLATFORM_DEVICES() {
	ROUX_DEVICE_ROWS | awk -F '|' -v p="$1" 'tolower($1)==p {printf "%s%s", sep,$2; sep=", "}'
}

ROUX_MENU_TARGET() {
	set --
	for ROUX_MT_FILE in "$ROUX_ROOT"/device/platform/*/platform.conf; do
		ROUX_MT_NAME=$(basename "$ROUX_MT_FILE" .conf)
		ROUX_MT_DEVICES=$(ROUX_PLATFORM_DEVICES "$ROUX_MT_NAME")
		ROUX_MT_DESC="$(sed -n 's/^ROUX_ARCH=//p' "$ROUX_MT_FILE")${ROUX_MT_DEVICES:+ · $ROUX_MT_DEVICES}"
		[ "$ROUX_MT_NAME" != "$ROUX_PLATFORM" ] || ROUX_MT_DESC="in use · $ROUX_MT_DESC"
		set -- "$@" "$ROUX_MT_NAME" "$ROUX_MT_DESC"
	done
	for ROUX_MT_FILE in "$ROUX_ROOT"/config/arch/*.conf; do
		ROUX_MT_NAME=$(basename "$ROUX_MT_FILE" .conf)
		ROUX_MT_DESC="architecture only, no platform"
		[ -n "$ROUX_PLATFORM" ] || [ "$ROUX_MT_NAME" != "$ROUX_ARCH" ] || ROUX_MT_DESC="in use · $ROUX_MT_DESC"
		set -- "$@" "$ROUX_MT_NAME" "$ROUX_MT_DESC"
	done
	ROUX_MT_PICK=$(UI_MENU "Architecture and platform" "Choose the platform listed beside your device. Choose an architecture alone for a generic package build." "$@") || return 0
	if [ -f "$ROUX_ROOT/device/platform/$ROUX_MT_PICK/platform.conf" ]; then
		ROUX_PLATFORM=$ROUX_MT_PICK
		ROUX_ARCH=$(sed -n 's/^ROUX_ARCH=//p' "$ROUX_ROOT/device/platform/$ROUX_PLATFORM/platform.conf")
	else
		ROUX_ARCH=$ROUX_MT_PICK
		ROUX_PLATFORM=
	fi
	ROUX_LOCAL_SET ROUX_MENU_ARCH "$ROUX_ARCH"
	ROUX_LOCAL_SET ROUX_MENU_PLATFORM "$ROUX_PLATFORM"
}

ROUX_LOCAL_SET() {
	ROUX_SAVE_SETTING "$ROUX_ROOT" "$1" "$2"
}

ROUX_MENU_RECIPES() {
	ROUX_MENU_LOGS
	ROUX_MR_GROUP=
	while :; do
		set -- :create "Create recipe" :category "Category: ${ROUX_MR_GROUP:-all}"
		ROUX_MR_ROWS=$(python3 -I "$ROUX_ROOT/lib/build/recipes.py" rows "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" "$ROUX_MR_GROUP")
		ROUX_MR_IFS=$IFS
		IFS='
'
		for ROUX_MR_ROW in $ROUX_MR_ROWS; do
			set -- "$@" "${ROUX_MR_ROW%%	*}" "${ROUX_MR_ROW#*	}"
		done
		IFS=$ROUX_MR_IFS
		ROUX_MR_PICK=$(UI_MENU "Recipes" "Enter shows a recipe, / filters by name, version, group or update." "$@") || return 0
		case "$ROUX_MR_PICK" in
			:create) ROUX_NEW_PACKAGE ;;
			:category)
				set -- :all "All recipes"
				for ROUX_MR_DIR in "$ROUX_ROOT"/packages/recipes/*; do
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
		ROUX_MENU_ACTIONS=1 python3 -I "$ROUX_ROOT/lib/build/recipes.py" show "$ROUX_RECIPE_CACHE" "$ROUX_OUT_ROOT/updates.json" "$ROUX_RC_NAME" \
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
			image) ROUX_MENU_IMAGES "Building the $ROUX_DV_NAME image" "$ROUX_IMAGE_COOKBOOK" "$ROUX_DV_NAME" ;;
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
			[ ! -d "$ROUX_ROOT/device/$ROUX_MB_PICK/base" ] || set -- "$@" unpack "Unpack the base kit's boot partition to compare"

			ROUX_MB_DO=$(UI_MENU "$ROUX_MB_PICK" "$(ROUX_BOOT_SHOW "$ROUX_MB_PICK" 2>&1)" "$@") || break
			case "$ROUX_MB_DO" in
				build) ROUX_MENU_RUN "Building the $ROUX_MB_PICK boot parts" boot build "$ROUX_MB_PICK" ;;
				unpack) ROUX_MENU_RUN "Unpacking the $ROUX_MB_PICK boot partition" boot unpack "$ROUX_MB_PICK" ;;
			esac
		done
	done
}

ROUX_MENU_VM() {
	ROUX_MENU_LOGS
	while :; do
		set -- check "Check for a newer Debian" update "Update Debian"
		[ ! -f "$ROUX_WORKSPACE/vm/previous.list" ] || set -- "$@" undo "Go back to the Debian before"
		[ ! -d "$ROUX_WORKSPACE/vm/root" ] || set -- "$@" reset "Set it up afresh"
		ROUX_MDB=$(UI_MENU_CONTEXT=vm UI_MENU "Roux's VM" "$(ROUX_VM_COMMAND 2>&1)" "$@") || return 0
		case "$ROUX_MDB" in
			check) ROUX_MENU_SHOW "Debian versions" ROUX_VM_TOOL check ;;
			update) ROUX_MENU_RUN "Updating Debian" vm update ;;
			undo) ROUX_MENU_RUN "Going back to the Debian before" vm undo ;;
			reset) ! UI_CONFIRM "Set up the VM afresh" "Remove Roux's VM? The next build sets it up again, which takes about a minute." || ROUX_MENU_RUN "Removing the VM" vm reset ;;
		esac
	done
}

ROUX_MENU_EMULATION() {
	ROUX_MCP_TITLE="Which cookbook to run in QEMU?"
	ROUX_MEM_BOOK=$(ROUX_MENU_COOKBOOK_PICK) || return 0
	ROUX_MEM_DIR=$(ROUX_EMU_DIR "$ROUX_MEM_BOOK")
	while :; do
		if [ -f "$ROUX_MEM_DIR/rootfs.img" ]; then
			set -- run "Start MustardOS in a QEMU window" build "Rebuild the QEMU disks"
		else
			set -- build "Build the QEMU disks"
		fi
		[ ! -f "$ROUX_MEM_DIR/userdata.img" ] || set -- "$@" reset "Replace the ROMS disk with a blank one"
		set -- "$@" settings "Emulation settings" show "Disks, ports and console log"
		ROUX_MEM_DO=$(UI_MENU "Emulation" "Runs the $ROUX_MEM_BOOK cookbook as x86_64 MustardOS in QEMU on this PC, for testing without a device." "$@") || return 0
		case "$ROUX_MEM_DO" in
			build) ROUX_MENU_RUN "Building the QEMU disks for $ROUX_MEM_BOOK" emulate build "$ROUX_MEM_BOOK" ;;
			run)
				if ROUX_EMU_RUNNING "$ROUX_MEM_DIR"; then
					UI_MESSAGE "Emulation" "QEMU is already running $ROUX_MEM_BOOK."
					continue
				fi
				ROUX_KEEP=1 setsid "$ROUX_ROOT/roux" emulate run "$ROUX_MEM_BOOK" >"$ROUX_MEM_DIR/qemu.log" 2>&1 </dev/null &
				UI_MESSAGE "Emulation" "MustardOS is starting in its own QEMU window. Close that window to stop it.\n\nSSH: ssh -p $ROUX_QEMU_SSH_PORT root@127.0.0.1\nConsole log: $ROUX_MEM_DIR/console.log\nQEMU log: $ROUX_MEM_DIR/qemu.log"
				;;
			reset)
				UI_CONFIRM "Replace the ROMS disk" "This deletes everything on the $ROUX_MEM_BOOK ROMS disk, as flashing a card would. MustardOS sets it up again on the next start." || continue
				ROUX_MENU_RUN "Replacing the ROMS disk" emulate reset "$ROUX_MEM_BOOK"
				;;
			settings) ROUX_MS_PICK=Emulation; ROUX_MENU_SETTING_SECTION ;;
			show) ROUX_MENU_SHOW "Emulation" ROUX_EMU_SHOW "$ROUX_MEM_BOOK" ;;
		esac
	done
}

ROUX_MENU_DISK_MEASURE() {
	UI_RUN_ACTION "Measuring disk use" "$ROUX_ROOT/roux" -a "$ROUX_ARCH" disk && ROUX_INFO disk --cached >"$1" 2>/dev/null
}

ROUX_MENU_DISK_TIDY() {
	ROUX_MDT_ROW=$(awk -v k="$1" '$1 == k && $2 > 0 { print $3, $4 }' "$ROUX_DK_TEXT")
	[ -z "$ROUX_MDT_ROW" ] || printf '%s\t%s: %s\n' "$1" "$2" "$ROUX_MDT_ROW"
}

ROUX_MENU_DISK() {
	ROUX_MENU_LOGS
	ROUX_DK_TEXT=$ROUX_WORKSPACE/var/disk.txt
	if ! ROUX_INFO disk --cached >"$ROUX_DK_TEXT" 2>/dev/null; then
		ROUX_MENU_DISK_MEASURE "$ROUX_DK_TEXT" || return 0
	elif [ -n "$(find "$ROUX_OUT_ROOT/disk.json" -mmin +$((${ROUX_DISK_REPORT_DAYS:-3} * 1440)) 2>/dev/null)" ] &&
		UI_CONFIRM "Disk use and cleanup" "$(sed -n 1p "$ROUX_DK_TEXT"). Measure again now?"; then
		ROUX_MENU_DISK_MEASURE "$ROUX_DK_TEXT" || return 0
	fi
	while :; do
		ROUX_DK_ROWS=$(printf 'measure\tMeasure again\n'
			ROUX_MENU_DISK_TIDY sources "Remove unused sources"
			ROUX_MENU_DISK_TIDY builds "Remove finished build trees"
			ROUX_MENU_DISK_TIDY orphans "Remove leftovers of removed recipes"
			ROUX_MENU_DISK_TIDY base "Remove joined base images")
		ROUX_DK_PICK=$(ROUX_MENU_PICK_ROWS "$ROUX_DK_ROWS" "Disk use and cleanup" "$(sed -n '/^Measured/p;/^WHERE/,/^Free space/p' "$ROUX_DK_TEXT" | grep -v '^-')") || break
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
			explain "Why the latest failure happened, and what to try" \
			recent "The latest builds" \
			failed "Packages failing now, to open their logs" \
			slow "The slowest packages") || return 0
		case "$ROUX_HS_PICK" in
			explain) ROUX_MENU_PAGE "What went wrong" python3 -I "$ROUX_ROOT/lib/build/explain.py" "$ROUX_OUT_ROOT" ;;
			recent | slow) ROUX_MENU_SHOW "Build history" ROUX_INFO history "$ROUX_HS_PICK" ;;
			failed)
				ROUX_HS_LOG=$(ROUX_MENU_PICK_ROWS "$(ROUX_INFO failed-rows)" "Failing packages" "Enter opens the package's log.") || continue
				UI_TEXT_FILE "$ROUX_HS_LOG" "$ROUX_HS_LOG"
				;;
		esac
	done
}

ROUX_MENU_PAST_RUNS() {
	ROUX_MENU_LOGS
	while :; do
		set --
		for ROUX_PR_LOG in $(find "$UI_LOG_ROOT" -maxdepth 1 -type f -name '*.log' -printf '%f\n' | LC_ALL=C sort -r); do
			ROUX_PR_END=$(tail -n 1 "$UI_LOG_ROOT/$ROUX_PR_LOG")
			case "$ROUX_PR_END" in
				Finished:*'(exit 0,'*) ROUX_PR_END="done in ${ROUX_PR_END##*took }" ROUX_PR_END=${ROUX_PR_END%)} ;;
				Finished:*) ROUX_PR_END="failed after ${ROUX_PR_END##*took }" ROUX_PR_END=${ROUX_PR_END%)} ;;
				Cancelled:*) ROUX_PR_END=cancelled ;;
				*) ROUX_PR_END="did not finish" ;;
			esac
			set -- "$@" "$ROUX_PR_LOG" "$(head -n 1 "$UI_LOG_ROOT/$ROUX_PR_LOG"), $ROUX_PR_END"
		done
		[ $# -gt 0 ] || { UI_MESSAGE "Past runs" "Nothing has run from the menu yet."; return 0; }
		ROUX_PR_LOG=$(UI_MENU "Past runs" "Pick one to read its full log. Roux keeps the last $UI_LOG_KEEP." "$@") || return 0
		ROUX_PR_AT=top
		tail -n 1 "$UI_LOG_ROOT/$ROUX_PR_LOG" | grep -q 'exit [1-9]' && ROUX_PR_AT=error
		UI_TEXT_FILE "$ROUX_PR_LOG" "$UI_LOG_ROOT/$ROUX_PR_LOG" "$ROUX_PR_AT"
	done
}

ROUX_MENU_BASE() {
	while :; do
		ROUX_MB_PICK=$(UI_MENU_CONTEXT=base UI_MENU "Base images" "Kits in device/<device>/base hold each device's stock partitions before the rootfs." \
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
	ROUX_MF_ROWS=$(python3 -I "$ROUX_ROOT/lib/image/flash.py" images "$ROUX_WORKSPACE/device" 2>/dev/null || :)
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
	ROUX_MF_SIZE=$(python3 -I "$ROUX_ROOT/lib/image/flash.py" size "$ROUX_MF_IMAGE" 2>/dev/null) || {
		UI_MESSAGE "Flash $ROUX_MF_DEVICE" "Could not read the size of $ROUX_MF_IMAGE."
		return 0
	}
	while :; do
		ROUX_MF_CARDS=$(python3 -I "$ROUX_ROOT/lib/image/flash.py" cards "$ROUX_MF_SIZE" 2>/dev/null || :)
		ROUX_MF_CARD=$(ROUX_MENU_PICK_ROWS "$(printf 'rescan\tLook for cards again\n%s' "$ROUX_MF_CARDS")" "Flash $ROUX_MF_DEVICE" \
			"Which card? Only removable, USB and SD disks that hold no host filesystem and fit the image ($(numfmt --to=iec-i --suffix=B "$ROUX_MF_SIZE" | sed 's/[KMGT]/ &/')) are listed.$([ -n "$ROUX_MF_CARDS" ] || printf '\n\nNo card found. Put one in the reader and choose Look for cards again.')") || return 0
		[ "$ROUX_MF_CARD" = rescan ] || break
	done
	ROUX_MF_INFO=$(python3 -I "$ROUX_ROOT/lib/image/flash.py" check "$ROUX_MF_CARD" "$ROUX_MF_SIZE" 2>&1) || {
		UI_MESSAGE "Flash $ROUX_MF_DEVICE" "$ROUX_MF_INFO"
		return 0
	}
	ROUX_MF_PARTS=$(printf '%s\n' "$ROUX_MF_INFO" | awk -F '\t' '$1 == "PART" { printf "  %s  %s  %s %s\\n", $2, $3, $4, $5 }')
	ROUX_MF_DISK=$(printf '%s\n' "$ROUX_MF_INFO" | awk -F '\t' '$1 == "DISK" { print $3 ", " $4 }')
	UI_CONFIRM "Flash $ROUX_MF_DEVICE" "Image: ${ROUX_MF_IMAGE##*/}\nCard: $ROUX_MF_CARD, $ROUX_MF_DISK\n${ROUX_MF_PARTS:+$ROUX_MF_PARTS}\nEverything on $ROUX_MF_CARD will be replaced. Flash it?" || return 0
	ROUX_MENU_RUN "Flashing $ROUX_MF_CARD" flash --yes "$ROUX_MF_IMAGE" "$ROUX_MF_CARD"
}

ROUX_MENU_CONFIRM_PLAN() {
	ROUX_CP_BOOK=$1
	shift
	ROUX_CP_TEXT=
	for ROUX_CP_P in $(for ROUX_CP_D in "$@"; do ROUX_DEVICE_FIELD "$ROUX_CP_D" 1 | tr '[:upper:]' '[:lower:]'; done | sort -u); do
		ROUX_CP_LINE=$("$ROUX_ROOT/roux" -a "$ROUX_ARCH" -p "$ROUX_CP_P" plan --summary "@$ROUX_CP_BOOK" 2>&1 | tail -n 1)
		ROUX_CP_TEXT="$ROUX_CP_TEXT$ROUX_CP_P: $ROUX_CP_LINE\n"
	done
	(
		ROUX_IO_COOKBOOK=$ROUX_CP_BOOK
		ROUX_RELEASE_LOAD
		ROUX_IMAGE_SPACE "$@"
	) && ROUX_CP_TEXT="$ROUX_CP_TEXT\nDisk space is short for this many images. Information > Disk use and cleanup shows what can be removed.\n"
	UI_MENU_CONTEXT=plan UI_MENU "Build $# image$([ "$#" -eq 1 ] || echo s)" "${ROUX_CP_TEXT}\nEach image then takes a few minutes." \
		now "Build now" \
		later "Add to the queue"
}

ROUX_MENU_DO() {
	case "$1" in
		image | release)
			ROUX_MN_DEVICES=$(ROUX_MENU_PICK_DEVICES "Which devices?")
			[ -n "${ROUX_MN_DEVICES% }" ] || return 0
			ROUX_MCP_TITLE="Which cookbook?"
			ROUX_MN_BOOK=$(ROUX_MENU_COOKBOOK_PICK) || return 0
			if [ "${ROUX_MENU_LATER:-}" != yes ]; then
				ROUX_MN_WHEN=$(ROUX_MENU_CONFIRM_PLAN "$ROUX_MN_BOOK" $ROUX_MN_DEVICES) || return 0
				if [ "$ROUX_MN_WHEN" = later ]; then
					ROUX_MENU_QUEUE_ADD "$1" --cookbook "$ROUX_MN_BOOK" $ROUX_MN_DEVICES
					return 0
				fi
			fi
			if [ "$1" = image ]; then
				ROUX_MENU_IMAGES "Building images" "$ROUX_MN_BOOK" "$ROUX_MN_DEVICES"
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
		queue) ROUX_MENU_QUEUE ;;
		toolchain) ROUX_MENU_RUN "Building the toolchain" toolchain ;;
		devices) ROUX_MENU_DEVICES ;;
		base) ROUX_MENU_BASE ;;
		boot) ROUX_MENU_BOOT ;;
		vm) ROUX_MENU_VM ;;
		emulation) ROUX_MENU_EMULATION ;;
		health) ROUX_MENU_SHOW "Health check" ROUX_INFO health ;;
		disk) ROUX_MENU_DISK ;;
		history) ROUX_MENU_HISTORY ;;
		runs) ROUX_MENU_PAST_RUNS ;;
		changes) ROUX_MENU_CHANGES ;;
		new) ROUX_NEW ;;
		surprise) ROUX_MENU_SURPRISE ;;
		trophies) ROUX_MENU_PAGE "Trophies" ROUX_RECORDS trophies ;;
		year) ROUX_MENU_PAGE "Year in review" ROUX_RECORDS year ;;
		repos)
			ROUX_MENU_REPO_FOLDER || return 0
			ROUX_MENU_RUN "Updating the repositories" repos
			;;
		setup)
			! ROUX_MENU_READY || UI_CONFIRM "Set up this workstation" "This workstation is already set up. Check it again, rebuild any of Roux's tools that changed and fetch the MustardOS repositories?" || return 0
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
	ROUX_ICON_SHAPES || :
	while :; do
		ROUX_MN_TARGET="Building for $ROUX_ARCH${ROUX_PLATFORM:+, platform $ROUX_PLATFORM}; Settings > Architecture and platform changes it."
		ROUX_MN_QUEUED=$(ROUX_MENU_QUEUED)
		[ "$ROUX_MN_QUEUED" -eq 0 ] || ROUX_MN_TARGET="$ROUX_MN_TARGET\nBuilds waiting: $ROUX_MN_QUEUED; System > Build queue starts them."
		if ROUX_MENU_READY; then
			set -- image "Build device images" flash "Flash an image to a card"
		else
			ROUX_MN_TARGET="New here? Start with Get started: it checks this machine, sets up the VM Roux builds in, builds Roux's own tools and fetches the MustardOS repositories.\n$ROUX_MN_TARGET"
			set -- setup "Get started: set up this workstation" image "Build device images" flash "Flash an image to a card"
		fi
		set -- "$@" emulation "Emulation: run MustardOS in QEMU on this PC"
		ROUX_MN=$(UI_MENU_CONTEXT=root UI_TUI root-menu "Roux" "$ROUX_MN_TARGET" "$@" \
			updates "Package updates" \
			packages "Recipes, cookbooks, sets and overlays" \
			system "Toolchain, base images, boot and kernels, release images" \
			info "Devices, health, disk use, build history" \
			settings "Builder settings, architecture and platform, repositories" \
			quit "Quit") || return 0
		case "$ROUX_MN" in
			packages)
				set --
				[ "$ROUX_SURPRISE" != yes ] || set -- surprise "Surprise me"
				ROUX_MENU_GROUP "Packages" "Recipes build the packages; cookbooks and sets pick which go into an image." \
					new "Add a core, package or device" \
					recipes "Recipes" \
					retry "Retry last failed package build" \
					cookbooks "Cookbooks" \
					set "Build a package set" \
					overlay "Build an overlay" \
					"$@"
				;;
			system)
				ROUX_MENU_GROUP "System" "The parts underneath every image, and full release builds." \
					release "Build, verify and shrink release images" \
					queue "Build queue" \
					toolchain "Build the cross toolchain" \
					base "Base images" \
					boot "Boot and kernels" \
					vm "Roux's VM"
				;;
			info)
				set --
				[ "$ROUX_TROPHIES" != yes ] || set -- trophies "Trophies" year "Year in review"
				ROUX_MENU_GROUP "Information" "What Roux knows about devices, this machine and past builds." \
					devices "Devices" \
					health "Health check" \
					disk "Disk use and cleanup" \
					runs "Past runs and their logs" \
					history "Build history" \
					changes "What changed between images" \
					"$@"
				;;
			settings)
				ROUX_MENU_GROUP "Settings" "How and for what Roux builds." \
					settings "All settings" \
					target "Architecture and platform" \
					repos "Update the MustardOS repositories" \
					setup "Set up this workstation"
				;;
			quit) return 0 ;;
			*) ROUX_MENU_DO "$ROUX_MN" ;;
		esac
	done
}
