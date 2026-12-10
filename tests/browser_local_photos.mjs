import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js, send, view, click, wait, fill, language, url, shot}) => {
  await view(390, 844);
  await send('Page.navigate', {url});
  await click('#mobile-nav a[href="#profile"]');
  await click('[data-fx=fitness-gallery]');
  assert.match(await js('document.querySelector(".lp-notice").textContent'), /请在「我的」切换到个人档案/);
  assert.equal(await js('!!document.querySelector("[data-lp-add]")'), false);
  await click('dialog [data-close]');
  await click('[data-fx=switch-mode]');
  await wait(() => js('document.querySelector(".fx-mode-badge")?.textContent === "个人档案"'), '个人档案未切换');
  await click('[data-fx=fitness-gallery]');

  const today = await js('fetch("/api/state?mode=personal").then(r=>r.json()).then(s=>s.today)');
  const past = offset => new Date(Date.parse(today + 'T00:00:00Z') - offset * 86400000).toISOString().slice(0, 10);
  const earlier = past(10), later = past(3);
  const photos = () => js('fetch("/api/fitness-photos?mode=personal").then(r=>r.json())');
  await js(`window.localPhotoFixture = async (color, type = 'image/png') => {
    const canvas = document.createElement('canvas');
    canvas.width = 40; canvas.height = 56;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = color;
    ctx.fillRect(0, 0, 40, 56);
    return new Promise(resolve => canvas.toBlob(resolve, type));
  }`);
  async function uploadFitness(date, color, count){
    await fill('[name=photo-date]', date);
    await js(`(async () => {
      const blob = await localPhotoFixture(${JSON.stringify(color)});
      const selection = new DataTransfer();
      selection.items.add(new File([blob], '健身照片.png', {type: 'image/png'}));
      document.querySelector('[name=fitness-photo]').files = selection.files;
    })()`);
    await click('[data-lp-add] button[type=submit]');
    await wait(async() => (await photos()).items.length === count, '未能保存这张健身照片');
    await wait(() => js('!document.querySelector("[data-lp-add] button[type=submit]").disabled'), '健身照片保存未完成');
  }
  await uploadFitness(earlier, '#669b43', 1);
  await uploadFitness(later, '#a47e45', 2);
  const allPhotos = await photos();
  assert.deepEqual(allPhotos.items.map(photo => photo.date), [earlier, later]);
  assert.ok(allPhotos.items.every(photo => photo.mime === 'image/jpeg'), '健身原图应在本机重编码为 JPEG');
  await click('[data-lp-all]');
  await wait(() => js('document.querySelectorAll(".lp-photo").length === 2'), '全部日期未显示');
  await language('健身相册');
  await shot('fitness-photo-gallery');

  await click('[data-lp-play]');
  const caption = () => js('document.querySelector("[data-lp-caption]").textContent');
  assert.match(await caption(), /1 \/ 2$/);
  await wait(async() => /2 \/ 2$/.test(await caption()), '快放未自动前进到后一张');
  await click('[data-lp-prev]');
  assert.match(await caption(), /1 \/ 2$/);
  await click('[data-lp-next]');
  assert.match(await caption(), /2 \/ 2$/);
  await language('健身照片快放');
  await click('[data-lp-return]');

  const observeDownloads = () => js(`(() => {
    const allocate = URL.createObjectURL.bind(URL);
    URL.createObjectURL = value => {
      window.__localPhotoBlob = value;
      return allocate(value);
    };
    const click = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function() {
      if (this.download) {
        window.__localPhotoFile = this.download;
        window.__localPhotoUrl = this.href;
      } else click.call(this);
    };
  })()`);
  await observeDownloads();
  await click('[data-lp-collage]');
  await wait(() => js('!!window.__localPhotoFile?.endsWith(".jpg")'), '未生成健身照片拼图');
  assert.match(await js('window.__localPhotoFile'), /步时-健身照片拼图-/);
  assert.equal(await js('window.__localPhotoBlob.type'), 'image/jpeg');
  assert.deepEqual(await js('window.__localPhotoBlob.slice(0,3).arrayBuffer().then(b=>Array.from(new Uint8Array(b)))'), [255, 216, 255]);
  assert.ok(await js('createImageBitmap(window.__localPhotoBlob).then(image=>{const width=image.width;image.close();return width>700})'));
  await fill('[name=photos-from]', later);
  await wait(() => js('document.querySelectorAll(".lp-photo").length === 1'), '日期范围未过滤健身照片');
  assert.ok(await js('document.querySelector("[data-lp-play]").disabled'));
  await click('[data-lp-archive]');
  const fitnessArchive = new URL(await js('window.__localPhotoUrl'));
  assert.equal(fitnessArchive.pathname, '/api/fitness-photos/archive');
  assert.equal(fitnessArchive.searchParams.get('from'), later);
  assert.equal(fitnessArchive.searchParams.get('to'), later);
  assert.deepEqual(await js('fetch(window.__localPhotoUrl).then(r=>r.arrayBuffer()).then(b=>Array.from(new Uint8Array(b,0,4)))'), [80,75,3,4]);

  await click('[data-lp-remove]');
  await click('[data-lp-keep]');
  assert.equal((await photos()).items.length, 2);
  await click('[data-lp-remove]');
  await click('[data-lp-confirm]');
  await wait(async() => (await photos()).items.length === 1, '未删除所选健身照片');
  await wait(() => js('document.querySelector("[data-lp-status]").textContent.includes("没有已保存的照片")'), '未刷新日期范围空状态');
  await click('dialog [data-close]');

  await js(`(async () => {
    const consent = await fetch('/api/meal-photos/consent?mode=personal', {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({allowed: true})
    });
    if (!consent.ok) throw Error('饮食照片许可未开启');
    const blob = await localPhotoFixture('#ba974d', 'image/jpeg');
    for (const date of ${JSON.stringify([earlier, later])}) {
      const result = await fetch('/api/meal-photos?mode=personal&date=' + date, {
        method: 'POST', headers: {'Content-Type': 'image/jpeg'}, body: blob
      });
      if (!result.ok) throw Error('独立样例饮食照片写入失败');
    }
  })()`);
  await send('Page.reload');
  await click('[data-share-period=day]');
  await observeDownloads();
  await fill('[name=share-date]', earlier);
  await click('[data-share-photo=meal]');
  await wait(() => js('document.querySelectorAll(".lp-photo").length === 1'), '饮食照片未继承分享日期');
  assert.equal(await js('document.querySelector("[name=photos-from]").value'), earlier);
  assert.equal(await js('document.querySelector("[name=photos-to]").value'), earlier);
  assert.equal(await js('!!document.querySelector("[data-native-share]")'), false);
  await click('[data-lp-archive]');
  const mealArchive = new URL(await js('window.__localPhotoUrl'));
  assert.equal(mealArchive.pathname, '/api/meal-photos/archive');
  assert.equal(mealArchive.searchParams.get('from'), earlier);
  assert.equal(mealArchive.searchParams.get('to'), earlier);
  assert.deepEqual(await js('fetch(window.__localPhotoUrl).then(r=>r.arrayBuffer()).then(b=>Array.from(new Uint8Array(b,0,4)))'), [80,75,3,4]);
  await click('[data-lp-collage]');
  await wait(() => js('window.__localPhotoFile?.includes("饮食照片拼图")'), '未生成饮食照片拼图');
  await language('日期饮食照片');
  console.log('通过 健身照片的本机保存、日期相册、快放、拼图、压缩包、删除和饮食分享日期联动');
});
