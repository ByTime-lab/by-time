import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,view,wait,click,fill,submit,language,shot,url}) => {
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
  await api('profile','PUT',{profileRevision:(await api('state')).profileRevision,proteinTarget:160,carbsTarget:260,fatTarget:70});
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
  await api('profile','PUT',{profileRevision:(await api('state')).profileRevision,goal:'提升力量',equipment:'杠铃、哑铃',trainingDays:3});
  const earlier=new Date(Date.parse(today+'T00:00:00Z')-2*86400000).toISOString().slice(0,10);
  await api('metrics','POST',{date:earlier,sleep:7.5});
  await api('metrics','POST',{date:today,sleep:5,sleepQuality:4,fatigue:8});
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
  // A second device adopts a plan while the user is reviewing the clip.
  const plan=await api('workouts','POST',{date:today,exerciseId:squat.id,sets:4,reps:5,weight:50,completedSets:0});
  assert.equal((await api('state')).workouts.length,1,'核对深蹲前不能写入数据');
  await click(confirmation+' [data-squat-save]');
  await wait(()=>visible(confirmation+' [data-squat-check]'),'计划已更新，应保留节奏并展示最新组次');
  assert.match(await js("document.querySelector('[data-squat-check]').innerText"),/计划有更新.*待练 4 组/);
  assert.equal(await js("document.querySelector('[name=descent-0]').value"),'1.4');
  assert.equal((await api('state')).workouts.length,1,'冲突不能自动新增深蹲');
  await language('训练变化核对');
  await shot('squat-review-updated');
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
  assert.ok(await visible('dialog[open] [data-next-training-item]'),'打开后应可直接查看默认草案');
  const evidence='dialog[open] [data-next-training-evidence]';
  assert.match(await js(`document.querySelector('dialog .nt-warning').innerText`),/睡眠质量较低|较高的主观疲劳/);
  assert.equal(await js(`document.querySelector('${evidence} details').open`),false);
  await shot('next-training-mobile');
  await view(1280,900);
  await shot('next-training-desktop');
  await click('dialog [data-nt-info]');
  assert.match(await js(`document.querySelector('${evidence} .nt-goal').innerText`),/提升.*力量/);
  await click(evidence+' summary');
  assert.deepEqual(await js(`Array.from(document.querySelectorAll('${evidence} time'), time=>time.dateTime)`),[today,earlier]);
  const dateRow=await js(`document.querySelector('${evidence} time[datetime="${today}"]').closest('li').innerText`);
  assert.match(dateRow,/完成组数/);
  assert.match(dateRow,/睡眠/);
  assert.match(dateRow,/当天疲劳/);
  assert.match(dateRow,/杠铃深蹲/);
  await shot('next-training-evidence');
  await click(evidence+' summary');
  await view(390,844);
  assert.equal((await api('state')).workouts.length,2,'查看调整依据不会创建新计划');
  await language('确认实际记录后的下一练');
  const form='dialog[open] [data-next-training-form]';
  const proposal='dialog[open] [data-next-training-item]';
  await click('dialog [data-nt-adjust]');
  await click(form+' [data-next-training-mode="text"]');
  await fill(form+' [name="description"]','今天练胸和背，疲劳 4 分，40 分钟');
  assert.equal(await visible(proposal),false,'修改本次条件后要撤下旧草案');
  await js(`document.querySelector('${form}').requestSubmit()`);
  assert.equal(await visible(proposal),false,'文字未核对时不能提交快捷表单');
  await click(form+' [data-next-training-parse]');
  await wait(()=>visible(form+' [name="fatigue"]'),'识别结果没有填回表单');
  const preferenceForm=()=>js(`(()=>{const form=document.querySelector('${form}');return {
    parts:Array.from(form.querySelectorAll('[name="part"]:checked'),input=>input.value),
    fatigue:form.elements.fatigue.valueAsNumber,minutes:form.elements.minutes.valueAsNumber};})()`);
  assert.deepEqual(await preferenceForm(),{parts:['chest','back'],fatigue:4,minutes:40});
  await fill(form+' [name="minutes"]','35');
  const preferences=await preferenceForm();
  await click(form+' [data-next-training-generate]');
  await wait(()=>visible(proposal),'填写后没有生成训练草案');
  const customized=await api('next-training/preview','POST',{preferences});
  assert.equal((await api('state')).workouts.length,2,'识别和预览不能写入训练记录');
  assert.equal(customized.preferences.minutes,35);
  const option=customized.items.find(row=>row.canApply);
  assert.ok(option,'应至少有一个可采纳的动作');
  await click(proposal+' summary');
  await language('展开动作依据');
  await click('dialog[open] [data-next-training-choose][value="'+option.key+'"]');
  await click('dialog[open] [data-next-training-apply]');
  await wait(async()=> (await api('state')).workouts.length===3,'选择后的训练建议未加入计划');
  await wait(async()=>!await visible('dialog[open]'),'训练建议保存后未关闭');
  const planned=(await api('state')).workouts.find(row=>row.id!==plan.id&&row.completedSets===0);
  assert.equal(planned.exerciseId,option.exerciseId);
  assert.equal(planned.date,customized.date);
  assert.equal(planned.sets,option.proposal.sets);

  await send('Page.reload');
  await wait(()=>visible(mealEntry),'刷新后首页未读回');
  assert.ok(JSON.stringify((await api('next-meal')).preferences).includes('西红柿'));
  assert.equal((await api('state')).meals.length,2);
  assert.equal((await api('state')).workouts.length,3);
  console.log('通过 下一餐确认、深蹲核对、下一练按日依据与文字条件、确认前零写入和刷新读回');
});
