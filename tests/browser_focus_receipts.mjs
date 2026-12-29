// Exercise the real SQLite step boundary. Only the loopback transport drops data.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async({js,send,view,wait,click,fill,shot,language,url})=>{
  await view(390,844);
  await send('Page.navigate',{url});
  const visible=q=>js(`!!document.querySelector(${JSON.stringify(q)})?.getClientRects().length`);
  const see=q=>wait(()=>visible(q),'缺少 '+q,6000);
  const action=k=>'[data-focus-do="'+k+'"]';
  const pick='[data-daily-item="training"] [data-task-do=select]';
  const start='[data-current-task="training"] [data-task-do=execute]';
  const done='[data-focus-complete]',skip=action('skip'),retry=action('retry-save'),probe=action('check-save');
  const count=()=>js("original('/api/state?mode=demo').then(r=>r.json()).then(s=>s.agenda.completed)");
  const calls=()=>js("events.map(e=>e.kind)");
  const drop=kind=>js(`window.fault=${JSON.stringify(kind)};true`);
  const next=async n=>{
    await see(skip);
    await wait(async()=>await count()===n,'进度不符');
    await click(skip);await wait(()=>visible(done+':enabled'),'休息未结束');
  };
  await see(pick);await click(pick);await see(start);await click(start);await see(done);
  await js(`(()=>{
    window.original=window.fetch.bind(window);
    window.events=[];
    window.fetch=async(url,init)=>{
      const kind=new URL(url,location.href).pathname;
      if(kind==='/api/state'&&window.fault==='refresh'){
        window.fault=null;throw Error('模拟刷新中断');
      }
      if(!kind.startsWith('/api/workout-step'))return original(url,init);
      const check=kind.endsWith('/receipt');
      events.push({kind:check?'查':'记',text:init.body});
      if(check&&window.fault==='check'){window.fault=null;throw Error('核对失败')}
      if(!check&&window.fault==='before'){window.fault=null;throw Error('请求未送达')}
      const reply=await original(url,init);
      if(check||!reply.ok)return reply;
      switch(window.fault){
        case 'after':window.fault=null;throw Error('提交后连接中断');
        case 'lost':window.fault='check';throw Error('提交后连接中断');
        case 'edit':{
          window.fault='check';
          const s=await original('/api/state?mode=demo').then(r=>r.json());
          const data={id:s.focus.lastId,date:s.today,action:'correct',weight:92.5,
            setNumber:1,requestId:crypto.randomUUID(),revision:s.workoutRevision,focusVersion:s.focus.version};
          const r=await original('/api/workout-step?mode=demo',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
          if(!r.ok)throw Error('更正失败');
          throw Error('另一端已经更正');
        }
        case 'garbled':window.fault=null;return new Response('{"ok":true,"id":999,"alreadySaved":false}');
        case 'wrong':{
          window.fault=null;
          return Response.json({...await reply.json(),requestId:crypto.randomUUID()});
        }
        case 'refresh-next':window.fault='refresh';return reply;
      }
      return reply;
    };
  })()`);
  await drop('after');await click(done);await next(1);
  assert.deepEqual(await calls(),['记','查']);
  await fill('#focus-weight','52.5');
  await fill('#focus-reps','4');
  await drop('before');await click(done);await see(retry);
  assert.deepEqual(await calls(),['记','查','记','查']);
  assert.equal(await count(),1);
  assert.equal(await visible(done),false);
  assert.match(await js("document.querySelector('dialog').innerText"),/平板卧推.*52.5 公斤.*4 次/);
  await language('核对本组');await shot('agent-step-recover-390');
  await js("window.dispatchEvent(new Event('focus'));true");
  await click(retry);await next(2);
  assert.deepEqual(await calls(),['记','查','记','查','查','记']);
  assert.equal(await js("new Set(events.slice(2).map(e=>e.text)).size"),1);
  assert.match(await js("document.querySelector('[data-focus-last]').innerText"),/52.5 公斤.*4 次/);
  await drop('lost');await click(done);await see(probe);
  assert.equal(await count(),3);
  assert.equal(await visible(retry),false);
  await click(probe);await next(3);
  assert.deepEqual((await calls()).slice(-3),['记','查','查']);
  await drop('garbled');await click(done);await next(4);
  assert.deepEqual((await calls()).slice(-2),['记','查']);
  await drop('wrong');await click(action('miss'));await fill('#focus-success','4');
  await fill('#focus-misses','1');await click('[data-focus-save]');await next(5);
  assert.deepEqual((await calls()).slice(-2),['记','查']);
  assert.match(await js("document.querySelector('[data-focus-last]').innerText"),/4 次.*未完成 1 次/);
  await drop('edit');await click(done);await see(probe);
  await click(probe);await see(action('reload')+':enabled');
  assert.equal(await visible(retry),false);
  assert.match(await js("document.querySelector('dialog').innerText"),/已修改|已变化/);
  await click(action('reload'));await next(6);
  assert.match(await js("document.querySelector('[data-focus-last]').innerText"),/92.5 公斤/);
  await drop('refresh-next');await click(done);await see(action('reload')+':enabled');
  assert.match(await js("document.querySelector('dialog').innerText"),/已收到回执/);
  assert.equal(await visible(retry),false);
  await click(action('reload'));await next(7);
  assert.equal((await calls()).filter(v=>v==='记').length,8);
  // A request that never reached this server must not overwrite the next
  // set entered in a different window while its retry panel was open.
  await view(320,740);
  await drop('before');await click(action('miss'));await fill('#focus-success','0');
  await click('[data-focus-save]');await see(retry);
  assert.match(await js("document.querySelector('dialog').innerText"),/平板卧推.*0 次.*未完成 1 次/);
  await js(`(async()=>{
    const s=await original('/api/state?mode=demo').then(r=>r.json());
    const data={id:s.agenda.exercise,date:s.today,action:'complete',weight:90,reps:4,
      requestId:crypto.randomUUID(),revision:s.workoutRevision,focusVersion:s.focus.version};
    const r=await original('/api/workout-step?mode=demo',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    if(!r.ok)throw Error('另端记录失败');
  })()`);
  await click(retry);await see(action('reload')+':enabled');
  assert.equal((await calls()).filter(v=>v==='记').length,9);
  assert.equal(await count(),8);
  await click(action('reload'));await next(8);
  assert.match(await js("document.querySelector('[data-focus-last]').innerText"),/90 公斤.*4 次/);
  assert.equal(await js("Object.keys(localStorage).some(k=>localStorage.getItem(k).includes(JSON.parse(events[0].text).requestId))"),false);
  console.log('逐组提交中断、只读核对、原请求重试、回执不符、另一端更正和刷新中断通过。');
},{agentDemo:true});
