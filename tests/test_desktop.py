"""Release-boundary checks using temporary synthetic databases only."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import zipfile

import pytest
from fastapi.testclient import TestClient
from ruraldoc import desktop_store as store
from ruraldoc.plus import engine as e


@pytest.fixture
def desktop_env(tmp_path, monkeypatch):
    monkeypatch.setenv('RURALDOC_DESKTOP', '1')
    monkeypatch.setenv('RURALDOC_PROFILE', 'practice')
    monkeypatch.setenv('RURALDOC_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('RURALDOC_DESKTOP_TOKEN', 'a'*64)
    monkeypatch.setenv('RURALDOC_ORIGIN', 'http://127.0.0.1:9911')
    monkeypatch.setattr(e, 'DB_PATH', store.profile_db('practice'))
    return tmp_path


@pytest.fixture
def desktop_client(desktop_env):
    from app.workbench_server import app
    with TestClient(app, base_url='http://127.0.0.1:9911', headers={'x-ruraldoc-token':'a'*64}) as client:
        yield client


def test_desktop_rejects_foreign_origin_wrong_token_and_host(desktop_client):
    c = desktop_client
    assert c.get('/desktop/status').status_code == 200
    assert c.get('/desktop/status', headers={'x-ruraldoc-token':'wrong'}).status_code == 403
    assert c.post('/api/v1/demo/reset', json={}, headers={'Origin':'https://evil.example'}).status_code == 403
    assert c.get('/desktop/status', headers={'host':'evil.example'}).status_code == 403
    assert c.get('/desktop/status').headers['cache-control'] == 'no-store'
    assert "frame-ancestors 'none'" in c.get('/workbench').headers['content-security-policy']


@pytest.mark.skipif(os.name != 'nt', reason='Windows DPAPI')
def test_windows_key_protected_and_never_returned(desktop_client, desktop_env, monkeypatch):
    secret = 'synthetic-test-secret-do-not-use'
    body = dict(clinic_name='测试诊所', api_key=secret, base_url='https://api.deepseek.com', model='deepseek-flash', cloud_consent=True, acknowledged=True)
    response = desktop_client.post('/desktop/settings', json=body)
    assert response.status_code == 200 and response.json()['configured']
    assert secret not in response.text
    assert secret.encode() not in (desktop_env/'settings.dat').read_bytes()
    assert store.read_settings()['api_key'] == secret
    assert store.model_settings()['DEEPSEEK_API_KEY'] == ''  # practice never goes online
    monkeypatch.setenv('RURALDOC_PROFILE', 'clinic')
    assert store.model_settings()['DEEPSEEK_API_KEY'] == secret
    body['api_key'] = ''
    assert desktop_client.post('/desktop/settings', json=body).json()['configured']
    body['clear_key'] = True
    assert not desktop_client.post('/desktop/settings', json=body).json()['configured']


def test_clinic_starts_empty_unknown_and_blocks_synthetic_actions(desktop_env, monkeypatch):
    monkeypatch.setenv('RURALDOC_PROFILE', 'clinic')
    monkeypatch.setattr(e, 'DB_PATH', store.profile_db('clinic'))
    from app.workbench_server import app
    with TestClient(app, base_url='http://127.0.0.1:9911', headers={'x-ruraldoc-token':'a'*64}) as c:
        data = c.get('/api/v1/bootstrap').json()
        assert data['scenarios'] == data['encounters'] == data['hospitals'] == []
        assert all(r['status'] == 'unknown' and r['quantity'] == 0 for r in data['resources'])
        assert c.post('/api/v1/demo/reset', json={}).status_code == 403
        assert c.post('/api/v1/runs', json={'mode':'fixture'}).status_code == 409
        assert c.post('/api/v1/runs', json={'mode':'live'}).status_code == 409
        body = dict(name_alias='合成测试', age=34, sex='男', text='咳嗽三天，测试使用。', referral_mode='demo')
        assert c.post('/api/v1/encounters', json=body, headers={'Idempotency-Key':'test'}).status_code == 409
        body.update(referral_mode='real',origin_coord=[29.62,94.36])
        result = c.post('/api/v1/encounters', json=body, headers={'Idempotency-Key':'test'}).json()
        assert result['synthetic'] is False


def test_backup_roundtrip_profile_integrity_and_rollback(desktop_env):
    e.initialize()
    with e.db(True) as con: e.put(con, 'test', {'id':'saved','value':'original'})
    archive = store.create_backup(e.DB_PATH, desktop_env/'export.zip', 'practice')
    with e.db(True) as con: e.put(con, 'test', {'id':'later','value':'keep in safety backup'})
    result = store.restore_backup(archive, 'practice')
    assert Path(result['safety_backup']).exists()
    with e.db() as con:
        assert e.get(con,'test','saved')['value'] == 'original'
        assert e.get(con,'test','later',False) is None
    with pytest.raises(ValueError, match='空间不匹配'): store.restore_backup(archive, 'clinic')
    with zipfile.ZipFile(archive) as z:
        assert sorted(z.namelist()) == ['manifest.json','records.db']
        raw, meta = z.read('records.db'), json.loads(z.read('manifest.json'))
    meta['sha256'] = 'bad'
    bad = desktop_env/'bad.zip'
    with zipfile.ZipFile(bad,'w') as z:
        z.writestr('manifest.json',json.dumps(meta)); z.writestr('records.db',raw)
    with pytest.raises(ValueError, match='校验'): store.restore_backup(bad,'practice')
    with zipfile.ZipFile(bad,'a') as z: z.writestr('../escaped','no')
    with pytest.raises(ValueError, match='格式'): store.restore_backup(bad,'practice')
    assert not (desktop_env.parent/'escaped').exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows DPAPI')
def test_corrupted_config_can_be_replaced_without_losing_records(desktop_env):
    (desktop_env/'settings.dat').write_bytes(b'not a DPAPI blob')
    assert store.public_settings()['recovery_needed']
    assert store.model_settings()['DEEPSEEK_API_KEY'] == ''


def test_practice_blocks_live_model(desktop_client):
    assert desktop_client.post('/api/v1/runs',json={'mode':'live'}).status_code == 409


def test_clinic_never_uses_example_or_outside_network(desktop_client, monkeypatch):
    monkeypatch.setenv("RURALDOC_PROFILE", "clinic")
    c = desktop_client
    default = c.get("/api/v1/bootstrap").json()["geography"]["default_origin"]
    body = dict(name_alias="合成起点测试", age=41, sex="未知", text="模拟主诉，仅供软件测试。",
                referral_mode="real", intake_mode="manual")
    for index, (coord, source, routed) in enumerate([
        (None, "unverified", False), (default, "unverified", False),
        ([31, 120], "visit", False), (default, "visit", True)
    ]):
        req = dict(body, origin_coord=coord, origin_source=source)
        r = c.post("/api/v1/encounters", json=req, headers={"Idempotency-Key": f"origin-{index}"})
        assert r.status_code == 200, r.text
        p = r.json()
        if source == "unverified":
            assert p["origin_coord"] is None
        with e.db() as con:
            assert bool(e.snapshot(con, p)[1]) == routed
            assert not e.snapshot(con, dict(p, origin_coord=default, origin_source=None))[1]
        if coord:
            preview = c.post("/api/v1/geography/preview", json=dict(origin_coord=coord, origin_source=source, needs=[]))
            assert preview.status_code == (200 if routed else 422)


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_separate_review_and_clinic_origin_settings(desktop_client, monkeypatch):
    c = desktop_client
    body = dict(clinic_name="合成测试", api_key="synthetic", cloud_consent=True, acknowledged=True,
                review_model="review-test", origin_coord=[29.62, 94.36])
    info = c.post("/desktop/settings", json=body).json()
    assert info["origin_coord"] == body["origin_coord"] and info["review_model"] == "review-test"
    assert store.model_settings()["REVIEW_MODEL"] == "review-test"
    assert c.post("/desktop/settings", json=dict(body, origin_coord=[98, 0])).status_code == 422
    changed = dict(body, api_key="", base_url="https://invalid.example")
    assert c.post("/desktop/settings", json=changed).status_code == 422
    assert store.read_settings()["base_url"] == "https://api.deepseek.com"


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_origin_must_match_saved_clinic_on_new_visit(desktop_client, monkeypatch):
    monkeypatch.setenv("RURALDOC_PROFILE", "clinic")
    c = desktop_client
    assert c.post("/desktop/settings", json=dict(clinic_name="模拟", acknowledged=True,
                                                   origin_coord=[29.62,94.36])).status_code == 200
    body = dict(name_alias="合成测试", age=33, text="软件回归测试用例", referral_mode="real", origin_source="clinic")
    for index, coord in enumerate([[29.65,94.40], [29.62,94.36]]):
        r = c.post("/api/v1/encounters", json=dict(body, origin_coord=coord),
                   headers={"Idempotency-Key": f"saved-{index}"})
        assert r.status_code == (409 if index == 0 else 200)
