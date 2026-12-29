import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,view,wait,click,fill,language,shot,url})=>{
  await view(1440,950);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal')"});
  await send('Page.navigate',{url:url+'/#training'});
  const visible=q=>js(`!!document.querySelector(${JSON.stringify(q)})?.getClientRects().length`);
  const text=q=>js(`document.querySelector(${JSON.stringify(q)})?.innerText||''`);
  const call=(route,method='GET',data)=>js(`(async()=>{
    const r=await fetch(${JSON.stringify('/api/'+route+'?mode=personal')},{
      method:${JSON.stringify(method)},headers:{'Content-Type':'application/json'},
      body:${data===undefined?'undefined':JSON.stringify(JSON.stringify(data))}
    });
    const result=await r.json();if(!r.ok) throw Error(result.error||r.status);
    return result;
  })()`);
  await wait(()=>visible('[data-action=week-agent]'),'没有训练页的未来七天入口');
  const {today}=await call('state');
  const day=offset=>new Date(Date.parse(today+'T12:00:00Z')+offset*86400000).toISOString().slice(0,10);
  const record=(eid,offset,fields={})=>call('workouts','POST',
    {date:day(offset),exerciseId:eid,weight:95,sets:4,reps:5,completedSets:0,...fields});
  const actual=await record(1,-4,{completedSets:3,sets:3,reserve:2});
  await record(1,-4,{completedSets:1,sets:1,weight:105});
  const missed=await record(4,-1,{sets:6,rest:180});
  await record(1,3);
  const original=(await call('state')).workouts;
  const root='[data-week-agent]',show='[data-wa-ready]';
  const pending='[data-wa-change="'+day(-1)+'"]';
  const locked='[data-wa-lock="'+day(-1)+'"]';
  const updated=kind=>pending+' [data-wa-current="'+kind+'"]';
  const card='[data-wa-receipt]';
  const idle=()=>wait(()=>visible(show+':not([aria-busy=true])'),'没有周计划或更新未结束');
  await click('[data-action=week-agent]');
  await idle();
  assert.match(await text(root),/1,950 公斤/);
  assert.match(await text(root),/锁定留在本机，训练与时段按原授权同步/);
  assert.ok(await visible(updated('move')));
  await click(locked);
  await wait(async()=>!await visible(pending)&&await visible(locked),'锁定后仍在调整漏练');
  await click(locked);
  await wait(()=>visible(updated('move')),'解锁后没有恢复建议');
  await click(pending+' [data-wa-next]');
  await wait(()=>visible(updated('shorten')),'没有缩短方案');
  assert.match(await text(pending),/少练/);
  await language('七天草案');
  await shot('week-preview');
  await click(pending+' [data-wa-accept]');
  await wait(()=>visible(card+' [data-wa-undo]'),'没有出现本机撤销入口');
  const after=(await call('state')).workouts.find(r=>r.id===missed.id);
  assert.notEqual(after.date,day(-1));
  assert.ok(after.sets<6&&after.sets>0);
  await click('[data-wa-undo]');
  await wait(()=>visible('[data-wa-undone]'),'未撤销改期');
  assert.deepEqual((await call('state')).workouts,original);
  await click('[data-wa-options] summary');
  await fill('[data-wa-options] [name=day]',day(2));
  await click('[data-wa-options] [name=sport]');
  await click('[data-wa-replan]');
  await wait(()=>visible('[data-wa-change="'+day(3)+'"]'),'球赛没有影响相邻下肢训练');
  assert.match(await text('[data-wa-change="'+day(3)+'"]'),/球/);
  await click('[data-wa-load-period="28"]');
  await click('[data-wa-sources] summary');
  assert.ok(await visible('[data-wa-source="'+actual.id+'"]'));
  for(const width of [390,320]){
    await view(width,820);
    await language('周计划窄屏 '+width);
    assert.ok(await js(`[...document.querySelectorAll('dialog[open], [data-week-agent], .wa-change, .wa-load')]
      .every(e=>e.scrollWidth<=e.clientWidth+1)`),'周计划横向越界');
  }
  await shot('week-mobile');
  await click('[data-wa-source="'+actual.id+'"]');
  await wait(()=>visible('[data-set-list] [data-set-field=weight]'),'训练负荷不能回到原组');
  assert.equal(await js("document.querySelector('[data-workout-sets] [name=date]').value"),day(-4));
  assert.equal(await js("document.querySelector('[data-set-list] [data-set-field=weight]').value"),'95');
  assert.deepEqual((await call('state')).workouts,original);
  console.log('通过：周计划调整、锁定、改期、撤销、球赛冲突、回查原组。');
});
