import assert from 'node:assert/strict';
import { runBrowser } from './browser.mjs';

await runBrowser(async ({js,send,url,view,click,wait,language,shot,fill,submit})=>{
  await send('Page.addScriptToEvaluateOnNewDocument',{
    source:"try{localStorage.setItem('bytime-mode','personal')}catch{}"
  });
  await view(420,850);
  await send('Page.navigate',{url});
  const api=(path,method='GET',body)=>js(`fetch(${JSON.stringify('/api/'+path+(path.includes('?')?'&':'?')+'mode=personal')},${JSON.stringify({
    method,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})
  })}).then(async r=>{const data=await r.json();if(!r.ok)throw Error(data.error);return data})`);
  const {today}=await api('state');
  await api('meals','POST',{date:today,name:'午餐',dishes:[
    {name:'鸡胸肉',items:[{foodId:2,grams:100}],amountSource:'weighed'},
    {name:'番茄炒蛋',referenceDishId:2000000037,portionGrams:110},
    {name:'没称重的汤',items:[]}
  ]});
  await send('Page.reload');
  await click('[data-action="next-meal"]');
  await wait(() => js('document.querySelectorAll("dialog [data-nm-use]").length > 0'), '未显示下一餐');
  assert.match(await js('document.querySelector(".nm-alert")?.innerText'),/待补全/);
  await click('dialog .nm-breakdown summary');
  assert.match(await js('document.querySelector(".nm-breakdown")?.innerText'),/称重分量.*整菜配方估算/s);
  assert.equal((await api('meals')).items.length,1);

  await click('dialog .nm-preferences summary');
  await fill('dialog [name="dislikes"]','西红柿');
  await click('dialog [data-nm-save]');
  await wait(() => js('document.querySelector(".nm-notice")?.innerText.includes("偏好已保存")'), '未保存饮食偏好');
  const draft=await api('next-meal');
  assert.deepEqual(draft.preferences.dislikes,['西红柿']);
  assert.ok(draft.suggestions.every(d => !/番茄|西红柿/.test(d.name+d.ingredients.join(''))));
  const chosen=draft.suggestions[0];
  await click(`dialog [data-nm-use="${chosen.id}"]`);
  await wait(() => js('document.querySelector("dialog [data-dish-portion]") !== null'),'未打开可核对的餐食表单');
  assert.equal(await js('document.querySelector("dialog [data-dish-name]").value'),chosen.name);
  assert.equal(Number(await js('document.querySelector("dialog [data-dish-portion]").value')),chosen.grams);
  assert.equal((await api('meals')).items.length,1);
  await fill('dialog [data-dish-portion]', '95');
  await submit();
  await wait(async ()=>(await api('meals')).items.length===2,'未记录确认后的晚餐');
  const {items}=await api('meals');
  assert.equal(items.find(m=>m.name==='晚餐').dishes[0].portionGrams,95);
  assert.equal(items.find(m=>m.name==='晚餐').dishes[0].amountSource,'recipe');
  assert.ok((await api('next-meal')).remaining.kcal<draft.remaining.kcal);

  await send('Page.reload');
  await click('[data-action="next-meal"]');
  await wait(() => js('Boolean(document.querySelector("dialog .nm-suggestions"))'),'重开后未加载下一餐');
  await click('dialog .nm-preferences summary');
  assert.equal(await js('document.querySelector("dialog [name=dislikes]").value'),'西红柿');
  await language('下一餐对话框');
  await shot('next-meal');
  console.log('通过 下一餐偏好、热量来源、选菜确认与保存后更新');
});
