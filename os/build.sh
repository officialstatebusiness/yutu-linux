#!/usr/bin/env bash
#
# Build the Yutu (Jade Rabbit) ISO.
#
# Copies a fresh working copy of os/archiso, adds the Yutu branding, Full Moon
# desktop files and tea helpers into its airootfs, then runs mkarchiso.
# The source tree is never changed. The ISO lands in <Yutu>/out/.
#
# Needs: an x86_64 Arch Linux system (PC, VM or privileged container), as root.
#
# Usage:  sudo ./os/build.sh [--keep-work] [--out DIR]
# Env:    YUTU_BUNDLE_STEAM=1   also put Valve's 'steam' package in the ISO
#                               (off by default: closed-source, see README)
#         YUTU_FULL_GATE=1      always run the Askaroo test gate in the VM, even when
#                               askaroo/packaging/gate-stamp.py check matches a pass on the development computer
#
# The live ISO always boots through greetd into Full Moon as the live user
# "yutu" (set up in os/archiso/airootfs; not copied to the installed system).

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
YUTU_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
PROFILE_SRC="$SCRIPT_DIR/archiso"
OUT_DIR="$YUTU_ROOT/out"
KEEP_WORK=0

log()  { printf '\033[1;34m[yutu-build]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[yutu-build] warning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[yutu-build] error:\033[0m %s\n' "$*" >&2; exit 1; }

how_to_run() {
    cat >&2 <<EOF

This script must run on x86_64 Arch Linux as root. Options:

  1) On an Arch PC or an x86_64 Arch VM:
       sudo $YUTU_ROOT/os/build.sh

  2) In a privileged Arch container (Docker or Podman on a Linux PC):
       docker run --rm -it --privileged \\
         -v "$YUTU_ROOT":/yutu archlinux:latest \\
         bash -c 'pacman -Syu --noconfirm --needed archiso && /yutu/os/build.sh'

     On an Apple Silicon Mac add "--platform linux/amd64" (emulated, very slow).
     A UTM x86_64 Arch VM, or a real PC, is the better choice. See os/README.md.
EOF
}

while (( $# )); do
    case "$1" in
        --keep-work) KEEP_WORK=1; shift ;;
        --out)       OUT_DIR="${2:?--out needs a directory}"; shift 2 ;;
        -h|--help)   sed -n '3,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *)           die "unknown option: $1" ;;
    esac
done

# ------------------------------------------------------------ host checks
[[ "$(uname -s)" == Linux ]] || { how_to_run; die "this is $(uname -s), not Linux."; }
[[ -f /etc/arch-release ]]   || { how_to_run; die "this Linux is not Arch Linux."; }
[[ "$(uname -m)" == x86_64 ]] || { how_to_run; die "this machine is $(uname -m); Yutu builds on x86_64 only."; }
(( EUID == 0 ))              || { how_to_run; die "please run as root (sudo)."; }
[[ -f "$PROFILE_SRC/profiledef.sh" ]] || die "profile not found: $PROFILE_SRC"

if ! command -v mkarchiso >/dev/null; then
    if [[ -f /.dockerenv || -f /run/.containerenv ]]; then
        log "installing archiso in this container"
        pacman -Syu --noconfirm --needed archiso
    else
        log "archiso is not installed; installing it (pacman will ask first)"
        pacman -S --needed archiso
    fi
fi
command -v mkarchiso >/dev/null || die "mkarchiso still not found."

# ------------------------------------------------------------ work area
BUILD_TMP="$(mktemp -d /var/tmp/yutu-build.XXXXXX)"
PROFILE="$BUILD_TMP/profile"
WORK="$BUILD_TMP/work"
AIROOT="$PROFILE/airootfs"
MANIFEST_REL="/usr/local/share/yutu/manifest.txt"
NEW_FILES="$BUILD_TMP/new-files.txt"
: >"$NEW_FILES"

cleanup() {
    local rc=$?
    if (( KEEP_WORK )); then
        log "work files kept in $BUILD_TMP"
    elif grep -qF -- "$BUILD_TMP" < <(findmnt -rn -o TARGET 2>/dev/null || true); then
        warn "something is still mounted under $BUILD_TMP; not deleting it. Unmount, then: rm -rf $BUILD_TMP"
    else
        rm -rf --one-file-system -- "$BUILD_TMP"
    fi
    exit "$rc"
}
trap cleanup EXIT

log "copying profile to $PROFILE"
cp -a -- "$PROFILE_SRC" "$PROFILE"

# Remove macOS clutter that may come along when the tree was edited on a Mac.
strip_junk() {
    find "$1" \( -name '.DS_Store' -o -name '._*' -o -name '.gitkeep' \) -exec rm -f -- {} + 2>/dev/null || true
}
strip_junk "$PROFILE"

# Python byte-code left in the source tree by test runs on the development computer (__pycache__,
# *.pyc) is never shipped: it belongs to another Python version. Askaroo's stage sets
# STAGE_KEEP_PYCACHE=1, because the byte-code stage-askaroo.sh compiles for its tree is wanted.
STAGE_KEEP_PYCACHE=0

# stage_list SRC [find actions...]: the files stage() copies from SRC (no clutter files, no byte-code).
stage_list() {
    local src="$1"; shift
    if (( STAGE_KEEP_PYCACHE )); then
        find "$src" -mindepth 1 \( -type f -o -type l \) ! -name '.DS_Store' ! -name '._*' ! -name '.gitkeep' "$@"
    else
        find "$src" -mindepth 1 \( -type f -o -type l \) ! -name '.DS_Store' ! -name '._*' ! -name '.gitkeep' \
            ! -path '*/__pycache__/*' ! -name '*.pyc' "$@"
    fi
}

# stage SRC_DIR DEST_IN_IMAGE LABEL
# Copies the contents of SRC_DIR into airootfs/DEST. Missing or empty
# source folders only give a warning.
stage() {
    local src="$1" dest="$2" label="$3" f rel
    if [[ ! -d "$src" ]]; then
        warn "$label: $src not found - skipped"
        return 0
    fi
    if [[ -z "$(stage_list "$src" -print -quit)" ]]; then
        warn "$label: $src is empty - skipped"
        return 0
    fi
    mkdir -p -- "$AIROOT$dest"
    while IFS= read -r -d '' f; do
        rel="${f#"$src"/}"
        if [[ -e "$AIROOT$dest/$rel" || -L "$AIROOT$dest/$rel" ]]; then
            warn "$label: replaces existing file in image: ${dest%/}/$rel"
        fi
    done < <(stage_list "$src" -print0)
    cp -a -- "$src/." "$AIROOT$dest/"
    strip_junk "$AIROOT$dest"
    if (( ! STAGE_KEEP_PYCACHE )); then
        # Take back out exactly the byte-code this source brought (by path, so nothing staged before is hit).
        while IFS= read -r -d '' f; do
            rm -f -- "$AIROOT$dest/${f#./}"
        done < <(cd -- "$src" && find . \( -type f -o -type l \) \( -path '*/__pycache__/*' -o -name '*.pyc' \) -print0)
        while IFS= read -r -d '' f; do
            rmdir -- "$AIROOT$dest/${f#./}" 2>/dev/null || true
        done < <(cd -- "$src" && find . -depth -type d -name __pycache__ -print0)
    fi
    stage_list "$src" -printf "${dest%/}/%P\n" >>"$NEW_FILES"
    log "$label: $src -> $dest"
}

B="$YUTU_ROOT/branding"
stage "$B/plymouth/yutu"          /usr/share/plymouth/themes/yutu "Plymouth theme (Da Hong Pao)"
stage "$B/grub/yutu"              /usr/share/grub/themes/yutu     "GRUB theme"
stage "$B/fonts"                  /usr/share/fonts/yutu           "Fonts"
stage "$B/wallpapers"             /usr/share/backgrounds/yutu     "Wallpapers"
stage "$B/logo"                   /usr/share/pixmaps/yutu         "Logo"
stage "$B/mascot"                 /usr/share/pixmaps/yutu         "Mascot"
stage "$YUTU_ROOT/desktop/full-moon/skel"   /etc/skel             "Full Moon dotfiles"
stage "$YUTU_ROOT/desktop/full-moon/system" /                     "Full Moon system files"
stage "$YUTU_ROOT/tea/bin"        /usr/local/bin                  "Tea helpers"
stage "$YUTU_ROOT/tea/systemd"    /etc/systemd/system             "Tea systemd units"
stage "$YUTU_ROOT/tea/share"      /usr/local/share/yutu           "Tea data"
stage "$YUTU_ROOT/tea/etc"        /etc                            "Tea config (/etc/yutu)"
stage "$YUTU_ROOT/tea/applications" /usr/local/share/applications "Tea menu entries (game stores)"
# Not /usr/local/share/man: Arch's filesystem package makes that a link to ../man, and a real folder there
# stops the package install ("usr/local/share/man exists in filesystem", build #24, 26 Dec).
stage "$YUTU_ROOT/tea/man/man1"    /usr/local/man/man1             "Tea manual pages (man gongfu, ...)"

# Moon Mirror: the look-and-feel app, game mode and animated wallpapers (desktop/moon-mirror/README.md).
MM="$YUTU_ROOT/desktop/moon-mirror"
stage "$MM/lib"                   /usr/local/lib/moonmirror       "Moon Mirror (Python package)"
stage "$MM/bin"                   /usr/local/bin                  "Moon Mirror launcher"
stage "$MM/share/presets"         /usr/local/share/moonmirror/presets "Moon Mirror looks"
stage "$MM/share/shaders"         /usr/local/share/moonmirror/shaders "Moon Mirror shader wallpapers"
stage "$MM/share/screen-fx"       /usr/local/share/moonmirror/screen-fx "Moon Mirror screen effects"
stage "$MM/share/applications"    /usr/local/share/applications   "Moon Mirror menu entry"
stage "$MM/share/icons"           /usr/local/share/icons          "Moon Mirror icon"
stage "$MM/systemd"               /etc/systemd/user               "Moon Mirror user services"
# Still wallpapers drawn in code (SVG) -> PNG, because hyprpaper and look.ASSET_EXT need a picture file.
# rsvg-convert (librsvg, extra, LGPL-2.1-or-later) is needed on the build host only.
if compgen -G "$MM/share/wallpapers/*.svg" >/dev/null; then
    if ! command -v rsvg-convert >/dev/null; then
        log "rsvg-convert is not installed; installing librsvg on the build host"
        if [[ -f /.dockerenv || -f /run/.containerenv ]]; then
            pacman -S --noconfirm --needed librsvg
        else
            pacman -S --needed librsvg
        fi
    fi
    command -v rsvg-convert >/dev/null || die "rsvg-convert still not found (needed for the Moon Mirror wallpapers)."
    mkdir -p -- "$AIROOT/usr/local/share/moonmirror/wallpapers"
    for svg in "$MM"/share/wallpapers/*.svg; do
        png="/usr/local/share/moonmirror/wallpapers/$(basename -- "${svg%.svg}").png"
        rsvg-convert -w 3840 -h 2160 -o "$AIROOT$png" -- "$svg" || die "could not render $svg"
        echo "$png" >>"$NEW_FILES"
    done
    log "Moon Mirror still wallpapers: rendered $(compgen -G "$MM/share/wallpapers/*.svg" | wc -l) SVGs to PNG"
fi
if [[ -f "$MM/README.md" ]]; then
    mkdir -p -- "$AIROOT/usr/local/share/moonmirror"
    cp -- "$MM/README.md" "$AIROOT/usr/local/share/moonmirror/README.md"
    echo /usr/local/share/moonmirror/README.md >>"$NEW_FILES"
fi

# Quick Moon: the quick-settings panel and volume/brightness pop-ups (desktop/quick-moon/README.md).
# Its tests/ folder stays out, like every other tests/ folder.
QM="$YUTU_ROOT/desktop/quick-moon"
stage "$QM/lib"                   /usr/local/lib/quickmoon        "Quick settings (Python package)"
stage "$QM/bin"                   /usr/local/bin                  "Quick settings launcher"
stage "$QM/systemd"               /etc/systemd/user               "Quick settings user service"
if [[ -f "$QM/README.md" ]]; then
    mkdir -p -- "$AIROOT/usr/local/share/quickmoon"
    cp -- "$QM/README.md" "$AIROOT/usr/local/share/quickmoon/README.md"
    echo /usr/local/share/quickmoon/README.md >>"$NEW_FILES"
fi
# Moon Terrace: the game menu (desktop/moon-terrace). Only lib/, bin/ and the two user units are staged: its CONTRACT.md,
# README.md and tests/ are for people who work on it. The dock's units come with the Full Moon system files above.
MT="$YUTU_ROOT/desktop/moon-terrace"
stage "$MT/lib"                   /usr/local/lib/moonterrace      "Game menu (Python package)"
stage "$MT/bin"                   /usr/local/bin                  "Game menu launcher"
stage "$MT/systemd"               /etc/systemd/user               "Game menu user services"
# The red menu trial (desktop/red-menu, 28 Dec 2026): the second web menu in Yutu's own web view window,
# behind a switch that is off (`yutu-red-menu trial on`). Its tests/ and notes stay in the source tree.
RM="$YUTU_ROOT/desktop/red-menu"
stage "$RM/lib"                   /usr/local/lib/yutu-red-menu    "Red menu trial (Python package)"
stage "$RM/bin"                   /usr/local/bin                  "Red menu trial command"
stage "$RM/web"                   /usr/local/share/yutu-red-menu/web "Red menu trial page and pictures"

# Owner guide for the AI coding helper (tea/bin/yutu-ai; its manual ships in /etc/skel).
if [[ -f "$YUTU_ROOT/docs/AI-CODING.md" ]]; then
    mkdir -p -- "$AIROOT/usr/local/share/yutu"
    cp -- "$YUTU_ROOT/docs/AI-CODING.md" "$AIROOT/usr/local/share/yutu/AI-CODING.md"
    echo /usr/local/share/yutu/AI-CODING.md >>"$NEW_FILES"
fi

# Askaroo, the desktop helper (askaroo/, design docs/ASKAROO-LINUX-DESIGN.md).
# stage-askaroo.sh checks the build-host packages (askaroo/packaging/packages-build.txt,
# never shipped), builds native/ with meson, runs the brand lint and test gates,
# byte-compiles, leaves out everything in exclude-public.txt and writes integrity.json
# into a temporary root. Everything is under /usr/local: the launcher, the package
# and native parts in /usr/local/lib/askaroo, data in /usr/local/share/askaroo, the
# systemd user unit, the D-Bus activation file, the .desktop file, the hicolor icons
# and the user-tmpfiles.d entry. stage() records it all in manifest.txt, so
# yutu-install copies it, and the executables get file_permissions entries below.
# YUTU_ASKAROO=0 builds an image without him (debugging only).
ASKAROO_STAGE="$BUILD_TMP/askaroo-root"
if [[ "${YUTU_ASKAROO:-1}" == 0 ]]; then
    warn "YUTU_ASKAROO=0: building without Askaroo"
elif [[ ! -x "$YUTU_ROOT/askaroo/packaging/stage-askaroo.sh" ]]; then
    warn "Askaroo, the desktop helper, is not part of this public copy: building without him"
else
    # Test gate: if askaroo/packaging/gate-stamp.py says the same Askaroo tree (by file
    # contents) already passed tests/run.py --mac on the development computer, do not repeat it here (it
    # takes about 140 minutes in the emulated VM and runs the same tests). The brand lint
    # still runs. YUTU_FULL_GATE=1 always runs the full gate.
    ASKAROO_GATE_ARGS=()
    if [[ "${YUTU_FULL_GATE:-0}" == 1 ]]; then
        log "Askaroo test gate: YUTU_FULL_GATE=1 - running the full gate in the VM"
    elif gate_msg="$(python3 "$YUTU_ROOT/askaroo/packaging/gate-stamp.py" check 2>&1)"; then
        gate_time="$(sed -n 's/^match: pass from \([^ ]*\) .*/\1/p' <<<"$gate_msg")"
        gate_sum="$(sed -n 's/^match: pass from [^(]*(\(.*\))$/\1/p' <<<"$gate_msg")"
        log "Askaroo test gate: matching pass on the development computer from ${gate_time:-?} (${gate_sum:-?}) - not repeating it in the VM"
        ASKAROO_GATE_ARGS=(--no-tests)
    else
        log "Askaroo test gate: running the full gate in the VM (${gate_msg:-gate-stamp.py check failed})"
    fi
    "$YUTU_ROOT/askaroo/packaging/stage-askaroo.sh" --root "$ASKAROO_STAGE" --build-dir "$BUILD_TMP/askaroo-build" \
        ${ASKAROO_GATE_ARGS[@]+"${ASKAROO_GATE_ARGS[@]}"} \
        || die "staging Askaroo failed (see the messages above)"
    STAGE_KEEP_PYCACHE=1   # the byte-code stage-askaroo.sh compiled is part of his tree
    stage "$ASKAROO_STAGE/usr/local" /usr/local "Askaroo"
    STAGE_KEEP_PYCACHE=0
fi

# Docs that installed files point to (gongfu.conf -> VRAM-AND-PERFORMANCE.md).
VRAM_DOC="$YUTU_ROOT/docs/VRAM-AND-PERFORMANCE.md"
if [[ -f "$VRAM_DOC" ]]; then
    mkdir -p -- "$AIROOT/usr/local/share/yutu"
    cp -- "$VRAM_DOC" "$AIROOT/usr/local/share/yutu/VRAM-AND-PERFORMANCE.md"
    echo /usr/local/share/yutu/VRAM-AND-PERFORMANCE.md >>"$NEW_FILES"
else
    warn "docs/VRAM-AND-PERFORMANCE.md not found - skipped"
fi

# os-release LOGO=yutu-mark is looked up as an icon name in /usr/share/pixmaps.
if [[ -f "$AIROOT/usr/share/pixmaps/yutu/yutu-mark.svg" ]]; then
    cp -- "$AIROOT/usr/share/pixmaps/yutu/yutu-mark.svg" "$AIROOT/usr/share/pixmaps/yutu-mark.svg"
    echo /usr/share/pixmaps/yutu-mark.svg >>"$NEW_FILES"
fi

# Fonts: refuse to ship a font folder without its licence file.
if [[ -d "$AIROOT/usr/share/fonts/yutu" ]]; then
    while IFS= read -r -d '' fontdir; do
        if [[ -z "$(find "$fontdir" -maxdepth 1 -type f \( -iname 'OFL*' -o -iname 'LICENSE*' -o -iname 'COPYING*' \) -print -quit)" ]]; then
            die "font folder without a licence file: ${fontdir#"$AIROOT"} (legal rule: keep OFL.txt next to the font)"
        fi
    done < <(find "$AIROOT/usr/share/fonts/yutu" -mindepth 1 -maxdepth 1 -type d -print0)
fi

# Plymouth: fall back to a stock theme if the Yutu one is missing, so the
# initramfs build does not fail.
if [[ ! -f "$AIROOT/usr/share/plymouth/themes/yutu/yutu.plymouth" ]]; then
    warn "no yutu.plymouth in branding/plymouth/yutu - live ISO will use the stock 'bgrt' splash"
    sed -i 's/^Theme=yutu$/Theme=bgrt/' "$AIROOT/etc/plymouth/plymouthd.conf"
fi

# Syslinux (BIOS) menu background: use the branding render if there is one.
if [[ -f "$B/renders/syslinux-splash.png" ]]; then
    cp -- "$B/renders/syslinux-splash.png" "$PROFILE/syslinux/splash.png"
    log "BIOS menu background: branding/renders/syslinux-splash.png"
fi

# Packages the Full Moon desktop and tea tools need (desktop/full-moon/packages.txt):
# merge them into the ISO list and into the list yutu-install puts on the new
# system. Steam is skipped here (see below; yutu-install asks about it).
DESKTOP_PKGS="$YUTU_ROOT/desktop/full-moon/packages.txt"
if [[ -f "$DESKTOP_PKGS" ]]; then
    mapfile -t extra_pkgs < <(sed -e 's/#.*//' -- "$DESKTOP_PKGS" | tr -s '[:space:]' '\n' | sed '/^$/d' | grep -vx steam || true)
    for p in ${extra_pkgs[@]+"${extra_pkgs[@]}"}; do
        [[ "$p" =~ ^[a-z0-9@._+-]+$ ]] || die "bad package name in $DESKTOP_PKGS: $p"
    done
    if (( ${#extra_pkgs[@]} )); then
        printf '%s\n' "${extra_pkgs[@]}" >>"$PROFILE/packages.x86_64"
        LC_ALL=C sort -u -o "$PROFILE/packages.x86_64" "$PROFILE/packages.x86_64"
        sed -i '/^[[:space:]]*$/d' "$PROFILE/packages.x86_64"
        printf '%s\n' "${extra_pkgs[@]}" >>"$AIROOT/usr/local/share/yutu/packages-installed.txt"
        log "merged ${#extra_pkgs[@]} packages from desktop/full-moon/packages.txt"
    fi
else
    warn "no desktop/full-moon/packages.txt - using the profile's package list only"
fi

# Steam is closed-source; only bundle it when asked.
if [[ "${YUTU_BUNDLE_STEAM:-0}" == 1 ]]; then
    warn "YUTU_BUNDLE_STEAM=1: adding Valve's closed-source 'steam' package to the ISO"
    echo steam >>"$PROFILE/packages.x86_64"
fi

# Tea systemd units: enable each one that has an [Install] WantedBy= line by
# adding the same .wants link "systemctl enable" would make.
if [[ -d "$YUTU_ROOT/tea/systemd" ]]; then
    while IFS= read -r -d '' unit; do
        name="$(basename -- "$unit")"
        while IFS= read -r target; do
            [[ "$target" =~ ^[A-Za-z0-9@._:-]+$ ]] || { warn "odd WantedBy= in $name: $target - skipped"; continue; }
            mkdir -p -- "$AIROOT/etc/systemd/system/$target.wants"
            ln -sfn "/etc/systemd/system/$name" "$AIROOT/etc/systemd/system/$target.wants/$name"
            echo "/etc/systemd/system/$target.wants/$name" >>"$NEW_FILES"
            log "enabled tea unit $name ($target)"
        done < <(sed -n 's/^[[:space:]]*WantedBy[[:space:]]*=[[:space:]]*//p' "$unit" | tr -s '[:space:]' '\n' | sed '/^$/d')
    done < <(find "$YUTU_ROOT/tea/systemd" -maxdepth 1 -type f \( -name '*.service' -o -name '*.timer' -o -name '*.path' -o -name '*.socket' \) -print0)
fi

# Live greeter: the profile ships display-manager.service -> greetd and the
# live-only greetd config. Warn if a desktop/ config is missing, since the
# installed system needs it.
if [[ ! -f "$AIROOT/etc/greetd/config.toml" ]]; then
    warn "no /etc/greetd/config.toml from desktop/full-moon/system - the installed system will have no greeter config"
fi
if [[ -n "${YUTU_LIVE_GREETER:-}" ]]; then
    warn "YUTU_LIVE_GREETER is no longer needed: the live ISO always starts greetd"
fi

# Test folders are never shipped: only lib/, bin/, share/, systemd/, skel/ and system/ folders are staged
# above. This catches a future stage line that points at a whole source folder by mistake.
if leaked="$(grep -m 5 -E '/tests/|/test_[^/]*\.py$' "$NEW_FILES")"; then
    die "test files would be shipped (fix the stage lines):"$'\n'"$leaked"
fi

# Manifest: every file added above, so yutu-install can copy them to the
# installed system.
mkdir -p -- "$AIROOT/usr/local/share/yutu"
{
    echo "# Files added to the Yutu live image by os/build.sh ($(date -u +%F))"
    sort -u "$NEW_FILES"
} >"$AIROOT$MANIFEST_REL"

# mkarchiso copies airootfs without file modes, so every executable needs a
# file_permissions entry in profiledef.sh or it will lose its +x bit.
{
    echo
    echo "# --- added by os/build.sh: executables copied in from branding/, desktop/, tea/ and the profile ---"
    while IFS= read -r -d '' f; do
        rel="/${f#"$AIROOT"/}"
        [[ "$rel" == *'"'* || "$rel" == *'$'* || "$rel" == *'`'* || "$rel" == *"\\"* ]] && die "unsafe file name: $rel"
        printf 'file_permissions+=(["%s"]="0:0:755")\n' "$rel"
    done < <(find "$AIROOT" -type f -perm /111 -print0 | sort -z)
} >>"$PROFILE/profiledef.sh"
bash -n "$PROFILE/profiledef.sh" || die "generated profiledef.sh has a syntax error"

# ------------------------------------------------------------ build
mkdir -p -- "$OUT_DIR"
log "running mkarchiso (this takes a while and needs ~20 GB free in /var/tmp)"
mkarchiso -v -w "$WORK" -o "$OUT_DIR" "$PROFILE"

iso="$(find "$OUT_DIR" -maxdepth 1 -name 'yutu-*.iso' -newer "$PROFILE/profiledef.sh" -print | sort | tail -n 1)"
if [[ -n "$iso" ]]; then
    ( cd -- "$OUT_DIR" && sha256sum -- "$(basename -- "$iso")" >"$(basename -- "$iso").sha256" )
    log "done: $iso"
    log "checksum: $iso.sha256"
else
    warn "mkarchiso finished but no new yutu-*.iso was found in $OUT_DIR"
fi
