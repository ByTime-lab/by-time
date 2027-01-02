// Only the disposable desktop process spawned by desktop_webview.mjs.
// Never approve a model call. An optional real fixture remains local.
import assert from 'node:assert/strict';
import {join,resolve} from 'node:path';
import {mkdir,writeFile} from 'node:fs/promises';

export async function liftReport({project,openWindow,quitWindow,command,evaluate:js,waitFor,cancelConsent,cancelSetConsent}){
  const source=process.env.BYTIME_LIFT_FIXTURE;
  const dest=join(project,'test-results');
  const query=selector=>'document.querySelector('+JSON.stringify(selector)+')';
  const click=selector=>js(query(selector)+'.click()');
  const visible=selector=>js('!!'+query(selector)+'?.getClientRects().length');
  const shot=async name=>{
    await mkdir(dest,{recursive:true});
    const {data}=await command('Page.captureScreenshot',{format:'png'});
    await writeFile(join(dest,name+'.png'),Buffer.from(data,'base64'));
  };
  await openWindow();
  await js(`localStorage.setItem('bytime-mode','personal');
    localStorage.setItem('bytime-training-intro-v1', JSON.stringify({experience:'experienced',seen:false}));
    location.reload()`);
  await waitFor(()=>js(`document.querySelector('#identity-mode')?.textContent==='个人空间'
    && !!window.pywebview?.api?.review_lift && !!document.querySelector('.work-heading [data-action="lift-video"]')`),
    '没有载入个人空间的动作分析入口。');
  await js(`document.querySelector('[data-intro-experience="experienced"]')?.click()`);
  assert.deepEqual(await js(`['lift_video','cancel_lift_review','review_lift','send_training_text'].map(k=>typeof window.pywebview.api[k])`),
    Array(4).fill('function'));
  await shot('lift-desktop-home');
  await click('.work-heading [data-action="lift-video"]');
  await waitFor(()=>visible('[data-lv=choose]'),'动作分析面板未显示');
  assert.equal(await js('document.querySelector("[data-lv-kind]").value'),'deadlift');
  assert.match(await js('document.querySelector(".lv-right").innerText'),/GPT/);
  await shot('lift-desktop-select');
  // Only fabricated pixels can even enter the consent check below. Auto-cancel
  // via the existing native window test helper, with no affirmative action.
  await js(`(()=>{
    const offer={confirm:true,kind:'deadlift',manual:true,crossing:true,source:'manual',
      diameter:null,duration:1,speed:null,peak:null,relative:null,flags:['missing'],
      frames:[.1,.5,1,1.5].map(time=>({time,width:260,height:520,rgb:btoa(' '.repeat(260*520*3)),
        angles:{elbow:null,arm:null,trunk:null,hip:null,knee:null,shin:null},hidden:[],estimated:false}))};
    window.syntheticLift=offer;
    window.liftCancelled=window.pywebview.api.review_lift(offer,crypto.randomUUID());
  })()`);
  await waitFor(cancelConsent,'没有弹出动作报告的系统确认窗口。',20000);
  assert.match(await js('window.liftCancelled.then(r=>r.error)'),/未发送/);
  console.log('通过 原生窗口四帧预览与取消，未调用模型');
  await js(`(()=>{
    const {confirm,...row}=window.syntheticLift;
    const reps=Array.from({length:5},(_,n)=>({...row,midProgress:null,
      frames:row.frames.map(frame=>({...frame,time:frame.time+n*3}))}));
    window.setCancelled=window.pywebview.api.review_lift({scope:'set',confirm:true,reps},crypto.randomUUID());
  })()`);
  await waitFor(cancelSetConsent,'没有弹出整组动作系统确认窗口。',24000);
  assert.match(await js('window.setCancelled.then(r=>r.error)'),/未发送整组/);
  console.log('通过 原生整组预览及取消，五排二十张合成画面，没有调用模型');
  if(source){
    const begin=Date.now();
    const {root}=await command('DOM.getDocument');
    const {nodeId}=await command('DOM.querySelector',{nodeId:root.nodeId,selector:'[data-lv-file]'});
    await command('DOM.setFileInputFiles',{nodeId,files:[resolve(source)]});
    const idle=()=>js('!document.querySelector(".lv-working")');
    const failure=()=>js('document.querySelector(".lv-error")?.innerText||""');
    await waitFor(async()=>await visible('[data-lv=analyze]')||!!await failure(),'本机读取超时。',180000);
    assert.equal(await failure(),'');
    await waitFor(idle,'未能完成解码');
    const length=await js('document.querySelector("video[aria-label=原片预览]").duration');
    assert.ok(length>=1&&length<=60.01);
    if(process.env.BYTIME_LIFT_REQUIRE_DECODE==='1'){
      assert.match(await js('document.querySelector(".lv-caption").textContent'),/无声预览/);
    }
    console.log('已在本机载入视频，时长',length.toFixed(2),'秒，准备耗时',(Date.now()-begin)/1000,'秒');
    await click('[data-lv=analyze]');
    let step=0;
    await waitFor(async()=>{
      const pct=await js('document.querySelector(".lv-floor progress:not([hidden])")?.value??-1');
      if(pct>=step){console.log('本机采样',Math.round(100*pct)+'%');step+=.25}
      return idle();
    },'本机分析超时。',650000);
    assert.equal(await failure(),'');
    const total=await js('document.querySelectorAll(".lv-picks button").length');
    assert.equal(total,Number(process.env.BYTIME_LIFT_EXPECTED||1),'自动识别次数不符');
    if(total>1){
      assert.equal(await visible('[data-lv=set-ai]'),true);
      await click('[data-lv=set]');
      await waitFor(idle,'本机整组提取超时。',240000);
      assert.equal(await failure(),'');
      assert.deepEqual(await js(`['.ls-comparison tbody tr','.ls-gallery .ls-frame canvas','.ls-action']
        .map(s=>document.querySelectorAll(s).length)`),[total,4*total,0]);
      assert.equal(await js('document.querySelector("[data-lv-scope]").value'),'brief');
      await click('.ls-row-link');
      await click('[data-lv=single]');
      assert.equal(await visible('[data-lv=ai]'),true);
    }
    const summary=[];
    let tagged=0;
    for(let i=0;i<total;i++){
      if(i){await click('[data-lv=next]');await waitFor(idle,'切换动作超时。',40000)}
      const one=await js(`(()=>{
        const q=s=>document.querySelector(s),all=s=>Array.from(document.querySelectorAll(s));
        return {frames:all('.lv-strip canvas').length,table:all('.lv-tablewrap tbody tr').length,
          times:all('.lv-strip small').map(el=>parseFloat(el.textContent)),duration:parseFloat(q('.lv-stats strong').textContent),
          speed:q('.lv-stats>div:nth-child(2) small').textContent, prompts:all('.lv-camera h3').map(h=>h.textContent),
          raw:q('.lv-film').hidden,model:!!q('[data-lv=ai]'),report:!!q('.lv-coach')};
      })()`);
      assert.equal(one.frames,4);assert.equal(one.table,4);assert.equal(one.raw,true);
      assert.equal(one.model,true);assert.equal(one.report,false);
      assert.deepEqual(one.prompts,['本次拍摄问题','下次怎么拍']);
      assert.ok(one.times.every((t,n)=>Number.isFinite(t)&&(!n||t>one.times[n-1])));
      assert.notEqual(one.speed,'米/秒');
      if(await visible('.lv-angles button')){
        tagged++;
        await click('.lv-angles button');
        assert.ok(await js('document.querySelector(".lv-photo canvas").width>0'));
      }
      await click('[data-lv=camera]');
      assert.ok(await js('document.querySelector(".lv-camera").getBoundingClientRect().top<innerHeight'));
      summary.push(one.duration);
    }
    if(process.env.BYTIME_LIFT_REQUIRE_DECODE==='1'){
      assert.ok(tagged>0,'没有可见关节的角度标注');
      await click('[data-lv=rep][data-index="0"]');
      await waitFor(idle,'未切回第一条报告');
      await js('document.querySelector(".lv-calibration").open=true');
      // A test input only. No assumption about the actual plate and no save.
      await js('document.querySelector("[data-lv-diameter]").value=45');
      await click('[data-lv=calibrate]');
      assert.equal(await js('document.querySelector(".lv-stats>div:nth-child(2) small").textContent'),'米/秒');
      await click('[data-lv=clear-scale]');
      assert.equal(await js('document.querySelector(".lv-stats>div:nth-child(2) small").textContent'),'片径/秒');
    }
    console.log('实片复核通过',total,'次，发力用时',summary,'秒，总耗时',(Date.now()-begin)/1000,'秒');
    assert.equal(await js(`fetch('/api/state?mode=personal').then(r=>r.json()).then(d=>d.workouts.length)`),0);
  }
  await click('.lv-dialog [data-close]');
  await waitFor(()=>js('!document.querySelector(".lv-dialog")'),'分析退出失败');
  await quitWindow();
}
