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

test('余组换过动作时裸报组次只追问动作，明确后继续，同一动作后续组不反复问',async()=>{
  const f=await ready(5,1),a=createAgent(f.host);
  const task=f.day().tasks[0],one=f.day().workouts[0];
  const original=structuredClone(task.movements[0]),next={...move,name:'俯卧撑',kg:0,reps:12,sets:5,restSeconds:90};
  task.originalMoves=[original];
  task.movements=[next];
  f.day().version++;
  const known=new Map([[one.id,original]]);
  const previous=f.after;
  f.after=(name,r,args)=>{
    previous(name,r,args);
    if(name!=='history'||args.category!=='训练')return;
    for(const row of r.daily[0].workouts){
      const actual=known.get(row.id);
      if(actual)row.planMovement={name:actual.name,phase:actual.phase};
    }
  };
  const request={intent:'set',mode:'apply',setNumber:2,successes:4,kg:95};
  const question=await a.execute(request,yes);
  assert.equal(question.status,'clarify');
  assert.match(question.question,/平板卧推.*俯卧撑.*第 2 组/);
  assert.equal(question.version,f.day().version);
  assert.equal(question.taskId,task.id);
  assert.equal(question.movementNumber,1);
  assert.equal((await a.execute({...request,name:original.name},yes)).status,'clarify');
  assert.equal(f.writes().length,0);
  const saved=await a.execute({...request,name:next.name,kg:0},yes);
  assert.equal(saved.status,'saved');
  assert.equal(saved.nextSetNumber,3);
  assert.equal(saved.progress[0].currentCompleted,1);
  known.set(saved.ids[0],next);
  const continued=await a.execute({...request,setNumber:3,kg:0},yes);
  assert.equal(continued.status,'saved');
  assert.equal(continued.progress[0].currentCompleted,2);
  known.set(continued.ids[0],next);
  task.movements=[original];
  f.day().version++;
  const back=await a.execute({...request,setNumber:4},yes);
  assert.equal(back.status,'clarify');
  assert.match(back.question,/俯卧撑.*平板卧推.*第 4 组/);
  assert.equal((await a.execute({...request,name:'卧推',setNumber:4},yes)).status,'saved');
  assert.deepEqual(f.writes().map(w=>w.args.actual.name),['俯卧撑','俯卧撑','平板卧推']);
});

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

const firstSet={intent:'set',mode:'apply',setNumber:1,successes:5,kg:95,remainingMinutes:12};
const single={...move,sets:1,reps:5,kg:95,restSeconds:180};
const backoff={...move,sets:3,reps:5,kg:85,restSeconds:75};
test('余组改过休息时核对上一组的计划，明确实休优先，未提供计时绝不启动倒计时',async()=>{
  const f=await ready(4,1),a=createAgent(f.host);
  const r=f.day().workouts[0];
  f.day().tasks[0].movements[0].restSeconds=60;
  r.planRestSeconds=240;
  const resumed=await a.resume({taskId:plan.id});
  assert.equal(resumed.restSeconds,240);
  assert.equal(resumed.restBasis,'上组计划');
  assert.equal(resumed.last.restSeconds,undefined);
  assert.equal(resumed.remainingRestSeconds,null);
  r.restSeconds=0;
  assert.equal((await a.resume()).restSeconds,0);
  r.restSeconds=125;
  assert.equal((await a.resume()).restBasis,'已记录');
  assert.equal((await a.resume()).restSeconds,125);
  for(const malformed of ['240',null,1.5,3601,true]){
    r.planRestSeconds=malformed;
    assert.equal((await a.resume()).status,'conflict');
  }
  assert.equal(f.writes().length,0);
});
function multiple(movements){
  const f=attempts(fixture());
  f.assign({...plan,movements});
  return {f,a:createAgent(f.host)};
}

test('顶组结束后衔接同名回退组，保留上一组休息且不重复计算换器械',async()=>{
  const {a,f}=multiple([single,backoff]);
  const r=await a.execute(firstSet,yes);
  assert.equal(r.status,'saved');
  assert.equal(r.recordedMovementNumber,1);
  assert.equal(r.movementNumber,2);
  assert.equal(r.nextSetNumber,1);
  assert.equal(r.nextMovement.kg,85);
  assert.equal(r.window.keptSets,3);
  assert.equal(r.window.timeSeconds,420);
  assert.equal(r.window.restSeconds,330);
  assert.equal(r.window.changeSeconds,0);
  assert.equal(r.window.minimumSeconds,210);
  assert.equal(r.window.applied,false);
  assert.equal(f.writes().length,1);
  assert.deepEqual(f.day().tasks[0].movements,[single,backoff]);
  const switched=await createAgent(f.host).resume({taskId:plan.id});
  assert.equal(switched.movementNumber,r.movementNumber);
  assert.equal(switched.nextSetNumber,r.nextSetNumber);
  const restored=await a.undo(r,yes);
  assert.equal(restored.movementNumber,1);
  assert.equal(restored.nextSetNumber,1);
  assert.equal(restored.window,undefined);
});

test('剩余时间包含上一组休息、换项、按侧和按时长动作，末组不再留休息',async()=>{
  const movements=[single,{name:'保加利亚分腿蹲',perSide:true,sets:2,reps:6,kg:0,restSeconds:25},
    {name:'平板支撑',sets:2,seconds:65.1,restSeconds:0}];
  const {a}=multiple(movements);
  const r=await a.execute({...firstSet,remainingMinutes:10},yes);
  assert.equal(r.movementNumber,2);
  assert.equal(r.window.minimumSeconds,300);
  assert.equal(r.window.workSeconds,186);
  assert.equal(r.window.restSeconds,230);
  assert.equal(r.window.changeSeconds,120);
  assert.equal(r.window.timeSeconds,536);
  assert.deepEqual(r.window.blocks.map(b=>[b.movementNumber,b.sets]),[[2,2],[3,1]]);
  assert.equal(r.window.omittedSets,1);
  const full=await multiple(movements).a.execute({...firstSet,remainingMinutes:11},yes);
  assert.equal(full.window.timeSeconds,602);
  assert.equal(full.window.omittedSets,0);
  const short=await multiple(movements).a.execute({...firstSet,remainingMinutes:4},yes);
  assert.equal(short.window.keptSets,0);
  assert.equal(short.window.minimumSeconds,300);
  assert.equal(short.window.timeSeconds,0);
});

test('后续热身和活动度只随首个正式组进入限时选择，不用缺时长的距离估算',async()=>{
  const movements=[single,{name:'肩袖外旋',phase:'活动度',sets:1,reps:10},
    {name:'哑铃肩推',phase:'热身',sets:1,reps:5,kg:5,restSeconds:60},
    {name:'哑铃肩推',sets:3,reps:10,kg:15,restSeconds:90},
    {name:'慢跑',sets:1,distanceM:800}];
  const short=await multiple(movements).a.execute({...firstSet,remainingMinutes:9},yes);
  assert.equal(short.status,'saved');
  assert.equal(short.window.keptSets,0);
  assert.equal(short.window.omittedSets,6);
  assert.equal(short.window.minimumSeconds,550);
  const longer=await multiple(movements).a.execute({...firstSet,remainingMinutes:10},yes);
  assert.equal(longer.window.timeSeconds,550);
  assert.deepEqual(longer.window.blocks.map(b=>b.movementNumber),[2,3,4]);
  const unknown=await multiple([single,movements.at(-1)]).a.execute(firstSet,yes);
  assert.equal(unknown.window.keptSets,0);
  assert.equal(unknown.window.minimumSeconds,null);
  assert.match(unknown.window.notice,/时长/);
});

test('整组失败、余组同名无关联记录、缺口都需核对，不能越过后继续推荐',async()=>{
  const blocked=multiple([single,backoff]);
  const failed=await blocked.a.execute({...firstSet,successes:0,failedReps:1},yes);
  assert.equal(failed.status,'saved');
  assert.equal(failed.reviewRequired,true);
  assert.equal(failed.nextSetNumber,null);
  assert.equal(failed.window,undefined);
  assert.equal(failed.failedSets.length,1);
  const ambiguous=await createAgent(blocked.f.host).execute(firstSet,yes);
  assert.equal(ambiguous.status,'clarify');
  assert.equal(blocked.f.writes().length,1);
  const {a,f}=multiple([single,{...backoff,name:'坐姿划船'}]);
  f.add({...backoff,name:'坐姿划船',sets:1});
  const stray=await a.execute(firstSet,yes);
  assert.equal(stray.status,'saved');
  assert.equal(stray.reviewRequired,true);
  assert.equal(stray.window,undefined);
  const hole=await ready(5,0);
  hole.day().workouts.push(hole.record({...single},'imported-third',plan.id+'-1-3'));
  hole.day().version++;
  const gap=await createAgent(hole.host).execute(firstSet,yes);
  assert.equal(gap.status,'clarify');
  assert.equal(hole.writes().length,0);
  assert.equal(gap.window,undefined);
});

test('已确认的组不能由旧版本继续推算；下一组参数不混入自由文本和其他计划',async()=>{
  const {a,f}=multiple([single,{...backoff,note:'不得转发的备注'}]);
  f.assign({...plan,id:'second-plan',movements:[{...backoff,kg:65,sets:2}]});
  const q={...firstSet,taskId:plan.id};
  const saved=await a.execute(q,yes);
  assert.equal(saved.window.keptSets,3);
  assert.equal(saved.nextMovement.kg,85);
  assert.ok(!JSON.stringify(saved).includes('不得转发'));
  assert.equal((await a.resume({taskId:plan.id,includeUpcoming:'yes'})).status,'clarify');
  const fresh=multiple([single,backoff]);
  fresh.f.before=(name,args)=>{
    if(name==='history'&&args.category==='日程'&&fresh.f.writes().length)fresh.f.day().version++;
  };
  const stale=await fresh.a.execute(firstSet,yes);
  assert.equal(stale.status,'saved');
  assert.equal(stale.continuation,'unverified');
  assert.equal(stale.window,undefined);
  assert.equal(fresh.f.writes().length,1);
});

test('辅助动作整组放不下可试排另一项，仍以未修改的计划提示下一组',async()=>{
  const planRows=[{...single,restSeconds:60},{...backoff,reps:10,sets:4,restSeconds:180},
    {name:'哑铃肩推',sets:3,reps:10,kg:15,restSeconds:180},
    {name:'坐姿划船',sets:2,reps:5,kg:40,restSeconds:90}];
  const {a,f}=multiple(planRows);
  const r=await a.execute({...firstSet,remainingMinutes:18},yes);
  assert.deepEqual(r.window.blocks.map(b=>[b.movementNumber,b.sets]),[[2,4],[4,1]]);
  assert.deepEqual(r.window.removed.map(b=>[b.movementNumber,b.sets]),[[3,3],[4,1]]);
  assert.equal(r.window.timeSeconds,1070);
  assert.equal(r.window.keptSets,5);
  assert.equal(r.window.omittedSets,4);
  assert.match(r.window.notice,/核对/);
  assert.equal(r.nextSetNumber,1);
  assert.equal(r.nextMovement.name,'平板卧推');
  assert.equal(r.window.applied,false);
  assert.deepEqual(f.day().tasks[0].movements,planRows);
});

test('失回执重读同版本只确认一次，另一端改动后不能重写原组',async()=>{
  const {a,f}=multiple([single,backoff]);
  const prior=f.after;
  let lose=true;
  f.after=(name,r,q)=>{
    if(name==='step'&&lose){lose=false;throw Error('lost')}
    return prior(name,r,q);
  };
  const recovered=await a.execute(firstSet,yes);
  assert.equal(recovered.status,'recovered');
  assert.equal(recovered.undoable,false);
  assert.equal(recovered.nextMovement.kg,85);
  assert.equal(recovered.window.timeSeconds,420);
  assert.equal(f.writes().length,1);
  assert.equal((await a.retry(recovered,yes)).status,'clarify');
  assert.equal(f.writes().length,1);
});
