// Independent privacy checks. Synthetic values and tool stubs in memory only.
import test from 'node:test';
import assert from 'node:assert/strict';
import {createAnalysis,previewAnalysis} from '../integrations/chatgpt/diary-analysis.mjs';

const date='2025-09-08',id='00000000000000ef';
const privateMarker='合成附件内容不可转发';
const keys=['connect','analyses','history','nutrition','save_analysis','resolve_analysis','log_day','estimate_meal'];
const tool=n=>'bytime_'+n;
const options={confirm:true},record={...options,action:'确认记入'};
const meal={kind:'餐食照片',basis:['营养标签'],dish:{slot:'早餐',description:'米饭',
  nutrients:{kcal:116,protein:2.6,carbs:25.9,fat:.3}}};
const task={kind:'训练内容',status:'计划',moves:[{name:'平板卧推',sets:2,reps:6}]};
const video={kind:'动作视频',name:'平板卧推',duration:10,sampleSeconds:.1,view:'侧面',
  reps:[],marks:[{at:2,label:'遮挡',observation:'画面遮挡'}]};
const review={id,date,version:3,analysis:meal,totals:meal.dish.nutrients,state:'待确认',collision:false};
function fixture(){
  const access={generation:4,account:'synthetic-primary',tools:keys.map(tool),write:new Set(keys.slice(4,7).map(tool))};
  const f={version:3,rows:[],writes:[],access};
  f.adapter=createAnalysis({getAccess:()=>access,invoke:async(name,args)=>{
    const op=name.slice(7);
    f.before?.(op);
    if(op==='connect')return {today:date,timezone:'Asia/Shanghai',diaryConnected:true,account:access.account};
    if(op==='analyses')return {first:date,end:date,items:structuredClone(f.rows)};
    if(op==='history'){
      const daily=f.tasks?[{date,version:f.version,tasks:f.tasks}]:[];
      return {from:date,to:date,truncated:false,daysWithRecords:daily.length,daily};
    }
    if(op==='nutrition')return {version:f.version,date,meals:[]};
    if(op==='save_analysis'||op==='resolve_analysis'){
      f.writes.push(args);
      return {isError:true};
    }
    return {isError:true};
  }});
  return f;
}

test('分析明细中的未授权、档案变更、分页不完整或过期信息必须阻止确认',async()=>{
  for(const patch of [{authorized:false},{truncated:true},{stale:true},{account:'synthetic-other'}]){
    const f=fixture();
    f.rows=[{...review,...patch}];
    const view=(await f.adapter.list()).items?.[0];
    if(view)await f.adapter.resolve(view,record);
    assert.equal(f.writes.length,0);
  }
});

test('标签总量与入库的原始标签不一致或缺失宏量时不可显示可记入',async()=>{
  for(const totals of [{...meal.dish.nutrients,kcal:245},{kcal:116}]){
    const f=fixture();
    f.rows=[{...review,totals}];
    const view=(await f.adapter.list()).items?.[0];
    assert.notEqual(view?.canRecord,true);
  }
});

test('分析列表重复同一批次前后端授权改变，不允许旧视图恢复后提交',async()=>{
  const f=fixture();
  f.rows=[review];
  const view=(await f.adapter.list()).items[0];
  f.access.write.delete(tool('log_day'));
  assert.equal((await f.adapter.resolve(view,record)).status,'authorization');
  f.access.write.add(tool('log_day'));
  await f.adapter.resolve(view,record);
  assert.equal(f.writes.length,0);
});

test('餐图不能用互斥的称重来源和分餐依据冒充已定份量',async()=>{
  for(const basis of [['称重','未称重'],['生重','熟重'],['按出锅重分餐']]){
    const analysis={kind:'餐食照片',basis,dish:{slot:'午餐',items:[{foodId:1,name:'米饭',grams:150}]}};
    const view=previewAnalysis({date,observed:true,analysis});
    assert.ok(view.status!=='preview'||view.missing?.length);
  }
});

test('非记账分析也不得在碰撞标记里返回任意备注或媒体内容',async()=>{
  for(const analysis of [task,video]){
    const f=fixture();
    f.rows=[{date,version:3,id,analysis,state:'仅分析',collision:{note:privateMarker},
      ...(analysis===video?{visibleReps:0,timings:[]}:{})}];
    assert.equal(JSON.stringify(await f.adapter.list()).includes(privateMarker),false);
  }
});

test('不可枚举的营养项仍须逐字段校验，不能把伪装文本送进保存请求',async()=>{
  const f=fixture(),analysis=structuredClone(meal);
  Object.defineProperty(analysis.dish.nutrients,'kcal',{value:privateMarker,enumerable:false});
  const input={observed:true,date,analysis};
  const preview=previewAnalysis(input);
  const draft=await f.adapter.prepare(input);
  await f.adapter.confirm(draft,options);
  assert.equal(f.writes.length,0);
  assert.equal(JSON.stringify([preview,draft]).includes(privateMarker),false);
});

test('份量明确待核对时，即便所有营养值齐全也不能显示或提交记账',async()=>{
  const f=fixture();
  const analysis={...meal,basis:['营养标签','份量待核对']};
  f.rows=[{...review,analysis}];
  const result=await f.adapter.list();
  if(result.items?.[0])await f.adapter.resolve(result.items[0],record);
  assert.equal(f.writes.length,0);
  assert.notEqual(result.items?.[0]?.canRecord,true);
});

test('已授权其他接收方的餐图应与确认接口一致，不能再给可记入标记',async()=>{
  const f=fixture();
  f.rows=[{...review,mealRecipients:{eligible:1,approved:1}}];
  const view=(await f.adapter.list()).items?.[0];
  assert.notEqual(view?.canRecord,true);
  if(view)await f.adapter.resolve(view,record);
  assert.equal(f.writes.length,0);
});

test('写前复核的中途撤销分析读取权限，不能继续发送保存请求',async()=>{
  const f=fixture();
  const draft=await f.adapter.prepare({date,analysis:task});
  assert.equal(draft.status,'preview');
  f.before=op=>{if(op==='history')f.access.tools=keys.map(tool).filter(n=>n!==tool('analyses'))};
  await f.adapter.confirm(draft,options);
  assert.equal(f.writes.length,0);
});

test('冲突草稿见过新版后不能因日记回退而复活',async()=>{
  const f=fixture();
  const draft=await f.adapter.prepare({date,analysis:task});
  assert.equal(draft.status,'preview');
  f.version++;
  assert.equal((await f.adapter.confirm(draft,options)).status,'conflict');
  f.version--;
  await f.adapter.confirm(draft,options);
  assert.equal(f.writes.length,0);
});

test('来源异常不能通过可变的错误码透出任意文本',async()=>{
  const f=fixture();
  f.before=()=>{let n=0;throw {get code(){return n++?'合成附件内容不可转发':'authorization'}}};
  assert.equal(JSON.stringify(await f.adapter.list()).includes(privateMarker),false);
});

test('同步时钟不阻塞记录，若同时有同餐次或同动作计划就不能绕开计划单独记入',async()=>{
  const strength={kind:'训练内容',status:'已训练',moves:[{name:'平板卧推',phase:'正式',sets:1,
    completedSets:1,reps:5,kg:30}]};
  for(const [type,slotKey,item,plan] of [['用餐','breakfast',review,
    {meal:{slot:'早餐',items:[{name:'米饭',grams:150,foodId:1}]}}],['训练','training',
    {id,date,version:3,state:'待确认',analysis:strength,volumeKg:150,collision:false},
    {movements:[{name:'卧推',sets:1,reps:5}]}]]){
    for(const adopted of [true,false]){
      const f=fixture();
      f.rows=[item];
      f.tasks=[{id:'slot_'+slotKey,type,status:'待办',slotKey,slotStatus:'planned',start:'08:00'}];
      if(adopted)f.tasks.push({id:'actual-plan',type,status:'待办',...plan});
      const view=(await f.adapter.list()).items[0];
      assert.equal(view.canRecord,true);
      await f.adapter.resolve(view,record);
      // The fake host deliberately declines any outbound resolve request.
      assert.equal(f.writes.length,adopted?0:1);
    }
  }
});
