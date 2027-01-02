// The demo's lunch path uses its seeded agenda, not the user's profile.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async({js,send,url,wait,view,shot,language,fill,confirmOnce})=>{
  await view(390,844);
  await send('Page.navigate',{url});
  const read=(selector,key='innerText')=>js('document.querySelector('+JSON.stringify(selector)+')?.'+key);
  const shown=q=>wait(()=>read(q,'getClientRects().length'),'找不到 '+q);
  const api=path=>js('fetch('+JSON.stringify('/api/'+path+(path.includes('?')?'&':'?')+'mode=demo')+').then(r=>r.json())');
  async function press(q){
    await shown(q);
    const coords=await js('(()=>{const el=document.querySelector('+JSON.stringify(q)+');'+
      'el.scrollIntoView({block:"center",behavior:"instant"});const r=el.getBoundingClientRect();'+
      'const x=r.x+r.width/2,y=r.y+r.height/2;return !el.disabled&&el.contains(document.elementFromPoint(x,y))?{x,y}:null})()');
    assert.ok(coords,'按钮被遮挡或不可操作 '+q);
    for(const type of ['mousePressed','mouseReleased'])
      await send('Input.dispatchMouseEvent',{type,...coords,button:'left',clickCount:1});
  }
  const snap=async name=>{
    await language(name);
    assert.ok(await js("[...document.querySelectorAll('dialog,.nut-budget,.nut-page,[data-menu],.meal-day-preview,.nut-contributions')].filter(x=>x.getClientRects().length).every(x=>x.scrollWidth<=x.clientWidth+1)"),name+' 内容溢出');
    await shot('meal-demo-'+name);
  };
  const pick='[data-daily-item="lunch"] [data-task-do=select]';
  await shown(pick);
  const before=await api('state');
  const day=before.today;
  assert.equal(before.energyDay.budget.actual.kcal,511.4);
  assert.equal(before.energyDay.budget.reserved.kcal,939);
  const plan=({token,...value})=>value; // A real edit changes the day revision even for dinner.
  const dinner=plan(before.plannedMeals.find(m=>m.date===day&&m.key==='dinner'));
  await press(pick);
  await press('[data-current-task=lunch] [data-task-do=execute]');
  const card='[data-menu=lunch]';
  await shown(card);
  await shown('[data-n-confirm]');
  await wait(()=>js('document.activeElement?.dataset.menu==="lunch"'),'从首页没有定位到午餐计划',1800);
  const breakfast=before.meals.find(m=>m.date===day&&m.name==='早餐');
  const source='[data-n-source="'+breakfast.id+'"]', legacy='[data-rv-row="'+breakfast.id+'"]';
  assert.equal(breakfast.dishes.length,0);
  assert.match(await read('[data-n-day="'+day+'"]','title'),/食材 3 项/);
  assert.doesNotMatch(await read(legacy),/待补菜名/);
  await press(source);
  await shown(legacy+' .nut-part');
  for(const food of breakfast.items){
    assert.ok((await read(legacy)).includes(food.name));
    assert.ok((await read(legacy)).includes(food.grams+' 克'));
  }
  assert.ok((await read(legacy)).includes('511.4'));
  assert.equal(await read(legacy+' [data-n-portion]'),undefined);
  assert.equal((await api('state')).mealSnapshot,before.mealSnapshot);
  await snap('breakfast-390');
  await press(legacy+' summary');
  await press(card+' summary');
  const rice=card+' [data-grams="0"]', preview=card+' [data-menu-preview]';
  await press(card+' [data-menu-half="0"]');
  assert.equal(await read(rice,'value'),'100');
  assert.equal(await read(card+' [data-menu-half="0"]','ariaPressed'),'true');
  await wait(async()=>/本餐约 349 千卡/.test(await read(preview)),'未试算半份米饭');
  assert.match(await read(preview),/晚餐预留 474 千卡.*可安排 865\.6 千卡/s);
  await fill(rice,165);
  await fill(rice,125);
  assert.equal(await read(card+' [data-menu-half="0"]','ariaPressed'),'false');
  await wait(async()=>/本餐约 378 千卡/.test(await read(preview)),'实际克数没有覆盖半份');
  await press('[data-n-span="28"]');
  await shown(rice);
  assert.equal(await read(rice,'value'),'125');
  await press(card+' [data-menu-half="0"]');
  assert.equal(await read(rice,'value'),'100');
  await press('[data-n-span="7"]');
  await shown(rice);
  assert.equal(await read(rice,'value'),'100');
  assert.equal(await read(card+' [data-menu-half="0"]','ariaPressed'),'true');
  await wait(async()=>/本餐约 349 千卡/.test(await read(preview)),'重复点半份不能继续折半');
  assert.equal((await api('state')).energyDay.budget.reserved.kcal,939);
  await js('document.querySelector("[data-menu=lunch]").scrollIntoView({block:"center"})');
  await snap('lunch-390');
  const dinnerCard='[data-menu=dinner] ', fish=dinnerCard+'[data-grams="1"]';
  await press(dinnerCard+'summary');
  await fill(fish,130);
  await wait(async()=>/436\.5 千卡/.test(await read(dinnerCard+'[data-menu-preview]')),'晚餐试算未更新');
  // Drop the reply only after the real local server has persisted the food.
  await js(`(()=>{
    const native=window.fetch;let first;
    window.mealRetry=false;
    window.fetch=async(...args)=>{
      const result=await native(...args);
      if(new URL(args[0],location.href).pathname==='/api/meal-plans'&&args[1].method==='POST'){
        if(!first){first=args[1].body;throw Error('合成响应丢失')}
        window.mealRetry=args[1].body===first&&(await result.clone().json()).replayed===true;
        window.fetch=native;
      }
      return result;
    };
  })()`);
  confirmOnce(/确认已吃过 .*米饭 约 100 克.*349 千卡.*午餐/);
  await press(card+' [data-menu-action=eat]');
  await wait(()=>js('window.mealRetry'),'未核对已提交但响应丢失的午餐',3200);
  const actual=async grams=>{
    const corrected=grams===150;
    await wait(async()=>await read('.nut-kcal b')===(corrected?'918.4':'860.4'),'今日能量没有更新');
    const state=await api('state'), rows=state.meals.filter(m=>m.date===day&&m.name==='午餐');
    assert.equal(rows.length,1);
    assert.equal(rows[0].dishes[0].portionGrams,grams);
    assert.equal(rows[0].dishes[0].items[0].grams,grams);
    assert.equal(rows[0].dishes[0].amountSource,corrected?'weighed':'estimate');
    assert.equal(rows[0].dishes[1].amountSource,null);
    assert.equal(state.energyDay.budget.estimated,!corrected);
    assert.deepEqual(state.plannedMeals.filter(m=>m.date===day).map(plan),[dinner]);
    assert.equal(state.agenda.items.find(task=>task.key==='lunch').status,'done');
    const budget=state.energyDay.budget;
    assert.deepEqual(budget.actual,corrected?{kcal:918.4,protein:73.74,carbs:95.03,fat:26.81}:{kcal:860.4,protein:72.44,carbs:82.08,fat:26.66});
    assert.deepEqual(budget.remaining,corrected?{kcal:1281.6,protein:66.26,carbs:164.97,fat:40.19}:{kcal:1339.6,protein:67.56,carbs:177.92,fat:40.34});
    assert.deepEqual(budget.available,corrected?{kcal:807.6,protein:22.98,carbs:104.53,fat:32.71}:{kcal:865.6,protein:24.28,carbs:117.48,fat:32.86});
    assert.deepEqual((await api('next-meal')).budget,budget);
    for(const span of [1,7,28])assert.deepEqual((await api('energy?trend=1&date='+day+'&days='+span)).items.at(-1).budget,budget);
    return rows[0].id;
  };
  const first=await actual(100);
  await shown('[data-receipt=undo]');
  assert.match(await read('.meal-receipt'),/午餐/);
  await snap('receipt-390');
  const recover=dinnerCard+'[data-menu-restore]';
  assert.equal(await read(fish,'value'),'160');
  assert.equal(await read(recover,'innerText'),'恢复刚填的份量');
  await press(recover);
  await shown(fish);
  assert.equal(await read(fish,'value'),'130');
  await wait(async()=>/436\.5 千卡.*903\.1 千卡/s.test(await read(dinnerCard+'[data-menu-preview]')),'恢复后没有使用新的午餐余量');
  assert.equal((await api('state')).energyDay.budget.reserved.kcal,474);
  await press(dinnerCard+'[data-menu-reset]');
  assert.equal(await read(fish,'value'),'160');
  await press('[data-receipt=undo]');
  await wait(async()=>/已恢复午餐计划/.test(await read('.meal-receipt')),'撤销实吃后没有读回原午餐计划');
  await shown(card);
  const reverted=await api('state');
  assert.equal(reverted.meals.some(m=>m.id===first),false);
  assert.equal(reverted.agenda.items.find(m=>m.key==='lunch').status,'planned');
  assert.deepEqual(reverted.energyDay.budget,before.energyDay.budget);
  assert.deepEqual(reverted.plannedMeals.filter(m=>m.date===day).map(plan),before.plannedMeals.filter(m=>m.date===day).map(plan));
  await press('[data-receipt=close]');
  await press(card+' summary');
  assert.equal(await read(rice,'value'),'200');
  await press(card+' [data-menu-half="0"]');
  confirmOnce(/确认已吃过 .*米饭 约 100 克.*349 千卡.*午餐/);
  await press(card+' [data-menu-action=eat]');
  const id=await actual(100);
  await shown('[data-receipt=undo]');
  await press('[data-receipt=close]');
  const correction=async()=>{
    await press('[data-n-source="'+id+'"]');
    await press('[data-rv-row="'+id+'"] [data-n-portion="0"]');
    await shown('dialog [data-items] [data-grams]');
    await fill('dialog [data-items] [data-grams]',150);
    await fill('dialog [data-dish-amount-source="0"]','weighed');
    await wait(async()=>(await read('.meal-day-preview summary'))?.includes('860.4 → 918.4 千卡'),'更正预览没有反映份量调整');
    assert.match(await read('.meal-day-preview summary'),/晚餐预留 474 千卡.*可安排 807\.6 千卡/s);
    assert.equal((await api('state')).energyDay.budget.actual.kcal,860.4);
    await press('dialog button[type=submit]');
    await shown('[data-receipt=undo]');
    assert.equal(await actual(150),id);
  };
  await view(1360,960);
  await correction();
  await snap('corrected-1360');
  await view(320,820);
  await press('[data-receipt=undo]');
  assert.equal(await actual(100),id);
  await snap('undo-320');
  await view(390,844);
  await correction();
  await send('Page.reload');
  await shown('[data-n-confirm]');
  assert.equal(await actual(150),id);
  assert.equal(await read(recover),undefined);
  assert.equal(await read(fish,'value'),'160');
  await press('.nut-head [data-action=next-meal]');
  const replace='dialog [data-nm-replace=dinner]';
  await shown(replace);
  const available='dialog [data-budget=available] b';
  const freeLabel='dialog [data-budget=available] span';
  assert.equal(await read(available),'807.6');
  assert.equal(await read(freeLabel),'另可安排');
  await snap('next-390');
  await press(replace);
  await shown('dialog [data-nm-cancel]');
  assert.equal(await read(available),'1,281.6');
  assert.equal(await read(freeLabel),'晚餐可安排');
  await press('dialog [data-nm-cancel]');
  await shown(replace);
  assert.equal(await read(freeLabel),'另可安排');
  assert.equal(await read(available),'807.6');
  await press('dialog [data-nm-slot=lunch]');
  await shown('dialog [data-nm-use]');
  assert.match(await read('dialog [data-nm-suggestions]'),/午餐计划已完成/);
  assert.equal(await read('dialog [data-nm-plan]'),undefined);
  await press('dialog [data-close]');
  assert.equal(await actual(150),id);
  // Only today's agenda moves. A scheduled dinner must not carry the original
  // menu's clock in one view and the new time in another.
  await press('#mobile-nav [href="#home"]');
  const dinnerTime='[data-daily-item=dinner] .task-time';
  await press(dinnerTime);
  await fill('dialog [name=clock]','21:10');
  await press('dialog .daily-edit [type=submit]');
  await wait(async()=>await read(dinnerTime)==='21:10','首页晚餐时间未改变');
  await press('#mobile-nav [href="#nutrition"]');
  await shown('[data-n-confirm]');
  const moved=await api('state');
  assert.equal(moved.energyDay.budget.plans[0].start,'20:30','原计划时间不应被日程覆盖');
  assert.deepEqual((await api('energy?days=1&trend=1')).items[0].displayTimes,{dinner:'21:10'});
  assert.equal((await api('energy?days=1')).items[0].displayTimes,undefined);
  assert.equal((await api('export')).energyDay.displayTimes,undefined);
  assert.match(await read(dinnerCard+'h3'),/21:10 晚餐/);
  await press('.nut-details .nut-budget summary');
  assert.match(await read('.nut-details [data-n-plan-source=dinner]'),/晚餐 21:10/);
  await press('.nut-head [data-action=next-meal]');
  await shown(replace);
  assert.match(await read('dialog .nm-held span'),/21:10 晚餐已安排/);
  await press('dialog .nut-budget summary');
  assert.match(await read('dialog .nut-budget [data-n-plan-source=dinner]'),/晚餐 21:10/);
  assert.equal(await read(available),'807.6');
  await snap('rescheduled-390');
  await press('dialog [data-close]');
  assert.equal(await actual(150),id);
  // A second window changes the dinner time after the user edited the fish.
  // Re-reading may offer the same draft again, never silently accept it.
  await press(dinnerCard+'summary');
  await fill(fish,128);
  await wait(async()=>/434 千卡/.test(await read(dinnerCard+'[data-menu-preview]')),'晚餐试算未显示');
  const retime=async clock=>{
    const task=(await api('state')).agenda.items.find(t=>t.key==='dinner');
    const data=JSON.stringify({task:'dinner',clock,revision:task.revision});
    assert.ok(await js("fetch('/api/daily-task?mode=demo&date="+day+"',{method:'PUT',headers:{'Content-Type':'application/json'},body:"+JSON.stringify(data)+"}).then(r=>r.ok)"));
  };
  const reload=dinnerCard+'[data-menu-reload]';
  await retime('20:55');
  confirmOnce(/确认已吃过 .*清蒸鱼 128 克.*434 千卡.*晚餐/);
  await press(dinnerCard+'[data-menu-action=eat]');
  await shown(reload);
  assert.equal(await read(fish,'value'),'128');
  assert.equal(await actual(150),id);
  await snap('clock-conflict-390');
  await press(reload);
  await shown(recover);
  assert.match(await read(dinnerCard+'h3'),/20:55 晚餐/);
  assert.equal(await read(fish,'value'),'160');
  await press(recover);
  await shown(fish);
  assert.equal(await read(fish,'value'),'128');
  await retime('21:10');
  await fill(fish,132);
  await shown(reload);
  await press(reload);
  await shown(recover);
  assert.match(await read(dinnerCard+'h3'),/21:10 晚餐/);
  await press(recover);
  await shown(fish);
  assert.equal(await read(fish,'value'),'132');
  await press(dinnerCard+'[data-menu-reset]');
  assert.equal(await read(fish,'value'),'160');
  assert.equal(await actual(150),id);
  // Between a successful response and read-back, a different tab may correct
  // the same record. A receipt is not evidence that its original weight still holds.
  await js(`(()=>{
    const native=window.fetch;
    window.fetch=async(...args)=>{
      const result=await native(...args);
      if(new URL(args[0],location.href).pathname==='/api/meal-plans'&&args[1].method==='POST'){
        window.fetch=native;
        const {id,revision}=await result.clone().json();
        const state=await native('/api/state?mode=demo').then(r=>r.json());
        const dishes=state.meals.find(m=>m.id===id).dishes.map((d,i)=>{
          const grams=i===1?130:d.portionGrams;
          return {name:d.name,portionGrams:grams,items:[{foodId:d.items[0].foodId,grams}]};
        });
        const other=await native('/api/meals/'+id+'?mode=demo',{method:'PUT',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({name:'晚餐',date:state.today,revision,journalVersion:state.journalVersion,requestId:crypto.randomUUID(),dishes})});
        window.otherMealChanged=other.ok;
      }
      return result;
    };
  })()`);
  confirmOnce(/确认已吃过 .*清蒸鱼 160 克.*474 千卡.*晚餐/);
  await press(dinnerCard+'[data-menu-action=eat]');
  await wait(async()=>/记录已有变化/.test(await read('#shell-toast')),'回执之后的改动没有读回');
  assert.equal(await js('window.otherMealChanged'),true);
  await wait(async()=>await read('.nut-kcal b')==='1,354.9','没有按最新份量刷新晚餐');
  const final=await api('state');
  assert.equal(final.meals.filter(m=>m.date===day&&m.name==='晚餐').length,1);
  assert.equal(final.energyDay.budget.actual.kcal,1354.9);
  assert.equal(final.energyDay.budget.reserved.kcal,0);
  console.log('演示午餐从日程到半份米饭、更正、撤销、刷新、晚餐预留与日周月回读通过。');
},{agentDemo:true});
