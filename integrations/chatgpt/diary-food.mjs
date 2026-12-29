// Generated ingredient index is checked against the same pinned CSV as the desktop.
// A name alone is insufficient where more than one preparation has that name.
import base from '../../data/foods.json' with {type:'json'};
import ingredients from './ingredients.json' with {type:'json'};
import home from '../../data/chinese_dishes_reference.json' with {type:'json'};
import research from '../../data/research_dishes_reference.json' with {type:'json'};

const byId=new Map(),byName=new Map();
function register(id,name,values,preparation){
  if(byId.has(id))throw Error('食物编号重复。');
  const [kcal,protein,carbs,fat,fiber]=values;
  const nutrition=Object.freeze({kcal,protein,carbs,fat,fiber});
  const food=Object.freeze({id,name,nutrition,preparation,
    oil:id===8||preparation.includes('烹调油'),
    weight:preparation.startsWith('生·')||preparation==='生'||preparation.startsWith('未烹调')?'生重':
      preparation.startsWith('熟')||id===1?'熟重':preparation.startsWith('干燥')?'干重':'参考分量'});
  byId.set(id,food);
  byName.set(name,byName.has(name)?null:food);
}
for(const [id,name,...values] of base)register(id,name,values,'常用食物');
for(const [id,name,kcal,protein,carbs,fat,fiber,prep] of ingredients)
  register(id,name,[kcal,protein,carbs,fat,fiber],prep);
for(const [catalogue,start] of [[home,2_000_000_000],[research,2_050_000_000]]){
  for(const d of catalogue.dishes)register(start+d.id,d.name,[d.kcal,d.protein,d.carbs,d.fat,d.fiber],'成品·参考做法');
}

export const reference=id=>byId.get(id);
export const foodName=id=>reference(id)?.name;
export const uniqueFood=name=>byName.get(name)??undefined;
export const recognized=name=>byName.has(name);
export function values(items){
  return Object.fromEntries(['kcal','protein','carbs','fat'].map(k=>{
    const numerator=items.reduce((sum,i)=>sum+Math.round(i.grams*100)*Math.round(reference(i.foodId).nutrition[k]*100),0);
    return [k,Math.floor((numerator+5000)/10000)/100];
  }));
}
