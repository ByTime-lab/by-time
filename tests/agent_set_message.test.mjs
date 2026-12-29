import test from 'node:test';
import assert from 'node:assert/strict';
import {fixture,attempts,plan,step,move,yes} from './agent_training_scenario.mjs';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';

async function ready(sets=4,completed=3){
  const f=attempts(fixture());
  f.assign({...plan,movements:[{...move,sets,reps:5,kg:95,restSeconds:180}]});
  for(let i=1;i<=completed;i++)assert.equal((await f.confirm(step(i,{reps:5,kg:95}))).status,'saved');
  f.calls.length=0;
  return f;
}
const partial={intent:'set',mode:'apply',setNumber:2,successes:4,failedReps:1,remainingMinutes:12};

test('第四组失败了，之前三组不变。仅在未说明成功次数时追问一次',async()=>{
  const f=await ready(),a=createAgent(f.host),before=structuredClone(f.day().workouts);
  const fourth={intent:'set',setNumber:4,failedReps:1,mode:'apply'};
  const missing=await a.execute(fourth,yes);
  assert.equal(missing.status,'clarify');assert.match(missing.question,/几次/);
  assert.equal(f.writes().length,0);
  const r=await a.execute({...fourth,successes:0},yes);
  assert.equal(r.status,'saved');assert.equal(r.chart.version,5);assert.equal(r.chart.knownVolumeKg,1425);
  assert.deepEqual(f.day().workouts.slice(0,3),before);assert.equal(f.day().workouts[3].failed,true);
  assert.equal(f.day().workouts[3].completedSets,0);assert.equal(f.day().workouts[3].kg,undefined);
  assert.equal(r.nextSetNumber,null);assert.equal(r.reviewRequired,true);assert.equal(r.finished,false);
  assert.equal(f.writes().length,1);assert.equal(f.writes()[0].args.version,4);
  assert.equal(r.chart.completedSets,3);assert.equal(r.chart.setId,r.ids[0]);
  const restored=await a.undo(r,yes);
  assert.equal(restored.status,'saved');assert.equal(restored.nextSetNumber,4);
  assert.deepEqual(f.day().workouts,before);
});

test('第二组最后一下没起来，前四次完成，剩下最多 12 分钟。未知重量不代填，休息时间不压缩',async()=>{
  const f=await ready(7,1),a=createAgent(f.host);
  const r=await a.execute(partial,yes);
  assert.equal(r.status,'saved');assert.equal(r.version,3);
  assert.deepEqual(r.ids,[f.day().workouts[1].id,plan.id]);
  assert.equal(f.day().workouts[1].failedReps,1);assert.equal(f.day().workouts[1].reps,4);
  assert.equal(f.day().workouts[1].kg,undefined);assert.equal(r.chart.unknownLoadSets,1);
  assert.equal(r.nextSetNumber,3);assert.equal(r.chart.knownVolumeKg,475);assert.equal(r.chart.totalVolumeKg,null);
  assert.equal(r.window.minutes,12);assert.equal(r.window.keptSets,3);assert.equal(r.window.omittedSets,2);
  assert.equal(r.window.timeSeconds,630);assert.equal(r.window.restSeconds,540);
  assert.equal(r.window.applied,false);assert.equal(f.day().tasks[0].movements[0].sets,7);
  assert.equal((await createAgent(f.host).resume()).nextSetNumber,3);
  const prior=f.writes().length;
  assert.equal((await a.execute({...partial,setNumber:4},yes)).status,'conflict');
  assert.equal(f.writes().length,prior);
});

test('同一任务另端已经做下一组后，旧草案不得插队或重复',async()=>{
  const f=await ready(4,1),a=createAgent(f.host);
  const p=await a.prepare({...partial,kg:95});
  assert.equal(p.status,'preview');assert.equal(p.version,2);
  assert.equal((await f.confirm(step(2,{reps:5,kg:95}))).status,'saved');
  assert.equal((await a.confirm(p,yes)).status,'conflict');
  assert.equal(f.writes().length,1);
  const r=await a.resume();
  assert.equal(r.nextSetNumber,3);
  assert.equal(f.day().workouts[1].reps,5);
});

test('先试算、交接到旧服务和信息不全都不能写，重量、时长与组号分别校验',async()=>{
  const f=await ready(4,1),a=createAgent(f.host);
  const p=await a.execute({...partial,mode:'simulate'},yes);
  assert.equal(p.status,'preview');assert.equal(p.writable,false);
  assert.notEqual((await a.confirm(p,yes)).status,'saved');
  for(const extra of [{remainingMinutes:0},{setNumber:2.5},{successes:0,failedReps:0},{kg:-1},{note:'备注'},{failedReps:0}]){
    assert.equal((await a.execute({...partial,...extra},yes)).status,'clarify');
  }
  f.attemptDetails=false;
  assert.equal((await a.execute(partial,yes)).status,'unsupported');
  assert.equal(f.writes().length,0);
});
