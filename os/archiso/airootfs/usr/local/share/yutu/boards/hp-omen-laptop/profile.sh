# shellcheck shell=bash
#
# Yutu board profile: one maker's gaming laptop line (built-in GPU + laptop graphics card)
#
# Sourced by yutu-install when the model name contains the word in ./match (any case).
# Uses from yutu-install: TARGET, DRY_RUN, run, log, warn, SHARE, HYBRID, NVIDIA_CHOSEN.
# The two-GPU setup itself (built-in GPU renders the desktop, the graphics card
# wakes for games) is done by yutu-install for every laptop with two GPUs.
# This profile writes no files; it prints the notes for these laptops.
#
# SPDX-License-Identifier: GPL-3.0-or-later

board_apply() {
    local readme="$SHARE/boards/hp-omen-laptop/README.md"
    log "Notes for this laptop (full list: $readme):"
    if (( HYBRID )); then
        log "  * Two graphics chips: the desktop runs on the built-in GPU; games use the graphics"
        log "    card with the launch option: prime-run %command%   (guide: $SHARE/hybrid-laptop.md)"
    else
        log "  * Only one graphics chip was found. If the BIOS has a 'Discrete only' or MUX setting,"
        log "    the built-in GPU is hidden; hybrid mode saves a lot of battery. See the README."
    fi
    (( NVIDIA_CHOSEN )) || warn "  * No graphics card driver was chosen: games will run on the built-in GPU only."
    log "  * Power modes: the laptop's fan/performance modes follow Crescent/Half Moon/Gibbous"
    log "    (power-profiles-daemon). Keyboard light: brightnessctl -l lists it if the kernel supports it."
    log "  * Secure Boot: switch it off in the BIOS for now (Yutu is not signed yet)."
}
