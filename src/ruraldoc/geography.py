"""Local, source-traceable hospital locations and routing over OSM road edges.

Public road geometry supports geographic comparison. Dynamic hospital intake,
traffic, entrance access and dispatch remain unknown. No external calls at runtime.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
import hashlib
import heapq
import json
import math
from pathlib import Path

from ruraldoc.runtime import ROOT
DATA = ROOT / "data/referral/real"
BOUNDS = [29.60, 94.30, 29.72, 94.43]  # south, west, north, east; WGS84
ROAD_TYPES = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
              "residential", "living_street", "service", "motorway_link", "trunk_link",
              "primary_link", "secondary_link", "tertiary_link"}
SPEEDS = {"motorway": 60, "trunk": 50, "primary": 40, "secondary": 35,
          "tertiary": 30, "unclassified": 25, "residential": 20, "living_street": 10,
          "service": 10}  # explicit scenario assumptions, not live speeds
BLOCKED = {"no", "private", "agricultural", "forestry"}


def distance(a, b):
    lat1, lat2 = map(math.radians, (a[0], b[0]))
    dlat, dlon = lat2 - lat1, math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(h)))


def valid_coord(coord):
    return (isinstance(coord, (list, tuple)) and len(coord) == 2
            and all(type(x) in (int, float) and math.isfinite(x) for x in coord)
            and -90 <= coord[0] <= 90 and -180 <= coord[1] <= 180)


def inside(coord, bounds=BOUNDS):
    return valid_coord(coord) and bounds[0] <= coord[0] <= bounds[2] and bounds[1] <= coord[1] <= bounds[3]


def drivable(tags):
    if tags.get("highway") not in ROAD_TYPES or tags.get("area") == "yes":
        return False
    access = next((tags[k] for k in ("motorcar", "motor_vehicle", "vehicle", "access") if k in tags), "yes")
    if access in BLOCKED:
        return False
    if any(k.endswith(":conditional") for k in tags if k.startswith(("access", "motor", "vehicle", "oneway"))):
        return False  # unknown time restrictions: conservatively leave out
    return True


class RoadGraph:
    def __init__(self, raw, bounds=BOUNDS):
        self.bounds = bounds
        self.nodes = {e["id"]: [e["lat"], e["lon"]] for e in raw["elements"] if e["type"] == "node"}
        self.edges = defaultdict(list)
        self.ways = {}
        self.features = []
        # Conservatively avoid restriction via nodes until maneuver-level routing
        # is implemented. This may omit a valid route, never adds an illegal turn.
        blocked_nodes = set()
        for e in raw["elements"]:
            if e["type"] == "relation" and e.get("tags", {}).get("type") == "restriction":
                for m in e.get("members", []):
                    if m["role"] == "via" and m["type"] == "node":
                        blocked_nodes.add(m["ref"])
                    elif m["role"] == "via" and m["type"] == "way":
                        via = next((w for w in raw["elements"] if w["type"] == "way" and w["id"] == m["ref"]), {})
                        blocked_nodes.update(via.get("nodes", []))
            if e["type"] == "node":
                tags = e.get("tags", {})
                if tags.get("access") in BLOCKED or tags.get("barrier") in {"bollard", "block", "bus_trap", "cycle_barrier", "gate", "lift_gate"}:
                    blocked_nodes.add(e["id"])
        for way in raw["elements"]:
            tags = way.get("tags", {})
            if way["type"] != "way" or not drivable(tags):
                continue
            points = way.get("nodes", [])
            if any(p not in self.nodes for p in points):
                continue
            oneway = tags.get("oneway", "yes" if tags.get("junction") == "roundabout" or tags["highway"] == "motorway" else "no")
            if oneway not in {"yes", "1", "true", "-1", "no", "0", "false"}:
                continue
            self.ways[way["id"]] = tags
            speed = SPEEDS.get(tags["highway"].removesuffix("_link"), 20)
            for u, v in zip(points, points[1:]):
                if u in blocked_nodes or v in blocked_nodes:
                    continue
                if not inside(self.nodes[u], bounds) or not inside(self.nodes[v], bounds):
                    continue
                length = distance(self.nodes[u], self.nodes[v])
                if oneway != "-1":
                    self.edges[u].append((v, length, length / speed * 60, way["id"]))
                if oneway not in {"yes", "1", "true"}:
                    self.edges[v].append((u, length, length / speed * 60, way["id"]))
            self.features.append({"type": "Feature", "properties": {"osm_way_id": way["id"], "name": tags.get("name", tags.get("ref", "")), "highway": tags["highway"]},
                                  "geometry": {"type": "LineString", "coordinates": [[self.nodes[n][1], self.nodes[n][0]] for n in points]}})
        self.routing_nodes = sorted(set(self.edges) | {v for edges in self.edges.values() for v, *_ in edges})
        self.blocked_nodes = blocked_nodes

    def snap(self, coord):
        if not self.routing_nodes:
            return None, math.inf
        n = min(self.routing_nodes, key=lambda n: (distance(coord, self.nodes[n]), n))
        return n, distance(coord, self.nodes[n])

    def route(self, origin, destination):
        result = {"status": "unknown", "distance_km": None, "estimated_minutes": None,
                  "points": [], "way_ids": [], "node_ids": [], "live_traffic": False,
                  "method": "OSM道路图最短里程；按道路类型假定速度估时"}
        if not inside(origin, self.bounds) or not inside(destination, self.bounds):
            return dict(result, reason="超出已下载路网范围")
        start, start_gap = self.snap(origin)
        end, end_gap = self.snap(destination)
        if start is None or max(start_gap, end_gap) > .8:
            return dict(result, reason="起点或院区距已收录道路较远，无法可靠连接")
        result.update(origin_snap_km=round(start_gap, 3), hospital_snap_km=round(end_gap, 3),
                      origin_road_coord=self.nodes[start], hospital_road_coord=self.nodes[end])
        queue, costs, previous = [(0., start)], {start: 0.}, {}
        while queue:
            cost, node = heapq.heappop(queue)
            if cost != costs[node]:
                continue
            if node == end:
                break
            for neighbor, km, minutes, way_id in self.edges.get(node, []):
                proposed = cost + km
                if proposed < costs.get(neighbor, math.inf):
                    costs[neighbor] = proposed
                    previous[neighbor] = (node, minutes, way_id)
                    heapq.heappush(queue, (proposed, neighbor))
        if end not in costs:
            return dict(result, reason="当前路网未找到连通路线，需核对道路覆盖与入口")
        node, path, way_ids, minutes = end, [end], [], 0.
        while node != start:
            node, duration, way = previous[node]
            path.append(node)
            way_ids.append(way)
            minutes += duration
        path.reverse()
        way_ids.reverse()
        return dict(result, status="found", reason="已计算道路路径；实时路况、院区入口与接收待确认",
                    distance_km=round(costs[end], 3), estimated_minutes=round(minutes, 1),
                    points=[self.nodes[n] for n in path], node_ids=path, way_ids=list(dict.fromkeys(way_ids)),
                    road_names=list(dict.fromkeys(self.ways[w].get("name", self.ways[w].get("ref", "未命名道路")) for w in way_ids)))


def _paths():
    return [DATA / f for f in ("nyingchi_roads_osm.json", "nyingchi_hospital_osm.json", "hospitals.json")]


@lru_cache(maxsize=2)
def _load(stamp):
    paths = _paths()
    blobs = [p.read_bytes() for p in paths]
    roads, points, profile = [json.loads(b) for b in blobs]
    graph = RoadGraph(roads)
    by_id = {(p["type"], p["id"]): p for p in points["elements"]}
    hospitals = []
    for entry in profile["hospitals"]:
        p = by_id[(entry["osm_type"], entry["osm_id"])]
        center = p.get("center", p)
        coord = [center["lat"], center["lon"]]
        hospitals.append(dict(entry, coord=coord, synthetic=False, intake="unknown", road="unknown",
                              transport="unknown", wait_minutes=None, transport_modes=[],
                              verified_at=profile["reviewed_at"], expires_at="", version=1,
                              coordinate_source=f"https://www.openstreetmap.org/{entry['osm_type']}/{entry['osm_id']}",
                              coordinate_note="OSM院区面中心点；实际车辆入口待核实"))
    node, _ = graph.snap([29.642, 94.365])
    if node is None:
        raise ValueError("下载的路网没有可用道路")
    manifest = {"available": True, "region": "西藏林芝·八一城区", "bounds": BOUNDS,
                "version": hashlib.sha256(b"".join(blobs)).hexdigest(), "coordinate_system": "WGS84",
                "downloaded_at": "2026-11-16", "osm_timestamp": roads["osm3s"]["timestamp_osm_base"],
                "hospital_count": len(hospitals), "road_way_count": len(graph.features),
                "road_node_count": len(graph.routing_nodes), "default_origin": graph.nodes[node],
                "origin_label": "林芝城区示例起点（点击地图更换）",
                "attribution": "© OpenStreetMap contributors · ODbL 1.0",
                "license_url": "https://www.openstreetmap.org/copyright",
                "scope_note": "医院点位与道路来自公开地图；路程为已收录道路部分，起终点接驳、当次接收及实时路况待核实。",
                "speed_assumptions_kmh": SPEEDS,
                "routing_limitations": "局部路网，保守排除限制通行道路与转向限制节点；未建模车型、坡度、天气及实时封路。"}
    return graph, hospitals, manifest


def load():
    paths = _paths()
    return _load(tuple((p.stat().st_mtime_ns, p.stat().st_size) for p in paths))


def catalog():
    try:
        _, hospitals, manifest = load()
        return dict(deepcopy(manifest), hospitals=deepcopy(hospitals))
    except (FileNotFoundError, ValueError, KeyError) as error:
        return {"available": False, "region": "西藏林芝·八一城区", "error": "真实路网资料未就绪，请检查本地数据文件。"}


def roads_geojson():
    graph, _, manifest = load()
    return {"type": "FeatureCollection", "features": graph.features, "attribution": manifest["attribution"]}


def candidates(origin, needs=()):
    graph, hospitals, manifest = load()
    if not valid_coord(origin):
        raise ValueError("请提供有效的 WGS84 纬度、经度。")
    result = []
    for item in hospitals:
        route = graph.route(origin, item["coord"])
        unknown = [code for code in needs if code not in item["services"]]
        result.append(dict(deepcopy(item), route=route, route_points=route["points"],
                           distance_km=route["distance_km"], minutes=route["estimated_minutes"],
                           total_minutes=None, geography_version=manifest["version"],
                           unknown_services=unknown, documented_match_count=len(needs) - len(unknown),
                           status="pending", reasons=[route["reason"], "所需服务、接诊安排和转运条件待逐项确认"]))
    result.sort(key=lambda h: (h["route"]["status"] != "found", -h["documented_match_count"], h["distance_km"] if h["distance_km"] is not None else math.inf, h["id"]))
    return result
