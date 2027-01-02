"""Price-to-weight estimates matching integrations/chatgpt/meals.ts. No writes."""
from decimal import Decimal
from unicodedata import normalize

from .formulas import number


def hundredths(value, maximum=10000):
    if type(value) not in (int,float) or number(value,"计价与份量",.01,maximum)!=value:
        raise ValueError("请填写正数，最多保留两位小数。")
    return int(Decimal(str(value))*100)


def split_mass(mass,parts):
    """Largest remainders, with ties resolved in the original order."""
    if not isinstance(parts,list) or not 1<=len(parts)<=20:
        raise ValueError("每道菜可拆成一至二十项食材。")
    ratios=[]
    for p in parts:
        if not isinstance(p,dict) or p.keys()-{"name","percent","foodId"} or (
                not isinstance(p.get("name"),str) or not 1<=len(p["name"].strip())<=60):
            raise ValueError("请核对食材名称。")
        if "foodId" in p and (type(p["foodId"]) is not int or p["foodId"]<=0):
            raise ValueError("请核对食材编号。")
        ratios.append(hundredths(p.get("percent",100 if len(parts)==1 else None),100))
    if sum(ratios)!=10000:
        raise ValueError("请将油和酱汁也计入，食材占比应合计为百分之一百。")
    grams=[mass*r//10000 for r in ratios]
    order=sorted(range(len(parts)),key=lambda n:-(mass*ratios[n]%10000))
    for i in order[:mass-sum(grams)]:
        grams[i]+=1
    if min(grams)<=0:
        raise ValueError("有食材分量过小，请核对计价和占比。")
    return [dict(name=p["name"].strip(),grams=w/100,**({"foodId":p["foodId"]} if "foodId" in p else {}))
            for p,w in zip(parts,grams)]


def weigh(data,default=None):
    if not isinstance(data,dict) or data.keys()-{"dishes","pricing","riceBowls","reportedProtein","usualGrams"}:
        raise ValueError("请核对本次称重信息。")
    comparison={}
    if "reportedProtein" in data:
        reported=data["reportedProtein"]
        if type(reported) not in (int,float) or number(reported,"口述蛋白质",0,2000)!=reported:
            raise ValueError("请核对口述蛋白质克数，最多保留两位小数。")
        # A comparison only. Never add a nutrient mass to the purchased weight.
        comparison["reportedProtein"]=reported
    price=data.get("pricing",default)
    if not isinstance(price,dict) or price.keys()-{"yuanPerUnit","unitGrams","riceGramsPerBowl"}:
        raise ValueError("请先填写食堂的单价和计价克数。")
    cost=hundredths(price.get("yuanPerUnit"))
    unit=hundredths(price.get("unitGrams"))
    if "riceGramsPerBowl" in price:
        hundredths(price["riceGramsPerBowl"],2000)
    if "usualGrams" in data:
        if data.keys()-{"usualGrams","pricing"}:
            raise ValueError("常用分量只供估价，请另填实际金额。")
        mass=hundredths(data["usualGrams"])
        amount=(mass*cost+unit//2)//unit
        if not 0<amount<=1000000:
            raise ValueError("估计金额超出计价范围，请填写实付金额。")
        return dict(estimatedYuan=amount/100,usualGrams=mass/100)
    rows=data.get("dishes")
    if not isinstance(rows,list) or not 1<=len(rows)<=12:
        raise ValueError("每次可换算一至十二道菜。")
    dishes,items=[],[]
    total=rice=0
    for row in rows:
        if not isinstance(row,dict) or row.keys()-{"yuan","parts"}:
            raise ValueError("请核对称重菜的金额。")
        amount=hundredths(row.get("yuan"))
        mass=(amount*unit+cost//2)//cost
        if not 0<mass<=1000000:
            raise ValueError("菜品重量超出范围，请核对单价。")
        total+=mass
        parts=split_mass(mass,row["parts"]) if "parts" in row else []
        dishes.append(dict(yuan=row["yuan"],grams=mass/100,items=parts))
        items.extend(parts)
    if "riceBowls" in data:
        if any(i.get("foodId")==1 or any(t in normalize("NFKC",i["name"]) for t in ("米饭","白饭","米飯","白飯")) for i in items):
            raise ValueError("菜品已经包含米饭，请勿重复计算。")
        if "riceGramsPerBowl" not in price:
            raise ValueError("另付米饭时请填写每碗克数。")
        rice=(hundredths(data["riceBowls"],20)*hundredths(price["riceGramsPerBowl"],2000)+50)//100
        if not 0<rice<=1000000:
            raise ValueError("请核对米饭份量。")
        items.append(dict(name="米饭",foodId=1,grams=rice/100))
    if len(items)>35:
        raise ValueError("请合并同类食材，最多三十五项。")
    return dict(dishes=dishes,dishGrams=total/100,riceGrams=rice/100,totalGrams=(total+rice)/100,
                items=items if all(d["items"] for d in dishes) else None, **comparison)
