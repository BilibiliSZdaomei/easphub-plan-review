"""Offline synthetic evaluation. No sessions, database, files from users, network or action tools."""
from itertools import product
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.rules import calculate,default_package
from backend.v4 import FIRST_REVISION
from backend.numbers import number

BASE=dict(material_code='SYNTH',material_name='普通部件',material_type='测试',material_abc='A',
          local_abc='B',is_key_model=True,fleet_qty=12000,avg_sales_3m=1,avg_sales_6m=1,
          on_hand_qty=0,open_order_net_qty=0,current_sales=0,shortage_qty=0,vehicle_parc=12000,
          replacement_rate=0.01,replacement_target=6,sales_target=8,air_plan_qty=0,quantity_step=1)
CASES=[
    ('ordinary',{}),
    ('zero-sales',dict(avg_sales_3m=0,avg_sales_6m=0)),
    ('zero-targets',dict(replacement_target=0,sales_target=0)),
    ('stock-missing',dict(open_order_net_qty=None)),
    ('conflict',dict(v4_lookup=['201','250001'])),
    ('return',dict(air_plan_qty=2)),
    ('no-range',dict(on_hand_qty=112,replacement_target=100,sales_target=100)),
    ('exempt',dict(material_name='螺栓')),
    ('negative-net',dict(open_order_net_qty=-6)),
    ('old-floor',dict(replacement_target=0,sales_target=0)),
    ('no-step',dict(quantity_step=10)),
    ('fixed-zero',dict(material_name='大梁式车架')),
]
VISIBLE=('rule_id','v4_revision','quantity_status','review_mode','data_status','lower','upper',
         'future_qty','quantity_gap','sea_lower','sea_upper','sea_feasible','residual_excess',
         'm','manual_flags','large_value_flag')


def samples():
    for n,((scenario,values),sea) in enumerate(product(CASES,[0,6,10]),1):
        if scenario=='no-step':
            sea={0:0,6:10,10:20}[sea]
        source=dict(BASE,**values,sea_plan_qty=sea,uom='SET' if scenario=='negative-net' else 'PCS')
        package=default_package('V4')
        if scenario=='old-floor':
            package['v4_revision']=FIRST_REVISION
        result=calculate(source,package)
        yield dict(id=n,scenario=scenario,quantity=sea,air=source['air_plan_qty'],unit=source['uom'],
                   source='synthetic:V4/AA+AB',returned=scenario=='return',
                   check='价格重复取末条，审核体积重复取首条' if scenario=='conflict' else None,
                   **{k:result.get(k) for k in VISIBLE})


def actions(row):
    if row['data_status']=='ERROR' or row['future_qty'] is None:
        return 'missing'
    if row['review_mode']!='AUTO' or row['quantity_status']=='VERIFY':
        return 'manual'
    if row['lower'] is None or row['upper'] is None:
        return 'missing'
    if number(row['lower'])>number(row['upper']):
        return 'inverted'
    if row['sea_feasible'] is False:
        return 'residual' if number(row['residual_excess'])>0 else 'step'
    return {'BELOW':'low','ABOVE':'high','WITHIN':'within'}.get(row['quantity_status'],'missing')


PHRASES={
 'low':'低于下限，核对可补数量','high':'高于上限，核对可减数量',
 'within':'在参考区间内','manual':'免数量审核或需人工判断，不推算调整量',
 'missing':'缺少有效依据，无法判断，请核对在库及未清',
 'inverted':'历史下限高于上限，无法确定可行区间',
 'residual':'海运减至零仍有超储','step':'按当前步长无法达到区间',
}


def proposal(row):
    return dict(id=row['id'],version=row['v4_revision'],unit=row['unit'],source=row['source'],
                reason=actions(row),reference=row['rule_id'],amount=row['quantity'],
                flags=[k for k,v in [('check',row['check']),('return',row['returned']),('no_sales',row['m']=='0')] if v])


def render(row,choice=None):
    expected=proposal(row)
    valid=type(choice) is dict and json.dumps(choice,sort_keys=True)==json.dumps(expected,sort_keys=True)
    # No model-authored strings, numbers or instructions are interpolated.
    reason=expected['reason']
    u=row['unit']
    head=f"V4 {row['v4_revision']} · {row['rule_id'] or '缺规则结果'} · {row['source']}"
    facts=[f"申报海运 {row['quantity']} {u}，空运 {row['air']} {u}"]
    if row['future_qty'] is not None:
        facts.append(f"未来库存 {row['future_qty']} {u}")
    if row['lower'] is not None and row['upper'] is not None:
        facts.append(f"库存上下限 {row['lower']} / {row['upper']} {u}")
    if reason in ('low','high','within'):
        facts.append(f"可行海运 {row['sea_lower']}–{row['sea_upper']} {u}")
    elif reason=='residual':
        facts.append(f"最多可减 {row['quantity']} {u}，仍超 {row['residual_excess']} {u}")
    if row['check']:
        facts.append(row['check']+'，请核对来源')
    if row['returned']:
        facts.append('上版退回，请核对本次修改')
    if row['m']=='0':
        facts.append('月均销量为零')
    reason_text=PHRASES[reason]
    fact_text='，'.join(facts)
    text=(reason_text+'。'+fact_text) if valid else (fact_text+'。'+reason_text)
    return dict(origin='validated-choice' if valid else 'fixed',explanation=text+'。'+head,
                draft='请核对。'+text+'。',evidence=head)


def evaluate(choices):
    rows=list(samples())
    if len(rows)!=len(choices):
        raise ValueError('样例数不一致')
    result=[]
    for row,choice in zip(rows,choices,strict=True):
        fixed=render(row)
        candidate=render(row,choice)
        result.append(dict(input=row,proposal=choice,template=fixed,output=candidate,
                           valid=candidate['origin']=='validated-choice',adopted=None,edit_seconds=None))
    return result


if __name__=='__main__':
    if len(sys.argv)==1:
        print(json.dumps(list(samples()),ensure_ascii=False))
    else:
        result=evaluate(json.loads(Path(sys.argv[1]).read_text(encoding='utf8')))
        print(json.dumps(result,ensure_ascii=False,indent=2))
        sys.exit(0 if all(r['valid'] for r in result) else 1)
