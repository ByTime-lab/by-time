import {runBrowser} from './browser.mjs';
import assert from 'node:assert/strict';

// All mutations made by this suite use the disposable database started by runBrowser.
await runBrowser(async({js,send,view,click,wait,fill,shot,language,url})=>{
  const exists=q=>js('!!document.querySelector('+JSON.stringify(q)+')');
  const visibleText=s=>js('document.body.innerText.includes('+JSON.stringify(s)+')');
  const api=async(path,method='GET',body)=>js(`(async()=>{const r=await fetch(${JSON.stringify('/api/'+path+(path.includes('?')?'&':'?')+'mode=demo')},{method:${JSON.stringify(method)},headers:{'Content-Type':'application/json'},body:${body===undefined?'undefined':JSON.stringify(JSON.stringify(body))}});const v=await r.json();if(!r.ok)throw Error(v.error||r.status);return v})()`);
  const reload=async(selector)=>{await send('Page.reload');await wait(()=>exists(selector),'刷新后未显示 '+selector)};
  const close=()=>click('dialog [data-close]');
  const selectNav=async(key)=>{await click('nav a[href="#'+key+'"]');await wait(()=>js('location.hash==="#'+key+'"'),'导航未切换')};
  await view(1440,900);await send('Page.navigate',{url});await wait(()=>exists('[data-action=meal]'),'新版记录首页未加载');
  await language('桌面记录模式');await shot('desktop');
  await view(390,844);await language('手机记录模式');await shot('mobile');await view(1440,900);
  const state=await api('state'),date=state.today,ageDate=n=>new Date(Date.parse(date+'T00:00:00Z')-n*86400000).toISOString().slice(0,10);
  assert.match(await js('document.querySelector(".meter-target").innerText'),new RegExp(Number(state.profile.energyTarget).toLocaleString('zh-CN')));
  await click('.energy-card [data-action=meal]');assert.ok(await exists('[data-tab=manual]'),'能量卡片进入记餐');await close();
  await click('.training-card [data-action=library]');await wait(()=>exists('[data-bt-exercise="1"]'),'训练卡片未打开动作库');
  assert.ok(await js('document.querySelectorAll(".bt-ex-list [data-bt-exercise]").length')>=50,'动作库应能直接浏览扩充后的动作');
  await fill('[data-ex-search]','深蹲');assert.ok(await js('document.querySelector(".bt-ex-list").innerText.includes("深蹲")'));
  await click('[data-bt-exercise="1"]');await wait(()=>exists('dialog [data-workout-set]'),'选择动作后应进入逐组记录');await close();
  await click('[data-action=review]');await wait(()=>visibleText('公斤'),'训练后复盘未就绪');await language('训练复盘');await close();
  const beforeWork=state.workouts.length,beforeTarget=state.profile.energyTarget;
  await click('[data-view-mode=goal]');await wait(()=>visibleText('目标规划'),'未切换至目标模式');
  await wait(()=>js('document.querySelector("[data-view-mode=goal]")?.getAttribute("aria-pressed")==="true"'),'目标模式未保存');
  await reload('[data-action=goal-settings]');assert.equal((await api('state')).profile.viewMode,'goal');
  await wait(()=>exists('[data-bt=accept-energy]'),'目标推荐未加载');
  assert.equal((await api('state')).profile.energyTarget,beforeTarget,'浏览推荐不应自动改目标');assert.equal((await api('state')).workouts.length,beforeWork,'浏览推荐不应自动添加训练');
  await language('目标模式');await shot('goals');
  await view(320,720);await language('窄屏目标模式');await view(1440,900);
  const rec=await api('plan?date='+date);
  if(rec.energyTarget!==beforeTarget){await click('[data-bt=accept-energy]');await wait(async()=>(await api('state')).profile.energyTarget===rec.energyTarget,'未保存采纳的能量目标')}
  await wait(()=>exists('[data-plan-index]:not(:disabled)'),'没有可选动作草案');await click('[data-plan-index]:not(:disabled)');
  await click('[data-bt=accept-workouts]');await wait(async()=>(await api('state')).workouts.length===beforeWork+1,'选中一项应只采纳一项');
  await click('[data-action=goal-settings]');assert.equal(await js('document.querySelectorAll("dialog [data-bt-goal]").length'),7,'有七个标准目标');
  await click('[data-bt-goal="提升耐力"]');
  const priorityOrder=()=>js('[...document.querySelectorAll("dialog .bt-priority strong")].map(item=>item.textContent)');
  const gripPoint=index=>js(`(()=>{const grip=document.querySelector('dialog [data-goal-grip="${index}"]');const box=grip.getBoundingClientRect();return {x:box.left+box.width/2,y:box.top+box.height/2}})()`);
  assert.equal(await exists('dialog [data-move]'),false,'目标改用同一把手排序');
  const dragFrom=await gripPoint((await priorityOrder()).length-1), dragBefore=await gripPoint(0);
  await send('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',buttons:1,clickCount:1,...dragFrom});
  await send('Input.dispatchMouseEvent',{type:'mouseMoved',button:'left',buttons:1,x:dragFrom.x,y:dragBefore.y-10});
  await send('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',buttons:0,clickCount:1,x:dragFrom.x,y:dragBefore.y-10});
  assert.equal((await priorityOrder())[0],'提升耐力','鼠标拖动应调整首要目标');

  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'ArrowDown',code:'ArrowDown',windowsVirtualKeyCode:40});
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'ArrowDown',code:'ArrowDown',windowsVirtualKeyCode:40});
  assert.equal((await priorityOrder())[1],'提升耐力','排序后聚焦的把手应支持键盘调序');

  await view(390,844);
  const touchFrom=await gripPoint(1),touchBefore=await gripPoint(0);
  await send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[touchFrom]});
  await send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:touchFrom.x,y:touchBefore.y-10}]});
  await send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  assert.equal((await priorityOrder())[0],'提升耐力','触摸拖动也应调整优先级');
  await click('[data-bt=save-goals]');
  await wait(async()=>(await api('state')).profile.goals[0]==='提升耐力','目标优先级调序未保存');
  await wait(()=>js('document.querySelector(".goal-direction h2")?.textContent.split(" · ")[0]==="提升耐力"'),'已保存的首要目标未刷新到页面');
  await click('[data-view-mode=record]');await wait(()=>exists('.energy-card'),'切换回记录模式失败');
  await view(390,844);await language('手机记录模式');
  await view(320,720);await language('窄屏记录模式');await view(390,844);
  await selectNav('profile');
  await click('[data-action=service-settings],[data-fx=service-settings],[data-bt=service-settings]');await wait(()=>exists('dialog input'),'服务设置未显示');
  await language('文字服务设置');
  await fill('dialog [name=baseUrl]','http://127.0.0.1:1/v1');await fill('dialog [name=model]','演示模型');
  await click('dialog [data-bt-save]');await click('[data-bt=test-service]');assert.ok(await exists('[data-bt=confirm-test]'),'连通测试需要单独确认');await close();
  await click('[data-fx=review]');await click('[data-bt=review-preview]');await wait(()=>exists('[data-bt=confirm-send]'),'模型复盘需可预览并确认摘要');
  assert.ok(await js('document.querySelector("dialog [data-preview] pre")?.innerText.includes("组")'),'可检查具体摘要');
  assert.ok(await js('document.querySelector("dialog [data-preview]").innerText.includes("127.0.0.1:1")'),'显示接收方');
  assert.ok(await js('!performance.getEntriesByType("resource").some(r=>r.name.includes("/api/review/generate")||r.name.includes("/api/model/test"))'),'保存或预览不能代替确认');await close();
  await api('model','DELETE');
  await selectNav('training');await wait(()=>exists('.bt-page'),'新版训练页未显示');await language('手机训练页');await shot('training-mobile');
  await click('[data-bt=library]');await language('手机动作库');await shot('library-mobile');await view(320,720);await language('窄屏动作库');await close();await view(390,844);
  await selectNav('nutrition');await wait(()=>exists('.nut-page'),'新版饮食页未显示');
  const history=await api('energy?date='+ageDate(1)+'&days=1');
  assert.ok(history.items[0].target>0,'演示历史应保有当日目标');
  // Deterministic patient-independent fixture: use only the demo identity and API.
  for(const [index,status] of ['below','within','above'].entries()){
    const d=ageDate(3-index),old=await api('meals?date='+d);
    for(const m of old.items)await api('meals/'+m.id,'DELETE');
    const actual=await api('energy?date='+d+'&days=1'),t=actual.items[0].target;
    assert.ok(t>0,'采样日有已知演示目标');
    await api('meals','POST',{date:d,name:'测试午餐',items:[{foodId:1,grams:Math.round(t*[.72,1,1.28][index]*100/state.foods.find(x=>x.id===1).kcal)}]});
    await api('nutrition-day','PUT',{date:d,completed:true});
    assert.equal((await api('energy?date='+d+'&days=1')).items[0].status,status);
  }
  await reload('.nut-page');await wait(()=>exists('.nut-plot [data-status=above]'),'趋势未显示高于范围的日柱');
  const colors=await js(`['below','within','above'].map(s=>getComputedStyle(document.querySelector('.nut-plot [data-status="'+s+'"]')).backgroundColor)`);
  assert.equal(new Set(colors).size,3,'三类能量状态需要三种不同颜色');
  await language('手机饮食日历');await shot('nutrition-mobile');await view(1440,900);await language('桌面饮食日历');await shot('nutrition');
  await click('[data-n-span="14"]');assert.equal(await js('document.querySelectorAll("[data-n-point]").length'),14);
  await click('[data-n-point="'+ageDate(1)+'"]');await wait(()=>exists('[data-n-status=above]'),'高于目标的日明细未显示');
  assert.ok(await visibleText('超出目标上限'),'可阅读的超限差额');
  // Hold the real day response. Loading must not claim that the day's log is incomplete.
  await js(`(()=>{
    const fetchDay=window.fetch;
    window.fetch=async(input,...args)=>{
      const url=new URL(input,location.href);
      if(url.pathname==='/api/energy'&&url.searchParams.has('trend')){
        window.fetch=fetchDay;
        const response=await fetchDay(input,...args);
        await new Promise(resolve=>window.releaseDay=resolve);
        return response;
      }
      return fetchDay(input,...args);
    };
  })()`);
  await click('[data-n-confirm=false]');
  await wait(()=>js("typeof window.releaseDay==='function'"),'尚未重新读取更正后的当天汇总');
  assert.equal(await js("document.querySelector('[data-n-status]')?.dataset.nStatus"),'loading');
  assert.equal(await exists('[data-n-confirm]'),false);
  assert.ok(await visibleText('正在读取汇总'));
  await js('window.releaseDay()');
  await wait(()=>exists('[data-n-status=partial]'),'撤销后应为未记完');
  assert.ok(await visibleText('超出目标上限'),'已超过上限的未完成日仍有差额');
  await click('[data-n-confirm=true]');await wait(()=>exists('[data-n-status=above]'),'重新确认后应按实际目标分类');
  await click('.nut-details [data-fx=meal]');assert.equal(await js('document.querySelector("dialog input[name=date]").value'),ageDate(1),'从历史日添加餐食默认选择该日');await close();
  await click('[data-n-shift="-1"]');await click('[data-n-today]');await wait(()=>js('document.querySelector("[data-n-day][aria-pressed=true]").dataset.nDay==='+JSON.stringify(date)),'回到今天');
  await api('profile','PUT',{profileRevision:(await api('state')).profileRevision,energyTarget:beforeTarget===2300?2400:2300});
  assert.equal((await api('energy?date='+ageDate(1)+'&days=1')).items[0].target,history.items[0].target,'新目标不追溯改写昨日历史');
  await view(320,720);await language('窄屏饮食日历');
  console.log('通过 双模式、首页快捷入口、七项目标排序、扩充动作库、练后复盘、服务设置、饮食日历、三色与未记完状态、历史目标');
});
