/* Runs only in the test instance created by desktop_webview.mjs, never the user's running app. */
import assert from 'node:assert/strict';
import {mkdir, readFile, writeFile} from 'node:fs/promises';
import {join} from 'node:path';

export async function trainingPreview({project,openWindow,quitWindow,command,evaluate:js,waitFor}){
  const output=join(project,'test-results');
  await mkdir(output,{recursive:true});
  for(const first of [true,false]){
    await openWindow();
    await js(`document.querySelector('[data-intro-experience="experienced"]')?.click()`);
    assert.equal(await js(`document.querySelector('#identity-mode').textContent`),'个人空间');
    assert.equal(await js(`document.documentElement.hasAttribute('data-training-preview')`),true);
    await js(`document.querySelector('[data-action=training-chat]').click()`);
    await waitFor(()=>js(`!!document.querySelector('[data-tc-date]')`),'普通测试包未能打开独立档案');
    assert.equal(await js(`document.querySelectorAll('[data-tc-row]').length`),0);
    assert.equal(await js(`document.querySelectorAll('.tc-answer').length`),first?0:1);
    if(first){
      await writeFile(join(output,'training-desktop-empty.png'),Buffer.from((await command('Page.captureScreenshot',{format:'png'})).data,'base64'));
      await js(`document.querySelector('[data-tc=quick-0]').click()`);
      await waitFor(()=>js(`!!document.querySelector('.tc-answer')`),'没有本机回执');
      assert.equal(await js(`document.querySelector('.tc-by small').textContent`),'本机');
    }
    await quitWindow();
  }
  console.log('测试包首次空白个人空间、隔离数据库、快捷查看和跨进程接续通过');
}

export async function trainingDemo({project,openWindow,quitWindow,command,evaluate:js,waitFor}){
  const output=join(project,'test-results');
  await mkdir(output,{recursive:true});
  const sample=JSON.parse(await readFile(join(project,'tests','training_chat_sample.json'),'utf8'));
  const shot=async name=>writeFile(join(output,name+'.png'),Buffer.from((await command('Page.captureScreenshot',{format:'png'})).data,'base64'));
  const read=()=>js(`fetch('/api/training-chat?mode=demo',{headers:{'X-ByTime':'training-chat'}}).then(r=>r.json())`);
  for(const first of [true,false]){
    await openWindow();
    await waitFor(()=>js(`!!document.querySelector('[data-disposable-label]')`),'缺少临时演示标识');
    assert.equal(await js(`fetch('/api/state?mode=personal').then(r=>r.status)`),403);
    assert.equal((await read()).total,21);
    assert.equal((await read()).messages.length,0);
    if(first){
      await shot('training-desktop-home');
      await js(`document.querySelector('[data-action=training-chat]').click()`);
      await waitFor(()=>js(`document.querySelectorAll('[data-tc-row]').length===10`),'没有十行原计划');
      assert.equal(await js(`!!document.querySelector('[data-tc-engine]')`),false);
      let count=0;
      for(const turn of sample.turns){
        await js(`document.querySelector('[data-tc-input]').value=${JSON.stringify(turn)};document.querySelector('[data-tc=send]').click()`);
        count++;
        await waitFor(()=>js(`document.querySelectorAll('.tc-answer').length===${count}&&!document.querySelector('[data-tc=send]').disabled`),'临时对话没有完成');
        if(count===3)await shot('training-desktop-demo');
      }
      assert.equal((await read()).savedText,sample.expected);
    }
    await quitWindow();
  }
  console.log('临时演示包已验证，个人入口隔离、四轮训练、退出后重新生成样例通过');
}

export async function trainingChat({project, fixture, day, url, run, environment, openWindow, quitWindow,
                                   waitFor, command, evaluate:js, sleep, live}) {
  const sample=JSON.parse(await readFile(join(project,'tests','training_chat_sample.json'),'utf8'));
  const output=join(project,'test-results',live?'desktop-model':('desktop-training-'+crypto.randomUUID()));
  await mkdir(output,{recursive:true});
  const val=JSON.stringify;
  const find=q=>`document.querySelector(${val(q)})`;
  const visible=q=>js(`!!${find(q)}?.getClientRects().length`);
  const label=q=>js(`${find(q)}?.textContent||''`);
  const count=q=>js(`document.querySelectorAll(${val(q)}).length`);
  const wait=q=>waitFor(()=>visible(q),'未找到 '+q,10000);
  const read=()=>js(`fetch('/api/training-chat?mode=personal',{headers:{'X-ByTime':'training-chat'}}).then(r=>r.json())`);
  const click=async q=>{
    await wait(q);
    const pos=await js(`(()=>{const el=${find(q)};el.scrollIntoView({block:'nearest'});
      const r=el.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()`);
    for(const type of ['mousePressed','mouseReleased'])await command('Input.dispatchMouseEvent',{type,button:'left',clickCount:1,...pos});
  };
  const input='[data-tc-input]', choice='[data-tc-engine]', send='[data-tc=send]';
  const enter=async (modifiers=0)=>{
    for(const type of ['keyDown','keyUp'])await command('Input.dispatchKeyEvent',
      {type,key:'Enter',code:'Enter',windowsVirtualKeyCode:13,modifiers,...(type==='keyDown'?{text:'\r'}:{})});
  };
  const shot=async name=>writeFile(join(output,name+'.png'),Buffer.from((await command('Page.captureScreenshot',{format:'png'})).data,'base64'));
  const engine=async name=>{
    if(!await visible(choice))return assert.equal(name,'local');
    const selected=await js(`(()=>{const el=${find(choice)};el.value='${name}';el.dispatchEvent(new Event('change'));return el.value})()`);
    assert.equal(selected,name);
    if(name==='local')assert.equal(await label(send),'发送');
  };
  const open=async ()=>{
    await openWindow();
    await js(`document.querySelector('[data-intro-experience="experienced"]')?.click()`);
    await js(`localStorage.setItem('bytime-mode','personal');location.replace('/?training-test=1')`);
    await waitFor(()=>js(`location.search==='?training-test=1'&&!!window.pywebview?.api?.send_training_text&&!!document.querySelector('[data-action=training-chat]')`),'未加载临时训练档案或桌面接口');
    await command('Emulation.setFocusEmulationEnabled',{enabled:true});
    await js(`document.querySelector('[data-intro-experience="experienced"]')?.click()`);
    await click('[data-action=training-chat]');
    await wait('[data-tc-row]');
    await engine('local');
    assert.equal((await read()).mode,'personal');
  };
  const fill=async text=>{
    await js(`(()=>{const t=${find(input)};t.focus();t.select()})()`);
    await command('Input.insertText',{text});
  };
  const submitted=async n=>waitFor(async()=>await count('.tc-answer')===n&&await visible(send+':enabled'),'本机没有得到训练回复');
  const say=async (n,text)=>{
    assert.equal(await label(send),'发送');
    await fill(text);
    await enter();
    await submitted(n);
  };
  await run('python',['-B',join(project,'scripts','training_chat_demo.py'),'--webview-test',fixture],
    {cwd:project,env:environment,windowsHide:true});
  try {
    await open();
    assert.equal((await read()).savedText,sample.plan);
    assert.equal(await count('[data-tc-row]'),10);
    if(!live&&process.argv[4]==='--days'){
      const plus=n=>{
        const t=new Date(day+'T12:00:00Z');t.setUTCDate(t.getUTCDate()+n);return t.toISOString().slice(0,10);
      };
      const next=plus(1),[,m,d]=next.split('-');
      const readNext=()=>js(`fetch('/api/training-chat?mode=personal&date=${next}',
        {headers:{'X-ByTime':'training-chat'}}).then(r=>r.json())`);
      const query=+m+'.'+(+d)+'号的计划是什么';
      await click('[data-tc=outline]');
      await click('[data-outline-text]');
      await command('Input.insertText',{text:next+' 恢复日 25分钟\n'+plus(2)+' 休息日'});
      await click('[data-tc=outline-review]');
      await waitFor(async()=>/确认保存 2 天/.test(await label('[data-tc=outline-review]')),'未识别两天的周安排');
      assert.equal((await readNext()).agenda,null);
      await shot('week-preview');
      await click('[data-tc=outline-review]');await submitted(1);
      const hasCodex=await js("!!document.querySelector('[data-tc-engine] option[value=codex]')");
      if(hasCodex)await engine('codex');
      await fill(query);
      if(hasCodex)await waitFor(async()=>await label(send)==='本机处理','跨日查询不应直接发给模型');
      await enter();
      await waitFor(async()=>await js(`${find('[data-tc-date]')}.value===${val(next)}`)&&
        await count('[data-tc-row]')===3,'没有自动切换到恢复日');
      await submitted(1);
      const draft=await readNext();
      assert.equal(draft.title,'恢复日');
      assert.equal(draft.draft,true);
      assert.match(draft.reply,/15 分钟/);
      assert.equal(draft.savedText,'');
      assert.equal((await read()).savedText,sample.plan);
      await shot('recovery');
      if(hasCodex){
        await click('[data-tc=refine]');
        await waitFor(async()=>/恢复日/.test(await label('[data-tc-outbound] pre')),'本轮摘要缺少恢复日');
        const summary=JSON.parse(await label('[data-tc-outbound] pre'));
        assert.equal(summary.周安排[1].方向,'休息日');
        assert.ok(!summary.候选动作);
        await engine('local'); // Never send this preview.
      }
      await say(2,'步行改成12分钟');
      await click('.tc-log [data-tc=apply]');await submitted(3);
      const result=await readNext();
      assert.deepEqual(result.rows.map(r=>r.durationSeconds),[720,60,60]);
      assert.equal(result.completed,0);
      assert.equal(result.draft,false);
      await shot('adopted');
      await quitWindow();
      await open();
      await fill(query);await enter();await submitted(4);
      assert.equal((await readNext()).savedText,result.savedText);
      assert.equal((await read()).savedText,sample.plan);
      await quitWindow();
      console.log('Windows 周安排、跨日、恢复日、采用、重启回读通过。未发送模型请求。',output);
      return;
    }
    if(!live&&process.argv[4]==='--batch'){
      await say(1,sample.turns[2]);
      await say(2,sample.turns[3]);
      assert.equal((await read()).total,18);
      const hasCodex=await js("!!document.querySelector('[data-tc-engine] option[value=codex]')");
      if(hasCodex)await engine('codex');
      await fill(['硬拉','55×5 → 85×3 → 100×2 → 125×1 → 145kg 1×1','117.5kg 4×5，',
        '停顿卧推','20×8 → 45×5 → 65×3','77.5kg 4×5','停顿深蹲','20×6 → 55×5 → 75×5',
        '87.5kg 3×3','高位下拉 37.5kg 3×8'].join('\n'));
      if(hasCodex)await waitFor(async()=>await label(send)==='本机处理','批量清单未留在本机');
      await click(send+':enabled');
      await submitted(3);
      const draft=await read();
      assert.equal(draft.draft,true,draft.reply);
      assert.equal(draft.savedText,sample.expected);
      assert.equal(draft.total,25);
      assert.equal(draft.messages.at(-1).engine,'本机');
      assert.equal(await label('.tc-log [data-tc=apply]'),'应用修改');
      await shot('batch-draft');
      await click('.tc-log [data-tc=apply]');
      await submitted(4);
      assert.equal((await read()).savedText,draft.text);
      await shot('batch-saved');
      await quitWindow();
      await open();
      const saved=await read();
      assert.equal(saved.savedText,draft.text);
      assert.equal(saved.completed,0);
      assert.deepEqual(saved.rows.map(r=>[r.weight,r.sets]),[[55,1],[85,1],[100,1],[125,1],[145,1],[117.5,4],
        [20,1],[45,1],[65,1],[77.5,4],[20,1],[55,1],[75,1],[87.5,3],[37.5,3]]);
      await command('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:output});
      await click('[data-tc=txt]');
      const txt=await waitFor(()=>readFile(join(output,day+'-硬拉力量＋背部.txt'),'utf8'),'没有保存训练单文本',6000);
      assert.equal(txt,saved.savedText);
      await click('[data-tc=start]');
      await wait('[data-focus-complete]:enabled');
      await shot('batch-execution');
      const sequence=saved.rows.flatMap(r=>Array(r.sets).fill([r.name,r.weight,r.reps]));
      for(const [i,expected] of sequence.entries()){
        await waitFor(async()=>await visible('[data-focus-do=skip]')||
          await visible('[data-focus-complete]:enabled'),'未到达下一组');
        if(await visible('[data-focus-do=skip]'))await click('[data-focus-do=skip]');
        await wait('[data-focus-complete]:enabled');
        const actual=await js(`[document.querySelector('.focus-exercise h3').textContent,
          document.querySelector('#focus-weight').valueAsNumber,document.querySelector('#focus-reps').valueAsNumber]`);
        assert.deepEqual(actual,expected,'第 '+(i+1)+' 组与训练单不一致');
        if(i===9)await shot('batch-next-warmup');
        if(i===sequence.length-1)break;
        await click('[data-focus-complete]');
        await waitFor(async()=>(await read()).completed===i+1,'完成组数未按次更新');
      }
      assert.equal((await read()).completed,24);
      await quitWindow();
      console.log('批量清单 18→25 组，聊天内应用、重启、导出、逐组执行顺序均通过。Codex 选项可用',hasCodex,output);
      return;
    }
    if(!live&&process.argv[4]==='--ladder'){
      const hasCodex=await js("!!document.querySelector('[data-tc-engine] option[value=codex]')");
      if(hasCodex)await engine('codex');
      await fill('根据这个来对应调整硬拉\n60×5→85×3→102.5×2→117.5×1→135kg 1×1');
      if(hasCodex)await waitFor(async()=>await label(send)==='本机处理','不允许向模型发送逐档调整');
      await wait(send+':enabled');
      await click(send);
      await submitted(1);
      const draft=await read();
      assert.equal(draft.messages[0].engine,'本机');
      assert.equal(draft.savedText,sample.plan);
      assert.equal(draft.draft,true);
      assert.deepEqual(draft.rows.slice(0,6).map(r=>r.weight),[60,85,102.5,117.5,135,110]);
      await shot('ladder');
      await click('.tc-tools [data-tc=apply]');
      await waitFor(async()=>(await read()).savedText===draft.text,'没有保存草稿');
      await quitWindow();
      await open();
      const saved=await read();
      assert.equal(saved.savedText,draft.text);
      assert.equal(saved.completed,0);
      await quitWindow();
      console.log('逐档输入、仅本机草稿、确认应用、重启保留通过。Codex 选项可用',hasCodex);
      return;
    }
    await click(input);
    await command('Input.imeSetComposition',{text:'硬拉',selectionStart:2,selectionEnd:2});
    await enter();
    await command('Input.insertText',{text:'硬拉'});
    await sleep(130);
    await enter(8);
    await sleep(100);
    assert.equal((await read()).messages.length,0,'候选词或换行误发送');
    assert.match(await js(`${find(input)}.value`),/硬拉[\r\n]/);
    await say(1,sample.turns[0]);
    await say(2,sample.turns[1]);
    assert.match(await label('.tc-sub'),/今天没有明显疲惫感/);
    const codex=await js(`!!document.querySelector('[data-tc-engine] option[value=codex]')`);
    if(codex||live){
      await engine('codex');
      await fill(sample.turns[2]);
      await wait('[data-tc-outbound] pre');
      const preview=JSON.parse(await label('[data-tc-outbound] pre'));
      assert.equal(preview.问题,sample.turns[2]);
      assert.equal(preview.训练单.length,10);
      assert.doesNotMatch(JSON.stringify(preview),/临时训练示例|用户编号|账号|备注|密钥|照片|个人档案/);
      await shot('before-send');
      if(live){
        assert.equal(await label(send),'发送给 GPT');
        // An explicit, single-use test flag. Never retry a send, even if the response is lost.
        await writeFile(join(project,'.cache','training-live-used'),day,{flag:'wx'});
        await click(send);
        await waitFor(async()=>await count('.tc-answer')===3||/未确认保存/.test(await label('[data-tc-state]')),
          '单次实测超时，禁止自动重发',170000);
        await shot('response');
        const result=await read();
        console.log('单次合成模型联调',JSON.stringify({engine:result.messages.at(-1).engine,draft:result.draft,
          savedUnchanged:result.savedText===sample.plan,weights:result.rows.slice(0,6).map(r=>r.load),lines:result.rows.length,
          reply:result.messages.at(-1).reply,notice:await label('[data-tc-state]'),
          error:await label('.tc-dialog .fx-error')}));
        assert.equal(result.messages.at(-1).engine,'模型');
        assert.equal(result.savedText,sample.plan);
        assert.ok(result.draft);
        await quitWindow();
        console.log('模型实测完成',output);
        return;
      }
      await engine('local');
      console.log('已检查真实桌面 GPT 发送摘要，本次离线检查不发送。');
    }
    await say(3,sample.turns[2]);
    await shot('draft');
    assert.equal((await read()).savedText,sample.plan);
    await say(4,sample.turns[3]);
    assert.equal((await read()).savedText,sample.expected);
    await shot('saved');
    await click('.tc-tools [data-tc=copy]');
    await waitFor(async()=>/已复制/.test(await label('[data-tc-state]')),'未能写入 Windows 剪贴板',3500);
    const {stdout}=await run('powershell.exe',['-NoProfile','-NonInteractive','-Command',
      '[Console]::OutputEncoding=[Text.Encoding]::UTF8; [Console]::Write((Get-Clipboard -Raw))'],{windowsHide:true});
    assert.equal(stdout.replaceAll('\r\n','\n'),sample.expected);
    await command('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:output});
    await click('[data-tc=txt]');
    const txt=await waitFor(()=>readFile(join(output,day+'-硬拉力量＋背部.txt'),'utf8'),'桌面没有保存 TXT',6000);
    assert.equal(txt,sample.expected);
    await click('[data-tc=start]');
    await click('[data-focus-complete]');
    await wait('.focus-rest');
    await click('[data-focus-do=chat]');
    await wait('[data-tc-row]');
    const before=await read();
    assert.equal(before.completed,1);
    assert.ok(before.restUntil);
    await shot('training');
    await quitWindow();
    await open();
    const after=await read();
    assert.equal(after.savedText,sample.expected);
    assert.equal(after.completed,1);
    assert.equal(after.restUntil,before.restUntil);
    await click('[data-tc=start]');
    await wait('.focus-rest');
    await shot('resumed');
    await click('[data-focus-do=skip]');
    await wait('[data-focus-complete]:enabled');
    await click('[data-focus-do=chat]');
    await wait('[data-tc-row]');
    await engine('local');
    const checkStep=async weight=>{
      const view=await read();
      assert.equal(view.completed,2,'热身和一次实做各计一组');
      assert.deepEqual(view.rows.filter(r=>r.setRole==='backoff').map(r=>
        [r.done,r.weight,r.sets,r.actual?.reps,r.actual?.effort]),
        [[true,115,1,4,9],[false,weight,2,undefined,undefined]]);
    };
    await say(5,sample.record);
    await checkStep(110);
    await shot('record');
    await say(6,sample.record);
    await checkStep(110);
    await click('.tc-tools [data-tc=undo]');
    await submitted(7);
    await checkStep(115);
    await shot('undo');
    await quitWindow();
    console.log('Windows 窗口四轮对话、中文组合输入、换行、系统剪贴板、TXT、托盘重开、训练接续、实做去重和撤销余组通过',output);
  }catch(e){
    await shot('failed').catch(()=>{});
    console.error('测试目录',output);
    throw e;
  }
}
