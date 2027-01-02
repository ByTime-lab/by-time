import assert from 'node:assert/strict';
import { execFile, spawn } from 'node:child_process';
import { once } from 'node:events';
import { cp, mkdir, mkdtemp, readdir, realpath, rm } from 'node:fs/promises';
import { createServer } from 'node:net';
import { basename, dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const project = await realpath(fileURLToPath(new URL('../', import.meta.url)));
const source = process.argv[2] === '--source';
const demoChat = process.argv[3] === '--training-demo';
const previewChat = process.argv[3] === '--training-preview';
const artifacts = join(project, '.cache', 'desktop-tests');
const app = resolve(process.argv[2] ?? join(project, '.cache', 'desktop-release', 'ByTime', 'ByTime.exe'));
const helper = fileURLToPath(new URL('./desktop_win32.py', import.meta.url));
const run = promisify(execFile);
const sleep = ms => new Promise(done => setTimeout(done, ms));
const fetchLocal = (url, options) => fetch(url, { signal: AbortSignal.timeout(3000), ...options });

assert.equal(process.platform, 'win32', '桌面窗口验证需要 Windows。');
await mkdir(artifacts, { recursive: true });
assert.equal(await realpath(artifacts), artifacts, '桌面测试缓存必须位于项目目录内。');
const fixture = await mkdtemp(join(artifacts, 'webview '));
const database = join(fixture, 'database', 'demo.sqlite3');
const portable = join(fixture,'ByTime','ByTime.exe');
const cache = join(fixture, 'cache');
const temporary = join(cache, 'desktop-tmp');
await mkdir(temporary, { recursive: true });
const environment = { ...process.env, TMP: temporary, TEMP: temporary, TMPDIR: temporary,
  BYTIME_NOTIFICATION_TEST:'isolated' };
const day = new Date().toLocaleDateString('sv-SE');

async function freePort() {
  const socket = createServer();
  socket.listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const port = socket.address().port;
  await new Promise((done, failed) => socket.close(error => error ? failed(error) : done()));
  return port;
}

async function waitFor(get, why, timeout = 20000) {
  const deadline = Date.now() + timeout;
  let last;
  do {
    try {
      const value = await get();
      if (value) return value;
    } catch (error) {
      last = error;
    }
    await sleep(200);
  } while (Date.now() < deadline);
  throw new Error(why, { cause: last });
}

const port = await freePort();
const url = `http://127.0.0.1:${port}/`;
let child;
let websocket;
let debugPort;

function command(method, params = {}) {
  const id = ++sequence;
  return new Promise((done, failed) => {
    const timer = setTimeout(() => {
      websocket.removeEventListener('message', receive);
      failed(new Error(`桌面操作超时。${method}`));
    }, 30000);
    function receive(message) {
      const reply = JSON.parse(message.data);
      if (reply.id !== id) return;
      clearTimeout(timer);
      websocket.removeEventListener('message', receive);
      if (reply.error) failed(new Error(reply.error.message));
      else done(reply.result);
    }
    websocket.addEventListener('message', receive);
    websocket.send(JSON.stringify({ id, method, params }));
  });
}
let sequence = 0;

async function evaluate(expression, awaitPromise = true) {
  const reply = await command('Runtime.evaluate', { expression, awaitPromise, returnByValue: true });
  if (reply.exceptionDetails) throw new Error(reply.exceptionDetails.exception?.description ?? reply.exceptionDetails.text);
  return reply.result.value;
}

async function openWindow() {
  debugPort = await freePort();
  const launcher=source?['-B',join(project,'desktop.py')]:[];
  const paths = demoChat ? ['--training-demo'] : previewChat?[]:['--db', database, '--cache-dir', cache];
  child = spawn(source?'python':previewChat?portable:app, [...launcher,'--port', String(port), ...paths], {
    cwd: fixture, windowsHide: true, stdio: 'ignore',
    env: { ...environment, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${debugPort}` },
  });
  let launchError;
  child.on('error', error => { launchError = error; });
  const endpoint = await waitFor(async () => {
    if (launchError) throw launchError;
    const response = await fetchLocal(`http://127.0.0.1:${debugPort}/json/list`);
    return (await response.json()).find(target => target.type === 'page' && target.url.startsWith(url));
  }, '未找到步时桌面窗口。').catch(async error=>{
    console.error('启动检查', {exit:child.exitCode,
      service:await fetchLocal(url).then(r=>r.status,()=>false),
      window:child.pid && await native('status',child.pid).catch(()=>null)});
    throw error;
  });
  websocket = new WebSocket(endpoint.webSocketDebuggerUrl);
  await once(websocket, 'open');
  await waitFor(() => evaluate('document.body?.innerText.includes("能量摄入")'), '窗口没有加载首页。');
}

async function native(operation, ...args) {
  const {stdout} = await run('python', ['-B', helper, operation, ...args.map(String)], {
    windowsHide: true, timeout: 8000, env: environment, cwd: fixture,
  });
  return JSON.parse(stdout);
}

async function hideWindow(operation, handle) {
  assert.equal(await native(operation, child.pid), true);
  await waitFor(async () => {
    const status = await native('status', child.pid);
    return status?.handle === handle && !status.visible;
  }, '最小化或关闭之后，窗口没有隐藏到托盘。', 5000);
  assert.equal((await fetchLocal(url)).ok, true, '隐藏到托盘后本机服务停止了。');
}

async function restoreWindow(handle) {
  assert.equal(await native('restore', child.pid), true);
  await waitFor(async () => {
    const status = await native('status', child.pid);
    return status?.handle === handle && status.visible && !status.minimized;
  }, '双击托盘图标后，原窗口没有恢复。', 5000);
}

async function trayCommand(operation, why) {
  // A popup can lose focus between starting the helper and finding the item.
  // Re-open only on a confirmed lookup miss, never on an ambiguous invoke error.
  const proc=child;
  for(let attempt=0;attempt<3;attempt++){
    assert.equal(proc.exitCode,null,'托盘操作前测试进程已退出，退出码 '+proc.exitCode);
    assert.equal(await native('menu',proc.pid),true,'未能打开测试实例的托盘菜单。');
    for(let lookup=0;lookup<2;lookup++){
      const invoked=await native(operation,proc.pid);
      if(invoked===true)return;
      assert.equal(invoked,false,'未找到测试实例的主窗口。');
    }
  }
  assert.fail(why);
}

async function quitWindow() {
  await trayCommand('quit','无法从桌面程序的托盘菜单选择退出。');
  await waitFor(() => child.exitCode !== null, '从托盘退出后进程仍然运行。', 8000);
  assert.equal(child.exitCode, 0);
  websocket.close();
  await assert.rejects(fetchLocal(url));
  // The Edge runtime can outlive the host briefly and retain the previous
  // WebView profile. Wait for its own endpoint to release before relaunch.
  await waitFor(()=>fetchLocal(`http://127.0.0.1:${debugPort}/json/list`).then(()=>false,()=>true),
      '上次窗口的 WebView2 仍在运行',8000);
}

try {
  if(!source)assert.equal(await native('icon', app, join(project, 'frontend', 'brand.ico')), true);
  if (previewChat) {
    const { trainingPreview } = await import('./desktop_training_chat.mjs');
    await mkdir(dirname(portable));
    await cp(app,portable,{force:false,errorOnExist:true});
    await cp(join(dirname(app),'_internal'),join(dirname(portable),'_internal'),
        {recursive:true,force:false,errorOnExist:true});
    environment.BYTIME_DB=database;
    await trainingPreview({project, openWindow, quitWindow, command, evaluate, waitFor});
    await assert.rejects(realpath(database),{code:'ENOENT'});
    await realpath(join(dirname(portable),'TestProfile','database','training.sqlite3'));
  } else if (process.argv[3] === '--lift-report') {
    const { liftReport } = await import('./desktop_lift_report.mjs');
    await liftReport({project, fixture, openWindow, quitWindow, command, evaluate, waitFor,
      cancelConsent:()=>native('cancel-lift-consent', child.pid),
      cancelSetConsent:()=>native('cancel-set-consent', child.pid)});
  } else if (demoChat) {
    const { trainingDemo } = await import('./desktop_training_chat.mjs');
    await trainingDemo({project, openWindow, quitWindow, command, evaluate, waitFor});
  } else if (process.argv[3] === '--training-chat') {
    const { trainingChat } = await import('./desktop_training_chat.mjs');
    await trainingChat({ project, fixture, day, url, run, environment, openWindow, quitWindow,
      waitFor, command, evaluate, sleep, live: process.argv[4] === '--live-once' });
  } else {
  await openWindow();
  const nativeWindow = await waitFor(() => native('status', child.pid), '未找到步时原生窗口。');
  assert.equal(nativeWindow.icon, true, '原生窗口缺少图标。');
  const pet = await waitFor(async()=>{const v=await native('pet',child.pid);return v?.visible&&v},'透明桌宠未显示。',9000);
  assert.deepEqual(pet,{visible:true,topmost:true,layered:true});
  await evaluate(`document.querySelector('[data-intro-experience="experienced"]')?.click()`);
  const shortcut = action=>evaluate(`window.dispatchEvent(new CustomEvent('bytime-pet-open',{detail:${JSON.stringify(action)}}))`);
  await shortcut('growth');
  await waitFor(()=>evaluate('!!document.querySelector(".step-dialog[open]")'),'桌宠未打开成长记录。');
  await evaluate(`document.querySelector('[data-step-style="ponytail"]').click()`);
  assert.equal(await evaluate(`document.querySelector('[data-step-style="ponytail"]').getAttribute('aria-pressed')`),'true');
  assert.equal(await evaluate(`(()=>{const b=document.querySelector('[data-step-play]');b.click();return b.dataset.active})()`),'1');
  await waitFor(()=>evaluate(`!document.querySelector('[data-step-play]').dataset.active`),'运动员未结束弯举。');
  await shortcut('meal');
  assert.equal(await evaluate('document.querySelectorAll("dialog[open]").length'),1,'桌宠不应打开重复窗口。');
  assert.equal(await evaluate('!!document.querySelector(".step-dialog[open]")'),true);
  await evaluate('document.querySelector(".step-dialog [data-close]").click()');
  await evaluate(`document.querySelector('[data-step-toggle]').click()`);
  await waitFor(async()=>!(await native('pet',child.pid))?.visible,'收起桌宠失败。',5000);
  await trayCommand('summon','无法从托盘召唤。');
  await waitFor(()=>evaluate(`document.querySelector('[data-step-toggle]').textContent==='收起桌宠'`),'桌宠状态未同步。');
  const coaching = await evaluate(`(async () => {
    const paths = ['/next-meal.js', '/next-training.js', '/api/next-meal?mode=demo', '/api/next-training?mode=demo'];
    return Promise.all(paths.map(async path => {
      const reply = await fetch(path);
      return { path, status: reply.status, mime: reply.headers.get('content-type') };
    }));
  })()`);
  assert.ok(coaching.every(part => part.status === 200), JSON.stringify(coaching));
  const planner = await evaluate(`(async () => {
    const base = '/api/training-planner';
    const query = '?mode=demo';
    const saved = await (await fetch(base + query)).json();
    const preview = await fetch(base + '/preview' + query, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({...saved.settings, split: 'custom', customDays: [['chest']],
        goal: 'max-strength', specialtyExerciseId: null}),
    });
    if (!preview.ok) throw new Error(await preview.text());
    const draft = (await preview.json()).draft;
    const after = await (await fetch(base + query)).json();
    return {parts: draft.days[0]?.bodyPartIds, role: draft.workouts[0]?.role,
      saved: JSON.stringify(saved.settings) === JSON.stringify(after.settings)};
  })()`);
  assert.deepEqual(planner, {parts: ['chest'], role: '主项', saved: true});
  const mealReference = await evaluate(`(async () => {
    const reply = await fetch('/api/next-meal?mode=personal');
    if (!reply.ok) throw new Error(await reply.text());
    const {suggestions} = await reply.json();
    return suggestions.find(dish => dish.macroShares && dish.micronutrients?.sources.length)?.micronutrients.sources[0];
  })()`);
  assert.match(mealReference?.nutrients[0]?.sourceUrl ?? '', /^https:\/\/fdc\.nal\.usda\.gov\/food-details\//);
  await shortcut('meal');
  await waitFor(() => evaluate(`!!document.querySelector('dialog [data-nm-reference]')`), '桌面窗口没有加载下一餐模式。');
  await evaluate(`document.querySelector('dialog [data-nm-reference]').click()`);
  const library = await waitFor(() => evaluate(`document.querySelector('dialog .diet-patterns')?.textContent`),
    '桌面窗口未能读取本机饮食模式。');
  assert.match(library, /地中海膳食/);
  assert.match(library, /生酮膳食/);
  assert.match(await evaluate(`document.querySelector('dialog.diet-reference-dialog').textContent`), /不构成正式/);
  await evaluate(`document.querySelector('dialog.diet-reference-dialog [data-close]').click()`);
  await shortcut('training');
  await waitFor(() => evaluate(`!!document.querySelector('dialog [data-next-training-ready]')`),
    '桌面窗口没有加载下一练。');
  const recognizedConditions = await evaluate(`(async () => {
    const response = await fetch('/api/next-training/parse?mode=personal', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({text: '训练30分钟，疲劳7级'}),
    });
    if (!response.ok) throw new Error(await response.text());
    const {preferences} = await response.json();
    return {minutes: preferences.minutes, fatigue: preferences.fatigue};
  })()`);
  assert.deepEqual(recognizedConditions, {minutes: 30, fatigue: 7}, '桌面包未加载训练文字识别。');
  await evaluate(`document.querySelector('dialog.nt-dialog [data-close]').click()`);
  await evaluate(`location.hash = 'training'`);
  await waitFor(() => evaluate(`document.querySelectorAll('.bt-page .bh-card svg').length === 4
    && !!document.querySelector('.bt-page [data-bh-metric="volume"]')
    && !!document.querySelector('.bt-page [data-bh-metric="load"]')`),
    '桌面训练页没有显示训练量与近期肌肉负担两张热图。');
  const recognized = await evaluate(`(async () => {
    const {FilesetResolver, PoseLandmarker} = await import('/vendor/pose/vision_bundle.mjs');
    const files = await FilesetResolver.forVisionTasks('/vendor/pose/wasm');
    const pose = await PoseLandmarker.createFromOptions(files, {
      baseOptions: { modelAssetPath: '/vendor/pose/pose_landmarker_lite.task', delegate: 'CPU' },
      runningMode: 'VIDEO', numPoses: 1,
    });
    try {
      const frame = document.createElement('canvas');
      frame.width = frame.height = 80;
      return Array.isArray(pose.detectForVideo(frame, 0).landmarks);
    } finally { pose.close(); }
  })()`);
  assert.equal(recognized, true, '桌面窗口未能加载本机姿态模型。');
  await evaluate(`(async () => {
    localStorage.setItem('bytime-theme', 'light');
    const result = await fetch('/api/meals?mode=personal', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({date: ${JSON.stringify(day)}, name: '午餐', dishes: [{name: '桌面试餐'}]}),
    });
    if (!result.ok) throw new Error(await result.text());
  })()`);
  const archive = await evaluate(`(async () => {
    const reply = await fetch('/api/meal-photos/archive?mode=personal');
    const signature = [...new Uint8Array(await reply.arrayBuffer()).slice(0, 4)];
    return {signature, mime: reply.headers.get('content-type')};
  })()`);
  assert.deepEqual(archive, { signature: [80, 75, 3, 4], mime: 'application/zip' });
  const photos = await evaluate(`(async () => {
    const date = ${JSON.stringify(day)};
    const range = 'mode=personal&from=' + date + '&to=' + date;
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 16;
    const jpeg = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg'));
    const saved = await fetch('/api/fitness-photos?mode=personal&date=' + date, {
      method: 'POST', headers: {'Content-Type': 'image/jpeg'}, body: jpeg,
    });
    if (!saved.ok) throw new Error(await saved.text());
    const gallery = await (await fetch('/api/fitness-photos?' + range)).json();
    const bundle = await fetch('/api/fitness-photos/archive?' + range);
    return {count: gallery.items.length, date: gallery.items[0]?.date,
      mime: bundle.headers.get('content-type'), galleryScript: typeof window.ByTimePhotoGallery?.open};
  })()`);
  assert.deepEqual(photos, {count: 1, date: day, mime: 'application/zip', galleryScript: 'function'});
  const session = await evaluate(`(async () => {
    const date = ${JSON.stringify(day)}, exerciseId = 1;
    const query = new URLSearchParams({mode:'personal', date, exerciseId});
    const preview = await (await fetch('/api/workout-sets?' + query)).json();
    const result = await fetch('/api/workout-sets?mode=personal', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({date, exerciseId, revision: preview.revision,
        rows: [20, 60, 60].map(weight => ({weight, reps: 5, done: true}))}),
    });
    if (!result.ok) throw new Error(await result.text());
    const records = await (await fetch('/api/workouts?' + query)).json();
    return records.items.map(row => [row.weight, row.phase, row.volume, row.setIndex]);
  })()`);
  assert.deepEqual(session, [[20, 'warmup', 0, 1], [60, 'work', 300, 2], [60, 'work', 300, 3]]);
  const workoutView = await evaluate(`(async () => {
    const date = ${JSON.stringify(day)};
    const suffix = '?mode=personal&date=' + date;
    const chart = await (await fetch('/api/body-heatmap' + suffix + '&exercise=1')).json();
    const report = await (await fetch('/api/report?mode=personal&from=' + date + '&to=' + date)).json();
    const card = window.ByTimeShareCard.make(report,['training'],'day',new Set([1]));
    return [chart.anatomy.length,chart.actions[1].work,chart.actions[1].warmup,
      chart.anatomy.find(m=>m.id==='vastus-intermedius').equivalentSets,
      card.canvas.width,card.canvas.height,report.summary.workoutCount,report.summary.sets];
  })()`);
  assert.deepEqual(workoutView,[61,2,1,2,1080,1440,1,3],'桌面热图与单页训练卡统计不符。');
  const importCheck = await evaluate(`(async () => {
    const post = async (path, body) => {
      const r = await fetch('/api/workout-import/'+path+'?mode=personal', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
      });
      if(!r.ok) throw new Error(await r.text());
      return r.json();
    };
    const text = ['肩袖外旋 2×12','平板卧推','15公斤×8','顶单','55–60公斤×1（主观强度7–8）',
                  '回退组','40公斤 2×6','测试绳索拉举 2×12'].join('\\n');
    const preview=await post('preview',{kind:'plan',text});
    const unknown=preview.rows.at(-1);
    if(unknown.exerciseId) throw new Error('未知动作被错误匹配');
    unknown.newExercise={name:unknown.name, confirm:true, kind:'力量', bodyPart:'肩部', equipment:'拉力器'};
    await post('apply',{kind:'plan',date:${JSON.stringify(day)},confirm:true,rows:preview.rows,individualSets:true});
    const state=await (await fetch('/api/state?mode=personal')).json();
    const records=state.workouts.filter(w=>w.exerciseId!==1);
    return [records.length, new Set(records.map(w=>w.setGroup)).size,
            records[0].name, records[1].phase, records[2].name, records[2].setIndex,
            records[3].targets.weight, records[4].setRole, records.at(-1).name, records.every(w=>!w.done&&!w.volume)];
  })()`);
  assert.deepEqual(importCheck,[8,3,'肩袖外旋','warmup','平板卧推',1,[55,60],'backoff','测试绳索拉举',true]);
  assert.deepEqual(await evaluate(`(async()=>{
    const page=await fetch('/diary.html');
    const response=await fetch('/api/diary/status?mode=personal',{method:'POST',
      headers:{'Content-Type':'application/json','X-ByTime':'diary'},body:'{}'});
    const status=await response.json();
    return [typeof window.pywebview.api.open_private_diary,typeof window.pywebview.api.auto_diary,
            typeof window.ByTimeAutoDiary?.open,page.ok,(await page.text()).includes('本次同步'),
            status.protocol,status.connection,status.pending.length];
  })()`),['function','function','function',true,true,'bytime/1',null,0],'桌面日记同步入口未安装或未隔离。');
  const reviewCheck=await evaluate(`(async()=>{
    const canvas=document.createElement('canvas');
    canvas.width=120;canvas.height=120;
    const g=canvas.getContext('2d');
    g.fillStyle='#323821';g.fillRect(0,0,120,120);
    const result=await window.ByTimeFoodReview.classify(canvas);
    const response=await fetch('/api/meals/photo-draft?mode=personal',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({name:'红烧牛肉',grams:180,basis:'weighed'})});
    const draft=await response.json();
    const review=await window.ByTimeReviews.post('reviews',{date:${JSON.stringify(day)}});
    const personal={mode:'personal'};
    const has=(kind,button)=>window.ByTimeReviews.tools(personal,review.date,kind).includes(button);
    return [typeof window.ByTimeBench?.open,typeof window.ByTimeSquat?.inspectVideo,
      has('work','bench-video'),has('meal','photo-review'),has('meal','day-reviews'),
      result.length>0, response.ok&&draft.totals.kcal>0, draft.draft.weightBasis,
      review.items.length,review.targets.work.length];
  })()`);
  assert.deepEqual(reviewCheck,['function','function',true,true,true,true,true,'weighed',0,3],
                   '桌面包未带齐本机视觉模型、复盘与分析入口，或未隔离计划和实做。');
  // Fail closed on older builds. Never ask Windows to display a real notification.
  assert.equal(await evaluate(`window.pywebview.api.reminder_profile('capability')`),'isolated',
               '此版本未隔离托盘通知，停止测试。');
  assert.equal(await evaluate(`window.pywebview.api.reminder_profile('personal')`),true,'桌面提醒未连接本机档案。');
  assert.equal(await evaluate(`window.pywebview.api.reminder_profile('personal-status')`),'isolated',
               '只读检查未确认测试提醒通道。');
  await hideWindow('minimize', nativeWindow.handle);
  const agendaUrl=url+'api/schedule?mode=personal';
  const setAgenda=async body=>{
    const view=await fetchLocal(agendaUrl);
    assert.equal(view.status,200);
    const {revision}=await view.json();
    assert.ok(revision);
    const r=await fetchLocal(agendaUrl,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({...body,revision})});
    assert.equal(r.status,200,await r.text());
  };
  const trigger=new Date(),clock=trigger.toTimeString().slice(0,5);
  const expectedAt=trigger.toLocaleDateString('sv-SE')+'T'+clock;
  await setAgenda({notifyMeal:true,breakfast:clock,lunch:clock<'12:00'?'14:00':'09:00',dinner:clock<'12:00'?'17:00':'10:00',quietFrom:'00:00',quietTo:'00:00'});
  // Remember only test-channel states, never desktop logs or request contents.
  // A later connection error must not conceal an earlier process exit.
  const deadline=Date.now()+35000;
  const observed=new Set();
  for(;;){
    assert.equal(child.exitCode,null,'等待托盘提醒时测试进程退出，退出码 '+child.exitCode);
    assert.equal(child.signalCode,null,'等待托盘提醒时测试进程收到终止信号。');
    try{
      const response=await fetchLocal(agendaUrl);
      if(!response.ok)observed.add('请求失败 '+response.status);
      else{
        const {events}=await response.json();
        const event=events.find(e=>e.task==='breakfast'&&e.at===expectedAt);
        if(event?.status==='accepted'&&event.channel==='test'&&event.attempts===1)break;
        observed.add(!event?'无当天提醒':event.attempts>1?'领取超过一次':
          event.status==='claimed'?'已领取':event.status==='scheduled'?'待领取':
          event.status==='failed'?'受理失败':'未受理');
      }
    }catch{observed.add('本机暂时无响应')}
    if(Date.now()>=deadline)assert.fail('最小化后托盘测试通道未受理提醒，观察到'+[...observed].join('、'));
    await sleep(400);
  }
  await setAgenda({notifyMeal:false});
  assert.equal((await native('pet',child.pid))?.visible,true,'最小化主窗口不应隐藏桌宠');
  await restoreWindow(nativeWindow.handle);
  await hideWindow('close', nativeWindow.handle);
  await restoreWindow(nativeWindow.handle);
  await hideWindow('close', nativeWindow.handle);
  assert.equal((await native('pet',child.pid))?.visible,true);
  await trayCommand('hide-pet','托盘收起桌宠失败。');
  await waitFor(async()=>!(await native('pet',child.pid))?.visible,'仍显示桌宠。');
  await quitWindow();
  assert.ok((await readdir(join(cache, 'desktop-webview'))).length, '桌面浏览器配置没有写到指定目录。');
  await openWindow();
  await waitFor(()=>evaluate(`document.querySelector('[data-step-toggle]')?.textContent==='显示桌宠'`),'重开后桌宠偏好丢失。');
  await shortcut('growth');
  await waitFor(()=>evaluate(`document.querySelector('[data-step-style="ponytail"]')?.getAttribute('aria-pressed')==='true'`),'重开后运动员造型丢失。');
  await evaluate('document.querySelector(".step-dialog [data-close]").click()');
  assert.equal(await evaluate('window.pywebview.api.pet_toggle(true)'),true);
  assert.equal((await native('pet',child.pid))?.visible,true);
  assert.equal(await evaluate("localStorage.getItem('bytime-theme')"), 'light');
  const persisted = await evaluate(`(async () => {
    const state = await (await fetch('/api/state?mode=personal')).json();
    return state.meals.some(meal => meal.dishNames.includes('桌面试餐')) &&
      state.exercises.some(e=>e.custom && e.name==='测试绳索拉举') &&
      state.workouts.some(w=>w.setRole==='top' && w.targets.weight[1]===60);
  })()`);
  assert.equal(persisted, true, '重新启动后没有读回餐食。');
  // Verify the shipped bridge on an isolated profile without touching the system clipboard.
  await evaluate(`localStorage.setItem('bytime-mode','personal');location.replace('/?check=browser#profile')`);
  await waitFor(()=>evaluate(`!!document.querySelector('[data-auto-row]:not([hidden]) button')`),'桌面版未显示自动同步。');
  await waitFor(()=>evaluate(`document.querySelector('[data-diary-status]')?.textContent==='开启自动同步'`),'缺少顶部同步入口。');
  // Confirm that a webview cannot start inference by itself. Blank synthetic
  // pixels never leave this disposable desktop or reach the account client.
  assert.equal(await evaluate(`typeof window.pywebview.api.estimate_meal_photo`),'function');
  assert.equal(await evaluate(`typeof window.pywebview.api.cancel_meal_photo`),'function');
  assert.equal(await evaluate(`typeof window.ByTimePlateAssistant?.attach`),'function');
  await evaluate(`(()=>{
    const offer={confirm:true,width:320,height:220,rgb:btoa(' '.repeat(320*220*3)),netGrams:320};
    window.pendingPlate=window.pywebview.api.estimate_meal_photo(offer,crypto.randomUUID());
  })()`);
  await waitFor(()=>native('cancel-meal-consent',child.pid),'没有弹出这次餐图的原生确认。');
  assert.match(await evaluate('window.pendingPlate.then(r=>r.error)'),/已取消/);
  await evaluate(`document.querySelector('[data-diary-status]').click()`);
  await waitFor(()=>evaluate(`!!document.querySelector('#ad-form [value=copy]')`),'未找到复制登录链接。');
  await evaluate(`(()=>{
    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{window.testInvitation=text}}});
    document.querySelector('#ad-form [name=origin]').value='https://synthetic.example.chatgpt.site';
    document.querySelector('#ad-form [value=copy]').click();
  })()`);
  await waitFor(()=>evaluate(`!!window.testInvitation`),'授权链接没有返回桌面窗口。');
  assert.equal(await evaluate(`window.testInvitation.startsWith('https://synthetic.example.chatgpt.site/sync/browser#${port}.')`),true);
  assert.equal(await evaluate(`document.body.innerText.includes(window.testInvitation)`),false);
  await evaluate(`document.querySelector('[data-ad=cancel]').click()`);
  await waitFor(()=>evaluate(`!!document.querySelector('#ad-form [value=copy]')`),'未能取消待确认的浏览器授权。');
  await quitWindow();
  console.log('桌面图标、独立透明桌宠、托盘及后台提醒、本机健身相册、逐组训练、饮食资料库、姿态模型及重开后的数据均验证成功。');
  }
} finally {
  websocket?.close();
  if (child?.exitCode === null) {
    child.kill();
    await Promise.race([once(child, 'exit'), sleep(3000)]);
  }
  if ((await realpath(fixture)) === fixture && dirname(fixture) === artifacts && basename(fixture).startsWith('webview ')) {
    await rm(fixture, { recursive: true, maxRetries: 8, retryDelay: 250 });
  }
}
