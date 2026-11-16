"""Road topology, uncertainty and persistent workbench integration."""
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.server import app
from ruraldoc import geography as g
from ruraldoc.plus import engine as e


def small_graph(tags=None):
    nodes = [{"type": "node", "id": i, "lat": 29.65, "lon": 94.35 + i * .002} for i in range(1, 5)]
    return g.RoadGraph({"elements": nodes + [
        {"type": "way", "id": 10, "nodes": [1, 2, 3], "tags": {"highway": "residential", **(tags or {})}},
        {"type": "way", "id": 20, "nodes": [3, 4], "tags": {"highway": "residential", "access": "private"}},
    ]})


def test_oneway_and_private_access_are_obeyed():
    graph = small_graph({"oneway": "yes"})
    assert graph.route(graph.nodes[1], graph.nodes[3])["status"] == "found"
    reverse = graph.route(graph.nodes[3], graph.nodes[1])
    assert reverse["status"] == "unknown" and reverse["distance_km"] is None
    assert 20 not in graph.ways and 4 not in graph.routing_nodes
    reverse_graph = small_graph({"oneway": "-1"})
    assert reverse_graph.route(graph.nodes[3], graph.nodes[1])["status"] == "found"
    assert reverse_graph.route(graph.nodes[1], graph.nodes[3])["status"] == "unknown"


def test_outside_and_disconnected_locations_have_no_fabricated_line():
    graph = small_graph()
    route = graph.route([30, 94.35], graph.nodes[2])
    assert route["status"] == "unknown"
    assert route["points"] == [] and route["estimated_minutes"] is None
    assert not g.valid_coord([float("nan"), 94.35])
    assert not g.valid_coord([91, 94.35])
    assert not g.drivable({"highway": "footway"})
    assert not g.drivable({"highway": "residential", "motor_vehicle:conditional": "no @ (Mo-Fr)"})


def test_downloaded_routes_are_actual_connected_road_edges():
    graph, _, metadata = g.load()
    hospitals = g.candidates(metadata["default_origin"], ["skin_exam", "microscopy"])
    assert len(hospitals) == 3 and hospitals[0]["name"] == "林芝市人民医院"
    for hospital in hospitals:
        route = hospital["route"]
        assert route["status"] == "found"
        assert hospital["intake"] == "unknown" and hospital["wait_minutes"] is None
        assert hospital["status"] == "pending"
        assert hospital["synthetic"] is False
        length = 0
        for a, b in zip(route["node_ids"], route["node_ids"][1:]):
            edge = next(edge for edge in graph.edges[a] if edge[0] == b)
            length += edge[1]
        assert round(length, 3) == route["distance_km"]
        assert "microscopy" in hospital["unknown_services"]
        assert all(w in graph.ways for w in route["way_ids"])


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(e, "DB_PATH", tmp_path / "real-geography.db")
    with TestClient(app) as client:
        yield client


def post(client, path, body, status=200):
    response = client.post("/api/v1" + path, json=body, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert response.status_code == status, response.text
    return response.json()


def test_preview_real_plan_origin_revision_and_export(client):
    bootstrap = client.get("/api/v1/bootstrap").json()
    origin = bootstrap["geography"]["default_origin"]
    assert bootstrap["geography"]["available"]
    preview = post(client, "/geography/preview", {"origin_coord": origin, "needs": ["skin_exam"]})
    assert preview["hospitals"][0]["id"].startswith("real-")
    roads = client.get("/api/v1/geography/roads").json()
    assert roads["features"] and "OpenStreetMap" in roads["attribution"]
    post(client, "/geography/preview", {"origin_coord": [91, 94]}, 422)
    example = next(x for x in bootstrap["scenarios"] if x["id"] == "tinea")
    payload = {k: example[k] for k in ("name_alias", "age", "sex", "text", "needs", "urgency", "transport")}
    payload.update(referral_mode="real", origin_coord=origin, pregnancy_status="not_applicable")
    patient = post(client, "/encounters", payload)
    run = post(client, "/runs", {"encounter_id": patient["id"], "expected_revision": 1, "mode": "fixture"}, 202)
    result = client.get("/api/v1/runs/" + run["id"]).json()
    assert result["state"] == "ready", result
    view = client.get("/api/v1/encounters/" + patient["id"]).json()
    plan = view["plan"]
    assert plan["referral_mode"] == "real" and plan["origin_coord"] == origin
    assert all(h["synthetic"] is False for h in plan["hospitals"])
    assert all(h["status"] == "pending" for h in plan["hospitals"])
    post(client, f"/plans/{plan['id']}/approval", {"expected_version": 1, "target_id": plan["hospitals"][0]["id"]}, 409)
    payload.update(expected_revision=1, origin_coord=[29.65, 94.36])
    post(client, "/encounters/" + patient["id"] + "/revisions", payload)
    exported = client.get("/api/v1/encounters/" + patient["id"] + "/export").json()
    assert exported["plan"]["stale"]
    assert exported["plan"]["hospitals"][0]["coordinate_source"].startswith("https://www.openstreetmap.org/")


def test_real_mode_requires_origin_and_never_silently_uses_demo(client):
    payload = {"name_alias": "测试", "age": 36, "text": "瘙痒性皮疹两周", "referral_mode": "real"}
    post(client, "/encounters", payload, 422)
    outside = post(client, "/geography/preview", {"origin_coord": [30, 94], "needs": []})
    assert all(h["route"]["status"] == "unknown" and h["route_points"] == [] for h in outside["hospitals"])
