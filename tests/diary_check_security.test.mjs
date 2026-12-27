// Independent offline review. No plugin, network, task, notification or live access.
import test from 'node:test';
import assert from 'node:assert/strict';
import {createDiaryCheck} from '../integrations/chatgpt/diary-check.mjs';

const date = '2022-03-03';
const time = Date.parse(date + 'T11:15:00+08:00');
const task = {id:'current', status:'待办', type:'训练', start:'11:00', end:'12:30',
  movements:[{name:'动作甲', sets:2, reps:4}]};
const consent = {confirm:true, window:{start:'11:00',end:'13:00'}, quiet:null};
const sentinel = '独立测试标记';

function synthetic() {
  const state = {
    day:{date,version:6,tasks:[structuredClone(task)]},
    access:{tools:['bytime_connect','bytime_history'],generation:1},
    connected:{today:date,diaryConnected:true,timezone:'Asia/Shanghai'},
    mark:{primary:'dot',muted:false,pending:false,date,version:6,checkedAt:time,notified:false},
    calls:[],extra:{}
  };
  state.host = {
    getAccess:()=>state.access,
    getWatermark:()=>state.mark,
    invoke:(name,args)=>{
      state.calls.push({name,args});
      if(name==='bytime_connect') {
        state.onConnect?.();
        return state.connected;
      }
      if(name!=='bytime_history')throw Error('只能进行只读核对');
      return {from:date,to:date,daily:[state.day],truncated:false,...state.extra};
    }
  };
  state.agent = createDiaryCheck(state.host,{now:()=>time});
  return state;
}

function inert(result) {
  assert.notEqual(result.status,'candidate');
  assert.notEqual(result.status,'read');
  assert.equal(result.dot,'unverified');
  assert.equal(result.delivery,'unverified');
  assert.equal(Object.hasOwn(result,'action'),false);
  assert.equal(Object.hasOwn(result,'scheduled'),false);
  assert.equal(JSON.stringify(result).includes(sentinel),false);
}

const uncertain = [
  ['日记内部账号不同', s=>{s.connected.account='first';s.day.account='other'}],
  ['日记明细拒绝授权', s=>{s.day.authorized=false}],
  ['日记明细已截断', s=>{s.day.truncated=true}],
  ['错误类型的拒绝授权', s=>{s.extra.authorized='false'}],
  ['跨端标记明确拒绝授权', s=>{s.mark.authorized=false}],
  ['跨端标记来自其他账号', s=>{s.connected.account='first';s.mark.account='other'}],
  ['跨端标记明确失效', s=>{s.mark.stale=true}],
  ['跨端标记明确有未同步项', s=>{s.mark.unsynced=true}],
  ['任务日期不是当天', s=>{s.day.tasks[0].date='2022-03-02'}],
  ['删除标志类型错误', s=>{s.day.tasks[0].deleted='true'}],
  ['读取途中工具清单变成拼接文本', s=>{s.onConnect=()=>{s.access.tools=s.access.tools.join(' ')}}],
  ['读取途中原地切换账号', s=>{s.access.account='first';s.onConnect=()=>{s.access.account='other'}}],
  ['没有实绩却有正式组和总量', s=>{s.day.training={completedSets:0,workSets:2,volumeKg:300}}],
  ['错误关联的已完成组不能归属其他场次', s=>{
    s.day.tasks.push({...task,id:'other',status:'完成'});
    s.day.workouts=[{id:'single',stepKey:'other-3-4',completedSets:1}];
  }],
  ['餐数为零但当天有能量汇总', s=>{
    s.day.tasks=[{id:'lunch',status:'待办',type:'用餐',start:'11:00',end:'12:00',meal:{slot:'午餐'}}];
    s.day.nutrition={completed:false,meals:0,totals:{kcal:450}};
  }]
];

for (const [label,alter] of uncertain) {
  test('异常日记不生成核对建议 · '+label,async()=>{
    const s=synthetic();
    alter(s);
    s.day.note=sentinel;
    s.day.tasks[0].title=sentinel;
    const enabled=s.agent.enable(consent);
    inert(enabled.status==='enabled'?await s.agent.check():enabled);
    assert.ok(s.calls.every(x=>x.name==='bytime_connect'||x.name==='bytime_history'));
    if(s.mark.authorized===false||s.mark.stale||s.mark.unsynced)
      assert.equal(s.calls.some(x=>x.name==='bytime_history'),false);
  });
}

test('日程探测遇到账号混用不能返回任务计数',async()=>{
  const s=synthetic();
  s.connected.accountId='first';
  s.day.accountId='other';
  inert(await s.agent.probe({confirm:true}));
});

test('工具抛出异常对象时不能把原始异常泄露给上游',async()=>{
  for(const name of ['getAccess','invoke','getWatermark']) {
    const s=synthetic();
    s.agent.enable(consent);
    s.host[name]=()=>{throw new Proxy({}, {getPrototypeOf(){throw Error(sentinel)}})};
    let result;
    try {result=await s.agent.check()} catch {assert.fail('工具异常越过了固定错误消息边界')}
    inert(result);
  }
});

test('只有体重或围度不能视作已记录当日睡眠与恢复',async()=>{
  for(const type of ['恢复','就寝']) {
    const s=synthetic();
    s.day.tasks=[{id:'rest',status:'待办',type,start:'11:00',end:'12:00'}];
    s.day.recovery={weightKg:74,waistCm:81};
    assert.equal(s.agent.enable(consent).status,'enabled');
    const result=await s.agent.check();
    assert.equal(result.status,'candidate');
    assert.equal(result.delivery,'unverified');
    assert.equal(result.dot,'unverified');
  }
});

test('任务的自由文本只读且不会进入调用参数或返回结果',async()=>{
  const s=synthetic();
  s.day.note=sentinel;
  s.day.tasks[0].title=sentinel;
  s.day.tasks[0].movements[0].name=sentinel;
  assert.equal(s.agent.enable(consent).status,'enabled');
  const result=await s.agent.check();
  assert.equal(result.status,'candidate');
  assert.equal(result.action,'查看训练安排');
  assert.equal(result.delivery,'unverified');
  assert.equal(result.dot,'unverified');
  assert.equal(JSON.stringify([s.calls,result]).includes(sentinel),false);
  assert.deepEqual(s.calls.map(x=>x.name),['bytime_connect','bytime_history','bytime_history']);
});
