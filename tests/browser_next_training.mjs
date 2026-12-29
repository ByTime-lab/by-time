import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,view,wait,click,fill,submit,language,shot,url})=>{
  await view(1440,950);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal');window.confirm=()=>true"});
  await send('Page.navigate',{url});
  await wait(()=>js('Boolean(window.ByTimeNextTraining)'),'下一练未加载');
  const call=async (route,method='GET',value)=>{
    return js(`(async()=>{
      const response=await fetch(${JSON.stringify('/api/'+route+(route.includes('?')?'&':'?')+'mode=personal')},{
        method:${JSON.stringify(method)},headers:{'Content-Type':'application/json'},
        body:${value===undefined?'undefined':JSON.stringify(JSON.stringify(value))}
      });
      const result=await response.json();
      if(!response.ok)throw Error(result.error||response.status);
      return result;
    })()`);
  };
  const {today}=await call('state');
  const visible=q=>js(`!!document.querySelector(${JSON.stringify(q)})?.getClientRects().length`);
  const text=q=>js(`document.querySelector(${JSON.stringify(q)})?.innerText||''`);
  const read=async()=> (await call('state')).workouts;
  const get=async id=>(await read()).find(w=>w.id===id);
  const {id}=await call('workouts','POST',{exerciseId:1,date:today,sets:8,reps:6,completedSets:2,rest:150,weight:54});
  const second=(await call('workouts','POST',{exerciseId:4,date:today,sets:4,reps:8,completedSets:0,rest:90})).id;
  const concurrent=async completedSets=>{
    const {journalVersion,workoutRevision}=await call('state');
    await call('workouts/'+id,'PUT',{completedSets,journalVersion,workoutRevision});
  };
  const before=await read();
  assert.ok((await get(second)).weightUnknown);
  const enter='[data-action="next-training"]', result='[data-next-training-ready]';
  const row=key=>`[data-nt-key="p${key}"]`;
  const launch=async()=>{
    await click(enter);
    await wait(()=>visible(result),'草案未出现');
  };
  const first=row(id),other=row(second),save='[data-next-training-apply]',status='[data-nt-review]';
  const adjust='[data-nt-adjust]', form='[data-next-training-form]', next='[data-next-training-generate]';
  const field=(q,k)=>q+' [data-nt-field="'+k+'"]';
  const pick=(q,kind)=>click(q+' [data-nt-mode='+kind+']');
  const ready=()=>wait(()=>visible(save+':enabled'),'保存按钮没有通过校验');
  const note='[data-nt-receipt=undo]';
  await launch();
  await click(adjust);
  await click(form+' [data-next-training-mode=text]');
  await fill(form+' [name=description]','主项做完五组，今天只有二十六分钟');
  await click('[data-next-training-parse]');
  await wait(()=>visible(next+':enabled'),'未解析条件');
  await click(next);
  await wait(()=>visible('[data-nt-trust]'),'没有提示口述进度和数据库差异');
  assert.ok(await visible('[data-nt-start]:disabled'));
  assert.match(await text('[data-nt-progress]'),/5 组/);
  await click('[data-nt-trust]');
  await click('[data-nt-info]');
  assert.match(await text('[data-nt-context]'),/暂无餐食/);
  await click('[data-nt-info]');
  await pick(first,'edit');
  assert.equal(await js(`document.querySelectorAll('${first} [data-nt-field]').length`),1);
  await fill(field(first,'sets'),'7');
  await wait(()=>visible(status+'.nt-warning'),'已完成组未受到保护');
  await fill(field(first,'sets'),'3');
  await ready();
  assert.match(await text(status),/剩余 7 组/);
  await pick(other,'edit');
  assert.equal(await js(`document.querySelector('${field(other,'weight')}').value`),'');
  await fill(field(other,'weight'),'0');
  await fill(field(other,'sets'),'3');
  await ready();
  assert.match(await text(status),/剩余 6 组/);
  for(const w of [1440,768,390,320]){
    await view(w,w>600?950:810);
    assert.ok(await js(`[...document.querySelectorAll('dialog[open], .nt-item-head, .nt-edit, .nt-decide, .nt-confirm')]
      .every(e=>!e.getClientRects().length||e.scrollWidth<=e.clientWidth+2)`),'出现横向溢出 '+w);
    if(w===1440||w===390){
      await language('下一练调整');
      await js("document.querySelector('dialog').scrollTop=0");
      await shot('nt-edit-'+w);
    }
  }
  assert.deepEqual(await read(),before,'切换和修改预览不可动账');
  await concurrent(3);
  await click(save);
  await wait(()=>visible('[data-nt-reload]'),'打开草案后新组次未被保护');
  assert.equal((await get(id)).completedSets,3);
  assert.equal((await get(second)).sets,4);
  await click('[data-nt-reload]');
  await wait(()=>visible('[data-nt-trust]'),'刷新后仍需核对新进度');
  await click('[data-nt-trust]');
  await pick(first,'edit');await fill(field(first,'sets'),'3');
  await pick(other,'edit');await fill(field(other,'weight'),'0');await fill(field(other,'sets'),'3');
  await ready();await click(save);
  await wait(async()=>await visible(note) || await visible('[data-nt-reload]') ||
    await js("!!document.querySelector('dialog .fx-error')?.textContent"),'没有可撤回的训练回执').catch(async error=>{
    await shot('nt-save-error');
    throw error;
  });
  assert.ok(await visible(note),(await text('dialog')).slice(-420));
  assert.equal((await get(id)).sets,6);
  assert.equal((await get(id)).completedSets,3);
  assert.equal((await get(second)).sets,3);
  assert.ok(!(await get(second)).weightUnknown);
  await concurrent(4);
  await click(note);
  await wait(async()=>/保留/.test(await text('.nt-receipt')),'已执行项应保留');
  assert.equal((await get(id)).sets,6);
  assert.equal((await get(id)).completedSets,4);
  assert.equal((await get(second)).sets,4);
  assert.ok((await get(second)).weightUnknown);
  await click('[data-nt-receipt=close]');
  await concurrent(6);
  await launch();
  await pick(other,'edit');await fill(field(other,'sets'),'2');
  await ready();await click(save);
  await click('[data-nt-receipt=start]');
  await wait(()=>visible('[data-focus-complete]'),'无法执行采纳后的安排');
  assert.equal(await js("document.querySelector('#focus-weight').value"),'');
  await click('[data-focus-complete]');
  await wait(()=>visible('[role=timer]'),'未进入休息');
  assert.ok((await get(second)).weightUnknown);
  assert.equal((await get(second)).completedSets,1);
  await send('Page.reload');
  await wait(()=>visible(enter),'刷新后出现异常');
  await launch();
  assert.match(await text('[data-nt-progress]'),/7 组/);
  await click('dialog [data-close]');
  // The planned rest on the pending set must not become an observed rest.
  // Verify both rows still share one exercise after a reload and a preview.
  const anchor=await get(second);
  assert.ok(anchor.setGroup);
  const bench=(await read()).filter(w=>w.setGroup===anchor.setGroup).sort((a,b)=>a.setIndex-b.setIndex);
  assert.deepEqual(bench.map(w=>[w.exerciseId,w.setIndex,w.sets,w.completedSets,!!w.weightUnknown]),
    [[4,1,1,1,true],[4,2,1,0,true]]);
  assert.equal(bench[0].id,second);
  assert.equal(bench[0].rest??null,null);
  assert.equal(bench[1].rest,90);
  console.log('通过 训练主项口述、时长重算、既有完成保护、并发、部分撤回、未知重量、专注执行及刷新');
});
