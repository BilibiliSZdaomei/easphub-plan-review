from copy import deepcopy
from datetime import date
from decimal import Decimal
from io import StringIO

import pytest

from backend.db import Batch, SessionLocal, Version, uid
from backend.part_volumes import import_volumes, read_volume_master, volumes_as_of
from test_api import P, clients, current, post


def test_dms_source_units_dates_and_reimport(clients):
    records, n = read_volume_master(StringIO(
        '物料编码,体积,长(cm),宽(cm),高(cm)\n001,50,8,8,8\n001,50,,,\nQx,0,2,3,4\nBAD,-1,2,0,4\n'))
    assert n == 4
    assert records == {'001': ('001', Decimal(50), 'volume'), 'qx': ('Qx', Decimal(24), 'dimensions')}
    with pytest.raises(ValueError, match='不同的单件体积'):
        read_volume_master(StringIO('物料编码,单件体积(cm³)\n001,1\n001,2\n'))
    with SessionLocal.begin() as db:
        october, november = date(2026,10,26), date(2026,11,20)
        assert import_volumes(db, records, october) == 2
        assert import_volumes(db, records, october) == 0
        updated = {'001': ('001',Decimal(100),'volume')}
        with pytest.raises(ValueError, match='已有不同体积'):
            import_volumes(db, updated, october)
        import_volumes(db, updated, november)
        assert volumes_as_of(db, ['001','QX'], date(2026,10,1)) == {}
        assert volumes_as_of(db, ['001','QX'], october)['001'][0] == 50
        assert volumes_as_of(db, ['001','qx'], november) == {'001':(Decimal(100),november),'qx':(Decimal(24),october)}


def test_dashboard_denominators_coverage_supplement_and_formal_release(clients, monkeypatch):
    monkeypatch.setenv("PLAN_REVIEW_VOLUME_SOURCE", "legacy")
    planner, _, admin, foreign = clients
    batch, view = current(planner)
    path = '/versions/'+view['id']
    with SessionLocal.begin() as db:
        v = db.get(Version, view['id'])
        rows=deepcopy(v.items[:3])
        for row, code, sea, air, group in zip(rows, ['001','X2','X3'], ['2','3',None], [None,'1','5'], ['A','D','']):
            row['input'].update(material_code=code,sea_plan_qty=sea,air_plan_qty=air,local_abc='C',material_abc=group)
            row['result'].update(basis_pending=False,master_basis=None,override=None,matched_keywords={})
        rows[0]['result'].update(matched_keywords={'small':['a'],'maintenance':['b']})
        rows[1]['result'].update(override='manual',matched_keywords={'maintenance':['b']})
        rows[0]['decision']={'status':'APPROVED'}
        rows[1]['decision']={'status':'EXCEPTION_APPROVED'}
        rows[2]['decision']={'status':'REJECTED'}
        v.items=rows
        import_volumes(db,{'001':('001',Decimal('50000'),'volume'),'x2':('X2',Decimal('1000'),'dimensions')},date(2020,1,1))
    assert foreign.get(P+path+'/overview').status_code == 403
    assert planner.get(P+path+'/overview?scope=released').json()['rows'] == 0
    data = planner.get(P+path+'/overview?missing_page=1').json()
    assert (data['rows'],data['matched'],data['missing_count'],data['can_fill']) == (3,2,1,False)
    assert data['abc'] == {'material_abc':{'A':1,'D':1,'':1},'local_abc':{'C':3}}
    assert data['special'] == {'small':1,'maintenance':1,'manual':1}
    assert data['abc_m3']['material_abc']=={'A':'0.1','D':'0.004','':None}
    assert data['special_m3']=={'small':'0.1','maintenance':'0.1','manual':'0.004'}
    assert (data['sea_qty'],data['air_qty'],data['sea_m3'],data['air_m3'],data['total_m3']) == ('5','6','0.103','0.001','0.104')
    assert data['partial_volume'] and data['missing'][0]['code'] == 'X3'
    body={'code':'x3','unit_cm3':'10000'}
    assert post(planner,path+'/missing-volume',body).status_code==403
    assert post(admin,path+'/missing-volume',{'code':'absent','unit_cm3':'1'}).status_code==404
    assert post(admin,path+'/missing-volume',{**body,'unit_cm3':'NaN'}).status_code==422
    assert post(admin,path+'/missing-volume',body,key='same').status_code==200
    assert post(admin,path+'/missing-volume',body,key='same').status_code==200
    assert post(admin,path+'/missing-volume',body).status_code==409
    filled=planner.get(P+path+'/overview').json()
    assert filled['total_m3']=='0.154' and not filled['partial_volume']
    with SessionLocal.begin() as db:
        v=db.get(Version,view['id'])
        v.state='RELEASED_WITH_RETURNS'
        revised=deepcopy(v.items[2])
        revised['decision']={'status':'APPROVED'}
        revised['input']['air_plan_qty']='4'
        v2=Version(id=uid(),batch_id=v.batch_id,seq=2,state='APPROVED',rule_id=v.rule_id,items=[revised])
        db.add(v2)
        b=db.get(Batch,batch['id'])
        b.current_id=v2.id
        b.state='APPROVED'
        second='/versions/'+v2.id
    historical=planner.get(P+path+'/overview?scope=released').json()
    cumulative=planner.get(P+second+'/overview?scope=released').json()
    assert (historical['rows'],historical['total_m3'])==(2,'0.104')
    assert (cumulative['rows'],cumulative['total_m3'])==(3,'0.144')
    assert planner.get(P+second+'/overview').json()['rows']==1


def test_unmatched_and_unreadable_amounts_are_not_zero(clients):
    planner=clients[0]
    _,view=current(planner)
    with SessionLocal.begin() as db:
        v=db.get(Version,view['id'])
        row=deepcopy(v.items[0])
        row['input'].update(sea_plan_qty='5%',air_plan_qty='3')
        v.items=[row]
    data=planner.get(P+'/versions/'+view['id']+'/overview').json()
    assert (data['total_m3'],data['sea_m3'],data['air_m3'])==(None,None,None)
    assert data['sea_qty'] is None and data['air_qty']=='3'
    assert data['invalid_qty_rows']==1 and data['matched']==0


def test_overview_keeps_local_grades_and_freight_units_separate(clients):
    planner=clients[0]
    _,view=current(planner)
    with SessionLocal.begin() as db:
        version=db.get(Version,view['id'])
        rows=deepcopy(version.items[:3])
        for row,unit,grade,sea,air in zip(rows,['EA','PCS','L'],['N','N1','N10'],['2','3','4.5'],['0','1','0']):
            row['input'].update(uom=unit,local_abc=grade,material_abc='B',sea_plan_qty=sea,air_plan_qty=air)
        version.items=rows
    data=planner.get(P+'/versions/'+view['id']+'/overview').json()
    assert data['abc']=={'material_abc':{'B':3}, 'local_abc':{'N':1,'N1':1,'N10':1}}
    assert data['freight_units']=={'sea':{'pcs':'5','L':'4.5'},'air':{'pcs':'1','L':'0'}}
