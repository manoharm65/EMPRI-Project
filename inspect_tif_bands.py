"""Inspect GeoTIFF band information.

Prints, for each GeoTIFF file:
- dimensions
- band count
- dtype
- CRS
- pixel size (resolution)
- color interpretation (if present)
- band descriptions (if present)
- a few common per-band metadata tags (if present)

Usage:
  python inspect_tif_bands.py
  python inspect_tif_bands.py --path uploads
  python inspect_tif_bands.py --path uploads/your_file.tif
    python inspect_tif_bands.py --csv output/tif_metadata.csv
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import rasterio


def iter_tifs(path: Path) -> list[Path]:
    if path.is_file():
        return [path]

    if not path.exists():
        raise FileNotFoundError(f"Path not found: {path}")

    # Accept both .tif and .tiff
    files = sorted([p for p in path.glob("*.tif*") if p.is_file()])
    return files


def _print_dict(d: dict) -> None:
    # Stable order for readability
    for k in sorted(d.keys()):
        print(f"    {k}: {d[k]}")


def inspect_file(tif_path: Path) -> None:
    print("\n---")
    print(tif_path.name)

    with rasterio.open(tif_path) as src:
        print(f"size: {src.width} x {src.height}")
        print(f"count: {src.count}")
        print(f"dtype: {list(src.dtypes)}")
        print(f"crs: {src.crs}")
        print(f"res (pixel size): {src.res}")

        try:
            colorinterp = [ci.name for ci in src.colorinterp]
        except Exception:
            colorinterp = None
        print(f"colorinterp: {colorinterp}")

        descriptions = list(src.descriptions) if src.descriptions else []
        if any((d is not None and str(d).strip() != "") for d in descriptions):
            print("descriptions:")
            for i, d in enumerate(descriptions, start=1):
                if d is None or str(d).strip() == "":
                    d = "<empty>"
                print(f"  band {i}: {d}")
        else:
            print("descriptions: <none>")

        # Some datasets store per-band metadata tags that hint band meaning.
        interesting_keys = (
            "BANDNAME",
            "BandName",
            "BAND_NAME",
            "NAME",
            "DESCRIPTION",
            "WAVELENGTH",
            "Wavelength",
            "CENTER_WAVELENGTH",
            "STATISTICS_MINIMUM",
            "STATISTICS_MAXIMUM",
        )

        for i in range(1, src.count + 1):
            tags = src.tags(i)
            selected = {k: tags[k] for k in interesting_keys if k in tags}
            if selected:
                print(f"band {i} tags:")
                _print_dict(selected)


def collect_metadata(tif_path: Path) -> dict:
    with rasterio.open(tif_path) as src:
        descriptions = list(src.descriptions) if src.descriptions else []
        descriptions = [d if (d is not None and str(d).strip() != "") else "" for d in descriptions]

        try:
            colorinterp = [ci.name for ci in src.colorinterp]
        except Exception:
            colorinterp = []

        # Collect a small subset of per-band tags that often store band meaning.
        interesting_keys = (
            "BANDNAME",
            "BandName",
            "BAND_NAME",
            "NAME",
            "DESCRIPTION",
            "WAVELENGTH",
            "Wavelength",
            "CENTER_WAVELENGTH",
        )

        band_tags: list[dict] = []
        for i in range(1, src.count + 1):
            tags = src.tags(i)
            selected = {k: tags[k] for k in interesting_keys if k in tags}
            band_tags.append(selected)

        return {
            "filename": tif_path.name,
            "path": str(tif_path),
            "width": src.width,
            "height": src.height,
            "count": src.count,
            "dtypes": list(src.dtypes),
            "crs": str(src.crs) if src.crs else "",
            "res_x": float(src.res[0]) if src.res else "",
            "res_y": float(src.res[1]) if src.res else "",
            "colorinterp": colorinterp,
            "descriptions": descriptions,
            "band_tags": band_tags,
        }


def write_csv(records: list[dict], csv_path: Path) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    max_bands = max((r.get("count", 0) for r in records), default=0)

    # Base columns
    fieldnames: list[str] = [
        "filename",
        "path",
        "width",
        "height",
        "count",
        "dtypes",
        "crs",
        "res_x",
        "res_y",
        "colorinterp",
    ]

    # Dynamic per-band columns
    for i in range(1, max_bands + 1):
        fieldnames.append(f"band_{i}_description")
        fieldnames.append(f"band_{i}_tags")

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for r in records:
            row = {
                "filename": r.get("filename", ""),
                "path": r.get("path", ""),
                "width": r.get("width", ""),
                "height": r.get("height", ""),
                "count": r.get("count", ""),
                "dtypes": json.dumps(r.get("dtypes", []), ensure_ascii=False),
                "crs": r.get("crs", ""),
                "res_x": r.get("res_x", ""),
                "res_y": r.get("res_y", ""),
                "colorinterp": json.dumps(r.get("colorinterp", []), ensure_ascii=False),
            }

            descriptions = r.get("descriptions", []) or []
            band_tags = r.get("band_tags", []) or []

            for i in range(1, max_bands + 1):
                desc = descriptions[i - 1] if i - 1 < len(descriptions) else ""
                tags = band_tags[i - 1] if i - 1 < len(band_tags) else {}
                row[f"band_{i}_description"] = desc
                row[f"band_{i}_tags"] = json.dumps(tags, ensure_ascii=False)

            writer.writerow(row)


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect GeoTIFF band info")
    parser.add_argument(
        "--path",
        type=str,
        default="uploads",
        help="A folder containing GeoTIFFs, or a single .tif/.tiff file (default: uploads)",
    )
    parser.add_argument(
        "--csv",
        type=str,
        default="output/tif_metadata.csv",
        help="Write metadata for all discovered GeoTIFFs to this CSV path (default: output/tif_metadata.csv)",
    )
    parser.add_argument(
        "--no-print",
        action="store_true",
        help="Do not print the human-readable metadata to stdout (CSV will still be written)",
    )
    args = parser.parse_args()

    path = Path(args.path)
    files = iter_tifs(path)

    if not files:
        print(f"No .tif/.tiff files found in: {path}")
        return 1

    print(f"Found {len(files)} GeoTIFF file(s) under: {path}")
    records = [collect_metadata(p) for p in files]

    csv_path = Path(args.csv)
    write_csv(records, csv_path)
    print(f"\nCSV written: {csv_path}")

    if not args.no_print:
        for tif_path in files:
            inspect_file(tif_path)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
