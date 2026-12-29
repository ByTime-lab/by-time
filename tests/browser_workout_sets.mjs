import assert from 'node:assert/strict';
import { runBrowser } from './browser.mjs';

await runBrowser(async ({js,send,url,view,click,wait,fill,submit,language,shot})=>{
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"try{localStorage.setItem('bytime-mode','personal')}catch{}"});
  await view(360,820);
  await send('Page.navigate',{url});
  const request=(path,method='GET',data)=>js(`fetch(${JSON.stringify('/api/'+path+(path.includes('?')?'&':'?')+'mode=personal')},${JSON.stringify({
    method,headers:{'Content-Type':'application/json'},...(data?{body:JSON.stringify(data)}:{})
  })}).then(async r=>{const body=await r.json();if(!r.ok)throw Error(body.error);return body})`);
  const state=await request('state'),today=state.today;
  const offset=day=>new Date(Date.parse(today+'T00:00:00Z')+day*86400000).toISOString().slice(0,10);
  const ex=state.exercises.find(row=>row.name==='杠铃深蹲').id;
  const day=offset(-4);
  const record=(date,weight,reps,sets,phase,completedSets)=>request('workouts','POST',{date,exerciseId:ex,weight,reps,sets,phase,completedSets});
  await record(offset(-10),100,8,3,'work',3);
  await record(day,20,8,1,'warmup',1);
  await record(day,40,5,1,'warmup',1);
  await record(day,60,5,2,'work',2);
  await record(today,75,6,2,'work',0);

  const prior=await request(`workout-sets?exerciseId=${ex}&date=${offset(-1)}&kind=record`);
  assert.equal(prior.source,'history');
  assert.deepEqual(prior.rows.map(row=>row.weight),[20,40,60,60]);
  await send('Page.reload');
  await wait(()=>js('!!document.querySelector(".training-card")'),'首页未打开');
  await click('.training-card [data-action=library]');
  await click(`[data-bt-exercise="${ex}"]`);

  const rows='dialog [data-workout-set]';
  const row=(i)=>rows+`:nth-child(${i})`;
  const field=(i,key)=>row(i)+` [data-set-field=${key}]`;
  const values=key=>js(`Array.from(document.querySelectorAll(${JSON.stringify(rows+' [data-set-field='+key+']')}),field=>Number(field.value))`);
  const labels=()=>js(`Array.from(document.querySelectorAll(${JSON.stringify(rows+' [data-set-phase]')}),label=>label.selectedOptions[0].textContent.trim())`);
  await wait(()=>js(`document.querySelectorAll(${JSON.stringify(rows)}).length===4`),'应按计划预填正式组并参考上次热身');
  assert.deepEqual(await values('weight'),[20,40,75,75]);
  assert.deepEqual(await values('reps'),[8,5,6,6]);
  assert.match(await js('document.querySelector("dialog [data-set-source]").textContent'),/计划/);
  assert.match((await labels())[0],/热身/);
  assert.match((await labels())[2],/正式/);
  await language('逐组训练记录');
  await shot('workout-sets-mobile');

  await click('dialog [data-set-add]');
  await wait(()=>js(`document.querySelectorAll(${JSON.stringify(rows)}).length===5`),'新增训练组没有显示');
  await fill(field(5,'weight'),'72.5');
  await fill(field(5,'reps'),'7');
  await click(row(5)+' [data-set-more]');
  await fill(field(5,'notes'),'回退组');
  await fill(field(1,'phaseOverride'),'work');
  await wait(async()=>/正式/.test((await labels())[0]),'手动组别没有生效');
  for(let i=1;i<=5;i++){
    const completion=field(i,'done');
    if(!await js(`document.querySelector(${JSON.stringify(completion)}).checked`))await click(completion);
  }
  await submit();
  await wait(async()=>(await request('workouts?date='+today)).items.filter(row=>row.exerciseId===ex).length===5,'保存后同动作应只有五条逐组记录');
  const saved=(await request('workouts?date='+today)).items.filter(row=>row.exerciseId===ex)
    .sort((a,b)=>a.setIndex-b.setIndex);
  assert.equal(new Set(saved.map(row=>row.setGroup)).size,1);
  assert.deepEqual(saved.map(row=>[row.weight,row.reps,row.phase,row.sets,row.completedSets]),[
    [20,8,'work',1,1],[40,5,'warmup',1,1],[75,6,'work',1,1],[75,6,'work',1,1],[72.5,7,'work',1,1]
  ]);
  assert.equal(saved[4].notes,'回退组');
  assert.equal(saved[1].volume,0,'热身组不能计入正式训练量');
  assert.equal(saved[4].volume,507.5);

  await click('#mobile-nav [href="#training"]');
  await wait(()=>js('!!document.querySelector(".bt-selected-day")'),'训练日历未显示');
  assert.match(await js('document.querySelector(".bt-selected-day").textContent'),/杠铃深蹲/);
  await record(today,65,5,3,'work',0);
  await send('Page.reload');
  const visible=selector=>js(`!!document.querySelector(${JSON.stringify(selector)})?.getClientRects().length`);
  await wait(()=>visible('[data-bt=focus]'),'未提供开始训练');
  await click('[data-bt=focus]');
  const complete='dialog [data-focus-complete]';
  await wait(()=>visible(complete),'未进入专注训练');
  await click('dialog [data-bt-motion-player]');
  const completed=async()=>(await request('state')).agenda.completed;
  assert.equal(await completed(),5,'进入训练或示范不可增加组数');
  await js(`document.querySelector('[data-focus-complete]').click();document.querySelector('[data-focus-complete]')?.click()`);
  await wait(()=>visible('[role=timer]'),'未显示休息计时');
  assert.equal(await completed(),6,'连续点击多记了一组');
  await send('Page.reload');
  await wait(()=>visible('[data-action=next-training]'),'未恢复页面');
  await click('[data-action=next-training]');
  await wait(()=>visible('[data-nt-start]'),'未能继续当天训练');
  await click('[data-nt-start]');
  await wait(()=>visible(complete),'未恢复专注训练');
  await wait(()=>visible('[data-focus-do=skip]'),'重开后丢了正在进行的组间休息');
  assert.equal(await js("document.querySelector('[data-focus-complete]').disabled"),true);
  await click('[data-focus-do=skip]');
  await wait(async()=>!await visible('[data-focus-do=skip]'),'跳过后没有恢复');
  assert.match(await js(`document.querySelector('.focus-exercise strong').textContent`),/2 \/ 3/);
  await click('dialog [data-delta="2.5"]');
  await shot('focus-adjust');
  await click(complete);
  await wait(()=>visible('[role=timer]'),'调整后未进入休息');
  await click('[data-focus-do=skip]');
  await click('[data-focus-do=undo]');
  await wait(async()=>await completed()===6,'未撤销单组');
  await wait(()=>visible(complete),'未刷新动作');
  await click('[data-focus-do=end]');
  await wait(async()=>!await visible(complete),'未结束训练');
  assert.equal(await completed(),6);
  console.log('通过计划与历史预填、逐组增改和阶段修正、正式训练量及训练日历');
});
