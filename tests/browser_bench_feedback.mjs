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
        method:${JSON.stringify(method)},headers:{'Content-Type':'application/json','X-ByTime':'diary'},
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

  const yesterday=new Date(Date.parse(today)-86400000).toISOString().slice(0,10);
  const see=async selector=>{
    try {await wait(()=>visible(selector),'未看到 '+selector,9000)}
    catch(err){await shot('bench-stage-failed');throw err}
  };
  const reload=async route=>{
    await send('Page.navigate',{url:url+'/?fixture='+route+'#'+route});
    await wait(()=>js("!!document.querySelector('main') && Boolean(window.ByTimeBenchFeedback)"),'卧推组件加载失败');
  };
  const clip={name:'平板卧推',view:'侧面',duration:15,sampleSeconds:.08,marks:[],
    reps:[{start:1,bottom:2,rise:2.3,end:3},{start:4,bottom:5.3,end:6.2}]};
  await call('diary/review-video','POST',{date:yesterday,id:'test-video-chronicle',clip});
  assert.equal((await read()).length,0,'视频不得单独增加实绩');
  const ref=await call('workouts','POST',{exerciseId:4,date:yesterday,sets:3,reps:6,weight:63.5,completedSets:3,effort:6});
  await call('workouts','POST',{exerciseId:1,date:yesterday,sets:2,reps:6,weight:45,completedSets:2});
  const plan=await call('workouts','POST',{exerciseId:4,date:today,sets:2,reps:6,weight:66,completedSets:0,rest:90});
  const snapshot=await read();
  await reload('training');
  const review='[data-rv-kind=work]',comp='[data-rv-comparison]',feedback='[data-bt=bench-feedback]';
  await see(review);await click(review);
  await fill('[aria-label="复盘日期"]',yesterday);
  await see(comp);
  assert.match(await text(comp),/视频中 2 次\s*·\s*当天卧推正式组 3 组\s*·\s*1143 公斤/);
  assert.match(await text(comp),/组序待核对/);
  await shot('bench-compare-wide');
  await click('[data-rv-feedback]');
  const goal='.br-feedback [name=goal]',outcome='.br-feedback [name=outcome]',remind='.br-feedback [name=remind]';
  const save='[data-bench-save]',cue='[data-bench-cue]';
  await see(goal);
  assert.ok(!await js(`document.querySelector('${remind}').checked`));
  await fill(goal,'1.4');await click(outcome+'[value=missed]');await click(remind);
  await view(390,844);await language();
  await shot('bench-feedback-390');
  await click(save);
  await wait(async()=>!await visible(goal),'反馈保存未关闭');
  await wait(async()=>(await call('state')).benchFeedback.cue?.id===ref.id,'下一次提示缺失');
  assert.deepEqual(await read(),snapshot);
  await reload('home');
  const enter='[data-action=next-training]';
  const launch=async()=>{await see(enter);await click(enter);await see('[data-next-training-ready]')};
  await launch();await see(cue);
  assert.match(await text(cue),/1\.4 秒/);
  await click('[data-bench-source]');
  await see(feedback);
  assert.equal(await js(`document.querySelector('${feedback}').dataset.id`),String(ref.id));
  assert.equal(await text(feedback),'没做到');
  await click(feedback);await see(goal);
  assert.equal(await js(`document.querySelector('${goal}').value`),'1.4');
  await click('dialog [data-close]');
  await reload('home');await launch();
  await click('[data-nt-start]');
  await see('[data-focus-complete]');await see(cue);
  assert.equal(await js("document.querySelector('#focus-weight').value"),'66');
  await shot('bench-focus-390');
  await click('[data-focus-complete]');await see('[data-focus-do=skip]');
  assert.equal((await call('state')).benchFeedback.cue,null);
  assert.equal((await get(plan.id)).completedSets,1);
  await click('[data-focus-do=skip]');await see('[data-focus-complete]');
  assert.ok(!await visible(cue));
  await click('[data-focus-complete]');await see('dialog '+feedback);
  await click('dialog '+feedback);await see(goal);
  assert.equal(await js(`document.querySelector('${goal}').value`),'');
  const firstBench=await get(plan.id);
  assert.ok(firstBench.setGroup);
  const pair=(await read()).filter(w=>w.setGroup===firstBench.setGroup).sort((a,b)=>a.setIndex-b.setIndex);
  assert.deepEqual(pair.map(w=>[w.setIndex,w.completedSets,w.weight,w.reps,w.volume,w.rest??null]),
    [[1,1,66,6,396,null],[2,1,66,6,396,null]]);
  assert.equal(pair[0].id,plan.id);
  assert.notEqual(pair[0].id,pair[1].id);
  assert.equal((await get(ref.id)).volume,1143);
  await click('dialog [data-close]');
  const limb=side=>call('workouts','POST',{exerciseId:4,date:today,sets:1,reps:5,
    weight:46,completedSets:1,side,...(side==='left'?{failedReps:1}:{})});
  const left=await limb('left'),right=await limb('right');
  const ledger=await read();
  const select='.rv-picker select',update='[data-rv-link]';
  await call('diary/review-video','POST',{date:today,id:'reassign-replay',clip});
  await view(320,720);await reload('training');await see(review);await click(review);await see(comp);
  const pointTo=async id=>{
    await click('.rv-picker summary');await see(select);
    const options=await js("document.querySelector('.rv-picker select').textContent");
    assert.match(options,/左侧.*未完成 1 次/);assert.match(options,/右侧/);
    await fill(select,String(id));await click(update);
    await wait(()=>js("document.querySelector('.rv-picker select')?.value==="+JSON.stringify(String(id))),
      '选定的组次未刷新');
    await wait(()=>js("!document.querySelector('.rv-picker')?.open"),'组次选择未收起');
  };
  await pointTo(left.id);await click('[data-rv-feedback]');await see(goal);
  assert.match(await js("document.querySelector('.br-feedback select').textContent"),/左侧.*未完成 1 次/);
  await click(outcome+'[value=unclear]');await click(remind);await click(save);
  await wait(async()=>!await visible(goal),'保存左侧反馈失败');
  await wait(async()=>(await call('state')).benchFeedback.cue?.id===left.id,'未关联左侧');
  await click(review);await see(comp);await pointTo(right.id);
  assert.equal((await call('state')).benchFeedback.cue,null);
  await click('[data-rv-feedback]');await see(goal);
  assert.match(await js("document.querySelector('.br-feedback select').textContent"),/右侧/);
  await click(outcome+'[value=met]');await click(remind);await click(save);
  await wait(async()=>!await visible(goal)||await visible('dialog .fx-error'),'等待右侧反馈');
  assert.equal((await call('state')).benchFeedback.cue?.id,right.id,'改组后应能直接核对新反馈');
  assert.deepEqual(await read(),ledger);
  await click(review);await see(comp);await click('[data-rv-delete]');
  await see('.rv-none');await click('dialog [data-close]');
  await wait(async()=>(await text(feedback+'[data-id="'+right.id+'"]'))==='重新核对','删除分析后提示状态未刷新');
  assert.equal((await call('state')).benchFeedback.cue,null);
  assert.deepEqual(await read(),ledger);
  // A second writer committed while the review panel was still open.
  await call('diary/review-video','POST',{date:today,id:'new-on-other-surface',clip});
  await click(review);await see(comp);
  const synced=await call('workouts','POST',{exerciseId:4,date:today,sets:1,reps:2,
    weight:72,completedSets:1});
  await js("window.dispatchEvent(new Event('bytime-diary-update'))");
  await wait(()=>js("!!document.querySelector('.rv-picker select')?.textContent.includes('72 公斤')"),
    '日记更新未带入新增组');
  await click('[data-rv-feedback]');await see(goal);
  assert.ok(await js("Array.from(document.querySelector('.br-feedback select').options).some(o=>Number(o.value)==="+synced.id+")"),
    '分析弹窗和反馈弹窗使用了不同的卧推实绩');
  await fill('.br-feedback select',String(synced.id));await click(outcome+'[value=met]');await click(save);
  await wait(async()=>!await visible(goal),'新增组停顿反馈未保存');
  assert.equal((await get(synced.id)).completedSets,1);
  await language('视频改组核对');
  // Receive a synthetic time marker through the local manual exchange.
  // A visible frame cannot prove that zero repetitions were performed.
  const before=await read(),auth={protocol:'bytime/1',origin:'https://sample.invalid.chatgpt.site',
    account:'a'.repeat(64)};
  const post=(action,value)=>call('diary/'+action,'POST',value);
  await post('authorize',{...auth,confirm:true});
  const cfg={first:today,last:today,analysis:false,scopes:['reviews']};
  const one={...clip,id:'point-only',kind:'动作视频',state:'仅分析',recordIds:[],reps:[],
    marks:[{at:1.5,label:'片段中点',observation:'仅一个可见时间点'}],
    summary:'合成关键帧',limits:'无法判断完整次数'};
  const packet={...cfg,bundle:{...cfg,...auth,days:[{date:today,version:1,records:[],reviews:[one]}]}};
  const preview=await post('preview',packet);
  const {batch,days}=await post('confirm',{...packet,confirm:true,token:preview.token});
  assert.deepEqual(days[0].changes,[]);
  await post('receipt',{...auth,batch,receipts:[{date:today,version:1,status:'ok',batch}]});
  assert.ok((await post('reviews',{date:today})).items.some(row=>row.id==='point-only'));
  await reload('training');await see(review);await click(review);
  const point='[data-rv-index]:has([data-rv-at="1.5"])';
  await see(point+' '+comp);
  const summary=await text(point+' '+comp);
  assert.doesNotMatch(summary,/视频中\s*0\s*次/);
  assert.match(summary,/视频次数待核对/);
  assert.equal(await visible(point+' [data-ra-set]'),false);
  assert.deepEqual(await read(),before);
  const {journalVersion,workoutRevision}=await call('state');
  await call('workouts','POST',{exerciseId:4,date:today,sets:1,reps:2,completedSets:1,journalVersion,workoutRevision});
  await js("window.dispatchEvent(new Event('bytime-diary-update'))");
  await wait(async()=>/负重未填全/.test(await text(point+' '+comp)),'缺测的负重被合计');
  assert.doesNotMatch(await text(point+' '+comp),/公斤/);
  await language('视频仅有时间点');
  console.log('通过 视频不记账、组次与侧别核对、改组与删除、首组提示、另一端新增组次和未确认次数');
});
