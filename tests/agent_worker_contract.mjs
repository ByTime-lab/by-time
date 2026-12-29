// Optional integration contract. Run explicitly on Node 24 with an authorized
// local build root (argument or BYTIME_WORKER_BUILD). This never starts a
// listener. The driver applies that build's migrations to a new in-memory DB.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {lstatSync,realpathSync,readdirSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {createInterface} from 'node:readline';
import {fileURLToPath} from 'node:url';
import {createDiary,diarySession} from '../integrations/chatgpt/diary-client.mjs';
import {createAnalysis,weighPhotoMeal} from '../integrations/chatgpt/diary-analysis.mjs';
import {createTraining} from '../integrations/chatgpt/diary-training.mjs';
import {createDiaryCheck} from '../integrations/chatgpt/diary-check.mjs';
import {v3Contract} from './worker_v3.mjs';
import {pairContract} from './worker_retarget.mjs';
import {adjustContract} from './worker_adjust.mjs';

const driver=fileURLToPath(new URL('./desktop_site_worker.mjs',import.meta.url));
const yes={confirm:true};
let stage='本地构建检查';
function buildRoot(input){
  const local=p=>p&&!/^(?:[\\/]{2}|[a-z]+:[/\\]{2})|[*?,\0\r\n]/i.test(p);
  assert.ok(local(input)&&local(resolve(input)));
  const cwd=realpathSync(resolve(input));
  assert.ok(local(cwd)&&local(driver));
  for(const name of ['dist','dist/server','drizzle'])assert.ok(lstatSync(join(cwd,name)).isDirectory());
  assert.ok(lstatSync(join(cwd,'dist/server/index.js')).isFile());
  const migrations=readdirSync(join(cwd,'drizzle'),{withFileTypes:true}).filter(f=>f.name.endsWith('.sql'));
  assert.ok(migrations.length>0&&migrations.every(f=>f.isFile()));
  return cwd;
}

// An extra guard against accidental network use by a trusted local build.
// The edge worker is invoked in process using a synthetic Request object.
async function offline(){
  const {registerHooks}=await import('node:module');
  const blocked=()=>{throw new Error('离线测试禁止外部通信')};
  for(const key of ['fetch','WebSocket','EventSource']){
    // Frameworks can install a fetch wrapper, but no call may leave the driver.
    Object.defineProperty(globalThis,key,{get:()=>blocked,set:()=>{},configurable:false});
  }
  const denied=new Set(['net','dns','dgram','tls','http','https','http2','child_process','worker_threads','cluster']);
  registerHooks({resolve(id,ctx,next){
    const builtin=id.replace(/^node:/,'').split('/')[0];
    if(denied.has(builtin)||builtin==='sqlite'&&!ctx.parentURL?.endsWith('/desktop_site_worker.mjs'))blocked();
    return next(id,ctx);
  }});
}
function worker(cwd,adjust=false){
  const preload='await ('+offline.toString()+')()'+(adjust?
    ';const date=new Date(Date.now()+28800000).toISOString().slice(0,10);Date.now=()=>Date.parse(date+"T09:10:00+08:00");':'');
  const child=spawn(process.execPath,['--no-warnings','--permission',
    ...['drizzle','dist/server',driver].map(p=>'--allow-fs-read='+resolve(cwd,p)),
    '--import=data:text/javascript,'+encodeURIComponent(preload),driver],
    {cwd,env:{},windowsHide:true,timeout:60000,stdio:['pipe','pipe','ignore']});
  const exit=new Promise(done=>{child.once('error',()=>done(-1));child.once('close',done)});
  const responses=createInterface({input:child.stdout})[Symbol.asyncIterator]();
  child.stdin.on('error',()=>child.kill());
  let pending=false;
  async function request(message){
    assert.equal(pending,false);
    pending=true;
    try{
      child.stdin.write(JSON.stringify(message)+'\n');
      const line=await responses.next();
      assert.equal(line.done,false);
      const answer=JSON.parse(line.value);
      assert.ok(answer&&!answer.error);
      return answer;
    }finally{pending=false}
  }
  const send=(name,args)=>request({name,args});
  const schemas=async()=>{
    const origin='https://synthetic.example.chatgpt.site';
    const response=await request({url:origin+'/mcp',method:'POST',
      headers:{origin,'content-type':'application/json',accept:'*/*'},
      body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/list',params:{}})});
    assert.equal(response.status,200);
    const list=JSON.parse(Buffer.from(response.data,'base64').toString()).result.tools;
    return Object.fromEntries(list.map(t=>[t.name,t.inputSchema]));
  };
  const automatic=async data=>{
    const origin='https://synthetic.example.chatgpt.site';
    const response=await request({url:origin+'/api/sync/auto',method:'POST',
      headers:{origin,'content-type':'application/json','x-bytime':'automatic'},body:JSON.stringify(data)});
    assert.equal(response.status,200);
    return JSON.parse(Buffer.from(response.data,'base64').toString());
  };
  return {send,automatic,schemas,async close(){child.stdin.end();assert.equal(await exit,0)}};
}

const readable=['connect','history','nutrition','estimate_meal','analyses','next_plan','profile','diet_plan'];
const writable=['save_analysis','resolve_analysis','log_day','update_meals','schedule','step','correct'];
const tool=name=>'bytime_'+name;
function adapter(send,probe=false){
  const names=probe?['connect','history']:[...readable,...writable];
  const access={generation:1,tools:names.map(tool),write:new Set(probe?[]:writable.map(tool))};
  const writes=[];
  let lost=null;
  const host={getAccess:()=>access,async invoke(key,args,grant){
    assert.equal(grant,access);
    assert.ok(access.tools.includes(key));
    const name=key.slice('bytime_'.length);
    if(writable.includes(name)){
      assert.ok(!probe&&access.write.has(key));
      writes.push(name);
    }
    const response=await send(name,args);
    if(lost===name){lost=null;throw new Error('合成回执丢失')}
    return response;
  }};
  return {host,writes,loseReply(name){lost=name}};
}
function status(value,expected){
  assert.equal(value.status,expected);
  return value;
}
const macros=t=>({kcal:t.kcal,protein:t.protein,carbs:t.carbs,fat:t.fat});

async function run({send}){
  const {host,writes,loseReply}=adapter(send);
  const session=diarySession(host),diary=createDiary(host),analysis=createAnalysis(host),training=createTraining(host);
  stage='全新内存日记';
  const date=await session.connect();
  const day=()=>session.day(date);
  const empty=await day();
  assert.equal(empty.version,0);
  assert.deepEqual([empty.meals.length,empty.workouts.length,empty.tasks.length],[0,0,0]);

  stage='食堂称重与分析草稿';
  const weighed=status(await weighPhotoMeal({observed:true,date,time:'11:40',slot:'午餐',
    price:{yuanPerUnit:4,unitGrams:100},plate:{dishes:[{yuan:3.6,parts:[{name:'鸡蛋'}]}]},
    riceMode:'另算',riceGrams:110,reportedProtein:29,basis:['熟重']}),'preview');
  assert.equal(weighed.totalGrams,200);
  const preview=status(await analysis.prepare(weighed.input),'preview');
  assert.equal(writes.length,0);
  assert.notEqual(preview.totals.protein,weighed.reportedProtein);
  const draft=status(await analysis.confirm(preview,yes),'saved');
  assert.equal(draft.recorded,false);
  assert.equal((await day()).meals.length,0);
  stage='单餐确认和断线去重';
  loseReply('resolve_analysis');
  const booked=status(await analysis.resolve(draft.item,{...yes,action:'确认记入'}),'recovered');
  assert.equal(booked.recorded,true);
  assert.deepEqual(booked.knownTotals,preview.totals);
  status(await analysis.prepare(weighed.input),'same');
  status(await analysis.resolve(draft.item,{...yes,action:'确认记入'}),'clarify');
  assert.deepEqual(writes,['save_analysis','resolve_analysis']);

  stage='原餐更正、撤回、重做和日汇总';
  const adjust=()=>diary.said('午餐米饭改为90克');
  const change=status(await adjust(),'saved');
  assert.equal(change.id,booked.recordIds[0]);
  assert.ok(change.totals.kcal<preview.totals.kcal);
  status(await adjust(),'same');
  const rollback=status(await diary.undo(change),'saved');
  assert.deepEqual(rollback.totals,macros(preview.totals));
  const corrected=status(await adjust(),'saved');
  assert.deepEqual(corrected.totals,change.totals);
  assert.equal(corrected.id,change.id);
  const expected=await session.call('estimate_meal',{items:weighed.input.analysis.dish.items.map(i=>
    i.foodId===1?{...i,grams:90}:i)});
  const verifyFood=async()=>{
    const d=await day(),n=await session.call('nutrition',{date,details:true});
    assert.equal(n.version,d.version);
    assert.equal(n.meals.length,1);assert.equal(d.meals.length,1);
    const [m]=d.meals;
    assert.equal(m.id,change.id);assert.equal(n.meals[0].id,m.id);
    assert.equal(m.source,'照片估算');assert.equal(m.time,'11:40');
    assert.deepEqual(m.items.map(i=>[i.foodId,i.grams]),[[3,90],[1,90]]);
    assert.deepEqual(m.totals,expected.totals);
    assert.deepEqual(d.nutrition.totals,expected.totals);
    assert.deepEqual(macros(d.nutrition.totals),corrected.totals);
    for(const [key,total] of Object.entries(m.totals))
      assert.equal(n.dayNutrients.find(x=>x.key===key)?.total,total);
  };
  await verifyFood();

  stage='逐次标记只作视频分析';
  const clip={date,observed:true,analysis:{kind:'动作视频',name:'平板卧推',duration:15,view:'侧面',sampleSeconds:.1,
    reps:[{start:1,bottom:2,rise:2.3,end:3.4},{start:5,bottom:6.1,end:7}],
    marks:[{at:2,label:'最低点',observation:'到达最低点'}],
    context:{sets:3,reps:4,kg:35,pauseGoalSeconds:1.25,pauseResult:'没做到',nextCue:true}}};
  const review=status(await analysis.confirm(await analysis.prepare(clip),yes),'saved');
  assert.equal(review.item.visibleReps,2);assert.equal(review.item.timings[1].up,null);
  assert.equal(review.item.canRecord,false);
  status(await analysis.resolve(review.item,{...yes,action:'确认记入'}),'clarify');
  assert.equal((await day()).workouts.length,0);
  assert.equal((await day()).tasks.length,0);

  stage='基于最新摄入生成、采纳训练方案';
  const prior=writes.length;
  const plan=status(await training.nextPlan({minutes:30,focus:'胸部',fatigue:4}),'preview');
  assert.equal(plan.canAdopt,true);assert.equal(plan.date,date);
  assert.deepEqual(plan.evidence.consumed,corrected.totals);
  const adopt=status(await training.prepare({action:'adopt',plan,start:'16:10',end:'16:40'}),'preview');
  assert.equal(writes.length,prior);
  const accepted=status(await training.confirm(adopt,yes),'saved');
  assert.equal(accepted.completedSets,0);assert.equal(accepted.notification,'unverified');
  const schedule=status(await training.schedule(),'read');
  assert.equal(schedule.tasks.length,1);
  const [task]=schedule.tasks;
  assert.equal(task.id,accepted.ids[0]);assert.equal(task.status,'待办');

  stage='只读提醒候选与改期';
  // The clock and watermark are local test seams. This verifies the read
  // policy only, never a live device, real delivery or an actual Dot grant.
  const reader=adapter(send,true);
  const time=at=>Date.parse(date+'T'+at+':00+08:00');
  let now=time('16:12'),version=accepted.version;
  const checks=createDiaryCheck({...reader.host,getWatermark:()=>({date,version,checkedAt:now,
    primary:'dot',pending:false,muted:false,notified:false})},{now:()=>now});
  const check=async expected=>{
    const r=status(await checks.check(),expected);
    assert.equal(r.dot,'unverified');assert.equal(r.delivery,'unverified');
  };
  await check('disabled');
  status(checks.enable({...yes,window:{start:'08:30',end:'21:00'},quiet:null}),'enabled');
  await check('candidate');await check('duplicate');
  const apply=async q=>status(await training.confirm(status(await training.prepare(q),'preview'),yes),'saved');
  const moved=await apply({action:'reschedule',version,id:task.id,start:'17:20',end:'17:50'});
  version=moved.version;
  await check('settled');
  now=time('17:25');
  await check('candidate');

  stage='按组完成、重复汇报、提醒静默与训练量';
  let count=0,volume=0,last;
  for(const [i,m] of task.movements.entries()){
    for(let set=1;set<=m.sets;set++){
      const actual={name:m.name,sets:1,reps:8,kg:6,rpe:5};
      const step={action:'step',taskId:task.id,movementNumber:i+1,setNumber:set,actual};
      last=await apply(step);
      count++;
      if(!m.phase||m.phase==='正式')volume+=actual.reps*actual.kg;
      version=last.version;
      assert.equal(last.completedSets,count);assert.equal(last.volumeKg,volume);
      status(await training.prepare(step),'same');
      const done=i===task.movements.length-1&&set===m.sets;
      await check(done?'settled':'progress');
    }
  }
  assert.ok(count>=2&&volume>0);
  assert.equal(writes.filter(x=>x==='step').length,count);
  assert.equal(reader.writes.length,0);
  status(checks.disable(),'disabled');await check('disabled');

  stage='训练更正、回退、历史和原始日记交叉核对';
  const changed=await apply({action:'correct',date,id:last.ids[0],version,patch:{reps:5}});
  assert.equal(changed.volumeKg,volume-18);
  const undone=status(await training.undo(changed,yes),'saved');
  assert.equal(undone.volumeKg,volume);
  const after=await day();
  const h=status(await training.history({days:1}),'read');
  assert.equal(h.daily[0].version,after.version);assert.equal(h.completedSets,count);
  assert.equal(h.volumeKg,volume);assert.equal(after.training.volumeKg,volume);
  assert.equal(after.workouts.length,count);assert.equal(after.tasks.length,1);
  assert.equal(after.tasks[0].start,'17:20');assert.equal(after.tasks[0].status,'完成');
  const reviews=status(await analysis.list(),'read');
  assert.equal(reviews.items.length,2);
  assert.equal(reviews.items.find(x=>x.kind==='动作视频')?.state,'仅分析');
  assert.equal(reviews.items.find(x=>x.kind==='餐食照片')?.state,'已记入');
  await verifyFood();
  return count;
}

// This companion can talk only to the isolated worker transport above. It
// exercises the shipping SQLite merge, day and recovery charts and reminders.
function desktop(automatic){
  const fixture=fileURLToPath(new URL('./agent_day_fixture.py',import.meta.url));
  const env=Object.fromEntries(Object.entries(process.env)
    .filter(([name])=>/^(SystemRoot|WINDIR|Path|TMP|TEMP|TMPDIR)$/i.test(name)));
  const launcher=process.platform==='win32'&&process.env.BYTIME_TEST_PY_LAUNCHER==='1';
  const child=spawn(launcher?'py':'python',[...(launcher?['-3']:[]),'-I','-B','-X','utf8',fixture],{
    timeout:65000,env,windowsHide:true,stdio:['pipe','pipe','ignore']});
  const exited=new Promise(done=>{child.once('error',()=>done(-1));child.once('close',done)});
  const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
  child.stdin.on('error',()=>child.kill());
  const put=value=>child.stdin.write(JSON.stringify(value)+'\n');
  return {async open(operation){
    put(operation);
    for(;;){
      const line=await lines.next();
      assert.equal(line.done,false);
      const message=JSON.parse(line.value);
      if(message.failure){
        const safe=['invalid','legacy','holds','conflicts','checkMeals','loop','AssertionError','ValueError','KeyError','TypeError'];
        if(safe.includes(message.failure)&&Number.isInteger(message.line))stage+='（'+message.failure+' 第 '+message.line+' 行）';
        throw Error('本机校验失败');
      }
      if(message.request)put(await automatic(message.request));
      else return message;
    }
  },async close(){child.stdin.end();assert.equal(await exited,0)}};
}

async function integrated({send,automatic}){
  stage='合成日启动';
  const {host,loseReply}=adapter(send);
  const daySession=diarySession(host);
  const day=await daySession.connect(), read=()=>daySession.day(day);
  const diary=createDiary(host),training=createTraining(host),analysis=createAnalysis(host);
  const pc=desktop(automatic);
  const reader=adapter(send,true);
  let clock='12:10',version=0;
  const now=()=>Date.parse(day+'T'+clock+':00+08:00');
  const checker=createDiaryCheck({...reader.host,getWatermark:()=>({date:day,version,
    checkedAt:now(),primary:'dot',pending:false,muted:false,notified:false})},{now});
  const expected={meals:1,kcal:208.8,remaining:1931.2,workouts:0,sets:0,completed:0,
    volume:null,reviews:0,start:null,status:null,reminder:null};
  let prior=0;
  async function verify(label,op='sync',mutated=true){
    stage=label+' · 同步';
    const {view}=await pc.open({op,clock});
    stage=label+' · 日记回读';
    const cloud=await read();
    version=cloud.version;
    const approved=mutated?prior+1:prior;
    const safe=v=>typeof v==='number'||v==null||/^\d{2}:\d{2}$/.test(v)||['done','active','planned','skipped'].includes(v)?v:'未知';
    const check=(key,value,goal)=>{
      stage=label+' · '+key;
      if(value!==goal)console.error('期望与实际',safe(goal),safe(value));
      assert.equal(value,goal);
    };
    check('日记版本',version,approved);
    check('本机版本',view.version,version);
    check('餐数',cloud.meals.length,expected.meals);
    check('热量',cloud.nutrition.totals.kcal,expected.kcal);
    for(const name of ['protein','carbs','fat'])
      check('已知营养 '+name,cloud.nutrition.totals[name],view.known[name]);
    check('日记实绩行数',cloud.workouts.length,expected.completed);
    stage=label+' · 实绩详情';
    if(expected.completed)assert.ok(cloud.training);
    check('日记实绩',cloud.training?.completedSets??0,expected.completed);
    check('训练量',cloud.training?.volumeKg??0,expected.volume??0);
    check('待办总数',cloud.tasks.length,expected.start?1:0);
    if(expected.start)check('训练时间',cloud.tasks[0].start,expected.start);
    for(const [key,val] of Object.entries(expected))check(key,view[key],val);
    stage=label+' · 只读任务';
    const probe=status(await checker.probe(yes),'read');
    check('只读数量',probe.scheduled,expected.start?1:0);
    check('只读完成',probe.completed,expected.status==='done'?1:0);
    assert.equal(probe.dot,'unverified');
    assert.equal(reader.writes.length,0);
    prior=version;
    // This is the fixed synthetic acceptance ledger, never returned identifiers.
    console.log([label,approved,view.version,view.meals,view.kcal,view.remaining,view.workouts,
      view.completed+'/'+view.sets,view.volume??'—',view.reviews,view.start??'—',view.reminder??'—',
      probe.completed+'/'+probe.scheduled].join(' | '));
  }
  try{
    assert.deepEqual(await pc.open({day}),{ready:true});
    assert.equal((await read()).version,0);
    console.log('步骤 | 预期版 | 实际版 | 餐 | 千卡 | 余量 | 训练行 | 完成/总组 | 公斤 | 分析 | 训练 | 下次提醒 | 任务完成/总数');
    stage='午餐';
    const lunch=status(await diary.said('帮我记午饭米饭180克'),'saved');
    await verify('午餐');
    stage='更正原餐';
    loseReply('update_meals');
    const correction=status(await diary.said('午餐米饭其实是135克'),'recovered');
    assert.equal(correction.id,lunch.id);
    expected.kcal=156.6;expected.remaining=1983.4;
    await verify('改米饭');
    status(await diary.said('午餐米饭其实是135克'),'same');
    await verify('重复与余量','sync',false);
    stage='训练预览';
    const plan=status(await training.nextPlan({minutes:30,focus:'胸部',fatigue:4}),'preview');
    assert.equal(plan.evidence.consumed.kcal,expected.kcal);
    const adopt=status(await training.prepare({action:'adopt',plan,start:'16:10',end:'16:40'}),'preview');
    await verify('半小时预览','sync',false);
    stage='采纳计划';
    const accepted=status(await training.confirm(adopt,yes),'saved');
    const {tasks:[task]}=status(await training.schedule(),'read');
    assert.equal(accepted.ids[0],task.id);
    const moves=task.movements;
    Object.assign(expected,{start:'16:10',status:'planned',reminder:'15:55',workouts:moves.length,
      sets:moves.reduce((n,m)=>n+m.sets,0)});
    await verify('采纳');
    clock='15:55';expected.reminder='16:05';
    await verify('仅延提醒','snooze',false);
    const apply=async q=>status(await training.confirm(status(await training.prepare(q),'preview'),yes),'saved');
    clock='15:58';
    await apply({action:'reschedule',version,id:task.id,start:'17:20',end:'17:50'});
    expected.start='17:20';expected.reminder='17:05';
    await verify('改期');
    clock='16:05';
    await verify('关闭旧提醒','dismiss-old',false);
    await verify('桌面重启','restart',false);
    status(checker.enable({...yes,window:{start:'08:30',end:'21:00'},quiet:null}),'enabled');
    clock='16:11';status(await checker.check(),'settled');
    clock='17:05';expected.reminder=null;
    await verify('新提醒受理','claim',false);
    clock='17:22';status(await checker.check(),'candidate');
    for(const [i,m] of moves.entries()){
      for(let n=1;n<=m.sets;n++){
        stage='执行单组';
        const step={action:'step',taskId:task.id,movementNumber:i+1,setNumber:n,
          actual:{name:m.name,sets:1,reps:6,kg:9,rpe:6}};
        const actual=await apply(step);
        expected.completed++;
        expected.workouts+=n===m.sets?0:1;
        if(!m.phase||m.phase==='正式')expected.volume=(expected.volume??0)+54;
        const done=expected.completed===expected.sets;
        expected.status=done?'done':'active';
        assert.equal(actual.completedSets,expected.completed);
        status(await training.prepare(step),'same');
        await verify('实做第'+expected.completed+'组');
        status(await checker.check(),done?'settled':'progress');
      }
    }
    stage='只导入视频标点';
    const clip={date:day,observed:true,analysis:{kind:'动作视频',name:'平板卧推',duration:9,view:'侧面',sampleSeconds:.1,
      reps:[{start:1,bottom:2,rise:2.3,end:3.4},{start:5,bottom:6.1,end:7}],
      marks:[{at:2,label:'最低点',observation:'到达最低点'}]}};
    const review=status(await analysis.confirm(status(await analysis.prepare(clip),'preview'),yes),'saved');
    assert.equal(review.item.visibleReps,2);
    assert.equal(review.item.canRecord,false);
    expected.reviews=1;
    await verify('视频仅分析');
    await verify('完成后重启','restart',false);
    await verify('空闲回读','silent',false);
    status(await checker.check(),'settled');
    return expected.completed;
  }finally{await pc.close()}
}

const root=process.argv[2]??process.env.BYTIME_WORKER_BUILD;
const fullDay=process.argv[3]==="--day";
const agentV3=process.argv[3]==="--v3";
const adjust=process.argv[3]==="--adjust";
const pair=process.argv[3]==="--pair";
if(!root||process.argv.length>(fullDay||agentV3||adjust||pair?4:3)){
  console.error('缺少本机构建。请使用 Node 24，传入授权构建根目录或设置 BYTIME_WORKER_BUILD。');
  process.exitCode=2;
}else{
  try{
    const connection=worker(buildRoot(root),adjust);
    let count;
    try{
      count=adjust?await adjustContract(connection,adapter,desktop,label=>{stage=label}):
        pair?await pairContract(connection,adapter,desktop,label=>{stage=label}):
        agentV3?await v3Contract(connection,adapter,label=>{stage=label}):
        fullDay?await integrated(connection):await run(connection);
    }finally{await connection.close()}
    if(adjust)console.log('当日试排与接续核对通过，共 '+count+' 次合成日回读。未向外发送任何提醒。');
    else if(pair)console.log('跨日更正通过。两日各一餐，核对四项营养、日版本、原餐编号和七天及二十八天趋势，共 '+count+' 次本机回读。');
    else if(agentV3)console.log('对话执行契约通过。已读 '+count+' 项声明，核对计划、餐图、改量、重放和逐组接续。无外部调用。');
    else if(fullDay)console.log('合成日通过。已核对 '+count+' 组实绩、两次重启及空闲回读。未发送通知。');
    else console.log('离线契约通过。已核对一餐、两条分析、'+count+' 组训练及改期前后的只读提醒候选。未验证真实推送。');
  }catch{
    // The worker, assertion details and process errors may contain paths or
    // payloads. Emit only predefined labels, with a non-zero exit status.
    console.error('离线契约失败。请检查'+stage+'。需提供本机已构建的服务入口及迁移目录。');
    process.exitCode=1;
  }
}
