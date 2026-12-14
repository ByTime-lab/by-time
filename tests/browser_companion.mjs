import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,url,view,click,wait,shot,language})=>{
  await view(1240,830);
  await send('Page.navigate',{url});
  const ready=()=>wait(()=>js('!!document.querySelector(".step-card svg.step-art")'),'未能读取训练伙伴');
  await ready();
  const layouts=await js(`[getComputedStyle(document.querySelector('.step-card')).display,
    document.querySelector('link[href="/companion.css"]').sheet?.cssRules.length,
    getComputedStyle(document.querySelector('.step-face')).width]`);
  assert.equal(layouts[0],'flex',JSON.stringify(layouts));
  assert.ok(layouts[1]>20);
  assert.ok(parseFloat(layouts[2])<=90,'首页小步应使用紧凑展示');
  await language('桌面训练伙伴');
  await shot('step-dashboard');
  assert.equal(await js('document.querySelector(".step-card [data-step-toggle]").hidden'),true);
  await click('.step-face');
  assert.equal(await js('getComputedStyle(document.querySelector(".step-metrics")).display'),'grid');
  await language('训练伙伴成长');
  assert.equal(await js('document.querySelectorAll("[data-step-stage]").length'),5);
  await shot('step-history');
  await click('[data-step-style=ponytail]');
  assert.equal(await js('localStorage.getItem("bytime-athlete-demo")'),'ponytail');
  assert.equal(await js('document.querySelector("[data-step-style=ponytail]").getAttribute("aria-pressed")'),'true');
  await shot('step-athlete-ponytail');
  await click('[data-step-stage="4"]');
  assert.match(await js('document.querySelector(".step-portrait").textContent'),/预览 · 星耀/);
  assert.equal(await js('document.querySelector(".step-stages .selected").dataset.stepStage'),"1");
  await click('[data-step-stage="4"]');
  assert.match(await js('document.querySelector(".step-portrait").textContent'),/起步 · 已练/);
  await click('[data-step-stage="2"]');
  await click('[data-step-day="0"]');
  assert.match(await js('document.querySelector(".step-portrait").textContent'),/已练 0 天/);
  await click('[data-step-play]');
  await language('回看');
  await click('dialog [data-close]');
  await view(390,844);
  await click('.step-face');
  assert.equal(await js('document.querySelector("[data-step-style=ponytail]").getAttribute("aria-pressed")'),'true');
  await language('手机成长记录');
  await shot('step-history-mobile');
  const fits=()=>js(`(()=>{
    const row=document.querySelector('.step-history');
    const dates=[...row.children];
    return row.scrollWidth<=row.clientWidth && dates.every(b=>b.scrollWidth<=b.clientWidth) &&
      new Set(dates.map(b=>b.offsetTop)).size<=2;
  })()`);
  assert.ok(await fits(),'日期不应需要横向滚动');
  await view(320,720);
  await js(`(()=>{
    const row=document.querySelector('.step-history');
    while(row.children.length<8)row.prepend(row.firstElementChild.cloneNode(true));
    for(const b of row.children)b.textContent='12月28日';
  })()`);
  assert.ok(await fits(),'窄屏的八周日期应在两行内完整显示');
  await click('dialog [data-close]');
  await language('窄屏首页');
  await click('#mobile-nav [href="#profile"]');
  await click('[data-fx="switch-mode"]');
  await wait(()=>js('document.body.innerText.includes("当前为个人档案")'),'未切换个人档案');
  await click('#mobile-nav [href="#home"]');
  await ready();
  await click('.step-face');
  await language('新档案训练伙伴');
  assert.equal(await js('document.querySelector("[data-step-style=short]").getAttribute("aria-pressed")'),'true');
  assert.equal(await js('localStorage.getItem("bytime-athlete-personal")'),null);
  assert.equal(await js('document.querySelectorAll("[data-step-day]").length'),1);
  assert.match(await js('document.querySelector(".step-metrics").textContent'),/待记录/);
  await click('dialog [data-close]');
  await js(`(async()=>{
    const write=async (k,body)=>{const r=await fetch('/api/'+k+'?mode=personal',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});if(!r.ok)throw Error(await r.text())};
    await write('metrics',{fatigue:9,bodyFat:24.1,weight:73});
    await write('workouts',{exerciseId:1,weight:90,sets:3,completedSets:1,reps:5});
    dispatchEvent(new Event('focus'));
  })()`);
  await wait(()=>js('document.querySelector(".step-card")?.innerText.includes("起步")'),'完成记录后阶段未更新');
  await view(390,844);
  await click('.step-face');
  assert.match(await js('document.querySelector(".step-metrics").textContent'),/105 公斤.*1.44 倍体重.*休息中.*24.1%.*73 公斤/);
  await shot('step-rest');
  await click('dialog [data-close]');
  await click('[data-action=recipe]');
  assert.ok(await js('document.querySelector("[data-recipe-entry]").open'));
  await click('dialog [data-close]');
  await view(1366,820);
  await click('[data-action="theme"]');
  await language('浅色训练伙伴');
  await shot('step-light');
  console.log('通过 训练伙伴、阶段回看与档案切换');
});
