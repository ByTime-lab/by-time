import test from 'node:test';
import assert from 'node:assert/strict';
import {study,cases} from '../scripts/utterance_study.mjs';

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
