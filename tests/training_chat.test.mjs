import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import test from 'node:test';
import {runInNewContext} from 'node:vm';

const window={};
for(const file of ['training-import.js','training-chat.js']){
  runInNewContext(await readFile(new URL('../frontend/'+file,import.meta.url),'utf8'),{window});
}
const {shouldSend,exportName,exportText}=window.ByTimeTrainingChat;
const {displayName,targetLabel,phaseLabel,rowDescription}=window.ByTimeTrainingImport;
const sample=JSON.parse(await readFile(new URL('training_chat_sample.json',import.meta.url),'utf8'));

test('组合输入、候选提交键、长按和换行不触发发送',()=>{
  const enter={key:'Enter'};
  assert.ok(shouldSend(enter,false));
  assert.equal(shouldSend(enter,true),false);
  for(const extra of [{shiftKey:true},{repeat:true},{isComposing:true},{keyCode:229},{key:'Tab'}]){
    assert.equal(shouldSend({...enter,...extra},false),false);
  }
});

test('文字、余组、导入与旧快照各读自己的版本，快照过期不能退回当前计划',()=>{
  const view={title:'力量/背部',date:'2030-06-15',text:sample.expected,remainingText:'仅余组',btText:'导入专用',
    versions:[{index:3,text:sample.plan}],messages:[{edition:3,wasDraft:true},{snapshot:'采纳前的旧版'},{edition:2}]};
  for(const key of ['copy','txt'])assert.equal(exportText(view,key),sample.expected);
  assert.equal(exportText(view,'remaining'),'仅余组');
  assert.equal(exportText(view,'bt'),'导入专用');
  assert.equal(exportText(view,'old-3'),'第 3 版（历史快照）\n'+sample.plan);
  assert.equal(exportText(view,'past-0'),'第 3 版（历史草稿快照）\n'+sample.plan);
  assert.equal(exportText(view,'past-1'),'第 2 条回复时的已保存快照\n采纳前的旧版');
  assert.equal(exportText(view,'past-2'),'');
  assert.equal(exportText(view,'old-4'),'');
  assert.equal(exportName(view),'2030-06-15-力量_背部.txt');
  assert.equal(exportName({...view,draft:true}),'2030-06-15-力量_背部-草稿.txt');
});

test('日历、专注、下次训练与导入沿用变式、强度上限和停顿要求',()=>{
  const w={name:'平板卧推',exerciseId:4,phase:'work',setRole:'backoff',weight:53,sets:3,reps:4,
    rest:125,technique:{variant:'pause',pause:[1,2],ceiling:true},targets:{effort:[6]}};
  assert.equal(displayName(w),'停顿卧推');
  assert.equal(displayName({...w,exerciseId:1}),'停顿深蹲');
  assert.equal(displayName({...w,exerciseId:44,technique:{variant:'hammer'}}),'悍马机大剪刀下拉');
  assert.match(phaseLabel(w),/正式.*回退/);
  assert.match(targetLabel(w),/强度不超过 6 级.*胸口停1–2 秒/);
  const text=rowDescription(w,'plan');
  assert.match(text,/3 组 × 4 次/);
  assert.match(text,/胸口停1–2 秒/);
  assert.match(text,/休息 125 秒/);
  assert.equal(w.name,'平板卧推');
});
