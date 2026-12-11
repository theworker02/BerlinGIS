# Sources and Provenance

All source records were retrieved from official Berlin WFS services. Exact service endpoints, type names, publishers, retrieval timestamps, licenses, file checksums, and per-layer descriptions are in `data/catalog/dataset_catalog.csv`.

## Principal source datasets

- [Straßenbefahrung 2014 — WFS](https://daten.berlin.de/datensaetze/strassenbefahrung-2014-wfs-a6b235f6): surveyed public street space, street objects, signs, traffic surfaces, and markings; survey conducted in 2014–2015.
- [Detailnetz Berlin — WFS](https://daten.berlin.de/datensaetze/detailnetz-berlin-wfs-4f2045ef): detailed road node-edge network and engineering structures.
- [Fußgängernetz — WFS](https://daten.berlin.de/datensaetze/fussgangernetz-wfs-f1995e5e): independent pedestrian node-edge network.
- [Radverkehrsnetz — WFS](https://daten.berlin.de/datensaetze/radverkehrsnetz-wfs-086cf065): conceptual cycling network under the Berlin Mobility Act; not a map of completed construction.
- [Radverkehrsanlagen — WFS](https://daten.berlin.de/datensaetze/radverkehrsanlagen-wfs-0c37901e): cycling facilities, bus-only lanes, and associated signs.
- [Fahrradstraßen — WFS](https://daten.berlin.de/datensaetze/fahrradstrassen-wfs-3af900bb): designated bicycle streets.
- [ALKIS Berlin — WFS](https://daten.berlin.de/datensaetze/alkis-berlin-amtliches-liegenschaftskatasterinformationssystem-wfs-66e083ae): cadastral boundaries, actual land use, and water/vegetation geometry.
- [ALKIS Berlin Gebäude — WFS](https://daten.berlin.de/datensaetze/alkis-berlin-gebaude-wfs-728b368a): official building and building-part footprints.
- [Grünanlagenbestand Berlin — WFS](https://daten.berlin.de/datensaetze/grunanlagenbestand-berlin-einschliesslich-der-offentlichen-spielplatze-wfs-737fd0a4): dedicated public green spaces and playgrounds.
- [Baumbestand Berlin — WFS](https://daten.berlin.de/datensaetze/baumbestand-berlin-wfs-48ad3a23): street trees and partial green-space tree coverage.

## Transformation record

1. Requested each complete published feature type with WFS 2.0 `GetFeature`, JSON output, and deterministic `startIndex` pagination; no bounding-box or map-window filter was applied.
2. Retained the WFS feature ID and all published non-geometry properties.
3. Calculated validity, metric length/area, placement anchors, endpoints, and summary bearings in source EPSG:25833.
4. Transformed geometry to EPSG:4326 with `always_xy=True`; rounded WGS84 coordinates to seven decimal places.
5. Wrote compact GeoJSON and UTF-8 CSV. CSV repeats the complete geometry in `geometry_geojson`. Large layers rotate into independently valid 64 MiB GeoJSON/CSV parts with repeated CSV headers.
6. Compared expected and exported feature counts, tracked null/invalid geometry and duplicate derived IDs, and generated per-part SHA-256 hashes in `data/catalog/checksums.csv`.

The exporter is `scripts/build_berlin_gis.py`. Per-layer reports are in `logs/`.
