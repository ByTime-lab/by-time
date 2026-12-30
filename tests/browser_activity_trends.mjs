import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

// Temporary loopback app and browser profile only. No real media, grants or device alerts.
await runBrowser(async ({js,send,url,view,click,wait,fill,submit,language,shot,sleep})=>{
  await view(390,844);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:"try{localStorage.setItem('bytime-mode','personal')}catch{}"});
  await send('Page.navigate',{url:url+'/#insights'});
  const see=selector=>wait(()=>js(`!!document.querySelector(${JSON.stringify(selector)})`),selector);
  const inner=selector=>js(`document.querySelector(${JSON.stringify(selector)})?.innerText||''`);
  const shown=(selector,part)=>wait(async()=>(await inner(selector)).includes(part),part);
  const op=key=>click('[data-at-op='+key+']');
  const request=(path,method='GET',body)=>js(`fetch(${JSON.stringify('/api/'+path+(path.includes('?')?'&':'?')+'mode=personal')},
    ${JSON.stringify({method,headers:{'Content-Type':'application/json',...(path.startsWith('diary/')?{'X-ByTime':'diary'}:{})},
      ...(body?{body:JSON.stringify(body)}:{})})}).then(async r=>{const v=await r.json();if(!r.ok)throw Error(v.error);return v})`);
  const active='[data-at-day][aria-checked=true]';
  const selected=()=>js(`document.querySelector('${active}')?.dataset.atDay`);
  const stable=()=>see('.at-card:not([aria-busy]) [data-at-day]');
  const keys=async key=>{
    await send('Input.dispatchKeyEvent',{type:'keyDown',key});
    await send('Input.dispatchKeyEvent',{type:'keyUp',key});
  };
  await stable();
  assert.match(await inner('.at-card'),/个人档案/);
  assert.match(await inner('.at-card'),/暂无组次/);
  assert.equal(await js("document.querySelectorAll('[data-at-day]').length"),7);
  assert.equal(await js("document.querySelectorAll('.at-point,.at-mark').length"),0);
  const state=await request('state'),today=state.today;
  const date=n=>new Date(Date.parse(today+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
  const bench=state.exercises.find(e=>e.name==='平板卧推').id;
  const squat=state.exercises.find(e=>e.name==='杠铃深蹲').id;
  const write=(n,fields)=>request('workouts','POST',{date:date(n),exerciseId:bench,sets:1,reps:5,completedSets:1,weight:65,...fields});
  const compare=await write(-11,{weight:72.5});
  await write(-8,{exerciseId:squat,reps:2,weight:50,videoTiming:{source:'manual',segments:[
    {descent:1.2,hold:null,ascent:.9},{descent:1.3,hold:0,ascent:1.1}
  ]}});
  await write(-6,{exerciseId:squat,sets:4,completedSets:4,weight:95});
  await write(-4,{exerciseId:squat,sets:3,completedSets:0,weight:80});
  await write(-3,{weight:0,weightUnknown:true,sets:2,completedSets:2});
  await write(-2,{weight:0,reps:6});
  await write(-1,{weight:120,completedSets:0,failed:true});
  const draft=await request('workout-sets?date='+today+'&kind=record&exerciseId='+bench);
  const rows=[20,40,55,70,75,75,75,75].map((weight,i)=>({
    weight,reps:i===0 ? 10 : 5,done:i<7,measure:'reps',phaseOverride:i<3?'warmup':'work',rest:90,
    ...(i===4 ? {effort:8,targets:{weight:[75,80],effort:[7,8]}} : {})
  }));
  await request('workout-sets','POST',{exerciseId:bench,date:today,kind:'record',rows,revision:draft.revision,requestId:'activity-sets'});
  const extra=await write(0,{exerciseId:squat,weight:86,sets:3,completedSets:2});
  for (const [i,values] of [[-6,{sleep:7.4,weight:74.8}],[-5,{weight:74.5}],[-4,{sleep:0}],
    [-3,{sleep:6.8,weight:73.3}],[-2,{sleep:7.1,weight:74.1}],[0,{sleep:7.7,weight:73.9,sleepQuality:8,fatigue:3}]]) {
    await request('metrics','POST',{...values,date:date(i)});
  }
  await request('daily-task?date='+date(-5),'PUT',{task:'training',clock:'15:10',status:'done'});
  await request('diary/review-video','POST',{date:today,id:'fixture-video',
    clip:{name:'平板卧推',duration:10,view:'侧面',sampleSeconds:.1,marks:[],
      reps:[{start:1,bottom:2,rise:2.3,end:3},{start:4,bottom:5.3,rise:5.4,end:7}]}});
  await send('Page.reload');
  await stable();
  await see('[data-at-op=review]');
  assert.equal(await selected(),today);
  assert.equal(await js("document.querySelectorAll('[data-at-record]').length"),8);
  assert.match(await inner('.at-detail'),/9\s*\/\s*11 组/);
  assert.match(await inner('.at-detail'),/2,335 公斤/);
  assert.match(await inner('.at-video'),/视频中 2 次 · 日记已完成 7 组 · 同日匹配，组序待核对/);
  assert.equal(await js("document.querySelectorAll('.at-sleep .at-point').length"),5);
  assert.equal(await js("document.querySelectorAll('.at-weight .at-point').length"),5);
  assert.equal(await js("document.querySelector('.at-lane.at-sleep path').getAttribute('d').split('M').length-1"),3);
  assert.equal(await js("document.querySelectorAll('.at-lane.at-volume .at-zero').length"),1);
  assert.equal(await js("document.querySelectorAll('.at-lane.at-volume .at-missing').length"),1);
  await click('[data-at-record]:nth-child(5)');
  assert.match(await inner('.at-compare'),/75 至 80 公斤/);
  assert.match(await inner('.at-compare'),/\+2\.5 公斤/);
  await js("document.querySelector('[data-at-record]:nth-child(5)').focus()");
  await keys('ArrowDown');
  assert.equal(await js("document.querySelector('[data-at-record]:nth-child(6)').getAttribute('aria-pressed')"),'true');
  assert.doesNotMatch(await inner('.at-compare'),/75 至 80 公斤/);
  await keys('ArrowUp');
  assert.match(await inner('.at-compare'),/75 至 80 公斤/);

  await js(`(()=>{
    window.shareCopies=[];
    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async v=>window.shareCopies.push(v)}});
    const create=URL.createObjectURL.bind(URL);
    URL.createObjectURL=value=>{window.shareFile=value;return create(value)};
    HTMLAnchorElement.prototype.click=function(){window.shareName=this.download};
  })()`);
  await op('share');
  const ready=async()=>see('.bs-dialog [data-share-copy]:not(:disabled)');
  await ready();
  const cardText=()=>js("document.querySelector('.bs-card .sr-only')?.textContent");
  const privateDetails=/体重|深蹲|睡眠|视频|时间|餐|疲劳|强度|训练量|2,335|73\.9|https:|fixture/;
  assert.match(await cardText(),/平板卧推[\s\S]*72\.5 公斤 → 本次 75 公斤 · \+2\.5 公斤/);
  assert.doesNotMatch(await cardText(),privateDetails);
  await language('单组负重卡');await shot('one-set-390');
  await view(1220,850);await shot('one-set');
  await click('[data-share-copy]');
  const copied=()=>js("window.shareCopies.at(-1)");
  assert.equal(await copied(),'BT '+await cardText());
  await click('[data-share-download]');
  assert.equal(await js('window.shareName'),'步时-分享卡.png');
  const png=await js(`(async()=>{
    const data=new DataView(await window.shareFile.arrayBuffer()),chunks=[];
    for(let i=8;i+12<=data.byteLength;i+=data.getUint32(i)+12)chunks.push(String.fromCharCode(...new Uint8Array(data.buffer,i+4,4)));
    return [...new Set(chunks)]
  })()`);
  assert.ok(png.includes('IDAT')&&png.includes('IEND'));
  assert.ok(!png.some(k=>/^(tEXt|zTXt|iTXt|eXIf|tIME)$/.test(k)));
  await click('dialog [value=movement]');await ready();
  assert.equal(await js("document.querySelector('dialog [value=icon]').disabled"),true);
  await click('dialog [value=comparison]');await ready();
  await click('[data-public-link]');await ready();await click('[data-share-copy]');
  assert.doesNotMatch(await copied(),/卧推|上次|72\.5|2\.5 公斤|日记|体重|深蹲/);
  assert.ok((await copied()).endsWith('https://github.com/ByTime-lab/by-time'));
  await click('.bs-dialog [data-close]');
  await op('share');await ready();
  assert.equal(await js("document.querySelector('[data-public-link]').checked"),false);
  await js("window.dispatchEvent(new Event('bytime-diary-update'))");
  assert.equal(await js("!!document.querySelector('.bs-card canvas')"),false);
  await click('dialog [value=icon]');
  assert.equal(await js("document.querySelector('[data-share-download]').disabled"),true);
  await click('.bs-dialog [data-close]');
  assert.equal(await js('shareCopies.length'),2);
  await view(390,844);
  for(const [width,height] of [[360,800],[390,844],[1280,850],[1440,900]]) {
    await view(width,height);
    for (const theme of ['dark','light']) {
      await js(`document.documentElement.dataset.theme='${theme}'`);
      for (const span of [7,28]) {
        await click(`[data-at-span="${span}"]`);
        await wait(()=>js(`document.querySelectorAll('[data-at-day]').length===${span} && !document.querySelector('.at-card[aria-busy]')`),'切换跨度');
        await sleep(45);
        const label=`训练与恢复 ${width} ${theme} ${span}`;
        await language(label);
        const issues=await js(`(()=>{
          const bad=[];
          for (const el of document.querySelectorAll('.at-card,.at-main,.at-graph,.at-detail,.at-head,.at-facts,.at-summary,.at-move,.at-sets,.at-facts strong')) {
            if (el.scrollWidth>el.clientWidth+1) bad.push(el.className);
          }
          for (const b of document.querySelectorAll('.at-card button:enabled,.at-card select')) {
            if (!b.getClientRects().length) continue;
            b.scrollIntoView({block:'center',inline:'center',behavior:'instant'});
            const box=b.getBoundingClientRect(), hit=document.elementFromPoint(box.x+box.width/2, box.y+box.height/2);
            if(!b.contains(hit)||box.left<0||box.right>innerWidth+1) bad.push(b.getAttribute('aria-label')||b.textContent);
          }
          document.querySelector('[data-at-record][aria-pressed=true]').scrollIntoView({block:'center',behavior:'instant'});
          document.querySelector('.at-card').scrollIntoView({block:'center',behavior:'instant'});
          return bad;
        })()`);
        assert.deepEqual(issues,[],label);
        if (width>=1280) {
          assert.equal(await js("document.querySelector('.at-scroll').scrollWidth===document.querySelector('.at-scroll').clientWidth"),true,label+' 未完整展示区间');
        }
        if (span===7 && ((width===390&&theme==='dark') || (width===1280&&theme==='light'))
            || span===28 && width===1440 && theme==='dark') {
          await shot('activity-'+width+'-'+theme);
        }
      }
    }
  }
  await click('[data-at-span="7"]'); await stable();
  await view(360,800);
  await js(`document.querySelector('${active}').focus()`);
  await keys('ArrowLeft');
  assert.equal(await selected(),date(-1));
  assert.match(await inner('.at-detail'),/未成功/);
  assert.doesNotMatch(await inner('.at-detail'),/视频分析/);
  await keys('Home'); assert.equal(await selected(),date(-6));
  await keys('ArrowRight'); assert.equal(await selected(),date(-5));
  assert.match(await inner('.at-detail'),/15:10 · 手动标记 · 已完成/);
  assert.match(await inner('.at-detail'),/当天没有训练组次/);
  await keys('ArrowRight'); assert.match(await inner('.at-detail'),/0 小时/);
  await keys('ArrowRight'); assert.match(await inner('.at-detail'),/负重未知/);
  assert.equal(await js("!!document.querySelector('[data-at-op=share]')"),false);
  await keys('ArrowRight'); assert.match(await inner('.at-detail'),/0 公斤/);
  await op('share');await ready();
  assert.doesNotMatch(await cardText(),/纪录|上次|持平|单组对照/);
  assert.match(await cardText(),/本次 0 公斤/);
  await js("Object.defineProperty(navigator,'clipboard',{configurable:true,value:undefined});true");
  await click('[data-share-copy]');
  assert.equal(await js("document.querySelector('.bs-actions textarea').value"),'BT '+await cardText());
  await click('.bs-dialog [data-close]');
  await js(`document.querySelector('${active}').focus()`);
  await keys('End'); assert.equal(await selected(),today);
  await click('[data-at-record]:nth-child(5)');
  await op('compare');
  await wait(async()=>await selected()===date(-11),'跳至同次数上次实绩');
  assert.equal(await js("Number(document.querySelector('[data-at-record][aria-pressed=true]').dataset.atRecord)"),compare.id);
  await op('today');await stable();assert.equal(await selected(),today);
  await op('earlier');await stable();assert.equal(await selected(),date(-7));
  await op('prev');await see('.at-timing summary');await click('.at-timing summary');
  assert.match(await inner('.at-timing'),/下蹲 1\.2 秒 · 停顿 — · 起身 0\.9 秒/);
  assert.match(await inner('.at-timing'),/停顿 0 秒/);
  await op('later');await stable();assert.equal(await selected(),today);
  await op('calendar');
  await fill('[data-at-calendar]',date(-11));await click('.at-calendar button');
  await stable();assert.equal(await selected(),date(-11));
  await op('today');await stable();assert.equal(await selected(),today);
  await op('review');await see('.rv-clip');await click('.rv-clip summary');
  const bottom='.rv-clip button[data-rv-at="5.3"]';
  await see(bottom);
  assert.match(await inner(bottom),/最低点\s+5\.30 秒/);
  assert.equal(await js(`document.querySelector('${bottom}').getAttribute('aria-label')`),'回看第 2 次最低点 5.30 秒');
  assert.match(await inner('.rv-clip'),/推起/);
  await click('dialog [data-close]'); await sleep(120);await stable();
  await fill('[data-at-move]','1');
  assert.match(await inner('.at-detail'),/86 公斤/);
  assert.equal(await js("Number(document.querySelector('[data-at-record]').dataset.atRecord)"),extra.id);
  await op('workout'); await see('dialog [data-workout-set] [data-set-field=weight]');
  await fill('dialog [data-workout-set] [data-set-field=weight]','88');
  await submit();
  await shown('.at-detail','2,345 公斤');
  await op('metric');await see('dialog [name=sleep]');
  await fill('dialog [name=sleep]','6.5');await fill('dialog [name=weight]','74.2');
  await submit();
  await shown('.at-detail','74.2 公斤');
  assert.match(await inner('.at-detail'),/6\.5 小时/);
  await op('prev');
  await op('metric');await see('dialog [name=date]');
  assert.equal(await js("document.querySelector('dialog [name=date]').value"),date(-1));
  await fill('dialog [name=weight]','74.7');await submit();
  await shown('.at-detail','74.7 公斤');assert.equal(await selected(),date(-1));
  await op('diary');await wait(()=>js("location.hash==='#training'"),'跳至训练日记');
  await see(`[data-bt-day="${date(-1)}"][aria-pressed=true]`);
  // Calendar, daily review and the activity view share measured vs missing loads.
  const loadBar=day=>`[data-bt-plot="volume"] [data-bt-chart-day="${day}"]`;
  if(date(-1).slice(0,7)!==date(-3).slice(0,7))await click('[data-bt-month-shift="-1"]');
  await see(loadBar(date(-3))+' .is-unknown');
  await click(loadBar(date(-3)));
  await shown('.bt-selected-day .bt-numbers','2 组未填负重');
  assert.doesNotMatch(await inner('.bt-selected-day .bt-numbers'),/0\s*公斤/);
  assert.equal(await js("document.activeElement?.classList.contains('bt-selected-day')"),true);
  await click('.bt-selected-day [data-journal-route=nutrition]');
  await shown('.nut-details .nut-linked-training','2 组未填负重');
  assert.doesNotMatch(await inner('.nut-details .nut-linked-training'),/0\s*公斤/);
  await click('.nut-details [data-journal-route=training]');
  await shown('.bt-selected-day .bt-numbers','2 组未填负重');
  await click('.bt-selected-day [data-bt=review]');
  await shown('dialog .bt-review-stats','2 组未填负重');
  await js("document.querySelector('dialog[open]').close()");
  if(date(-3).slice(0,7)!==date(-2).slice(0,7))await click('[data-bt-month-shift="1"]');
  await see(loadBar(date(-2))+' .is-zero');
  await click(loadBar(date(-2)));
  assert.match(await inner('.bt-selected-day .bt-numbers'),/0\s*公斤/);
  assert.doesNotMatch(await inner('.bt-selected-day .bt-numbers'),/未填负重/);
  await click('.bt-selected-day [data-journal-route=nutrition]');
  await shown('.nut-details .nut-linked-training','负重训练量 0 公斤');
  await click('.nut-details [data-journal-route=training]');
  await see(`[data-bt-day="${date(-2)}"][aria-pressed=true]`);
  if(date(-2).slice(0,7)!==date(-1).slice(0,7))await click('[data-bt-month-shift="1"]');
  await click('[data-bt-day="'+date(-1)+'"]');
  await js("location.hash='#insights'");await stable();
  assert.equal(await selected(),date(-1));
  // Another window modifies a measurement after the card was rendered.
  await assert.rejects(request('metrics','POST',{date:date(-1),weight:74.1}),/记录已变化/);
  const fresh=await request('state');
  const prior=fresh.metrics.find(m=>m.date===date(-1));
  assert.equal(prior.weight,74.7);
  await request('metrics/change','POST',{method:'PUT',rec:prior.id,data:{
    date:prior.date,metricIdentity:prior.metricIdentity,metricVersion:prior.metricVersion,
    journalVersion:fresh.journalVersion,before:{weight:prior.weight},changes:{weight:74.1}
  }});
  await op('metric');
  await shown('.at-detail','74.1 公斤');
  assert.equal(await js("!!document.querySelector('dialog[open]')"),false);
  await op('metric');await see('dialog [name=weight]');
  assert.equal(await js("document.querySelector('dialog [name=weight]').value"),'74.1');
  await click('dialog [data-close]');
  // A failed local read cannot fall back to demo data.
  await send('Network.setBlockedURLs',{urls:['*/api/activity-trends?*']});
  await op('earlier');await see('[data-at-op=retry]');
  assert.doesNotMatch(await inner('.at-card'),/演示数据|74\.1/);
  await send('Network.setBlockedURLs',{urls:[]});
  await op('retry');await stable();assert.equal(await selected(),date(-7));
  // Delay an actual local read. A stale successful response must never
  // replace the most recently selected period, even if it returns last.
  await js(`(()=>{
    const fetchActual=window.fetch;
    let resume;
    const delayed=new Promise(ok=>resume=ok);
    window.fetch=async function(input,...args) {
      const result=await fetchActual(input,...args);
      if(String(input).includes('activity-trends?days=28')) await delayed;
      return result;
    };
    window.releaseActivity=()=>{window.fetch=fetchActual;resume();delete window.releaseActivity};
  })()`);
  await click('[data-at-span="28"]');
  await op('today');await stable();assert.equal(await selected(),today);
  await js("window.releaseActivity()");await sleep(140);
  assert.equal(await js("document.querySelectorAll('[data-at-day]').length"),7);
  assert.equal(await selected(),today);
  await op('earlier');await stable();
  // Switching profiles while viewing a historical date must discard the
  // previous period, selection, editable IDs and review controls.
  await js("location.hash='#profile'");await see('[data-fx=switch-mode]');
  await click('[data-fx=switch-mode]');
  await wait(()=>js("document.querySelector('#identity-mode').textContent.includes('演示')"),'切至演示');
  await js("location.hash='#insights'");await stable();
  assert.equal(await selected(),today);
  assert.match(await inner('.at-card'),/演示数据/);
  assert.equal(await js("!!document.querySelector('[data-at-op=review]')"),false);
  assert.equal(await js("document.querySelectorAll('.at-card').length"),1);
  await click('[data-at-span="28"]');await stable();
  await view(1440,900);await sleep(80);
  await view(360,800);await sleep(80);
  assert.equal(await js(`(()=>{
    const b=document.querySelector('${active}').getBoundingClientRect(), p=document.querySelector('.at-scroll').getBoundingClientRect();
    return p.left<=b.left+1 && p.right>=b.right-1;
  })()`),true,'窄屏保留日期可见');
  await language('演示训练与恢复');
  console.log('通过 训练与恢复同日对齐、任务和实绩分离、历史同剂量、视频最低点、组次与身体修改、双主题和键盘检查。');
});
