/** Deterministic desktop meal scoring. Inputs are reference data and explicit preferences only. */
export const macroKeys=["protein","carbs","fat"] as const
export const energyKeys=["kcal",...macroKeys] as const
export type Goals=Record<typeof energyKeys[number],number>
export type Nutrients=Goals&{fiber:number}
export type Preferences={
  dislikes?:string[]; pantry?:string[]; allergens?:string[]; equipment?:string[]
  budget?:number|null; maxMinutes?:number|null; prices?:Record<string,number>
  pattern?:string; exclude?:number[]
}
export type Recipe={
  id:number; name:string; nutrients:Nutrients; yieldGrams:number; cooking:(number|string|null)[]|null
  keys:string[]; snack:boolean; category?:string; ingredients:string[][]; patterns:Record<string,string[]>
  allergens:string[]; variety:number[]; ingredientNames:string[]
}
export const cents=(x:number)=>Math.round((x+Number.EPSILON)*100)/100
export function energySplit(v:Partial<Record<typeof macroKeys[number],number|null>>){
  if(v.protein==null||v.carbs==null||v.fat==null)return null
  const p=v.protein*4,c=v.carbs*4,f=v.fat*9,sum=p+c+f
  if(!sum)return null
  const pct=(x:number)=>Math.round(1000*x/sum)/10
  return {protein:pct(p),carbs:pct(c),fat:pct(f)}
}
export function portion(f:Nutrients,g:number):Nutrients{
  // Catalog values and gram weights have at most two decimal places.
  const scale=Math.round(g*100)
  const each=(v:number)=>Math.floor((Math.round(v*100)*scale+5000)/10000)/100
  return {kcal:each(f.kcal),protein:each(f.protein),carbs:each(f.carbs),fat:each(f.fat),fiber:each(f.fiber)}
}
function fractions(v:Goals){
  const p=v.protein*4,c=v.carbs*4,f=v.fat*9,total=p+c+f
  return [p/total,c/total,f/total]
}
export function bestPortion(d:Recipe,t:Goals,r:Goals,desired:number[],price?:number,budget?:number|null){
  const v=d.nutrients
  if(!v.kcal||!(v.fat+v.protein+v.carbs))return
  const shares=fractions(v)
  if(shares[2]>=.75&&v.fat>=20)return
  let max=Math.min(250,Math.floor(d.yieldGrams),Math.floor(100*r.kcal/v.kcal))
  if(price&&budget!=null)max=Math.min(max,Math.floor(100*budget/price))
  if(shares[2]>=.55)max=Math.min(max,Math.floor(100*Math.min(18,t.fat*.25)/v.fat))
  if(max<60)return
  const balance=1-shares.reduce((s,x,i)=>s+Math.abs(x-desired[i]),0)/2
  const before=energyKeys.reduce((a,k)=>a+(r[k]/t[k])**2,0)
  let score=0,grams=0
  for(let g=60;g<=max;g=Math.min(g+10,max)){
    const n=portion(v,g)
    if(!macroKeys.some(k=>n[k]>r[k]+Math.min(4,t[k]*.04))){
      const after=energyKeys.reduce((s,k)=>s+(Math.max(0,r[k]-n[k])/t[k])**2,0)
      const excess=macroKeys.reduce((s,k)=>s+Math.max(0,n[k]-r[k])/t[k],0)
      const gain=(before-after)*balance**2-excess
      if(gain>score){score=gain;grams=g}
    }
    if(g===max)break
  }
  if(!grams)return
  const nutrients=portion(v,grams)
  const variety=d.variety.reduce((s,x)=>s+Math.min(1,x*grams),0)/(d.variety.length||1)
  score*=1+.05*variety+.03*Math.min(1,Math.round(nutrients.fiber*10)/60)+.03*Number(!!d.patterns.balanced?.length)
  return {grams,nutrients,score}
}
export function canonical(text:string,synonyms:Record<string,string>){
  let v=text.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]/gu,"")
  // Older indexes included the suffix 麻油. Replacing it in the canonical
  // name would add another 芝 on each lookup. Match desktop next_meal._key.
  for(const [alias,name] of Object.entries(synonyms)){
    if(alias!=="麻油"||name!=="芝麻油")v=v.replaceAll(alias,name)
  }
  return v.replace(/(?<!芝)麻油/g,"芝麻油")
}
export function matching(recipes:Recipe[],prefs:Preferences,synonyms:Record<string,string>){
  const terms=(a?:string[])=>a?.map(s=>canonical(s,synonyms)).filter(Boolean)??[]
  const avoid=terms(prefs.dislikes),pantry=terms(prefs.pantry)
  const matches=(keys:string[],words:string[])=>words.some(w=>keys.some(k=>k.includes(w)))
  return recipes.flatMap(d=>{
    if(prefs.exclude?.includes(d.id)||prefs.allergens?.some(a=>d.allergens.includes(a)))return []
    if(matches(d.keys,avoid)||d.ingredients.some(keys=>matches(keys,avoid)))return []
    const patternFocus=prefs.pattern?d.patterns[prefs.pattern]??[]:[]
    if(prefs.pattern&&!patternFocus.length)return []
    if(prefs.maxMinutes!=null&&(!d.cooking||Number(d.cooking[1])>prefs.maxMinutes))return []
    if(prefs.equipment?.length&&(!d.cooking||d.cooking[2]&&!prefs.equipment.includes(String(d.cooking[2]))))return []
    const pantryMatches=d.ingredientNames.filter((_,i)=>matches(d.ingredients[i],pantry))
    return [{d,patternFocus,pantryMatches,pricePer100g:prefs.prices?.[d.id]}]
  })
}
export type Pool=ReturnType<typeof matching>
export function rankMeals(pool:Pool,t:Goals,r:Goals,slot:string,budget?:number|null){
  if(!energyKeys.every(k=>Number.isFinite(t[k])&&t[k]>0&&Number.isFinite(r[k])&&r[k]>=0)
    ||r.kcal<=0||!macroKeys.some(k=>r[k]))return []
  const target=fractions(t),desired=fractions(r).map((x,i)=>.8*x+.2*target[i])
  return pool.flatMap(({d,patternFocus,pantryMatches,pricePer100g})=>{
    const best=bestPortion(d,t,r,desired,pricePer100g,budget)
    if(!best)return []
    const {grams,nutrients}=best
    const score=best.score+.06*pantryMatches.length/d.ingredients.length+Math.min(.06,.02*patternFocus.length)
    const price=pricePer100g==null?null:cents(pricePer100g*grams/100)
    const unknownPrice=budget!=null&&price==null
    const snack=(slot==="午餐"||slot==="晚餐")&&d.snack
    return [{foodId:d.id,name:d.name,grams,nutrients,price,pricePer100g,patternFocus,pantryMatches,
      possibleAllergens:d.allergens,score,unknownPrice,snack}]
  }).sort((a,b)=>Number(a.unknownPrice)-Number(b.unknownPrice)||Number(a.snack)-Number(b.snack)||b.score-a.score||a.foodId-b.foodId)
}
export const remaining=(t:Goals,n:Goals):Goals=>({
  kcal:Math.max(0,cents(t.kcal-n.kcal)),protein:Math.max(0,cents(t.protein-n.protein)),
  carbs:Math.max(0,cents(t.carbs-n.carbs)),fat:Math.max(0,cents(t.fat-n.fat))
})

export type MenuItem={foodId:number;name:string;grams:number;nutrients:Nutrients;price:number|null;possibleAllergens:string[]}
export const addFoods=(items:{nutrients:Nutrients}[]):Nutrients=>{
  const total={kcal:0,protein:0,carbs:0,fat:0,fiber:0}
  for(const k of [...energyKeys,"fiber"] as const)total[k]=cents(items.reduce((a,x)=>a+x.nutrients[k],0))
  return total
}
export type Staple={foodId:number;name:string;nutrients:Nutrients;possibleAllergens:string[]}
/** Compose separate slots without counting one meal twice. This never records consumption. */
export function makeMenu(pool:Pool,t:Goals,left:Goals,slots:string[],budget?:number|null,staple?:Staple,maxMinutes?:number|null){
  const used=new Set<number>()
  const recipeMap=new Map(pool.map(({d})=>[d.id,d]))
  // Match the desktop diary: round once per meal, then add the rounded meals for the day.
  function mealTotal(items:MenuItem[]):Nutrients{
    const value={kcal:0,protein:0,carbs:0,fat:0,fiber:0}
    for(const k of [...energyKeys,"fiber"] as const){
      const sum=items.reduce((s,i)=>{
        const food=i.foodId===staple?.foodId?staple.nutrients:recipeMap.get(i.foodId)!.nutrients
        return s+Math.round(food[k]*100)*Math.round(i.grams*100)
      },0)
      value[k]=Math.floor((sum+5000)/10000)/100
    }
    return value
  }
  let unallocated={...left}
  const weights:Record<string,number>={"早餐":25,"午餐":40,"晚餐":35,"加餐":10}
  const plans=slots.map((slot,i)=>{
    const weight=(weights[slot]??10)/slots.slice(i).reduce((s,k)=>s+(weights[k]??10),0)
    const quota={...unallocated}
    for(const k of energyKeys)quota[k]=Math.floor(unallocated[k]*weight*100)/100
    const items:MenuItem[]=[]
    if(staple&&slot!=="加餐"&&slot!=="早餐"&&budget==null){
      const f=staple.nutrients
      const grams=10*Math.floor(Math.min(25,quota.kcal*4/f.kcal,quota.carbs*7/f.carbs))
      const nutrients=portion(f,grams)
      if(grams>=60&&energyKeys.every(k=>nutrients[k]<=quota[k]))items.push({...staple,grams,nutrients,price:null})
    }
    let money=budget
    let dishes=0,timeLeft=maxMinutes
    let grain=!!items.length,vegetable=false
    for(let j=0;j<3;j++){
      const rest=remaining(quota,mealTotal(items))
      if(rest.kcal<40)break
      const options=rankMeals(pool.filter(({d})=>!used.has(d.id)&&
        !(grain&&(d.category==="米饭面食"||d.snack||/粥$/.test(d.name)))&&
        (timeLeft==null||d.cooking&&Number(d.cooking[1])<=timeLeft)),t,rest,slot,money)
      const feasible=options.filter(x=>(money==null||x.price!=null)&&energyKeys.every(k=>x.nutrients[k]<=rest[k]))
      const side:typeof feasible[number]|undefined=dishes&&!vegetable?feasible.find(x=>recipeMap.get(x.foodId)?.category==="蔬菜豆制品"):undefined
      const option:typeof feasible[number]|undefined=side||feasible[0]
      if(!option)break
      const picked:Recipe=recipeMap.get(option.foodId)!
      if(timeLeft!=null)timeLeft-=Number(picked.cooking?.[1])
      grain ||= picked.category==="米饭面食"||picked.snack||/粥$/.test(picked.name)
      vegetable ||= picked.category==="蔬菜豆制品"
      const {foodId,name,grams,nutrients,price,possibleAllergens}=option
      items.push({foodId,name,grams,nutrients,price,possibleAllergens})
      dishes++;used.add(foodId)
      if(money!=null&&price!=null)money=cents(money-price)
    }
    if(!dishes)items.length=0
    const nutrients=mealTotal(items)
    unallocated=remaining(unallocated,nutrients)
    return {slot,quota,items,nutrients,macroShares:energySplit(nutrients),remaining:remaining(quota,nutrients),
      price:items.length&&items.every(x=>x.price!=null)?cents(items.reduce((s,x)=>s+x.price!,0)):null}
  })
  return {plans,unallocated,planned:addFoods(plans)}
}
