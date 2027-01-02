// In-memory, read-only simulator. No account, real job, delivery or device.
import test from 'node:test';
import assert from 'node:assert/strict';
import {createDiaryCheck} from '../integrations/chatgpt/diary-check.mjs';

const date='2026-06-24';
const ms=Date.parse(date+'T18:05:00+08:00');
const yes={confirm:true},grant={...yes,window:{start:'17:40',end:'20:00'},quiet:null};
const tools=['bytime_connect','bytime_history'];
const sentinel='私有内容不应进入核对结果';
function fixture(){
  const a={
    access:{generation:1,tools:[...tools],accountId:'example'},
    now:ms,calls:[],reads:0,keys:[],
    day:{date,version:3,tasks:[
      {id:'example-a',title:sentinel,taskRevision:'turn-2',type:'训练',start:'18:00',end:'18:30',status:'待办'},
      {id:'example-b',type:'用餐',status:'完成'},
      {id:'example-c',type:'其他',status:'已删除'},
      {id:'example-d',type:'训练',status:'跳过'}
    ]},
    mark:{date,version:3,checkedAt:ms-12000,primary:'desktop',pending:false,muted:false,notified:false}
  };
  a.host={
    getAccess:()=>a.access,
    async invoke(tool,input){
      a.calls.push({tool,input});
      if(tool===tools[0])return {today:date,timezone:'Asia/Shanghai',diaryConnected:true};
      if(tool!==tools[1])throw Error('只能只读');
      a.onRead?.(++a.reads);
      return {from:date,to:date,daily:a.day?[a.day]:[],truncated:false};
    },
    getWatermark:()=>a.mark
  };
  a.bind=()=>{
    a.mark.primary='dot';
    a.host.getTaskEvidence=(access,key)=>{
      if(access!==a.access)throw Error('授权已更换');
      a.keys.push(key);
      return {...a.mark,...key,...a.overrides};
    };
    assert.equal(a.checker.enable(grant).status,'enabled');
  };
  a.checker=createDiaryCheck(a.host,{now:()=>a.now});
  return a;
}
function privateResult(result){
  assert.ok(Object.isFrozen(result));
  assert.equal(result.dot,'unverified');
  assert.equal(result.delivery,'unverified');
  assert.doesNotMatch(JSON.stringify(result),/example|turn-2|私有内容/);
}
test('宿主清单与已读、定时、发送和送达证据相互独立，默认关闭',async()=>{
  const f=fixture();
  const availability=f.checker.capabilities();
  assert.deepEqual(availability.evidence,{read:'available',schedule:'unverified',send:'unverified',delivery:'unverified'});
  assert.ok(Object.isFrozen(availability.evidence));
  assert.equal((await f.checker.audit()).status,'authorization');
  assert.equal((await f.checker.check()).status,'disabled');
  assert.deepEqual(f.calls,[]);
  f.access.tools.pop();
  assert.equal(f.checker.capabilities().status,'unsupported');
  assert.equal((await f.checker.audit(yes)).status,'unsupported');
  assert.deepEqual(f.calls,[]);
});
test('只读验收双读当日安排，校对总数、完成数和同步年龄，桌面负责不影响查数',async()=>{
  const f=fixture();
  const r=await f.checker.audit(yes);
  privateResult(r);
  assert.equal(r.date,date);
  assert.equal(r.time,'18:05');
  assert.equal(r.scheduled,3);
  assert.equal(r.completed,1);
  assert.equal(r.freshness,'checked');
  assert.equal(r.ageSeconds,12);
  assert.deepEqual(r.evidence,{read:'verified',schedule:'unverified',send:'unverified',delivery:'unverified'});
  assert.deepEqual(f.calls,[{tool:tools[0],input:{}},...[1,2].map(()=>({
    tool:tools[1],input:{end:date,days:1,details:true,category:'日程'}
  }))]);
  assert.equal((await f.checker.check()).status,'disabled');
});
test('缺少跨端证据、空白日或仍有待同步变更时，不能将读取时间当作同步时间',async()=>{
  for(const setup of [f=>delete f.host.getWatermark,f=>{f.day=null;f.mark.version=0},f=>f.mark.pending=true]){
    const f=fixture();setup(f);
    const r=await f.checker.audit(yes);
    assert.equal(r.evidence.read,'verified');
    assert.equal(r.freshness,'unknown');
    assert.equal(r.ageSeconds,undefined);
    assert.equal(r.scheduled,f.day?3:0);
    assert.equal(r.completed,f.day?1:0);
    privateResult(r);
  }
});
test('旧核对、未来时间、其他档案、跨日及双读变更均不得背书',async()=>{
  for(const setup of [
    f=>f.mark.checkedAt=ms-120001,f=>f.mark.checkedAt=ms+1,f=>f.mark.date='2026-06-23',
    f=>f.mark.version=4,f=>f.mark.accountId='other',f=>f.mark.revoked=true,
    f=>f.day.tasks[1].completed=false,
    f=>f.onRead=n=>{if(n===2)f.access.generation++},
    f=>f.onRead=n=>{if(n===2)f.now+=86400000},
    f=>f.onRead=n=>{if(n===2)f.day.tasks[0].id='other'},
    f=>f.onRead=n=>{if(n===2)f.day.tasks[0].taskRevision='turn-3'},
    f=>f.onRead=n=>{if(n===2)f.day.version++}
  ]){
    const f=fixture();setup(f);
    const result=await f.checker.audit(yes);
    privateResult(result);
    assert.ok(['authorization','stale','conflict','unknown'].includes(result.status),result.status);
    assert.equal(result.scheduled,undefined);
    assert.equal(result.completed,undefined);
  }
});
test('两分钟边界与撤销核对时的迟到读取',async()=>{
  const f=fixture();
  f.mark.checkedAt=ms-120000;
  assert.equal((await f.checker.audit(yes)).ageSeconds,120);
  f.onRead=()=>f.checker.disable();
  assert.equal((await f.checker.audit(yes)).status,'disabled');
});
test('收回本次只读确认即停止后续每次读取和数字回显，不取消另行授权的检查',async()=>{
  for(const [method,boundary,historyCalls] of [
    ['probe','connect',0],['probe','history',1],
    ['audit','connect',0],['audit','history',1],['audit','second',2],['audit','watermark',2]
  ]){
    const f=fixture(),once={confirm:true};
    f.bind();
    const invoke=f.host.invoke,mark=f.host.getWatermark;
    f.host.invoke=async(tool,input)=>{
      const value=await invoke(tool,input);
      if(boundary==='connect'&&tool===tools[0]||boundary==='history'&&tool===tools[1]||
          boundary==='second'&&f.calls.length===3)once.confirm=false;
      return value;
    };
    f.host.getWatermark=(...args)=>{
      if(boundary==='watermark')once.confirm=false;
      return mark(...args);
    };
    const out=await f.checker[method](once);
    privateResult(out);
    assert.equal(out.status,'disabled',method+'/'+boundary);
    assert.match(out.message,/会话核对设置未变/);
    assert.equal(f.calls.filter(c=>c.tool===tools[1]).length,historyCalls);
    assert.equal(out.completed,undefined);
    assert.equal(out.scheduled,undefined);
    assert.equal(out.evidence,undefined);
    assert.equal((await f.checker.check()).status,'candidate');
  }
});
test('只读核对开始后退出账号，不显示旧档案的数量或继承会话检查权限',async()=>{
  for(const method of ['probe','audit']){
    const f=fixture();
    f.bind();
    f.onRead=()=>{f.access.generation++};
    const out=await f.checker[method](yes);
    privateResult(out);
    assert.equal(out.status,'authorization');
    assert.equal(out.scheduled,undefined);
    assert.equal(out.completed,undefined);
    assert.equal(out.evidence,undefined);
    assert.equal(f.calls.length,2);
    assert.equal((await f.checker.check()).status,'disabled');
    assert.equal(f.calls.length,2);
  }
});
test('最后一次读取结束到返回统计之间撤回、停用或切换会话时，丢弃已生成结果',async()=>{
  for(const action of ['cancel','disable','logout']){
    const f=fixture(),once={confirm:true};
    f.host.getWatermark=()=>{
      queueMicrotask(()=>{
        if(action==='disable')f.checker.disable();
        else if(action==='logout')f.access.generation++;
        else once.confirm=false;
      });
      return f.mark;
    };
    const out=await f.checker.audit(once);
    assert.equal(out.status,action==='logout'?'authorization':'disabled',action);
    privateResult(out);
    assert.equal(out.completed,undefined);
    assert.equal(out.scheduled,undefined);
    assert.equal(f.calls.length,3);
  }
});
test('午夜后首分钟不能把昨天的回执当作今天的核对',async()=>{
  for(const probe of ['audit','check']){
    const f=fixture();f.bind();
    f.now=Date.parse(date+'T00:00:20+08:00');
    f.mark.checkedAt=f.now-21000;
    f.day.tasks[0].start='00:00';
    f.day.tasks[0].end='00:30';
    f.checker.enable({...grant,window:{start:'23:00',end:'01:00'}});
    const result=await f.checker[probe](yes);
    privateResult(result);
    assert.equal(result.status,'stale');
    assert.equal(result.action,undefined);
    assert.equal(result.completed,undefined);
    f.mark.checkedAt=f.now-20000;
    assert.equal((await f.checker[probe](yes)).status,probe==='audit'?'checked':'candidate');
  }
});
test('有过非空版本的同一天突然读成无版本空日，双读验收不背书两个零',async()=>{
  for(const previous of ['probe','audit']){
    const f=fixture();delete f.host.getWatermark;
    assert.equal((await f.checker[previous](yes)).scheduled,3);
    f.day=null;
    const result=await f.checker.audit(yes);
    privateResult(result);
    assert.equal(result.status,'stale');
    assert.equal(result.scheduled,undefined);
    assert.equal(result.completed,undefined);
  }
});
test('只读数量与提醒核对都拒绝相互矛盾的完成标志',async()=>{
  for(const probe of ['probe','audit','check']){
    const f=fixture();f.bind();
    f.day.tasks[1].completed=false;
    const result=await f.checker[probe](yes);
    privateResult(result);
    assert.equal(result.status,'conflict');
    assert.equal(result.completed,undefined);
    assert.equal(result.action,undefined);
  }
});
test('逐任务模拟器只核对同一任务修订号和同一天，答复无任务编号或内容',async()=>{
  const f=fixture();f.bind();
  const r=await f.checker.check();
  assert.equal(r.status,'candidate');
  privateResult(r);
  assert.deepEqual(f.keys,[{date,version:3,taskId:'example-a',revision:'turn-2'}]);
  assert.ok(Object.isFrozen(f.keys[0]));
  assert.equal((await f.checker.check()).status,'duplicate');
});
test('任务修订更换、改期、缺凭证、已提醒、桌面接管和静音时拒绝旧候选',async()=>{
  for(const [overrides,status] of [
    [{taskId:'other'},'conflict'],[{revision:'turn-1'},'conflict'],[{date:'2026-06-25'},'conflict'],
    [{version:2},'conflict'],[{checkedAt:ms-120001},'stale'],[{accountId:'else'},'authorization'],
    [{primary:'desktop'},'desktop'],[{notified:true},'duplicate'],[{muted:true},'muted'],[{pending:true},'unknown']
  ]){
    const f=fixture();f.bind();f.overrides=overrides;
    const r=await f.checker.check();privateResult(r);
    assert.equal(r.status,status,JSON.stringify(overrides));
    assert.equal(r.action,undefined);
  }
  for(const setup of [f=>delete f.host.getTaskEvidence,f=>delete f.day.tasks[0].taskRevision]){
    const f=fixture();f.bind();setup(f);
    assert.equal((await f.checker.check()).status,'unknown');
  }
});
test('逐任务核对期间换账号、撤权或过期，不能沿用之前的候选',async()=>{
  for(const change of [f=>f.access.generation++,f=>f.access.revoked=true,f=>f.now+=3600000,f=>f.mark.primary='desktop']){
    const f=fixture();f.bind();
    const original=f.host.getTaskEvidence;
    f.host.getTaskEvidence=(a,key)=>{const r=original(a,key);change(f);return r};
    const r=await f.checker.check();
    assert.ok(['authorization','timeout','stale','desktop'].includes(r.status),r.status);
    assert.equal(r.action,undefined);
  }
});
