"""Exercise the actual frozen binary without Python/Node on its PATH."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.error
import uuid

exe = Path(sys.argv[1]).resolve()


@contextmanager
def service(root, profile):
    token = secrets.token_hex(32)
    env = dict(os.environ, RURALDOC_DATA_DIR=str(root), RURALDOC_PROFILE=profile,
               RURALDOC_DESKTOP_TOKEN=token, PATH=os.environ['SYSTEMROOT']+'\\System32')
    for key in ['DEEPSEEK_API_KEY','DEEPSEEK_MODEL','DEEPSEEK_BASE_URL']: env.pop(key,None)
    process = subprocess.Popen([str(exe)], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    messages = queue.Queue()
    threading.Thread(target=lambda: messages.put(process.stdout.readline()), daemon=True).start()
    try:
        line = messages.get(timeout=20)
        if not line: raise RuntimeError(process.stderr.read().decode(errors='replace'))
        port = json.loads(line)['port']
        origin = f'http://127.0.0.1:{port}'
        def request(path, body=None, auth=True):
            headers = {'x-ruraldoc-token': token} if auth else {}
            if body is not None: headers.update({'Content-Type':'application/json', 'Idempotency-Key':str(uuid.uuid4())})
            req = urllib.request.Request(origin+path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=15) as r: return r.status, r.read()
            except urllib.error.HTTPError as r: return r.code, r.read()
        for attempt in range(80):
            try:
                if request('/desktop/status')[0] == 200: break
            except OSError: pass
            time.sleep(.1)
        else: raise RuntimeError('Service readiness failed')
        yield request, env
    finally:
        process.stdin.close()
        try: process.wait(timeout=10)
        except subprocess.TimeoutExpired: process.kill(); process.wait(); raise
        process.stdout.close(); process.stderr.close()


with tempfile.TemporaryDirectory(prefix='RuralDoc-frozen-QA-') as folder:
    root = Path(folder)
    with service(root, 'practice') as (request, env):
        assert request('/desktop/status', auth=False)[0] == 403
        assert request('/workbench')[0] == 200
        assert len(request('/static/vendor/leaflet.js')[1]) > 100000
        assert len(json.loads(request('/api/v1/geography/roads')[1])['features']) > 10
        setup = dict(clinic_name='合成验收诊所',api_key='synthetic-offline-key',base_url='https://api.deepseek.com',model='deepseek-flash',cloud_consent=True,acknowledged=True)
        assert request('/desktop/settings',setup)[0] == 200
        assert b'synthetic-offline-key' not in (root/'settings.dat').read_bytes()
        patient = dict(name_alias='合成验收病例',age=35,sex='男',text='手臂环状皮疹两周，边缘明显，有瘙痒，无发热。',needs=[],referral_mode='real',origin_coord=[29.62,94.36])
        code, raw = request('/api/v1/encounters', patient)
        assert code == 200, raw
        encounter = json.loads(raw)
        code, raw = request('/api/v1/runs',dict(encounter_id=encounter['id'],expected_revision=1,mode='fixture'))
        assert code == 202,raw
        run = json.loads(raw)
        for attempt in range(100):
            run = json.loads(request('/api/v1/runs/'+run['id'])[1])
            if run['state'] not in ['queued','running']: break
            time.sleep(.1)
        assert run['state'] == 'ready',run
        view = json.loads(request('/api/v1/encounters/'+encounter['id'])[1])
        assert view['plan'] and view['plan']['rag']['mode'] == 'fixture'
        code, raw = request('/desktop/backup'); assert code == 200
        backup = root/'export.zip'; backup.write_bytes(raw)
    with service(root,'clinic') as (request, env):
        data = json.loads(request('/api/v1/bootstrap')[1])
        assert not data['encounters'] and not data['scenarios']
        assert data['version'] == json.loads(request('/desktop/status')[1])['version']
        assert b'workGroups' in request('/static/rounds.js')[1]
        assert b'round-filters' in request('/static/rounds.css')[1]
        assert request('/desktop/settings', dict(setup, api_key='', clear_key=True, cloud_consent=False))[0] == 200
        code, raw = request('/api/v1/encounters', dict(patient, intake_mode='manual'))
        assert code == 200, raw
        manual = json.loads(raw)
        assert manual['work_mode'] == 'manual' and manual['origin_coord'] is None
        assert request('/api/v1/geography/preview',dict(origin_coord=[29.62,94.36],needs=[]))[0] == 422
        code, raw = request('/api/v1/care/encounters/'+manual['id']+'/tasks',
                            dict(expected_revision=manual['revision'],kind='referral',title='合成转诊测试',
                                 manual_hospital='模拟单位',due_at='2027-01-01T00:00:00Z'))
        assert code == 201, raw
        task = json.loads(raw)
        for status in ['contacted', 'rejected']:
            code, raw = request('/api/v1/care/tasks/'+task['id']+'/events',
                                dict(expected_version=task['version'],status=status,note='合成流程测试'))
            assert code == 200, raw
            task = json.loads(raw)
        tasks = json.loads(request('/api/v1/bootstrap')[1])['care']['tasks']
        assert any(t['id']==task['followup_id'] and t['status']=='pending' for t in tasks)
        assert all(x['status']=='unknown' for x in data['resources'])
        assert request('/api/v1/runs',{'mode':'fixture'})[0] == 409
        assert request('/api/v1/demo/reset',{})[0] == 403
    with service(root,'practice') as (request, env):
        assert len(json.loads(request('/api/v1/bootstrap')[1])['encounters']) == 1
        assert list((root/'backups/practice').glob('*.zip'))
    result = subprocess.run([str(exe),'--restore',str(backup)],env=env,capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode == 0, result.stdout
    assert json.loads(result.stdout)['restored']
    with service(root,'practice') as (request, env):
        assert len(json.loads(request('/api/v1/bootstrap')[1])['encounters']) == 1
print(json.dumps({'frozen_service': 'passed', 'python_on_path': False, 'authentication': 'passed',
 'practice_assessment': 'passed', 'clinic_isolation': 'passed', 'dpapi': 'passed', 'backup_restore_restart': 'passed'}, indent=2))
