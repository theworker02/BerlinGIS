#!/usr/bin/env python3
"""Build the BerlinGIS public-source GeoJSON/CSV snapshot from Berlin WFS services."""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import requests
from pyproj import Transformer
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

ROOT = Path(os.environ.get("BERLINGIS_BUILD_ROOT", str(Path(__file__).resolve().parents[1])))
GEOJSON_DIR = ROOT / "data" / "geojson"
CSV_DIR = ROOT / "data" / "csv"
CATALOG_DIR = ROOT / "data" / "catalog"
for _directory in (GEOJSON_DIR, CSV_DIR, CATALOG_DIR, ROOT / "logs"):
    _directory.mkdir(parents=True, exist_ok=True)
BASE_WFS = "https://gdi.berlin.de/services/wfs"
RETRIEVED_UTC = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
LICENSE_ZERO = "Datenlizenz Deutschland – Zero – Version 2.0 (dl-de-zero-2.0)"
PUB_MOBILITY = "Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt Berlin"
PUB_URBAN = "Senatsverwaltung für Stadtentwicklung, Bauen und Wohnen Berlin"
SURVEY_META = "https://daten.berlin.de/datensaetze/strassenbefahrung-2014-wfs-a6b235f6"
DETAIL_META = "https://daten.berlin.de/datensaetze/detailnetz-berlin-wfs-4f2045ef"
ALKIS_META = "https://daten.berlin.de/datensaetze/alkis-berlin-amtliches-liegenschaftskatasterinformationssystem-wfs-66e083ae"
BUILDING_META = "https://daten.berlin.de/datensaetze/alkis-berlin-gebaude-wfs-728b368a"
TREE_META = "https://daten.berlin.de/datensaetze/baumbestand-berlin-wfs-48ad3a23"
PARK_META = "https://daten.berlin.de/datensaetze/grunanlagenbestand-berlin-einschliesslich-der-offentlichen-spielplatze-wfs-737fd0a4"
PED_META = "https://daten.berlin.de/datensaetze/fussgangernetz-wfs-f1995e5e"
BIKE_PLAN_META = "https://daten.berlin.de/datensaetze/radverkehrsnetz-wfs-086cf065"
BIKE_META = "https://daten.berlin.de/datensaetze/radverkehrsanlagen-wfs-0c37901e"
BIKE_STREET_META = "https://daten.berlin.de/datensaetze/fahrradstrassen-wfs-3af900bb"
_thread_local = threading.local()


def L(dataset_id, service, type_name, title, domain, description, vintage, publisher=PUB_MOBILITY,
      metadata_url=SURVEY_META, license_name=LICENSE_ZERO, page_size=50000):
    return dict(dataset_id=dataset_id, service=service, type_name=type_name, title=title, domain=domain,
                description=description, vintage=vintage, publisher=publisher, metadata_url=metadata_url,
                license=license_name, page_size=page_size)


def S(dataset_id, type_name, title, description, domain="Road survey 2014–2015"):
    return L(dataset_id, "strassenbefahrung", "strassenbefahrung:" + type_name, title, domain,
             description, "2014–2015 survey; individual attributes may contain other observation dates")


LAYERS = [
    L("administrative_districts", "alkis_bezirke", "alkis_bezirke:bezirksgrenzen", "Administrative districts", "Administrative context", "Berlin district boundaries.", "Current WFS snapshot", PUB_URBAN, ALKIS_META),
    L("administrative_localities", "alkis_ortsteile", "alkis_ortsteile:ortsteile", "Administrative localities", "Administrative context", "Berlin locality (Ortsteil) boundaries.", "Current WFS snapshot", PUB_URBAN, ALKIS_META),
    L("road_centerlines", "detailnetz", "detailnetz:c_strassenabschnitte", "Road centerlines", "Road network", "Detailed street-segment node-edge model with names, classes, direction, district, road level, endpoints and OKSTRA IDs.", "Current WFS snapshot", metadata_url=DETAIL_META),
    L("road_nodes", "detailnetz", "detailnetz:a_verbindungspunkte", "Road network nodes", "Road network", "Connection points for the detailed street network.", "Current WFS snapshot", metadata_url=DETAIL_META),
    L("engineering_structures", "detailnetz", "detailnetz:b_bauwerke", "Engineering structures", "Bridges and tunnels", "Bridge and tunnel linework linked to detailed-network sections.", "Current WFS snapshot", metadata_url=DETAIL_META),
    L("pedestrian_network_edges", "fussgaengernetz", "fussgaengernetz:b_strassenelemente", "Pedestrian network edges", "Walking network", "Pedestrian node-edge street elements; independent of the motor-road network.", "Source updated 2019-05-14; WFS snapshot", metadata_url=PED_META),
    L("pedestrian_network_nodes", "fussgaengernetz", "fussgaengernetz:a_verbindungspunkte", "Pedestrian network nodes", "Walking network", "Connection points for the pedestrian network.", "Source updated 2019-05-14; WFS snapshot", metadata_url=PED_META),
    L("bicycle_network_plan", "radverkehrsnetz", "radverkehrsnetz:radverkehrsnetz", "Bicycle network plan", "Planned cycling", "Conceptual cycling network under the Berlin Mobility Act; existence and priority attributes distinguish planned from existing sections.", "Planning dataset; WFS snapshot", metadata_url=BIKE_PLAN_META),
    L("bicycle_facilities", "radverkehrsanlagen", "radverkehrsanlagen:b_radverkehrsanlagen", "Bicycle facilities", "Existing cycling", "Published cycle facilities including cycle lanes and related infrastructure.", "Source updated 2020-09-15; WFS snapshot", metadata_url=BIKE_META),
    L("bus_only_lanes", "radverkehrsanlagen", "radverkehrsanlagen:c_bussonderfahrstreifen", "Bus-only lanes", "Road network", "Published bus-only lanes associated with the cycling-facility dataset.", "Source updated 2020-09-15; WFS snapshot", metadata_url=BIKE_META),
    L("bicycle_facility_signs", "radverkehrsanlagen", "radverkehrsanlagen:a_verkehrszeichen", "Bicycle-facility signs", "Existing cycling", "Traffic signs published as part of the cycling-facility dataset.", "Source updated 2020-09-15; WFS snapshot", metadata_url=BIKE_META),
    L("bicycle_streets", "fahrradstrassen", "fahrradstrassen:fahrradstrassen", "Bicycle streets", "Existing cycling", "Designated bicycle streets.", "Current WFS snapshot", metadata_url=BIKE_STREET_META),
    S("traffic_signs", "aa_verkehrszeichen", "Traffic signs", "Point inventory with StVO sign codes, mounting, street, district and observation date.", "Traffic signs"),
    S("pavement_marking_lines", "be_fahrbahnmarkierunglinie", "Pavement-marking lines", "Surveyed linear pavement-marking geometry and source marking codes.", "Pavement markings"),
    S("pavement_marking_areas", "bp_fahrbahnmarkierung_flaeche", "Pavement-marking areas", "Surveyed polygonal pavement-marking geometry and source marking codes.", "Pavement markings"),
    S("pavement_marking_symbols", "an_fahrbahnmarkierung_piktogramm", "Pavement-marking symbols", "Point locations and source codes for pavement-marking pictograms; orientation is not published.", "Pavement markings"),
    S("carriageway_surfaces", "cm_fahrbahn", "Carriageway surfaces", "Surveyed carriageway polygons with raw surface-material codes; not pavement-condition ratings.", "Road surfaces"),
    S("curb_lines", "bd_bordstein", "Curb lines", "Surveyed curb linework with source curb attributes.", "Curbs and edges"),
    S("sidewalk_surfaces", "cl_gehweg", "Sidewalk surfaces", "Surveyed sidewalk polygons with raw material and sidewalk attributes; not an accessibility-condition inventory.", "Pedestrian surfaces"),
    S("cycleway_surfaces", "ch_radweg", "Cycleway surfaces", "Surveyed cycleway polygons with material and use codes.", "Cycling surfaces"),
    S("parking_areas", "ck_parkflaeche", "Parking areas", "Surveyed public-street-space parking polygons with type and material codes.", "Parking"),
    S("sidewalk_crossings", "by_gehwegueberfahrt", "Sidewalk crossings", "Surveyed Gehwegüberfahrt polygons; preserve the German source semantics rather than treating every feature as a zebra crossing.", "Pedestrian surfaces"),
    S("pedestrian_zones", "cj_fussgaengerzone", "Pedestrian zones", "Surveyed pedestrian-zone polygons.", "Pedestrian surfaces"),
    S("public_squares", "ci_oeffentlicher_platz", "Public squares", "Surveyed public-square polygons.", "Public realm"),
    S("bus_stop_areas", "ca_haltebereich_bus", "Bus stop areas", "Surveyed bus stopping-area polygons.", "Transit"),
    S("bus_waiting_areas", "cb_haltestellenwartebereich", "Bus waiting areas", "Surveyed transit waiting-area polygons.", "Transit"),
    S("transit_shelters", "br_fahrgastunterstand", "Transit shelters", "Surveyed passenger-shelter polygons.", "Transit"),
    S("bicycle_parking", "bq_fahrradstaender", "Bicycle parking", "Surveyed bicycle-rack polygons with capacity attributes where published.", "Cycling assets"),
    S("speed_tables", "bx_fahrbahnschwelle", "Speed tables", "Surveyed raised carriageway-table polygons.", "Traffic calming"),
    S("stairs", "cc_treppe", "Stairs", "Surveyed stair polygons with source attributes.", "Pedestrian assets"),
    S("ramps", "cd_rampe", "Ramps", "Surveyed ramp polygons; coverage is limited to the survey inventory.", "Accessibility"),
    S("tactile_attention_fields", "bw_aufmerksamkeitsfeld", "Tactile attention fields", "Surveyed tactile/attention-field polygons and source codes.", "Accessibility"),
    S("tactile_attention_strips", "bc_aufmerksamkeitsstreifen", "Tactile attention strips", "Surveyed tactile/attention-strip lines and source codes.", "Accessibility"),
    S("traffic_signal_poles", "at_mast_lsa", "Traffic-signal poles", "Surveyed signal-pole points and published mounting attributes; no controller or operational data.", "Traffic signals"),
    S("street_poles", "as_mast", "Street poles", "Surveyed general pole locations; pole function is not assumed.", "Street assets"),
    S("railings", "bf_gelaender", "Railings", "Surveyed railing linework.", "Street assets"),
    S("guardrails", "bg_leitplanke", "Guardrails", "Surveyed guardrail linework.", "Street assets"),
    S("walls", "bh_mauer", "Walls", "Surveyed wall linework.", "Street assets"),
    S("bollards", "av_poller", "Bollards", "Surveyed bollard point inventory.", "Street assets"),
    S("induction_loops", "bs_induktionsschleife", "Induction loops", "Surveyed induction-loop polygons; no live signal operations.", "Traffic signals"),
    S("clearance_heights", "al_durchfahrtshoehe", "Clearance heights", "Surveyed clearance-height points and attributes.", "Bridges and tunnels"),
    S("street_boundary_lines", "bk_strassenbegrenzung", "Street boundary lines", "Surveyed street-boundary linework.", "Curbs and edges"),
    S("median_strips", "cf_trennstreifen", "Median strips", "Surveyed separating/median-strip polygons.", "Road surfaces"),
    S("tram_trackbeds", "bz_gleiskoerper_strab", "Tram trackbeds", "Surveyed tram-trackbed polygons; not a complete rail-centerline network.", "Rail context"),
    L("parks", "gruenanlagen", "gruenanlagen:gruenanlagen", "Parks and green spaces", "Parks", "Dedicated public green-space polygons with names and planning attributes.", "Current WFS snapshot", metadata_url=PARK_META),
    L("playgrounds", "gruenanlagen", "gruenanlagen:spielplaetze", "Playgrounds", "Parks", "Public playground polygons with names and published attributes.", "Current WFS snapshot", metadata_url=PARK_META),
    L("land_use_areas", "alkis", "alkis:tatsaechlichenutzungflaechen", "Actual land-use areas", "Land use", "ALKIS actual land-use polygons with original German classification fields.", "Current WFS snapshot", PUB_URBAN, ALKIS_META),
    L("water_vegetation_areas", "alkis", "alkis:gewaesservegetationflaechen", "Water and vegetation areas", "Water and vegetation", "ALKIS water/vegetation polygons; inspect bezeich, bezbws and related source fields for class semantics.", "Current WFS snapshot", PUB_URBAN, ALKIS_META),
    L("vegetation_lines", "alkis", "alkis:gewaesservegetationlinien", "Vegetation lines", "Water and vegetation", "ALKIS linear vegetation features such as hedge edges.", "Current WFS snapshot", PUB_URBAN, ALKIS_META),
    L("building_footprints", "alkis_gebaeude", "alkis_gebaeude:gebaeude", "Building footprints", "3D buildings", "ALKIS building footprints with function, published levels, height/address fields where supplied; no height is estimated when absent.", "Current WFS snapshot", PUB_URBAN, BUILDING_META),
    L("street_trees", "baumbestand", "baumbestand:strassenbaeume", "Street trees", "3D vegetation", "Street-tree points with species, planting year, age, crown diameter, trunk circumference and published height.", "Source updated 2026-04-09; WFS snapshot", metadata_url=TREE_META),
    L("park_trees", "baumbestand", "baumbestand:anlagenbaeume", "Park trees", "3D vegetation", "Published trees in green spaces; the publisher describes this as partial coverage, not every Berlin park tree.", "Source updated 2026-04-09; WFS snapshot", metadata_url=TREE_META),
]

COMMON_FIELDS = [
    "feature_id", "dataset_id", "source_feature_id", "source_vintage", "retrieved_utc", "geometry_type",
    "anchor_lon", "anchor_lat", "utm33n_x", "utm33n_y", "tile_1km", "tile_5km", "length_m", "area_m2",
    "bearing_deg", "start_lon", "start_lat", "end_lon", "end_lat", "road_level", "surface_material_code",
    "marking_code", "sign_code_stvo", "height_m", "height_source_field", "levels_above_ground",
    "levels_below_ground", "crown_diameter_m", "trunk_circumference_cm", "geometry_valid_source",
    "bbox_min_lon", "bbox_min_lat", "bbox_max_lon", "bbox_max_lat", "geometry_geojson"
]


def session():
    if not hasattr(_thread_local, "session"):
        s = requests.Session()
        s.headers.update({"User-Agent": "BerlinGIS-public-source-dataset-builder/1.0", "Connection": "close"})
        _thread_local.session = s
        _thread_local.transformer = Transformer.from_crs(25833, 4326, always_xy=True)
    return _thread_local.session


def transformer():
    session()
    return _thread_local.transformer


def request_json(url, params, attempts=5):
    last = None
    for attempt in range(attempts):
        try:
            r = requests.get(url, params=params, headers={"User-Agent": "BerlinGIS-public-source-dataset-builder/1.0", "Connection": "close"}, timeout=(20, 90))
            r.raise_for_status()
            data = r.json()
            if data.get("type") != "FeatureCollection":
                raise ValueError("WFS response is not a FeatureCollection")
            return data
        except Exception as exc:
            last = exc
            if attempt + 1 < attempts:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"WFS request failed after {attempts} attempts: {last}")


def get_schema(layer):
    url = f"{BASE_WFS}/{layer['service']}"
    r = requests.get(url, params={"service": "WFS", "version": "2.0.0", "request": "DescribeFeatureType",
                                   "typenames": layer["type_name"]},
                       headers={"User-Agent": "BerlinGIS-public-source-dataset-builder/1.0", "Connection": "close"}, timeout=(20, 90))
    r.raise_for_status()
    root = ET.fromstring(r.content)
    ns = {"xsd": "http://www.w3.org/2001/XMLSchema"}
    fields = []
    for element in root.findall(".//xsd:element", ns):
        name = element.attrib.get("name")
        if not name or name == layer["type_name"].split(":")[-1]:
            continue
        typ = element.attrib.get("type", "")
        if "GeometryPropertyType" in typ or name == "geom":
            continue
        doc = element.find("xsd:annotation/xsd:documentation", ns)
        fields.append({"name": name, "type": typ.replace("xsd:", ""),
                       "description_de": (doc.text or "").strip() if doc is not None and doc.text else "",
                       "nullable": element.attrib.get("nillable", "")})
    return fields


def round_number(value, digits=3):
    return round(float(value), digits) if value is not None and math.isfinite(float(value)) else None


def transform_coordinates(coords, tx):
    if not coords:
        return coords
    if isinstance(coords[0], (int, float)):
        lon, lat = tx.transform(coords[0], coords[1])
        out = [round(lon, 7), round(lat, 7)]
        if len(coords) > 2:
            out.extend(coords[2:])
        return out
    return [transform_coordinates(part, tx) for part in coords]


def transform_geometry(geometry, tx):
    if geometry is None:
        return None
    return {"type": geometry["type"], "coordinates": transform_coordinates(geometry["coordinates"], tx)}


def longest_line(geom):
    if geom.geom_type == "LineString":
        return geom
    if geom.geom_type == "MultiLineString":
        return max(geom.geoms, key=lambda g: g.length, default=None)
    return None


def bearing_and_endpoints(geom):
    line = longest_line(geom)
    if line is None or len(line.coords) < 2 or line.length == 0:
        return None, None, None
    start, end = line.coords[0], line.coords[-1]
    bearing = (math.degrees(math.atan2(end[0] - start[0], end[1] - start[1])) + 360) % 360
    return round(bearing, 3), start, end


def numeric(value):
    if value in (None, "", " "):
        return None
    try:
        result = float(str(value).replace(",", "."))
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def derived_properties(layer, feature_id, geom, geometry_wgs84, valid):
    props = {
        "feature_id": feature_id,
        "dataset_id": layer["dataset_id"],
        "source_feature_id": feature_id,
        "source_vintage": layer["vintage"],
        "retrieved_utc": RETRIEVED_UTC,
        "geometry_type": geometry_wgs84["type"] if geometry_wgs84 else None,
        "anchor_lon": None, "anchor_lat": None, "utm33n_x": None, "utm33n_y": None,
        "tile_1km": None, "tile_5km": None, "length_m": None, "area_m2": None,
        "bearing_deg": None, "start_lon": None, "start_lat": None, "end_lon": None, "end_lat": None,
        "road_level": None, "surface_material_code": None, "marking_code": None, "sign_code_stvo": None,
        "height_m": None, "height_source_field": None, "levels_above_ground": None,
        "levels_below_ground": None, "crown_diameter_m": None, "trunk_circumference_cm": None,
        "geometry_valid_source": bool(valid),
    }
    if geom is None or geom.is_empty:
        return props
    try:
        if geom.geom_type == "Point":
            anchor = geom
        elif geom.geom_type in ("LineString", "MultiLineString"):
            anchor = geom.interpolate(0.5, normalized=True)
        else:
            anchor = geom.representative_point()
    except Exception:
        anchor = geom.centroid
    props["utm33n_x"] = round(anchor.x, 3)
    props["utm33n_y"] = round(anchor.y, 3)
    lon, lat = transformer().transform(anchor.x, anchor.y)
    props["anchor_lon"], props["anchor_lat"] = round(lon, 7), round(lat, 7)
    props["tile_1km"] = f"33U_{math.floor(anchor.x / 1000):03d}_{math.floor(anchor.y / 1000):04d}"
    props["tile_5km"] = f"33U_{math.floor(anchor.x / 5000):03d}_{math.floor(anchor.y / 5000):04d}"
    if geom.geom_type in ("LineString", "MultiLineString"):
        props["length_m"] = round(geom.length, 3)
    elif geom.geom_type in ("Polygon", "MultiPolygon"):
        props["area_m2"] = round(geom.area, 3)
    bearing, start, end = bearing_and_endpoints(geom)
    props["bearing_deg"] = bearing
    if start is not None:
        slon, slat = transformer().transform(start[0], start[1])
        elon, elat = transformer().transform(end[0], end[1])
        props.update(start_lon=round(slon, 7), start_lat=round(slat, 7),
                     end_lon=round(elon, 7), end_lat=round(elat, 7))
    return props


def enrich_properties(layer, source, derived):
    props = dict(source)
    props.update(derived)
    props["road_level"] = source.get("verkehrsebene")
    props["surface_material_code"] = source.get("material")
    props["marking_code"] = source.get("fbl") or source.get("fbf") or source.get("pikt_nr")
    props["sign_code_stvo"] = source.get("vkz_zeiche")
    if numeric(source.get("baumhoehe")) is not None:
        props["height_m"] = numeric(source.get("baumhoehe"))
        props["height_source_field"] = "baumhoehe"
    elif numeric(source.get("hoh")) is not None:
        props["height_m"] = numeric(source.get("hoh"))
        props["height_source_field"] = "hoh"
    props["levels_above_ground"] = source.get("aog")
    props["levels_below_ground"] = source.get("aug")
    props["crown_diameter_m"] = source.get("kronedurch")
    props["trunk_circumference_cm"] = source.get("stammumfg")
    return props


def csv_value(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def export_layer_sharded(layer, force=False):
    """Export a layer, rotating plain-text files before the workspace file-size ceiling."""
    dataset_id = layer["dataset_id"]
    report_path = ROOT / "logs" / f"{dataset_id}.report.json"
    single_geojson = GEOJSON_DIR / f"{dataset_id}.geojson"
    single_csv = CSV_DIR / f"{dataset_id}.csv"
    if not force and report_path.exists():
        previous = json.loads(report_path.read_text(encoding="utf-8"))
        expected_files = [ROOT / part["file"] for key in ("geojson_parts", "csv_parts")
                          for part in previous.get(key, [])]
        if not expected_files:
            expected_files = [single_geojson, single_csv]
        if all(path.is_file() for path in expected_files):
            print(f"SKIP {dataset_id}: completed export exists", flush=True)
            return previous
        print(f"REBUILD {dataset_id}: report exists but exported files are incomplete", flush=True)
    for old_path in [single_geojson, single_csv, *GEOJSON_DIR.glob(f"{dataset_id}.part_*.geojson"),
                     *CSV_DIR.glob(f"{dataset_id}.part_*.csv")]:
        if old_path.exists():
            old_path.unlink()
    started = time.time()
    print(f"START {dataset_id} ({layer['type_name']})", flush=True)
    schema = get_schema(layer)
    source_fields = [f["name"] for f in schema]
    url = f"{BASE_WFS}/{layer['service']}"
    params = {"service": "WFS", "version": "2.0.0", "request": "GetFeature",
              "typenames": layer["type_name"], "outputFormat": "application/json",
              "count": layer["page_size"], "startIndex": 0}
    page = request_json(url, params)
    expected = int(page.get("numberMatched", page.get("totalFeatures", 0)))
    max_part_bytes = 64 * 1024 * 1024
    part_number = 0
    part_feature_count = 0
    gj = cf = writer = None
    current_geojson_tmp = current_csv_tmp = None
    current_geojson_final = current_csv_final = None
    geojson_parts, csv_parts = [], []
    seen = set()
    duplicate_count = null_geometry = invalid_geometry = exported = 0
    global_bounds = [None, None, None, None]

    def paths_for_part(number):
        if number == 1:
            return single_geojson, single_csv
        return (GEOJSON_DIR / f"{dataset_id}.part_{number:04d}.geojson",
                CSV_DIR / f"{dataset_id}.part_{number:04d}.csv")

    def open_part(number):
        nonlocal gj, cf, writer, current_geojson_tmp, current_csv_tmp
        nonlocal current_geojson_final, current_csv_final, part_feature_count
        current_geojson_final, current_csv_final = paths_for_part(number)
        current_geojson_tmp = current_geojson_final.with_suffix(current_geojson_final.suffix + ".partial")
        current_csv_tmp = current_csv_final.with_suffix(current_csv_final.suffix + ".partial")
        gj = open(current_geojson_tmp, "w", encoding="utf-8", newline="", buffering=8 * 1024 * 1024)
        cf = open(current_csv_tmp, "w", encoding="utf-8", newline="", buffering=8 * 1024 * 1024)
        writer = csv.writer(cf, lineterminator="\n")
        writer.writerow(COMMON_FIELDS + source_fields)
        gj.write('{"type":"FeatureCollection","name":' + json.dumps(dataset_id) + ',"features":[')
        part_feature_count = 0

    def close_part(number):
        nonlocal gj, cf, current_geojson_final, current_csv_final
        gj.write('],"metadata":' + json.dumps({"dataset_id": dataset_id, "part": number,
                 "crs": "EPSG:4326", "source_type_name": layer["type_name"],
                 "source_vintage": layer["vintage"], "retrieved_utc": RETRIEVED_UTC},
                 ensure_ascii=False, separators=(",", ":")) + "}")
        gj.close()
        cf.close()
        os.replace(current_geojson_tmp, current_geojson_final)
        os.replace(current_csv_tmp, current_csv_final)
        if number == 1 and part_number > 1:
            renamed_gj = GEOJSON_DIR / f"{dataset_id}.part_0001.geojson"
            renamed_csv = CSV_DIR / f"{dataset_id}.part_0001.csv"
            os.replace(current_geojson_final, renamed_gj)
            os.replace(current_csv_final, renamed_csv)
            current_geojson_final, current_csv_final = renamed_gj, renamed_csv
        geojson_parts.append({"file": str(current_geojson_final.relative_to(ROOT)),
                              "feature_count": part_feature_count, "bytes": current_geojson_final.stat().st_size,
                              "sha256": sha256(current_geojson_final)})
        csv_parts.append({"file": str(current_csv_final.relative_to(ROOT)),
                          "feature_count": part_feature_count, "bytes": current_csv_final.stat().st_size,
                          "sha256": sha256(current_csv_final)})

    try:
        part_number = 1
        open_part(part_number)
        while True:
            features = page.get("features", [])
            for feature in features:
                source_id = str(feature.get("id") or f"{dataset_id}.{exported + 1}")
                feature_id = f"berlin:{dataset_id}:{source_id}"
                if feature_id in seen:
                    duplicate_count += 1
                seen.add(feature_id)
                source = feature.get("properties") or {}
                source_geometry = feature.get("geometry")
                geometry_wgs84 = transform_geometry(source_geometry, transformer()) if source_geometry else None
                geom = None
                valid = False
                if source_geometry:
                    try:
                        geom = shape(source_geometry)
                        valid = bool(geom.is_valid)
                        if not valid:
                            invalid_geometry += 1
                    except Exception:
                        invalid_geometry += 1
                else:
                    null_geometry += 1
                derived = derived_properties(layer, feature_id, geom, geometry_wgs84, valid)
                derived["source_feature_id"] = source_id
                props = enrich_properties(layer, source, derived)
                out_feature = {"type": "Feature", "id": source_id, "properties": props, "geometry": geometry_wgs84}
                if geometry_wgs84:
                    minx, miny, maxx, maxy = geom.bounds
                    tx = transformer()
                    p1, p2 = tx.transform(minx, miny), tx.transform(maxx, maxy)
                    bbox = [round(min(p1[0], p2[0]), 7), round(min(p1[1], p2[1]), 7),
                            round(max(p1[0], p2[0]), 7), round(max(p1[1], p2[1]), 7)]
                    out_feature["bbox"] = bbox
                    for i, value in enumerate(bbox):
                        if global_bounds[i] is None:
                            global_bounds[i] = value
                        elif i < 2:
                            global_bounds[i] = min(global_bounds[i], value)
                        else:
                            global_bounds[i] = max(global_bounds[i], value)
                    props["bbox_min_lon"], props["bbox_min_lat"], props["bbox_max_lon"], props["bbox_max_lat"] = bbox
                else:
                    props["bbox_min_lon"] = props["bbox_min_lat"] = props["bbox_max_lon"] = props["bbox_max_lat"] = None
                if part_feature_count:
                    gj.write(",")
                gj.write(json.dumps(out_feature, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
                common_values = [props.get(k) for k in COMMON_FIELDS[:-1]]
                common_values.append(json.dumps(geometry_wgs84, ensure_ascii=False, separators=(",", ":")) if geometry_wgs84 else "")
                writer.writerow([csv_value(v) for v in common_values] + [csv_value(source.get(k)) for k in source_fields])
                exported += 1
                part_feature_count += 1
                if exported % 50000 == 0:
                    print(f"PROGRESS {dataset_id}: {exported}/{expected}", flush=True)
                if gj.tell() >= max_part_bytes or cf.tell() >= max_part_bytes:
                    part_number += 1
                    close_part(part_number - 1)
                    open_part(part_number)
            returned = len(features)
            next_index = int(page.get("numberReturned", returned)) + int(params["startIndex"])
            if returned == 0 or next_index >= expected:
                break
            params["startIndex"] = next_index
            print(f"PAGE {dataset_id}: startIndex={next_index}/{expected}", flush=True)
            page = request_json(url, params)
        close_part(part_number)
        if exported != expected:
            raise RuntimeError(f"Count mismatch for {dataset_id}: expected {expected}, exported {exported}")
    except Exception:
        if gj is not None and not gj.closed:
            gj.close()
        if cf is not None and not cf.closed:
            cf.close()
        for path in [single_geojson, single_csv, current_geojson_tmp, current_csv_tmp,
                     *GEOJSON_DIR.glob(f"{dataset_id}.part_*.geojson"), *CSV_DIR.glob(f"{dataset_id}.part_*.csv")]:
            if path and path.exists():
                path.unlink()
        raise
    report = {
        "dataset_id": dataset_id, "expected_feature_count": expected, "exported_feature_count": exported,
        "null_geometry_count": null_geometry, "invalid_source_geometry_count": invalid_geometry,
        "duplicate_derived_feature_id_count": duplicate_count, "bbox_wgs84": global_bounds,
        "geojson_bytes": sum(p["bytes"] for p in geojson_parts), "csv_bytes": sum(p["bytes"] for p in csv_parts),
        "geojson_sha256": geojson_parts[0]["sha256"] if len(geojson_parts) == 1 else "",
        "csv_sha256": csv_parts[0]["sha256"] if len(csv_parts) == 1 else "",
        "geojson_parts": geojson_parts, "csv_parts": csv_parts,
        "elapsed_seconds": round(time.time() - started, 3), "schema": schema, "status": "complete"
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE {dataset_id}: {exported} features, {len(geojson_parts)} parts in {report['elapsed_seconds']}s", flush=True)
    return report


def write_catalogs(reports):
    catalog_fields = ["dataset_id", "title", "description", "domain", "feature_count", "geometry_types",
                      "coordinate_reference_system", "source_crs", "source_type_name", "publisher",
                      "source_endpoint", "metadata_url", "source_vintage", "retrieved_utc", "license",
                      "export_formats", "geojson_file", "csv_file", "geojson_part_count", "csv_part_count",
                      "geojson_bytes", "csv_bytes", "geojson_sha256", "csv_sha256", "limitations"]
    with open(CATALOG_DIR / "dataset_catalog.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=catalog_fields, lineterminator="\n")
        writer.writeheader()
        for layer in LAYERS:
            if layer["dataset_id"] not in reports:
                continue
            report = reports[layer["dataset_id"]]
            writer.writerow({
                "dataset_id": layer["dataset_id"], "title": layer["title"], "description": layer["description"],
                "domain": layer["domain"], "feature_count": report["exported_feature_count"],
                "geometry_types": "See GeoJSON; source geometry preserved",
                "coordinate_reference_system": "WGS 84 longitude/latitude (EPSG:4326 / OGC:CRS84)",
                "source_crs": "EPSG:25833 (ETRS89 / UTM zone 33N)", "source_type_name": layer["type_name"],
                "publisher": layer["publisher"], "source_endpoint": f"{BASE_WFS}/{layer['service']}",
                "metadata_url": layer["metadata_url"], "source_vintage": layer["vintage"],
                "retrieved_utc": RETRIEVED_UTC, "license": layer["license"],
                "export_formats": "GeoJSON; UTF-8 CSV with complete geometry_geojson",
                "geojson_file": f"data/geojson/{layer['dataset_id']}.part_*.geojson" if len(report.get("geojson_parts", [{}])) > 1 else f"data/geojson/{layer['dataset_id']}.geojson",
                "csv_file": f"data/csv/{layer['dataset_id']}.part_*.csv" if len(report.get("csv_parts", [{}])) > 1 else f"data/csv/{layer['dataset_id']}.csv",
                "geojson_part_count": len(report.get("geojson_parts", [{}])),
                "csv_part_count": len(report.get("csv_parts", [{}])),
                "geojson_bytes": report["geojson_bytes"], "csv_bytes": report["csv_bytes"],
                "geojson_sha256": report["geojson_sha256"], "csv_sha256": report["csv_sha256"],
                "limitations": "Snapshot; see README and layer description. Empty values are unknown, not zero/false."
            })
    with open(CATALOG_DIR / "checksums.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["dataset_id", "format", "part", "file", "feature_count", "bytes", "sha256"])
        for layer in LAYERS:
            dataset_id = layer["dataset_id"]
            if dataset_id not in reports:
                continue
            report = reports[dataset_id]
            for fmt, key, extension in [("GeoJSON", "geojson_parts", "geojson"), ("CSV", "csv_parts", "csv")]:
                parts = report.get(key)
                if not parts:
                    parts = [{"file": f"data/{extension}/{dataset_id}.{extension}",
                              "feature_count": report["exported_feature_count"],
                              "bytes": report[f"{extension}_bytes"], "sha256": report[f"{extension}_sha256"]}]
                for index, part in enumerate(parts, 1):
                    writer.writerow([dataset_id, fmt, index, part["file"], part["feature_count"],
                                     part["bytes"], part["sha256"]])
    with open(CATALOG_DIR / "field_dictionary.csv", "w", encoding="utf-8", newline="") as f:
        fields = ["dataset_id", "field_name", "data_type", "description_de", "nullable", "role"]
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        common_descriptions = {
            "feature_id": "Derived package identifier; source_feature_id retains the WFS ID.",
            "dataset_id": "Package layer name.", "source_feature_id": "Original WFS feature ID.",
            "source_vintage": "Published temporal scope; not a claim of current field conditions.",
            "retrieved_utc": "UTC retrieval timestamp for this package.",
            "anchor_lon": "Derived WGS84 placement anchor: point, line midpoint, or polygon representative point.",
            "anchor_lat": "Derived WGS84 placement anchor latitude.",
            "utm33n_x": "Derived anchor easting in EPSG:25833, metres.",
            "utm33n_y": "Derived anchor northing in EPSG:25833, metres.",
            "tile_1km": "Derived centroid/anchor tile assignment; geometry may cross tile boundaries.",
            "tile_5km": "Derived 5 km anchor tile assignment; geometry may cross tile boundaries.",
            "length_m": "Derived source-geometry length in EPSG:25833.",
            "area_m2": "Derived source-geometry area in EPSG:25833.",
            "bearing_deg": "Derived summary grid bearing from longest-line start to end, clockwise from UTM north; not per-vertex orientation.",
            "road_level": "Copied from source verkehrsebene where available; not height in metres.",
            "surface_material_code": "Raw source material code; not decoded into an invented material or condition.",
            "marking_code": "Raw source fbl, fbf or pikt_nr value.",
            "sign_code_stvo": "Raw source StVO sign number(s).",
            "height_m": "Published numeric height only; never estimated by this package.",
            "geometry_valid_source": "Shapely validity test on source geometry; source geometry is not repaired.",
            "geometry_geojson": "Complete WGS84 geometry encoded as GeoJSON text within CSV."
        }
        for layer in LAYERS:
            if layer["dataset_id"] not in reports:
                continue
            for name in COMMON_FIELDS:
                writer.writerow({"dataset_id": layer["dataset_id"], "field_name": name, "data_type": "derived/source",
                                 "description_de": common_descriptions.get(name, "Common package field; see README."),
                                 "nullable": "true", "role": "geometry" if name == "geometry_geojson" else "derived"})
            for field in reports[layer["dataset_id"]]["schema"]:
                writer.writerow({"dataset_id": layer["dataset_id"], "field_name": field["name"],
                                 "data_type": field["type"], "description_de": field["description_de"],
                                 "nullable": field["nullable"], "role": "source"})
    with open(CATALOG_DIR / "quality_report.csv", "w", encoding="utf-8", newline="") as f:
        fields = ["dataset_id", "expected_feature_count", "exported_feature_count", "null_geometry_count",
                  "invalid_source_geometry_count", "duplicate_derived_feature_id_count", "bbox_wgs84",
                  "geojson_bytes", "csv_bytes", "geojson_sha256", "csv_sha256", "elapsed_seconds", "status"]
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for dataset_id, report in reports.items():
            writer.writerow({k: json.dumps(report.get(k), ensure_ascii=False) if k == "bbox_wgs84" else report.get(k)
                             for k in fields})


def write_manifest(reports):
    manifest = {
        "package": "BerlinGIS", "version": "2026.12.10", "retrieved_utc": RETRIEVED_UTC,
        "spatial_scope": "Full published Berlin coverage for every included layer; no map-window sampling",
        "crs": {"geojson": "EPSG:4326 / OGC:CRS84", "source_and_metric_calculations": "EPSG:25833"},
        "coordinate_precision": "WGS84 coordinates rounded to 7 decimal places; metric anchors to 0.001 m",
        "feature_count": sum(r["exported_feature_count"] for r in reports.values()),
        "layer_count": len(reports), "formats": ["GeoJSON", "CSV"],
        "csv_geometry": "Complete geometry stored as GeoJSON text in geometry_geojson",
        "sharding": "Layers larger than 64 MiB are split into independently valid numbered GeoJSON and CSV parts; CSV headers repeat.",
        "layers": [{"dataset_id": layer["dataset_id"], "feature_count": reports[layer["dataset_id"]]["exported_feature_count"],
                    "geojson_part_count": len(reports[layer["dataset_id"]].get("geojson_parts", [{}])),
                    "csv_part_count": len(reports[layer["dataset_id"]].get("csv_parts", [{}])),
                    "source_type_name": layer["type_name"], "vintage": layer["vintage"]}
                   for layer in LAYERS if layer["dataset_id"] in reports]
    }
    (ROOT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--only", help="Comma-separated dataset IDs for a partial development run")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    selected = LAYERS
    if args.only:
        wanted = set(args.only.split(","))
        selected = [layer for layer in LAYERS if layer["dataset_id"] in wanted]
    reports = {}
    errors = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(export_layer_sharded, layer, args.force): layer for layer in selected}
        for future in concurrent.futures.as_completed(futures):
            layer = futures[future]
            try:
                reports[layer["dataset_id"]] = future.result()
            except Exception as exc:
                errors[layer["dataset_id"]] = str(exc)
                print(f"ERROR {layer['dataset_id']}: {exc}", flush=True)
    if not args.only and not errors:
        write_catalogs(reports)
        write_manifest(reports)
        print(f"COMPLETE: {len(reports)} layers, {sum(r['exported_feature_count'] for r in reports.values())} features", flush=True)
    if errors:
        (ROOT / "logs" / "errors.json").write_text(json.dumps(errors, indent=2), encoding="utf-8")
        print(f"FAILED: {len(errors)} layers: {', '.join(errors)}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
