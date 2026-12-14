import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,url,click,wait,fill,language,view,shot})=>{
  await view(390,844);
  await send('Page.addScriptToEvaluateOnNewDocument',{
    source:"try { localStorage.setItem('bytime-mode','personal'); } catch {}"
  });
  await send('Page.navigate',{url});
  const state=()=>js('fetch("/api/state?mode=personal").then(r=>r.json())');
  const modal='dialog[open].work-import-dialog ';
  const waitRows=()=>wait(()=>js(`!!document.querySelector(${JSON.stringify(modal+'[data-import-row]')})`),'预览未显示明细');
  const input=modal+'[data-import-text]';
  const synthetic=[
    '90/90转髋',
    'Lateral Line Hops 2×7s（45s）',
    '深蹲热身组',
    '25kg ×8（60s）55kg ×5（90s）105-125-142kg ×1 最后一个被压',
    '正式组：',
    '97kg 3×5',
    '空杆保加利亚分腿蹲 2×6/侧（120s）',
    '坐姿腿弯举35kg 2×10（90s）',
    '火星跨步 1×5'
  ].join('\n');

  await wait(()=>js('!!document.querySelector("[data-action=training-import]")'),'首页没有导入按钮');
  await click('[data-action=training-import]');
  await fill(input,synthetic);
  await click(modal+'[data-import-preview]');
  await waitRows();
  const preview=await js('document.querySelector("[data-import-review]").innerText');
  assert.match(preview,/7 秒/);
  assert.match(preview,/尝试未完成/);
  assert.match(preview,/6 次／侧/);
  assert.match(preview,/火星跨步/);
  assert.equal((await state()).workouts.length,0,'预览不得写入');
  await js(`(()=>{
    const unknown=[...document.querySelectorAll('[data-import-row]')].find(row=>row.querySelector('[data-import-name]').textContent.includes('火星跨步'));
    unknown?.querySelector('[data-import-include]').click();
  })()`);
  await language('训练文字预览');
  await shot('training-text-preview');
  await click(modal+'[data-import-apply]');
  await wait(()=>js('location.hash==="#training"&&!document.querySelector("dialog[open]")'),'实际训练未保存至日历');
  const result=(await state()).workouts;
  assert.equal(result.find(row=>row.weight===142)?.completedSets,0);
  assert.equal(result.find(row=>row.weight===142)?.failed,true);
  assert.equal(result.find(row=>row.weight===97)?.completedSets,3);
  assert.equal(result.find(row=>row.durationSeconds===7)?.measure,'seconds');
  assert.equal(result.find(row=>row.perSide)?.reps,6);
  assert.ok(result.some(row=>row.measure==='activity'));
  assert.ok(result.every(row=>!row.name.includes('火星跨步')));

  await click('[data-action=training-import]');
  await js(`(()=>{const select=document.querySelector('dialog[open] select[data-import-kind]');select.value='plan';select.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  await fill(input,'杠铃卧推 47公斤 4×6（休息90秒）');
  await click(modal+'[data-import-preview]');
  await waitRows();
  await click(modal+'[data-import-apply]');
  await wait(()=>js('!document.querySelector("dialog[open]")'),'训练计划没有保存');
  const scheduled=(await state()).workouts.find(row=>row.weight===47);
  assert.equal(scheduled?.sets,4);
  assert.equal(scheduled?.rest,90);
  assert.equal(scheduled?.completedSets,0,'训练计划不应计为已完成');
  await language('导入后的训练日历');
  console.log('通过 文字预览、未匹配动作、热身组、失败组、每侧次数、计时动作以及计划与实际记录区分');
});

// A fresh profile lets us check the exact transition between movements without existing plans.
await runBrowser(async ({js,send,url,click,wait,fill,language,view,shot})=>{
  await view(1320,950);
  await send('Page.addScriptToEvaluateOnNewDocument',{
    source:"try { localStorage.setItem('bytime-mode','personal'); } catch {}"
  });
  await send('Page.navigate',{url});
  const state=()=>js('fetch("/api/state?mode=personal").then(r=>r.json())');
  const visible=q=>js('!!document.querySelector('+JSON.stringify(q)+')?.getClientRects().length');
  const text=q=>js('document.querySelector('+JSON.stringify(q)+')?.innerText');
  const value=q=>js('document.querySelector('+JSON.stringify(q)+')?.value');
  const preview=async instruction=>{
    await click('[data-action=training-import]');
    await fill('[data-import-text]',instruction);
    await click('[data-import-preview]');
    await wait(()=>visible('[data-import-row]'),'预览没有生成');
  };
  const apply=async()=>{
    await click('[data-import-apply]');
    await wait(()=>js('!document.querySelector("dialog[open]")'),'确认以后未写入日历');
  };
  const field=(i,key)=>'[data-import-row="'+i+'"] [data-import-field="'+key+'"]';
  await wait(()=>visible('[data-action=training-import]'),'缺少文字入口');
  const today=(await state()).today;
  await preview([today+' W4 Day 3 上肢训练','肩袖外旋 2×12','平板卧推','15公斤 × 8','35公斤 × 5',
    'Top Single','55–60kg ×1（RPE 7–8）','休息 2–3min','Back-off Sets','45公斤 2×4'].join('\n'));
  assert.equal(await value('[data-import-kind]'),'plan');
  assert.equal(await value('[data-import-date-field]'),today);
  assert.match(await text('[data-import-summary]'),/2 个动作 · 7 组 · 热身 4 组 · 正式 3 组/);
  assert.equal(await value(field(0,'phase')),'warmup');
  assert.equal(await value(field(3,'phase')),'top');
  assert.equal(await value(field(4,'phase')),'backoff');
  assert.match(await text('[data-import-row="3"]'),/55–60 公斤.*强度 7–8 级.*2–3 分钟/);
  await fill(field(0,'phase'),'work');
  assert.match(await text('[data-import-summary]'),/热身 2 组 · 正式 5 组/);
  await fill(field(0,'phase'),'warmup');
  assert.equal((await state()).workouts.length,0);
  await click('[data-import-row="3"] summary');
  await fill(field(3,'weight'),'58');
  await click('[data-import-row="3"] summary');
  assert.match(await text('[data-import-row="3"]'),/已预填 58 公斤/);
  await language('多行计划预览');
  await shot('training-import-phases');
  await apply();
  await wait(()=>visible('[data-bt=focus]'),'缺少专注训练');
  const plan=(await state()).workouts;
  assert.equal(plan.length,7);
  assert.equal(new Set(plan.map(w=>w.setGroup)).size,2);
  assert.ok(plan.slice(0,2).every(w=>w.name==='肩袖外旋'&&w.phase==='warmup'&&w.reps===12));
  assert.ok(plan.slice(2).every(w=>w.name==='平板卧推'));
  assert.ok(plan.every(w=>!w.completedSets&&!w.volume&&w.effort==null));
  assert.deepEqual(await js('[...document.querySelectorAll(".bt-selected-day .bt-set-group .bt-rec-main strong")].map(e=>e.textContent)'),['肩袖外旋','平板卧推']);
  await click('[data-action=next-training]');
  await wait(()=>visible('[data-nt-start]'),'下一练未读取计划');
  assert.deepEqual(await js('[...document.querySelectorAll("[data-next-training-item] h4")].map(e=>e.textContent)'),['肩袖外旋','平板卧推']);
  await click('[data-next-training-item]:nth-child(2) summary');
  assert.match(await text('.nt-options'),/正式 · 顶单.*55–60 公斤/);
  await click('[data-nt-start]');
  const check=async(name,index,stage)=>{
    await wait(()=>visible('[data-focus-complete]'),'无法逐组执行');
    assert.equal(await text('.focus-exercise h3'),name);
    const label=await text('.focus-exercise p');
    assert.ok(label.includes(index)&&label.includes(stage),label);
  };
  const complete=async()=>{
    await click('[data-focus-complete]');
    await wait(()=>visible('[data-focus-do=skip]'),'未进入休息');
    await click('[data-focus-do=skip]');
  };
  for(let i=1;i<=2;i++){
    await check('肩袖外旋',i+' / 2','热身');
    assert.equal(await value('#focus-reps'),'12');
    await complete();
  }
  for(let i=1;i<=2;i++){
    await check('平板卧推',i+' / 5','热身');
    assert.equal(Number(await value('#focus-weight')),[15,35][i-1]);
    await complete();
  }
  await check('平板卧推','3 / 5','顶单');
  assert.match(await text('[data-focus-target]'),/55–60 公斤/);
  assert.equal(await value('#focus-weight'),'58');
  await fill('#focus-weight','57.5');
  await complete();
  await check('平板卧推','4 / 5','回退');
  const after=(await state()).workouts;
  assert.equal(after[4].weight,57.5);
  assert.deepEqual(after[4].targets.weight,[55,60]);
  assert.ok(after.slice(0,4).every(w=>!w.volume&&!w.e1rm));
  await click('[data-focus-do=end]');
  await wait(()=>js('!document.querySelector("dialog[open]")'),'专注训练未关闭');

  await view(360,780);
  await preview('实际\n折线拉举\n6公斤 ×8\n10公斤 2×6');
  assert.equal(await js('document.querySelector("[data-import-apply]").disabled'),true);
  assert.equal(await js('document.querySelectorAll("[data-import-add]").length'),1);
  await click('[data-import-add]');
  await fill('[data-import-new="bodyPart"]','肩部');
  await fill('[data-import-new="equipment"]','哑铃');
  assert.match(await text('[data-import-status]'),/同时新增 1 个动作/);
  assert.equal((await state()).exercises.some(e=>e.custom),false);
  await language('新动作待确认');
  await shot('training-import-custom');
  await click('[data-import-add]');
  await fill(field(0,'exerciseId'),'9');
  assert.equal(await value(field(1,'exerciseId')),'9');
  assert.equal(await js('document.querySelector("[data-import-apply]").disabled'),false);
  await click('dialog [data-close]');
  assert.equal((await state()).exercises.some(e=>e.custom),false);
  await preview('实际\n折线拉举\n6公斤 ×8\n10公斤 2×6');
  await click('[data-import-add]');
  await fill('[data-import-new="bodyPart"]','肩部');
  await fill('[data-import-new="equipment"]','哑铃');
  await apply();
  const saved=await state(), custom=saved.exercises.filter(e=>e.custom);
  assert.equal(custom.length,1);
  assert.equal(custom[0].bodyPart,'肩部');
  assert.equal(saved.workouts.filter(w=>w.exerciseId===custom[0].id).reduce((sum,w)=>sum+w.completedSets,0),3);
  assert.equal(await js('fetch("/api/state?mode=demo").then(r=>r.json()).then(s=>s.exercises.some(e=>e.custom))'),false);

  await view(320,700);
  await preview('实际\n折线拉举 8–12公斤 2×6–8');
  assert.equal(Number(await value(field(0,'exerciseId'))),custom[0].id);
  assert.equal(await value(field(0,'weight')),'');
  assert.equal(await value(field(0,'reps')),'');
  assert.equal(await js('document.querySelector("[data-import-apply]").disabled'),true);
  await fill(field(0,'weight'),'9.5');
  await fill(field(0,'reps'),'7');
  await fill(field(0,'effort'),'8');
  await language('补填实际重量和次数');
  assert.ok(await js('document.querySelector("dialog").scrollWidth<=document.querySelector("dialog").clientWidth+1'));
  await apply();
  const actual=(await state()).workouts.at(-1);
  assert.deepEqual([actual.name,actual.weight,actual.reps,actual.effort,actual.completedSets],['折线拉举',9.5,7,8,1]);
  await click('[data-bt=library]');
  await fill('[data-ex-search]','折线拉举');
  assert.match(await text('.bt-ex-list'),/自建/);
  console.log('通过 独立热身、顶单回退、实做区间、同名动作确认一次、取消和档案隔离');
});
