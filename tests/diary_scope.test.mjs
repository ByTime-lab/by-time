// In-memory capabilities and deliberately inconsistent replies, never a real account.
import assert from 'node:assert/strict';
import test from 'node:test';
import {diarySession} from '../integrations/chatgpt/diary-client.mjs';

const day='2021-09-12';
const tools=['bytime_connect','bytime_history','bytime_step'];
function fixture(change=()=>{},daily={date:day,version:2,workouts:[]}) {
  const access={account:'test-a',generation:1,tools:tools.slice(),write:new Set(['bytime_step'])};
  const calls=[];
  const s=diarySession({getAccess:()=>access,invoke(name){
    calls.push(name);
    if(name==='bytime_connect'){
      change(access);
      return {diaryConnected:true,today:day,timezone:'Asia/Shanghai'};
    }
    if(name==='bytime_history')return {from:day,to:day,daily:[daily],truncated:false};
    return {ok:true};
  }});
  return {s,calls,access};
}
test('读取时原地改档、删除身份、拼接工具或撤权均中止',async()=>{
  for(const change of [
    a=>{a.account='test-b'},a=>{delete a.account},a=>{a.tools=a.tools.join(' ')},
    a=>{a.authorized='false'},a=>{a.allowed=false},a=>{a.revoked=true},a=>{a.generation++}
  ]){
    const {s,calls}=fixture(change);
    await assert.rejects(s.connect(),{code:'authorization'});
    assert.deepEqual(calls,['bytime_connect']);
  }
});
test('作用域只允许缩小，宿主临时提权或伪造集合不能使已有请求可写',async()=>{
  const {s,access,calls}=fixture();
  await s.connect();
  access.tools.push('bytime_correct');access.write.add('bytime_correct');
  await assert.rejects(s.call('correct',{},true));
  access.write={has:()=>true};
  await assert.rejects(s.call('step',{},true),{code:'authorization'});
  assert.deepEqual(calls,['bytime_connect']);
});
test('重用对象的嵌套日记拒绝其他档案、字符串授权标记、截断或过期',async()=>{
  for(const conflict of [{account:'test-b'},{authorized:'false'},{stale:true},{truncated:true},{expired:true}])
    for(const key of ['tasks','meals','workouts','recovery','nutrition','training']){
      const row={id:'test-row',...conflict};
      const d={date:day,version:1,[key]:['tasks','meals','workouts'].includes(key)?[row]:row};
      const {s}=fixture(undefined,d);
      await s.connect();
      await assert.rejects(s.call('history',{end:day,days:1,details:true}));
    }
});
test('从请求到返回始终绑定原始账号，水位必须来自同一授权',async()=>{
  const {s}=fixture();
  await s.connect();
  s.assertScope({subject:'fixture-1'});
  assert.throws(()=>s.assertScope({subject:'fixture-2'}),{code:'authorization'});
  assert.throws(()=>s.assertScope({account:'test-b'}),{code:'authorization'});
  assert.throws(()=>s.assertScope({unsynced:true}),{code:'conflict'});
});

test('写入前失去任一已读取数据的授权时不再调用写工具',async()=>{
  const {s,calls,access}=fixture();
  await s.connect();
  await s.call('history',{end:day,days:1,details:true});
  access.tools.splice(access.tools.indexOf('bytime_history'),1);
  await assert.rejects(s.call('step',{},true),{code:'authorization'});
  assert.deepEqual(calls,['bytime_connect','bytime_history']);
});

test('撤权后恢复开关不能复活旧草案，换发授权仍能使用',async()=>{
  const {s,calls,access}=fixture();
  await s.connect();
  access.revoked=true;
  await assert.rejects(s.call('step',{},true),{code:'authorization'});
  access.revoked=false;
  await assert.rejects(s.connect(),{code:'authorization'});
  const host={getAccess:()=>access,invoke:()=>({diaryConnected:true,today:day,timezone:'Asia/Shanghai'})};
  assert.throws(()=>diarySession(host),{code:'authorization'});
  access.generation++;
  assert.equal(await diarySession(host).connect(),day);
  access.generation--;
  assert.throws(()=>diarySession(host),{code:'authorization'});
  assert.deepEqual(calls,['bytime_connect']);
});

test('工具抛出的异常对象不会被反射、读取或转交到界面',async()=>{
  let touched=false;
  const issue=()=>{touched=true;throw Error('synthetic')};
  const access={generation:1,tools};
  const s=diarySession({getAccess:()=>access,invoke:()=>{
    throw new Proxy({},{get:issue,getPrototypeOf:issue,getOwnPropertyDescriptor:issue});
  }});
  await assert.rejects(s.connect(),{code:'failed'});
  assert.equal(touched,false);
});

test('复制后检查完整回包，包括统计、营养、分析与子结构',async()=>{
  for(const tool of ['history','nutrition','analyses','next_plan','estimate_meal']){
    for(const invalid of [
      {account:'test-b'}, {subject:'test-b'}, {diaryConnected:false}, {revoked:true},
      {stale:true}, {partial:true}, Object.assign([],{summary:'synthetic'}), new Array(3), new Set(['extra'])
    ]){
      const access={account:'test-a',subject:'test-a',tools:['bytime_'+tool]};
      const s=diarySession({getAccess:()=>access,invoke:()=>({structuredContent:{result:{detail:[invalid]}}})});
      await assert.rejects(s.call(tool),e=>['authorization','conflict'].includes(e.code));
    }
  }
});
test('循环、跨日的返回内容不得交由日记使用',async()=>{
  const cyclic={};cyclic.next=cyclic;
  for(const dayView of [{date:day,result:cyclic},{date:day,meals:[{date:'2021-09-13'}]}]){
    const {s}=fixture(undefined,dayView);
    await assert.rejects(s.call('history'),{code:'conflict'});
  }
});
