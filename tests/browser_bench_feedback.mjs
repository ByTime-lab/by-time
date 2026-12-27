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
  assert.equal((await get(plan.id)).completedSets,2);
  assert.equal((await get(ref.id)).volume,1143);
  console.log('通过 仅分析不记账、正式组对照、停顿反馈溯源、卧推首组提示及逐组完成');
});
