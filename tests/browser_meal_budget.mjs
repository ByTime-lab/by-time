// Real pages and HTTP routes in a temporary profile, never a private diary endpoint.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,view,wait,click,fill,language,shot,url}) => {
  await send('Page.addScriptToEvaluateOnNewDocument',{source:
    "localStorage.setItem('bytime-mode','personal');window.confirm=()=>true"});
  await view(1360,935);
  await send('Page.navigate',{url});
  const call=(route,method='GET',body)=>js(`fetch(${JSON.stringify('/api/'+route+(route.includes('?')?'&':'?')+'mode=personal')},${JSON.stringify({
    method,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})
  })}).then(async response=>{const result=await response.json();if(!response.ok)throw Error(result.error);return result})`);
  const exists=q=>js(`!!document.querySelector(${JSON.stringify(q)})?.getClientRects().length`);
  const visible=q=>wait(()=>exists(q),'页面缺少 '+q);
  const text=q=>js(`document.querySelector(${JSON.stringify(q)})?.innerText||''`);
  const state=()=>call('state');
  const initial=await state(), today=initial.today;
  const yesterday=new Date(Date.parse(today+'T00:00:00Z')-86400000).toISOString().slice(0,10);
  const plan=(key,grams)=>call('meal-plans','POST',{date:today,key,action:'add',confirm:true,items:[{foodId:15,grams}]});
  const label=(date,values)=>call('meals','POST',{date,name:'早餐',dishes:[{name:'合成早餐',items:[]}],
    labelSource:'实测',labelValues:values});
  const go=async()=>{
    await send('Page.navigate',{url:url+'/?budget='+Date.now()+'#nutrition'});
    await visible('.nut-details [data-n-confirm]');
  };
  const readout=(parent,key)=>text(parent+' [data-budget="'+key+'"] b');
  const check=async(parent,available=700,held=700,gap='1,400')=>{
    await visible(parent+' [data-budget="available"]');
    assert.equal(await readout(parent,'remaining'),String(gap));
    assert.equal(await readout(parent,'reserved'),String(held));
    assert.equal(await readout(parent,'available'),String(available));
  };
  const noOverflow=async(label)=>{
    await language(label);
    assert.ok(await js(`[...document.querySelectorAll('.nut-budget, .nut-budget table, .nm-slots, dialog[open]')]
      .filter(el=>el.getClientRects().length).every(el=>el.scrollWidth <= el.clientWidth+1)`),label+' 内容溢出');
  };
  await call('profile','PUT',{profileRevision:initial.profileRevision,energyTarget:2200,proteinTarget:140,carbsTarget:240,fatTarget:80});
  await label(today,{kcal:800,protein:50,carbs:105,fat:20});
  await label(yesterday,{kcal:0,fat:0});
  await call('nutrition-day','PUT',{date:yesterday,completed:true});
  await plan('dinner',560);
  await go();
  const actualPoint='[data-n-point="'+today+'"]';
  const marker=actualPoint+' [data-n-reserved]';
  assert.match(await text('.nut-mean'),/有效 1 天.*日均 0 千卡/);
  assert.equal(await exists(marker),true,'预留和实吃需要分别标记');
  assert.match(await js(`document.querySelector('${actualPoint}').getAttribute('aria-label')`),/800 千卡.*预留 700 千卡/);
  for(const days of [1,7,28]){
    await click('[data-n-span="'+days+'"]');
    assert.equal(await js('document.querySelectorAll("[data-n-point]").length'),days);
    await check('.nut-details');
  }
  await click('[data-n-metric=protein]');
  assert.match(await text('[data-n-readout]'),/预留 123.2 克/);
  await click('[data-n-metric=kcal]');
  await click(actualPoint);
  await click('.nut-details .nut-budget summary');
  assert.match(await text('.nut-details [data-budget-row="available"]'),/超出\s*33.2/);
  await click('.nut-details [data-n-plan-source="dinner"]');
  assert.equal(await js('document.activeElement?.dataset.menu'),'dinner');
  for(const width of [1360,390,320]){
    await view(width,900);
    await js(`document.documentElement.dataset.theme=${JSON.stringify(width===390?'light':'dark')};window.scrollTo(0,0)`);
    await noOverflow('预算明细 '+width);
    if(width===1360)await shot('meal-budget-trends');
  }
  await view(390,880);
  await click('[data-action=next-meal]');
  const dialog='dialog[open] .nm-targets';
  await check(dialog);
  assert.match(await text(dialog),/午餐可安排/);
  assert.match(await text('dialog[open] .nm-balance'),/蛋白质超出 [\d.]+ 克/);
  assert.doesNotMatch(await text('dialog[open] .nm-balance'),/已达目标/);
  await click('dialog[open] [data-nm-slot="dinner"]');
  await visible('dialog[open] [data-nm-replace="dinner"]');
  assert.equal(await exists('dialog[open] [data-nm-plan]'),false);
  await click('dialog[open] [data-nm-replace="dinner"]');
  await visible('dialog[open] [data-nm-cancel]');
  await check(dialog,'1,400',0);
  assert.equal((await state()).energyDay.budget.reserved.kcal,700);
  await click('dialog[open] [data-nm-cancel]');
  await visible('dialog[open] [data-nm-replace="dinner"]');
  await click('dialog[open] [data-nm-slot="lunch"]');
  await visible('dialog[open] [data-nm-use]');
  await check(dialog);
  for(const width of [390,320,1280]){
    await view(width,850);
    await noOverflow('下一餐预算 '+width);
    if(width!==320)await shot('meal-budget-next-'+width);
  }
  await click('dialog[open] [data-close]');
  await click('[data-menu=dinner] summary');
  await fill('[data-menu=dinner] [data-grams]',520);
  await click('[data-menu=dinner] [data-menu-action=eat]');
  await wait(async()=>(await readout('.nut-details','available'))==='750','计划转实吃后未释放额度');
  // The day view merges equal remaining and available figures once reservations are gone.
  assert.equal(await exists('.nut-details .nut-budget-values'),false);
  assert.match(await text('.nut-details .nut-readout'),/剩余可安排 750 千卡/);
  assert.equal(await exists(marker),false);
  assert.equal((await state()).energyDay.budget.actual.kcal,1450);
  assert.equal(await text('.nut-kcal b'),'1,450');
  await click('[data-action=next-meal]');
  await check(dialog,750,0,750);
  await click('dialog[open] [data-close]');
  await plan('lunch',400);
  await go();
  await click('[data-menu=lunch] [data-n-change-plan]');
  await visible('dialog[open] [data-nm-cancel]');
  await check(dialog,750,0,750);
  await click('dialog[open] [data-nm-plan]');
  await wait(async()=>!await exists('dialog[open]'),'替换菜单未成功');
  await wait(async()=>/已替换午餐计划/.test(await text('#shell-toast')),'未核对午餐新计划和份量');
  const after=await state(), budget=after.energyDay.budget;
  assert.equal(after.meals.filter(m=>m.date===today).length,2);
  assert.equal(budget.actual.kcal,1450);
  assert.equal(budget.plans.length,1);
  assert.equal(budget.plans[0].key,'lunch');
  assert.notEqual(budget.reserved.kcal,500);
  assert.equal(budget.available.kcal,Math.round((750-budget.reserved.kcal)*100)/100);
  await noOverflow('替换用餐计划');
  await call('metrics','POST',{date:today,waist:78.6,weight:70.2});
  await send('Page.navigate',{url:url+'/?analysis='+Date.now()+'#insights'});
  const picked='[data-at-day][aria-checked=true]';
  const active=()=>js(`document.querySelector('${picked}')?.dataset.atDay`);
  await visible('[data-at-lane=kcal]');
  assert.match(await text('.at-summary'),/饮食有效 1 天.*日均 0 千卡/);
  assert.match(await text('.at-detail'),/腰围.*78.6 厘米/s);
  assert.match(await text('.at-detail'),/实吃.*1,450 千卡/s);
  assert.equal(await exists('[data-at-lane=kcal] .at-zero'),true);
  assert.equal(await exists('[data-at-lane=kcal] [data-at-reserved]'),true);
  for(const width of [1360,390,320]){
    await view(width,900);
    await js(`document.documentElement.dataset.theme=${JSON.stringify(width===390?'light':'dark')};
      document.querySelector('.at-card').scrollIntoView({block:'start'})`);
    await noOverflow('训练与摄入 '+width);
    if(width!==320)await shot('meal-budget-activity-'+width);
  }
  await click('[data-at-day="'+yesterday+'"]');
  await click('[data-at-span="1"]');
  await visible('.at-card:not([aria-busy]) [data-at-count="1"]');
  assert.equal(await active(),yesterday);
  assert.match(await text('.at-detail'),/实吃.*0 千卡/s);
  assert.doesNotMatch(await text('.at-detail'),/78.6 厘米/);
  await click('[data-at-span="28"]');
  await visible('.at-card:not([aria-busy]) [data-at-count="28"]');
  assert.equal(await active(),yesterday);
  await click('[data-at-op=food]');
  await visible('.nut-details [data-n-confirm]');
  assert.equal(await js("document.querySelector('[data-n-day][aria-pressed=true]')?.dataset.nDay"),yesterday);
  assert.equal(await text('.nut-kcal b'),'0');
  assert.equal(await js('document.activeElement.classList.contains("nut-details")'),true);
});
