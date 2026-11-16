"""HTTP smoke checks for a running local referral demo, no extra packages."""
import json
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen


base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")


def post(patient):
    request = Request(base + "/api/referral/recommend",
                      data=json.dumps(patient).encode(),
                      headers={"Content-Type": "application/json"})
    return json.load(urlopen(request, timeout=10))


for path in ("/", "/referral", "/api/referral/catalog", "/static/referral.css",
             "/static/referral.js", "/static/tibet-prefectures.geojson",
             "/static/vendor/leaflet.js", "/static/vendor/leaflet.css"):
    with urlopen(base + path, timeout=10) as response:
        assert response.status == 200, path
    print("200", path)

catalog = json.load(urlopen(base + "/api/referral/catalog", timeout=10))
keys = ("condition", "origin_id", "severity", "age", "pregnant", "red_flags")
for case in catalog["cases"]:
    result = post({key: case[key] for key in keys})
    assert result["initial"]["hospital_id"]
    assert result["initial"]["status"] == "awaiting_confirmation"
    print(case["id"], result["initial"]["hospital_id"], result["emergency"])

valid = {"condition": "skin", "origin_id": "damxung", "severity": "mild", "age": 32}
for invalid in ({"condition": "pediatrics", "age": 50}, {"age": -1},
                {"age": "32"}, {"age": True}, {"origin_id": "unknown"},
                {"condition": "obstetrics", "pregnant": False},
                {"red_flags": ["unknown"]}):
    try:
        post(valid | invalid)
    except HTTPError as error:
        assert error.code == 422, error.code
    else:
        raise AssertionError(f"Invalid patient accepted: {invalid}")
print("All page, asset, scenario and validation HTTP checks passed.")
