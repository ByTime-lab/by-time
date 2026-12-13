import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,url,view,click,wait,fill,submit,language,shot})=>{
  await view(390,844);
  await send('Page.addScriptToEvaluateOnNewDocument',{
    source:"try { localStorage.setItem('bytime-mode','personal'); } catch {}"
  });
  await send('Page.navigate',{url});
  await wait(()=>js('!!document.querySelector(".training-card")'),'首页未打开');
  await language('个人首页');
  assert.match(await js('document.querySelector(".energy-card").innerText'),/还没有饮食记录/);
  for(const vital of ['pulse','respiratory-rate']){
    const text=await js(`document.querySelector('[data-vital="${vital}"]').innerText`);
    assert.match(text,/—/);
    assert.match(text,/暂无数据/);
  }

  function api(path, options={}){
    const {method='GET',body}=options;
    return js(`fetch(${JSON.stringify('/api/'+path+'?mode=personal')},${JSON.stringify({
      method,
      headers:{'Content-Type':'application/json'},
      ...(body==null?{}:{body:JSON.stringify(body)})
    })}).then(async r=>{const data=await r.json();if(!r.ok)throw Error(data.error);return data})`);
  }
  const state=await api('state');
  const today=state.today;
  const slot='[data-daily-item=breakfast]';
  await click(slot+' .task-select');
  await js('dispatchEvent(new Event("focus"))');
  await wait(()=>js('!!document.querySelector("[data-current-task=breakfast]")'),'手选任务丢失');
  await click('.task-stage [data-task-do=manual]');
  assert.equal(await js('document.querySelector("dialog [name=name]").value'),'早餐');
  await click('dialog [data-close]');
  await click(slot+' .task-time');await fill('dialog [name=clock]','08:55');await submit();
  await wait(()=>js('document.querySelector("[data-daily-item=breakfast] .task-time").innerText==="08:55"'),'改时未生效');
  for(const [op,status] of [['skipped','skipped'],['undo','planned'],['done','done'],['undo','planned']]){
    await click(slot+' .task-options');await click('dialog [data-task-do='+op+']');
    await wait(()=>js(`document.querySelector('${slot}').dataset.status==='${status}'`),'日程状态未刷新');
  }
  assert.equal((await api('state')).meals.length,0,'日程勾选不能新增餐食');
  const weightExercise=state.exercises.find(row=>row.name==='杠铃深蹲');
  const bodyweightExercise=state.exercises.find(row=>row.name==='徒手深蹲');
  assert.ok(weightExercise&&bodyweightExercise,'缺少训练测试动作');
  const first=await api('workouts',{method:'POST',body:{date:today,exerciseId:weightExercise.id,sets:3,reps:8,weight:40,completedSets:0}});
  const second=await api('workouts',{method:'POST',body:{date:today,exerciseId:bodyweightExercise.id,sets:3,reps:10,weight:0,completedSets:0}});
  await js('dispatchEvent(new Event("focus"))');
  const edit='[data-work-edit="'+first.id+'"]';
  const toggle='[data-work="'+first.id+'"]';
  await wait(()=>js(`document.querySelector(${JSON.stringify(edit)})?.textContent.includes('40 公斤')`),'负重未显示');
  assert.match(await js(`document.querySelector('[data-work-edit="${second.id}"]').textContent`),/0 公斤/);
  for(const selector of [edit,toggle]){
    assert.equal(await js(`(()=>{
      const button=document.querySelector(${JSON.stringify(selector)});
      button.scrollIntoView({block:'center'});
      const r=button.getBoundingClientRect(), target=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
      return button.contains(target);
    })()`),true,'卡片的快捷入口遮挡了训练行按钮');
  }
  const status=()=>js(`document.querySelector(${JSON.stringify(toggle)})?.getAttribute('aria-pressed')`);
  assert.equal(await status(),'false');
  await click(edit);
  const weightFields='dialog[open] [data-workout-set] [data-set-field=weight]';
  await wait(()=>js(`document.querySelector(${JSON.stringify(weightFields)})?.value==="40"`),'单击动作没有打开对应记录');
  assert.equal(await js(`document.querySelectorAll(${JSON.stringify(weightFields)}).length`),3);
  await fill(weightFields,'42.5');
  await submit();
  await wait(()=>js(`document.querySelector(${JSON.stringify(edit)})?.textContent.includes('42.5 公斤')`),'保存后未更新负重');
  const groupToggle='.work-entry:has('+edit+') [data-work]';
  const groupSetCount=async()=> (await api('state')).workouts.filter(row=>row.date===today&&row.exerciseId===weightExercise.id)
    .reduce((sum,row)=>sum+row.completedSets,0);
  assert.equal(await groupSetCount(),0,'编辑动作不应改变完成状态');
  for(let count=1;count<=3;count++){
    await click(groupToggle);
    await wait(async()=>await groupSetCount()===count,'圆形按钮应每次完成一组');
    await wait(()=>js(`!document.querySelector(${JSON.stringify(groupToggle)})?.disabled`),'训练卡片未重新加载');
  }
  assert.equal(await js('!!document.querySelector("dialog[open]")'),false);
  await click(groupToggle);
  await wait(async()=>await groupSetCount()===2,'再次点击圆形按钮应撤销一组');

  await api('metrics',{method:'POST',body:{date:today,pulse:62}});
  const dishName='dialog[open] [data-dish-name="0"]';
  const portion='dialog[open] [data-dish-portion="0"]';
  const dishStatus='dialog[open] [data-dish-energy-status="0"]';
  const reference='dialog[open] [data-dish-reference="0"]';
  const unresolvedName='自家炖牛肉';
  const pending='.energy-card [data-energy-pending]';
  const textOf=selector=>js(`document.querySelector(${JSON.stringify(selector)})?.innerText`);
  const valueOf=selector=>js(`document.querySelector(${JSON.stringify(selector)})?.value`);
  const meter=()=>textOf('.meter-number');
  const findMeal=async name=>(await api('state')).meals.find(meal=>meal.dishNames.includes(name));
  const openMeal=()=>click('.energy-card [data-action=meal]');
  await openMeal();
  await fill(dishName,unresolvedName);
  await wait(async()=>/未匹配/.test(await textOf(dishStatus)),'菜名未匹配时没有立即提示');
  await fill(portion,'150');
  assert.match(await textOf(dishStatus),/未匹配/);
  await submit();
  await wait(async()=>String(await textOf(pending)).includes(unresolvedName),'首页未指出该菜的热量待补');
  assert.equal(await meter(),'—','没有营养参考的菜名不应显示成零千卡');
  const recorded=await findMeal(unresolvedName);
  assert.equal(recorded.date,today);
  assert.equal(recorded.dishes[0].totals,null);

  await click('#mobile-nav [href="#nutrition"]');
  await wait(()=>js('location.hash==="#nutrition"'),'未进入饮食日历');
  const rice=state.foods.find(food=>food.name==='米饭');
  await api('meals',{method:'POST',body:{date:today,name:'午餐',dishes:[{name:'米饭',items:[{foodId:rice.id,grams:150}]}]}});
  await click('#mobile-nav [href="#home"]');
  await wait(async()=>await meter()==='174','回到首页后能量未更新');
  assert.match(await textOf(pending),new RegExp(unresolvedName),'有其他热量时仍应说明哪些记录待补');
  assert.match(await textOf('[data-vital="pulse"]'),/62[\s\S]*今日身体记录/);
  assert.match(await textOf('[data-vital="respiratory-rate"]'),/暂无数据/);
  assert.ok(await js(`(()=>{
    const button=document.querySelector(${JSON.stringify(pending)});
    button.scrollIntoView({block:'center'});
    const rect=button.getBoundingClientRect();
    return button.contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2));
  })()`),'卡片的快捷入口遮挡了补充热量按钮');

  await click(pending);
  await wait(async()=>await valueOf(dishName)===unresolvedName,'首页补充入口未打开原有记录');
  const beef=state.foods.find(food=>food.name==='煎熟牛肉碎');
  assert.ok(beef,'缺少用于回归验证的熟牛肉参考值');
  await fill('dialog[open] [data-search]','煎熟牛肉碎');
  await fill('dialog[open] [data-food]',String(beef.id));
  await fill('dialog[open] [data-amount]','120');
  await click('dialog[open] [data-fx=add-food]');
  const expectedEnergy=async(selector,pattern)=>wait(async()=>pattern.test(await textOf(selector)),'本机热量预览未更新 '+pattern);
  await expectedEnergy('dialog[open] [data-summary]',/276 千卡/);
  await submit();
  await wait(async()=>await meter()==='450','补齐食材以后首页能量未更新');
  assert.equal(await textOf(pending),undefined,'热量补齐后仍提示待补');
  const updated=(await api('state')).meals.filter(meal=>meal.dishNames.includes(unresolvedName));
  assert.deepEqual(updated.map(meal=>[meal.id,meal.totals.kcal]),[[recorded.id,276]],'补录应该更新原餐食');

  await openMeal();
  await fill(dishName,'红烧牛肉');
  assert.match(await textOf(dishStatus),/183\.2 千卡／百克/);
  await fill(portion,'150');
  await expectedEnergy(dishStatus,/274\.8 千卡/);
  await submit();
  await wait(async()=>await meter()==='724.8','红烧牛肉的整菜估算未计入首页');
  const braisedBeef=await findMeal('红烧牛肉');
  assert.equal(braisedBeef.dishes[0].referenceDishId,2000000001);
  assert.equal(braisedBeef.totals.kcal,274.8);

  await openMeal();
  await fill(dishName,'糖醋里脊');
  await fill(portion,'100');
  assert.match(await textOf(dishStatus),/同名菜有多个参考配方/);
  assert.equal(await valueOf(reference),'','同名菜不应自动选中某一来源');
  assert.match(await textOf('dialog[open] [data-summary]'),/热量待估算/);
  const studyChoice=state.dishReferences.find(row=>row.name==='糖醋里脊'&&row.category==='鲁菜');
  assert.ok(studyChoice,'缺少糖醋里脊鲁菜配方');
  await fill(reference,String(studyChoice.id));
  await expectedEnergy(dishStatus,/339\.22 千卡/);
  await submit();
  const sweetSour=await findMeal('糖醋里脊');
  assert.equal(sweetSour.dishes[0].referenceDishId,studyChoice.id);
  assert.equal(sweetSour.totals.kcal,339.22);

  await click('#mobile-nav [href="#nutrition"]');
  await click('[data-fx="edit-meal"][data-mid="'+braisedBeef.id+'"]');
  await fill(portion,'200');
  await expectedEnergy(dishStatus,/366\.4 千卡/);
  await submit();
  const editedBeef=await findMeal('红烧牛肉');
  assert.equal(editedBeef.id,braisedBeef.id);
  assert.equal(editedBeef.dishes[0].referenceDishId,braisedBeef.dishes[0].referenceDishId);
  assert.equal(editedBeef.totals.kcal,366.4);
  await click('[data-fx="edit-meal"][data-mid="'+braisedBeef.id+'"]');
  await fill('dialog[open] [data-search]','煎熟牛肉碎');
  await fill('dialog[open] [data-food]',String(beef.id));
  await fill('dialog[open] [data-amount]','120');
  await click('dialog[open] [data-fx=add-food]');
  await expectedEnergy('dialog[open] [data-summary]',/全餐约 276 千卡/);
  await submit();
  const customBeef=await findMeal('红烧牛肉');
  assert.equal(customBeef.dishes[0].referenceDishId,undefined);
  assert.equal(customBeef.totals.kcal,276,'实际食材估算应替换整菜参考值');
  await click('#mobile-nav [href="#home"]');
  await wait(async()=>await meter()==='1,065.2','修改成食材后首页能量未更新');

  await view(320,820);
  await language('三百二十像素首页');
  await view(390,950);
  await js('window.scrollTo(0,0)');
  await shot('home-workouts-vitals');
  console.log('通过 首页负重、体征空状态、未匹配菜品补录、整菜估算、同名菜参考选择与食材覆盖');
});
