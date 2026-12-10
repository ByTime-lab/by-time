import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

const key = 'bytime-training-intro-v1';
await runBrowser(async ({js,send,view,click,wait,shot,language,url}) => {
  const first = () => wait(
    () => js('!!document.querySelector(".intro-dialog[open] [data-intro-experience]")'),
    '首次访问未询问训练经验'
  );
  const settings = () => js(`JSON.parse(localStorage.getItem(${JSON.stringify(key)}))`);
  const visible = () => js('!!document.querySelector(".intro-dialog[open]")');
  const fresh = async () => {
    await js(`localStorage.removeItem(${JSON.stringify(key)})`);
    await send('Page.reload');
    await first();
  };
  const loaded = () => wait(
    () => js('document.readyState==="complete" && !!document.querySelector(".quick-grid")'),
    '工作台未读取完毕'
  );

  await view(390, 844);
  await send('Page.navigate', {url});
  await first();
  await language('首次引导');
  await shot('tutorial-welcome');
  await click('[data-intro-experience=experienced]');
  assert.equal(await visible(), false);
  assert.equal((await settings()).experience, 'experienced');
  await send('Page.reload');
  await loaded();
  assert.equal(await visible(), false);

  await fresh();
  await click('[data-intro-experience=beginner]');
  await language('教程选择');
  await click('[data-intro-skip]');
  assert.equal(await visible(), false);
  assert.equal((await settings()).experience,'beginner');
  await send('Page.reload');
  await loaded();
  assert.equal(await visible(), false);

  await fresh();
  await click('[data-intro-experience=beginner]');
  await click('[data-intro-view]');
  await view(320, 700);
  await language('窄屏训练常识教程');
  assert.match(await js('document.activeElement.textContent'), /组数、次数和负重/);
  await click('[data-intro-next]');
  await language('窄屏饮食教程');
  assert.equal(await js('document.querySelector("[aria-current=step]").dataset.introStep'), '1');
  await click('[data-intro-diet-reference]');
  await wait(() => js('Boolean(document.querySelector(".diet-pattern"))'),'饮食教程未打开资料库');
  await click('[data-diet-return]');
  assert.equal(await js('document.querySelector("[aria-current=step]").dataset.introStep'), '1');
  await click('[data-intro-back]');
  await click('[data-intro-step="2"]');
  await language('目标模式教程');
  await click('[data-intro-next]');
  await language('深蹲节奏教程');
  await view(390, 844);
  await shot('tutorial-squat-tempo');
  await click('[data-intro-next]');
  assert.equal(await visible(), false);
  assert.equal((await settings()).seen, true);

  await click('#mobile-nav a[href="#profile"]');
  await wait(() => js('!!document.querySelector("[data-fx=tutorial],[data-action=tutorial]")'),'未找到教程入口');
  await js('document.querySelector("[data-fx=tutorial],[data-action=tutorial]").focus()');
  await click('[data-fx=tutorial],[data-action=tutorial]');
  await wait(visible,'我的页面无法重新打开教程');
  assert.equal(await js('document.querySelector("[aria-current=step]").dataset.introStep'), '0');
  await send('Input.dispatchKeyEvent', {type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
  await wait(async () => !await visible(),'退出键未关闭教程');
  assert.equal(await js('document.activeElement.dataset.fx||document.activeElement.dataset.action'),'tutorial');
  console.log('通过 首次训练经验选择、可跳过、刷新后不再提示、四章教程与再次打开');
}, {onboarding: true});
