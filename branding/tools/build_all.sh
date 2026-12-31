#!/usr/bin/env bash
# Rebuild every generated Yutu branding file. Safe to run again and again.
#
# Usage:
#   tools/build_all.sh [path/to/python]            everything; that Python needs fonttools and resvg-py
#   tools/build_all.sh --askaroo [path/to/python]  only the Askaroo parts (plain python3 is enough):
#       plymouth/yutu/askaroo.png, wallpapers/full-moon-karst-askaroo.png, renders/askaroo.png and
#       both Plymouth previews. renders/askaroo.png needs resvg-py; without it, on macOS only,
#       the SVG is drawn by the system's own SVG support through a tiny swift script.
#
# The Askaroo pictures come from the Mac bake (askaroo/generated/stills/, made by WP02's askaroo-sync).
set -euo pipefail
ONLY_ASKAROO=0
if [[ "${1:-}" == "--askaroo" ]]; then ONLY_ASKAROO=1; shift; fi
PY="${1:-python3}"
T="$(cd "$(dirname "$0")" && pwd)"
B="$(dirname "$T")"
export PYTHONDONTWRITEBYTECODE=1

r() { "$PY" "$T/render.py" "$@"; }

# SVG -> PNG for the Askaroo mascot render: resvg when the Python has it, else macOS AppKit.
render_mascot() {
    local src="$1" dst="$2" size="$3"
    if "$PY" -c "import resvg_py" 2>/dev/null; then
        r "$src" "$dst" "$size" "$size"
    elif [[ "$(uname)" == "Darwin" ]] && command -v swift >/dev/null; then
        local tmp; tmp="$(mktemp -d "${TMPDIR:-/tmp}/yutu-svg.XXXXXX")"
        cat > "$tmp/svg2png.swift" <<'SWIFT'
import AppKit
let a = CommandLine.arguments
guard let img = NSImage(contentsOfFile: a[1]) else { FileHandle.standardError.write("cannot read \(a[1])\n".data(using: .utf8)!); exit(1) }
let n = Int(a[3])!
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: n, pixelsHigh: n, bitsPerSample: 8, samplesPerPixel: 4,
                           hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
img.draw(in: NSRect(x: 0, y: 0, width: n, height: n))
NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: a[2]))
SWIFT
        local rc=0
        swift "$tmp/svg2png.swift" "$src" "$dst" "$size" || rc=$?
        rm -rf "$tmp"
        return $rc
    else
        echo "need resvg-py (pip install resvg-py) to render $src" >&2
        return 1
    fi
}

askaroo_parts() {
    "$PY" "$T/make_plymouth_assets.py" --askaroo
    "$PY" "$T/make_wallpaper.py" --askaroo
    mkdir -p "$B/renders"
    render_mascot "$B/mascot/askaroo.svg" "$B/renders/askaroo.png" 512
    "$PY" "$T/make_plymouth_preview.py" "$B/plymouth/yutu" "$B/renders/plymouth-preview.png" 1920 1080
    "$PY" "$T/make_plymouth_preview.py" "$B/plymouth/yutu" "$B/renders/plymouth-password-preview.png" 1366 768 pw
}

if [[ $ONLY_ASKAROO == 1 ]]; then
    askaroo_parts
    echo "askaroo branding rebuilt"
    exit 0
fi

"$PY" "$T/make_wordmark.py"
"$PY" "$T/make_wallpaper.py"
"$PY" "$T/make_plymouth_assets.py"

r "$B/wallpapers/full-moon-karst.svg" "$B/wallpapers/full-moon-karst.png" 3840 2160
r "$B/grub/yutu/background.svg" "$B/grub/yutu/background.png" 1920 1080

mkdir -p "$B/renders"
r "$B/logo/yutu-mark.svg"            "$B/renders/yutu-mark-512.png" 512 512
r "$B/logo/yutu-mark.svg"            "$B/renders/yutu-mark-64.png" 64 64
r "$B/logo/yutu-mark.svg"            "$B/renders/yutu-mark-32.png" 32 32
r "$B/logo/yutu-wordmark.svg"        "$B/renders/yutu-wordmark.png" 1600
r "$B/logo/yutu-wordmark-dark.svg"   "$B/renders/yutu-wordmark-dark.png" 1600
r "$B/mascot/jade-rabbit.svg"        "$B/renders/jade-rabbit.png" 512
r "$B/wallpapers/full-moon-karst.svg" "$B/renders/full-moon-karst-1920.png" 1920 1080
r "$B/grub/yutu/background.svg"      "$B/renders/grub-background.png" 1920 1080
askaroo_parts      # needs the karst PNG above: the default wallpaper is a copy of it
echo "branding rebuilt"
