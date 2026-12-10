import assert from 'node:assert/strict';
import { runBrowser } from './browser.mjs';

await runBrowser(async ({js,send,url,view,click,wait,fill,language,shot})=>{
  await send('Page.addScriptToEvaluateOnNewDocument',{
    source:"try{localStorage.setItem('bytime-mode','personal')}catch{}"
  });
  await view(390,844);
  await send('Page.navigate',{url:url+'/#insights'});
  const textOf=selector=>js('document.querySelector('+JSON.stringify(selector)+')?.innerText');
  const request=(path,method='GET',body)=>js(`fetch(${JSON.stringify('/api/'+path+(path.includes('?')?'&':'?')+'mode=personal')},${JSON.stringify({
    method,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})
  })}).then(async r=>{const data=await r.json();if(!r.ok)throw Error(data.error);return data})`);
  await wait(async()=>String(await textOf('[data-bh-summary]')).includes('本期暂无已完成的正式训练'),'未显示空白热图');
  assert.match(await textOf('[data-bh-current]'),/暂无肌群记录/);
  assert.match(await textOf('[data-bh-current]'),/近期暂无可估记录/);
  assert.ok(await js('!!document.querySelector("[data-bh-metric=load] [data-bh-unknown]")'));
  const {today}=await request('state');
  const older=new Date(Date.parse(today+'T12:00:00Z')-12*86400000).toISOString().slice(0,10);
  await request('workouts','POST',{date:today,exerciseId:4,sets:5,reps:5,weight:50,completedSets:3,effort:9});
  await request('workouts','POST',{date:today,exerciseId:4,sets:5,reps:5,weight:40,completedSets:5,phase:'warmup'});
  await request('workouts','POST',{date:older,exerciseId:6,sets:4,reps:5,weight:35,completedSets:4});
  await send('Page.navigate',{url:url+'/#training'});
  await wait(async()=>String(await textOf('[data-bh-summary]')).includes('3 组可归入肌群'),'热图未刷新已完成的训练组');
  assert.equal(await js('document.querySelectorAll(".bt-page .bh-card svg").length'),4);
  const metrics = await js(`Array.from(document.querySelectorAll('[data-bh-metric]'), panel=>panel.getAttribute('aria-label'))`);
  assert.deepEqual(metrics,['训练量','近期肌肉负担（估计）']);
  const mappedEverywhere = await js(`Array.from(document.querySelectorAll('[data-bh-select] option'), option=>option.value)
    .every(id=>Array.from(document.querySelectorAll('[data-bh-metric]')).every(panel=>panel.querySelector('[data-bh-region="'+id+'"]')))`);
  assert.equal(mappedEverywhere,true,'每个可选项都应出现在两类图中');
  await click('[data-bt-show-heatmap]');
  assert.equal(await js('document.activeElement.matches(".bt-page .bh-card")'),true);
  assert.match(await textOf('[data-bh-current]'),/胸大肌.*3 加权组.*3\.8.*3／3 组有强度记录/s);
  assert.match(await textOf('[data-bh-sources]'),/平板卧推.*主要 3 组.*3 加权组/s);
  await fill('[data-bh-select]','anterior-deltoid');
  assert.match(await textOf('[data-bh-current]'),/三角肌前束.*1\.5 加权组.*辅助 3 组/s);
  assert.match(await textOf('[data-bh-sources]'),/平板卧推.*辅助 3 组.*1\.5 加权组/s);
  assert.equal(await js('document.querySelectorAll(".bh-hotspot[data-bh-region=anterior-deltoid][aria-pressed=true]").length'),2);
  await fill('[data-bh-select]','latissimus-dorsi');
  assert.match(await textOf('[data-bh-current]'),/背阔肌.*0 加权组.*近期未记录该肌群训练/s);
  await click('[data-bh-period="28"]');
  await wait(async()=>String(await textOf('[data-bh-summary]')).includes('7 组可归入肌群'),'长时段未加载');
  assert.match(await textOf('[data-bh-current]'),/背阔肌.*4 加权组.*近期未记录该肌群训练/s);
  const result=await request('body-heatmap?days=28');
  assert.equal(result.regions.find(row=>row.id==='chest').sets,3);
  assert.equal(result.regions.find(row=>row.id==='back').sets,4);
  assert.equal(result.muscles.find(row=>row.id==='latissimus-dorsi').loadScore,0);
  await js(`document.querySelector('[data-bh-metric=load] .bh-hotspot[data-bh-region=pectoralis-major]').dispatchEvent(new MouseEvent('click',{bubbles:true}))`);
  assert.match(await textOf('[data-bh-current]'),/胸大肌.*3 加权组/s);
  assert.equal(await js('document.querySelector("[data-bh-select]").value'),'pectoralis-major');
  await click('[data-bt-tab="plans"]');
  assert.equal(await js('document.querySelectorAll(".bt-page .bh-card").length'),1);
  assert.match(await textOf('[data-bh-summary]'),/7 组可归入肌群/);
  await click('[data-bt-tab="records"]');
  assert.match(await textOf('[data-bh-current]'),/胸大肌.*3 加权组/s);
  await language('手机训练热图');
  await view(320,790);
  await language('窄屏训练热图');
  await js('document.querySelector(".bh-card").scrollIntoView()');
  await shot('body-training-heatmap-mobile');
  await view(1440,950);
  await js('document.querySelector(".bh-card").scrollIntoView()');
  await shot('body-training-heatmap');
  await send('Page.navigate',{url:url+'/#insights'});
  await wait(async()=>String(await textOf('[data-bh-summary]')).includes('3 组可归入肌群'),'分析页热图没有显示');
  assert.equal(await js('document.querySelectorAll(".bh-card svg").length'),4);
  console.log('通过 训练页与分析页双热图、加权组、近期负担、动作贡献、时段与视图切换及窄屏展示');
});
