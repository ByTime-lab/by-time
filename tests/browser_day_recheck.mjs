// Two windows and one disposable, loopback-only demo database. The dropped
// responses below are test transport faults after the server's actual commit.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async({js,send,view,wait,fill,language,shot,url})=>{
  const pick='[data-daily-item=training] [data-task-do=select]',box='[data-day-adjust]';
  const control=k=>box+' [name="'+k+'"]',button=k=>'[data-da-'+k+']';
  const visible=q=>js('!!document.querySelector('+JSON.stringify(q)+')?.getClientRects().length');
  const prop=(q,k)=>js('document.querySelector('+JSON.stringify(q)+')?.'+k);
  const shown=q=>wait(()=>visible(q),'未显示 '+q,5000);
  const ready=()=>wait(()=>js("!document.querySelector('[data-day-adjust][aria-busy]')"),'尚未返回',6000);
  async function press(q){
    const point=await wait(()=>js(`(()=>{
      const b=Array.from(document.querySelectorAll(${JSON.stringify(q)}))
        .find(b=>b.getClientRects().length&&!b.disabled&&!b.closest('[inert]'));
      if(!b)return null;
      b.scrollIntoView({block:'center',behavior:'instant'});
      const r=b.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;
      return b.contains(document.elementFromPoint(x,y))?{x,y}:null;
    })()`),'按钮不可操作 '+q,4000);
    for(const type of ['mousePressed','mouseReleased'])
      await send('Input.dispatchMouseEvent',{type,...point,button:'left',clickCount:1});
    await ready();
  }
  const parse=async text=>{
    if(!await prop(button('note'),'open'))await press(button('note')+' summary');
    assert.equal(await prop(button('note'),'open'),true);
    await fill(button('text'),text);
    await press(button('parse'));
  };
  const launch=async()=>{
    await press(pick);
    await press('[data-task-do=shorten]');
    await shown(control('minutes'));
  };
  const state=()=>js(`fetch('/api/state?mode=demo').then(r=>r.json()).then(s=>({
    schedule:s.schedule,rows:s.workouts.filter(x=>x.date===s.today),done:s.agenda.completed,
    sleep:s.metrics.filter(x=>x.date===s.today).map(x=>x.sleep??null)
  }))`);
  await view(1360,960);
  await send('Page.navigate',{url});
  await shown(pick);
  assert.equal(await visible('[data-disposable]'),true);
  await js(`(()=>{
    const original=window.fetch.bind(window);
    window.requests=[];
    window.fetch=async(url,init)=>{
      const match=/day-agent\\/(apply|undo)/.exec(String(url));
      const response=await original(url,init);
      if(match){
        requests.push({kind:match[1],status:response.status,body:JSON.parse(init.body)});
        if(window.drop===match[1]&&response.ok){
          window.drop=null;
          throw new Error('临时测试丢回执');
        }
      }
      return response;
    };
  })()`);
  const sentence='昨晚睡了5个半小时，会议到19:15，19:30开始练35分钟，保留卧推，通勤5分钟';
  const before=await state();
  await launch();
  await parse(sentence);
  assert.equal(await prop(control('sleep'),'value'),'5.5');
  assert.equal(await prop(control('meetingEnd'),'value'),'19:15');
  {
    // A new statement supersedes a previous one. A single follow-up on the
    // missing end time must keep the rest of the initial statement.
    await parse('改到19:45，练40分钟');
    assert.equal(await prop(control('sleep'),'value'),'','重填后沿用旧睡眠');
    assert.equal(await prop(control('meeting'),'checked'),false,'重填后沿用旧会议');
    assert.equal(await prop(control('meetingEnd'),'value'),'');
    assert.equal(await prop(control('commute'),'value'),'');
    await parse('昨晚睡了六小时，晚上要开会，19:30开始练35分钟');
    assert.match(await prop(button('question'),'textContent'),/会议几点结束/);
    await parse('会议到晚上七点一刻结束');
    assert.equal(await prop(control('sleep'),'value'),'6');
    assert.equal(await prop(control('minutes'),'value'),'35');
    assert.equal(await prop(control('meetingEnd'),'value'),'19:15');
    await parse('昨晚可能睡了五到六小时，会议到19:00或20:00，练40分钟');
    assert.equal(await prop(control('sleep'),'value'),'');
    assert.equal(await prop(control('meetingEnd'),'value'),'');
    assert.equal(await prop(control('meeting'),'checked'),true);
    await press(button('preview'));
    assert.equal(await visible(button('apply')),false);
    assert.match(await prop(button('question'),'textContent'),/会议几点结束/);
    await parse('昨晚睡了6小时，睡眠别记，晚上没有会议，19:30开始练35分钟');
    assert.equal(await prop(control('meeting'),'checked'),false);
    assert.equal(await prop(control('sleep'),'value'),'');
    await parse(sentence);
    await press(button('preview'));
    await press(button('back'));
    await parse('今天改为20:00，练25分钟');
    assert.equal(await prop(control('sleep'),'value'),'');
    assert.equal(await prop(control('meeting'),'checked'),false);
    await parse(sentence);
    assert.deepEqual(await state(),before);
  }
  // Simulate contract boundaries without changing any actual profile or
  // machine clock. No request from the old form may reach a changed owner.
  for(const key of ['mode','today','journalVersion']){
    await press(button('preview'));
    await press(button('sleep'));
    await js(`(()=>{
      const fetchLocal=window.fetch;
      window.fetch=async(url,options)=>{
        const response=await fetchLocal(url,options);
        if(new URL(String(url),location.href).pathname!=='/api/state')return response;
        const data=await response.json();
        data[${JSON.stringify(key)}]='changed';
        window.fetch=fetchLocal;
        return Response.json(data);
      };
    })()`);
    await press(button('apply'));
    await shown(button('expired'));
    assert.equal(await visible(button('apply')),false);
    assert.equal(await visible(button('sleep')),false);
    assert.equal(await js('requests.length'),0);
    assert.deepEqual(await state(),before);
    await press('dialog [data-close]');
    await launch();
    await parse(sentence);
  }
  await press(button('preview'));
  await press('[data-da-pick="1"]');
  await press(button('sleep'));
  // Another real application window shifts today's training time.
  await js("!!(window.other=window.open(location.href,'second-day-window'))");
  await wait(()=>js("!!window.other?.document.querySelector('[data-daily-item=training]')"),'第二个窗口没有启动',5000);
  await send('Page.bringToFront');
  assert.equal(await js(`(async()=>{
    const s=await other.fetch('/api/state?mode=demo').then(r=>r.json());
    const tr=s.agenda.items.find(x=>x.key==='training');
    const r=await other.fetch('/api/daily-task?mode=demo&date='+s.today,{method:'PUT',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({task:'training',clock:'18:45',revision:tr.revision})});
    return r.status;
  })()`),200);
  const moved=await state();
  assert.equal(moved.schedule.clock,'18:45');
  await press(button('apply'));
  assert.deepEqual(await js('requests.map(x=>x.status)'),[409]);
  assert.deepEqual(await state(),moved);
  assert.match(await prop(box,'innerText'),/18:00.*18:45/);
  await shown(button('recheck'));
  assert.equal(await visible('[data-da-pick][aria-pressed=true]'),false);
  assert.equal(await visible(button('apply')),false);
  await view(320,820);
  await language('改期已失效');
  await shot('day-recheck-changed-320');
  await press('[data-da-pick="1"]');
  assert.equal(await prop(button('sleep'),'checked'),false);
  await press(button('sleep'));
  await js("window.drop='apply'");
  await press(button('apply'));
  await shown(button('retry'));
  const changed=await state();
  assert.equal(changed.schedule.clock,'19:30');
  assert.deepEqual(changed.sleep,[5.5]);
  assert.equal(await visible(button('apply')),false);
  await press(button('retry'));
  await shown(button('undo'));
  assert.deepEqual(await state(),changed);
  const sent=await js("requests.map(x=>[x.status,x.body.requestId,x.body.recordSleep])");
  assert.deepEqual(sent.map(s=>s[0]),[409,200,200]);
  assert.notEqual(sent[0][1],sent[1][1]);
  assert.deepEqual(sent[1],sent[2]);
  assert.equal(await js("JSON.stringify(requests[1].body)===JSON.stringify(requests[2].body)"),true);
  await js("window.drop='undo'");
  await press(button('undo'));
  await press(button('retry'));
  await shown(button('restored'));
  assert.deepEqual((await state()).rows,moved.rows);
  assert.deepEqual((await state()).sleep,moved.sleep);
  assert.equal((await state()).schedule.clock,'18:45');
  await press('dialog [data-close]');
  await view(1360,960);
  await launch();
  await parse(sentence);
  await press(button('preview'));
  await press(button('sleep'));
  // In the second window, start the real training card and record its first
  // set. The first window must not reuse the original 35-minute allowance.
  await js("window.previousPage=other.document;other.location.reload()");
  await wait(()=>js("other.document!==previousPage&&other.document.readyState==='complete'&&!!other.document.querySelector('[data-daily-item=training]')"),'第二端重载失败');
  await js("other.document.querySelector('[data-daily-item=training] [data-task-do=select]').click()");
  await js("other.document.querySelector('[data-current-task=training] [data-task-do=execute]').click()");
  await wait(()=>js("!!other.document.querySelector('[data-focus-complete]')"),'第二端训练弹窗未打开');
  await js("other.document.querySelector('[data-focus-complete]').click()");
  await wait(async()=>(await state()).done===1,'第二端尚未记入第一组');
  const trained=await state();
  await press(button('apply'));
  assert.equal(await js("requests.at(-1).status"),409);
  assert.deepEqual(await state(),trained);
  await shown(button('recheck'));
  assert.match(await prop(button('recheck'),'textContent'),/已完成.*1 组/);
  assert.doesNotMatch(await prop(button('recheck'),'textContent'),/55 公斤.*3 组.*55 公斤.*1 组/);
  assert.equal(await visible(button('apply')),false);
  assert.equal(await visible(control('clock')),false);
  assert.equal(await prop(control('minutes'),'value'),'');
  assert.equal(await prop(control('sleep'),'value'),'');
  await view(390,850);
  await language('训练进度变化');
  await shot('day-recheck-started-390');
  await fill(control('minutes'),'30');
  await press(button('preview'));
  await press('[data-da-pick="0"]');
  assert.equal(await visible(button('sleep')),false);
  await press(button('apply'));
  await shown(button('undo'));
  assert.equal((await state()).done,1);
  assert.deepEqual((await state()).sleep,[]);
  await press(button('undo'));
  await shown(button('restored'));
  assert.deepEqual((await state()).rows,trained.rows);
  await press('dialog [data-close]');
  // Another window records sleep after the estimate. The first request
  // conflicts; retrying a new proposal must never replace or undo this sleep.
  await launch();
  await fill(control('minutes'),'30');
  await fill(control('sleep'),'5.5');
  await press(button('preview'));
  await press(button('sleep'));
  assert.equal(await js(`(async()=>{
    const s=await other.fetch('/api/state?mode=demo').then(r=>r.json());
    const r=await other.fetch('/api/metrics?mode=demo',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({date:s.today,sleep:7})});
    return r.status;
  })()`),200);
  await press(button('apply'));
  await shown(button('recheck'));
  assert.equal(await js('requests.at(-1).status'),409);
  assert.match(await prop(button('recheck'),'textContent'),/睡眠.*7 小时/);
  await press('[data-da-pick="0"]');
  assert.equal(await visible(button('sleep')),false);
  await press(button('apply'));
  await shown(button('undo'));
  assert.deepEqual(await js("[requests.at(-1).body.recordSleep,'sleep' in requests.at(-1).body.constraints]"),[false,false]);
  await press(button('undo'));
  await shown(button('restored'));
  assert.deepEqual((await state()).sleep,[7]);
  await press('dialog [data-close]');
  // A delayed replay can no longer prove its original receipt after the
  // other window advances. Do not issue a new request or reuse the undo.
  await launch();
  await fill(control('minutes'),'30');
  await press(button('preview'));
  await js("window.drop='apply'");
  await press(button('apply'));
  await shown(button('retry'));
  assert.equal(await js(`(async()=>{
    const s=await other.fetch('/api/state?mode=demo').then(r=>r.json());
    const r=await other.fetch('/api/workout-step?mode=demo',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({id:s.agenda.exercise,date:s.today,
        action:'complete',revision:s.workoutRevision,requestId:'second-window-next-set'})});
    return r.status;
  })()`),200);
  const advanced=await state();
  assert.equal(advanced.done,2);
  await press(button('retry'));
  await shown(button('recheck'));
  assert.deepEqual(await js('requests.slice(-2).map(x=>x.status)'),[200,409]);
  assert.equal(await js('JSON.stringify(requests.at(-1).body)===JSON.stringify(requests.at(-2).body)'),true);
  assert.equal(await visible(button('undo')),false);
  assert.equal(await visible(button('apply')),false);
  assert.equal(await prop(control('minutes'),'value'),'');
  assert.deepEqual(await state(),advanced);
  await js("other.close()");
  console.log('本机双窗口改期、完成组和睡眠冲突、丢回执、重新选择及撤销通过。');
},{agentDemo:true});
