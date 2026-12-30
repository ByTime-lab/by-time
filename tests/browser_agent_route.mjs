// Exercise the disposable demo from a clean browser, without profile initialization scripts.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async({js,send,url,wait,view,fill,shot,language,confirmOnce})=>{
  await view(1360,950);
  await send('Page.navigate',{url});
  const see=selector=>js(`!!document.querySelector(${JSON.stringify(selector)})?.getClientRects().length`);
  const text=q=>js(`document.querySelector(${JSON.stringify(q)})?.innerText||''`);
  const value=q=>js(`document.querySelector(${JSON.stringify(q)})?.value`);
  const shown=q=>wait(()=>see(q),'找不到 '+q,6000);
  const match=(q,pat)=>wait(async()=>pat.test(await text(q)),'内容未刷新 '+q+' '+pat);
  async function press(q){
    await wait(()=>js(`!!Array.from(document.querySelectorAll(${JSON.stringify(q)})).find(b=>b.getClientRects().length&&!b.disabled&&!b.closest('[inert]'))`),'按钮不可用 '+q,5000);
    const p=await js(`(()=>{
      const b=Array.from(document.querySelectorAll(${JSON.stringify(q)})).find(b=>b.getClientRects().length&&!b.disabled&&!b.closest('[inert]'));
      b.scrollIntoView({block:'center',behavior:'instant'});
      const box=b.getBoundingClientRect(),x=box.x+box.width/2,y=box.y+box.height/2;
      return b.contains(document.elementFromPoint(x,y))?{x,y}:null;
    })()`);
    assert.ok(p,'遮挡 '+q);
    for(const type of ['mousePressed','mouseReleased'])await send('Input.dispatchMouseEvent',{type,...p,button:'left',clickCount:1});
  }
  const state=()=>js(`fetch('/api/state?mode=demo').then(r=>r.json()).then(s=>({
    mode:s.mode,day:s.today,sleep:s.metrics.find(m=>m.date===s.today)?.sleep??null,
    clock:s.schedule.clock,minutes:s.schedule.minutes,b:s.energyDay.budget,
    lunch:s.meals.filter(m=>m.date===s.today&&m.name==='午餐').map(m=>m.id),
    rows:s.workouts.filter(w=>w.date===s.today),agenda:s.agenda
  }))`);
  const pick='[data-daily-item=training] [data-task-do=select]';
  await shown(pick);
  assert.equal(await see('dialog[open]'),false,'首次进入临时体验不应被个人引导遮挡');
  await shown('[data-disposable]');
  for(const path of ['/api/state?mode=personal','/api/diary/status','/diary.html','/api/food-vision','/api/training-planner/model-preview'])
    assert.equal(await js(`fetch(${JSON.stringify(path)}).then(r=>r.status)`),403,path);
  await js("localStorage.setItem('bytime-mode','personal')");
  await send('Page.reload');
  await shown(pick);
  assert.equal(await js("localStorage.getItem('bytime-mode')"),'personal');
  assert.equal(await js("localStorage.getItem('bytime-training-intro-v1')"),null);
  const before=await state();
  assert.deepEqual([before.mode,before.clock,before.minutes,before.sleep],['demo','18:00',90,null]);
  const initialDay=await js(`fetch('/api/week-agent/preview?mode=demo',{
    method:'POST',headers:{'Content-Type':'application/json'},body:'{}'
  }).then(r=>r.json()).then(w=>w.days[0])`);
  assert.deepEqual([initialDay.date,initialDay.clock,initialDay.minutes,initialDay.conflict],
    [before.day,before.clock,before.minutes,false],'周计划应与今日计划共用演示时间');
  await press(pick);
  await press('[data-task-do=shorten]');
  await press('[data-da-note] summary');
  const note='[data-da-text]',parse='[data-da-parse]',preview='[data-da-preview]';
  const field=k=>'[data-day-adjust] [name="'+k+'"]';
  await fill(note,'昨晚只睡了 5 个半小时，晚上要开会，今天 19:30 开始只能练 35 分钟，卧推保留，晚饭来得及吗？');
  await press(parse);
  await wait(async()=>await value(field('minutes'))==='35','时长未填好');
  assert.equal(await value(field('sleep')),'5.5');
  assert.equal(await value(field('clock')),'19:30');
  assert.equal(await value(field('keep')),'4');
  await match('[data-da-question]',/会议几点结束/);
  assert.equal(await value(field('meetingEnd')),'');
  assert.equal(await value(note),'');
  await language('填写改期');
  await shot('agent-route-note');
  await view(390,844);
  await language('手机改期');
  await shot('agent-route-ask-390');
  await fill(field('meetingEnd'),'19:15');
  await press(preview);
  await press('[data-da-pick="1"]');
  await press('[data-da-sleep]');
  await press('[data-da-lock]');
  assert.deepEqual(await state(),before);
  await press('[data-da-apply]');
  await shown('[data-da-undo]');
  const arranged=await state();
  assert.deepEqual([arranged.clock,arranged.minutes,arranged.sleep],['19:30',35,5.5]);
  assert.deepEqual(arranged.rows.map(w=>w.sets),[3,3,2,1]);
  await press('[data-da-done]');
  await press('[data-daily-item=lunch] [data-task-do=select]');
  await press('[data-current-task=lunch] [data-task-do=execute]');
  const card='[data-menu=lunch] ';
  if(!await see(card+'[data-menu-half="0"]'))await press(card+'summary');
  await press(card+'[data-menu-half="0"]');
  await match(card+'[data-menu-preview]',/349 千卡/);
  confirmOnce(/确认已吃过 .*349 千卡.*午餐/);
  await press(card+'[data-menu-action=eat]');
  await match('.nut-kcal',/860\.4/);
  const lunch=await state();
  assert.equal(lunch.lunch.length,1);
  await press('[data-receipt=close]');
  const change=async()=>{
    const id=lunch.lunch[0];
    await press('[data-n-source="'+id+'"]');
    await press('[data-rv-row="'+id+'"] [data-n-portion="0"]');
    await shown('dialog [data-items] [data-grams]');
    await fill('dialog [data-items] [data-grams]',150);
    await fill('dialog [data-dish-amount-source="0"]','weighed');
    await match('.meal-day-preview summary',/918\.4 千卡/);
    await press('dialog button[type=submit]');
    await match('.nut-kcal',/918\.4/);
    const s=await state();
    assert.deepEqual(s.lunch,lunch.lunch);
    assert.deepEqual([s.b.actual.kcal,s.b.reserved.kcal,s.b.available.kcal],[918.4,474,807.6]);
    assert.equal(s.minutes,35);
  };
  await change();
  await press('[data-receipt=undo]');
  await match('.nut-kcal',/860\.4/);
  assert.deepEqual((await state()).lunch,lunch.lunch);
  await change();
  await press('[data-receipt=close]');
  for(const span of [7,28]){
    await press('[data-n-span="'+span+'"]');
    await match('.nut-kcal',/918\.4/);
  }
  await send('Page.navigate',{url:url+'/#home'});
  await shown(pick);
  await press(pick);
  const start='[data-current-task=training] [data-task-do=execute]';
  const done='[data-focus-complete]',skip='[data-focus-do=skip]';
  await press(start);
  for(let i=1;i<=4;i++){
    await press(done);
    await press(skip);
    await shown(done);
  }
  await match('.focus-exercise strong',/2 \/ 3/);
  await press('[data-focus-do=miss]');
  await fill('#focus-success','4');await fill('#focus-misses','1');
  await press('[data-focus-save]');
  await shown(skip);
  assert.equal((await state()).agenda.completed,5);
  await press('[data-focus-do=shorten]');
  await shown(field('minutes'));
  await press('[data-da-note] summary');
  await fill(note,'剩下最多十二分钟');
  await press(parse);
  await wait(async()=>await value(field('minutes'))==='12','没有提取剩余时间');
  await press(preview);
  await press('[data-da-apply]');
  await shown('[data-da-undo]');
  const trimmed=await state();
  assert.equal(trimmed.agenda.completed,5);
  assert.equal(trimmed.rows.reduce((n,r)=>n+r.sets,0),7);
  await send('Page.reload');
  await shown(start);
  await press(start);
  await match('.focus-exercise strong',/3 \/ 3/);
  await match('[data-focus-last]',/4 次.*未完成 1 次/);
  await language('跨阶段续练');
  await shot('agent-route-resume-390');
  if(await see(skip))await press(skip);
  await press(done);
  await press(skip);
  await press(done);
  await wait(async()=>(await state()).agenda.completed===7,'没有完成最后一组');
  await view(1360,960);
  await send('Page.reload');
  await shown(pick);
  const end=await state();
  assert.equal(end.rows.reduce((n,r)=>n+r.volume,0),1730);
  assert.equal(end.rows.filter(r=>r.phase==='warmup').reduce((n,r)=>n+r.volume,0),0);
  assert.equal(end.rows.find(r=>r.exerciseId===9).volume,400);
  assert.deepEqual(end.lunch,lunch.lunch);
  assert.equal(end.b.actual.kcal,918.4);
  await match('[data-current-task=dinner]',/已摄入 918\.4 千卡/);
  await language('完整演示结束');
  await shot('agent-route-done');
  await press('#desktop-nav a[href="#training"]');
  await press('[data-bt-tab=records]');
  const diary='.bt-selected-day .bt-numbers';
  await shown(diary);
  await shown(`[data-bt-day="${end.day}"][aria-pressed=true]`);
  await match(diary,/完成组数\s*7\s*组/);
  await match(diary,/负重训练量\s*1,730\s*公斤/);
  await js(`document.querySelector('.bt-selected-day').scrollIntoView({block:'center',behavior:'instant'})`);
  await language('当日训练日记');
  await shot('agent-route-diary');
  await press('[data-bt-open-history]');
  const result='[data-nt-history-result]';
  await shown(result+' [data-nt-query-done=last]');
  const history=k=>'[data-nt-history-form] [name="'+k+'"]';
  await fill(history('exerciseId'),4);
  await fill(history('weight'),95);
  await fill(history('sets'),3);
  await fill(history('reps'),5);
  await press('[data-nt-query=complete]');
  await shown(result+' [data-nt-query-done=complete]');
  const past=new Date(Date.parse(end.day+'T12:00:00Z')-7*86400000).toISOString().slice(0,10);
  assert.equal(await js("document.querySelector('[data-nt-session-date]').dateTime"),past);
  await language('完整卧推历史');
  await shot('agent-route-history');
  await press(result+' [data-nt-match] [data-nt-source]');
  await shown('[data-set-list] [data-set-field=weight]');
  assert.equal(await value('[data-workout-sets] [name=date]'),past);
  assert.equal(await value('[data-set-list] [data-set-field=weight]'),'95');
  assert.equal(await js("document.querySelectorAll('[data-set-list] [data-set-field=weight]').length"),3);
  await shot('agent-route-source');
  console.log('无预设的一次性档案通过改期、实吃、纠正、撤销、重读、失败组、缩短及同日续练。');
},{onboarding:true,agentDemo:true});
