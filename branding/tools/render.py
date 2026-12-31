#!/usr/bin/env python3
"""Render a Yutu SVG to PNG with resvg (pip package resvg-py).

Usage: render.py input.svg output.png [width [height]]
Fonts are never needed: all text in the branding SVGs is already paths.
"""
import sys
import resvg_py


def render(src, dst, width=None, height=None):
    kw = {"svg_path": src}
    if width:
        kw["width"] = int(width)
    if height:
        kw["height"] = int(height)
    data = resvg_py.svg_to_bytes(**kw)
    with open(dst, "wb") as fh:
        fh.write(bytes(data))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    render(*sys.argv[1:5])
