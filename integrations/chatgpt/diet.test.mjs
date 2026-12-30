import {test} from "node:test"
import assert from "node:assert/strict"
import {canonical,energyKeys,energySplit,matching,rankMeals,makeMenu,remaining,portion} from "./diet.ts"
const targets={kcal:2100,protein:120,carbs:260,fat:70}
const recipe={id:11,name:"样例菜",nutrients:{kcal:120,protein:8,carbs:14,fat:4,fiber:1},
  yieldGrams:234,keys:["样例菜"],ingredients:[["番茄"]],ingredientNames:["番茄"],patterns:{balanced:["蔬菜"]},
  category:"蔬菜豆制品",cooking:[10,15,"stove"],allergens:["大豆"],variety:[.001],snack:false}
const recipes=[recipe,{...recipe,id:12,name:"样例面",category:"米饭面食",allergens:[],ingredients:[["面粉"]],ingredientNames:["面粉"]}]
const synonyms={"西红柿":"番茄"}
test("同一食材的别名只替换一次，忌口与现有食材在新旧索引中口径一致",()=>{
  const dish={...recipe,ingredients:[["芝麻油"]],ingredientNames:["芝麻油"]}
  for(const index of [{香油:"芝麻油"},{麻油:"芝麻油",香油:"芝麻油"}]){
    for(const name of ["芝麻油","香油","麻油","芝 麻 油"]){
      assert.equal(canonical(name,index),"芝麻油")
      assert.equal(canonical("凉拌"+name+"鸡",index),"凉拌芝麻油鸡")
      assert.deepEqual(matching([dish],{dislikes:[name]},index),[])
      assert.deepEqual(matching([dish],{pantry:[name]},index)[0].pantryMatches,["芝麻油"])
    }
    assert.equal(canonical("芝麻油和香油、麻油",index),"芝麻油和芝麻油芝麻油")
  }
})
test("供能比不更改标签热量，缺失营养值不补零",()=>{
  assert.deepEqual(energySplit({protein:10,carbs:30,fat:10}),{protein:16,carbs:48,fat:36})
  assert.equal(energySplit({protein:10,carbs:30}),null)
  assert.equal(energySplit({protein:0,carbs:0,fat:0}),null)
  assert.equal(portion(recipe.nutrients,101.05).kcal,121.26)
})
test("按过敏原、别名、设备和食材筛选",()=>{
  for(const prefs of [{allergens:["大豆"]},{dislikes:["西红柿"]},{exclude:[11]}]){
    assert.deepEqual(matching(recipes,prefs,synonyms).map(x=>x.d.id),[12])
  }
  assert.equal(matching(recipes,{equipment:["steamer"]},synonyms).length,0)
  assert.deepEqual(matching(recipes,{pantry:["西红柿"]},synonyms)[0].pantryMatches,["番茄"])
})
test("份量计入非整十克的上界，有预算时只自动安排已知价格",()=>{
  const pool=matching(recipes,{prices:{11:3}},synonyms)
  const ranked=rankMeals(pool,targets,targets,"午餐",5)
  assert.equal(ranked[0].grams,166)
  assert.equal(ranked[0].price,4.98)
  assert.equal(ranked[1].unknownPrice,true)
  const v=makeMenu(pool,targets,targets,["午餐"],5)
  assert.deepEqual(v.plans[0].items.map(x=>x.foodId),[11])
  assert.equal(v.plans[0].price,4.98)
  assert.equal(rankMeals(pool,targets,{...targets,kcal:12},"午餐").length,0)
})
test("自动搭配不同时排入米饭与面食，多道菜共用备餐时间",()=>{
  const pool=matching(recipes,{},synonyms)
  const rice={foodId:1,name:"白米饭",nutrients:{kcal:120,protein:2,carbs:25,fat:1,fiber:1},possibleAllergens:[]}
  assert.deepEqual(makeMenu(pool,targets,targets,["午餐"],null,rice).plans[0].items.map(x=>x.foodId),[1,11])
  assert.equal(makeMenu(pool,targets,targets,["午餐"],null,undefined,20).plans[0].items.length,1)
})
test("多餐余量守恒，不复用同一道候选菜，超量不倒扣",()=>{
  const pool=matching(recipes,{},synonyms)
  const menu=makeMenu(pool,targets,targets,["早餐","午餐","晚餐"])
  assert.deepEqual(menu.unallocated,remaining(targets,menu.planned))
  const ids=menu.plans.flatMap(p=>p.items.map(m=>m.foodId))
  assert.equal(ids.length,new Set(ids).size)
  for(const k of energyKeys)assert.ok(menu.planned[k]<=targets[k])
  assert.equal(remaining(targets,{...targets,kcal:3500}).kcal,0)
})

test("整餐先加未舍入营养值再取两位，分餐后总量和日记保持一致",()=>{
  const options=matching(recipes,{},synonyms)
  for(let k=0;k<30;k++){
    const t={...targets,kcal:2010+10*k}
    const menu=makeMenu(options,t,t,["午餐"])
    const meal=menu.plans[0]
    const grams=meal.items.reduce((s,i)=>s+i.grams,0)
    assert.deepEqual(meal.nutrients,portion(recipe.nutrients,grams))
    assert.deepEqual(menu.planned,meal.nutrients)
  }
})
