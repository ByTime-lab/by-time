import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async({js,send,view,wait,click,fill,language,shot,url})=>{
  await view(390,844);
  await send('Page.navigate',{url});
  const visible=q=>js("!!document.querySelector("+JSON.stringify(q)+")?.getClientRects().length");
  const text=q=>js("document.querySelector("+JSON.stringify(q)+")?.innerText||''");
  const state=()=>js("fetch('/api/state?mode=demo').then(r=>r.json()).then(s=>({day:s.today,agenda:s.agenda,focus:s.focus,rows:s.workouts.filter(w=>w.date===s.today)}))");
  const start='[data-current-task=training] [data-task-do=execute]';
  const pick='[data-daily-item="training"] [data-task-do=select]';
  const act=a=>'[data-focus-do="'+a+'"]';
  const done='[data-focus-complete]';
  const see=q=>wait(()=>visible(q),'缺少 '+q);
  async function press(q){
    await wait(()=>js("!!document.querySelector("+JSON.stringify(q+':enabled')+")?.getClientRects().length"),'未启用 '+q);
    const point=await js(`(()=>{
      const el=document.querySelector(${JSON.stringify(q)});
      el.scrollIntoView({block:'center',behavior:'instant'});
      const b=el.getBoundingClientRect();
      const x=b.x+b.width/2,y=b.y+b.height/2;
      return el.contains(document.elementFromPoint(x,y))?{x,y}:null;
    })()`);
    assert.ok(point,'按钮被遮挡 '+q);
    for(const type of ['mousePressed','mouseReleased'])
      await send('Input.dispatchMouseEvent',{type,...point,button:'left',clickCount:1});
  }
  const noOverflow=async()=>assert.ok(await js("Array.from(document.querySelectorAll('dialog,.fx-dialog-body,dialog form')).every(x=>x.scrollWidth<=x.clientWidth+1)"));
  const next=async(i,total)=>{
    await see(done);
    await wait(async()=>(await text('.focus-exercise strong')).includes(i+' / '+total),'组号未刷新');
  };
  await see(pick);await click(pick);await click(start);
  await next(1,3);await see('[data-focus-time]');
  for(let i=1;i<=3;i++){
    await click(done);await see(act('skip'));await click(act('skip'));
    await next(i===3?1:i+1,i===3?6:3);
  }
  await click(done);await see(act('skip'));
  const rest=(await state()).focus;
  await click(act('extend'));
  await wait(async()=>(await state()).focus.restUntil===rest.restUntil+15,'没有延长休息');
  await click('dialog [data-close]');await send('Page.reload');
  await see(start);await click(start);await see(act('skip'));
  assert.equal((await state()).focus.restUntil,rest.restUntil+15);
  await click(act('skip'));await next(2,6);
  await press(act('miss'));await see('#focus-success');
  assert.equal(await js("document.querySelector('#focus-success').value"),'');
  await fill('#focus-success','4');await fill('#focus-misses','1');
  await fill('#focus-effort','9.5');await fill('#focus-reserve','0');
  await noOverflow();await language('逐组失败');await shot('agent-partial-390');
  await press('[data-focus-save]');await see(act('skip'));
  const after=await state(),second=after.rows.find(w=>w.failedReps);
  assert.equal(after.agenda.completed,5);
  assert.deepEqual([second.reps,second.weight,second.volume,second.effort,second.reserve],[4,95,380,9.5,0]);
  await next(3,6);
  assert.match(await text('[data-focus-last]'),/4 次.*未完成 1 次/);
  await shot('agent-rest-390');
  await click(act('correct'));await fill('#focus-weight','92.5');await click('[data-focus-save]');
  await see(act('skip'));await next(3,6);
  const edited=await state();
  assert.equal(edited.focus.restUntil,after.focus.restUntil);
  assert.equal(edited.rows.find(w=>w.id===second.id).volume,370);
  assert.equal(edited.agenda.exercise,after.agenda.exercise);
  await view(320,710);await noOverflow();await shot('agent-resume-320');
  await click(act('shorten'));await see('[data-day-adjust] [name=minutes]');
  await fill('[data-day-adjust] [name=minutes]','12');await click('[data-da-preview]');
  await see('[data-da-apply]');await click('[data-da-apply]');await see('[data-da-undo]');
  assert.equal((await state()).agenda.completed,5);
  assert.equal((await state()).rows.find(w=>w.id===second.id).volume,370);
  await click('dialog [data-close]');await click(start);await see(act('skip'));
  await click(act('skip'));await see(act('miss'));await click(act('miss'));
  await fill('#focus-success','0');await click('[data-focus-save]');await see(act('skip'));
  assert.equal((await state()).agenda.completed,5);
  assert.equal((await state()).rows.filter(w=>w.failed).length,1);
  await press(act('undo'));
  await wait(async()=>!await visible(act('skip'))&&await visible(done)&&!(await state()).rows.some(w=>w.failed),'未撤销失败尝试');
  assert.equal((await state()).rows.filter(w=>w.failed).length,0);
  await noOverflow();await language('一组没有做成');
  // Another window records the next set while the local editor is dirty.
  const other=await state(), id=other.agenda.exercise;
  await fill('#focus-weight','72.5');
  await js(`(async()=>{
    const s=await fetch('/api/state?mode=demo').then(r=>r.json());
    const r=await fetch('/api/workout-step?mode=demo',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({date:s.today,action:'complete',id:s.agenda.exercise,weight:87.5,
        revision:s.workoutRevision,requestId:'other-window-step'})});
    if(!r.ok)throw Error('明细登记失败');
    window.dispatchEvent(new Event('focus'));
  })()`);
  await see(act('reload'));
  assert.equal(await js("document.querySelector('#focus-weight').value"),'72.5');
  assert.equal(await js("document.querySelector('[data-focus-complete]').disabled"),true);
  await click(act('reload'));await see('[data-focus-last]');
  await wait(async()=>/87.5 公斤/.test(await text('[data-focus-last]')),'未重读另一端的实绩');
  assert.equal((await state()).rows.find(w=>w.id===id).weight,87.5);
  assert.equal((await state()).agenda.completed,6);
  console.log('专注训练中途重开、剩余休息、上一组实绩、失败、更正、仅改余组与撤销通过。');
},{agentDemo:true});
