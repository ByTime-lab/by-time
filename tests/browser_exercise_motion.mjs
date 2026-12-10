import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,url,view,click,wait,fill,submit,language})=>{
  await view(1280,900);
  await send('Page.navigate',{url:url+'/#training'});
  await wait(()=>js('!!document.querySelector(".bt-page")'),'训练页未加载');

  const coverage=await js(`(async()=>{
    const {exercises}=await fetch('/api/state?mode=demo').then(r=>r.json());
    return exercises.map(exercise=>{
      const sketch=document.createElement('template');
      sketch.innerHTML=window.ByTimeExerciseMotion.icon(exercise);
      return [sketch.content.firstElementChild.dataset.exerciseMotion,sketch.content.querySelector('.bt-motion-body').getAttribute('d')];
    });
  })()`);
  assert.ok(coverage.length>=68);
  assert.equal(coverage.some(([name])=>name==='generic'),false,'动作库每项都有对应示意');
  assert.equal(new Set(coverage.map(([name])=>name)).size,coverage.length);
  assert.ok(new Set(coverage.map(([,shape])=>shape)).size>40,'不同训练应有足够丰富的动作姿势');

  await click('[data-bt=library]');
  const squat='[data-bt-exercise="1"].bt-ex';
  await wait(()=>js('!!document.querySelector('+JSON.stringify(squat)+')'),'动作库未显示杠铃深蹲');
  const staticState=await js(`(()=>{
    const p=document.querySelector('${squat} .bt-motion-body');
    return {name:getComputedStyle(p).animationName,points:getComputedStyle(p).d};
  })()`);
  assert.equal(staticState.name,'none');
  await js(`document.querySelector('${squat}').focus()`);
  await wait(()=>js(`getComputedStyle(document.querySelector('${squat} .bt-motion-body')).animationName==='bt-exercise-cycle'`),'键盘焦点没有触发动作示意');
  await click(squat);
  const player='dialog[open] [data-bt-motion-player]';
  await click(player);
  assert.equal(await js(`document.querySelector('${player}').getAttribute('aria-pressed')`),'true');
  await wait(()=>js(`getComputedStyle(document.querySelector('${player} .bt-motion-body')).d!==${JSON.stringify(staticState.points)}`),'播放期间姿势没有变化');
  await click(player);
  assert.equal(await js(`getComputedStyle(document.querySelector('${player} .bt-motion-body')).animationName`),'none');

  await send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
  await view(390,846);
  await click(player);
  assert.equal(await js(`getComputedStyle(document.querySelector('${player} .bt-motion-body')).animationName`),'none','减少动态效果时展示静态姿势');
  assert.equal(await js(`document.querySelector('${player}').getAttribute('aria-label')`),'查看动作终点');
  await language('小屏动作示意和记录表单');

  const row='dialog [data-workout-set]';
  await wait(()=>js(`!!document.querySelector(${JSON.stringify(row)})`),'没有逐组训练表单');
  const rowCount=()=>js(`document.querySelectorAll(${JSON.stringify(row)}).length`);
  for(let count=await rowCount();count>1;count--)await click(row+':last-child [data-set-remove]');
  await click(row+' [data-set-more]');
  await fill(row+' [data-set-field=measure]','seconds');
  await fill(row+' [data-set-field=durationSeconds]','69.25');
  await fill(row+' [data-set-field=distanceMeters]','50');
  assert.equal(await js(`!!document.querySelector('${row} [data-set-field=reps]:not([disabled])')`),false,'计时记录不填写内部占位次数');
  const done=row+' [data-set-field=done]';
  if(!await js(`document.querySelector('${done}').checked`))await click(done);
  await submit();
  await click('.bt-selected-day .bt-set-details summary');
  await wait(()=>js('document.querySelector(".bt-selected-day")?.innerText.includes("69.25 秒")'),'保存后训练日记未显示实际计时');
  assert.ok(await js('document.querySelector(".bt-selected-day").innerText.includes("50 米")'),'保存后训练日记未显示距离');
  console.log('通过 动作库全量图标、键盘与点击播放、减少动态效果、手机训练表单、时长和距离保存');
});
