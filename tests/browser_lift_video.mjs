import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

// Disposable profile and a short moving rectangle. No personal videos,
// file picker, network inference, real clipboard writes or system saves.
await runBrowser(async({js,send,view,click,wait,fill,shot,language,url,sleep})=>{
  await view(1366,875);
  await send('Page.navigate',{url});
  await wait(()=>js('!!window.ByTimeLiftVideo && !!document.querySelector(".work-heading .lv-entry")'),'缺少首页图像入口');
  await js('document.querySelector("dialog[open] [data-close]")?.click()');
  const clickLv=id=>click('[data-lv="'+id+'"]');
  const q=s=>'document.querySelector('+JSON.stringify(s)+')';
  const exists=s=>js('!!'+q(s));
  const visible=s=>js('!!'+q(s)+'?.getClientRects().length');
  const waitIdle=()=>wait(()=>js('!document.querySelector(".lv-working")'),'本机操作超时',60000);
  const getText=()=>js('document.querySelector(".lv-dialog").innerText');
  const width=async()=>{
    const bad=await js(`['.lv-dialog','.lv-left','.lv-right','.lv-work','.lv-floor'].filter(q=>{
      const e=document.querySelector(q);return e.scrollWidth>e.clientWidth+1})`);
    assert.deepEqual(bad,[],'窄屏横向溢出');
  };
  const counts=()=>js(`fetch('/api/state?mode=demo').then(r=>r.json()).then(x=>JSON.stringify(x.workouts))`);
  const before=await counts();
  await click('[data-action=motion]');
  await click('dialog [data-action=lift-video]');
  await wait(()=>visible('[data-lv=choose]'),'从深蹲页打开失败');
  await language('本机动作分析');
  assert.equal(await js(q('[data-lv-kind]')+'.options.length'),7);
  assert.equal(await js(q('[data-lv-kind]')+'.value'),'deadlift');
  await shot('lift-dark');
  for(const [k,p] of [['bench','推起中段'],['squat','最低点'],['press','头顶伸展'],['romanian','回拉中段'],['curl','屈肘末端'],['other','动作中段']]){
    await fill('[data-lv-kind]',k);
    assert.ok((await getText()).includes(p));
  }
  await click('.lv-dialog [data-close]');
  await click('[data-action=theme]');
  await click('.work-heading [data-action=lift-video]');
  await shot('lift-light');
  await view(360,770);
  await language('手机选片');await width();
  await js(`(async()=>{
    const canvas=document.createElement('canvas');canvas.width=280;canvas.height=360;
    const g=canvas.getContext('2d'),stream=canvas.captureStream(15);
    const recorder=new MediaRecorder(stream,{mimeType:'video/webm'}),chunks=[];
    const finished=new Promise(resolve=>recorder.onstop=resolve);
    recorder.ondataavailable=e=>chunks.push(e.data);
    recorder.start();
    const start=performance.now();
    while(performance.now()-start<2300){
      g.fillStyle='#3b473a';g.fillRect(0,0,280,360);
      g.fillStyle='#dbefad';g.fillRect(20,320-(performance.now()-start)/10,30,15);
      await new Promise(resolve=>setTimeout(resolve,60));
    }
    recorder.stop();await finished;stream.getTracks().forEach(t=>t.stop());
    const file=new File(chunks,'synthetic.webm',{type:'video/webm'}),source=new DataTransfer();
    const bytes=new Uint8Array(await file.arrayBuffer());
    sessionStorage.setItem('test_clip',btoa(Array.from(bytes,n=>String.fromCharCode(n)).join('')));
    source.items.add(file);
    const el=document.querySelector('[data-lv-file]');
    el.files=source.files;
    el.dispatchEvent(new Event('change'));
  })()`);
  await waitIdle();
  assert.ok(await visible('[data-lv=analyze]'),await getText());
  await width();await language('手机片段');
  await fill('[data-lv-from]','80');
  await clickLv('analyze');await waitIdle();
  assert.match(await getText(),/至少一秒/);
  await clickLv('full');
  await clickLv('analyze');await clickLv('stop');await waitIdle();
  assert.equal(await exists('.lv-strip'),false);
  await clickLv('analyze');await waitIdle();
  assert.match(await getText(),/未识别出完整动作/);
  assert.equal(await exists('.lv-picks'),false);
  await width();
  const times=async list=>{
    for(const [i,t] of list.entries())await fill('[data-lv-time="'+i+'"]',t);
  };
  await times([.1,.6,.44,1]);
  await clickLv('apply');await waitIdle();
  assert.match(await getText(),/四个时点需按顺序/);
  await times([.1,.35,.64,1.03]);
  await clickLv('apply');await waitIdle();
  assert.equal(await js('document.querySelectorAll(".lv-strip canvas").length'),4,await getText());
  assert.equal(await exists('[data-lv=ai]'),false);
  assert.match(await getText(),/未测/);
  assert.match(await getText(),/本次拍摄问题/);
  assert.match(await getText(),/下次怎么拍/);
  assert.doesNotMatch(await getText(),/已解读|米\/秒|NaN|undefined/);
  await language('手动四帧');await width();await shot('lift-manual-narrow');
  await view(1366,875);await sleep(100);
  await shot('lift-manual');
  const preview=()=>js('document.querySelector(".lv-photo canvas").toDataURL()');
  await click('[data-lv=frame][data-index="2"]');
  await clickLv('view');assert.ok(await visible('.lv-film video'));
  await clickLv('view');await clickLv('mask');
  const original=await preview();
  const origin=await js(`(()=>{const b=document.querySelector('.lv-photo canvas').getBoundingClientRect();
    return {x:b.x+b.width*.31,y:b.y+b.height*.25}})()`);
  for(const [type,dx] of [['mousePressed',0],['mouseMoved',45],['mouseReleased',45]])
    await send('Input.dispatchMouseEvent',{type,button:'left',clickCount:1,x:origin.x+dx,y:origin.y+dx});
  assert.notEqual(await preview(),original);
  await clickLv('undo');assert.equal(await preview(),original);
  await clickLv('mask');
  await clickLv('add');await times([1.06,1.3,1.5,1.8]);await clickLv('apply');await waitIdle();
  assert.equal(await js('document.querySelectorAll(".lv-picks button").length'),2);
  await clickLv('prev');await waitIdle();
  await clickLv('edit');
  await times([.13,.28,.75,1.5]);
  await clickLv('apply');await waitIdle();
  assert.match(await getText(),/重叠/);
  await clickLv('cancel-edit');
  await js(`Object.defineProperty(navigator,'clipboard',{value:{writeText:async value=>{window.copiedText=value}}});
    const create=URL.createObjectURL.bind(URL);
    URL.createObjectURL=blob=>{window.lastExport=blob;return create(blob)};
    HTMLAnchorElement.prototype.click=function(){window.savedText=window.lastExport.text()};void 0`);
  await fill('[data-lv-scope]','all');
  await clickLv('copy');await waitIdle();
  const text=await js('window.copiedText');
  assert.match(text,/第 1 次.*第 2 次/s);assert.doesNotMatch(text,/synthetic|data:|undefined/);
  await fill('[data-lv-scope]','one');
  await clickLv('save');await waitIdle();
  assert.deepEqual(await js(`window.savedText.then(s=>{
    const html=new DOMParser().parseFromString(s,'text/html');
    return [html.querySelectorAll('.photos img').length,html.querySelectorAll('script').length,
      !!html.querySelector('.lv-camera'),!!html.querySelector('meta[http-equiv]'),s.includes('synthetic')];
  })`),[4,0,true,true,false]);
  await click('.lv-dialog [data-close]');
  assert.equal(await counts(),before);
  await js("localStorage.setItem('bytime-mode','personal');location.reload()");
  await wait(()=>js("document.querySelector('#identity-mode')?.textContent==='个人空间'"),'没有打开临时个人空间');
  await js(`(()=>{
    const answer={summary:'待核对的手臂方向。',tempo:'分段时间见表格。',priority:'保持肩膀在画面内。',
      frames:[1,2,3,4].map(stage=>({stage,observation:'合成画面。',limit:'没有可见关节。',cue:'检查动作。'})),
      camera:{relative:'无法识别相机相对位置。',height:'高度未知。',distance:'距离未知。',
        position:'改用正侧面。',level:'保持水平。',spacing:'适当后退。',framing:'拍全身体。',check:'试拍一次。',
        problems:[{stage:3,part:'膝',issue:'主体不可见。',impact:'不能核对。',fix:'调整取景。'}]}};
    window.testCalls=[];window.testStops=[];
    window.pywebview={api:{
      review_lift:async(data,id)=>{
        testCalls.push({data,id});
        if(testCalls.length===1)return {report:answer};
        return new Promise(resolve=>window.finishSynthetic=()=>resolve({report:answer}));
      },
      cancel_lift_review:async key=>{testStops.push(key);window.finishSynthetic();return true}
    }};
  })()`);
  await click('.work-heading [data-action=lift-video]');
  await js(`(()=>{
    const file=new File([Uint8Array.from(atob(sessionStorage.getItem('test_clip')),c=>c.charCodeAt(0))],'synthetic.webm',{type:'video/webm'});
    const bucket=new DataTransfer();bucket.items.add(file);
    const el=document.querySelector('[data-lv-file]');el.files=bucket.files;el.dispatchEvent(new Event('change'));
  })()`);
  await waitIdle();await clickLv('manual');await waitIdle();await times([.1,.3,.64,1.03]);
  await clickLv('apply');await waitIdle();
  assert.equal(await js('testCalls.length'),0);
  assert.match(await getText(),/提拉中段/);
  assert.match(await getText(),/OpenAI ChatGPT/);
  await clickLv('ai');await waitIdle();
  assert.match(await getText(),/优先解决.*提拉中段.*膝/s);
  assert.match(await getText(),/调整取景/);
  assert.match(await getText(),/无法识别相机相对位置/);
  assert.equal(await js('testCalls.length'),1);
  assert.ok(await js(`testCalls[0].data.frames.length===4&&
    testCalls[0].data.frames.every(f=>f.rgb.length===4*f.width*f.height)&&
    testCalls[0].data.flags.includes('uncertain')&&testCalls[0].data.relative===null&&
    !JSON.stringify(testCalls[0].data).includes('synthetic')`));
  await clickLv('camera');
  await clickLv('edit');
  await fill('[data-lv-time="1"]',.35);
  await clickLv('apply');await waitIdle();
  assert.equal(await exists('.lv-coach'),false);
  assert.equal(await js('testCalls.length'),1);
  await clickLv('ai');
  await wait(()=>js('testCalls.length===2'),'未开始第二次模拟等待');
  await clickLv('stop');await waitIdle();
  assert.equal(await js('testStops[0]===testCalls[1].id'),true);
  assert.equal(await exists('.lv-coach'),false);
  await click('.lv-dialog [data-close]');
  assert.equal(await js("fetch('/api/state?mode=personal').then(r=>r.json()).then(x=>x.workouts.length)"),0);
  console.log('通过 临时个人空间的模拟解读、机位字段、改帧失效、取消与迟到响应。');
  console.log('通过 动作分析、无人物、取消、选帧、遮挡、误选校正、导出和记录隔离。');
});
