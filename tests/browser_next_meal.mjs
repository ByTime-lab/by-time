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
  await click('dialog [data-close]');

  // Simulate a second, independently opened preference form by using the local HTTP route.
  const open=()=>click('[data-action="next-meal"]');
  const shown=q=>js('!!document.querySelector('+JSON.stringify(q)+')?.getClientRects().length');
  const read=(q,field='innerText')=>js('document.querySelector('+JSON.stringify(q)+')?.'+field);
  const reload='dialog [data-nm-reload]';
  const prefs='dialog [data-nm-prefs]';
  const allergen=name=>prefs+' [name="allergens"][value="'+name+'"]';
  const remote=async changes=>api('next-meal/preferences','PUT',{
    preferenceVersion:(await api('next-meal')).preferenceVersion,...changes});
  const loaded=()=>wait(()=>shown('dialog [data-nm-use]'),'未加载可选菜品');
  const setting=name=>prefs+' [name="'+name+'"]';
  const stale=async()=>{
    await wait(()=>shown(reload),'旧表单没有提供重读入口');
    assert.equal(await shown('dialog [data-nm-use]'),false);
    assert.equal(await shown('dialog [data-nm-plan]'),false);
    assert.match(await read('dialog [data-nm-conflict]'),/变化/);
    assert.equal(await js('document.activeElement.hasAttribute("data-nm-reload")'),true);
  };
  await view(320,860);
  await open();
  await loaded();
  await click('dialog .nm-preferences summary');
  await click(allergen('花生'));
  assert.equal(await shown('dialog [data-nm-use]'),false);
  await click(prefs+' [type="reset"]');
  assert.equal(await read(allergen('花生'),'checked'),false);
  await loaded();
  await fill(setting('pantry'),'鸡蛋、米饭');
  await remote({allergens:['蛋类'],dislikes:['鸡肉']});
  await click(prefs+' [data-nm-save]');
  await stale();
  assert.equal(await read(setting('pantry'),'value'),'鸡蛋、米饭');
  assert.deepEqual((await api('next-meal')).preferences.allergens,['蛋类']);
  await language('冲突偏好');
  await shot('meal-preferences-conflict-320');
  await click(reload);
  await wait(()=>read(allergen('蛋类'),'checked'),'未加载另一端设置');
  assert.equal(await read(setting('dislikes'),'value'),'鸡肉');
  await loaded();
  await remote({allergens:['蛋类','花生']});
  await click('dialog [data-nm-slot="lunch"]');
  await stale();
  await click(reload);
  await wait(()=>read(allergen('花生'),'checked'),'切换餐次时丢失排除项');
  await loaded();
  await remote({dislikes:['西兰花']});
  await click('dialog [data-nm-adjust]');
  await stale();
  assert.equal(await shown('[data-dish-name]'),false);
  assert.equal((await api('meals')).items.length,2);
  await click(reload);
  await wait(async()=>(await read(setting('dislikes'),'value'))==='西兰花','未读到忌口更新');
  await fill(setting('budget'),'8.75');
  await click(prefs+' [data-nm-save]');
  await wait(async()=>/偏好已保存/.test(await read('dialog .nm-notice')),'预算盘点未保存');
  assert.ok((await api('next-meal')).suggestions.every(dish=>{
    const info=dish.allergen_info;
    return ![...info.possible,...info.contains].some(a=>['蛋类','花生'].includes(a));
  }));
  await click('dialog [data-close]');
  const switchProfile=async mode=>{
    await js('location.hash="profile"');
    await click('[data-fx="switch-mode"]');
    await wait(()=>js('localStorage.getItem("bytime-mode")==='+JSON.stringify(mode)),'档案切换未完成');
    await js('location.hash="home"');
    await open();
    await click('dialog .nm-preferences summary');
  };
  await switchProfile('demo');
  assert.equal(await read(allergen('蛋类'),'checked'),false);
  assert.equal(await read(setting('budget'),'value'),'');
  assert.equal(await read(setting('dislikes'),'value'),'');
  await click('dialog [data-close]');
  await switchProfile('personal');
  assert.equal(await read(allergen('蛋类'),'checked'),true);
  assert.equal(await read(allergen('花生'),'checked'),true);
  assert.equal(await read(setting('dislikes'),'value'),'西兰花');
  assert.equal(await read(setting('budget'),'value'),'8.75');
  await click('dialog [data-close]');
  await api('meal-plans','POST',{date:today,key:'lunch',confirm:true,action:'add',items:[{foodId:2000000037,grams:140}]});
  await send('Page.navigate',{url:url+'/?plans=1#nutrition'});
  const alert='[data-menu=lunch] .nut-plan-alert';
  await wait(()=>shown(alert),'原计划缺少排除项核对');
  assert.match(await read(alert),/蛋类、花生/);
  await open();
  await click('dialog [data-nm-slot="lunch"]');
  await wait(()=>shown('dialog .nut-plan-alert'),'下一餐未核对原计划的排除项');
  assert.equal(await read(alert),await read('dialog .nut-plan-alert'));
  assert.ok((await read('[data-menu=lunch] strong')).includes('141.76'));
  assert.doesNotMatch(await read('dialog .nm-held'),/千卡/);
  await language('原计划核对');
  await shot('meal-plan-exclusions-320');
  await click('dialog .nm-preferences summary');
  await click(allergen('蛋类'));
  await click(allergen('花生'));
  await click(prefs+' [data-nm-save]');
  await wait(async()=>/偏好已保存/.test(await read('dialog .nm-notice')),'未更新原计划的可见提醒');
  assert.equal(await shown('dialog .nut-plan-alert'),false);
  await click('dialog [data-close]');
  await wait(()=>shown('[data-menu=lunch]'),'原计划不应因偏好变化消失');
  assert.equal(await shown(alert),false);
  assert.equal((await api('meals')).items.length,2);
  const planned='[data-menu=lunch] ', grams=planned+'[data-grams]', preview=planned+'[data-menu-preview]';
  await wait(()=>shown('[data-n-confirm]'),'餐食状态未刷新');
  await click(planned+'summary');
  await fill(grams,85);
  await wait(async()=>/额外一份约 86\.07 千卡/.test(await read(preview)),'未按克数试算菜品');
  await remote({allergens:['蛋类']});
  await js('window.confirm=m=>{window.mealQuestion=m;return true}');
  await click(planned+'[data-menu-action=eat]');
  await wait(async()=>/偏好有变化/.test(await read(preview)),'另一窗口变更了过敏原，须重新确认');
  assert.equal(await read(grams,'value'),'85');
  assert.equal((await api('meals')).items.length,2);
  await js('window.confirm=m=>{window.mealQuestion=m;return false}');
  await click(planned+'[data-menu-action=eat]');
  await wait(()=>js('window.mealQuestion.includes("蛋类")'),'重试未重新核对配料');
  assert.match(await js('window.mealQuestion'),/已有相同食物.*额外.*85 克/);
  assert.equal(await read(grams,'value'),'85');
  assert.equal((await api('meals')).items.length,2);
  assert.match(await read(preview),/额外.*86\.07 千卡/);
  await js('document.querySelector("[data-menu=lunch]").scrollIntoView({block:"center"})');
  await shot('meal-plan-extra-320');
  await click(planned+'[data-menu-reset]');
  await wait(async()=>/141\.76 千卡/.test(await read(preview)),'未恢复计划值');
  assert.equal(await read(grams,'value'),'140');
  assert.match(await read(alert),/蛋类/);
  // The draft is in this profile and tab only. A changed grant, profile, or
  // identical-looking replacement never automatically reuses an old portion.
  await js('window.confirm=()=>true');
  await fill(grams,88);
  const yesterday=new Date(Date.parse(today+'T00:00:00Z')-86400000).toISOString().slice(0,10);
  await click('[data-n-point="'+yesterday+'"]');
  await wait(()=>js('!document.querySelector("[data-menu=lunch]")'),'昨天错误显示今天的计划');
  await click('[data-n-today]');
  await wait(()=>shown(grams),'返回当天没有恢复草稿');
  assert.equal(await read(grams,'value'),'88');
  await switchProfile('demo');
  await click('dialog [data-close]');
  await switchProfile('personal');
  await click('dialog [data-close]');
  await js('location.hash="#nutrition"');
  const fresh=async()=>{
    await wait(()=>shown(planned+'summary'),'未回到餐计划');
    assert.equal(await read(grams,'value'),'140');
    assert.equal(await shown(planned+'[data-menu-restore]'),false);
    assert.equal(await read(planned+'details','open'),false);
  };
  await fresh();
  // Another tab can remove a plan and save an apparently identical one while
  // the editor is open. The conflict leaves input visible, never transfers it.
  await click(planned+'summary');
  const oldMenu=(await api('state')).plannedMeals.find(p=>p.date===today&&p.key==='lunch');
  await api('meal-plans','POST',{date:today,key:'lunch',action:'skip',token:oldMenu.token,confirm:true});
  await api('meal-plans','POST',{date:today,key:'lunch',action:'add',items:[{foodId:2000000037,grams:140}],confirm:true});
  await fill(grams,91);
  await wait(()=>shown(planned+'[data-menu-reload]'),'计划被替换后未提供重新核对');
  assert.equal(await read(grams,'value'),'91');
  assert.equal((await api('meals')).items.length,2);
  await click(planned+'[data-menu-reload]');
  await wait(async()=>await read(grams,'value')==='140','重新核对没有读取最新计划');
  await fresh();
  await click(planned+'summary');
  await fill(grams,29);
  await js('location.hash="#home"');
  await wait(()=>shown('[data-action=meal]'),'未返回首页');
  const prior=(await api('state')).plannedMeals.find(p=>p.date===today&&p.key==='lunch');
  await api('meal-plans','POST',{date:today,key:'lunch',action:'skip',token:prior.token,confirm:true});
  await api('meal-plans','POST',{date:today,key:'lunch',action:'add',items:[{foodId:2000000037,grams:140}],confirm:true});
  await js('location.hash="#nutrition"');
  await fresh();
  // The server accepted the plan. A concurrent skip and identical-looking
  // re-add must invalidate this window's success message.
  await open();
  await click('dialog [data-nm-slot="snack"]');
  await wait(()=>shown('dialog [data-nm-plan]'),'未显示加餐的可选菜品');
  await js(`(()=>{
    const native=window.fetch;
    window.fetch=async(...args)=>{
      const result=await native(...args);
      if(new URL(args[0],location.href).pathname==='/api/meal-plans'&&args[1]?.method==='POST'&&result.ok){
        window.fetch=native;
        const {date,key,items}=JSON.parse(args[1].body);
        const second=body=>native('/api/meal-plans?mode=personal',{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({date,key,confirm:true,...body})});
        const state=await native('/api/state?mode=personal').then(r=>r.json());
        const plan=state.plannedMeals.find(p=>p.key===key&&p.date===date);
        window.menuReadded=(await second({action:'skip',token:plan.token})).ok&&(await second({action:'add',items})).ok;
      }
      return result;
    };
  })()`);
  await click('dialog [data-nm-plan]');
  await wait(()=>js('window.menuReadded'),'没有重现另一窗口重新采纳相同菜单');
  await wait(async()=>!await shown('dialog[open]'),'采纳计划后没有返回');
  await wait(async()=>/已变动|已放入/.test(await read('#shell-toast')),'没有计划回执');
  assert.match(await read('#shell-toast'),/已变动/);
  assert.equal((await api('meals')).items.length,2);
  assert.equal((await api('state')).plannedMeals.filter(p=>p.key==='snack'&&p.date===today).length,1);
  const changeGrant=async(action,info={})=>{
    await click(planned+'summary');
    await fill(grams,89);
    await js('location.hash="#home"');
    await wait(()=>shown('[data-action=meal]'),'未返回首页');
    const options={method:'POST',headers:{'Content-Type':'application/json','X-ByTime':'diary'},
      body:JSON.stringify({...info,confirm:true})};
    assert.equal(await js("fetch('/api/diary/"+action+"?mode=personal',"+JSON.stringify(options)+").then(r=>r.status)"),200);
    await js('location.hash="#nutrition"');
    await fresh();
  };
  await changeGrant('authorize',{protocol:'bytime/1',origin:'https://sample.invalid.chatgpt.site',account:'1'.repeat(64)});
  await changeGrant('revoke');
  assert.equal((await api('meals')).items.length,2);
  console.log('通过 下一餐偏好、跨窗口冲突、切档案、过敏原、热量来源与保存后更新');
});
