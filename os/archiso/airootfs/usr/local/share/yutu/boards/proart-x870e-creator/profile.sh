# shellcheck shell=bash
#
# Yutu board profile: one desktop motherboard (the name in ./match)
#
# Sourced by yutu-install when /sys/class/dmi/id/board_name contains
# the name in ./match (any case). Not meant to be run on its own.
# Uses from yutu-install: TARGET, DRY_RUN, run, log, warn, SHARE.
#
# What it does (safe to run twice, nothing is deleted):
#   * copies the files under etc/ next to this script into the new system;
#     a different file that is already there is kept as <name>.yutu-old
#   * lists every file it wrote in /etc/yutu/board-files.txt
#   * prints the board notes (Bluetooth firmware, 2.5 GbE, BIOS)
# Undo: delete the files listed in /etc/yutu/board-files.txt and rename any
#       *.yutu-old file back.
#
# SPDX-License-Identifier: GPL-3.0-or-later

board_apply() {
    local dir="$1" src rel dest list="$TARGET/etc/yutu/board-files.txt"
    local -a files=()
    [[ -d "$dir/etc" ]] || { warn "board profile has no etc/ folder: $dir"; return 0; }

    while IFS= read -r -d '' src; do
        files+=("$src")
    done < <(find "$dir/etc" -type f -print0 | LC_ALL=C sort -z)

    if (( ! DRY_RUN )); then
        mkdir -p -- "$TARGET/etc/yutu"
        printf '# Files added by the Yutu board profile for this motherboard (delete them to undo).\n' >"$list"
    fi
    for src in "${files[@]}"; do
        rel="${src#"$dir"/}"            # e.g. etc/modules-load.d/x.conf
        case "$rel" in
            *..*|/*) warn "skipping unsafe path: $rel"; continue ;;
        esac
        dest="$TARGET/$rel"
        if [[ -e "$dest" ]] && ! cmp -s -- "$src" "$dest"; then
            log "keeping the old /$rel as /$rel.yutu-old"
            run cp -a -- "$dest" "$dest.yutu-old"
        fi
        run install -D -m 0644 -- "$src" "$dest"
        (( DRY_RUN )) || printf '/%s\n' "$rel" >>"$list"
    done
    log "board profile: ${#files[@]} file(s) for this motherboard"

    board_notes
}

board_notes() {
    local readme="$SHARE/boards/proart-x870e-creator/README.md"
    log "Notes for this motherboard (full list: $readme):"
    log "  * Sensors: nct6775 loads at boot; run 'sensors' after the first boot (needs kernel 7.1+)."
    log "  * The 2.5 GbE port can drop after idle. Use the 10 GbE port; optional fix in"
    log "    /etc/yutu/kernel-params/i226v-idle.conf (off by default)."
    if has_mt7927_bt; then
        log "  * Bluetooth: this board's Bluetooth chip needs a firmware file that is not in"
        log "    linux-firmware, so Yutu does not ship it. Wi-Fi works without it. See the README:"
        log "    read the community package's licence and install it yourself, or use a USB Bluetooth dongle."
    fi
    log "  * USB4 docks and drives: approve them with 'boltctl list' and 'boltctl enroll <id>'."
}

# The board's Bluetooth chip (USB 0489:e13a or 13d3:3588), part of its Wi-Fi/BT module.
has_mt7927_bt() {
    local d v p
    for d in "${SYSFS:-/sys}"/bus/usb/devices/*; do
        [[ -r "$d/idVendor" && -r "$d/idProduct" ]] || continue
        v="$(<"$d/idVendor")"; p="$(<"$d/idProduct")"
        [[ "$v:$p" == 0489:e13a || "$v:$p" == 13d3:3588 ]] && return 0
    done
    return 1
}
