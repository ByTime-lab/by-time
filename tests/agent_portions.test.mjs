import assert from 'node:assert/strict';
import test from 'node:test';
import {preparePhotoPortions,previewAnalysis} from '../integrations/chatgpt/diary-analysis.mjs';
import {foodName} from '../integrations/chatgpt/diary-training.mjs';
import {classify} from '../integrations/chatgpt/diary-intent.mjs';
import meals from '../integrations/chatgpt/tools.json' with {type:'json'};

const observed=(items,more={})=>preparePhotoPortions({observed:true,slot:'午餐',photoScope:'eaten',items,...more});
const rice={foodId:1,name:'米饭',portionBasis:'image',grams:200};
const chicken={foodId:1171477,name:'烤鸡胸肉',portionBasis:'image',grams:135};
test('按规范食材编号区分烤制成品和生肉，未确认不得按生重分配餐盘总重',()=>{
  assert.equal(foodName(1171477),'烤鸡胸肉');
  assert.equal(foodName(1171077),'生鸡胸肉');
  const plate=observed([rice,chicken],{netGrams:300});
  assert.equal(plate.status,'preview');
  assert.equal(plate.totalGrams,300);
  assert.equal(plate.input.analysis.dish.items[1].foodId,1171477);
  assert.equal(observed([rice,{...chicken,foodId:1171077}]).status,'clarify');
  assert.equal(observed([rice,{...chicken,name:'生鸡胸肉',foodId:1171077}],{netGrams:300}).status,'clarify');
  assert.equal(classify('记午餐生鸡胸肉120克').direct,false);
});
test('食物库扩容后仍不能用画面猜油量，已核对的食用油不能再填用油未知',()=>{
  for(const [foodId,name] of [[8,'食用油'],[1171413,'橄榄油'],[1172336,'菜籽油']]){
    const oil={name,foodId,portionBasis:'image',grams:10};
    assert.match(observed([rice,oil]).guidance,/用油/);
    const user={...oil,portionBasis:'user'};
    assert.equal(observed([rice,user]).status,'preview');
    assert.equal(observed([rice,user],{oil:'unknown'}).status,'clarify');
  }
});
test('直接传给宿主的分析也要核对油量、净重和食物处理方式',()=>{
  const photo=structuredClone(observed([rice,chicken],{netGrams:300}).input);
  assert.equal(previewAnalysis(photo).status,'preview');
  Object.assign(photo.analysis.dish.items[1],{foodId:1171077,name:'生鸡胸肉'});
  assert.notEqual(previewAnalysis(photo).status,'preview');
  const oil=structuredClone(observed([rice,{foodId:1171413,name:'橄榄油',grams:10,portionBasis:'user'}]).input);
  assert.equal(previewAnalysis(oil).status,'preview');
  for(const label of ['用油未知','用户确认无额外用油']){
    const conflict=structuredClone(oil);
    conflict.analysis.basis.push(label);
    assert.notEqual(previewAnalysis(conflict).status,'preview');
  }
  oil.analysis.basis=['第1、2项图像估算','食物库换算','成品分量'];
  assert.notEqual(previewAnalysis(oil).status,'preview');
});
test('替换只释放选定餐次，以同一份公开工具声明供宿主核对',()=>{
  const q=meals.tools.find(t=>t.name==='bytime_diet_plan').inputSchema.properties;
  assert.deepEqual(q.replace.enum,q.slot.enum);
});
