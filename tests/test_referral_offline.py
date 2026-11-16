"""Portable bundle integrity and browser/Python safety-rule equivalence."""
from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import itertools
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

from ruraldoc.referral import CATALOG, recommend

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_referral_offline import HTML_NAME, ZIP_NAME, build  # noqa: E402

NODE = shutil.which("node")


def js_results(patients):
    if NODE is None:
        pytest.skip("Node is required only for development parity checks")
    script = """
const fs = require('node:fs');
const engine = require(process.argv[1]);
const input = JSON.parse(fs.readFileSync(0,'utf8'));
const output = input.patients.map(patient => {
  try { return {result:engine.recommend(input.catalog,patient)}; }
  catch(error) { return {error:error.message}; }
});
process.stdout.write(JSON.stringify(output));
"""
    result = subprocess.run([NODE, "-e", script, str(ROOT / "app/static/referral-engine.js")],
                            input=json.dumps({"catalog":CATALOG,"patients":patients}, ensure_ascii=False),
                            capture_output=True, encoding="utf-8", check=True, timeout=30)
    return json.loads(result.stdout)


def test_offline_matches_python_across_1152_risk_and_location_combinations():
    patients = []
    for condition, origin, severity, flags in itertools.product(
        CATALOG["conditions"], CATALOG["origins"], ["mild","moderate","severe","critical"],
        [[], ["shock"], ["breathing"], ["bleeding","neurological"]]
    ):
        patients.append(dict(condition=condition["id"], origin_id=origin["id"], severity=severity,
                             red_flags=flags, age=7 if condition["id"] == "pediatrics" else 32,
                             pregnant=condition["id"] == "obstetrics"))
    assert len(patients) == 1152
    for patient, actual in zip(patients, js_results(patients), strict=True):
        assert actual == {"result":recommend(**patient)}, patient


def test_offline_matches_presets_and_boundary_ages_and_pregnancy():
    patients = [{k:c[k] for k in ("condition","origin_id","severity","age","pregnant","red_flags")}
                for c in CATALOG["cases"]]
    for age in [0,1,17,18,120]:
        patients.append(dict(condition="skin", origin_id="lhasa", severity="mild", age=age,
                             pregnant=False, red_flags=["shock","shock"]))
    patients.append(dict(condition="trauma", origin_id="bomi", severity="moderate", age=32,
                         pregnant=True, red_flags=[]))
    for patient, actual in zip(patients, js_results(patients), strict=True):
        assert actual == {"result":recommend(**patient)}, patient


def test_offline_rejects_invalid_inputs_like_python():
    valid = dict(condition="skin", origin_id="damxung", severity="mild", age=32, pregnant=False, red_flags=[])
    patients = [valid | change for change in [
        {"condition":"unknown"}, {"condition":"toString"}, {"origin_id":"__proto__"},
        {"origin_id":"unknown"}, {"severity":"unknown"},
        {"age":-1}, {"age":121}, {"age":True}, {"age":32.5}, {"age":"32"},
        {"red_flags":["unknown"]}, {"condition":"pediatrics","age":18},
        {"condition":"obstetrics","pregnant":False}]]
    for patient, actual in zip(patients, js_results(patients), strict=True):
        with pytest.raises(ValueError) as error:
            recommend(**patient)
        assert actual == {"error":str(error.value)}, patient


class EmbeddedData(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.parts = []
        self.resources = []
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("id") == "referral-offline-data":
            self.inside = True
        if tag in {"script","link","img","iframe"}:
            self.resources.extend(v for k,v in attrs.items() if k in {"src","href"} and not v.startswith("data:"))

    def handle_endtag(self, tag):
        if tag == "script":
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.parts.append(data)


def test_bundle_contains_data_and_assets_and_no_external_dependencies(tmp_path):
    output = build(tmp_path)
    html = Path(output["html"]).read_text(encoding="utf-8")
    parsed = EmbeddedData()
    parsed.feed(html)
    embedded = json.loads("".join(parsed.parts))
    assert embedded["catalog"] == CATALOG
    assert len(embedded["boundary"]["features"]) == 7
    assert not parsed.resources
    assert "connect-src 'none'" in html
    assert 'href="/"' not in html and 'href="/referral"' not in html
    assert "window.RuralDocReferral.recommend(catalog, getPatient())" in html
    assert "离线版 · 单文件" in html
    assert "Leaflet 1.9.4 license" in html
    assert 'url(images/' not in html
    assert output["html_bytes"] < 1024 * 1024
    with zipfile.ZipFile(tmp_path / ZIP_NAME) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == {HTML_NAME,"使用说明.txt","第三方许可.txt","版本信息.json"}
        metadata = json.loads(archive.read("版本信息.json"))
        assert metadata["sha256"] == hashlib.sha256(archive.read(HTML_NAME)).hexdigest()
        assert metadata["requires_network"] is False
        assert metadata["requires_server"] is False
