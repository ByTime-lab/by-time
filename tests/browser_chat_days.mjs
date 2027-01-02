// Synthetic WebView bridge with controlled acknowledgements and a real
// two-way Cycle against the browser's disposable SQLite diary.
import assert from 'node:assert/strict';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {runBrowser} from './browser.mjs';

await runBrowser(async({js,send,view,click,wait,fill,shot,url,sleep,fixture})=>{
  const peer=phase=>promisify(execFile)(process.env.BYTIME_PYTHON||'python',
    ['-B','-X','utf8','tests/chat_days_fixture.py',fixture,phase],{windowsHide:true});
  const input='[data-tc-input]',submit='[data-tc=send]',log='.tc-log';
  const el=q=>`document.querySelector(${JSON.stringify(q)})`;
  const read=q=>js(`${el(q)}?.textContent||''`);
  const contains=(q,t)=>wait(async()=>(await read(q)).includes(t),'没有显示 '+t);
  const ready=()=>wait(()=>js(`!!${el(submit)}&&!${el(submit)}.disabled&&!${el(input)}.readOnly`),'对话仍被锁定');
  const turn=async(text)=>{
    await ready();await fill(input,text);await click(submit);
  };
  const started=n=>wait(()=>js(`window.round===${n}`),'没有启动新一轮核对 '+n);
  const release=()=>js('window.checked=window.round');
  const summary=()=>js(`fetch('/api/training-chat?mode=personal&date='+${el('[data-tc-date]')}.value,
    {headers:{'X-ByTime':'training-chat'}}).then(r=>r.json())`);
  const fit=()=>js(`[...document.querySelectorAll('.tc-dialog,.tc-log,.tc-compose,.tc-context,.tc-plan')].every(e=>
    !e.getClientRects().length||e.scrollWidth<=e.clientWidth+1)`);
  await peer('start');
  await view(1410,900);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:`
    localStorage.setItem('bytime-mode','personal');
    window.requests=[];window.round=0;window.checked=0;window.editing=false;window.offline=false;
    window.pywebview={api:{auto_diary:async(action,data)=>{
      requests.push([action,data]);
      if(action==='editing')editing=data.open;
      if(action==='training-sync'){
        if(editing||!data.confirm||!document.querySelector('[data-tc-input]').readOnly)
          return {error:'编辑器未锁定'};
        round++;
      }
      if(action==='training-sync'||action==='training-status'){
        return {target:round,checkedPass:checked,verified:true,editing,epoch:4,
          code:offline?'offline':'on',status:offline?'未连接测试日记。':'',again:false,blocked:false};
      }
      return {code:'on',enabled:true,verified:true,generation:checked,checked:new Date().toISOString(),
        scopes:['training'],count:0,conflicts:[],invalid:[],holds:[],legacy:[],checkMeals:[],first:'2020-01-01'};
    }}};
  `});
  await send('Page.navigate',{url});
  await click('[data-action=training-chat]');
  await ready();
  assert.equal((await summary()).total,3);
  await fill(input,'我在chat上已经做完了这些训练，你能同步一下吗');
  await sleep(250);
  assert.equal(await js('window.round'),0);
  await click(submit);
  await started(1);
  await sleep(500);
  assert.equal(await js(`${el(input)}.readOnly`),true);
  assert.equal(await js('window.editing'),false);
  assert.equal(await js(`!!${el('.tc-receipt')}`),false);
  await peer('pull');await release();await ready();
  assert.equal((await summary()).completed,5);
  await contains(log,'全日完成 5/5 组');
  await contains(log,'正式组 3 组');
  await contains(log,'本轮已核对');
  assert.equal(await js('window.editing'),true);
  assert.ok(await fit());await shot('chat-diary-refresh');
  const today=(await summary()).today;
  const plus=n=>{const d=new Date(today+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10)};
  const tomorrow=plus(1),later=plus(2);
  // An asynchronous agenda may arrive between pointer-down and pointer-up.
  // Reserve its space so the confirmation button cannot slide out from under the user.
  await js(`(()=>{
    const original=window.fetch;
    window.fetch=async (url,opt)=>{
      if(typeof opt?.body==='string'&&opt.body.includes('"outline-agenda"')){
        await new Promise(resolve=>window.releaseAgenda=resolve);
        window.fetch=original;
      }
      return original(url,opt);
    };
  })()`);
  await click('[data-tc=outline]');
  await wait(()=>js("!!window.releaseAgenda"),'缺少本机周安排请求');
  await fill('[data-outline-text]',tomorrow+' 恢复日 25分钟\n'+later+' 休息日');
  const position=()=>js(`${el('[data-tc=outline-review]')}.getBoundingClientRect().top`);
  const before=await position();
  await js('window.releaseAgenda()');
  await contains('[data-outline-upcoming]','平板卧推');
  assert.ok(Math.abs(await position()-before)<1,'加载训练列表时核对按钮发生了位移');
  await click('[data-tc=outline-review]');
  await contains('[data-tc=outline-review]','确认保存 2 天');
  assert.equal((await summary()).outline.length,0);
  assert.ok(await js(`${el('[data-tc=outline-review]')}.getBoundingClientRect().bottom<innerHeight`));
  await view(390,800);
  assert.ok(await js(`${el('.tc-outline-dialog')}.scrollWidth<=${el('.tc-outline-dialog')}.clientWidth+1`));
  await view(1410,900);
  await shot('chat-week-import');
  await click('[data-tc=outline-review]');
  await wait(()=>js("!document.querySelector('[data-outline-text]')"),'周安排未保存');
  await ready();
  assert.equal((await summary()).outline.length,2);
  assert.equal(await js('window.round'),1);
  const [_,m,d]=tomorrow.split('-');
  await turn(+m+'.'+(+d)+'号的计划是什么');
  await started(2);await release();await ready();
  const draft=await summary();
  assert.equal(draft.date,tomorrow);
  assert.equal(draft.title,'恢复日');
  assert.equal(draft.total,3);
  assert.equal(draft.draft,true);
  await contains(log,'步行');
  await contains(log,'15 分钟');
  await contains(log,'采用并同步');
  await shot('chat-recovery-draft');
  await view(390,800);await sleep(200);assert.ok(await fit());
  await shot('chat-recovery-compact');
  await turn('步行改成12分钟');await ready();
  assert.equal((await summary()).rows[0].durationSeconds,720);
  await click('.tc-log [data-tc=apply]');await started(3);
  assert.equal((await summary()).completed,0);
  await peer('push');await release();await ready();
  await contains(log,'本轮已核对');
  assert.equal((await summary()).draft,false);
  assert.match((await summary()).sync,/日记已核对/);
  await view(1366,780);
  await turn('后天的计划是什么');await started(4);await release();await ready();
  assert.equal((await summary()).date,later);
  assert.equal((await summary()).total,3);
  assert.equal((await summary()).draft,false);
  await contains(log,'已保存的训练单');
  await contains(log,'平板卧推');
  await js("window.offline=true");
  await fill(input,'这段输入还没发出');
  await click('.tc-links [data-tc=sync]');await started(5);await ready();
  await contains(log,'未连接测试日记');
  assert.doesNotMatch(await read('.tc-receipt'),/本轮已核对/);
  assert.equal(await js(`${el(input)}.value`),'这段输入还没发出');
  assert.equal((await summary()).completed,0);
  await shot('chat-diary-pending');
  await click('[data-tc=connect]');
  await wait(()=>js("!!document.querySelector('.ad-dialog[open]')"),'同步设置未显示');
  await click('.ad-dialog [data-close]');await ready();
  assert.equal(await js(`${el(input)}.value`),'这段输入还没发出');
  assert.equal(await js('window.round'),5);
  await js("window.offline=false");
  await click('[data-tc=outline]');
  await contains('[data-outline-upcoming]','平板卧推');
  await click('[data-tc=sync-week]');
  await started(6);await release();await ready();
  await contains(log,'从所选日期起四周');
  await contains(log,'平板卧推（已保存）');
  assert.equal(await js(`${el(input)}.value`),'这段输入还没发出');
  await fill(input,'');
  await click('[data-tc=outline]');
  await click('[data-planned]');
  await ready();
  assert.equal((await summary()).date,later);
  assert.equal(await js('window.round'),6);
  await turn('只看昨天的计划是什么');
  await ready();
  assert.equal((await summary()).date,plus(-1));
  assert.equal(await js('window.round'),6);
  console.log('通过 对话核对、迟到回执、跨日周安排、恢复计划、采用并回读、断线重试和窄屏。');
});
