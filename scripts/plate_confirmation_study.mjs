// Synthetic controls for meal portion confirmation. No model, media, account,
// network, or journal is used. Run with node scripts/plate_confirmation_study.mjs.
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import foods from '../data/foods.json' with {type:'json'};
import {preparePhotoPortions} from '../integrations/chatgpt/diary-analysis.mjs';

const byId=new Map(foods.map(row=>[row[0],row]));
const menus=[
  [[1,165],[2,135],[6,100],[3,50]],
  [[10,200],[11,110],[19,70],[3,55]],
  [[5,45],[4,250],[7,110],[3,50]],
  [[1,145],[15,120],[9,85],[6,100]],
  [[13,80],[18,160],[12,175],[3,45]],
  [[14,140],[2,120],[20,100],[16,70]]
];
const scenarios=[
  {percent:[100,100,100,100]},                 // correct
  {percent:[135,100,100,100]},                 // one estimate off
  {percent:[100,70,125,100]},                  // two estimates off
  {percent:[120,95,100,100],omission:2}        // hidden ingredient
];
const rounded=v=>Math.round(100*v)/100;
const cg=v=>Math.round(100*v);
const macros=['kcal','protein','carbs','fat'];
const total=items=>rounded(items.reduce((sum,it)=>sum+it.grams,0));
function nutrient(items,key){
  const column=macros.indexOf(key)+2;
  return rounded(items.reduce((sum,it)=>sum+it.grams*byId.get(it.foodId)[column]/100,0));
}
function trials(){
  const rows=[];
  for(const [index,menu] of menus.entries())for(const {percent,omission} of scenarios)
    for(const hasNet of [false,true]){
      const truth=menu.map(([foodId,grams])=>({foodId,name:byId.get(foodId)[1],grams,portionBasis:'weighed'}));
      // The last item is separately weighed at the outset.
      const start=truth.map((item,i)=>{
        if(i===3)return {...item};
        const grams=Math.round(item.grams*percent[i]/100);
        return {...item,grams,...(i===0&&index%2===0?{grams:2*grams,eatenPercent:50}:{}),
          portionBasis:i===1?'user':'image'};
      }).filter((_,i)=>i!==omission);
      rows.push({truth,omission,plate:{observed:true,slot:'午餐',photoScope:'served',
        items:start,...(hasNet?{netGrams:total(truth)}:{})}});
    }
  return rows;
}
function evaluate({truth,omission,plate},policy){
  const items=structuredClone(plate.items);
  const weigh=foodId=>({...truth.find(row=>row.foodId===foodId)});
  const audit=['full','adaptive','auditOne'].includes(policy);
  let asked=0;
  // Simulated inventory confirmation never gives the algorithm the missing
  // weight for free. Adding a missed ingredient also costs a numeric answer.
  if(audit&&omission!=null){
    items.splice(omission,0,weigh(truth[omission].foodId));
    asked++;
  }
  let step;
  for(;;){
    step=preparePhotoPortions({...plate,items});
    assert.equal(step.status,'preview');
    if(plate.netGrams!=null)assert.equal(cg(step.totalGrams),cg(plate.netGrams));
    const final=step.input.analysis.dish.items;
    for(const [i,it] of items.entries())if(it.portionBasis==='weighed')assert.equal(final[i].grams,it.grams);
    const free=items.filter(it=>it.portionBasis!=='weighed');
    if(policy==='baseline'||policy==='one'&&(asked||!step.focus)||
      policy==='auditOne'&&(asked>Number(omission!=null)||!step.focus)||!free.length||
      policy==='adaptive'&&plate.netGrams!=null&&free.length===1)break;
    const pos=(policy!=='full'&&step.focus)?step.focus.itemNumber-1:items.indexOf(free[0]);
    assert.notEqual(items[pos].portionBasis,'weighed');
    items[pos]=weigh(items[pos].foodId);
    asked++;
    assert.ok(asked<=truth.length);
  }
  const actual=step.input.analysis.dish.items;
  const absent=truth.filter(it=>!actual.some(a=>a.foodId===it.foodId)).length;
  const wrong=truth.filter(it=>actual.find(a=>a.foodId===it.foodId)?.grams!==it.grams).length;
  const errors=Object.fromEntries(macros.map(k=>[k,Math.abs(nutrient(actual,k)-nutrient(truth,k))]));
  return {asked,audit:Number(audit),absent,wrong,errors,netMatched:plate.netGrams!=null};
}
export function runPlateStudy(){
  const batch=trials();
  const results={};
  for(const policy of ['baseline','one','auditOne','full','adaptive']){
    const records=batch.map(trial=>evaluate(trial,policy));
    const sum=fn=>records.reduce((n,row)=>n+fn(row),0);
    const mae=Object.fromEntries(macros.map(key=>[key,rounded(sum(row=>row.errors[key])/records.length)]));
    results[policy]={plates:records.length,audits:sum(r=>r.audit),weights:sum(r=>r.asked),
      wrongPortions:sum(r=>r.wrong),missedDishes:sum(r=>r.absent),matchedNet:sum(r=>Number(r.netMatched)),
      exactPlates:sum(r=>Number(!r.wrong)),maxKcal:rounded(Math.max(...records.map(r=>r.errors.kcal))),mae};
  }
  // A measured total is conserved even if the user forgets to mention a food.
  // The two strategies using a simulated complete inventory should be exact.
  for(const p of Object.values(results))assert.equal(p.matchedNet,batch.length/2);
  for(const p of [results.full,results.adaptive])assert.equal(p.exactPlates,batch.length);
  assert.equal(results.one.missedDishes,results.baseline.missedDishes);
  assert.ok(results.adaptive.weights<results.full.weights);
  return results;
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href)
  console.log(JSON.stringify(runPlateStudy(),null,2));
