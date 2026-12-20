"""Excel formulas shared by the dated template and business-sheet export."""

def trend_formula(short, base, ratio):
    from .v4 import trend_labels
    up, down = trend_labels(ratio)
    a, b = f'N({short})', f'N({base})'
    return (f'=IF(AND({a}=0,{b}=0),"无销量",IF(OR({b}=0,{a}>={b}*(1+{ratio})),"{up}",'
            f'IF({a}>{b},"增加",IF({a}<={b}*(1-{ratio}),"{down}",IF({a}<{b},"减少","持平")))))')


def effective_quantity_formula(c):
    """Inline both modes in Excel. An explicit zero takes precedence over the fallback."""
    sea, air = c['sea_plan_qty'], c['air_plan_qty']
    sea_adj, air_adj = c['adjusted_plan'], c['adjusted_air']
    return f'IF({sea_adj}="",{sea},{sea_adj})+IF({air_adj}="",{air},{air_adj})'


def adjusted_formula(c, low, high):
    stock=f'({c["on_hand_qty"]}+{c["open_order_net_qty"]}+{effective_quantity_formula(c)})'
    average=f'MAX({c["avg_sales_3m"]},{c["avg_sales_6m"]})'
    status,lo,hi=c['quantity_status'],c['lower'],c['upper']
    return (f'=IF(AND({c["adjusted_plan"]}="",{c["adjusted_air"]}=""),"",IF({status}="免审核","小件免审核",IF({status}="人工审核","用品精品，按市场需求人工判断",'
            f'IF({status}="待核实","没有装车量，建议核实后备货",IF({status}="数据异常","计划数据异常，请核实",'
            f'IF({stock}<{lo},"备货少，建议增加"&TEXT({lo}-{stock},"#,##0")&"pcs",'
            f'IF({stock}>{hi},"备货多，建议减少"&TEXT({stock}-{hi},"#,##0")&"pcs","备货合理"))))))'
            f'&IF({c["delay_replenishment"]}="是","；建议延迟补货","")'
            f'&IF(OR({c["small"]}="是",{average}=0),"",IF({stock}/{average}<{low},"；周转过低预警",'
            f'IF({stock}/{average}>{high},"；周转过高预警",""))))')


def reference_formula(code, price):
    """Match the original workbook: last price, first volume. Blanks are not zero prices."""
    if price:
        value = f"LOOKUP(2,1/('价格'!$A$2:$A$80000={code}),'价格'!$M$2:$M$80000)"
    else:
        value = f"VLOOKUP({code},'体积'!$A$2:$AM$80000,39,FALSE)"
    return f'=IF({code}="",0,IFERROR(0+{value},0))'


def air_formula(code, material=None, status=None):
    """Keep the plan decision on recalculation. A changed SKU only has local workbook data."""
    value = f"VLOOKUP({code},'体积'!$A$2:$AZ$80000,52,FALSE)"
    local = (f'IF(IFERROR({value},"#无")="#无","无数据",'
             f'IF(ISNUMBER(SEARCH("AIR",{value})),"否","是"))')
    if material is not None and status in ("是","否","冲突","无数据"):
        # Escape as Excel string literals, including long material identifiers.
        raw = str(material)
        quoted = "&".join('"' + raw[i:i+100].replace('"','""') + '"' for i in range(0,len(raw),100))
        if quoted:
            local = f'IF(EXACT({code}&"",{quoted}),"{status}",{local})'
    return f'=IF({code}="","",{local})'


def label_formula(price,vol,high,medium,large):
    tag=f'IF({price}>{high},"大金额",IF({price}>={medium},"中金额",""))'
    return f'{tag}&IF({vol}>{large},IF({price}>={medium},"、","")&"大体积","")'
