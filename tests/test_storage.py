"""Isolated retention, storage and revision-integrity checks."""
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
import asyncio
import time
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from backend import capacity, file_store as store, storage
from backend.db import Job, SessionLocal, Version, uid
from backend.jobs import run_job
from test_api import clients, current, P, post
from test_export_layout import export_bytes
from test_plan_bin import apply, batch_for, bin_for, confirm, empty_request, move_path
from test_v4_1217 import create_v4_draft, example_book, import_file


@pytest.fixture
def isolated(clients, monkeypatch, tmp_path):
    # conftest has already bound the server to a disposable database. Individual
    # cases also need their own file inventory and policy clock.
    from backend import jobs, routes_data
    from backend.routes import jobs as routes
    root = tmp_path / 'files'
    root.mkdir()
    for module in (jobs, storage, routes_data, routes):
        monkeypatch.setattr(module, 'FILES', root)
    monkeypatch.setattr(storage, 'DATA', tmp_path)
    monkeypatch.setattr(storage, 'DEPLOY_ENV', 'company')
    return clients


def add_file(planner, age=80, *, state='DONE', confirmed=False, data=b'example', now=None):
    now = time.time() if now is None else now
    key = uid()
    name = key + '.xlsx'
    store.save(storage.FILES / name, data)
    with SessionLocal.begin() as db:
        db.add(Job(id=key, state=state, user_id=planner, kind='import', warehouse='UK_MAIN',
                   committed_id=uid() if confirmed else None, finished_at=storage.iso(now-age*3600),
                   payload={'kind':'plan','filename':'test.xlsx','file_id':name},
                   result={'file_hash':sha256(data).hexdigest(),'items':[{}], 'issues':[]}))
    return key


def sample(value):
    out = BytesIO()
    with ZipFile(out, 'w') as archive:
        archive.writestr('xl/worksheets/sheet1.xml', value)
        archive.writestr('xl/worksheets/sheet7.xml', b'A' * 170000)
        archive.writestr('xl/worksheets/sheet8.xml', b'B' * 270000)
    return out.getvalue()


def test_reference_dedup_and_last_owner(isolated):
    now = time.time()
    a, b = sample('first'), sample('second')
    first = add_file('planner', data=a)
    second = add_file('planner', data=b, age=1)
    duplicate = add_file('planner', data=a)
    report = storage.summary()
    assert report['saved_bytes'] > 860000 and report['eligible'] == 2
    assert 0 < report['batch_bytes'] < 5000
    before = report['files_bytes']
    result = storage.maintain(mode='clean', token=report['token'])
    assert result['removed'] == 2 and result['released'] == report['batch_bytes']
    assert storage.summary()['files_bytes'] == before - result['released']
    assert store.read(storage.FILES/(second+'.xlsx')) == b
    with SessionLocal() as db:
        assert all(db.get(Job, x).payload.get('storage_expired') for x in (first, duplicate))
    storage.maintain(stamp=now+100*3600)
    assert not list(storage.FILES.glob('block-*.bin'))
    assert storage.summary()['eligible'] == 0


def test_cutoffs_and_preview_race(isolated):
    p,r,a,_=isolated
    now=time.time()
    owner=p.get(P+'/session-state').json()['user']['id']
    old=add_file(owner, 73)
    failed=add_file(owner,25,state='FAILED')
    keep=[add_file(owner,71),add_file(owner,22,state='FAILED'),add_file(owner,200,state='RUNNING'),
          add_file(owner,200,state='QUEUED'),add_file(owner,200,confirmed=True)]
    assert p.get(P+'/admin/storage').status_code == r.get(P+'/admin/storage').status_code == 403
    result=a.get(P+'/admin/storage').json()
    assert result['eligible'] == 2 and result['categories']['failed']['due']==1
    assert post(p,'/admin/storage',dict(mode='clean',confirmed=True,token=result['token'])).status_code==403
    assert post(a,'/admin/storage',dict(mode='clean',confirmed=True,path='/')).status_code==422
    with SessionLocal.begin() as db:
        db.get(Job,old).committed_id=uid()
    assert post(a,'/admin/storage',dict(mode='clean',confirmed=True,token=result['token'])).status_code==409
    updated=a.get(P+'/admin/storage').json()
    assert post(a,'/admin/storage',dict(mode='clean',confirmed=True,token=updated['token'])).json()['removed']==1
    assert p.get(P+'/jobs/'+failed+'/download').status_code==410
    assert post(p,'/imports/'+failed+'/commit',{}).status_code==410
    assert all((storage.FILES/(x+'.xlsx')).is_file() for x in [old,*keep])


def test_grace_pause_and_missing_manifests(isolated):
    now=time.time()
    key=add_file('planner',500,data=sample('old'))
    unknown=storage.FILES/'manual.xlsx'
    unknown.write_bytes(b'keep')
    assert storage.maintain(stamp=now)['mode']=='preview'
    assert storage.maintain(stamp=now+86399)['removed']==0
    storage.maintain(mode='pause')
    assert storage.maintain(stamp=now+86400)['removed']==0
    storage.maintain(mode='resume')
    broken=storage.FILES/(uid()+'.xlsx.parts')
    broken.write_bytes(b'not valid')
    assert storage.summary()['invalid'] and not storage.summary()['batch_count']
    with pytest.raises(Exception,match='清单'):
        storage.maintain(stamp=now+86400)
    broken.unlink()
    assert storage.maintain(stamp=now+86400)['removed']==1
    assert unknown.read_bytes()==b'keep'


def test_worker_recovers_after_first_scan_fails(isolated, monkeypatch):
    monkeypatch.setattr(storage, '_next', 0)
    key=add_file('planner',age=120)
    broken=storage.FILES/(uid()+'.xlsx.parts')
    broken.write_bytes(b'bad')
    storage.tick()
    report=storage.summary()
    assert report['invalid']==1 and report['fault'] and report['auto_after'] is None
    broken.unlink()
    monkeypatch.setattr(storage, '_next', 0)
    storage.tick()
    report=storage.summary()
    assert not report['fault'] and report['auto_after'] and report['eligible']==1
    assert (storage.FILES/(key+'.xlsx')).is_file()


def test_preserve_historical_and_undo_references(isolated):
    import zlib
    from backend.db import PlanUndo, PlanRedo, Snapshot
    p=isolated[0]
    _,ver=current(p)
    first,second,third=[add_file('planner') for _ in range(3)]
    redo,base,linked=[add_file('planner') for _ in range(3)]
    with SessionLocal.begin() as db:
        record=db.get(Version,ver['id'])
        record.items=[dict(row, input={**row['input'],'reference_book':{'job_id':first}}) for row in record.items]
        db.add(PlanUndo(version_id=record.id,revision=99,actor_id='unit',label='test',row_count=1,
                        payload=zlib.compress(('{"job_id":"'+second+'"}').encode())))
        db.add(PlanRedo(version_id=record.id,revision=98,actor_id='unit',label='test',row_count=1,
                        payload=zlib.compress(('{"job_id":"'+redo+'"}').encode())))
        db.add(Snapshot(name='test',as_of='2026-12-01',net_mode='net',basis='test',
                        items=[{'job_id':linked}],source_id=base,creator='unit',digest='ok'))
    report=storage.summary()
    assert report['eligible']==1
    storage.maintain(mode='clean',token=report['token'])
    assert not (storage.FILES/(third+'.xlsx')).exists()
    assert all((storage.FILES/(x+'.xlsx')).is_file() for x in (first,second,redo,base,linked))


def test_backlog_and_resume_after_interruption(isolated, monkeypatch):
    now=time.time()
    survivor=add_file('planner',age=2)
    for i in range(107):
        add_file('planner',age=101+i)
    report=storage.summary()
    assert report['eligible']==107 and report['batch_count']==100
    with monkeypatch.context() as patch:
        def interrupted(_):
            raise OSError('simulated restart after database commit')
        patch.setattr(storage,'remove_files',interrupted)
        with pytest.raises(OSError):
            storage.maintain(mode='clean',token=report['token'])
    assert storage.summary()['eligible']==107
    assert storage.maintain(stamp=now)['removed']==0
    first=storage.maintain(stamp=now+86400)
    assert first['removed']==100 and first['released']==report['batch_bytes']
    assert storage.summary()['eligible']==7
    assert storage.maintain(stamp=now+90000)['removed']==7
    assert storage.maintain(stamp=now+93600)['removed']==0
    assert (storage.FILES/(survivor+'.xlsx')).read_bytes()==b'example'


def test_purged_temporary_jobs_and_unknown_files(isolated):
    from test_optimization import bound
    p=isolated[0]
    _,batch,path=create_v4_draft(p)
    job=bound(p,p.get(P+path).json(),example_book(),'test.xlsx').rsplit('/',1)[1]
    unknown=storage.FILES/(uid()+'.xlsx')
    unknown.write_bytes(b'unknown')
    apply(p,move_path(batch),confirm(batch_for(p,batch)))
    apply(p,'/plan-bin/empty',empty_request(bin_for(p)))
    assert not storage.summary()['eligible']
    now=time.time()
    storage.maintain(stamp=now)
    assert storage.maintain(stamp=now+4*86400)['removed']==1
    assert not (storage.FILES/(job+'.xlsx')).exists() and unknown.read_bytes()==b'unknown'


def test_committed_legacy_pack_hash_and_original_download(isolated):
    p=isolated[0]
    data=sample('source')
    job_id=add_file('planner',confirmed=True)
    file=storage.FILES/(job_id+'.xlsx')
    file.write_bytes(data)
    now=time.time()
    storage.maintain(stamp=now)
    assert storage.maintain(stamp=now+86400)['converted']==0 and file.is_file()
    with SessionLocal.begin() as db:
        db.get(Job,job_id).result={'file_hash':sha256(data).hexdigest()}
    assert storage.maintain(stamp=now+86500)['converted']==1
    assert not file.exists() and store.read(file)==data
    block=next(storage.FILES.glob('block-*.bin'))
    block.write_bytes(b'0'*block.stat().st_size)
    with pytest.raises(ValueError,match='校验'):
        store.read(file)


def test_real_commit_after_preview_and_packed_download(isolated):
    from test_optimization import bound
    from test_plan_reference import install_reference, check_sheets
    from zipfile import ZIP_STORED
    p, _, admin, _ = isolated
    _,batch,path=create_v4_draft(p)
    draft=p.get(P+path).json()
    buf=BytesIO(install_reference())
    with ZipFile(buf, 'a', ZIP_STORED) as z:
        z.writestr('xl/media/fixture.bin', b'x' * 310000)
    original=buf.getvalue()
    job=bound(p,draft,original,'完整工作簿.xlsx')
    jid=job.rsplit('/',1)[1]
    with SessionLocal.begin() as db:
        record=db.get(Job,jid)
        assert record.state=='DONE',record.error
        record.finished_at=storage.iso(time.time()-75*3600)
    assert (storage.FILES/(jid+'.xlsx.parts')).is_file()
    preview=admin.get(P+'/admin/storage').json()
    assert preview['eligible']==1
    assert post(p,job+'/commit',dict(version_id=draft['id'],revision=draft['revision'],mode='replace')).status_code==200
    assert post(admin,'/admin/storage',dict(mode='clean',confirmed=True,token=preview['token'])).status_code==409
    download=p.get(P+'/jobs/'+jid+'/download')
    assert download.content==original and int(download.headers['content-length'])==len(original)
    check_sheets(export_bytes(p,batch['current_id']),original).close()
    block=max(storage.FILES.glob('block-*.bin'),key=lambda f:f.stat().st_size)
    block.write_bytes(b'0'*block.stat().st_size)
    assert p.get(P+'/jobs/'+jid+'/download').status_code==409


def test_purge_source_keeps_copy_exportable(isolated):
    from test_plan_reference import install_reference, check_sheets
    p=isolated[0]
    _,batch,path=create_v4_draft(p)
    original=install_reference()
    import_file(p,path,original)
    orig=p.get(P+path).json()
    with SessionLocal() as db:
        source=db.get(Version,orig['id']).items[0]['input']['reference_book']['job_id']
    clone=apply(p,'/batches/'+batch['id']+'/copy',dict(
        version_id=orig['id'],revision=orig['revision'],title='保留副本',period='2026-12'))
    apply(p,move_path(batch),confirm(batch_for(p,batch)))
    apply(p,'/plan-bin/empty',empty_request(bin_for(p)))
    assert p.get(P+'/jobs/'+source+'/download').status_code in (403,404)
    with SessionLocal() as db:
        assert db.get(Job,source).committed_id==orig['id']
    book=check_sheets(export_bytes(p,clone['current_id']),original)
    assert '体积' in book.sheetnames and book.active['A2'].value=='TEST-2'
    book.close()


def test_export_expiration_and_stale_version(isolated):
    p=isolated[0]
    _,ver=current(p)
    key=apply(p,'/exports',{'version_id':ver['id']})['id']
    run_job(key)
    assert p.get(P+'/jobs/'+key+'/download').status_code==200
    with SessionLocal.begin() as db:
        j=db.get(Job,key)
        j.finished_at=storage.iso(time.time()-8*86400)
    report=storage.summary()
    assert report['categories']['export']['due']==1
    with SessionLocal.begin() as db:
        j=db.get(Job,key)
        j.payload={**j.payload,'metadata':{**j.payload['metadata'],'来源修订号':-1}}
    assert not storage.summary()['eligible']
    with SessionLocal.begin() as db:
        j=db.get(Job,key)
        j.payload={**j.payload,'metadata':{**j.payload['metadata'],'来源修订号':ver['revision']}}
    storage.maintain(mode='clean',token=report['token'])
    assert p.get(P+'/jobs/'+key+'/download').status_code==410
    assert p.get(P+'/versions/'+ver['id']).status_code==200


@pytest.mark.parametrize('used,level',[(69,'ok'),(70,'warning'),(85,'critical'),(90,'stop')])
def test_capacity_admission(isolated,monkeypatch,used,level):
    p=isolated[0]
    _,ver=current(p)
    monkeypatch.setattr(capacity,'DEPLOY_ENV','company')
    monkeypatch.setattr(capacity.shutil,'disk_usage',lambda _: SimpleNamespace(
        total=100*capacity.GIB,free=(100-used)*capacity.GIB))
    assert capacity.capacity()['level']==level
    if used==90:
        assert post(p,'/exports',{'version_id':ver['id']}).status_code==507
        assert p.post(P+'/imports',files={'file':('a.csv',b'123')}).status_code==507
        assert post(p,'/versions/'+ver['id']+'/table',{}).status_code==200
        assert p.patch(P+'/versions/'+ver['id']+'/items',json={'revision':ver['revision'],
            'changes':[{'id':ver['items'][0]['id'],'values':{'sea_plan_qty':10}}]}).status_code==200


def test_bounded_upload_queue():
    async def trial():
        shared=SimpleNamespace(state=SimpleNamespace())
        req=SimpleNamespace(method='POST',url=SimpleNamespace(path=capacity.API_PREFIX+'/imports'),app=shared)
        active=peak=0
        async def handler(request):
            nonlocal active,peak
            active+=1
            peak=max(active,peak)
            await asyncio.sleep(.035)
            active-=1
            return 200
        results=await asyncio.gather(*(capacity.gate(req,handler) for i in range(13)))
        assert peak==2 and results.count(200)==10 and sum(getattr(x,'status_code',0)==429 for x in results)==3
    asyncio.run(trial())


def test_backup_restore_blocks_legacy_and_pause(isolated,tmp_path):
    import sqlite3
    from contextlib import closing
    from scripts.backup_restore import backup, restore
    p=isolated[0]
    owner=p.get(P+'/session-state').json()['user']['id']
    first=add_file(owner,data=sample('backed up'),confirmed=True)
    second=add_file(owner,data=sample('duplicate'),confirmed=True)
    add_file(owner,data=b'legacy',confirmed=True)
    storage.maintain(mode='pause')
    with SessionLocal() as db, closing(sqlite3.connect(tmp_path/'plan-review.sqlite3')) as copy:
        db.connection().connection.driver_connection.backup(copy)
    archives=tmp_path.parent/(tmp_path.name+'-archives')
    result=backup(tmp_path,archives)
    with ZipFile(result['backup']) as z:
        assert 'storage-policy.json' in z.namelist() and 'files/.blocks.lock' not in z.namelist()
        assert sum(name.startswith('files/block-') for name in z.namelist()) < 2 * len(store.segments(sample('duplicate')))
    recovered=archives/'recovered'
    recovered.mkdir()
    report=restore(result['backup'],recovered)
    assert report['integrity']=='ok' and report['counts']['jobs']>=3
    assert store.read(recovered/'files'/(first+'.xlsx'))==sample_from_source(first)
    assert store.read(recovered/'files'/(second+'.xlsx'))==sample_from_source(second)
    assert (recovered/'storage-policy.json').read_bytes()==(tmp_path/'storage-policy.json').read_bytes()
    with pytest.raises(ValueError,match='必须为空'):
        restore(result['backup'],recovered)
    damaged=archives/'broken.zip'
    with ZipFile(result['backup']) as src, ZipFile(damaged,'w') as dest:
        for name in src.namelist():
            dest.writestr(name,b'bad' if name.endswith('.bin') else src.read(name))
    with pytest.raises(ValueError,match='文件校验失败'):
        restore(damaged,archives/'invalid')
    assert not (archives/'invalid').exists()


def sample_from_source(key):
    return store.read(storage.FILES/(key+'.xlsx'))


def test_backup_rejects_bad_path_and_insufficient_disk(tmp_path,monkeypatch):
    import json
    from scripts import backup_restore
    damaged=tmp_path/'invalid.zip'
    files={'plan-review.sqlite3':'hash','../escape.txt':'hash'}
    with ZipFile(damaged,'w') as dest:
        for name in files:
            dest.writestr(name,b'fake')
        dest.writestr('manifest.json',json.dumps({'format':1,'files':files}))
    with pytest.raises(ValueError,match='非法路径'):
        backup_restore.restore(damaged,tmp_path/'recovered')
    assert not (tmp_path/'escape.txt').exists()
    monkeypatch.setattr(backup_restore.shutil,'disk_usage',lambda _: SimpleNamespace(free=100))
    with pytest.raises(ValueError,match='可用空间不足'):
        backup_restore.restore(damaged,tmp_path/'recovered')
