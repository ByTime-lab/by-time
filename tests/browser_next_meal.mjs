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
  assert.match(await js('document.querySelector("[data-nm-suggestions]")?.innerText'),/仅按已知小计/);
  assert.equal(await js('document.querySelector("[data-nm-complete]")?.innerText'),'补全这餐');
  await click('dialog .nm-breakdown summary');
  assert.match(await js('document.querySelector(".nm-breakdown")?.innerText'),/称重分量.*整菜配方估算/s);
  assert.equal((await api('meals')).items.length,1);

  const suggested = () => js('Array.from(document.querySelectorAll("[data-nm-option]"),card=>card.dataset.nmOption)');
  const baseline = await suggested();
  const baselineData = await api('next-meal');
  assert.ok(baseline.length>1);
  for(let i=1;i<=baseline.length;i++){
    await click('dialog [data-nm-option]:not([hidden]) [data-nm-swap]');
    assert.deepEqual(await js(`Array.from(document.querySelectorAll('[data-nm-option]:not([hidden])'),el=>el.dataset.nmOption)`),[baseline[i%baseline.length]]);
  }
  assert.equal((await api('meals')).items.length,1);
  const pattern = 'dialog [data-nm-pattern]';
  assert.match(await js('document.querySelector(".nm-target-shares")?.textContent'),/档案目标供能占比.*蛋白质 .*%/);
  const firstCard = 'dialog [data-nm-option="'+baseline[0]+'"]';
  assert.deepEqual(await js(`Array.from(document.querySelectorAll('${firstCard} .nm-coverage dd strong'),cell=>cell.textContent)`),
    ['protein','carbs','fat'].map(key=>baselineData.suggestions[0].nutrients[key].toLocaleString('zh-CN',{maximumFractionDigits:1})+' 克'));
  assert.deepEqual(await js(`Array.from(document.querySelectorAll('${firstCard} .nm-coverage dd small'),cell=>cell.textContent)`),
    ['protein','carbs','fat'].map(key=>baselineData.suggestions[0].macroShares[key].toLocaleString('zh-CN',{maximumFractionDigits:1})+'%'));
  assert.equal(await js(`document.querySelector('${firstCard}').textContent.includes('可补差额')`),false);
  const allergy = firstCard+' [data-diet-allergens]';
  assert.match(await js(`document.querySelector('${allergy} summary').innerText`),/过敏原信息待确认/);
  assert.equal(await js(`document.querySelector('${allergy}').open`),false);
  await click(allergy+' summary');
  assert.match(await js(`document.querySelector('${allergy} p').innerText`),/交叉接触.*包装配料表/);
  await click(allergy+' summary');
  const withMicros = baselineData.suggestions.find(dish=>dish.micronutrients.sources.length);
  assert.ok(withMicros,'缺少有食材营养参考的候选菜');
  const cardWithMicros = 'dialog [data-nm-option="'+withMicros.id+'"]';
  for(let i=0;i<baseline.indexOf(String(withMicros.id));i++)await click('dialog [data-nm-option]:not([hidden]) [data-nm-swap]');
  const micros = cardWithMicros+' .nm-micros';
  assert.ok(await js(`document.querySelector('${micros} summary').innerText.includes(${JSON.stringify(withMicros.micronutrients.sources[0].name)})`));
  await js(`document.querySelector('${cardWithMicros}').scrollIntoView({block:'start'})`);
  await shot('next-meal-candidate-mobile');
  await view(1280,900);
  await js(`document.querySelector('${cardWithMicros}').scrollIntoView({block:'start'})`);
  await shot('next-meal-candidate-desktop');
  await view(420,850);
  await click(micros+' summary');
  assert.match(await js(`document.querySelector('${micros} p').innerText`),/按建议份量估算已匹配食材/);
  assert.equal(await js(`document.querySelector('${micros} .nm-micro-sources a').getAttribute('href')`),
    withMicros.micronutrients.sources[0].nutrients[0].sourceUrl);
  await language('下一餐卡片与食材营养详情');
  await click('dialog .nm-pattern-details>summary');
  await fill(pattern,'ketogenic');
  await wait(() => js('document.querySelector("#nm-pattern-status")?.textContent.includes("仅供学习")'),'生酮膳食未标为仅供学习');
  assert.deepEqual(await suggested(),baseline,'仅供学习的饮食模式改变了菜品推荐');
  await fill(pattern,'dash');
  await wait(() => js('document.querySelector("#nm-pattern-status")?.textContent.includes("无法判断钠摄入")'),'缺少得舒膳食食材筛选的适用边界');
  const filtered = await api('next-meal?diet_pattern=dash');
  assert.ok(filtered.suggestions.length > 0);
  assert.deepEqual(await suggested(),filtered.suggestions.map(row=>String(row.id)));
  assert.ok(await js('document.querySelector("[data-nm-option]")?.textContent.includes("符合选菜特点")'));
  await click('dialog [data-nm-reference]');
  await wait(() => js('document.querySelectorAll("dialog .diet-pattern").length > 0'),'未读取饮食模式资料库');
  await click('dialog .diet-evidence-legend summary');
  assert.match(await js('document.querySelector(".diet-evidence-legend[open]")?.textContent'),/较强.*中等.*有限/s);
  await click('dialog .diet-pattern summary');
  assert.ok(await js('document.querySelector(".diet-pattern[open] .diet-evidence-title")?.textContent.includes("证据等级")'));
  assert.match(await js('document.querySelector(".diet-pattern[open] .diet-evidence a")?.href'),/^https:\/\//);
  await language('饮食模式资料库');
  await click('dialog [data-diet-return]');
  await wait(() => js('document.querySelector("[data-nm-pattern]")?.value === "dash"'),'从资料库返回后未保持本次选择');
  await click('dialog [data-close]');
  await click('[data-action="next-meal"]');
  await wait(() => js('document.querySelector("[data-nm-pattern]")?.value === ""'),'关闭下一餐后还在应用临时筛选');
  assert.deepEqual(await suggested(),baseline);
  assert.deepEqual((await api('next-meal')).preferences.dislikes,[]);
  assert.equal((await api('meals')).items.length,1);

  await click('dialog .nm-preferences summary');
  await fill('dialog [name="dislikes"]','西红柿');
  await click('dialog [data-nm-save]');
  await wait(() => js('document.querySelector(".nm-notice")?.innerText.includes("偏好已保存")'), '未保存饮食偏好');
  const draft=await api('next-meal');
  assert.deepEqual(draft.preferences.dislikes,['西红柿']);
  assert.ok(draft.suggestions.every(d => !/番茄|西红柿/.test(d.name+d.ingredients.join(''))));
  const chosen=draft.suggestions[0];
  await click(`dialog [data-nm-adjust="${chosen.id}"]`);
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

  await click('dialog [data-close]');
  await click('#mobile-nav a[href="#nutrition"]');
  await click('[data-fx=diet-patterns]');
  await wait(() => js('Boolean(document.querySelector("dialog .diet-pattern"))'),'饮食页资料库未打开');
  await click('dialog [data-close]');
  await click('.nut-head [data-fx=meal]');
  await fill('dialog [data-dish-name]','宫保鸡丁');
  assert.match(await js('document.querySelector("[data-dish-allergens]")?.textContent'),/可能含有.*花生/);
  await fill('dialog [data-dish-name]','鸡蛋');
  assert.match(await js('document.querySelector("[data-dish-allergens]")?.textContent'),/已列食材含有.*蛋类/);
  await fill('dialog [data-dish-name]','自家新菜');
  assert.match(await js('document.querySelector("[data-dish-allergens]")?.textContent'),/待确认.*核对实际配料/);
  console.log('通过 下一餐偏好、热量来源、选菜确认与保存后更新');
});
