import test from 'node:test';
import assert from 'node:assert/strict';
import {study,cases,duplicateWrite} from '../scripts/utterance_study.mjs';

test('一次推进中多记一餐或一组也算重复，明确再吃一份只增加一行',()=>{
  const before={version:4,meals:[{id:1}],workouts:[{id:2}]};
  const next={...before,version:5};
  for(const [write,key] of [['log_day','meals'],['step','workouts']]){
    const single={...next,[key]:[...before[key],{id:3}]};
    assert.equal(duplicateWrite(before,single,write),false);
    assert.equal(duplicateWrite(before,{...single,[key]:[...single[key],{id:4}]},write),true);
    assert.equal(duplicateWrite(before,{...single,version:6},write),true);
  }
  const extra={...next,meals:[...before.meals,{id:3}]};
  assert.equal(duplicateWrite(before,next,'update_meals'),false);
  assert.equal(duplicateWrite(before,extra,'update_meals'),true);
  assert.equal(duplicateWrite(before,{...next,meals:[]},'correct'),false);
  assert.equal(duplicateWrite(before,extra,'correct'),true);
});

test('合成语句分别统计工具交接与人工给定意图后的执行，假设或否定不得写入',async()=>{
  const {simple,structured}=await study();
  assert.ok(cases.length>=24);
  assert.equal(new Set(cases.map(([text])=>text)).size,cases.length);
  for(const row of [simple,structured]){
    assert.equal(row.inputs,cases.length);
    assert.equal(row.wrong,0);assert.equal(row.duplicate,0);
    assert.ok(row.calls>row.correct);
  }
  assert.equal(structured.correct,structured.facts);
  assert.equal(structured.outcomes,cases.length);
  assert.equal(structured.extraClarifications,0);
  assert.equal(structured.facts,simple.facts);
});
