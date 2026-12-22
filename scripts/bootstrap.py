"""Initialize a migrated installation or extend its market catalog."""
import argparse,getpass,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.db import transaction,User,Rule,uid,now,audit
from backend.rules import MODEL_V3, default_package
from backend.auth import hasher, valid_password
from backend.roles import has_role
from backend.markets import EUROPE, LEGACY_DEFAULT, applies_to, register_markets, warehouse_config
from backend.standard_1211 import ensure_current_default as ensure_europe_default
from argon2.exceptions import VerificationError

def add_default_rules(db, admin_id, registered):
    scopes = {EUROPE if applies_to('DEFAULT', EUROPE, w) else LEGACY_DEFAULT for w in registered}
    if EUROPE in scopes:
        ensure_europe_default(db.connection(), admin_id)
    if LEGACY_DEFAULT in scopes:
        db.add(Rule(id=uid(),name='通用标准 · V3',scope='DEFAULT',scope_code=LEGACY_DEFAULT,
                    state='PUBLISHED',active=True,package=default_package(MODEL_V3),note='未来库存＝审核前净额＋海运计划＋空运计划',
                    creator=admin_id,publisher=admin_id,published_at=now()))


def bootstrap(username,name,password,warehouses):
    if not valid_password(password):raise ValueError('初始密码需为 6–200 位')
    if not username.strip() or not name.strip():raise ValueError('请填写账号与姓名')
    with transaction() as db:
        if db.query(User).first():raise ValueError('数据库已有账号，不能重复初始化，请使用人员管理页面')
        registered, _ = register_markets(db,warehouses)
        admin=User(id=uid(),username=username,name=name,password_hash=hasher.hash(password),roles=['ADMIN'],warehouses=[w.code for w in registered]);db.add(admin)
        add_default_rules(db,admin.id,registered)
        audit(db,admin,'初始化正式环境',warehouses=admin.warehouses)
    return {'initialized':True,'admin':username,'warehouses':len(warehouses),'demo_data_created':False}


def extend_markets(username, password, warehouses):
    with transaction() as db:
        admin=db.query(User).filter_by(username=username,active=True).with_for_update().first()
        try:
            if not admin or not has_role(admin, 'ADMIN') or not hasher.verify(admin.password_hash,password):
                raise ValueError('需要有效的管理账号和密码')
        except VerificationError as exc:
            raise ValueError('需要有效的管理账号和密码') from exc
        registered, added = register_markets(db, warehouses)
        if added:
            admin.warehouses = list(dict.fromkeys([*admin.warehouses,*added]))
        european=db.query(Rule).filter_by(scope='DEFAULT',scope_code=EUROPE,state='PUBLISHED',active=True).first()
        if european is None and any(applies_to('DEFAULT',EUROPE,w) for w in registered):
            rule_id, created = ensure_europe_default(db.connection(), admin.id)
            european = db.get(Rule, rule_id)
            if created:
                audit(db,admin,'创建欧洲通用标准',rule_id=rule_id)
        if added:
            audit(db,admin,'扩展计划审核市场',warehouses=added)
        return {'added':added,'warehouses':[w.code for w in registered],
                'europe_rule_state':european.state if european else None}


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--admin',required=True);p.add_argument('--name');p.add_argument('--warehouses',required=True)
    p.add_argument('--extend-markets',action='store_true');args=p.parse_args()
    if not args.extend_markets and not args.name:p.error('初始化需要 --name')
    try:
        config=warehouse_config(args.warehouses)
        if args.extend_markets:
            result=extend_markets(args.admin,getpass.getpass('现有管理账号密码（不回显）: '),config)
        else:
            password=getpass.getpass('初始管理密码（6–200 位，不回显）: ')
            if password!=getpass.getpass('再输入一次: '):sys.exit('两次密码不一致')
            result=bootstrap(args.admin,args.name,password,config)
        print(json.dumps(result,ensure_ascii=False))
    except Exception as e:sys.exit(str(e))
