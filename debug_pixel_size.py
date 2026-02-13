from __future__ import annotations

import sys
from pathlib import Path

import rasterio


def _print_tags(src, ns: str | None) -> None:
    try:
        tags = src.tags(ns=ns) if ns else src.tags()
    except Exception as e:
        print(f"TAGS {ns or 'DEFAULT'}: error: {e}")
        return

    if not tags:
        print(f"TAGS {ns or 'DEFAULT'}: (none)")
        return

    print(f"TAGS {ns or 'DEFAULT'} ({len(tags)} keys)")
    keys = sorted(tags.keys())
    for k in keys:
        v = tags[k]
        if any(s in k.lower() for s in ("pixel", "scale", "tie", "model", "geo", "crs", "transform")):
            print(f"  {k} = {v}")


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python debug_pixel_size.py <path-to-tif>")
        return 2

    p = Path(sys.argv[1]).expanduser().resolve()
    if not p.exists():
        print(f"File not found: {p}")
        return 2

    print("FILE:", p)
    with rasterio.open(p) as src:
        print("  size:", src.width, "x", src.height)
        print("  count:", src.count)
        print("  dtype:", src.dtypes)
        print("  crs:", src.crs)
        print("  transform:", src.transform)
        print("  res:", src.res)
        try:
            print("  bounds:", src.bounds)
        except Exception as e:
            print("  bounds: error:", e)

        print()
        for ns in (None, "TIFF", "GEOTIFF", "IMAGE_STRUCTURE"):
            _print_tags(src, ns)
            print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
