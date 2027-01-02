import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

// Use a synthetic cross-device handshake in the test page only. The workout
// endpoint's real link/version checks are covered by the SQLite bridge suite.
await runBrowser(async({js,send,view,wait,click,fill,language,shot,url})=>{
  await view(390,844);
  await send('Page.navigate',{url});
  await wait(()=>js('!!window.ByTimeFocus&&!!document.querySelector("[data-daily-item=training]")'),'应用未就绪');
  const show=(canRetry,feedback=false)=>js(`(async()=>{
    const s=await fetch('/api/state?mode=demo').then(r=>r.json());
    const row=s.workouts.find(w=>w.date===s.today&&w.id===s.agenda.exercise);
    Object.assign(row,{sets:1,weight:92.5,reps:4,completedSets:0,phase:'work',flowPosition:1,flowSize:1});
    s.agenda.items.find(i=>i.key==='training').status='active';
    s.focus={startedAt:Date.now()/1000-60,restUntil:0,version:1};
    s.retryChoices=[{id:row.id,failedId:725,setNumber:4,movementNumber:1,canRetry:${canRetry}}];
    if(${feedback}){
      s.retryChoices=[];
      s.retryFeedback=[{id:row.id,canUndo:${canRetry}}];
      s.focus.lastId=row.id;
      row.done=true;row.completedSets=1;
      s.agenda.exercise=null;
    }
    window.retryFixture=s;
    window.attempts=[];
    await window.ByTimeFocus.open({mode:s.mode,state:s,refresh:async()=>s,
      api:async(route,opts)=>{
        if(route==='state')return window.retryFixture;
        if(route!=='workout-step')throw Error('非预期请求');
        const payload=JSON.parse(opts.body);
        window.attempts.push(payload);
        s.retryChoices=[];s.agenda.exercise=null;
        const {id,date,action,requestId}=payload;
        return {id,sourceId:id,date,action,requestId,ok:true,alreadySaved:false};
      }});
    return row.id;
  })()`);
  const retry='[data-focus-retry]';
  const visible=selector=>js('Boolean(document.querySelector('+JSON.stringify(selector)+')?.getClientRects().length)');
  const close=()=>click('dialog [data-close]');
  const check=async()=>{
    assert.equal(await visible('[data-focus-complete]'),false);
    assert.equal(await visible('[data-focus-do=replace]'),false);
    assert.equal(await visible('[data-focus-do=miss]'),false);
    assert.equal(await js('window.attempts.length'),0);
    assert.equal(await js('document.querySelector("dialog").scrollWidth<=document.querySelector("dialog").clientWidth+1'),true);
  };
  const id=await show(true);
  assert.ok(await visible(retry),'明确的重试入口未显示');
  await check();await language('指定失败组');
  await fill('dialog input[name=weight]','90');
  await js("document.querySelector('dialog form').requestSubmit()");
  await check();
  await shot('agent-retry-390');
  await click(retry);
  await wait(()=>js('window.attempts.length===1'),'未发送重试');
  const [one]=await js('window.attempts');
  assert.equal(one.retryOf,725);assert.equal(one.action,'complete');
  assert.equal(one.id,id);assert.equal(one.weight,90);assert.equal(one.reps,4);
  await close();
  await view(320,760);await show(false);
  await check();assert.equal(await visible(retry),false);
  assert.match(await js('document.querySelector("dialog").innerText'),/原日记/);
  await language('需先核对原日记');await shot('agent-retry-320');await close();
  await show(true);
  await fill('dialog input[name=weight]','85');
  await js('window.retryFixture={...window.retryFixture,retryChoices:[]};window.dispatchEvent(new Event("focus"))');
  await wait(()=>visible('[data-focus-do=reload]'),'另一端更新后未冻结旧重试表单');
  assert.equal(await js("document.querySelector('[data-focus-retry]').disabled"),true);
  await check();
  await close();
  for(const canUndo of [false,true]){
    await show(canUndo,true);
    assert.equal(await visible('[data-focus-do=undo]'),canUndo);
    assert.equal(await visible('[data-focus-do=correct]'),false);
    if(!canUndo)assert.match(await js('document.querySelector("dialog").innerText'),/原日记/);
    await close();
  }
  // The second set was re-entered after the third. The fourth is still
  // next, while a correction must target the just-added second set.
  const resumed=(lastId,pending=false)=>js(`(async()=>{
    const s=await fetch('/api/state?mode=demo').then(r=>r.json());
    const original=s.workouts.find(w=>w.date===s.today&&w.id===s.agenda.exercise);
    const row=(id,pos,kg,order,anchor=931)=>({...original,id,weight:kg,flowStart:anchor,flowAnchor:anchor,
      flowMove:1,flowPosition:pos,flowSize:4,sets:1,reps:5,phase:'work',measure:'reps',
      completedSets:order?1:0,done:Boolean(order),historyOrder:order,
      historyPending:pos===2&&${pending},setGroup:undefined,setIndex:undefined});
    s.workouts=[row(931,1,95,1),row(932,3,75,2),row(933,4,70,null),row(934,2,76,3),
                row(935,1,60,4,935)];
    s.agenda.exercise=933;s.agenda.total=4;s.agenda.completed=3;
    s.agenda.items.find(i=>i.key==='training').status='active';
    s.focus={startedAt:Date.now()/1000-60,restUntil:0,version:1,lastId:${lastId}};
    window.attempts=[];
    await window.ByTimeFocus.open({mode:s.mode,state:s,refresh:async()=>s,
      api:async(route,opts)=>{
        if(route==='state')return s;
        if(route!=='workout-step')throw Error('非预期请求');
        const payload=JSON.parse(opts.body);
        window.attempts.push(payload);
        const {id,date,action,requestId}=payload;
        return {id,sourceId:id,date,action,requestId,ok:true,alreadySaved:false};
      }});
    return document.querySelector('[data-focus-last]').innerText;
  })()`);
  await view(390,844);
  const last=await resumed(null);
  assert.match(last,/刚记录/);assert.match(last,/76 公斤/);
  assert.match(await js('document.querySelector("dialog").innerText'),/4 \/ 4/);
  await language('补录第二组');await click('[data-focus-do=correct]');
  await fill('#focus-weight','77');
  await js('document.querySelector("dialog form").requestSubmit()');
  await wait(()=>js('window.attempts.length===1'),'未保存更正');
  assert.equal(await js('window.attempts[0].id'),934);
  await close();
  const active=await resumed(932);
  assert.match(active,/上组/);assert.match(active,/75 公斤/);await close();
  assert.match(await resumed(null,true),/待同步核对/);await close();
  console.log('合成跨端重试入口通过，回车不确认，计数只送一次，暂不支持时只给原日记核对。');
},{agentDemo:true});
