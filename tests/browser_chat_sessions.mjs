import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

// Separate, unconfigured profile. No model or sync service is contacted.
await runBrowser(async ({js,send,view,wait,click,fill,shot,url})=>{
  await view(1380,920);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal');window.confirm=()=>true"});
  await send('Page.navigate',{url});
  const api=(route,method='GET',body)=>js(`(async()=>{
    const r=await fetch(${JSON.stringify('/api/'+route+(route.includes('?')?'&':'?')+'mode=personal')},{
      method:'${method}',headers:{'Content-Type':'application/json','X-ByTime':'training-chat'},
      body:${body?JSON.stringify(JSON.stringify(body)):'undefined'}});
    const out=await r.json();if(!r.ok)throw Error(out.error);return out;
  })()`);
  const q=sel=>`document.querySelector(${JSON.stringify(sel)})`;
  const visible=sel=>js(`!!${q(sel)}?.getClientRects().length`);
  const text=sel=>js(`${q(sel)}?.textContent||''`);
  const value=sel=>js(`${q(sel)}.value`);
  const ready=sel=>wait(()=>visible(sel),'未找到 '+sel);
  const input='[data-tc-input]', home='[data-action=training-chat]', close='.tc-dialog [data-close]';
  const read=()=>api('training-chat');
  await ready(home);
  const {today}=await api('state');
  const previous=await js(`(()=>{let d=new Date('${today}T12:00:00Z');d.setUTCDate(d.getUTCDate()-1);return d.toISOString().slice(0,10)})()`);
  for(const [exerciseId,weight] of [[5,92.5],[6,48],[44,40]]){
    await api('workouts','POST',{date:previous,exerciseId,sets:4,reps:6,weight,effort:7.5,done:true});
  }
  const open=async ()=>{await click(home);await ready('[data-tc-date]')};
  const turn=async (message)=>{
    const n=await js(`document.querySelectorAll('.tc-answer').length`);
    await fill(input,message);
    await click('[data-tc=send]');
    await wait(()=>js(`document.querySelectorAll('.tc-answer').length>${n}&&!!document.querySelector('[data-tc=send]:enabled')`),'对话失败 '+message);
    return read();
  };
  await open();
  assert.equal(await visible('[data-tc-engine]'),false);
  assert.equal((await read()).total,0);
  let a=await turn('今天有 70 分钟，练硬拉和背，参考上次，不想做划船');
  assert.match(a.reply,/92.5kg.+RPE 7.5/);
  assert.equal(a.minutes,70);
  let b=await turn('只有 45 分钟了，主项不动');
  assert.equal(b.minutes,45);
  assert.ok(b.total<a.total);
  assert.deepEqual(b.rows.filter(r=>r.exerciseId===5),a.rows.filter(r=>r.exerciseId===5));
  let c=await turn('用大剪刀下拉');
  assert.match(c.text,/悍马机大剪刀下拉/);
  for(const t of [a,b,c]){
    assert.equal(t.savedText,'');
    assert.doesNotMatch(t.text,/划船/);
  }
  await shot('training-chat-generation');
  await fill(input,'按第二版');
  await click(close);
  await open();
  assert.equal(await value(input),'按第二版');
  const adopted=await turn('按第二版');
  assert.equal(adopted.text,b.text);
  assert.equal(adopted.edition,2);
  assert.equal(adopted.completed,0);
  assert.equal(adopted.status,'已采用');
  const current=(await api('state')).workouts.filter(w=>w.date===today);
  assert.equal(current.reduce((n,w)=>n+w.sets,0),adopted.total);
  const row=adopted.rows.findIndex(r=>r.exerciseId===5&&r.phase==='work');
  await click(`[data-tc-row="${row}"]`);
  const form='dialog[open] .fx-form';
  await fill(form+' [name=index]','2');
  await fill(form+' [name=weight]','95');
  await click(form+' [type=submit]');
  await ready('.tc-tools [data-tc=apply]');
  assert.equal(await js(`document.querySelectorAll('.tc-changed').length`),1);
  assert.match((await turn('再加2.5')).text,/97.5kg/);
  await click('.tc-tools [data-tc=undo]');
  await wait(async()=>/95kg/.test((await read()).text),'没回到手改的草稿');
  await click('.tc-tools [data-tc=apply]');
  await ready('[data-tc=start]');
  const applied=await read();
  assert.match(applied.savedText,/95kg/);
  await click('[data-tc=preferences]');
  await click('[data-tc=clear]');
  await wait(async()=>!(await read()).messages.length,'对话没有清除');
  assert.equal((await read()).savedText,applied.savedText);
  await click(close);
  await click('[data-action=next-training]');
  await ready('[data-nt-chat]');
  await click('[data-nt-chat]');
  await ready('[data-tc-row]');
  assert.match(await text('.tc-plan'),/95kg/);
  await click('[data-tc=start]');
  await ready('[data-focus-complete]');
  assert.match(await text('.focus-exercise'),/硬拉/);
  assert.equal(Number(await value('.focus-dialog input[name=weight]')),applied.rows[0].weight);
  await click('.focus-dialog [data-close]');
  // A second, different session must be explicitly selected and executed.
  const parsed=await api('workout-import/preview','POST',{kind:'plan',text:'卧推技术（组×次）\n停顿卧推 72kg 2×5（RPE 6–7，休息150秒，胸口停1–2秒）'});
  assert.equal(parsed.rows.length,1);
  await api('workout-import/apply','POST',{date:today,kind:'plan',title:parsed.title||'卧推技术',rows:parsed.rows,
    individualSets:true,confirm:true,requestId:crypto.randomUUID()});
  await open();
  const both=await read();
  assert.equal(both.sessions.length,2);
  assert.equal(both.session,null);
  assert.equal(await visible('[data-tc=start]'),false);
  const second=both.sessions.find(s=>s.label.includes('卧推'));
  await fill('[data-tc-session]',second.key);
  await ready('.tc-row[data-tc-row]');
  assert.match(await text('.tc-plan'),/停顿卧推/);
  await turn('第二组改到74');
  assert.match(await text('.tc-plan'),/74kg/);
  await click('[data-tc=start]');
  await ready('[data-focus-complete]');
  assert.match(await text('.focus-exercise'),/停顿卧推/);
  assert.match(await text('[data-focus-target]'),/胸口停/);
  assert.equal(Number(await value('.focus-dialog input[name=weight]')),72);
  await click('[data-focus-complete]');
  await ready('.focus-rest');
  assert.equal(Number(await value('.focus-dialog input[name=weight]')),74);
  await click('[data-focus-do=chat]');
  await ready('[data-tc-session]');
  assert.equal(await value('[data-tc-session]'),second.key);
  assert.equal((await read()).completed,1);
  await shot('training-chat-sessions');
  console.log('无计划生成、限时、排除动作、跨关窗接续、选版、手改、连续撤销、日历、下一练、专注与多场隔离通过');
});
