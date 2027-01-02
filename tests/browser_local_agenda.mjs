import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,url,view,click,wait,fill,submit,language,shot,sleep})=>{
  await view(390,844);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:`try{localStorage.setItem('bytime-mode','personal')}catch{}`});
  await send('Page.navigate',{url});
  const see=selector=>wait(()=>js(`!!document.querySelector(${JSON.stringify(selector)})`),selector);
  const get=(mode='personal')=>js(`fetch('/api/schedule?mode=${mode}').then(r=>r.json())`);
  const text=s=>wait(()=>js(`document.querySelector('dialog[open]')?.innerText.includes(${JSON.stringify(s)})`),s);
  const tab=k=>click(`[data-agenda-tab=${k}]`);
  const op=k=>click(`[data-agenda-op=${k}]`);
  const open=async()=>{await click('header [data-task-do=schedule]');await see('[data-agenda-settings]')};
  async function upload(kind,name,content){
    await js(`(()=>{const f=document.querySelector('[data-agenda-file=${kind}]'), t=new DataTransfer();
      t.items.add(new File([${JSON.stringify(content)}],${JSON.stringify(name)}));f.files=t.files;
      f.dispatchEvent(new Event('change',{bubbles:true}))})()`);
  }
  await see('.training-card');await open();
  const initial=await get(),today=initial.today;
  assert.equal(initial.schedule.enabled,false);
  for(const [w,h] of [[1440,900],[1240,850],[460,640],[390,844],[320,720]]){
    await view(w,h);
    for(const theme of ['dark','light']){
      await js(`document.documentElement.dataset.theme='${theme}'`);await sleep(75);
      await language('日程 '+w+' '+theme);
      assert.deepEqual(await js(`(()=>{const d=document.querySelector('dialog');const bad=[];
        for(const e of d.querySelectorAll('button,input')){e.scrollIntoView({block:'center',behavior:'instant'});
          const r=e.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
          if(!e.contains(hit)||r.left<0||r.right>innerWidth)bad.push(e.name||e.innerText||e.title)}
        d.scrollTop=0;return bad})()`),[],w+' 日程控件不能被遮挡');
      if(w===320&&theme==='light'||w===1440&&theme==='dark')await shot(`agenda-${w}-${theme}`);
    }
  }
  await fill('[name=training]','18:30');await fill('[name=duration]',45);await fill('[name=end]','21:30');
  await click('[data-agenda-settings] button');await text('已保存');assert.equal((await get()).settings.duration,45);
  await tab('calendar');await language('忙闲');await fill('[name=start]','18:00');await fill('[name=end]','19:00');
  await click('[data-agenda-busy] button');await text('已添加忙碌时段');await see('.ag-conflict');
  const day=today.replaceAll('-','');
  const file=`BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nSUMMARY:不保留标题\r\nDTSTART:${day}T084000\r\nDTEND:${day}T093000\r\nEND:VEVENT\r\nEND:VCALENDAR`;
  await upload('schedule','日历.ics',file);await text('新增 1 个时段');assert.equal((await get()).busy.length,1);
  await op('import');await text('已导入日程');assert.equal((await get()).busy.length,2);
  assert.doesNotMatch(JSON.stringify(await get()),/不保留标题/);
  // A concurrent sync replaced the imported span while the calendar stayed open.
  const prior=(await get()).busy.find(r=>r.origin==='file');
  assert.ok(prior?.revision);
  const busyWrite=(op,body)=>js(`(async()=>{
    const r=await fetch('/api/schedule/'+${JSON.stringify(op)}+'?mode=personal&date='+${JSON.stringify(today)},
      {method:'POST',headers:{'Content-Type':'application/json'},body:${JSON.stringify(JSON.stringify(body))}});
    return r.status})()`);
  assert.equal(await busyWrite('remove',{id:prior.id,revision:prior.revision}),200);
  assert.equal(await busyWrite('busy',{start:'08:45',end:'09:35'}),200);
  const replacement=(await get()).busy.find(r=>r.start.includes('T08:45'));
  assert.equal(replacement.id,prior.id);
  assert.notEqual(replacement.revision,prior.revision);
  await op('remove-'+prior.id);await text('忙碌时段已变化');await text('08:45');
  assert.equal((await get()).busy.length,2);
  await click('[data-agenda-op^=remove-]');await text('已移除时段');assert.equal((await get()).busy.length,1);
  await tab('reminders');await language('提醒');await click('[name=notifyMeal]');
  await click('[data-agenda-alerts] button');await text('已保存');await see('[data-event]');
  await op('cancel');await text('已取消');await op('restore');await wait(()=>js(`!document.querySelector('[data-agenda-op=restore]')`),'恢复已取消的提醒');
  await op('mute');await text('今天已静音');assert.equal((await get()).muted,true);
  await op('mute');await text('今天静音');assert.equal((await get()).muted,false);
  await click('[name=notifyRecovery]');await click('[data-agenda-alerts] button');
  await text('已保存');assert.equal((await get()).settings.notifyRecovery,true);
  for(const [w,h] of [[360,760],[390,844],[1280,850],[1440,900]]){
    await view(w,h);await language('近期提醒 '+w);
    const overflow=await js(`[...document.querySelectorAll('[data-agenda-alerts],.ag-event')].some(e=>e.scrollWidth>e.clientWidth+1)`);
    assert.equal(overflow,false,'提醒控件横向溢出 '+w);
    if(w===390||w===1280)await shot('agenda-notifications-'+w);
  }
  await view(390,844);
  await tab('devices');await text('可穿戴设备 · 未连接');await language('健康设备');
  await op('metric');await fill('[name=pulse]',61);await fill('[name=respiratoryRate]',14.5);await submit();
  await wait(()=>js(`document.querySelector('[data-vital=respiratory-rate]').innerText.includes('14.5')`),'呼吸频率回显');
  await open();await tab('devices');
  const at=new Date().toISOString().slice(0,19)+'Z';
  const health=JSON.stringify({source:'运动手表',records:[{at,values:{sleep:[420,'min'],pulse:[70,'bpm'],steps:[3621,'count']}}]});
  await upload('devices','手表.json',health);await text('待核对 3 项');
  assert.equal((await get()).readings.sleep,null);assert.equal(await js(`document.querySelector('[data-overwrite]').checked`),false);
  await op('import');await text('已导入 2 项，保留原值 1 项');
  const info=await get();assert.equal(info.readings.pulse,61);assert.equal(info.readings.sleep,7);
  assert.equal(info.device.history.length,2);assert.equal(info.device.connected,false);
  await upload('devices','手表.json',health);await text('重复或较早 2 项');
  await click('[data-overwrite]');await op('import');await text('已导入 1 项');
  await upload('devices','手表.json',health);await text('待核对 0 项');
  assert.equal(await js(`!!document.querySelector('[data-agenda-op=import]')`),false);
  assert.equal((await get('demo')).device.history.length,0);assert.equal((await get('demo')).schedule.enabled,false);
  await send('Page.reload');await see('.training-card');await open();await tab('devices');await text('运动手表');await language('导入后');
  await view(390,844);await shot('agenda-devices-390');
  await click('dialog [data-close]');await click('.coach-loop [data-action=next-training]');
  await see('[data-next-training-ready]');
  assert.equal(await js(`document.querySelector('[data-next-training-form] [name=minutes]').value`),'45');
  await click('dialog [data-close]');

  // Real foreground UI + temporary loopback SQLite. No OS notification APIs.
  const change=async(path,body)=>js(`(async()=>{
    const r=await fetch('/api/'+${JSON.stringify(path)}+'?mode=personal',{method:'PUT',
      headers:{'Content-Type':'application/json'},body:${JSON.stringify(JSON.stringify(body))}});
    return r.status})()`);
  const stamp=await js(`new Date().toTimeString().slice(0,5)`);
  const other=stamp<'12:00'?'17:00':'06:00';
  assert.equal(await change('schedule',{revision:(await get()).revision,breakfast:stamp,lunch:other,dinner:other,notifyMeal:true,
    notifyRecovery:false,notifyTraining:false,notifyBed:false,quietFrom:'00:00',quietTo:'00:00'}),200);
  await send('Page.reload');await see('.training-card');
  const poll=()=>js(`document.dispatchEvent(new Event('visibilitychange'))`);
  await poll();await see('.ag-banner');
  assert.match(await js(`document.querySelector('.ag-banner').innerText`),/早餐还没记录/);
  const event=async task=>(await get()).events.find(e=>e.task===task&&e.date===today);
  await wait(async()=>(await event('breakfast'))?.status==='accepted','前台未确认渠道受理');
  const first=await event('breakfast');
  assert.equal(first.channel,'web');assert.equal(first.attempts,1);
  await see('.ag-banner [data-agenda-op=reschedule]');
  await language('前台提醒');await shot('agenda-banner-390');
  await js(`document.querySelector('.ag-banner [data-agenda-op=view]').focus()`);
  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',text:'\r',windowsVirtualKeyCode:13});
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
  await text('页面已显示');
  await see('dialog [data-agenda-op=reschedule]');
  await text(today);await see('[data-agenda-op=skip]');
  await language('提醒详情');await shot('agenda-detail-390');
  await op('later');await wait(async()=>(await event('breakfast'))?.status==='later','延后提醒未保存');
  const delayed=await event('breakfast');
  assert.equal(delayed.taskRevision,first.taskRevision,'延后提醒不应改变用餐时间');
  assert.ok(Date.parse(delayed.at)-Date.parse(first.at)>=600000);
  await poll();assert.equal(await js('!!document.querySelector(".ag-banner")'),false);
  await click('[data-daily-item=breakfast] .task-time');await fill('[name=clock]',other);await submit();
  const revised=await event('breakfast');
  assert.ok(!revised||revised.at===today+'T'+other,'修改早餐时间后旧提醒应失效');
  assert.equal(await change('schedule',{revision:(await get()).revision,lunch:stamp}),200);
  await poll();await see('.ag-banner');await wait(async()=>(await event('lunch'))?.status==='accepted','午餐消息没有受理');
  await op('dismiss');await wait(async()=>(await event('lunch'))?.status==='dismissed','关闭消息未生效');
  const state=()=>js(`fetch('/api/state?mode=personal').then(r=>r.json())`);
  assert.equal((await state()).agenda.items.find(x=>x.key==='lunch').status,'planned','关闭消息不能完成日程');
  assert.equal(await change('schedule',{revision:(await get()).revision,dinner:stamp}),200);
  await poll();await see('.ag-banner');
  await wait(async()=>(await event('dinner'))?.status==='accepted','晚餐消息没有受理');
  await op('view');await see('[data-agenda-op=skip]');await op('skip');
  await wait(async()=>(await state()).agenda.items.find(x=>x.key==='dinner').status==='skipped','未跳过对应餐次');
  assert.equal((await state()).meals.length,0,'提醒操作不得制造饮食记录');
  assert.equal(await event('dinner'),undefined,'已跳过的餐次不应继续提醒');
  // Changing the clock is different from snoozing a notification. This also
  // exercises an old banner action after a separate editor changed the slot.
  assert.equal(await change('schedule',{revision:(await get()).revision,lunch:other}),200);
  assert.equal(await change('schedule',{revision:(await get()).revision,lunch:stamp}),200);
  await poll();await see('.ag-banner [data-agenda-op=reschedule]');
  await wait(async()=>(await event('lunch'))?.status==='accepted','改时间前未收到回执');
  await op('reschedule');
  await see('.daily-edit [name=clock]');
  assert.equal(await js('document.querySelector(".daily-edit [name=clock]").value'),stamp);
  await fill('.daily-edit [name=clock]',other);
  await submit();
  await wait(async()=>(await state()).agenda.items.find(x=>x.key==='lunch').time===other,'改时间未生效');
  await click('[data-daily-item=lunch] .task-time');
  await click('[data-task-do=reset]');
  await wait(async()=>!(await state()).agenda.items.find(x=>x.key==='lunch').customTime,'未恢复原时段');
  await poll();await see('.ag-banner');
  await wait(async()=>(await event('lunch'))?.status==='accepted','页面提醒未收到回执');
  assert.equal(await change('schedule',{revision:(await get()).revision,lunch:other}),200);
  await op('reschedule');
  await wait(()=>js('!document.querySelector(".ag-banner")'),'旧提醒未移除');
  assert.equal(await js('!!document.querySelector(".daily-edit")'),false);
  assert.equal((await state()).agenda.items.find(x=>x.key==='lunch').time,other);
  assert.equal(await change('schedule',{revision:(await get()).revision,lunch:stamp}),200);
  await poll();await see('.ag-banner');
  await wait(async()=>(await event('lunch'))?.status==='accepted','未取到最新午餐提醒');
  await op('dismiss');
  await wait(async()=>(await event('lunch'))?.status==='dismissed','关闭午餐提醒失败');
  await open();await tab('reminders');await click('[data-alert-history] summary');
  assert.match(await js(`document.querySelector('[data-alert-history]').innerText`),/已关闭/);
  await click('dialog [data-close]');
  // Simulate only the tray click bridge. No system notifications or native UI.
  await js(`window.pywebview={api:{reminder_profile:async()=>true}};true`);
  const review=mode=>js(`window.dispatchEvent(new CustomEvent('bytime-reminder',{detail:{mode:'${mode}',review:true}}))`);
  await review('demo');
  assert.equal(await js(`!!document.querySelector('dialog[open]')`),false);
  await review('personal');await see('[data-delivery-row]');
  await see('[data-delivery-row] [data-ag-receipt]');
  await text('页面显示');
  assert.equal(await js(`Array.from(document.querySelectorAll('[data-ag-receipt]')).every(n=>
    n.innerText.includes('安排')&&n.innerText.includes('提醒')&&n.scrollWidth<=n.clientWidth+1)`),true);
  await text('近期提醒');await language('托盘多条提醒');await shot('agenda-tray-history-390');
  assert.ok(await js(`document.querySelectorAll('[data-delivery-row]').length>=2`));
  await review('personal');
  await click('[data-delivery-row]');await text('日程详情');await text(today);
  assert.equal(await js(`!!document.querySelector('[data-agenda-op=run]')`),false);
  await click('dialog [data-close]');
  await sleep(100);
  assert.equal(await js(`!!document.querySelector('dialog[open]')`),false);
  // Intercept only the loopback receipt: the actual claim and validation
  // use the disposable profile. There is no native notification channel.
  await js(`delete window.pywebview;
    window.baseAgendaFetch=window.fetch;window.receiptLost=false;
    window.fetch=async(url,...opts)=>{
      if(new URL(url,location.href).pathname==='/api/reminders/receipt'){
        window.receiptLost=true;
        return Response.json({error:'原提醒已失效'},{status:409});
      }
      return window.baseAgendaFetch(url,...opts)
    };true`);
  // Breakfast has a per-day clock override above. Reschedule the uncompleted
  // lunch twice to replace the acknowledged dismissal with a fresh occurrence.
  assert.equal(await change('schedule',{revision:(await get()).revision,lunch:other}),200);
  assert.equal(await change('schedule',{revision:(await get()).revision,lunch:stamp}),200);
  assert.equal((await event('lunch'))?.status,'scheduled');
  await poll();
  await wait(()=>js("window.receiptLost"),'未触发回执冲突');
  await wait(()=>js("!document.querySelector('.ag-banner')"),'回执失败后已失效的横幅仍然可以操作');
  await js("window.fetch=window.baseAgendaFetch;true");
  assert.notEqual((await event('lunch'))?.status,'accepted');
  await poll();
  assert.equal(await js('!!document.querySelector(".ag-banner")'),false);
  console.log('通过前台领取、键盘操作、回执、延后改期、关闭与跳过');
});
