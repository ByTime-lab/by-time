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
  await click('[data-agenda-op^=remove-]');await text('已移除时段');assert.equal((await get()).busy.length,1);
  await tab('reminders');await language('提醒');await click('[name=notifyMeal]');
  await click('[data-agenda-alerts] button');await text('已保存');await see('[data-event]');
  await op('cancel');await text('已取消');await op('restore');await wait(()=>js(`!document.querySelector('[data-agenda-op=restore]')`),'恢复已取消的提醒');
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
});
