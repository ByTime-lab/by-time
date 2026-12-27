import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,view,wait,click,fill,submit,language,shot,url})=>{
  await view(1440,950);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal');window.confirm=()=>true"});
  await send('Page.navigate',{url});
  await wait(()=>js('Boolean(window.ByTimeWeight)'),'体重曲线未加载');
  const call=async (route,method='GET',value,expected=200)=>{
    return js(`(async()=>{
      const response=await fetch(${JSON.stringify('/api/'+route+(route.includes('?')?'&':'?')+'mode=personal')},{
        method:${JSON.stringify(method)},headers:{'Content-Type':'application/json'},
        body:${value===undefined?'undefined':JSON.stringify(JSON.stringify(value))}
      });
      const result=await response.json();
      if(response.status!==${expected})throw Error(result.error||response.status);
      return result;
    })()`);
  };
  const {today}=await call('state');
  const day=n=>new Date(Date.parse(today+'T00:00:00Z')-n*86400000).toISOString().slice(0,10);
  const text=q=>js(`document.querySelector(${JSON.stringify(q)})?.innerText||''`);
  const state=()=>call('state');

  const visible=q=>wait(()=>js(`Boolean(document.querySelector(${JSON.stringify(q)}))`),'没有找到 '+q);
  const current=async()=> (await state()).metrics.find(r=>r.date===today);
  const concurrent=async weight=>{
    const {journalVersion,metrics}=await state();
    const row=metrics.find(r=>r.date===today);
    const {id:rec,date,metricIdentity,metricVersion}=row;
    const data={date,metricIdentity,metricVersion,journalVersion};
    if(weight!==undefined)Object.assign(data,{before:{weight:row.weight},changes:{weight}});
    return call('metrics/change','POST',{method:weight===undefined?'DELETE':'PUT',rec,data});
  };
  const value=name=>js(`document.querySelector('dialog [name=${name}]')?.value`);
  const saved=async()=>wait(()=>js('!document.querySelector("dialog[open]")'),'操作未完成');
  const keyboard=async key=>{
    const vk=({Home:36,End:35,ArrowRight:39,Enter:13})[key];
    for(const type of ['keyDown','keyUp'])await send('Input.dispatchKeyEvent',{type,key,code:key,windowsVirtualKeyCode:vk,...(type==='keyDown'&&key==='Enter'?{text:'\r'}:{})});
  };
  await visible('.trend-card .chart-empty');
  await click('[data-action="metrics"]');
  await fill('dialog [name=weight]','68.45');
  await fill('dialog [name=sleep]','6.68');
  await click('dialog [data-metric-extra] summary');
  await fill('dialog [name=steps]','0');
  await submit();
  await visible('[data-weigh]');
  assert.equal((await current()).sleep,6.68);
  assert.equal(await js('document.querySelectorAll(".wt-plot .chart-line").length'),0);
  const tab='.wt-canvas [tabindex="0"]';
  await click(tab);
  assert.equal(await value('steps'),'0');
  assert.equal(await value('sleep'),'6.68');
  await call('metrics','POST',{date:today,weight:68.9},409);
  assert.equal((await current()).weight,68.45);
  await concurrent(68.9);
  await fill('dialog [name=sleep]','7.04');
  await submit();
  await wait(async()=>/68.9/.test(await text('.trend-value')),'异字段保存未保留其他窗口的体重');
  assert.equal((await current()).weight,68.9);
  assert.equal((await current()).sleep,7.04);
  assert.match(await text('.aux-row'),/7\.04/);
  const before=await current();
  await click('[data-weigh-open]');
  await fill('dialog [name=weight]','69.11');
  await concurrent(68.8);
  await click('dialog button[type=submit]');
  await visible('dialog [data-metric-refresh]');
  assert.ok((await text('dialog .fx-error')).length);
  assert.equal((await current()).weight,68.8);
  await view(390,844);await language('同日冲突');await shot('metric-conflict-390');
  await click('[data-metric-refresh]');
  await wait(async()=>await value('weight')==='68.8','冲突后没有读到新记录');
  await fill('dialog [name=weight]','68.71');
  await submit();
  await wait(async()=>/68.71/.test(await text('.trend-value')),'体重趋势未更新');
  assert.equal((await current()).metricIdentity,before.metricIdentity);
  assert.notEqual((await current()).metricVersion,before.metricVersion);
  for(const i of [1,3,4,6,12,14,28,34]){
    await call('metrics','POST',{date:day(i),weight:68+i/7,sleep:i===3?0:7,steps:3000+i});
  }
  await send('Page.reload');await visible(tab);
  await click('[data-range="7"]');
  await wait(()=>js('document.querySelectorAll("[data-weigh]").length===5'),'近七天缺测位置错误');
  assert.equal(await js('document.querySelectorAll(".wt-canvas .chart-line").length'),2);
  assert.match(await text('.wt-days'),/5 \/ 7 天/);
  await js(`document.querySelector('${tab}').focus()`);
  await keyboard('Home');await keyboard('ArrowRight');await keyboard('Enter');
  await visible('dialog [name=weight]');
  assert.equal(await value('date'),day(4));
  await fill('dialog [name=weight]','68.55');
  await submit();
  await wait(()=>js(`document.querySelector('[data-weigh][title*="68.55"]')!==null`),'原记录修改没有反映到图上');
  const sizes=[[360,780],[390,844],[1280,840],[1440,950]];
  for(const [w,h] of sizes){
    await view(w,h);
    await js('document.querySelector(".trend-card").scrollIntoView({block:"center"})');
    await language('体重曲线'+w);
    if(w===390||w===1280)await shot('metric-home-'+w);
  }
  await js('location.hash="#insights"');
  await visible('[data-metric-history]');
  assert.equal(await js('document.querySelectorAll("[data-metric-history] .fx-row").length'),6);
  assert.equal(await js('document.querySelectorAll("[data-weigh]").length'),8);
  assert.match(await text('[data-metric-history]'),/睡眠 0 小时/);
  assert.match(await text('[data-metric-history]'),/日常步数 0 步/);
  await click('[data-body-page="1"]');
  assert.equal(await js('document.querySelectorAll("[data-metric-history] .fx-row").length'),3);
  await click('[data-body-page="0"]');
  for(const [w,h] of sizes){
    await view(w,h);await language('分析记录'+w);
    await js('document.querySelector(".wt-plot").scrollIntoView({block:"center"})');
    if(w===360||w===1440)await shot('metric-log-'+w);
  }
  await click('[data-fx="metrics"]');
  assert.equal(await value('weight'),'68.71');
  await fill('dialog [name=date]',day(3));
  assert.equal(await value('sleep'),'0');
  await fill('dialog [name=date]',day(2));
  assert.equal(await value('weight'),'');
  await fill('dialog [name=fatigue]','2');
  await submit();
  await wait(async()=>/疲劳 2 级/.test(await text('[data-metric-history]')),'补记错位');
  const deletion='[data-fx=delete-metric][data-id="'+before.id+'"]';
  await click(deletion);
  await call('metrics/'+before.id,'DELETE',undefined,409);
  assert.equal((await current()).weight,68.71);
  await concurrent();
  await call('metrics','POST',{date:today,steps:22});
  await click('dialog [data-fx=remove]');
  await wait(async()=>Boolean(await text('dialog .fx-error')),'删除冲突未显示');
  await click('dialog [data-fx=keep]');await saved();
  assert.equal((await current()).steps,22);
  await send('Page.reload');await visible('[data-metric-history]');
  const id=(await current()).id;
  await click('[data-fx=delete-metric][data-id="'+id+'"]');
  await click('dialog [data-fx=remove]');await saved();
  await wait(async()=>!(await current()),'删除没有执行');
  assert.equal((await state()).metrics.length,9);
  console.log('身体数据修改、跨端冲突、键盘查看、分页、四种宽度已核对');
});
