// Temporary local profile only. The dropped response is simulated *after* a real successful insert.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async({js,send,url,wait,view,shot,click,language,fill,submit})=>{
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal')"});
  await view(1360,910);
  await send('Page.navigate',{url});
  const call=(path,method='GET',body)=>js('fetch('+JSON.stringify('/api/'+path+(path.includes('?')?'&':'?')+'mode=personal')+','+
    JSON.stringify({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})+
    ').then(async r=>{const value=await r.json();if(!r.ok)throw Error(value.error);return value})');
  const state=()=>call('state');
  const read=(q,key='innerText')=>js('document.querySelector('+JSON.stringify(q)+')?.'+key);
  const shown=q=>wait(()=>read(q,'getClientRects().length'),'未显示 '+q);
  const press=async q=>{
    await shown(q);
    const coords=await js('(()=>{const el=document.querySelector('+JSON.stringify(q)+');'+
      'el.scrollIntoView({block:"center",behavior:"instant"});const r=el.getBoundingClientRect();'+
      'const x=r.x+r.width/2,y=r.y+r.height/2;return !el.disabled&&el.contains(document.elementFromPoint(x,y))?{x,y}:null})()');
    assert.ok(coords,'遮挡或不可操作 '+q);
    for(const type of ['mousePressed','mouseReleased'])
      await send('Input.dispatchMouseEvent',{type,...coords,button:'left',clickCount:1});
  };
  const {today,profileRevision}=await state();
  const before=new Date(Date.parse(today+'T00:00:00Z')-86400000).toISOString().slice(0,10);
  await call('profile','PUT',{profileRevision,energyTarget:2200,proteinTarget:140,carbsTarget:240,fatTarget:80});
  const plan=(key,foodId,grams)=>call('meal-plans','POST',{date:today,key,action:'add',confirm:true,items:[{foodId,grams}]});
  await plan('lunch',1,200);
  await plan('dinner',15,560);
  await send('Page.navigate',{url:url+'/?manual=1#nutrition'});
  const box='dialog [data-manual-plan]',summary='dialog .meal-day-preview summary';
  const weight='dialog [data-dish-portion="0"]',slot='dialog [name=name]',date='dialog [name=date]';
  const openRice=async()=>{
    await click('.nut-details [data-fx=meal]');
    await fill(slot,'午餐');
    await fill('dialog [data-dish-name="0"]','米饭');
    await fill(weight,150);
    await shown(box);
    assert.equal(await read(box,'checked'),false);
    assert.match(await read(summary),/计划预留 932 千卡/);
    assert.match(await read('.meal-plan-match'),/同时完成午餐计划/);
  };
  const choose=async()=>{
    await press(box);
    await wait(async()=>/释放午餐预留 232 千卡/.test(await read(summary)),'未重新计算本餐预留');
    assert.match(await read(summary),/晚餐预留 700 千卡.*可安排 1,326 千卡/s);
  };
  await openRice();
  for(const width of [1360,390,320]){
    await view(width,854);
    await js('document.documentElement.dataset.theme='+JSON.stringify(width===390?'light':'dark'));
    await language('手动完成计划 '+width);
    assert.ok(await js("[...document.querySelectorAll('dialog,.meal-plan-match,.meal-commit')].every(e=>e.scrollWidth<=e.clientWidth+1)"),'布局溢出');
    if(width!==320)await shot('meal-manual-'+width);
  }
  await choose();
  assert.equal((await state()).meals.length,0);
  await fill(weight,170);
  await shown(box);
  assert.equal(await read(box,'checked'),false);
  await fill(weight,150);
  await shown(box);
  await choose();
  for(const [field,value,reset] of [[slot,'晚餐','午餐'],[date,before,today]]){
    await fill(field,value);
    await wait(async()=>!!await read(summary),'没有新日试算');
    assert.equal(await read(box,'checked'),undefined);
    if(field===slot)assert.match(await read('.meal-plan-match'),/晚餐计划仍预留 700 千卡/);
    await fill(field,reset);
    await shown(box);
    assert.equal(await read(box,'checked'),false);
    await choose();
  }
  const retime=async fields=>{
    const task=(await state()).agenda.items.find(t=>t.key==='lunch');
    await call('daily-task?date='+today,'PUT',{task:'lunch',revision:task.revision,...fields});
  };
  await retime({clock:'13:15'});
  await click('dialog button[type=submit]');
  await shown('dialog .fx-error');
  await wait(async()=>/13:15/.test(await read('.meal-plan-match')),'没有重新核对生效时间');
  assert.equal(await read(box,'checked'),false);
  assert.equal(await read(weight,'value'),'150');
  assert.equal((await state()).meals.length,0);
  await choose();
  await view(390,840);
  await shot('meal-manual-selected');
  await js(`(()=>{
    const native=window.fetch;
    window.fetch=async(...args)=>{
      const response=await native(...args);
      if(new URL(args[0],location.href).pathname==='/api/meals'&&args[1]?.method==='POST'&&response.ok){
        window.fetch=native;
        window.droppedOnce=true;
        throw Error('测试：响应丢失');
      }
      return response;
    };
  })()`);
  await submit();
  await shown('[data-receipt=undo]');
  assert.ok(await js('window.droppedOnce'));
  const saved=await state();
  assert.equal(saved.meals.length,1);
  assert.equal(saved.energyDay.budget.actual.kcal,174);
  assert.equal(saved.energyDay.budget.reserved.kcal,700);
  assert.equal(saved.agenda.items.find(t=>t.key==='lunch').status,'done');
  await press('[data-receipt=undo]');
  await wait(async()=>/已恢复午餐计划/.test(await read('.meal-receipt')),'未恢复待办');
  const undone=await state();
  assert.equal(undone.meals.length,0);
  assert.equal(undone.energyDay.budget.reserved.kcal,932);
  await openRice();
  await choose();
  await retime({status:'done'});
  await click('dialog button[type=submit]');
  await shown('dialog .fx-error');
  await wait(async()=>/仍预留/.test(await read('.meal-plan-match')),'另一个窗口完成后仍显示确认');
  assert.equal(await read(box,'checked'),undefined);
  assert.equal((await state()).meals.length,0);
  await click('dialog [data-close]');
  await retime({status:null});
  await openRice();
  await choose();
  await click('dialog [data-close]');
  for(const mode of ['demo','personal']){
    await js('location.hash="profile"');
    await click('[data-fx=switch-mode]');
    await wait(()=>js("localStorage.getItem('bytime-mode')==="+JSON.stringify(mode)),'档案未切换');
    assert.equal(await read(box,'checked'),undefined);
  }
  await js('location.hash="nutrition"');
  // Mark the original as separate after returning to this profile. A later
  // browse or a previously checked draft must never imply consent.
  await openRice();
  await submit();
  const separate=await state();
  assert.equal(separate.meals.length,1);
  assert.equal(separate.energyDay.budget.reserved.kcal,932);
  await shown('[data-menu-action=link]');
  await click('[data-receipt=close]');
  await plan('breakfast',1,200);
  await click('.nut-details [data-fx=meal]');
  await fill(slot,'早餐');
  await fill('dialog [data-dish-name="0"]','米饭');
  await fill(weight,150);
  await shown(box);
  await press(box);
  await wait(async()=>/释放早餐预留/.test(await read(summary)),'早餐未选中');
  // Another window corrects the just-created portion before this one reads back.
  await js(`(()=>{
    const native=window.fetch;
    window.fetch=async(...args)=>{
      const result=await native(...args);
      if(new URL(args[0],location.href).pathname==='/api/meals'&&args[1]?.method==='POST'&&result.ok){
        window.fetch=native;
        const {id,revision}=await result.clone().json();
        const {date,name,journalVersion}=JSON.parse(args[1].body);
        const changed=await native('/api/meals/'+id+'?mode=personal',{method:'PUT',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({name,date,revision,journalVersion,requestId:crypto.randomUUID(),
                               dishes:[{name:'米饭',portionGrams:110,items:[{foodId:1,grams:110}]}]})});
        window.otherChanged=changed.ok;
      }
      return result;
    };
  })()`);
  await submit();
  await shown('.meal-receipt');
  assert.ok(await js('window.otherChanged'));
  assert.match(await read('.meal-receipt'),/记录又有变化/);
  assert.equal(await read('[data-receipt=undo]'),undefined);
  assert.equal((await state()).energyDay.budget.actual.kcal,301.6);
  console.log('通过 手动记餐仅经勾选完成同餐计划，改分量、改期、换档案、已完成、丢回执与撤销');
});
