import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

// Disposable SQLite and a separate loopback browser. No real users, records or media.
await runBrowser(async ({js,send,view,wait,click,fill,language,shot,url})=>{
  await view(1440,950);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal')"});
  await send('Page.navigate',{url});
  const visible=q=>js(`!!document.querySelector(${JSON.stringify(q)})?.getClientRects().length`);
  const text=q=>js(`document.querySelector(${JSON.stringify(q)})?.innerText||''`);
  const call=(route,method='GET',data)=>js(`(async()=>{
    const response=await fetch(${JSON.stringify('/api/'+route+'?mode=personal')},{
      method:${JSON.stringify(method)},headers:{'Content-Type':'application/json'},
      body:${data===undefined?'undefined':JSON.stringify(JSON.stringify(data))}
    });
    const result=await response.json();
    if(!response.ok) throw Error(result.error||response.status);
    return result;
  })()`);
  await wait(()=>visible('[data-action=next-training]'),'未加载下一练');
  const {today}=await call('state');
  const day=offset=>new Date(Date.parse(today+'T12:00:00Z')+offset*86400000).toISOString().slice(0,10);
  const record=(weight,sets,offset,extra={})=>call('workouts','POST',
    {date:day(offset),exerciseId:1,weight,sets,reps:5,completedSets:sets,...extra});
  await record(150,4,-14);
  await record(147.5,4,-7);
  await record(105,1,-2);
  const {id}=await record(95,3,-2,{effort:7,reserve:2});
  await record(105,4,0,{completedSets:0});
  await click('[data-action=next-training]');
  const result='[data-nt-history-result]';
  const query=async kind=>{
    await click('[data-nt-query="'+kind+'"]');
    await wait(()=>visible(result+' [data-nt-query-done="'+kind+'"]'),'没有显示动作历史结果');
    return text(result);
  };
  const field=key=>'[data-nt-history-form] [name="'+key+'"]';
  const noOverflow=()=>js(`[...document.querySelectorAll('dialog[open], [data-nt-history-result], .nt-source-row, .nt-history-fields')]
    .every(e=>e.scrollWidth<=e.clientWidth+1)`);
  await wait(()=>visible('[data-nt-week]'),'没有显示本周进度');
  await click('[data-next-training-item] .nt-option-detail summary');
  const actual=await text('[data-next-training-item] [data-nt-performance]');
  assert.match(actual,/105 公斤.*1 组.*5 次/);
  assert.match(actual,/95 公斤.*3 组.*5 次/);
  assert.match(actual,/1,950 公斤/);
  assert.doesNotMatch(actual,/105 公斤.*4 组/);
  assert.match(await text('[data-nt-decision]'),/主观强度 7 级/);
  await language('力量建议与可比组');
  await shot('strength-evidence');
  await click('[data-nt-history]');
  await wait(()=>visible(result+' [data-nt-query-done=last]'),'没有显示上一次');
  await fill(field('weight'),'150');
  await fill(field('sets'),'4');
  await fill(field('reps'),'5');
  let answer=await query('complete');
  assert.match(answer,/完整做到/);
  assert.equal(await js("document.querySelector('[data-nt-history-result] [data-nt-session-date]').dateTime"),day(-14));
  await click('[data-nt-conditions] summary');
  await fill(field('from'),day(-13));
  answer=await query('complete');
  assert.match(answer,/没有完整匹配/);
  assert.match(answer,/147.5 公斤/);
  assert.match(answer,/少 2.5 公斤/);
  await click('[data-nt-conditions] summary');
  answer=await query('closest');
  assert.match(answer,/147.5 公斤/);
  await language('最接近的正式组');
  await shot('strength-history');
  for(const width of [390,320]){
    await view(width,800);
    assert.ok(await noOverflow(),'历史查询越界 '+width);
    await language('历史查询 '+width);
  }
  answer=await query('last');
  assert.match(answer,/95 公斤/);
  await shot('strength-history-mobile');
  const {journalVersion,workoutRevision}=await call('state');
  await call('workouts/'+id,'PUT',{completedSets:2,journalVersion,workoutRevision});
  await click('[data-nt-source="'+id+'"]');
  await wait(async()=>/已变/.test(await text('.nt-history-dialog .fx-error')),'过期来源没有受到保护');
  assert.ok(!await visible('dialog[data-workout-sets]'));
  await query('last');
  await click('[data-nt-source="'+id+'"]');
  await wait(()=>visible('[data-set-list] [data-set-field=weight]'),'未打开原组');
  assert.equal(await js("document.querySelector('[data-set-list] [data-set-field=weight]').value"),'95');
  assert.equal(await js("document.querySelector('[data-workout-sets] [name=date]').value"),day(-2));
  assert.equal((await call('state')).workouts.length,5);
  console.log('通过：混合负重、三类动作历史、来源版本核对及窄屏布局。');
});
