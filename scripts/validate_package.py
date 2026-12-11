#!/usr/bin/env python3
"""Validate paired/sharded BerlinGIS files and build a compact 1 km tile index."""
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERN = b'{"type":"Feature","id":'
csv.field_size_limit(sys.maxsize)


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def geojson_feature_count(path):
    count = 0
    carry = b""
    with open(path, "rb") as f:
        if not f.read(128).startswith(b'{"type":"FeatureCollection"'):
            raise ValueError(f"{path.name}: missing FeatureCollection header")
        f.seek(0)
        while True:
            chunk = f.read(4 * 1024 * 1024)
            if not chunk:
                break
            data = carry + chunk
            count += data.count(PATTERN)
            carry = data[-len(PATTERN) + 1:]
    with open(path, "rb") as f:
        f.seek(max(0, path.stat().st_size - 512))
        ending = f.read()
        if b'"metadata":' not in ending or not ending.rstrip().endswith(b"}"):
            raise ValueError(f"{path.name}: missing metadata or closing JSON")
    return count


def main():
    with open(ROOT / "data" / "catalog" / "dataset_catalog.csv", encoding="utf-8", newline="") as f:
        catalog = list(csv.DictReader(f))
    with open(ROOT / "data" / "catalog" / "checksums.csv", encoding="utf-8", newline="") as f:
        checksum_rows = list(csv.DictReader(f))
    checksums = {row["file"]: row for row in checksum_rows}
    tile_index = {}
    results = []
    for row in catalog:
        dataset_id = row["dataset_id"]
        geojson_files = sorted(ROOT.glob(row["geojson_file"]))
        csv_files = sorted(ROOT.glob(row["csv_file"]))
        if not geojson_files or len(geojson_files) != len(csv_files):
            raise ValueError(f"{dataset_id}: missing or mismatched GeoJSON/CSV parts")
        expected = int(row["feature_count"])
        gj_count = sum(geojson_feature_count(path) for path in geojson_files)
        csv_count = 0
        first_geometry = last_geometry = None
        tiles = Counter()
        for csv_path in csv_files:
            with open(csv_path, encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                if "geometry_geojson" not in reader.fieldnames:
                    raise ValueError(f"{dataset_id}: CSV has no geometry_geojson")
                for record in reader:
                    csv_count += 1
                    if record["source_feature_id"].startswith("berlin:"):
                        raise ValueError(f"{dataset_id}: source_feature_id still contains package namespace")
                    tiles[record["tile_1km"]] += 1
                    if first_geometry is None and record["geometry_geojson"]:
                        first_geometry = json.loads(record["geometry_geojson"])
                    if record["geometry_geojson"]:
                        last_geometry = json.loads(record["geometry_geojson"])
        tile_index[dataset_id] = tiles
        if not (gj_count == csv_count == expected):
            raise ValueError(f"{dataset_id}: source={expected}, GeoJSON={gj_count}, CSV={csv_count}")
        gj_size = sum(path.stat().st_size for path in geojson_files)
        csv_size = sum(path.stat().st_size for path in csv_files)
        if gj_size != int(row["geojson_bytes"]) or csv_size != int(row["csv_bytes"]):
            raise ValueError(f"{dataset_id}: file-size mismatch")
        for path in geojson_files + csv_files:
            relative = str(path.relative_to(ROOT))
            expected_hash = checksums.get(relative, {}).get("sha256")
            if not expected_hash or file_hash(path) != expected_hash:
                raise ValueError(f"{dataset_id}: checksum mismatch for {relative}")
        results.append({"dataset_id": dataset_id, "feature_count": expected,
                        "geojson_count": gj_count, "csv_count": csv_count,
                        "geojson_part_count": len(geojson_files), "csv_part_count": len(csv_files),
                        "geometry_parse": "first_and_last_nonempty_ok",
                        "sha256_verified": True, "status": "pass"})
        print(f"PASS {dataset_id}: {expected} paired features in {len(geojson_files)} parts", flush=True)
    with open(ROOT / "data" / "catalog" / "tile_index.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["dataset_id", "tile_1km", "feature_count", "assignment_rule"])
        for dataset_id, tiles in tile_index.items():
            for tile, count in sorted(tiles.items()):
                writer.writerow([dataset_id, tile, count, "anchor assignment; geometry may cross tile boundaries"])
    report = {"status": "pass", "layers_validated": len(results),
              "features_validated": sum(r["feature_count"] for r in results), "checks": results}
    (ROOT / "data" / "catalog" / "delivery_validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"COMPLETE: {len(results)} layers and {report['features_validated']} features passed", flush=True)


if __name__ == "__main__":
    main()
