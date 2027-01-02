// The image and desktop inference bridge are synthetic. Use the real editor, HTTP routes and disposable SQLite diary.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,view,click,wait,fill,language,url,shot}) => {
  const state = () => js("fetch('/api/state?mode=personal').then(r=>r.json())");
  const visible = selector => js('!!document.querySelector('+JSON.stringify(selector)+')?.getClientRects().length');
  const see = selector => wait(()=>visible(selector),'未显示 '+selector);
  const count = () => js('window.plateCalls.length');
  const grams = () => js('Array.from(document.querySelectorAll("[data-plate-grams]"),e=>e.valueAsNumber)');
  const summary = () => js('document.querySelector("[data-plate-summary]").innerText');
  const settled = async () => {
    await see('[data-plate-summary]:not([hidden])');
    await see('[data-plate-recalc]:enabled');
    await wait(async()=>/千卡/.test(await summary()),'核算结果未返回');
  };
  async function fits() {
    const selectors = ['dialog','.fx-dialog-body','.dish-form','.meal-photo-picker','.plate-assist',
      '[data-plate-prompt]','[data-plate-summary]','[data-plate-extra]','[data-plate-row]','.plate-dish','.plate-nutrients','.meal-commit'];
    assert.deepEqual(await js('Array.from(document.querySelectorAll('+JSON.stringify(selectors.join(','))+
      ')).filter(e=>e.clientWidth&&e.scrollWidth>e.clientWidth+1).map(e=>e.className || e.tagName)'),[]);
    assert.equal(await js('document.querySelector(".plate-assist").clientWidth>document.querySelector(".meal-photo-picker").clientWidth*.75'),true);
  }
  const choose = async () => {
    await js(`(async()=>{
      const c=document.createElement('canvas'); c.width=320;c.height=224;
      const g=c.getContext('2d');
      g.fillStyle='#1e3e56';g.fillRect(0,0,320,224);g.fillStyle='#ffc002';g.fillRect(80,56,160,112);
      const blob=await new Promise(resolve=>c.toBlob(resolve,'image/png'));
      const transfer=new DataTransfer();
      transfer.items.add(new File([blob],'不应传出的样图名.png',{type:'image/png'}));
      const input=document.querySelector('dialog [data-photo]');
      input.files=transfer.files;input.dispatchEvent(new Event('change',{bubbles:true}));
    })()`);
    await see('[data-fr-run]:enabled');
    await see('[data-plate-net]');
  };
  const open = async () => {
    await click('[data-action=photo-review]');
    await fill('.dish-form [name=name]','午餐');
    await choose();
  };
  const cancel = async () => {
    await click('dialog [data-close]');
    await wait(async()=>!await visible('dialog[open]'),'弹窗未关闭');
  };
  const sendCrop = async (net='300') => {
    await fill('[data-plate-net]',net);
    await click('[data-plate-start]');
    await see('[data-plate-confirm]');
    await click('[data-plate-confirm]');
    await settled();
  };

  await view(1280,860);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal')"});
  await send('Page.navigate',{url:url+'/#nutrition'});
  await see('[data-action=photo-review]');
  const initial = await state();
  assert.equal(initial.meals.length,0);
  await open();
  await click('[data-photo-preview-only]');
  await wait(async()=>(await state()).mealPhotoConsent===false,'未保留仅预览选项');
  await see('[data-plate-unavailable]');
  assert.equal(await visible('[data-plate-start]'),false);
  await fill('[data-plate-net]','300');
  await click('[data-plate-handoff] summary');
  await see('[data-plate-copy]');
  assert.match(await js('document.querySelector("[data-plate-context]").innerText'),/午餐.*300.*克/);
  await language('仅本机和文字交接');
  await fits();
  await js(`(()=>{
    window.plateCalls=[];
    window.pywebview={api:{
      cancel_meal_photo:async key=>{window.cancelledPlate=key},
      estimate_meal_photo:async (request,key)=>{
      window.currentPlate=key;
      const pixels=atob(request.rgb);
      const mid=(Math.floor(request.height/2)*request.width+Math.floor(request.width/2))*3;
      window.plateCalls.push({fields:Object.keys(request).sort(),confirm:request.confirm,net:request.netGrams,
        width:request.width,height:request.height,length:pixels.length,
        color:[...pixels.slice(mid,mid+3)].map(x=>x.charCodeAt(0))});
      if(window.failPlate)return {error:'未能完成分析，请重试。'};
      const result={
        dishes:[
          {name:'米饭',grams:120,source:'library',referenceId:1,locked:false,
           per100:{kcal:116,protein:2.6,carbs:25.9,fat:.3},totals:{kcal:139.2,protein:3.12,carbs:31.08,fat:.36}},
          {name:'合成测试菜',grams:180,source:'model',referenceId:null,locked:false,
           per100:{kcal:132,protein:8,carbs:16,fat:4},totals:{kcal:237.6,protein:14.4,carbs:28.8,fat:7.2}}
        ],
        netGrams:request.netGrams,totalGrams:300,mode:'combined',
        totals:{kcal:376.8,protein:17.52,carbs:59.88,fat:7.56}
      };
      if(window.deferPlate)await new Promise(resolve=>window.releasePlate=resolve);
      return result;
    }}};
    window.dispatchEvent(new Event('pywebviewready'));
  })()`);

  // Opening or cancelling a preview must not send anything. Nor can a prior approval follow a changed meal.
  await click('[data-plate-start]');
  await see('[data-plate-crop] canvas');
  assert.equal(await visible('.dish-form button[type=submit]'),false);
  await fits();
  await click('[data-plate-cancel]');
  await click('[data-plate-start]');
  await fill('[data-plate-net]','200');
  assert.equal(await visible('[data-plate-confirm]'),false);
  await click('[data-plate-start]');
  await fill('.dish-form [name=name]','晚餐');
  assert.equal(await visible('[data-plate-confirm]'),false);
  await fill('.dish-form [name=name]','午餐');
  await click('[data-plate-start]');
  await fill('.dish-form [name=date]','2020-01-04');
  assert.equal(await visible('[data-plate-confirm]'),false);
  await fill('.dish-form [name=date]',initial.today);
  assert.equal(await count(),0);
  await fill('[data-plate-net]','-14');
  await click('[data-plate-start]');
  assert.match(await js('document.querySelector("[data-plate-status]").innerText'),/净重/);
  assert.equal(await count(),0);
  // Only the middle rectangle may reach the bridge.
  await fill('[data-plate-net]','300');
  const [px,py]=await js(`(()=>{
    const c=document.querySelector('[data-fr-photo]');c.scrollIntoView({block:'center'});
    const r=c.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2];
  })()`);
  for(const type of ['mousePressed','mouseReleased'])
    await send('Input.dispatchMouseEvent',{type,x:px,y:py,button:'left',buttons:type==='mouseReleased'?0:1,clickCount:1});
  await click('[data-plate-start]');
  assert.equal(await visible('[data-plate-confirm]'),false);
  assert.match(await js('document.querySelector("[data-plate-status]").innerText'),/重新框选/);
  assert.equal(await count(),0);
  await click('[data-fr-whole]');
  const [x,y,w,h] = await js(`(()=>{
    const c=document.querySelector('[data-fr-photo]');c.scrollIntoView({block:'center'});
    const r=c.getBoundingClientRect();return [r.x,r.y,r.width,r.height];
  })()`);
  for (const [type,ratio] of [['mousePressed',.25],['mouseMoved',.75],['mouseReleased',.75]]) {
    await send('Input.dispatchMouseEvent',{type,x:x+w*ratio,y:y+h*ratio,button:'left',buttons:type==='mouseReleased'?0:1,clickCount:1});
  }
  assert.equal(await js('document.querySelector("[data-plate-net]").valueAsNumber'),300);
  await click('[data-plate-start]');
  const region = await js('(()=>{const c=document.querySelector("[data-plate-crop] canvas");return [c.width,c.height]})()');
  assert.ok(Math.abs(region[0]-160)<=2 && Math.abs(region[1]-112)<=2);
  await js('const button=document.querySelector("[data-plate-confirm]");button.click();button.click()');
  await settled();
  assert.equal(await count(),1);
  const sent = await js('window.plateCalls[0]');
  assert.deepEqual(sent.fields,['confirm','height','netGrams','rgb','width']);
  assert.equal(sent.confirm,true);
  assert.equal(sent.net,300);
  assert.deepEqual([sent.width,sent.height],region);
  assert.equal(sent.length,region[0]*region[1]*3);
  assert.ok(sent.color[0]>240 && sent.color[1]>180 && sent.color[2]<20);
  assert.deepEqual(await grams(),[120,180]);
  assert.match(await summary(),/376\.8 千卡/);
  for(const target of ['1.01','10.01','300']){
    await fill('[data-plate-net]',target);
    await settled();
  }
  assert.deepEqual(await grams(),[120,180]);
  assert.equal(await visible('[data-plate-sync]'),false);
  assert.match(await js('document.querySelector("[data-plate-local]").textContent'),/开启自动同步/);
  assert.equal(await visible('[data-dish-list]'),false);
  await click('[data-plate-add]');
  await fill('[data-plate-search]','仅供本机查找的内容');
  await click('[data-plate-append]');
  assert.match(await js('document.querySelector("[data-plate-feedback]").textContent'),/先选择/);
  await click('.dish-form button[type=submit]');
  assert.equal((await state()).meals.length,0);
  assert.match(await js('document.querySelector("dialog .fx-error").innerText'),/加入补充/);
  await fill('[data-plate-search]','白米饭');
  await fill('[data-plate-food]','1');
  await fill('[data-plate-extra-grams]','79');
  await click('[data-plate-append]');
  assert.match(await js('document.querySelector("[data-plate-feedback]").textContent'),/已有/);
  await fill('[data-plate-search]','宫保鸡丁');
  assert.deepEqual(await js('Array.from(document.querySelector("[data-plate-food]").options,o=>o.value)'),['','2000000028','2050000009']);
  assert.equal(await js('document.querySelector("[data-plate-food]").value'),'');
  await fill('[data-plate-search]','家常红烧牛肉');
  assert.equal(await js('document.querySelector("[data-plate-food]").value'),'2000000001');
  await fill('[data-plate-extra-grams]','50.001');
  await click('[data-plate-append]');
  assert.match(await js('document.querySelector("[data-plate-feedback]").textContent'),/两位小数/);
  await fill('[data-plate-extra-grams]','50');
  await fits();
  await view(375,812);
  await fits();
  await js('(()=>{const b=document.querySelector("[data-plate-append]");b.click();b.click()})()');
  await settled();
  assert.deepEqual(await grams(),[100,150,50]);
  assert.equal(await js('document.querySelector("[data-plate-row]:last-child [data-plate-lock]").checked'),true);
  assert.match(await js('document.querySelector("[data-plate-row]:last-child [data-plate-source]").textContent'),/资料库/);
  assert.equal(await js('document.querySelector("[data-plate-search]").value'),'');
  await click('[data-plate-row]:last-child [data-plate-remove]');
  await settled();
  assert.deepEqual(await grams(),[120,180]);
  assert.equal(await count(),1);
  await click('[data-plate-row]:last-child [data-plate-expand]');
  await fits();
  await fill('[data-plate-row]:last-child [data-plate-density=protein]','9');
  await settled();
  assert.match(await summary(),/19\.32 克/);
  await fill('[data-plate-grams]','310');
  await wait(()=>js('document.querySelector("[data-plate-status]").innerText.includes("超出")'),'没有提示固定分量超重');
  assert.equal(await js('document.querySelector("[data-plate-lock]").checked'),true);
  assert.doesNotMatch(await summary(),/376\.8/);
  await fill('[data-plate-grams]','100');
  await settled();
  assert.deepEqual(await grams(),[100,200]);
  assert.match(await summary(),/380 千卡/);
  await click('[data-plate-lock]');
  await settled();
  await fill('[data-plate-net]','330');
  await settled();
  assert.deepEqual(await grams(),[110,220]);
  assert.match(await summary(),/418 千卡/);
  assert.equal(await count(),1);
  assert.equal((await state()).meals.length,0);
  await fits();

  // Double activation of the main record button must not create two meals.
  await see('.dish-form button[type=submit]:enabled');
  await js('(()=>{const b=document.querySelector(".dish-form button[type=submit]");b.click();b.click()})()');
  await wait(async()=>!await visible('dialog[open]') || await visible('dialog .fx-error:not([hidden])'),'照片餐食未能记入');
  assert.equal(await js('document.querySelector("dialog .fx-error")?.innerText||""'),'');
  const saved = await state();
  assert.equal(saved.meals.length,1);
  assert.deepEqual(saved.mealPhotos,[]);
  const meal = saved.meals[0];
  assert.equal(meal.date,initial.today);
  assert.equal(meal.name,'午餐');
  assert.equal(meal.dishes[0].portionGrams,330);
  assert.equal(meal.labelSource,'照片估算');
  assert.deepEqual(meal.photoParts.map(p=>p.grams),[110,220]);
  assert.deepEqual(meal.photoParts.map(p=>p.source),['library','model']);
  await see('[data-photo-part] summary');
  await click('[data-photo-part] summary');
  assert.match(await js('document.querySelector("[data-photo-part] .nut-dish-stats").innerText'),/蛋白质.*2\.86/);
  assert.match(await js('document.querySelector("[data-n-photo-status]").innerText'),/330 克/);
  for (const [key,value] of Object.entries({kcal:418,protein:22.66,carbs:63.69,fat:9.13})) {
    assert.equal(meal.totals[key],value);
    assert.equal(saved.summary.known[key],value);
  }
  assert.equal(saved.energyDay.kcal,418);
  await js('location.hash="home"');
  await wait(()=>js('document.querySelector(".energy-card .meter-number")?.innerText==="418"'),'首页摄入未更新');
  // The original home-screen editor keeps its photo picker inside the left column.
  await click('.energy-card [data-action=meal]');
  await click('dialog .meal-photo-picker>summary');
  await choose();
  await fits();
  await view(1366,850);
  await fits();
  await fill('[data-fr-name]','米饭');
  await click('[data-plate-start]');
  assert.equal(await visible('[data-plate-confirm]'),false);
  assert.match(await js('document.querySelector("[data-plate-status]").innerText'),/清空/);
  await fill('[data-fr-name]','');
  await fill('.dish-form [name=name]','晚餐');
  await sendCrop();
  await fits();
  await fill('[data-plate-net]','');
  await settled();
  await click('[data-plate-add]');
  await fill('[data-plate-search]','苹果');
  await fill('[data-plate-extra-grams]','50');
  await fits();
  await click('[data-plate-append]');
  await settled();
  assert.deepEqual(await grams(),[120,180,50]);
  assert.match(await summary(),/350 克/);
  await click('[data-plate-add]');
  await fill('[data-plate-search]','红烧牛肉');
  await fill('.dish-form [name=name]','加餐');
  assert.equal(await visible('[data-plate-extra]'),false);
  assert.equal(await js('document.querySelector("[data-plate-search]").value'),'');
  await see('[data-dish-list]');
  await cancel();
  await view(375,812);
  await js('location.hash="nutrition"');
  await open();
  await sendCrop();
  assert.match(await js('document.querySelector("[data-plate-local]").textContent'),/重复.*本机/);
  assert.equal(await visible('[data-plate-sync]'),false);
  await see('[data-plate-edit]');
  await click('.dish-form button[type=submit]');
  await see('dialog .fx-error:not([hidden])');
  assert.equal((await state()).meals.length,1);
  await click('[data-plate-remove]');
  await settled();
  assert.deepEqual(await grams(),[300]);
  await fill('[data-plate-grams]','220.25');
  await wait(()=>js('document.querySelector("[data-plate-status]").innerText.includes("还差")'),'未提示尚余的重量');
  await click('[data-plate-add]');
  assert.equal(await js('document.querySelector("[data-plate-extra-grams]").valueAsNumber'),79.75);
  await fill('[data-plate-search]','苹果');
  await click('[data-plate-append]');
  await settled();
  assert.deepEqual(await grams(),[220.25,79.75]);
  await click('[data-plate-add]');
  await fill('[data-plate-search]','米饭');
  await click('[data-plate-abandon]');
  await settled();
  assert.deepEqual(await grams(),[220.25,79.75]);
  await click('[data-plate-discard]');
  await see('[data-fr-name]');
  await see('[data-dish-list]');
  await fits();
  await js('window.failPlate=true');
  await click('[data-plate-start]');
  await click('[data-plate-confirm]');
  await see('[data-plate-handoff]');
  assert.match(await js('document.querySelector("[data-plate-status]").innerText'),/未能/);
  await js('window.failPlate=false;window.deferPlate=true');
  await click('[data-plate-start]');
  await click('[data-plate-confirm]');
  await wait(()=>js('!!window.releasePlate'),'未开始延迟识别');
  await choose();
  assert.equal(await js('!!window.cancelledPlate && window.cancelledPlate===window.currentPlate'),true);
  await js('window.releasePlate()');
  await see('[data-plate-start]');
  assert.equal(await visible('[data-plate-review]'),false);
  await cancel();
  assert.equal((await state()).meals.length,1);
  // A separate meal uses only food references after correction. Removing and restoring it leaves lunch untouched.
  await js('window.deferPlate=false');
  await view(1280,860);
  const seed={date:initial.today,key:'dinner',action:'add',confirm:true,items:[{foodId:1,grams:150}]};
  assert.ok(await js(`fetch('/api/meal-plans?mode=personal',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(${JSON.stringify(seed)})}).then(r=>r.ok)`));
  assert.ok(await js(`fetch('/api/meal-plans?mode=personal',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(${JSON.stringify({...seed,key:'snack',items:[{foodId:15,grams:80}]})})}).then(r=>r.ok)`));
  const task=(await state()).agenda.items.find(t=>t.key==='dinner');
  assert.ok(await js(`fetch('/api/daily-task?mode=personal&date=${initial.today}',{method:'PUT',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(${JSON.stringify({task:'dinner',clock:'21:10',revision:task.revision})})}).then(r=>r.ok)`));
  await click('[data-action=photo-review]');
  await fill('.dish-form [name=name]','晚餐');
  await choose();
  await sendCrop('');
  assert.equal(await js('window.plateCalls.at(-1).net'),null);
  await fill('[data-plate-row]:last-child [data-plate-name]','宫保鸡丁');
  await settled();
  const picker='[data-plate-row]:last-child [data-plate-reference]';
  await see(picker);
  const options=await js('Array.from(document.querySelector('+JSON.stringify(picker)+').options,o=>o.value)');
  assert.ok(options.length>=3);
  const initialChoice=await summary();
  for(const choice of options.slice(1,3)){
    await fill(picker,choice);
    await settled();
    assert.ok(await js('document.querySelector("[data-plate-row]:last-child [data-plate-density]").readOnly'));
    assert.notEqual(await summary(),initialChoice);
  }
  await fill(picker,'');
  await settled();
  assert.equal(await summary(),initialChoice);
  await fill('[data-plate-row]:last-child [data-plate-name]','红烧牛肉');
  await settled();
  await wait(()=>js('Array.from(document.querySelectorAll("[data-plate-source]")).every(e=>e.innerText.includes("资料库"))'),'改为资料库菜品后未重新匹配');
  await click('[data-plate-row]:last-child [data-plate-expand]');
  assert.ok(await js('document.querySelector("[data-plate-row]:last-child [data-plate-density]").readOnly'));
  assert.match(await js('document.querySelector(".dish-form button[type=submit]").textContent'),/按实吃完成晚餐/);
  assert.match(await js('document.querySelector("[data-plate-intent]").innerText'),/21:10 · 晚餐待办/);
  assert.match(await summary(),/预计剩余 .*释放晚餐预留 174 千卡.*加餐预留 100 千卡/);
  const projected=await summary();
  await see('[data-plate-note]');
  await fits();
  await view(390,900);
  await click('[data-plate-budget] summary');
  assert.match(await summary(),/蛋白质.*预留 17\.6 克/);
  await js("document.querySelector('[data-plate-budget]').scrollIntoView({block:'center'})");
  await fits();
  await shot('nutrition-photo-preview-390');
  await view(1280,860);
  await click('.dish-form button[type=submit]');
  await wait(async()=>!await visible('dialog[open]'),'纯资料库餐食未能记入');
  const dinner = (await state()).meals.find(row=>row.name==='晚餐');
  assert.ok(!(await state()).plannedMeals.some(r=>r.key==='dinner'));
  const postedBudget=(await state()).energyDay.budget;
  assert.equal(postedBudget.reserved.kcal,100);
  if(postedBudget.available.kcal!==null)assert.ok(projected.includes(
      (postedBudget.available.kcal<0?'超出 ':'可安排 ')+Math.abs(postedBudget.available.kcal).toLocaleString('zh-CN')+' 千卡'));
  assert.ok(dinner);
  assert.deepEqual(dinner.dishes.map(x=>x.portionGrams),[120,180]);
  assert.ok(dinner.totals.kcal>0 && dinner.totalsKnown);
  await click('[data-fx=delete-meal][data-mid="'+dinner.id+'"]');
  await click('dialog [data-fx=remove]');
  await wait(async()=>(await state()).meals.length===1,'删除晚餐未能恢复当天汇总');
  const after = await state();
  assert.deepEqual(after.meals[0].totals,meal.totals);
  assert.equal(after.summary.known.kcal,418);
  assert.ok(after.plannedMeals.some(r=>r.key==='dinner'));
  await click('[data-receipt=undo]');
  await wait(async()=>(await state()).meals.length===2,'撤销未能恢复晚餐');
  const restored = await state();
  assert.deepEqual(restored.meals.find(row=>row.name==='晚餐').totals,dinner.totals);
  assert.equal(restored.summary.known.kcal,Math.round((418+dinner.totals.kcal)*100)/100);
  assert.ok(!restored.plannedMeals.some(r=>r.key==='dinner'));
  await view(320,800);
  await click('[data-action=photo-review]');
  await fill('.dish-form [name=name]','早餐');
  await choose();
  await sendCrop('');
  await fill('[data-plate-basis]','portion');
  await settled();
  assert.deepEqual(await grams(),[60,180]);
  await fill('[data-plate-served]','300');
  await settled();
  assert.deepEqual(await grams(),[150,180]);
  await fill('[data-plate-grams]','145');
  await settled();
  assert.deepEqual(await grams(),[145,180]);
  await fits();
  await click('[data-plate-note]');
  await see('[data-rv-delete]');
  assert.match(await js('document.querySelector(".rv-day").textContent'),/仅分析/);
  assert.equal((await state()).meals.length,2);
  await shot('v3-photo-note-320');
  await cancel();
  const posts = await js('performance.getEntriesByType("resource").map(e=>new URL(e.name).pathname)');
  assert.equal(posts.filter(path=>path==='/api/meals/photo-confirm').length,2);
  assert.ok(posts.includes('/api/meals/photo-estimate'));
  assert.ok(!posts.some(path=>path==='/api/food-vision'||path==='/api/meal-photos'));
  // Explicitly opt in to the separate local album for a synthetic snack
  // picture. Reverting this new serving must never remove the local file.
  const snack=async()=>{
    await click('[data-action=photo-review]');
    await fill('.dish-form [name=name]','加餐');
    await choose();
    if(!(await state()).mealPhotoConsent){
      await click('[data-photo-allow]');
      await wait(async()=>(await state()).mealPhotoConsent===true,'没有打开本机相册保存');
    }
    await sendCrop('300');
    assert.match(await js('document.querySelector(".dish-form button[type=submit]").textContent'),/按实吃完成加餐/);
    await click('.dish-form button[type=submit]');
    await wait(async()=>!await visible('dialog[open]'),'未完成加餐');
    await see('[data-receipt=undo]');
  };
  await snack();
  const local=await state();
  assert.equal(local.meals.length,3);
  assert.equal(local.mealPhotos.length,1);
  assert.equal(local.energyDay.budget.reserved.kcal,0);
  await click('[data-receipt=undo]');
  await wait(()=>js('document.querySelector(".meal-receipt")?.textContent.includes("已恢复加餐计划")'),'未恢复加餐');
  const undone=await state();
  assert.deepEqual(undone.energyDay.budget,restored.energyDay.budget);
  assert.deepEqual(undone.mealPhotos,local.mealPhotos);
  assert.deepEqual(undone.meals,restored.meals);
  await click('[data-receipt=close]');
  // Drop just the reply. The retry verifies the original record and must
  // not repeat an archive or authorize a handoff.
  await js(`(()=>{
    const native=window.fetch;
    window.testAlbumPosts=0;
    window.fetch=async(...args)=>{
      const reply=await native(...args);
      const path=new URL(args[0],location.href).pathname;
      if(path==='/api/meal-photos'&&args[1]?.method==='POST')window.testAlbumPosts++;
      if(path==='/api/meals/photo-confirm'&&reply.ok&&!window.droppedPhoto){
        window.droppedPhoto=true;
        throw Error('合成回执丢失');
      }
      return reply;
    };
  })()`);
  await snack();
  assert.ok(await js('window.droppedPhoto'));
  assert.equal(await js('window.testAlbumPosts'),0);
  assert.deepEqual((await state()).mealPhotos,local.mealPhotos);
  assert.equal((await state()).meals.length,3);
  await click('[data-receipt=undo]');
  await wait(async()=>(await state()).meals.length===2,'重试后没有找到本次撤销回执');
  assert.deepEqual((await state()).mealPhotos,local.mealPhotos);
  console.log('通过 临时个人档案的餐图确认、整餐净重、只读核算、保存与首页、同餐提示及过期结果。识别桥使用合成样例。');
});
