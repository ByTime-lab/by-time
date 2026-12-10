import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,view,wait,click,fill,submit,language,url}) => {
  await view(390,844);
  await send('Page.addScriptToEvaluateOnNewDocument',{
    source:"try { localStorage.setItem('bytime-mode','personal'); } catch {}"
  });
  await send('Page.navigate',{url});
  const mealEntry='.coach-loop [data-action="next-meal"]';
  const trainingEntry='.coach-loop [data-action="next-training"]';
  const visible=selector=>js(`!!document.querySelector(${JSON.stringify(selector)})?.getClientRects().length`);
  const api=(path,method='GET',body)=>js(`fetch(${JSON.stringify('/api/'+path+(path.includes('?')?'&':'?')+'mode=personal')},${JSON.stringify({
    method,headers:{'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})
  })}).then(async response=>{const data=await response.json();if(!response.ok)throw Error(data.error);return data})`);
  await wait(()=>visible(mealEntry),'首页没有下一餐入口');
  await language('下一步首页');

  const state=await api('state');
  const today=state.today;
  const rice=state.foods.find(food=>food.name==='米饭');
  await api('profile','PUT',{proteinTarget:160,carbsTarget:260,fatTarget:70});
  await api('meals','POST',{date:today,name:'午餐',dishes:[
    {name:'米饭',amountSource:'weighed',items:[{foodId:rice.id,grams:120}]},
    {name:'自制汤',items:[]}
  ]});
  const before=await api('next-meal');
  assert.ok(before.suggestions.length,'当天有营养目标和记录时应给出候选菜');
  assert.ok(before.remaining.carbs<before.targets.carbs,'已记午餐应计入碳水差额');

  await click(mealEntry);
  await wait(()=>visible('dialog[open] [data-nm-suggestions]'),'下一餐没有读取推荐');
  await language('手机下一餐');
  await click('dialog[open] details:has([data-nm-prefs]) summary');
  await fill('dialog[open] [name="dislikes"]','西红柿');
  await click('dialog[open] [data-nm-save]');
  await wait(async()=>JSON.stringify((await api('next-meal')).preferences).includes('西红柿'),'未保存忌口');
  const filtered=await api('next-meal');
  assert.equal(filtered.suggestions.filter(dish=>/番茄|西红柿/.test(JSON.stringify(dish.ingredients))).length,0);
  assert.equal((await api('state')).meals.length,1,'查看推荐不应写入餐食');

  await click('dialog[open] [data-nm-use]');
  await wait(()=>visible('dialog[open] [data-dish-portion]'),'菜品没有进入待确认的餐食');
  assert.equal((await api('state')).meals.length,1);
  await fill('dialog[open] [data-dish-portion]','150');
  await submit();
  const recorded=await api('state');
  assert.equal(recorded.meals.length,2);
  assert.equal(recorded.meals.at(-1).dishes[0].portionGrams,150);
  assert.ok((await api('next-meal')).remaining.protein<before.remaining.protein);

  await click(trainingEntry);
  await wait(()=>visible('dialog[open] [data-close]'),'下一练没有打开');
  await language('手机下一练');
  assert.equal((await api('state')).workouts.length,0,'查看下一练不应创建训练');
  await click('dialog[open] [data-close]');

  const squat=state.exercises.find(exercise=>exercise.name==='杠铃深蹲');
  await api('profile','PUT',{goal:'提升力量',equipment:'杠铃、哑铃',trainingDays:3});
  await api('metrics','POST',{date:today,sleep:5,sleepQuality:4,fatigue:8});
  const plan=await api('workouts','POST',{date:today,exerciseId:squat.id,sets:4,reps:5,weight:50,completedSets:0});
  await click('[data-action="motion"]');
  await click('dialog[open] [data-squat-manual]');
  const confirmation='dialog[open] [data-squat-confirmation]';
  await wait(()=>visible(confirmation),'未显示深蹲数据核对表单');
  await fill(confirmation+' [name="exerciseId"]',squat.id);
  await fill(confirmation+' [name="reps"]','5');
  await fill(confirmation+' [name="weight"]','50');
  await click(confirmation+' details summary');
  await fill(confirmation+' [name="descent-0"]','1.4');
  await fill(confirmation+' [name="hold-0"]','0.3');
  await fill(confirmation+' [name="ascent-0"]','0.9');
  assert.equal((await api('state')).workouts.length,1,'核对深蹲前不能写入数据');
  await click(confirmation+' [data-squat-save]');
  await wait(async()=> (await api('state')).workouts.length===2,'确认后的深蹲未记入实际训练');
  const logged=(await api('state')).workouts;
  assert.equal(logged.find(row=>row.id===plan.id).completedSets,0,'原来的计划不能被核对流程覆盖');
  const actual=logged.find(row=>row.id!==plan.id);
  assert.equal(actual.completedSets,1);
  assert.deepEqual(actual.videoTiming.segments[0],{descent:1.4,hold:0.3,ascent:0.9});

  const openTraining=async()=>{
    if(await visible('dialog[open] [data-close]'))await click('dialog[open] [data-close]');
    await click(trainingEntry);
    await wait(()=>visible('dialog[open] [data-next-training-ready]'),'下一练未读取新训练数据');
  };
  await openTraining();
  const next=await api('next-training');
  assert.ok(next.items.length,'给定近期实际记录后应能生成训练建议');
  assert.match(JSON.stringify(next),/睡眠|恢复/);
  assert.equal((await api('state')).workouts.length,2,'查看调整依据不会创建新计划');
  await language('确认实际记录后的下一练');
  const option=next.items.find(row=>row.canApply);
  assert.ok(option,'应至少有一个可采纳的动作');
  await click('dialog[open] [data-next-training-choose][value="'+option.key+'"]');
  await click('dialog[open] [data-next-training-apply]');
  await wait(async()=> (await api('state')).workouts.length===3,'选择后的训练建议未加入计划');
  await wait(async()=>!await visible('dialog[open]'),'训练建议保存后未关闭');
  const planned=(await api('state')).workouts.find(row=>row.id!==plan.id&&row.completedSets===0);
  assert.equal(planned.exerciseId,option.exerciseId);
  assert.equal(planned.date,next.date);
  assert.equal(planned.sets,option.proposal.sets);

  await send('Page.reload');
  await wait(()=>visible(mealEntry),'刷新后首页未读回');
  assert.ok(JSON.stringify((await api('next-meal')).preferences).includes('西红柿'));
  assert.equal((await api('state')).meals.length,2);
  assert.equal((await api('state')).workouts.length,3);
  console.log('通过 下一餐筛选和确认记录、深蹲修正记到实际、下一练读取恢复依据、确认前零写入与刷新读回');
});
