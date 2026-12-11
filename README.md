# BerlinGIS — Berlin Road Infrastructure and 3D Context Dataset

A citywide public-source snapshot for GIS analysis, game development, visualization, and 3D scene construction. The structure and provenance approach follow the Hartford road-infrastructure package: original source fields and IDs are retained, every spatial layer has GeoJSON and CSV companions, and derived game/3D helpers are separated from published observations.

> **Status:** Public reference snapshot, not an agency system of record, engineering survey, current-condition feed, or safety-critical routing product.

## What is included

- Detailed road centerlines, network nodes, bridges, and tunnels.
- Pedestrian network edges and nodes.
- Existing bicycle facilities, bicycle streets, and a separately labeled conceptual bicycle-network plan.
- Surveyed traffic signs, pavement-marking lines/areas/symbols, carriageways, curbs, sidewalks, cycleways, parking, crossings, medians, and tram trackbeds.
- Bus areas and shelters, bicycle parking, speed tables, ramps, stairs, tactile fields/strips, signal poles, bollards, guardrails, railings, walls, induction loops, and clearance-height points.
- Administrative boundaries, land use, water/vegetation, parks, and playgrounds.
- Full published ALKIS building footprints and the published street/park tree inventories, including usable 3D attributes where supplied.

The catalog is the authoritative layer list: [`data/catalog/dataset_catalog.csv`](data/catalog/dataset_catalog.csv). Feature counts, checksums, and validation results are in [`data/catalog/quality_report.csv`](data/catalog/quality_report.csv) and [`manifest.json`](manifest.json).

## Repository and bulk exports

The complete generated dataset is multi-gigabyte, so `data/geojson/`, `data/csv/`, and run logs are not versioned in Git. The downloadable release archive contains the full paired GeoJSON/CSV exports. This repository preserves the reproducible exporter, documentation, data contract, catalogs, checksums, and validation results needed to inspect or rebuild the dataset.

## Package layout

```text
BerlinGIS/
├── data/
│   ├── geojson/              Complete WGS84 spatial layers
│   ├── csv/                  UTF-8 attributes + complete geometry_geojson
│   ├── catalog/              Dataset, field, and quality catalogs
│   └── contracts/            AI-agent/interoperability rules
├── docs/                     Sources, methodology, and game/3D guide
├── scripts/                  Reproducible WFS exporter
├── logs/                     Per-layer export reports
├── manifest.json             Package-level machine-readable summary
└── README.md
```

## Coordinate and geometry rules

- **GeoJSON:** WGS 84 longitude/latitude, EPSG:4326 / OGC:CRS84. Coordinates are rounded to seven decimal places.
- **Source and metric calculations:** ETRS89 / UTM zone 33N, EPSG:25833. Lengths, areas, UTM anchors, and summary grid bearings are calculated before transformation.
- **CSV:** `geometry_geojson` contains the complete WGS84 Point, LineString, MultiLineString, Polygon, or MultiPolygon geometry as JSON text. It is not a centroid-only substitute.
- **Large-layer parts:** when a layer exceeds the 64 MiB part threshold, it is split into `dataset_id.part_0001.geojson`, `part_0002`, and so on, with matching CSV parts and repeated headers. Every GeoJSON part is an independent FeatureCollection. `dataset_catalog.csv`, `checksums.csv`, and `manifest.json` identify the parts.
- **GeoJSON remains the geometry authority** for GIS/rendering pipelines. CSV is useful for attribute inspection, database import, and custom parsers.
- **Empty values mean unknown/not supplied**, never zero, false, absence, compliance, or good condition.
- Reproject to EPSG:25833 or another suitable local projected CRS before buffering, meshing, or measuring. Do not measure metres directly from longitude/latitude.

## Derived game and 3D fields

| Field | Meaning |
| --- | --- |
| `feature_id` | Derived package ID; `source_feature_id` retains the WFS ID. |
| `anchor_lon`, `anchor_lat` | Placement anchor: source point, line midpoint, or polygon representative point. |
| `utm33n_x`, `utm33n_y` | The same anchor in metres, suitable for a local scene origin. |
| `tile_1km`, `tile_5km` | Anchor-based streaming bins. Geometry may extend into neighboring tiles. |
| `length_m`, `area_m2` | Derived metric measures where applicable. |
| `bearing_deg` | Summary UTM grid bearing from the longest line's first to last vertex; not per-segment or sign orientation. |
| `road_level` | Source `verkehrsebene`; a network level, not elevation in metres. |
| `surface_material_code` | Raw source material code, deliberately not guessed into a material name. |
| `marking_code`, `sign_code_stvo` | Raw source classification values. |
| `height_m`, `height_source_field` | Published numeric height only; no missing-height estimation. |
| `levels_above_ground`, `levels_below_ground` | Published ALKIS building levels where available. |
| `crown_diameter_m`, `trunk_circumference_cm` | Published tree dimensions where available. |

Read [`docs/GAME_3D_GUIDE.md`](docs/GAME_3D_GUIDE.md) before generating meshes or placing assets.

## Temporal semantics

Do not flatten all layers into “current Berlin.”

- `strassenbefahrung` street objects and markings are a **2014–2015 survey**. Individual sign rows may contain their own `gilt_von` observation date.
- `detailnetz` is the more current detailed road-network snapshot.
- The pedestrian-network metadata identifies a 2019 source update.
- Existing bicycle-facility layers and the bicycle-network plan have different meanings and dates; `existenz` and related source fields must be retained.
- ALKIS, buildings, parks, and trees are current WFS snapshots as described in their catalog entries; the underlying observation dates can still vary.

## Known limitations

- No authoritative citywide pavement-condition score was found in the included road-surface services. `material` is a surface-material code, **not** a condition rating.
- The package does not invent lane widths, marking widths, dash cadence, sign facing, pictogram rotation, terrain elevation, building height, or mesh LODs.
- Road-survey `Gehwegüberfahrt` features retain their source name as `sidewalk_crossings`; they must not automatically be rendered as zebra crossings.
- The bicycle-network plan is conceptual. Do not render every planned alignment as existing infrastructure.
- Park-tree coverage is described by the publisher as partial. Tree points and building footprints are not a complete LoD2 city model.
- Geometry validity findings are reported, not silently repaired. See `geometry_valid_source` and the quality report.
- Sources can change after retrieval. Check the responsible publisher when currentness, legal status, engineering precision, or safety matters.

## Quick inspection

```python
import csv
import json

with open("data/geojson/pavement_marking_lines.part_0001.geojson", encoding="utf-8") as f:
    markings = json.load(f)
print(len(markings["features"]))

with open("data/csv/traffic_signs.part_0001.csv", encoding="utf-8", newline="") as f:
    row = next(csv.DictReader(f))
geometry = json.loads(row["geometry_geojson"])
print(row["sign_code_stvo"], geometry)
```

For memory-efficient production work, stream the GeoJSON/CSV rather than loading a full citywide layer into memory.

## Rebuild

```bash
python3 scripts/build_berlin_gis.py --workers 1
```

Completed layers are skipped on a rerun. Use `--force` to replace them or `--only road_centerlines,traffic_signs` for a targeted development run. Sequential requests are the default because the WFS service can throttle simultaneous large exports. The builder requires Python 3, `requests`, `pyproj`, and `shapely`.

After a full build, run `python3 scripts/validate_package.py`. It verifies paired feature counts, CSV geometry parsing, file sizes, and SHA-256 hashes, and writes `data/catalog/tile_index.csv` plus `data/catalog/delivery_validation.json`.

## Sources and license

All included layers come from official Berlin WFS services. The included source datasets are listed with publisher, endpoint, metadata page, retrieval timestamp, and license in the catalog. The principal source license is Datenlizenz Deutschland – Zero – Version 2.0. See [`docs/SOURCES.md`](docs/SOURCES.md) and [`docs/LICENSE_AND_ATTRIBUTION.md`](docs/LICENSE_AND_ATTRIBUTION.md).

This is an independent compilation and is not affiliated with or endorsed by the State of Berlin or any publisher.
