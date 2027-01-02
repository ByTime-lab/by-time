// Verified synthetic single-session history. The compiled service is checked
// separately in worker_adjust.mjs, with the actual private tool declarations.
import test from 'node:test';
import assert from 'node:assert/strict';
import {fixture,plan,move,step,yes} from './agent_training_scenario.mjs';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';

const request={intent:'trim',mode:'preview',taskId:plan.id,minutes:9};
const input={type:'object',required:['taskId','minutes'],properties:{minutes:{type:'integer'},taskId:{type:'string'}}};
const choice=action=>({properties:{action:{const:action},confirm:{const:true},...(action==='trim'?{trimRemaining:input}:{})},
  required:['token','action','requestId','confirm',...(action==='apply'?['choice','constraints']:action==='trim'?['trimRemaining']:[])]});
const issued=Math.floor(Date.parse('2025-05-05T15:00:00+08:00')/1000);
const token=String(issued)+'_'+'c'.repeat(64);
async function started(){
  const f=fixture();
  f.assign({...plan,title:'不应公开标题',movements:[
    {...move,sets:5,reps:5,kg:95,restSeconds:180},{name:'坐姿划船',reps:10,kg:40,sets:2,restSeconds:120}]});
  const one=await f.confirm(step(1,{reps:5,kg:95}));
  assert.equal(one.status,'saved');
  f.calls.length=0;
  const access=f.access();
  access.inputSchemas={bytime_schedule:{properties:{version:{type:'integer'},adjustDay:{anyOf:['trim','apply','undo'].map(choice)}}},
    bytime_next_plan:{properties:{adjustDay:{type:'object'},trimRemaining:input}}};
  f.flag='explicit/1';
  f.after=(name,r)=>{if(name==='connect')r.desktopSync={dayAdjustment:'explicit/1',trimRemaining:f.flag}};
  let original;
  f.before=(name,args)=>{
    const d=f.day();
    if(name==='next_plan'){
      const p={kind:'缩短余组',date:f.today,version:d.version,trimRemaining:args.trimRemaining,validSeconds:120,token,
        counts:[3,0],done:1,lastId:d.workouts[0].id,keptSets:2,removedSets:4,seconds:420,requiredSeconds:210,restSeconds:180};
      f.edit?.(p);
      return p;
    }
    if(name==='schedule'){
      f.payload=args;
      const {adjustDay:a}=args;
      if(a.action==='trim'){
        original=structuredClone(d.tasks);
        const t=d.tasks[0];
        t.syncIds=[t.syncIds?.[0]??t.id+'_1'];
        t.movements=[{...t.movements[0],sets:3}];
      }else d.tasks=original;
      d.version++;
      return {date:d.date,version:d.version,duplicate:false,current:true,undoSeconds:a.action==='trim'?900:0,ids:[plan.id]};
    }
  };
  f.action=createAgent(f.host);
  return f;
}
test('确认缩短单独授权，实绩和当天其他事项均不变，撤销只恢复余组',async()=>{
  const f=await started(),a=f.action,initial=structuredClone(f.day());
  const p=await a.execute(request,yes);
  assert.equal(p.status,'preview');
  assert.equal(p.writable,true);
  assert.deepEqual(p.before,{sets:7,remaining:6});
  assert.deepEqual(p.after,{sets:3,remaining:2});
  assert.equal(p.window.restSeconds,360);
  assert.doesNotMatch(JSON.stringify(p),/不应公开/);
  assert.equal(JSON.stringify(p).includes(token),false);
  for(const invalid of [{}, {...yes,recordSleep:true}, {...yes,choice:'focus'}])
    assert.notEqual((await a.confirm(p,invalid)).status,'saved');
  assert.equal(f.writes().length,0);
  const r=await a.confirm(p,yes);
  assert.equal(r.status,'saved');assert.equal(r.kind,'trim');
  assert.equal(f.payload.adjustDay.token,token);
  assert.deepEqual(f.day().workouts,initial.workouts);
  assert.deepEqual(r.after,p.after);assert.deepEqual(r.reminders,[]);
  assert.equal((await a.confirm(p,yes)).status,'clarify');
  const u=await a.undo(r,yes);
  assert.equal(u.status,'saved');assert.deepEqual(u.after,p.before);
  assert.deepEqual(f.day().tasks,initial.tasks);
  assert.deepEqual(f.day().workouts,initial.workouts);
  assert.equal(f.writes().length,2);
});
test('时间、剂量、已确认位置或工具声明失配均不能产生可执行试排',async()=>{
  for(const patch of [{done:2},{seconds:210},{requiredSeconds:60},{lastId:'different'},
      {counts:[2,1]},{validSeconds:300},{restSeconds:60},{keptSets:1},{removedSets:2},{token:'stale'}]){
    const f=await started();
    f.edit=p=>Object.assign(p,patch);
    const r=await f.action.prepare(request);
    assert.equal(r.status,'conflict',JSON.stringify(patch));
    assert.equal(f.writes().length,0);
  }
  for(const edit of [f=>f.flag='inactive',
      f=>delete f.access().inputSchemas.bytime_next_plan.properties.trimRemaining,
      f=>f.access().inputSchemas.bytime_schedule.properties.adjustDay.anyOf.shift()]){
    const f=await started();
    edit(f);
    assert.equal((await f.action.prepare(request)).status,'unsupported');
    assert.ok(!f.calls.some(c=>c.name==='next_plan'));
  }
});
test('试算、越界余时、换档、跨日或另一端已处理，均不能采用原预览',async()=>{
  const f=await started(),a=f.action;
  const p=await a.prepare({...request,mode:'simulate'});
  assert.equal(p.writable,false);assert.equal((await a.confirm(p,yes)).status,'clarify');
  for(const item of [{mode:'apply'},{minutes:0},{minutes:361},{minutes:'10'},{minutes:1.5},
    {recordSleep:true},{taskId:''},{taskId:undefined},{done:2}]){
    assert.equal((await a.execute({...request,...item},yes)).status,'clarify');
  }
  for(const change of [g=>g.change(),g=>g.today='2025-05-06',g=>g.day().version++,g=>g.flag=false]){
    const g=await started(),draft=await g.action.prepare(request);
    change(g);
    assert.ok(['conflict','authorization','unsupported'].includes((await g.action.confirm(draft,yes)).status));
    assert.equal(g.writes().length,0);
  }
  assert.equal(f.writes().length,0);
});
