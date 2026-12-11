# Game Development and 3D Implementation Guide

## Recommended scene pipeline

1. Select layers from `data/catalog/dataset_catalog.csv`; check vintage and limitations before importing.
2. Use EPSG:25833 coordinates for mesh construction. Each feature includes a UTM anchor, but the full source geometry is available in GeoJSON and in CSV `geometry_geojson`.
3. Choose a local origin near the area being rendered. Subtract that origin's easting/northing from every vertex to avoid floating-point jitter.
4. Apply your engine's axis, unit, handedness, and scale convention consistently. The dataset does not prescribe a Unity, Unreal, Godot, or Three.js axis swap.
5. Partition by `tile_1km` or `tile_5km` for streaming. Query neighboring tiles as well: an anchor identifies one tile, but the geometry can cross its edges.
6. Preserve `feature_id`, `source_feature_id`, source classification fields, and `source_vintage` through cooking and instancing.

## Roads and routing

- `road_centerlines` and `road_nodes` form the detailed street node-edge reference. Keep `beginnt_bei_vp`, `endet_bei_vp`, `verkehrsrichtung`, `verkehrsebene`, street class, and OKSTRA identifiers.
- `road_level` is copied from `verkehrsebene`; it is not a height. Do not turn it directly into metres without a documented vertical model.
- `bearing_deg` is a start-to-end summary of the longest source line in UTM grid coordinates. Use per-vertex tangents for mesh frames, curves, junctions, and lane placement.
- A centerline does not encode complete lane topology, carriageway width, or a driveable mesh. Use the surveyed carriageway polygons as a separate, older geometric reference and reconcile differences explicitly.

## Pavement markings and signs

- `pavement_marking_lines`: use the full line geometry. Source `fbl` is retained in `marking_code`; no universal width or dash pattern is inferred.
- `pavement_marking_areas`: use polygon geometry and source `fbf`.
- `pavement_marking_symbols`: points and `pikt_nr` are published, but rotation is not. A blank bearing means unknown; do not present an inferred rotation as observed.
- `traffic_signs`: `sign_code_stvo` may contain multiple StVO numbers. Mounting and location fields are retained. Sign facing is not supplied.
- Offset generated marking meshes only enough to avoid z-fighting with your road surface. That rendering offset is a project choice, not a surveyed elevation.
- The road survey dates from 2014–2015. Treat it as a historical reconstruction source unless changes are verified.

## Surfaces and condition

`carriageway_surfaces`, `sidewalk_surfaces`, `cycleway_surfaces`, and `parking_areas` retain raw `material` values in `surface_material_code`. Build a project-specific material mapping only after verifying the publisher's code list or documenting your own artistic mapping.

No citywide pavement-condition score is included. Do not convert material, polygon size, age, or source feature type into a condition label.

`sidewalk_crossings` is a convenience English filename for `Gehwegüberfahrt`. It is not proof of a zebra marking; use actual marking geometry for those.

## Buildings

- Extrude `building_footprints` only from a documented height source.
- `height_m` is populated only when a numeric published `hoh` value exists. `levels_above_ground` and `levels_below_ground` copy ALKIS `aog` and `aug`.
- If height is missing, leaving it missing is valid. If your project estimates height from levels, label the result as your derived estimate and store the multiplier and assumption separately.
- Footprints, roof forms, façade textures, and terrain elevation are different inputs. This package does not claim to be a LoD2/LoD3 model.

## Trees and street assets

- For `street_trees` and `park_trees`, use `art_bot`, `art_dtsch`, genus/group fields, and the published `height_m`, `crown_diameter_m`, and `trunk_circumference_cm` to select and scale instances.
- A zero or blank crown/height value is not a measured miniature tree; treat it as missing according to the source semantics.
- Park-tree coverage is partial. Do not interpret absence of a point as absence of a real tree.
- Bollards, poles, shelters, railings, walls, and bicycle parking can be instanced from their geometry/anchors, but dimensions and orientation must come from the source or your explicitly labeled asset rules.

## Elevation and vertical placement

This package contains no citywide terrain raster or complete vertical datum model. Source Z coordinates are preserved if a service supplies them, but their presence is not guaranteed. Use an appropriate Berlin terrain product, document its vertical CRS and epoch, and sample it during mesh generation. Bridge/tunnel level fields are not a substitute for terrain or clearance modeling.

## Performance suggestions

- Stream files; several layers contain hundreds of thousands of features.
- Cook immutable source geometry into engine-native assets and retain the GeoJSON/CSV as the reproducible source snapshot.
- Merge static geometry by tile and material, instance repeated assets, and generate project-specific LODs after validating silhouettes and collision needs.
- Keep planning, historical, current-network, and derived estimate layers in separate import channels so they cannot be enabled accidentally as one current world state.
