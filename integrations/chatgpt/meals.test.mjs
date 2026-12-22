import test from "node:test"
import assert from "node:assert/strict"
import {weighCanteen, reviseMeals} from "./meals.ts"

const price = {yuanPerUnit:2.5,unitGrams:100,riceGramsPerBowl:160}
const plate = {dishes:[{yuan:6.25,parts:[{name:"豆腐",percent:60},{name:"青菜",percent:40}]}],riceBowls:0.5}

test("只按称重菜的金额换算，另付主食独立计算",()=>{
  const meal=weighCanteen(price,plate)
  assert.deepEqual(meal.items.map(x=>x.grams),[150,100,80])
  assert.deepEqual([meal.dishGrams,meal.riceGrams,meal.totalGrams],[250,80,330])
  const unknown=weighCanteen(price,{...plate,dishes:[...plate.dishes,{yuan:1}]})
  assert.equal(unknown.items,null)
  assert.equal(unknown.totalGrams,370)
})
test("分摊的食材总重和换算重量精确到百分之一克",()=>{
  for(let j=1;j<=300;j++){
    const meal=weighCanteen({yuanPerUnit:3.75,unitGrams:100},{dishes:[
      {yuan:j/100,parts:[{name:"甲",percent:33.33},{name:"乙",percent:33.33},{name:"丙",percent:33.34}]}
    ]})
    assert.equal(meal.items.reduce((a,b)=>a+Math.round(b.grams*100),0),Math.round(meal.dishGrams*100))
  }
  const half=weighCanteen({yuanPerUnit:8,unitGrams:100},{dishes:[{yuan:.01,parts:[{name:"甲"}]}]})
  assert.equal(half.dishGrams,.13)
})
test("非法单价、不完整比例及重复主食被拒绝",()=>{
  for(const yuanPerUnit of [0,-1,NaN,Infinity,.001,"2.5"]){
    assert.throws(()=>weighCanteen({...price,yuanPerUnit},plate))
  }
  assert.throws(()=>weighCanteen({...price,riceGramsPerBowl:undefined},plate),/克数/)
  for(const parts of [[{name:"白米饭"}],[{name:"甲",percent:101}],[{name:"甲",percent:70},{name:"乙",percent:31}],
      [{name:"甲"},{name:"乙"}],[]]){
    assert.throws(()=>weighCanteen(price,{dishes:[{yuan:3,parts}],riceBowls:1}))
  }
})
const old=Object.freeze([
  Object.freeze({id:"a",slot:"午餐",description:"手记",time:"11:40"}),
  Object.freeze({id:"b",slot:"午餐",description:"第二份"}),
  Object.freeze({id:"c",slot:"晚餐"})
])
const updates=[{id:"b",meal:{slot:"午餐",kcal:170}},{id:"a",meal:{slot:"午餐",kcal:320}}]
const apply=(meal,id)=>({...meal,id})
test("按编号更新同餐别的多条记录，保留时间、顺序和未选餐食",()=>{
  const next=reviseMeals(old,updates,apply)
  assert.deepEqual(next.map(x=>x.id),["a","b","c"])
  assert.deepEqual(next[0],{...old[0],kcal:320})
  assert.equal(next[1].kcal,170)
  assert.equal(next[2],old[2])
})
test("重复、未知、错配和末条转换失败时，输入保持原样",()=>{
  const before=JSON.stringify(old)
  for(const id of ["b","missing","c"]){
    assert.throws(()=>reviseMeals(old,[updates[0],{...updates[1],id}],apply))
  }
  assert.throws(()=>reviseMeals(old,updates,(m,id)=>{
    if(id==="a")throw new Error("转换失败")
    return apply(m,id)
  }),/转换失败/)
  assert.equal(JSON.stringify(old),before)
})
