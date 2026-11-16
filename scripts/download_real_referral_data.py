"""Acquire a small OSM extract for the real-geography workbench.

Existing files are reused and hashed. --refresh downloads a new OSM snapshot;
hospital names/capability profiles still require a separate source review.
"""
from datetime import datetime, timezone
from pathlib import Path
import argparse
import hashlib
import json
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

DEST = Path(__file__).resolve().parents[1] / "data/referral/real"
MAP_URL = "https://api.openstreetmap.org/api/0.6/map?bbox=94.30,29.60,94.43,29.72"
POI_QUERY = '[out:json][timeout:25];nwr["amenity"="hospital"](29.35,93.9,30.05,94.85);out center tags;'
POI_URL = "https://overpass-api.de/api/interpreter?" + urllib.parse.urlencode({"data": POI_QUERY})


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "RuralDoc-ResearchPrototype/1.0"})
    with urllib.request.urlopen(req, timeout=65) as response:
        return response.read()


def convert(raw, downloaded):
    elements = []
    for item in ET.fromstring(raw):
        if item.tag not in {"node", "way", "relation"}:
            continue
        entry = {"type": item.tag, "id": int(item.attrib["id"]),
                 "tags": {t.attrib["k"]: t.attrib["v"] for t in item.findall("tag")}}
        if item.tag == "node":
            entry.update(lat=float(item.attrib["lat"]), lon=float(item.attrib["lon"]))
        if item.tag == "way":
            entry["nodes"] = [int(t.attrib["ref"]) for t in item.findall("nd")]
        if item.tag == "relation":
            entry["members"] = [dict(type=t.attrib["type"], ref=int(t.attrib["ref"]), role=t.attrib["role"]) for t in item.findall("member")]
        elements.append(entry)
    return {"osm3s": {"timestamp_osm_base": "downloaded-" + downloaded}, "elements": elements, "source_url": MAP_URL}


def main(refresh=False):
    DEST.mkdir(parents=True, exist_ok=True)
    downloaded = datetime.now(timezone.utc).date().isoformat()
    if refresh or not (DEST / "nyingchi_roads_osm.json").exists():
        raw = fetch(MAP_URL)
        converted = convert(raw, downloaded)
        (DEST / "nyingchi_osm_map.xml").write_bytes(raw)
        (DEST / "nyingchi_roads_osm.json").write_text(json.dumps(converted, ensure_ascii=False), encoding="utf-8")
    if refresh or not (DEST / "nyingchi_hospital_osm.json").exists():
        raw = fetch(POI_URL)
        parsed = json.loads(raw)
        if parsed.get("remark") or not parsed.get("elements"):
            raise ValueError("Hospital source returned incomplete data")
        (DEST / "nyingchi_hospital_osm.json").write_bytes(raw)
    road_info = json.loads((DEST / "nyingchi_roads_osm.json").read_text(encoding="utf-8"))
    manifest = {"region": "林芝八一城区", "bounds_south_west_north_east": [29.60, 94.30, 29.72, 94.43],
                "coordinate_system": "WGS84", "roads_acquired": road_info["osm3s"]["timestamp_osm_base"],
                "road_source": MAP_URL, "hospital_point_source": POI_URL,
                "attribution": "© OpenStreetMap contributors", "license": "ODbL 1.0",
                "license_url": "https://www.openstreetmap.org/copyright", "files": []}
    for name in ["nyingchi_osm_map.xml", "nyingchi_roads_osm.json", "nyingchi_hospital_osm.json", "hospitals.json"]:
        raw = (DEST / name).read_bytes()
        manifest["files"].append({"name": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
    (DEST / "sources.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DEST / "LICENSE-OSM.txt").write_text(
        "OpenStreetMap data © OpenStreetMap contributors.\n"
        "Available under the Open Data Commons Open Database License (ODbL) 1.0.\n"
        "https://www.openstreetmap.org/copyright\nhttps://opendatacommons.org/licenses/odbl/1-0/\n"
        "This directory includes the original OSM map extract and a JSON conversion.\n"
        "Hospital public-service profiles cite separate institutional sources in hospitals.json.\n", encoding="utf-8")
    print(json.dumps({"region": manifest["region"], "files": len(manifest["files"]), "source_manifest": str(DEST / "sources.json")}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true")
    main(parser.parse_args().refresh)
