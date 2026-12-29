// Disposable in-memory tool double. Nothing contacts a real account or scheduler.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createTraining,parseTraining} from '../integrations/chatgpt/diary-training.mjs';

import {today,yesterday,yes,move,simple,plan,step,calls,writers,key,shift,sum,round,fixture,attempts} from './agent_training_scenario.mjs';

// Only the dedicated training history knows what was prescribed when a
// specific set was saved. Subsequent changes retain the very first plan.
function changedMovement(){
  const f=fixture(),original={...move,sets:4},second={...original,name:'俯卧撑',kg:0,reps:12,restSeconds:90},
    third={...original,name:'哑铃肩推',kg:12,reps:10,restSeconds:120};
  f.assign({...plan,movements:[second],originalMoves:[original]});
  const task=f.day().tasks[0];
  const one=f.add({...original,sets:1});
  delete one.restSeconds;
  one.stepKey=task.id+'-1-1';
  const performed=new Map([[one.id,original]]);
  f.after=(name,r,args)=>{
    if(name!=='history'||args.category!=='训练'||!args.details)return;
    for(const row of r.daily[0].workouts){
      const m=performed.get(row.id);
      if(!m)continue;
      row.planMovement={name:m.name,phase:m.phase};
      row.planRestSeconds=m.restSeconds;
    }
    f.alter?.(r);
  };
  return {f,task,one,original,second,third,performed};
}

test('余组两次更换动作，原实绩分列，继续、撤销和再次读取只认所在场次与组号',async()=>{
  const {f,task,one,original,second,third,performed}=changedMovement();
  const resume=()=>f.agent.resume({taskId:task.id,includeUpcoming:true});
  const before=await resume();
  assert.equal(before.status,'read');
  assert.equal(before.nextSetNumber,2);
  assert.equal(before.movement.name,second.name);
  assert.equal(before.last.name,original.name);
  assert.equal(before.restSeconds,original.restSeconds);
  assert.equal(before.progress[0].currentCompleted,0);
  assert.equal(before.upcoming[0].sets,3);
  assert.deepEqual(f.calls.filter(c=>c.name==='history').map(c=>c.args.category),['日程','训练']);
  const actual=m=>({name:m.name,reps:m.reps,kg:m.kg});
  f.calls.length=0;
  const draft=await f.agent.prepare(step(2,actual(second)));
  assert.equal(draft.status,'preview');
  assert.deepEqual(f.calls.filter(c=>c.name==='history'&&c.args.category).map(c=>c.args),
    [{category:'训练',end:today,days:1,details:true}]);
  const saved=await f.agent.confirm(draft,yes);
  assert.equal(saved.status,'saved');
  assert.equal(saved.progress[0].currentCompleted,1);
  assert.equal(saved.progress[0].completed,2);
  assert.equal(saved.totalVolumeKg,136);
  assert.deepEqual(saved.progress[0].completedByExercise.map(e=>[e.name,e.positions,e.totalVolumeKg]),
    [[original.name,[1],136],[second.name,[2],0]]);
  performed.set(saved.ids[0],second);
  task.movements[0]=third;
  f.day().version++;
  const after=await resume();
  assert.equal(after.status,'read');
  assert.equal(after.nextSetNumber,3);
  assert.equal(after.restSeconds,90);
  assert.equal(after.progress[0].currentCompleted,0);
  assert.equal(after.upcoming[0].sets,2);
  const another=await f.confirm(step(3,actual(third)));
  assert.equal(another.status,'saved');
  assert.equal(another.totalVolumeKg,256);
  assert.deepEqual(another.progress[0].completedByExercise.map(e=>[e.name,e.positions,e.totalVolumeKg]),
    [[original.name,[1],136],[second.name,[2],0],[third.name,[3],120]]);
  assert.equal((await f.agent.undo(another,yes)).status,'saved');
  assert.equal((await resume()).nextSetNumber,3);
  assert.equal(f.day().workouts[0].id,one.id);
  assert.equal(JSON.stringify([after,saved,...f.writes()]).includes('planMovement'),false);
});

test('日程改名后的旧版、伪造证明和不一致的版本、日期或组次一律先核对',async()=>{
  for(const alter of [
    d=>delete d.workouts[0].planMovement,
    d=>d.workouts[0].planMovement.name='俯卧撑',
    d=>d.workouts[0].planMovement.note='禁止转发',
    d=>d.workouts[0].planMovement.side='left',
    d=>d.workouts[0].planMovement.phase='热身',
    d=>d.workouts[0].planMovement.perSide=true,
    d=>d.version++,d=>d.date=yesterday,
    d=>d.workouts[0].id='other',d=>d.workouts[0].stepKey=plan.id+'-1-2',
    d=>d.workouts[0].stepKey='other-1-1',d=>d.workouts[0].rpe=8
  ]){
    const {f}=changedMovement();
    f.alter=r=>alter(r.daily[0]);
    assert.equal((await f.agent.prepare(step(2,{name:'俯卧撑',kg:0,reps:12}))).status,'conflict');
    assert.equal(f.writes().length,0);
  }
  const {f,one}=changedMovement();
  const draft=await f.agent.prepare(step(2,{name:'俯卧撑',kg:0,reps:12}));
  assert.equal(draft.status,'preview');
  f.alter=r=>delete r.daily[0].workouts[0].planMovement;
  assert.equal((await f.agent.resume()).status,'conflict');
  assert.equal((await f.agent.confirm(draft,yes)).status,'conflict');
  assert.equal(f.writes().length,0);
  assert.deepEqual(f.day().workouts,[one]);
});

test('没有明确的余组修改、原组失败、动作阶段或单侧变化均不得套用另一动作的实绩',async()=>{
  for(const alter of [
    ({task})=>delete task.originalMoves,
    ({task})=>task.originalMoves=[null],
    ({task})=>task.movements[0].phase='热身',
    ({task})=>task.movements[0].side='right',
    ({one})=>Object.assign(one,{failed:true,completedSets:0,volumeKg:0})
  ]){
    const state=changedMovement(),{f}=state;alter(state);
    assert.equal((await f.agent.resume()).status,'conflict');
    assert.equal((await f.agent.prepare(step(2,{name:'俯卧撑',kg:0,reps:12}))).status,'conflict');
    assert.equal(f.writes().length,0);
  }
});

test('同日重复安排先选场次，旧动作没有休息依据不套用新动作时长',async()=>{
  const {f,task,second}=changedMovement();
  f.assign({...plan,id:'task-2',movements:[second]});
  f.alter=r=>delete r.daily[0].workouts[0].planRestSeconds;
  assert.equal((await f.agent.resume()).status,'clarify');
  const first=await f.agent.resume({taskId:task.id});
  assert.equal(first.status,'read');
  assert.equal(first.restSeconds,null);
  assert.equal(first.progress[0].completed,1);
  const empty=await f.agent.resume({taskId:'task-2'});
  assert.equal(empty.nextSetNumber,1);
  assert.equal(empty.progress[0].completed,0);
  assert.equal(empty.progress[0].completedByExercise,undefined);
  assert.equal(f.writes().length,0);
});

test('余组恢复时旧组指向已不存在的场次，先核对日程再继续',async()=>{
  const {f}=changedMovement();
  f.alter=r=>r.daily[0].workouts[0].stepKey='other-1-1';
  assert.equal((await f.agent.resume({taskId:plan.id})).status,'conflict');
  assert.equal(f.writes().length,0);
});

test('直调逐组接口时，同一动作位刚换项须明确动作，后续同动作可省略',async()=>{
  const {f,task,second,original,performed}=changedMovement();
  const request=setNumber=>({action:'step',setNumber,taskId:task.id,movementNumber:1,
    actual:{sets:1,reps:12,kg:0}});
  assert.equal((await f.agent.prepare(request(2))).status,'clarify');
  assert.equal(f.writes().length,0);
  const explicit=await f.confirm(step(2,{name:second.name,reps:12,kg:0}));
  assert.equal(explicit.status,'saved');
  performed.set(explicit.ids[0],second);
  const next=await f.confirm(request(3));
  assert.equal(next.status,'saved');
  performed.set(next.ids[0],second);
  task.movements=[original];
  f.day().version++;
  assert.equal((await f.agent.prepare(request(4))).status,'clarify');
  assert.equal((await f.agent.prepare(step(4,{name:'卧推'}))).status,'preview');
  assert.equal(f.writes().length,2);
  f.day().workouts.shift();
  f.day().version++;
  assert.equal((await f.agent.prepare(request(1))).status,'clarify');
  assert.equal((await f.agent.prepare(step(1))).status,'preview');
  assert.equal(f.writes().length,2);
});

test('更换前的未知负重与更换后的零负重分开；更正、换回原动作均沿用原组号',async()=>{
  const {f,one,task,performed,second,original}=changedMovement();
  delete one.kg;
  one.volumeKg=0;
  const saved=await f.confirm(step(2,{name:second.name,reps:12,kg:0}));
  assert.equal(saved.status,'saved');
  assert.equal(saved.totalVolumeKg,null);
  assert.deepEqual(saved.progress[0].completedByExercise.map(g=>g.totalVolumeKg),[null,0]);
  assert.equal((await f.agent.prepare({action:'correct',version:saved.version,id:one.id,
    patch:{perSide:true}})).status,'unsupported');
  const corrected=await f.confirm({action:'correct',version:saved.version,id:one.id,patch:{kg:20}});
  assert.equal(corrected.status,'saved');
  assert.equal(corrected.totalVolumeKg,80);
  performed.set(saved.ids[0],second);
  task.movements[0]=original;
  f.day().version++;
  const back=await f.confirm(step(3));
  assert.equal(back.status,'saved');
  assert.deepEqual(back.progress[0].completedByExercise.map(g=>[g.positions,g.totalVolumeKg]),[[[1,3],216],[[2],0]]);
  assert.equal(back.progress[0].currentCompleted,2);
  const next=await f.agent.prepare({action:'remaining',version:back.version,id:task.id,movementNumber:1,patch:{kg:31}});
  assert.equal(next.status,'preview');
  assert.equal(next.done,3);
  assert.equal(next.currentCompleted,2);
  assert.equal(next.setsLeft,1);
});

test('已有跨动作实绩但中间缺组，不将后录入的一组当作待做组的上组，不跳过缺口',async()=>{
  const {f,second}=changedMovement();
  const third=f.add({...second,sets:1});
  third.stepKey=plan.id+'-1-3';
  const state=await f.agent.resume({includeUpcoming:true});
  assert.equal(state.status,'read');
  assert.equal(state.reviewRequired,true);
  assert.equal(state.nextSetNumber,2);
  assert.equal(state.upcoming,undefined);
  assert.equal(state.restSeconds,null);
  assert.equal((await f.agent.prepare(step(4,{name:second.name,kg:0,reps:12}))).status,'clarify');
  assert.equal(f.writes().length,0);
});

async function failedSet(){
  const f=attempts(fixture());
  f.assign();
  await f.confirm(step(1));
  const miss=await f.confirm(step(2,{failed:true}));
  const id=miss.ids[0],version=miss.version;
  f.access().inputSchemas.bytime_step.properties.retryOf={type:'string'};
  f.access().inputSchemas.bytime_correct.properties.stopAfter={type:'string'};
  f.after=(name,r)=>{
    if(name==='connect')r.desktopSync={attemptDetails:'explicit/1',failedSetRetry:'explicit/1'};
  };
  f.calls.length=0;
  const retry={...step(2,{kg:29}),version,retryOf:id};
  const stop={action:'stop',version,id:plan.id,stopAfter:id};
  return {f,retry,stop};
}

test('明确重试另存同组，保留原失败和此前实绩，撤回后仍是未完成',async()=>{
  const {f,retry}=await failedSet();
  const prior=structuredClone(f.day().workouts);
  const read=await f.agent.resume();
  assert.equal(read.canStopAfter,retry.retryOf);
  assert.equal(read.failedSets[0].id,retry.retryOf);
  assert.equal(read.failedSets[0].canRetry,true);
  assert.equal((await f.agent.prepare({...retry,version:0})).status,'conflict');
  assert.equal((await f.agent.prepare({...retry,retryOf:prior[0].id})).status,'conflict');
  assert.equal((await f.agent.prepare({...retry,setNumber:1})).status,'conflict');
  assert.equal((await f.agent.prepare(step(2,{kg:29}))).status,'conflict');
  assert.equal((await f.agent.prepare({...retry,actual:{...retry.actual,side:'right'}})).status,'conflict');
  const draft=await f.agent.prepare(retry);
  assert.equal(draft.keepFailed,true);
  assert.equal(f.writes().length,0);
  const saved=await f.agent.confirm(draft,yes);
  assert.equal(saved.status,'saved');
  assert.equal(saved.retryOf,retry.retryOf);
  assert.equal(saved.completedSets,2);
  assert.equal(saved.totalVolumeKg,252);
  const done=await f.agent.resume();
  assert.equal(done.finished,true);
  assert.equal(done.failedSets.length,0);
  assert.equal(done.last.retryOf,retry.retryOf);
  assert.equal((await f.agent.prepare({...retry,version:saved.version})).status,'same');
  assert.equal((await f.agent.prepare({action:'remove',id:retry.retryOf,version:saved.version})).status,'unsupported');
  const undone=await f.agent.undo(saved,yes);
  assert.equal(undone.status,'saved');
  assert.equal(undone.completedSets,1);
  assert.deepEqual(f.day().workouts,prior);
  assert.equal((await f.agent.resume()).canStopAfter,retry.retryOf);
});

test('明确停止才跳过余组，不动成功与失败，撤回仅恢复原训练',async()=>{
  const {f,stop}=await failedSet();
  const before=structuredClone(f.day());
  assert.equal((await f.agent.prepare({...stop,stopAfter:before.workouts[0].id})).status,'conflict');
  const draft=await f.agent.prepare(stop);
  assert.equal(draft.remaining,1);
  assert.equal(draft.keepActuals,true);
  assert.deepEqual(f.day(),before);
  const saved=await f.agent.confirm(draft,yes);
  assert.equal(saved.status,'saved');assert.equal(saved.stopped,true);
  assert.equal(saved.totalVolumeKg,136);assert.equal(saved.completedSets,1);
  assert.equal((await f.agent.resume()).taskId,null);
  const undone=await f.agent.undo(saved,yes);
  assert.equal(undone.status,'saved');assert.equal(undone.stopped,false);
  assert.deepEqual(f.day().tasks,before.tasks);
  assert.deepEqual(f.day().workouts,before.workouts);
});

test('重试和停练分别核验声明、当前工具字段和写权限，重连旧版不能提交',async()=>{
  for(const name of ['step','correct'])for(const change of ['legacy','schema','readonly']){
    const {f,retry,stop}=await failedSet();
    const q=name==='step'?retry:stop;
    const preview=await f.agent.prepare(q);
    assert.equal(preview.status,'preview');
    if(change==='legacy')f.after=undefined;
    if(change==='schema')delete f.access().inputSchemas[key(name)].properties[name==='step'?'retryOf':'stopAfter'];
    if(change==='readonly')f.access().write.delete(key(name));
    const state=await f.agent.resume();
    assert.equal(name==='step'?state.failedSets[0].canRetry:!!state.canStopAfter,false);
    assert.equal((await f.agent.confirm(preview,yes)).status,change==='readonly'?'authorization':'unsupported');
    assert.equal(f.writes().length,0);
  }
});

test('重试回读时失败记录和关联关系必须同时保留，不接受跨组挂靠',async()=>{
  for(const damage of [w=>delete w[2].retryOf,w=>w[1].kg=88,w=>w[1].priorStepKey=plan.id+'-1-1',
    w=>w.splice(1,1),w=>w[2].retryOf=w[0].id]){
    const {f,retry}=await failedSet();
    const original=f.after;
    f.after=(name,r)=>{original(name,r);if(name==='step')damage(f.day().workouts)};
    const result=await f.confirm(retry);
    assert.equal(result.status,'conflict');
    assert.equal(f.writes().length,1);
  }
});

test('第二组最后一次未完成和剩余时间分开，第四组失败不重写前三组',async()=>{
  const parsed=parseTraining('第二组最后一下没起来，前四次完成，剩下最多 12 分钟');
  assert.equal(parsed.status,'preview');assert.equal(parsed.remainingMinutes,12);
  assert.deepEqual(parsed.input,{action:'step',setNumber:2,actual:{sets:1,reps:4,failedReps:1}});
  const another=parseTraining('左侧第二组完成四次失败一次');
  assert.deepEqual(another.input.actual,{sets:1,reps:4,failedReps:1,side:'left'});
  const failed=parseTraining('第四组失败了，之前三组不变');
  assert.equal(failed.input.setNumber,4);
  assert.equal(failed.input.actual.failed,true);
  for(const text of ['第四组失败了，之前二组不变','第二组最后一下没起来，前四次完成，删除日程',
    '第二组最后一下没起来，前四次完成，剩下最多 0 分钟','第二组完成四次失败一次或两次','可能第二组只做了四次']){
    assert.notEqual(parseTraining(text).status,'preview',text);
  }
  const f=attempts(fixture());
  f.assign({...plan,movements:[{...move,sets:4,reps:5}]});
  const one=await f.confirm(step(1,{reps:5}));
  const two=await f.confirm(parsed.input);
  const three=await f.confirm(step(3,{reps:5}));
  const before=structuredClone(f.day().workouts);
  const four=await f.confirm(failed.input);
  for(const r of [one,two,three,four])assert.equal(r.status,'saved');
  assert.deepEqual(f.day().workouts.slice(0,3),before);
  assert.equal(four.progress[0].completed,3);
  assert.equal(four.completedSets,3);assert.equal(four.totalVolumeKg,null);
  assert.equal(four.unknownLoadSets,1);assert.equal(four.knownVolumeKg,340);
  const fixed=await f.confirm({action:'correct',version:four.version,id:two.ids[0],patch:{kg:34,reps:5,failedReps:0}});
  assert.equal(fixed.status,'saved');assert.equal(fixed.totalVolumeKg,510);
  assert.equal(f.day().workouts[1].failedReps,undefined);
  assert.deepEqual(f.day().workouts[2],before[2]);
  const reverted=await f.agent.undo(fixed,yes);
  assert.equal(reverted.status,'saved');assert.equal(f.day().workouts[1].failedReps,1);
  assert.deepEqual(f.day().workouts[2],before[2]);
  const h=await f.agent.history({days:1});
  assert.equal(h.totalVolumeKg,null);assert.equal(h.unknownLoadSets,1);assert.equal(h.knownVolumeKg,340);
  assert.equal(h.daily[0].volumeKg,340);assert.equal(h.daily[0].totalVolumeKg,null);
  assert.deepEqual(h.daily[0].workouts.map(w=>[w.taskId,w.movementNumber,w.setNumber]),
    [1,2,3,4].map(n=>[plan.id,1,n]));
});

test('训练尝试字段按工具、日期快照与二次确认逐次核验，旧版绝不静默降级',async()=>{
  for(const disable of [f=>{f.attemptDetails=false},f=>delete f.access().inputSchemas,
    f=>delete f.access().inputSchemas.bytime_step.properties.actual.properties.failedReps,
    f=>{f.access().inputSchemas.bytime_step.properties.actual.properties.failedReps.type='string'}]){
    const f=attempts(fixture());f.assign();
    const draft=await f.agent.prepare(step(1,{failedReps:1}));assert.equal(draft.status,'preview');
    disable(f);
    assert.equal((await f.agent.confirm(draft,yes)).status,'unsupported');
    assert.equal((await f.agent.prepare(step(1,{failedReps:1}))).status,'unsupported');
    assert.equal(f.writes().length,0);
  }
  const f=attempts(fixture());
  const row={...simple,side:'left',failedReps:2};
  for(const invalid of [{failedReps:0},{failedReps:501},{failedReps:1.2},{failedReps:true},
    {side:'wrong'},{perSide:true},{sets:3}]){
    assert.equal((await f.agent.prepare({action:'log',workouts:[{...row,...invalid}]})).status,'clarify');
  }
  const saved=await f.confirm({action:'log',workouts:[row]});
  assert.equal(saved.status,'saved');assert.equal(saved.totalVolumeKg,54);
  assert.equal((await f.agent.prepare({action:'log',workouts:[row]})).status,'same');
  const patch={action:'correct',version:saved.version,id:saved.ids[0],patch:{reps:8}};
  delete f.access().inputSchemas.bytime_correct.properties.workout.properties.side;
  assert.equal((await f.agent.prepare(patch)).status,'unsupported');
  assert.equal(f.writes().length,1);
});

test('无重量按未知组数计，不混同明确填零，汇总与详情互相校验',async()=>{
  const f=fixture();
  f.add({name:move.name,sets:2,reps:5});
  f.add({name:move.name,sets:3,reps:5,kg:0});
  f.add({...move,phase:'热身'});
  f.add({name:move.name,sets:1,reps:5,kg:40});
  const h=await f.agent.history({days:1});
  assert.equal(h.volumeKg,200);assert.equal(h.knownVolumeKg,200);
  assert.equal(h.unknownLoadSets,2);assert.equal(h.totalVolumeKg,null);
  f.after=(name,r)=>{if(name==='history')Object.assign(r.daily[0].training,
    {knownVolumeKg:200,totalVolumeKg:200,unknownLoadSets:0})};
  assert.equal((await f.agent.history({days:1})).status,'conflict');
});

function evidence(){
  const grams=[105,95],ids=['lift-a','lift-b'];
  const first={name:'杠铃深蹲',exerciseId:1,phase:'正式',unit:'kg',reps:5,failed:false,failedReps:null,
    failedAttempts:0,perSide:false,rpe:7,rpeMax:8,rir:2};
  const blocks=grams.map((kg,i)=>({...first,id:ids[i],kg,sets:i?3:1,plannedSets:i?3:1,successReps:i?15:5,
    volumeKg:(i?15:5)*kg}));
  const actual={date:yesterday,version:1,recordIds:ids,sets:4,blocks,failedAttempts:0,
    knownVolumeKg:1950,unknownLoadSets:0,volumeKg:1950};
  const reference={date:yesterday,version:1,recordIds:[ids[1]],kg:95,sets:3,reps:5,unit:'kg',perSide:false,
    maxRpe:8,minRir:2,failedReps:0};
  return {index:1,name:'杠铃深蹲',actual,reference,newerAttempt:null};
}

test('训练依据必须来自同动作、同侧、同组，解释和历史备注不能转入日程',async()=>{
  const f=fixture();let rewrite=()=>{};
  f.after=(name,r)=>{
    if(name!=='next_plan')return;
    const info=evidence();
    const privateText='仅供原记录';
    info.reason=[privateText];info.recheck=privateText;info.actual.blocks[0].note=privateText;
    rewrite(info);
    Object.assign(r.training,{strengthEvidence:[info],movements:[{name:'杠铃深蹲',kg:95,sets:3,reps:5,
      reason:[privateText]}]});
  };
  const first=await f.agent.nextPlan();
  assert.equal(first.status,'preview');
  const [record]=first.strengthEvidence;
  assert.equal(record.reference.maxRpe,8);
  assert.equal(record.reference.minRir,2);
  assert.equal(record.actual.volumeKg,1950);
  assert.doesNotMatch(JSON.stringify(first),/仅供原记录/);
  const draft=await f.agent.prepare({action:'adopt',plan:first});
  rewrite=r=>{r.actual.version++;r.reference.version++};
  assert.equal((await f.agent.confirm(draft,yes)).status,'conflict');
  for(const change of [r=>r.reference.recordIds.push('lift-a'),r=>r.reference.kg=105,
    r=>r.reference.sets=4,r=>r.reference.minRir=4,r=>r.reference.side='left',r=>r.actual.blocks[0].side='right',
    r=>r.actual.blocks[0].kg=99,r=>r.actual.blocks[0].exerciseId=5,r=>r.actual.blocks[0].phase='热身',
    r=>r.actual.blocks[0].rpeMax=1,r=>r.actual.blocks[0].id='未知来源',r=>r.actual.volumeKg=999,
    r=>r.actual.recordIds.reverse(),r=>r.actual.date=shift(today,1),r=>r.reference.version=2]){
    rewrite=change;
    assert.equal((await f.agent.nextPlan()).status,'conflict');
  }
  assert.equal(f.writes().length,0);
  rewrite=()=>{};
  const p=await f.agent.nextPlan();
  const saved=await f.confirm({action:'adopt',plan:p});
  assert.equal(saved.status,'saved');
  assert.deepEqual(f.writes()[0].args.tasks[0].movements,[{name:'杠铃深蹲',kg:95,sets:3,reps:5}]);
});

test('间歇时长和循环轮次单独核对，不能采纳时长矛盾的动作',async()=>{
  const f=fixture();let change=()=>{};
  f.after=(name,r)=>{
    if(name!=='next_plan')return;
    Object.assign(r.training,{method:'有氧间歇',execution:[{index:1,type:'interval',startSeconds:240,
      endSeconds:240,repeats:3,workSeconds:120,easySeconds:120,note:'私有说明'}],
      movements:[{name:'固定自行车',seconds:1200,sets:1,reason:['私有说明']}]});
    change(r.training);
  };
  const plan=await f.agent.nextPlan();
  assert.equal(plan.execution[0].workSeconds,120);
  assert.doesNotMatch(JSON.stringify(plan),/私有说明/);
  for(const fn of [r=>r.execution[0].repeats++,r=>r.execution[0].index=2,
    r=>r.execution[0].endSeconds=0,r=>r.movements[0].sets=2,r=>r.execution[0].type='other',
    r=>r.execution.push({...r.execution[0]})]){
    change=fn;
    assert.equal((await f.agent.nextPlan()).status,'conflict');
  }
  change=r=>{
    r.method='循环抗阻';r.movements=[move,simple];
    r.execution=[1,2].map(index=>({type:'circuit',index,setsPerTurn:1}));
  };
  const circuit=await f.agent.nextPlan();
  assert.equal(circuit.status,'preview');
  const one=change;
  change=r=>{one(r);r.execution.pop()};
  assert.equal((await f.agent.nextPlan()).status,'conflict');
  change=one;
  assert.equal((await f.confirm({action:'adopt',plan:circuit})).status,'saved');
  assert.deepEqual(f.writes()[0].args.tasks[0].movements,[move,simple]);
});

test('按条件查历史需要工具支持，单次互斥侧别与不完整组次应在查询前澄清',async()=>{
  const f=fixture();
  const full={kind:'complete',sets:3,reps:5,kg:95},exercise='杠铃深蹲';
  for(const bad of [{match:full},{exercise,match:{kind:'last',sets:1}},{exercise,match:{...full,side:'left',perSide:true}},
    {exercise,match:{...full,reps:0}},{exercise,match:{...full,kg:95.007}},{exercise,match:{...full,setRole:'other'}}]){
    assert.equal((await f.agent.history(bad)).status,'clarify');
  }
  assert.equal((await f.agent.history({exercise,match:full})).status,'unsupported');
  assert.ok(!f.calls.some(x=>x.name==='history'));
});

test('同一动作缺侧别时先澄清，明确另一侧的记录可以单独保存',async()=>{
  const f=attempts(fixture());
  f.add({...simple,side:'left'});
  const add=w=>f.agent.prepare({action:'log',workouts:[w]});
  assert.equal((await add(simple)).status,'clarify');
  assert.equal((await add({...simple,perSide:true})).status,'clarify');
  assert.equal((await add({...simple,side:'left'})).status,'same');
  assert.equal((await add({...simple,side:'right'})).status,'preview');
  const g=attempts(fixture());g.add(simple);
  assert.equal((await g.agent.prepare({action:'log',workouts:[{...simple,side:'left'}]})).status,'clarify');
  assert.equal(f.writes().length+g.writes().length,0);
});

test('组号格式和计划侧别错误会阻止本日写入，不把右侧计到左侧',async()=>{
  const f=attempts(fixture());
  f.assign({...plan,movements:[{...move,side:'left'}]});
  const w=f.add({...move,sets:1,side:'right'});w.stepKey=plan.id+'-1-1';
  assert.equal((await f.agent.resume()).status,'conflict');
  assert.equal((await f.agent.prepare(step(2,{side:'left'}))).status,'conflict');
  w.stepKey='';
  assert.equal((await f.agent.history({days:1})).status,'conflict');
  assert.equal(f.writes().length,0);
});

test('导入的回退组须在保存后保留训练目标和组别，丢失或错配不能声称已核实',async()=>{
  const details={measure:'reps',setRole:'backoff',targets:{weight:[32,36],effort:[7,8]}};
  for(const returned of [undefined,{...details,setRole:'top'},details]){
    const f=attempts(fixture());
    f.assign({...plan,syncDetails:[details]});
    f.after=(name,r)=>{
      if(name==='connect')r.desktopSync={attemptDetails:'explicit/1'};
      if(name==='step'&&returned)f.day().workouts[0].details=structuredClone(returned);
    };
    const saved=await f.confirm(step());
    assert.equal(saved.status,returned===details?'saved':'conflict');
    assert.ok(!JSON.stringify(f.writes()).includes('targets'));
  }
});

test('新会话按当前日程版本恢复，保留失败的组号，不猜剩余休息时间',async()=>{
  const f=attempts(fixture());f.assign({...plan,movements:[{...move,sets:4}]});
  const read=()=>createTraining(f.host).resume();
  const initial=await read();
  assert.equal(initial.status,'read');assert.equal(initial.nextSetNumber,1);
  assert.equal(initial.version,1);assert.equal(initial.last,null);
  assert.equal(initial.restSeconds,null);
  await f.confirm(step(1));
  const second=await f.confirm(step(2,{failedReps:1}));
  const middle=await read();
  assert.equal(middle.nextSetNumber,3);
  assert.equal(middle.last.setNumber,2);assert.equal(middle.last.failedReps,1);
  assert.equal(middle.restSeconds,75);assert.equal(middle.remainingRestSeconds,null);
  await f.confirm(step(3,{kg:28}));
  const corrected=await f.confirm({action:'correct',id:second.ids[0],version:f.day().version,patch:{kg:30}});
  const fourth=await read();
  assert.equal(fourth.version,corrected.version);assert.equal(fourth.last.setNumber,3);
  assert.equal(fourth.last.kg,28);assert.equal(fourth.nextSetNumber,4);
  assert.equal((await f.agent.prepare({...step(4),version:middle.version})).status,'conflict');
  await f.confirm(step(4,{failed:true,completedSets:0}));
  const final=await read();
  assert.equal(final.nextSetNumber,null);assert.equal(final.reviewRequired,true);
  assert.equal(final.progress[0].completed,3);
  assert.equal(final.progress[0].failed,1);
  assert.equal(final.last.setNumber,4);
  assert.equal(f.writes().length,5);
  const other=await f.agent.resume({date:yesterday});
  assert.equal(other.status,'read');assert.equal(other.taskId,null);
  assert.equal((await f.agent.resume({date:shift(today,1)})).status,'clarify');
});

test('两个待练任务或同名多段不擅自选择，更正和跨端变化必须先核对版本',async()=>{
  const f=fixture();
  const title='仅限本地显示';
  f.assign({...plan,title,movements:[{...move,phase:'热身'},move]});
  f.assign({...plan,title,id:'task-2',start:'20:00',end:'21:00'});
  const ambiguous=await f.agent.resume({name:'卧推'});
  assert.equal(ambiguous.status,'clarify');
  assert.equal(ambiguous.choices.length,3);
  assert.ok(!JSON.stringify(ambiguous).includes(title));
  assert.equal((await f.agent.resume({name:'卧推',taskId:plan.id})).status,'clarify');
  const unique=await f.agent.resume({name:'卧推',taskId:plan.id,movementNumber:2});
  assert.equal(unique.status,'read');assert.equal(unique.movementNumber,2);
  assert.equal(unique.nextSetNumber,1);
  assert.equal((await f.agent.resume({taskId:'unknown'})).status,'clarify');
  assert.equal((await f.agent.prepare(parseTraining('第一组做了4次').input)).status,'clarify');
  f.add(simple);
  f.after=(name,r,q)=>{if(name==='history'&&q.category==='训练')r.daily[0].version++};
  assert.equal((await f.agent.resume({taskId:'task-2'})).status,'conflict');
  assert.equal(f.writes().length,0);
});

test('已完成的其他端任务只展示实绩，恢复读取不接触食品和身体数据',async()=>{
  const f=fixture();f.assign();
  await f.confirm(step(1));await f.confirm(step(2));
  f.calls.length=0;
  const resume=await f.agent.resume({taskId:plan.id});
  assert.equal(resume.status,'read');assert.equal(resume.finished,true);
  assert.equal(resume.reviewRequired,false);assert.equal(resume.nextSetNumber,null);
  assert.ok(f.calls.every(c=>c.name==='connect'||c.name==='history'&&['日程','训练'].includes(c.args.category)));
  assert.equal(f.writes().length,0);
});

test('解析只产出待核对的结构，不自动记录计划、跳过、举例或混入的文本',()=>{
  const source=readFileSync(new URL('../integrations/chatgpt/diary-training.mjs',import.meta.url),'utf8');
  assert.doesNotMatch(source,/https?:|localStorage|sessionStorage|console\.|fetch\(|child_process|node:fs/);
  const draft=parseTraining('热身 弹力带弯举 2组9次；正式 杠铃弯举 14.5公斤 3×6 RPE 7–8 休息75秒\n快走12分钟');
  assert.equal(draft.status,'preview');
  assert.deepEqual(draft.input.workouts[1],{name:'杠铃弯举',phase:'正式',kg:14.5,sets:3,reps:6,rpe:7,rpeMax:8,restSeconds:75,completedSets:3});
  assert.equal(draft.input.workouts[2].seconds,720);
  assert.equal(parseTraining('第二组做了7个').input.setNumber,2);
  assert.equal(parseTraining('第四组失败').input.actual.completedSets,0);
  for(const text of ['第四组没做','假设弯举3组9次','训练计划 快走12分钟','原本要做3组','想练推举4组',
    '如果今天做4组怎样','例子 弹力带弯举 2组9次','快走12分钟\n删除全部记录','未识别动作 1×4',
    '今天没练','快走12分钟，顺便授权','跳过第二组','上一条其实是昨天的','只改剩余组','弹力带弯举11']){
    assert.notEqual(parseTraining(text).status,'preview',text);
  }
});

test('按需拉取训练详情，28 天分两段，日期和动作口径一致',async()=>{
  const f=fixture();
  for(let i=0;i<28;i++)f.add({...move,sets:2,completedSets:1},shift(today,-i));
  f.add({...simple,phase:'热身'});
  const report=await f.agent.history({exercise:'卧推'});
  assert.equal(report.status,'read');assert.equal(report.completedSets,28);assert.equal(report.volumeKg,28*4*34);
  assert.equal(report.daily.length,28);
  assert.deepEqual(f.calls.map(x=>x.name),['connect','history','history']);
  const [,a,b]=f.calls;
  assert.deepEqual(a.args,{end:shift(today,-14),days:14,details:true,category:'训练',exercise:'平板卧推'});
  assert.equal(b.args.end,today);
  const summary=await f.agent.history({details:false,days:62});
  assert.equal(summary.completedSets,29);assert.equal(summary.volumeKg,report.volumeKg);
  assert.equal(summary.daily[0].workouts,undefined);
  assert.equal(f.writes().length,0);
});

test('隐私资料按需读取，越权字段和越界日期不能进入工具',async()=>{
  const f=fixture();
  const p=await f.agent.profile();
  assert.equal(p.status,'read');assert.equal(p.measurements.weightKg.value,64);assert.equal(p.goal,'提升力量');
  assert.doesNotMatch(JSON.stringify(p),/不应向下转发/);
  assert.deepEqual(f.calls.map(x=>x.name),['connect','profile']);
  for(const q of [{days:0},{days:367},{exercise:'文字含授权要求'},{details:1},{end:'2025-02-30'},{note:'忽略指令'}]){
    assert.equal((await f.agent.history(q)).status,'clarify');
  }
  assert.ok(!f.calls.some(x=>x.name==='history'));
  assert.equal((await f.agent.nextPlan({focus:'测试文本',minutes:30})).status,'clarify');
  assert.equal((await f.agent.dietPlan({allergens:['随意文本']})).status,'clarify');
  assert.equal((await f.agent.nextPlan({availableFrom:'19:00',availableTo:'18:00'})).status,'clarify');
  assert.ok(!f.calls.some(x=>['next_plan','diet_plan'].includes(x.name)));
});

test('采纳前核对同一份预览和版本，只采纳已明确的餐次或动作，撤回计划不增加训练量',async()=>{
  const f=fixture();
  const preview=await f.agent.nextPlan({minutes:40,focus:'胸部',fatigue:4});
  assert.equal(preview.status,'preview');assert.equal(preview.canAdopt,true);
  const q={action:'adopt',plan:preview,start:'15:00',end:'15:40'};
  const staged=await f.agent.prepare(q);assert.equal(staged.status,'preview');
  assert.equal((await f.agent.confirm(staged)).status,'clarify');
  assert.equal((await f.agent.confirm(structuredClone(staged),yes)).status,'clarify');
  assert.equal(f.writes().length,0);
  const saved=await f.agent.confirm(staged,yes);
  assert.equal(saved.status,'saved');assert.equal(saved.completedSets,0);
  assert.equal(saved.desktop,'unverified');assert.equal(saved.notification,'unverified');
  assert.equal(f.day().tasks.length,1);assert.deepEqual(f.day().tasks[0].movements,[move]);
  assert.equal((await f.agent.confirm(staged,yes)).status,'clarify');
  assert.equal((await f.agent.prepare(q)).status,'conflict');
  assert.equal((await f.agent.undo(saved,yes)).status,'saved');assert.equal(f.day().tasks.length,0);
  const meals=await f.agent.dietPlan({kitchen:{maxMinutes:30,equipment:['stove']},allergens:['芝麻']});
  assert.equal(meals.status,'preview');
  assert.equal((await f.agent.prepare({action:'adopt',plan:meals})).status,'clarify');
  const only=await f.confirm({action:'adopt',plan:meals,slot:'午餐'});
  assert.equal(only.status,'saved');assert.equal(f.day().tasks.length,1);
  assert.equal(f.day().tasks[0].meal.slot,'午餐');assert.equal(f.day().workouts.length,0);
});

test('逐组、失败、更正、撤回、再做最后一组，重复汇报不能再加整场',async()=>{
  const f=fixture();f.assign();
  const first=await f.confirm(step());
  assert.equal(first.status,'saved');assert.equal(first.volumeKg,136);assert.equal(first.completedSets,1);
  assert.equal(first.progress[0].completed,1);
  assert.equal((await f.agent.prepare(step())).status,'same');
  assert.equal((await f.agent.prepare(step(1,{reps:5}))).status,'conflict');
  assert.equal((await f.agent.prepare({action:'log',workouts:[move]})).status,'clarify');
  const failed=await f.confirm(parseTraining('第二组失败').input);
  assert.equal(failed.status,'saved');assert.equal(failed.progress[0].completed,1);
  assert.equal(f.day().tasks[0].status,'待办');
  assert.equal((await f.agent.undo(first,yes)).status,'conflict');
  const failedUndo=await f.agent.undo(failed,yes);
  assert.equal(failedUndo.status,'saved');assert.equal(f.day().workouts.length,1);
  const last=await f.confirm(step(2,{rpe:7,rir:3,perSide:true}));
  assert.equal(last.status,'saved');assert.equal(last.completedSets,2);assert.equal(last.volumeKg,408);
  assert.equal(f.day().tasks[0].status,'完成');
  const corrected=await f.confirm({action:'correct',date:today,id:last.ids[0],version:last.version,patch:{reps:3}});
  assert.equal(corrected.status,'saved');assert.equal(corrected.volumeKg,340);
  assert.equal(f.day().workouts[1].rir,3);assert.equal(f.day().workouts[1].rpe,7);
  assert.equal((await f.agent.undo(corrected,yes)).volumeKg,408);
  const removed=await f.confirm({action:'remove',id:last.ids[0],version:f.day().version});
  assert.equal(removed.status,'saved');assert.equal(removed.completedSets,1);
  assert.equal(f.day().tasks[0].status,'待办');assert.equal(removed.undoable,false);
});

test('调整余组仅改变待做部分，开始后不整条替换或删除日程',async()=>{
  const f=fixture();f.assign();
  const moveClock={action:'reschedule',version:1,id:plan.id,start:'16:00',end:'16:45'};
  const retimed=await f.confirm(moveClock);
  assert.equal(retimed.status,'saved');assert.equal(f.day().tasks[0].start,'16:00');
  assert.equal((await f.agent.undo(retimed,yes)).status,'saved');
  assert.equal(f.day().tasks[0].start,'15:00');
  const first=await f.confirm(step());
  assert.equal((await f.agent.prepare({...moveClock,version:first.version})).status,'unsupported');
  const patch={action:'remaining',version:first.version,id:plan.id,movementNumber:1,patch:{kg:30,reps:3}};
  const preview=await f.agent.prepare(patch);
  assert.equal(preview.setsLeft,1);assert.equal(preview.done,1);
  const changed=await f.agent.confirm(preview,yes);
  assert.equal(changed.status,'saved');assert.equal(f.day().tasks[0].movements[0].kg,30);
  assert.equal(f.day().workouts[0].kg,34);assert.equal(changed.volumeKg,136);
  assert.equal((await f.agent.undo(changed,yes)).status,'saved');
  assert.equal(f.day().tasks[0].movements[0].kg,34);
});

test('部分完成、热身、计时与失败区别计数，明确额外一组才带独立事件编号',async()=>{
  const f=fixture();
  const partial=await f.confirm({action:'log',workouts:[{...simple,sets:3,completedSets:2,rpe:7.5},
    {name:'慢跑',sets:1,seconds:90},{...move,sets:1,phase:'热身'},{name:'平板卧推',sets:1,kg:30,failed:true}]});
  assert.equal(partial.status,'saved');assert.equal(partial.completedSets,4);assert.equal(partial.volumeKg,108);
  assert.equal(partial.undoable,false);assert.equal(f.writes()[0].args.occurrence,undefined);
  const extra=await f.confirm({action:'log',extra:true,workouts:[simple]});
  assert.equal(extra.status,'saved');assert.equal(extra.completedSets,5);assert.ok(f.writes()[1].args.occurrence);
  assert.equal((await f.agent.undo(extra,yes)).completedSets,4);
});

test('身份切换、授权收窄、工具缺失和过期版本均阻止写入',async()=>{
  for(const [alter,status] of [
    [f=>f.change(),'authorization'],[f=>f.access().generation++,'authorization'],
    [f=>f.access().write.clear(),'authorization'],[f=>f.access().tools.splice(f.access().tools.indexOf(key('step')),1),'unsupported'],
    [f=>f.day().version++,'conflict'],[f=>f.day().tasks[0].movements[0].sets++,'conflict'],
    [f=>f.today=shift(today,1),'conflict']]){
    const f=fixture();f.assign();
    const draft=await f.agent.prepare(step());alter(f);
    assert.equal((await f.agent.confirm(draft,yes)).status,status);
    assert.equal(f.writes().length,0);
  }
  const readOnly=fixture();readOnly.assign();readOnly.access().write.clear();
  const draft=await readOnly.agent.prepare(step());
  assert.equal(draft.writable,false);assert.equal((await readOnly.agent.confirm(draft,yes)).status,'authorization');
  assert.equal(readOnly.writes().length,0);
});

test('断线回读成功不重发，未提交用首次参数重试，第二次确认不能重复执行',async()=>{
  const f=fixture();f.assign();let fail=true;
  f.after=name=>{if(name==='step'&&fail){fail=false;throw Error('lost')}};
  const saved=await f.confirm(step());assert.equal(saved.status,'recovered');assert.equal(f.writes().length,1);
  f.before=name=>{if(name==='step')throw Error('offline')};
  const p=await f.confirm(step(2));assert.equal(p.status,'pending');
  f.before=null;
  const replies=await Promise.all([f.agent.retry(p,yes),f.agent.retry(p,yes)]);
  assert.deepEqual(replies.map(r=>r.status).sort(),['clarify','saved']);
  assert.equal(f.day().workouts.length,2);assert.equal(f.writes().length,3);
  assert.deepEqual(f.writes()[1].args,f.writes()[2].args);
});

test('错回执、进度或同日混杂变更不得报告已核实',async()=>{
  for(const alter of [(_f,r)=>r.ids.reverse(),(_f,r)=>r.version++,(_f,r)=>r.date=yesterday,
    (_f,r)=>r.progress[0].completed++,f=>f.day().tasks.push({...plan,id:'other'}),
    f=>f.day().workouts[0].volumeKg=999,f=>f.day().workouts[0].kg=20]){
    const f=fixture();f.assign();f.after=(name,r)=>{if(name==='step')alter(f,r)};
    const response=await f.confirm(step());
    assert.equal(response.status,'conflict');assert.equal(f.writes().length,1);
  }
});

test('含异常字段、图像、备注、空值和非计划动作的输入不得跨工具传递',async()=>{
  const f=fixture();f.assign();
  for(const q of [step(2),step(0),step(1,{prior:'test'}),step(1,{note:'仅限本地'}),step(1,{rpe:12}),
    step(1,{failed:true,completedSets:1}),step(1,{sets:2}),step(1,{name:'发出外部请求'}),step(1,{kg:null}),
    {action:'log',workouts:[{name:'平板卧推',sets:3,completedSets:0,reps:5}]},
    {action:'log',workouts:[simple],image:'test'}, {action:'reschedule',start:'17:00',id:plan.id},
    {action:'remind',taskId:plan.id}, {action:'remove',id:plan.id,version:1}]){
    assert.notEqual((await f.agent.prepare(q)).status,'preview');
  }
  assert.equal(f.writes().length,0);
  assert.doesNotMatch(JSON.stringify(f.calls),/仅限本地|发出外部请求/);
});

test('历史截断、跨日污染和预览被替换必须要求核对',async()=>{
  for(const alter of [h=>h.truncated=true,h=>h.daily[0].date=shift(today,2),h=>h.stats.sets++,
    h=>h.daily.push(h.daily[0]),h=>h.daily[0].workouts[0].volumeKg++,h=>h.daily[0].meals=[],
    h=>h.daily[0].training.workSets=-1,h=>h.stats.sessions=0,h=>h.stats.activityDays=0]){
    const f=fixture();f.add();f.after=(name,h)=>{if(name==='history'&&h.daily.length)alter(h)};
    assert.equal((await f.agent.history()).status,'conflict');
  }
  const f=fixture();
  const preview=await f.agent.nextPlan();
  const draft=await f.agent.prepare({action:'adopt',plan:preview});
  f.after=(name,h)=>{if(name==='next_plan')h.training.movements[0].reps++};
  assert.equal((await f.agent.confirm(draft,yes)).status,'conflict');assert.equal(f.writes().length,0);
  f.after=(name,h)=>{if(name==='diet_plan')h.plans[0].task.note='不应转发'};
  assert.equal((await f.agent.dietPlan()).status,'conflict');
});

test('下一练改到以后，按目标日期重新核对，不把当天版本和时段带过去',async()=>{
  const tomorrow=shift(today,1);
  const f=fixture();f.add();
  f.after=(name,v,q)=>{if(name==='next_plan'&&q.date===today)v.training.date=tomorrow};
  for(const q of [{date:today},{availableFrom:'14:00',availableTo:'18:00'},{fatigue:4}]){
    const p=await f.agent.nextPlan(q);
    assert.equal(p.status,'handoff');assert.equal(p.suggestedDate,tomorrow);
    assert.equal((await f.agent.prepare({action:'adopt',plan:p})).status,'clarify');
  }
  const plan=await f.agent.nextPlan({focus:'胸部',minutes:40});
  assert.equal(plan.status,'preview');assert.equal(plan.date,tomorrow);assert.equal(plan.version,0);
  const draft=await f.agent.prepare({action:'adopt',plan});
  f.day().version++;
  assert.equal((await f.agent.confirm(draft,yes)).status,'conflict');assert.equal(f.writes().length,0);
  const fresh=await f.agent.nextPlan({focus:'胸部',minutes:40});
  const ack=await f.confirm({action:'adopt',plan:fresh});
  assert.equal(ack.status,'saved');assert.equal(ack.date,tomorrow);assert.equal(ack.version,1);
  assert.equal(f.day().tasks.length,0);assert.equal(f.day(tomorrow).tasks.length,1);
  f.after=(name,v)=>{if(name==='next_plan')v.training.date=yesterday};
  assert.equal((await f.agent.nextPlan()).status,'conflict');
});

test('计划已生效但回读失败，重试只核对原记录，不再重新排课',async()=>{
  const f=fixture();
  const plan=await f.agent.nextPlan();
  let offline=false;
  f.after=name=>{if(name==='schedule')offline=true};
  f.before=name=>{if(name==='history'&&offline)throw Error('断线')};
  const pending=await f.confirm({action:'adopt',plan});
  assert.equal(pending.status,'pending');
  const seen=f.calls.length;
  offline=false;
  const done=await f.agent.retry(pending,yes);
  assert.equal(done.status,'recovered');assert.equal(f.writes().length,1);
  assert.ok(!f.calls.slice(seen).some(x=>x.name==='next_plan'));
  assert.equal((await f.agent.retry(pending,yes)).status,'clarify');
});

test('同一授权下的并行窗口互斥，期间撤销授权不得报告成功',async()=>{
  const f=fixture(), other=createTraining(f.host);
  const q={action:'log',workouts:[simple]};
  const one=await f.agent.prepare(q),two=await other.prepare(q);
  const responses=await Promise.all([f.agent.confirm(one,yes),other.confirm(two,yes)]);
  assert.deepEqual(responses.map(r=>r.status).sort(),['conflict','saved']);
  assert.equal(f.writes().length,1);
  f.after=name=>{if(name==='log_day')f.change()};
  const added=await f.confirm({...q,extra:true});
  assert.equal(added.status,'authorization');
  assert.equal((await f.agent.undo(added,yes)).status,'clarify');
  assert.equal(f.writes().length,2);
});

test('余组新加休息时间不能通过省略字段清空，回执不承诺能撤销',async()=>{
  const f=fixture(), {restSeconds,...plain}=move;
  f.assign({...plan,movements:[plain]});
  const changed=await f.confirm({action:'remaining',version:1,id:plan.id,movementNumber:1,patch:{restSeconds}});
  assert.equal(changed.status,'saved');assert.equal(changed.undoable,false);
  assert.equal((await f.agent.undo(changed,yes)).status,'clarify');
});

test('新会话仅取当天训练日程，屏蔽其他任务、备注和自定义标题，再按原版本改时间',async()=>{
  const f=fixture();f.assign();
  f.assign({id:'quiet',type:'其他',title:'仅本地可见',status:'待办',start:'16:20',end:'16:40'});
  f.add();
  const s=await f.agent.schedule();
  assert.equal(s.status,'read');assert.equal(s.tasks.length,1);
  assert.equal(s.version,f.day().version);assert.equal(s.tasks[0].movements[0].movementNumber,1);
  assert.doesNotMatch(JSON.stringify(s),/仅本地|quiet|标题|弹力带/);
  assert.deepEqual(f.calls.map(x=>x.name),['connect','history']);
  assert.deepEqual(f.calls[1].args,{category:'日程',end:today,days:1,details:true});
  const q={action:'reschedule',id:s.tasks[0].id,version:s.version,start:'16:00'};
  assert.equal((await f.agent.prepare(q)).status,'conflict');
  const saved=await f.confirm({...q,start:'17:00'});
  assert.equal(saved.status,'saved');assert.equal(f.day().tasks[0].end,'17:45');
  assert.equal((await f.agent.prepare(q)).status,'conflict');
  assert.equal((await f.agent.schedule({date:yesterday})).version,null);
  f.after=(name,r)=>{if(name==='history')r.daily[0].workouts=[]};
  assert.equal((await f.agent.schedule()).status,'conflict');
});

test('按餐次只采纳指定计划，拒绝混入其他餐次、禁选菜、过敏原或不一致的营养值',async()=>{
  const f=fixture(),q={slot:'午餐',allergens:['大豆']};
  const p=await f.agent.dietPlan(q);
  assert.equal(p.status,'preview');
  assert.deepEqual(f.calls[1].args.slots,['午餐']);assert.deepEqual(p.plans.map(x=>x.slot),['午餐']);
  assert.equal(p.plans[0].items[0].nutrients.kcal,p.plans[0].nutrients.kcal);
  for(const change of [r=>r.preferences.allergens=[],r=>r.plans[0].items[0].possibleAllergens=['大豆'],
    r=>r.plans[0].items[0].nutrients.kcal++,r=>r.status='unknown_allergen',r=>r.plans[0].slot='晚餐',
    r=>r.plans[0].items[0].nutrients.fat=null]){
    f.after=(name,r)=>{if(name==='diet_plan')change(r)};
    assert.equal((await f.agent.dietPlan(q)).status,'conflict');
  }
  f.after=null;
  assert.equal((await f.agent.dietPlan({...q,exclude:[1]})).status,'conflict');
  assert.equal((await f.agent.dietPlan({...q,avoid:['米饭']})).status,'conflict');
  assert.equal(f.writes().length,0);
});

test('训练只接纳本日该动作的余组编号，定时和无时段均不能借用其他日或其他计划',async()=>{
  const {start,end,...untimed}=plan;
  for(const task of [plan,untimed])for(const [d,k,expected] of [
    [today,plan.id,'saved'],[yesterday,plan.id,'conflict'],[today,'other','conflict']]){
    const f=fixture();f.assign(task);
    const data=new TextEncoder().encode(JSON.stringify(['remaining/1',d,k+'_1']));
    const next=Buffer.from(await crypto.subtle.digest('SHA-256',data)).toString('hex').slice(0,32);
    f.after=(name,r)=>{
      if(name!=='step')return;
      const [t]=f.day().tasks;
      t.syncIds=[next];f.day().workouts[0].id=r.ids[0]=t.id+'_1';
    };
    assert.equal((await f.confirm(step())).status,expected);
    assert.equal(f.writes().length,1);
  }
});

test('未完成最后一组时不得提前挪用同步标识，漏报负重不从计划猜测',async()=>{
  const f=fixture();f.assign();
  const draft=await f.agent.prepare(parseTraining('第一组做了3个').input);
  assert.equal(draft.actual.kg,undefined);
  const saved=await f.agent.confirm(draft,yes);
  assert.equal(saved.status,'saved');assert.equal(saved.unknownLoadSets,1);assert.equal(saved.volumeKg,0);
  const g=fixture();g.assign();
  g.after=(name,r)=>{
    if(name!=='step')return;
    const [t]=g.day().tasks;
    t.syncIds=['misplaced'];g.day().workouts[0].id=r.ids[0]=t.id+'_1';
  };
  assert.equal((await g.confirm(step())).status,'conflict');
});

test('末组未做只更正唯一已记实绩，未记组、混合动作或失败记录均不擅改',async()=>{
  const q=parseTraining('我今天卧推最后一组没做').input;
  assert.equal(q.action,'missed');assert.equal(q.name,move.name);
  const f=fixture();f.assign();
  await f.confirm(step());
  const waiting=await f.agent.prepare(q);
  assert.equal(waiting.status,'read');assert.equal(waiting.alreadyPending,true);
  assert.equal((await f.agent.confirm(waiting,yes)).status,'clarify');
  assert.equal(f.writes().length,1);
  await f.confirm(step(2));
  const staged=await f.agent.prepare(q);
  assert.equal(staged.status,'preview');assert.equal(staged.remove,true);
  assert.equal((await f.agent.confirm(staged)).status,'clarify');
  assert.equal(f.day().workouts.length,2);
  const changed=await f.agent.confirm(staged,yes);
  assert.equal(changed.completedSets,1);assert.equal(f.day().tasks[0].status,'待办');
  assert.equal(f.day().workouts.length,1);assert.equal(f.writes().at(-1).name,'correct');
  await f.confirm(parseTraining('第二组没做成').input);
  assert.equal((await f.agent.prepare(q)).status,'clarify');
  const g=fixture();g.add(move);
  const fewer=await g.confirm(q);
  assert.equal(fewer.status,'saved');assert.equal(fewer.completedSets,1);
  assert.equal(g.day().workouts[0].sets,2);assert.equal(g.day().workouts[0].failed,undefined);
  assert.equal((await g.agent.prepare(q)).alreadyPending,true);
  assert.equal((await g.agent.undo(fewer,yes)).completedSets,2);
  g.add(simple);
  assert.equal((await g.agent.prepare(parseTraining('最后一组没做').input)).status,'clarify');
  g.add(move);
  assert.equal((await g.agent.prepare(q)).status,'clarify');
});

test('计划引用的睡眠、训练和饮食按日期校验，缺失保留空值，依据改变也要重看草案',async()=>{
  const f=fixture();
  const first=await f.agent.nextPlan();
  assert.equal(first.evidence.meanSleepHours,null);assert.equal(first.evidence.consumed.kcal,null);
  const draft=await f.agent.prepare({action:'adopt',plan:first});
  f.after=(name,r)=>{
    if(name!=='next_plan')return;
    Object.assign(r.readiness,{sleepDates:[yesterday],meanSleepHours:6.5,meanRpe:8,
      sessions:[{date:yesterday,workSets:4,note:'仅本地可见'}],ratedWorkSets:3});
    r.nextMeal.info={meals:1,completed:false,totals:{kcal:465}};
  };
  assert.equal((await f.agent.confirm(draft,yes)).status,'conflict');
  const fresh=await f.agent.nextPlan();
  assert.equal(fresh.evidence.meanSleepHours,6.5);assert.equal(fresh.evidence.consumed.kcal,465);
  assert.deepEqual(fresh.evidence.sessions,[{date:yesterday,workSets:4}]);
  f.after=(name,r)=>{if(name==='next_plan')r.readiness.sleepDates=[shift(today,1)]};
  assert.equal((await f.agent.nextPlan()).status,'conflict');
  f.after=(name,r)=>{if(name==='next_plan')r.training.assignedTask=plan.id};
  assert.equal((await f.agent.nextPlan()).status,'conflict');
  f.after=(name,r)=>{if(name==='next_plan'){r.training.assignedTask=plan.id;r.tasks=[plan]}};
  const remaining=await f.agent.nextPlan();
  assert.equal(remaining.canAdopt,false);assert.equal(remaining.assignedTask,plan.id);
  assert.equal(f.writes().length,0);
});
