// Correct a real portion, undo, and trace the same dates on the local activity and nutrition pages.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async({js,send,url,wait,view,shot,language,click,fill,submit})=>{
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal')"});
  await view(1360,980);
  await send('Page.navigate',{url});
  const call=(path,method='GET',data)=>js('fetch('+JSON.stringify('/api/'+path+(path.includes('?')?'&':'?')+'mode=personal')+','+
    JSON.stringify({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})+
    ').then(async r=>{const data=await r.json();if(!r.ok)throw Error(data.error);return data})');
  const read=(q,p='innerText')=>js('document.querySelector('+JSON.stringify(q)+')?.'+p);
  const shown=q=>wait(()=>read(q,'getClientRects().length'),'缺少入口 '+q);
  const scroll=q=>js('document.querySelector('+JSON.stringify(q)+').scrollIntoView({block:"start"})');
  const selected='[data-n-point][aria-pressed=true]';
  const state=()=>call('state');
  await shown('[data-action=meal]');
  const {today,profileRevision}=await state();
  const ago=n=>new Date(Date.parse(today+'T00:00:00Z')-n*86400000).toISOString().slice(0,10);
  const yesterday=ago(1), point=d=>'[data-n-point="'+d+'"]',activity=d=>'[data-at-day="'+d+'"]';
  const ready=()=>shown('[data-n-confirm]');
  const checkView=async label=>{
    await language(label);
    assert.ok(await js("[...document.querySelectorAll('.nut-page,.nut-details,.nut-budget table,.nut-chart-card,.at-card,.nut-contributions')].filter(x=>x.getClientRects().length).every(x=>x.scrollWidth<=x.clientWidth+1)"),label+' 内容溢出');
  };
  const hit=async selector=>{
    const pos=await js('(()=>{const el=document.querySelector('+JSON.stringify(selector)+');'+
      'const r=el.getBoundingClientRect(), x=r.left+r.width/2,y=r.top+r.height/2;'+
      'return {x,y,width:r.width,reaches:el.contains(document.elementFromPoint(x,y))}})()');
    assert.ok(pos.width>=24,selector+' 触控区域过窄');
    assert.ok(pos.reaches,selector+' 触控位置被遮挡');
    return {x:pos.x,y:pos.y};
  };
  const press=async selector=>{
    const position=await hit(selector);
    for(const type of ['mousePressed','mouseReleased']){
      await send('Input.dispatchMouseEvent',{type,...position,button:'left',clickCount:1});
    }
  };
  const protein=(date,kcal)=>call('meals','POST',{name:'早餐',date,labelSource:'标签',labelValues:{kcal,protein:15.5,carbs:30,fat:6},
    dishes:[{name:'样例早餐',items:[]}]});
  const rice=(date,grams)=>call('meals','POST',{name:'午餐',date,dishes:[
    {name:'米饭',portionGrams:grams,amountSource:'weighed',items:[{foodId:1,grams}]}]});
  await call('profile','PUT',{profileRevision,energyTarget:2200,proteinTarget:135,carbsTarget:240,fatTarget:75});
  await protein(today,568.12);
  const now=await rice(today,200), past=await rice(yesterday,200);
  await call('nutrition-day','PUT',{date:yesterday,completed:true});
  await call('meal-plans','POST',{date:today,key:'dinner',action:'add',confirm:true,items:[{foodId:15,grams:560}]});
  await send('Page.navigate',{url:url+'/?trace=1#insights'});
  await shown('.at-card:not([aria-busy]) [data-at-day]');
  await click('[data-at-span="28"]');
  await shown('.at-card:not([aria-busy]) [data-at-count="28"]');
  await click(activity(yesterday));
  await click('[data-at-op=food]');
  await ready();
  assert.equal(await read(selected,'dataset.nPoint'),yesterday);
  assert.equal(await read('[data-n-span][aria-pressed=true]','dataset.nSpan'),'28');
  assert.equal(await read('[data-n-point]:last-child','dataset.nPoint'),today);
  const summary=async(when,value)=>{
    await wait(()=>read('.nut-kcal b').then(x=>x===String(value)),'实吃值不符 '+value);
    await ready();
    assert.equal(await read(selected,'dataset.nPoint'),when);
    assert.equal(await read('[data-n-day][aria-pressed=true]','dataset.nDay'),when);
  };
  const source=record=>'[data-n-source="'+record.id+'"]';
  const article=record=>'[data-rv-row="'+record.id+'"]';
  const openSource=async record=>{
    await click(source(record));
    await shown(article(record)+' .nut-dish[open]');
    assert.equal(await js('document.activeElement?.dataset.rvRow'),String(record.id));
  };
  const correct=async(record,before,after)=>{
    await openSource(record);
    await click(article(record)+' [data-n-portion]');
    await wait(()=>js('document.activeElement.dataset.dishPortion==="0"'),'未定位至已关联的米饭分量');
    await fill('dialog [data-items] [data-grams]',150);
    assert.equal(await read('dialog [data-dish-portion="0"]','value'),'150');
    await wait(async()=>(await read('.meal-day-preview summary'))?.includes(before+' → '+after+' 千卡'),'原记录更正预览不符');
    if(record.id===now.id){
      assert.match(await read('.meal-day-preview summary'),/晚餐预留 700 千卡.*可安排 757\.88 千卡/s);
      await click('.meal-day-preview summary');
      assert.match(await read('.meal-day-preview'),/蛋白质.*预留 123\.2 克.*超出 7\.6 克/s);
      await click('.meal-day-preview summary');
    }else assert.doesNotMatch(await read('.meal-day-preview summary'),/预留|可安排/);
    assert.equal((await state()).meals.find(m=>m.id===record.id).items[0].grams,200);
    await submit();
    await shown('[data-receipt=undo]');
  };
  await summary(yesterday,232);
  assert.match(await read('[data-n-evidence]'),/无已存目标/);
  await click('[data-n-metric=protein]');
  await correct(past,232,174);
  await summary(yesterday,174);
  assert.equal(await read('[data-n-metric][aria-pressed=true]','dataset.nMetric'),'protein');
  assert.equal(await read('[data-n-span][aria-pressed=true]','dataset.nSpan'),'28');
  assert.match(await read('.nut-mean'),/有效 0 天/);
  assert.equal((await state()).meals.find(m=>m.id===now.id).items[0].grams,200);
  assert.equal(await read(article(past)+' .nut-dish','open'),true);
  await click('[data-receipt=undo]');
  await summary(yesterday,232);
  assert.match(await read('.nut-mean'),/有效 1 天/);
  assert.equal((await state()).meals.length,3);
  await click('[data-n-return-activity]');
  await shown('.at-card:not([aria-busy]) [data-at-count="28"]');
  assert.equal(await read('[data-at-day][aria-checked=true]','dataset.atDay'),yesterday);
  assert.match(await read('[data-at-op=food]'),/实吃 232 千卡/);
  await click(activity(today));
  assert.match(await read('[data-at-op=food]'),/预留 700 千卡.*可安排 699\.88 千卡/);
  await click('[data-at-op=food]');
  await summary(today,800.12);
  await click('[data-n-metric=kcal]');
  assert.match(await read('[data-n-evidence]'),/2,200 千卡/);
  assert.match(await read('[data-n-evidence]'),/手动设置/);
  assert.match(await read(source(now)),/午餐.*232 千卡/s);
  await click('[data-n-chart-plan=dinner]');
  assert.equal(await js('document.activeElement?.dataset.menu'),'dinner');
  await correct(now,800.12,742.12);
  await summary(today,742.12);
  await shown(article(now)+' .nut-dish[open]');
  const budget=async(remaining,available)=>{
    const current=await state(),day=current.energyDay.budget;
    assert.equal(day.remaining.kcal,remaining);
    assert.equal(day.reserved.kcal,700);
    assert.equal(day.available.kcal,available);
    assert.deepEqual((await call('next-meal?date='+today)).budget,day);
    for(const size of [1,7,28]){
      const window=await call('energy?trend=1&days='+size+'&date='+today);
      const activity=await call('activity-trends?days='+size+'&date='+today);
      assert.deepEqual(window.items.at(-1).budget,day);
      assert.deepEqual(activity.rows.at(-1).nutrition.available,day.available);
      assert.equal(activity.summary.averageKcal,window.trends[today][size].mean.kcal);
      await click('[data-n-span="'+size+'"]');
      for(const k of ['kcal','protein','carbs','fat']){
        await click('[data-n-metric='+k+']');
        assert.equal(await read(selected,'dataset.nPoint'),today);
        assert.ok((await read('[data-n-readout]')).includes(day.actual[k].toLocaleString('zh-CN')));
        assert.equal(Number(await read(point(today)+' [data-n-reserved]','dataset.nReserved')),day.reserved[k]);
      }
    }
  };
  await budget(1457.88,757.88);
  await click('[data-n-metric=kcal]');
  await click('[data-n-confirm=true]');
  await shown('[data-n-confirm=false]');
  assert.match(await read('.nut-mean'),/有效 2 天.*日均 487.06 千卡/);
  await click('[data-n-source="'+now.id+'"]');
  await hit(article(now)+' [data-n-portion]');
  await click('[data-receipt=close]');
  const theme=async width=>{
    await view(width,920);
    await js('document.documentElement.dataset.theme='+JSON.stringify(width===390?'light':'dark'));
    await checkView('营养来源 '+width);
  };
  for(const width of [1360,390,320]){
    await theme(width);
    await scroll('.nut-chart-card');
    await hit(point(today));
    await hit('[data-n-chart-plan=dinner]');
    if(width!==320)await shot('nutrition-trace-'+width);
    await press(source(now));
    await hit(article(now)+' [data-n-portion]');
    if(width!==320)await shot('nutrition-sources-'+width);
  }
  await scroll('.nut-chart-card');
  await js('document.querySelector("[data-n-point][aria-pressed=true]").focus()');
  for(const [key,date] of [['Home',ago(27)],['End',today],['ArrowLeft',yesterday],['ArrowRight',today]]){
    for(const type of ['keyDown','keyUp'])await send('Input.dispatchKeyEvent',{type,key});
    await wait(()=>js('document.activeElement?.dataset.nPoint').then(d=>d===date),'未选中指定日期');
    await hit(point(date));
  }
  // A confirmed change to the target cannot rewrite the estimate from a past date.
  await js('location.hash="profile"');
  await shown('[data-fx=profile]');
  const before=await state();
  await call('profile','PUT',{profileRevision:before.profileRevision,energyTarget:2300});
  await js('location.hash="nutrition"');
  await wait(async()=>(await read('[data-n-evidence]'))?.includes('2,300 千卡'),'目标更正未进入趋势');
  await summary(today,742.12);
  await click(point(yesterday));
  await summary(yesterday,232);
  assert.match(await read('[data-n-evidence]'),/无已存目标/);
  assert.equal((await state()).meals.length,before.meals.length);
  // A second local view adopted a new target after this preview. Review once more before saving.
  await click('[data-n-today]');
  await ready();
  await openSource(now);
  await click(article(now)+' [data-n-portion]');
  await fill('dialog [data-items] [data-grams]',160);
  await wait(async()=>(await read('.meal-day-preview summary'))?.includes('余 1,546.28 千卡'),'未按修订后目标预览');
  await call('profile','PUT',{profileRevision:(await state()).profileRevision,energyTarget:2350});
  await click('dialog button[type=submit]');
  await shown('dialog .fx-error:not([hidden])');
  assert.match(await read('dialog .fx-error'),/余量/);
  assert.match(await read('.meal-day-preview summary'),/余 1,596\.28 千卡/);
  await js("document.querySelector('dialog .meal-day-preview').scrollIntoView({block:'center'})");
  await hit('dialog button[type=submit]');
  await shot('nutrition-fresh-balance-320');
  assert.equal((await state()).meals.find(m=>m.id===now.id).items[0].grams,150);
  await submit();
  await summary(today,753.72);
  await click('[data-receipt=undo]');
  await summary(today,742.12);
  await openSource(now);
  await click(article(now)+' [data-n-portion]');
  await fill('dialog [name=date]',yesterday);
  await wait(async()=>(await read('.meal-day-preview summary'))?.includes('232 → 406 千卡'),'跨日修改没有展示新日期的影响');
  assert.match(await read('.meal-day-preview summary'),/742\.12 → 568\.12 千卡/);
  assert.equal((await state()).meals.find(m=>m.id===now.id).date,today);
  await hit('dialog button[type=submit]');
  await shot('nutrition-move-320');
  await click('dialog [data-close]');
  // A point from another month must lead to the recipe even after the async reload.
  await click('[data-n-today]');
  await ready();
  await click('[data-n-span="28"]');
  const first=today.slice(0,8)+'01';
  await click('[data-n-day="'+first+'"]');
  const prev=new Date(Date.parse(first+'T00:00:00Z')-86400000).toISOString().slice(0,10);
  await click(point(prev));
  await wait(()=>js('document.activeElement?.classList.contains("nut-details")'),'跨月后丢失操作焦点');
  assert.equal(await read(selected,'dataset.nPoint'),prev);
  await click('[data-n-day="'+prev.slice(0,8)+'01"]');
  await wait(async()=>(await read('.nut-mean'))?.includes('有效 0 天'),'跨月窗口未重算');
  await checkView('跨月日历');
  // Shared names, real zero, missing nutrients and incomplete food must remain distinguishable.
  const zero=await call('meals','POST',{date:today,name:'早餐',labelSource:'标签',
    labelValues:{kcal:0,fat:0},dishes:[{name:'样例饮料',items:[]}]});
  const empty=await call('meals','POST',{date:today,name:'加餐',dishes:[{name:'待补食物',items:[]}]});
  await send('Page.navigate',{url:url+'/?partial=1#nutrition'});
  await ready();
  assert.match(await read(source(zero)),/早餐 [12].*0 千卡/s);
  assert.match(await read(source(empty)),/加餐.*待补/s);
  assert.match(await read('.nut-details'),/已知营养/);
  assert.doesNotMatch(await read('.nut-readout'),/超出目标上限/);
  await click('[data-n-metric=protein]');
  assert.match(await read(source(zero)),/待补/);
  await click(source(zero));
  assert.match(await read(article(zero)),/蛋白质 待补/);
  assert.doesNotMatch(await read(article(zero)),/部分约|蛋白质 0 /);
  await click(article(zero)+' [data-fx=edit-meal]');
  await fill('dialog [name=kcal]',19.3);
  await wait(async()=>(await read('.meal-day-preview summary'))?.includes('已知小计 742.12 → 761.42 千卡'),'标签更正缺少部分已知预览');
  assert.doesNotMatch(await read('.meal-day-preview summary'),/可安排|余 [0-9]/);
  await click('.meal-day-preview summary');
  assert.match(await read('.meal-day-preview'),/蛋白质 19\.4 克.*待补/s);
  assert.doesNotMatch(await read('.meal-day-preview'),/19\.4 → 19\.4|68\.85 → 68\.85|6\.45 → 6\.45/);
  await js("document.querySelector('dialog .meal-day-preview').scrollIntoView({block:'center'})");
  await hit('dialog button[type=submit]');
  await shot('nutrition-label-preview-320');
  await submit();
  await summary(today,761.42);
  await click('[data-receipt=undo]');
  await summary(today,742.12);
  await checkView('未知与实测零');
  // Multi-ingredient corrections must target the selected row, not the whole serving.
  const bowl=await call('meals','POST',{name:'晚餐',date:today,dishes:[{
    name:'鸡肉盖饭',portionGrams:300,items:[{foodId:1,grams:180},{foodId:15,grams:120}]
  }]});
  await send('Page.reload');
  await ready();
  await openSource(bowl);
  await click(article(bowl)+' [data-n-portion][data-item="1"]');
  const second='dialog [data-items] [data-grams="1"]';
  await wait(()=>js('document.activeElement?.dataset.grams==="1"'),'复合菜品未定位至所选食材');
  await wait(async()=>!!await read('.meal-day-preview summary'),'未读到复合菜品预览');
  await hit(second);
  await fill(second,105);
  assert.equal(await read('dialog [data-items] [data-grams="0"]','value'),'180');
  assert.equal(await read('dialog [data-dish-portion="0"]','value'),'300');
  await click('dialog [data-close]');
  assert.equal((await state()).meals.find(m=>m.id===bowl.id).dishes[0].items[1].grams,120);
});
