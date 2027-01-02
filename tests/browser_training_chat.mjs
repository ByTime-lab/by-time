import assert from 'node:assert/strict';
import {readFile, mkdir} from 'node:fs/promises';
import {resolve} from 'node:path';
import {runBrowser} from './browser.mjs';

const sample=JSON.parse(await readFile(new URL('./training_chat_sample.json',import.meta.url),'utf8'));
await runBrowser(async ({js,send,view,wait,click,fill,shot,url,sleep})=>{
  await view(1440,950);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal');window.confirm=()=>true"});
  await send('Page.navigate',{url});
  const api=(path,data)=>js(`(async()=>{
    const response=await fetch('/api/'+${JSON.stringify(path)}+'?mode=personal',{method:'${data?'POST':'GET'}',
      headers:{'Content-Type':'application/json','X-ByTime':'training-chat'},body:${data?JSON.stringify(JSON.stringify(data)):'undefined'}});
    const v=await response.json();if(!response.ok)throw Error(v.error);return v;
  })()`);
  const count=q=>js(`document.querySelectorAll(${JSON.stringify(q)}).length`);
  const visible=q=>js(`!!document.querySelector(${JSON.stringify(q)})?.getClientRects().length`);
  const text=q=>js(`document.querySelector(${JSON.stringify(q)})?.textContent||''`);
  const input='[data-tc-input]';
  await wait(()=>visible('[data-action=training-chat]'),'首页缺少和小步聊训练');
  const {today}=await api('state');
  const previous=await js(`(()=>{let d=new Date('${today}T12:00:00Z');d.setUTCDate(d.getUTCDate()-1);return d.toISOString().slice(0,10)})()`);
  for(const exerciseId of [24,52,86]){
    await api('workouts',{date:previous,exerciseId,sets:exerciseId===52?1:6,reps:12,done:true,minutes:exerciseId===52?80:10});
  }
  const parsed=await api('workout-import/preview',{kind:'plan',text:sample.plan});
  assert.deepEqual(parsed.warnings,[]);
  assert.equal(parsed.rows.length,10);
  assert.equal(parsed.rows[9].perSide,true);
  assert.deepEqual(parsed.rows[9].targets.weight,[10,15]);
  const importPlan=p=>api('workout-import/apply',{kind:'plan',rows:p.rows,title:p.title,date:today,
    individualSets:true,confirm:true,requestId:crypto.randomUUID()});
  await importPlan(parsed);
  const read=()=>api('training-chat');
  const open=async (entry='[data-action=training-chat]')=>{
    await click(entry);
    await wait(()=>visible('[data-tc-date]'),'训练单没有出现');
  };
  const say=async value=>{
    const before=await count('.tc-answer');
    await fill(input,value);
    await js(`document.querySelector('${input}').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))`);
    await wait(async()=>await count('.tc-answer')>before&&await visible('[data-tc=send]:enabled'),'对话未完成 '+value);
  };
  await open();
  assert.equal(await count('[data-tc-row]'),10);
  await fill(input,sample.turns[0]);
  await js(`(()=>{const t=document.querySelector('${input}');t.dispatchEvent(new CompositionEvent('compositionstart'));
    t.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true}));
    t.dispatchEvent(new CompositionEvent('compositionend'));
    t.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',shiftKey:true,bubbles:true}));})()`);
  await sleep(100);
  assert.equal((await read()).messages.length,0);
  await say(sample.turns[0]);
  assert.match(await text('.tc-log'),/累不累/);
  await say(sample.turns[1]);
  assert.match(await text('.tc-sub'),/没有明显疲惫感/);
  await say(sample.turns[2]);
  assert.equal(await count('[data-tc-row]'),9);
  assert.equal(await count('.tc-changed'),3);
  assert.equal((await read()).savedText,sample.plan);
  await shot('training-chat-draft');
  await say(sample.turns[3]);
  assert.equal((await read()).savedText,sample.expected);
  await shot('training-chat-applied');
  await send('Browser.grantPermissions',{permissions:['clipboardReadWrite','clipboardSanitizedWrite'],origin:url});
  await send('Emulation.setFocusEmulationEnabled',{enabled:true});
  const paste=async selector=>{
    const pt=await js(`(()=>{const b=document.querySelector(${JSON.stringify(selector)});b.scrollIntoView({block:'center'});
      const r=b.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()`);
    for(const type of ['mousePressed','mouseReleased'])await send('Input.dispatchMouseEvent',{type,button:'left',clickCount:1,...pt});
    await wait(()=>js(`document.querySelector('[data-tc-state]').textContent.includes('已复制')`),'没有复制回执',2500)
      .catch(async e=>{await shot('training-chat-copy-error');throw e});
    return (await js('navigator.clipboard.readText()')).replaceAll('\r\n','\n');
  };
  assert.equal(await paste('.tc-tools [data-tc=copy]'),sample.expected);
  const downloads=resolve('test-results','training-chat-'+crypto.randomUUID());
  await mkdir(downloads,{recursive:true});
  await send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:downloads});
  await click('[data-tc=txt]');
  const saved=await wait(()=>readFile(resolve(downloads,today+'-硬拉力量＋背部.txt'),'utf8'),'没有找到下载文件');
  assert.equal(saved,sample.expected);
  await click('.tc-exports>summary');
  const bt=await paste('[data-tc=bt]');
  const preview=await api('workout-import/preview',{kind:'plan',text:bt});
  assert.equal(preview.date,today);
  assert.equal(preview.rows.length,9);
  for(const [i,row] of preview.rows.entries()){
    for(const key of ['sets','reps','exerciseId','phase','setRole','rest','targets','technique','perSide']){
      assert.deepEqual(row[key],parsed.rows[i][key],key+' · '+i);
    }
  }
  assert.equal((await importPlan(preview)).alreadyImported,true);
  await click('.tc-dialog [data-close]');
  const imported=await api('state');
  await click('[data-action=training-import]');
  await js(`(()=>{const kind=document.querySelector('[data-import-kind]');kind.value='plan';
    kind.dispatchEvent(new Event('change',{bubbles:true}))})()`);
  await fill('[data-import-text]',bt);
  await click('[data-import-preview]');
  await wait(async()=>await count('[data-import-row]')===9,'导入窗口没有还原九行训练单');
  const detail=i=>js(`document.querySelector('[data-import-row="'+${i}+'"] summary').innerText`);
  assert.match(await detail(5),/115 公斤.*3 组 × 4 次.*重新建立腹压.*7–7.5 级.*210 秒/);
  assert.match(await detail(6),/停顿卧推[\s\S]*胸口停1–2 秒.*150 秒/);
  assert.match(await detail(7),/停顿深蹲[\s\S]*底部停2 秒.*150 秒/);
  assert.match(await detail(8),/悍马机大剪刀下拉/);
  assert.equal(await js(`document.querySelector('[data-import-row="4"] [data-import-field=phase]').value`),'top');
  assert.equal(await js(`document.querySelector('[data-import-row="5"] [data-import-field=phase]').value`),'backoff');
  assert.deepEqual((await api('state')).workouts,imported.workouts);
  await shot('training-chat-bt-preview');
  await click('.work-import-dialog [data-close]');
  await open();
  assert.equal(await count('[data-tc-row]'),9);
  await say('怎么把 115 改到 120 了？');
  assert.equal((await read()).text,sample.expected);
  await js(`document.querySelector('.tc-inline').open=true`);
  const old=await paste('.tc-inline [data-tc^=past-]');
  assert.match(old,/第 1 版（历史草稿快照）/);
  assert.equal(old.slice(old.indexOf('\n')+1),sample.expected);
  assert.equal((await read()).text,sample.expected);
  await js(`Object.defineProperty(navigator,'clipboard',{configurable:true,value:undefined});true`);
  await click('.tc-tools [data-tc=copy]');
  await click('[data-tc=all]');
  assert.equal(await js(`(()=>{const box=document.querySelector('dialog[open] textarea[readonly]');return box.value.slice(box.selectionStart,box.selectionEnd)})()`),sample.expected);
  await js(`document.querySelector('dialog[open] textarea[readonly]').closest('dialog').querySelector('[data-close]').click();
    delete navigator.clipboard`);
  await view(480,760);
  await fill(input,'还想问个问题');
  await click('[data-tc=toggle]');
  assert.equal(await count('[data-tc-row]'),9);
  await shot('training-chat-compact');
  assert.ok(await js('document.querySelector(".tc-plan").scrollWidth<=document.querySelector(".tc-plan").clientWidth+1'));
  await click('[data-tc=toggle]');
  assert.equal(await js(`document.querySelector('${input}').value`),'还想问个问题');
  await view(1280,900);
  await click('[data-tc=start]');
  await wait(()=>visible('[data-focus-complete]'),'没有进入专注训练');
  await click('[data-focus-complete]');
  await wait(()=>visible('.focus-rest'),'未开始休息');
  const clock=(await api('state')).focus;
  await open('[data-focus-do=chat]');
  assert.match(await text('[data-tc-rest]'),/休息/);
  await say('停顿卧推第二组加到82.5');
  assert.equal((await api('state')).focus.restUntil,clock.restUntil);
  await click('.tc-exports>summary');
  const remaining=await paste('[data-tc=remaining]');
  assert.doesNotMatch(remaining,/60kg 1×5/);
  assert.match(remaining,/82.5kg 1×4/);
  await click('[data-tc=start]');
  await wait(()=>visible('.focus-rest'),'返回后休息丢失');
  console.log('训练对话四轮、确认回读、中文输入、窄屏、剪贴板、文件、重新导入、专注计时通过');
});
