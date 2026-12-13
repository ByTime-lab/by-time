// Optional integration check against the private service. Only the disposable demo is used.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,url,click,wait,fill,view,shot})=>{
  await view(1280,880);
  await send('Page.navigate',{url:url+'/#training'});
  await click('[data-action=training-planner]');
  const read=()=>js('fetch("/api/state?mode=demo").then(r=>r.json())');
  const initial=await read();
  assert.equal(initial.mode,'demo');
  await fill('dialog [data-tp-setting=split]','full-body');
  await fill('dialog [data-tp-setting=goal]','squat');
  await click('dialog [data-tp=save]');
  await wait(()=>js('!!document.querySelector("dialog [data-tp=diary-preview]:enabled")'),'等待保存后的训练草案');
  await click('dialog [data-tp=diary-preview]');
  await wait(()=>js('!!document.querySelector("[data-tp=model-generate]")'),'缺少本机日记授权');
  assert.match(await js('document.querySelector(".tp-consent").textContent'),/本机日记模型/);
  assert.equal(await js('document.querySelectorAll(".tp-forecast").length'),0);
  await click('dialog [data-tp=model-generate]');
  await wait(()=>js('!!document.querySelector("dialog .tp-forecast")'),'没有收到日记对照结果');
  assert.match(await js('document.querySelector(".tp-forecast").textContent'),/可能完成 .+ 组/);
  assert.deepEqual((await read()).workouts,initial.workouts);
  await shot('diary-compare');
});
