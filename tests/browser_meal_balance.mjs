import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,view,wait,click,fill,submit,language,shot,url})=>{
  await view(1440,950);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal');window.confirm=()=>true"});
  await send('Page.navigate',{url});
  await wait(()=>js('Boolean(window.ByTimeNutrition)'),'饮食日历未加载');
  const call=async (route,method='GET',value)=>{
    return js(`(async()=>{
      const response=await fetch(${JSON.stringify('/api/'+route+(route.includes('?')?'&':'?')+'mode=personal')},{
        method:${JSON.stringify(method)},headers:{'Content-Type':'application/json'},
        body:${value===undefined?'undefined':JSON.stringify(JSON.stringify(value))}
      });
      const result=await response.json();
      if(!response.ok)throw Error(result.error||response.status);
      return result;
    })()`);
  };
  const {today}=await call('state');
  const day=n=>new Date(Date.parse(today+'T00:00:00Z')-n*86400000).toISOString().slice(0,10);
  const text=q=>js(`document.querySelector(${JSON.stringify(q)})?.innerText||''`);
  const state=()=>call('state');
  const next=()=>call('next-meal?date='+today);
  const waitValue=v=>wait(async()=>(await text('.nut-kcal b'))===String(v),'当日能量未更新 '+v);
  const waitReady=()=>wait(()=>js('!!document.querySelector("[data-n-confirm]")'),'未读取到日期版本');
  const go=async()=>{
    await send('Page.navigate',{url:url+'/?v='+Date.now()+'#nutrition'});
    await waitReady();
  };
  const rice=(grams,date=today)=>({date,name:'午餐',dishes:[{name:'米饭',portionGrams:grams,items:[{foodId:1,grams}],amountSource:'weighed'}]});
  await call('profile','PUT',{profileRevision:(await call('state')).profileRevision,energyTarget:2120,proteinTarget:115,carbsTarget:225,fatTarget:60});
  await call('meals','POST',rice(110));
  await call('meals','POST',{date:day(1),name:'加餐',dishes:[{name:'无糖饮料',items:[]}],
    labelSource:'标签',labelValues:{kcal:0,fat:0}});
  await call('nutrition-day','PUT',{date:day(1),completed:true});
  await call('meals','POST',rice(204,day(3)));
  await go();
  await waitValue(127.6);
  const point=i=>'[data-n-point="'+day(i)+'"]';
  const kind=i=>js(`document.querySelector('${point(i)}').dataset.nState`);
  assert.equal(await kind(1),'zero');
  assert.equal(await kind(2),'empty');
  assert.match(await text('.nut-mean'),/有效 1 天.*日均 0 千卡/);
  await click('[data-n-metric=protein]');
  assert.equal(await kind(1),'missing');
  assert.match(await text('.nut-mean'),/有效 0 天/);
  await click('[data-n-span="28"]');
  await js(`document.querySelector('${point(0)}').focus()`);
  const press=async key=>{
    for(const type of ['keyDown','keyUp'])await send('Input.dispatchKeyEvent',{type,key});
  };
  await press('ArrowLeft');
  await wait(()=>js(`document.activeElement?.dataset.nPoint==='${day(1)}'`),'键盘未切换到昨天');
  await waitReady();
  assert.match(await text('.nut-chart-top'),/蛋白质 待补/);
  await press('Home');
  await wait(()=>js(`document.activeElement?.dataset.nPoint==='${day(27)}'`),'首日不可用');
  await press('End');
  await wait(()=>js(`document.activeElement?.dataset.nPoint==='${today}'`),'末日不可用');
  await waitReady();
  // Retain the focused date and a keyboard entry point when narrowing the range.
  await press('Home');
  await wait(()=>js(`document.activeElement?.dataset.nPoint==='${day(27)}'`),'再次选中首日失败');
  await click('[data-n-span="7"]');
  assert.equal(await js("document.querySelector('[data-n-point][aria-pressed=true]')?.dataset.nPoint"),day(27));
  assert.equal(await js("document.querySelectorAll('[data-n-point][tabindex=\"0\"]').length"),1);
  await click('[data-n-today]');
  await waitReady();
  await click('[data-n-span="28"]');
  assert.match(await text('[data-n-readout]'),/未记完/);
  assert.match(await text('.nut-mean'),/有记录 3 天/);
  await click('[data-n-metric=carbs]');
  assert.match(await text('.nut-chart-top'),/碳水/);
  await click('[data-n-metric=fat]');
  assert.match(await text('.nut-chart-top'),/脂肪/);
  await click('[data-n-metric=kcal]');
  for(const width of [360,390,1280,1440]){
    await view(width,910);
    await js(`document.documentElement.dataset.theme=${JSON.stringify([390,1280].includes(width)?'light':'dark')};window.scrollTo(0,0)`);
    await language('摄入趋势 '+width);
    assert.ok(await js('document.querySelector(".nut-head h1").offsetHeight<55'),'标题挤压换行');
    assert.equal(await js(`[...document.querySelectorAll('.nut-head button')].every(b=>{
      const r=b.getBoundingClientRect();return b.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))
    })`),true,'饮食快捷操作相互遮挡');
    assert.equal(await js('document.querySelectorAll("[data-n-point]").length'),28);
    await shot('balance-'+width);
  }
  await view(390,880);
  await click(point(0));
  await click('.nut-dish summary');
  await language('餐次食材明细');
  await shot('balance-dish-390');
  await click('[data-n-portion]');
  await wait(()=>js('document.activeElement.dataset.dishPortion==="0"'),'未进入单一食材的分量');
  await fill('dialog [data-items] [data-grams]',145);
  assert.equal(await js('document.activeElement.value'),'145','改单一食材要更新菜品分量');
  await wait(async()=>/127.6 → 168.2 千卡/.test(await text('dialog .meal-day-preview summary')),'未显示编辑后的全天小计');
  assert.equal((await state()).summary.kcal,127.6);
  await click('dialog .meal-day-preview summary');
  assert.match(await text('dialog .meal-day-preview'),/蛋白质.*→/);
  await language('分量修改预览');
  await shot('balance-edit-390');
  await submit();
  await waitValue(168.2);
  await waitReady();
  assert.equal((await next()).remaining.kcal,1951.8);
  assert.equal((await state()).meals.filter(m=>m.date===today).length,1);
  await wait(()=>js('!!document.querySelector("[data-receipt=undo]")'),'没有撤销按钮');
  await click('[data-receipt=undo]');
  await waitValue(127.6);
  assert.equal((await next()).remaining.kcal,1992.4);
  await waitReady();
  await click('[data-fx=delete-meal]');
  await click('dialog [data-fx=remove]');
  await wait(async()=>!(await state()).meals.some(m=>m.date===today),'删除未生效');
  await click('[data-receipt=undo]');
  await waitValue(127.6);
  await waitReady();
  // Lose the browser response, including one receipt lookup. The preceding write really committed.
  await js(`(()=>{
    const native=window.fetch;let receipts=0;
    window.fetch=async(...args)=>{
      const result=await native(...args);
      const path=new URL(args[0],location.href).pathname;
      if(path==='/api/meals/receipt'&&receipts++===0)throw Error('合成断线');
      if(path==='/api/meals'&&args[1]?.method==='POST')throw Error('合成断线');
      return result;
    };
  })()`);
  await click('.nut-details [data-fx=meal]');
  await fill('dialog [data-dish-name="0"]','米饭');
  await fill('dialog [data-dish-portion="0"]',100);
  await click('dialog button[type=submit]');
  await wait(async()=>/待核对/.test(await text('dialog')),'没有显示保存结果待核对');
  await submit();
  await waitValue(243.6);
  assert.equal((await state()).meals.filter(m=>m.date===today).length,2);
  await call('meal-plans','POST',{date:today,key:'lunch',action:'add',confirm:true,items:[{foodId:1,grams:110}]});
  await go();
  await waitValue(243.6);
  await click('[data-menu-action=link]');
  await wait(()=>js('!document.querySelector("[data-menu]")'),'已有午餐关联失败');
  assert.equal((await state()).summary.kcal,243.6);
  await click('[data-n-confirm=true]');
  await wait(()=>js('!!document.querySelector("[data-n-confirm=false]")'),'确认当天失败');
  const report=await call('weekly?date='+today);
  assert.deepEqual([report.validDays,report.averageKcal],[2,122]);
  await go();
  assert.match(await text('.nut-mean'),/有效 2 天.*日均 121.8 千卡/);
  await waitValue(243.6);
  await click(point(1));
  await waitReady();
  await click('.nut-meal [data-fx=edit-meal]');
  await fill('dialog [name=kcal]',18.45);
  await submit();
  await waitValue(18.45);
  await click('[data-receipt=undo]');
  await waitValue(0);
  const label=(await state()).meals.find(m=>m.date===day(1));
  assert.deepEqual(label.labelValues,{kcal:0,fat:0});
  assert.equal(label.dishes[0].portionGrams,null);
  // Another window changed the selected day after rendering. Its unseen meal
  // cannot be included in the old window's confirmation.
  await click('[data-n-today]');
  await waitReady();
  await call("meals","POST",{...rice(100),name:"加餐"});
  await click('[data-n-confirm]');
  await waitValue(359.6);
  assert.equal((await state()).energyDay.completed,false);
  await js('location.hash="profile"');
  await wait(()=>js('!!document.querySelector("[data-fx=switch-mode]")'),'切换入口未出现');
  await call("meals","POST",{...rice(100),name:"加餐",dishes:[{name:"下午加餐",items:[{foodId:1,grams:100}]}]});
  await js('location.hash="nutrition"');
  await waitValue(475.6);
  assert.equal(await js('document.querySelectorAll("[data-rv-row]").length'),4);
  await waitReady();
  // A profile-only change has no meal revision. Entering the chart
  // must refresh both the home allowance and history target together.
  await js('location.hash="profile"');
  await wait(()=>js('!!document.querySelector("[data-fx=switch-mode]")'),'未回到个人档案');
  const previous=(await state()).mealSnapshot;
  await call('profile','PUT',{profileRevision:(await state()).profileRevision,energyTarget:2310});
  const trend=await call('energy?date='+today+'&days=7');
  assert.equal((await state()).mealSnapshot,previous);
  assert.equal(trend.profileRevision,(await state()).profileRevision);
  await js('location.hash="nutrition"');
  await wait(()=>js("document.querySelector('[data-n-readout]')?.innerText.includes('2,310')"),'修改后的目标未显示');
  await waitReady();
  assert.match(await text('.nut-readout'),/2,310/);
  // If another writer commits between *every* pair of reads, do not spin.
  await js('location.hash="profile"');
  await wait(()=>js('!!document.querySelector("[data-fx=switch-mode]")'),'档案入口未出现');
  await js(`(()=>{
    const native=window.fetch;
    window.races=0;
    window.fetch=async(...args)=>{
      if(new URL(args[0],location.href).pathname==='/api/energy'){
        window.races++;
        const response=await native(...args);
        const data=await response.json();
        data.mealSnapshot='another-'+window.races;
        return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
      }
      return native(...args);
    };
    window.endRaces=()=>window.fetch=native;
  })()`);
  await js('location.hash="nutrition"');
  await wait(()=>js('!!document.querySelector("[data-n-retry]")'),'连续变化时未暂停自动重读');
  assert.equal(await js('window.races'),2);
  assert.equal(await js("document.querySelector('[data-n-status]')?.dataset.nStatus"),'unavailable');
  assert.equal(await js("!!document.querySelector('[data-n-confirm]')"),false);
  await js('window.endRaces()');
  await click('[data-n-retry]');await waitReady();await waitValue(475.6);
  assert.equal(await js("!!document.querySelector('[data-n-confirm]')"),true);
  // Hold a real state response during navigation. The active profile remains
  // coherent while loading, then changes atomically after the response.
  await js('location.hash="profile"');
  await click('[data-fx=profile]');
  await click('dialog [data-close]');
  await js(`(()=>{
    const native=window.fetch;
    window.fetch=async(...args)=>{
      const addr=new URL(args[0],location.href);
      const result=await native(...args);
      if(addr.pathname==='/api/state'&&addr.searchParams.get('mode')==='demo'){
        await new Promise(resolve=>window.finishProfile=resolve);
      }
      return result;
    };
  })()`);
  await click('[data-fx=switch-mode]');
  await wait(()=>js('typeof window.finishProfile==="function"'),'档案切换未进入读取');
  await js('location.hash="nutrition"');
  await wait(()=>js('!!document.querySelector(".nut-head")'),'切换中无法定位页面');
  assert.equal(await js('document.querySelector("#content").inert'),true);
  assert.ok((await text('.nut-head')).includes('个人档案'));
  assert.ok((await text('.nut-details')).includes('下午加餐'));
  assert.equal(await js('localStorage.getItem("bytime-mode")'),'personal');
  await js('window.finishProfile()');
  await wait(async()=>(await text('.nut-head')).includes('演示数据'),'切换后未显示演示数据');
  assert.ok(!(await text('.nut-details')).includes('下午加餐'));
  assert.equal(await js('document.querySelector("#content").inert'),false);
  assert.equal(await js('localStorage.getItem("bytime-mode")'),'demo');
});
