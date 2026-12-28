import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async({js,send,view,click,wait,fill,shot,language,url,sleep})=>{
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"try{localStorage.setItem('bytime-mode','personal')}catch{}"});
  await view(1440,960);
  await send('Page.navigate',{url});
  const visible=q=>js(`!!document.querySelector(${JSON.stringify(q)})?.getClientRects().length`);
  const see=q=>wait(()=>visible(q),'未显示 '+q);
  const request=(path,data)=>js(`fetch(${JSON.stringify('/api/'+path+'?mode=personal')},${JSON.stringify({
    method:data?'POST':'GET',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
  })}).then(async r=>{const body=await r.json();if(!r.ok)throw Error(body.error);return body})`);
  const text=q=>js(`document.querySelector(${JSON.stringify(q)})?.textContent`);
  const count=q=>js(`document.querySelectorAll(${JSON.stringify(q)}).length`);
  await see('.training-card');
  const {today}=await request('state');
  const movement=(exerciseId,sets,weight,reps,other={})=>({exerciseId,sets,weight,reps,completedSets:sets,phase:'work',...other});
  const rows=[
    movement(83,2,0,12,{phase:'warmup'}),
    movement(4,1,15,7,{phase:'warmup'}),movement(4,1,30,4,{phase:'warmup'}),
    movement(4,1,67.5,1,{setRole:'top',notes:'私密组次备注',targets:{weight:[67.5,70]}}),
    movement(4,4,52.5,4,{setRole:'backoff',rest:135}),
    movement(50,2,23,8),movement(65,3,21,7),movement(30,3,10,10),
    movement(43,2,22,8),movement(19,1,0,6),movement(85,1,6.25,9)
  ];
  const previous=new Date(Date.parse(today+'T12:00:00Z')-86400000).toISOString().slice(0,10);
  await request('workouts',{...movement(50,1,20,8),date:previous});
  await request('workout-import/apply',{kind:'actual',date:today,confirm:true,rows,individualSets:true});
  await send('Page.reload',{ignoreCache:true});
  await see('.work-entry');
  assert.equal(await count('.work-list .work-entry'),8);
  assert.match(await text('.work-list'),/6\.25 公斤/);
  const position=async()=>js(`(()=>{const list=document.querySelector('.work-list');
    list.scrollIntoView({block:'center',behavior:'instant'});list.scrollTop=0;
    const r=list.getBoundingClientRect();return {x:Math.round(r.x+r.width*.47),y:Math.round(r.y+r.height*.8)}})()`);
  await send('Input.dispatchMouseEvent',{type:'mouseWheel',...await position(),deltaX:0,deltaY:225});
  await wait(()=>js("document.querySelector('.work-list').scrollTop>0"),'鼠标滚轮未移动动作列表');
  const scroll=await js("document.querySelector('.work-list').scrollTop");
  await click('.work-entry:last-child [data-work]');
  await wait(()=>js("document.querySelector('.work-entry:last-child [data-work]')?.getAttribute('aria-pressed')==='false'"),'未撤销最后一组');
  assert.ok(await js("document.querySelector('.work-list').scrollTop")>=scroll-3,'完成训练后滚动位置丢失');
  await click('.work-entry:last-child [data-work]');
  await wait(()=>js("document.querySelector('.work-entry:last-child [data-work]')?.getAttribute('aria-pressed')==='true'"),'未恢复最后一组');
  await view(390,844);
  await send('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:2});
  const {x,y}=await position();await sleep(180);
  const drag=async(type,dy=0)=>send('Input.dispatchTouchEvent',{type,touchPoints:type==='touchEnd'?[]:[{x,y:y-dy,id:1}]});
  await drag('touchStart');
  for(const dy of [12,30,60,100,140]){await drag('touchMove',dy);await sleep(20)}
  await drag('touchEnd');
  await wait(()=>js("document.querySelector('.work-list').scrollTop>40"),'手机上滑未滚动动作列表');
  await sleep(350);
  assert.equal(await count('dialog[open]'),0);
  assert.equal((await request('state')).workouts.filter(w=>!w.done).length,0);
  await language('今日训练触控');
  await shot('workout-scroll-mobile');
  await click('[data-action=review]');
  await see('.bt-review-stats');
  assert.equal(await count('.bt-review-list li'),8);
  assert.match(await text('.bt-review-list'),/回退 52\.5 公斤 · 4 组 × 4 次/);
  assert.doesNotMatch(await text('.bt-review-list'),/私密|没有更早|暂不比较|比较的起点/);
  await click('[data-bt=share-training]');
  await see('.bs-card canvas');
  assert.match(await text('.bs-card'),/6 个动作 · 19 组/);
  assert.doesNotMatch(await text('.bs-card'),/21 组|个人纪录提升|动作负重变化|展示 6/);
  assert.doesNotMatch(await text('.bs-card'),/true|false|私密|身后绳索侧平举|体重变化/);
  assert.equal(await js('document.querySelector(".bs-card canvas").height'),1440);
  assert.equal(await js('document.querySelector(".bs-card canvas").width'),1080);
  await click('dialog [value=pr]');await see('.bs-card canvas');
  assert.match(await text('.bs-card'),/个人纪录提升.*坐姿腿屈伸/s);
  await click('dialog [value=load]');await see('.bs-card canvas');
  assert.match(await text('.bs-card'),/动作负重变化.*坐姿腿屈伸/s);
  await click('.bs-picks summary');
  assert.equal(await count('.bs-picks input:checked'),6);
  assert.equal(await count('.bs-picks input:disabled'),2);
  await click('.bs-picks input[value="50"]');
  await click('.bs-picks input[value="85"]');
  assert.match(await text('.bs-card'),/身后绳索侧平举/);
  assert.doesNotMatch(await text('.bs-card'),/坐姿腿屈伸|个人纪录提升|动作负重变化/);
  await click('.bs-picks summary');
  await language('选择展示动作');
  await js(`(()=>{const allocate=URL.createObjectURL.bind(URL);
    URL.createObjectURL=value=>{window.__picture=value;return allocate(value)};
    HTMLAnchorElement.prototype.click=function(){}})()`);
  await click('[data-share-download]');
  assert.ok(await js(`createImageBitmap(window.__picture).then(img=>{
    const shown=document.querySelector('.bs-card canvas');
    const copy=document.createElement('canvas');copy.width=img.width;copy.height=img.height;
    copy.getContext('2d').drawImage(img,0,0);img.close();
    return shown.width===1080&&shown.height===1440&&shown.toDataURL()===copy.toDataURL();
  })`),'导出图片与预览不一致');
  await click('.bs-picks summary');
  const uncheck=await js("[...document.querySelectorAll('.bs-picks input:checked')].map(e=>e.value).filter(v=>v!=='4')");
  for(const eid of uncheck)await click('.bs-picks input[value="'+eid+'"]');
  assert.equal(await count('.bs-picks input:checked'),1);
  assert.match(await text('.bs-card'),/1 个动作 · 7 组 · 正式组量 907\.5 公斤/);
  assert.doesNotMatch(await text('.bs-card'),/私密|肩袖|侧平举|备注|腿屈伸|全场|最高强度|21 组|19 组/);
  await click('.bs-picks summary');
  await js("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async v=>{window.shareText=v}}});true");
  await click('[data-share-copy]');
  assert.match(await js('window.shareText'),/BT 步时[\s\S]*平板卧推[\s\S]*907\.5 公斤/);
  assert.doesNotMatch(await js('window.shareText'),/私密|肩袖|侧平举|备注|腿屈伸|最高强度|公斤 →|https?:/);
  await click('.bs-picks summary');
  await click('.bs-picks input[value="4"]');
  assert.equal(await count('.bs-card canvas'),0);
  assert.equal(await count('[data-share-download]:disabled'),1);
  assert.equal(await count('[data-share-copy]:disabled'),1);
  await click('dialog [data-close]');
  await js("location.hash='training'");
  const bench='.bt-selected-day .bt-diary-list > .bt-set-group:nth-of-type(2)';
  await see(bench+' summary');await click(bench+' summary');
  assert.equal(await count(bench+' [data-bt-set-index]'),7);
  assert.equal(await count(bench+' .bt-set-band'),3);
  assert.equal(await count(bench+' .bt-set-run'),4);
  assert.equal(await count(bench+' [data-bt=delete-workout]'),1);
  assert.match(await text(bench+' .bt-set-focus'),/私密组次备注/);
  await click(bench+' [data-bt-set-index="6"]');
  const id=await js(`Number(document.querySelector('${bench} [data-bt-set-index="6"]').dataset.chooseSet)`);
  assert.match(await text(bench+' .bt-set-focus'),/第 6 组.*休息 135 秒/);
  await click(bench+' [data-bt=undo]');
  await see(bench+' .bt-set-details[open] [data-bt-set-index="6"][aria-pressed=true].is-waiting');
  assert.deepEqual((await request('state')).workouts.filter(w=>!w.done).map(w=>w.id),[id]);
  await click(bench+' .bt-set-focus [data-bt=complete]');
  await see(bench+' .bt-set-details[open] [data-bt-set-index="6"][aria-pressed=true].is-done');
  await click(bench+' [data-bt=delete-workout]');
  await see('[data-bt=confirm-remove]');await click('[data-bt=back]');
  assert.equal((await request('state')).workouts.filter(w=>w.date===today).length,21);
  await click(bench+' .bt-see-muscle');
  await see('[data-bh-muscle=pec-sternal]');
  assert.match(await text('[data-bh-summary]'),/平板卧推.*正式 5 组.*热身 2 组/);
  await click(bench+' [data-bt=delete-workout]');await click('[data-bt=confirm-remove]');
  await wait(()=>count(bench+' [data-bt-set-index]').then(n=>n===6),'单组删除未重新编号');
  const final=await request('state');
  assert.equal(final.workouts.filter(w=>w.date===today).length,20);
  assert.equal(final.workouts.some(w=>w.id===id),false);
  await language('逐组明细');
  console.log('通过　滚轮、触控、滚动位置、动作汇总、选组、单组删除、查看肌肉与单页图片逐像素核对');
});
