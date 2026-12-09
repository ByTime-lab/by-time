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
