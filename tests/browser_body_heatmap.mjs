import assert from 'node:assert/strict';
import { runBrowser } from './browser.mjs';

await runBrowser(async ({js,send,url,view,click,wait,language,shot})=>{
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
  assert.match(await textOf('[data-bh-current]'),/暂无部位记录/);
  const {today}=await request('state');
  const older=new Date(Date.parse(today+'T12:00:00Z')-12*86400000).toISOString().slice(0,10);
  await request('workouts','POST',{date:today,exerciseId:4,sets:5,reps:5,weight:50,completedSets:3});
  await request('workouts','POST',{date:today,exerciseId:4,sets:5,reps:5,weight:40,completedSets:5,phase:'warmup'});
  await request('workouts','POST',{date:older,exerciseId:6,sets:4,reps:5,weight:35,completedSets:4});
  await send('Page.reload');
  await wait(async()=>String(await textOf('[data-bh-summary]')).includes('3 组可归入部位'),'热图未刷新已完成的训练组');
  assert.match(await textOf('[data-bh-current]'),/胸部.*3 组/s);
  await click('button[data-bh-region=back]');
  assert.match(await textOf('[data-bh-current]'),/背部.*0 组/s);
  await click('[data-bh-period="28"]');
  await wait(async()=>String(await textOf('[data-bh-summary]')).includes('7 组可归入部位'),'长时段未加载');
  assert.match(await textOf('[data-bh-current]'),/背部.*4 组/s);
  const result=await request('body-heatmap?days=28');
  assert.equal(result.regions.find(row=>row.id==='chest').sets,3);
  assert.equal(result.regions.find(row=>row.id==='back').sets,4);
  await js(`document.querySelector('.bh-hotspot[data-bh-region=chest]').dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key:'Enter'}))`);
  assert.match(await textOf('[data-bh-current]'),/胸部.*3 组/s);
  assert.equal(await js('document.querySelector("button[data-bh-region=chest]").getAttribute("aria-pressed")'),'true');
  await language('手机训练热图');
  await view(320,790);
  await language('窄屏训练热图');
  await view(1440,950);
  await js('document.querySelector(".bh-card").scrollIntoView()');
  await shot('body-training-heatmap');
  console.log('通过 全身热图空白状态、训练部位计数、时段切换、键盘操作与窄屏展示');
});
