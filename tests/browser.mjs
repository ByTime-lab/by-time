// Run the real app in a new local browser profile, with a disposable database.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdtemp, readFile, realpath, rm, mkdir, writeFile } from 'node:fs/promises';
import { basename, dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'node:net';
import { once } from 'node:events';
import { get } from 'node:http';
const root = await realpath(resolve(dirname(fileURLToPath(import.meta.url)), '..'));
const sleep = ms => new Promise(ok => setTimeout(ok, ms));
const localJSON = url=>new Promise((ok,no)=>{const req=get(url,{agent:false,timeout:3000},r=>{
  let chunks='';r.setEncoding('utf8');r.on('data',s=>chunks+=s);
  r.on('end',()=>{try{if(r.statusCode!==200)throw Error(String(r.statusCode));ok(JSON.parse(chunks))}catch(e){no(e)}})});
  req.on('error',no);req.on('timeout',()=>req.destroy(Error('本机请求超时')))});
export async function runBrowser(suite,{onboarding=false,agentDemo=false}={}){
const testDir = join(root, 'test-results');
const browserPath = [process.env.BYTIME_BROWSER,
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/chromium','/usr/bin/google-chrome'].filter(Boolean).find(existsSync);
assert.ok(browserPath,'未找到浏览器。可通过 BYTIME_BROWSER 指定 Chrome 或 Edge 路径。');
const cacheRoot = join(root, '.cache');
const browserTempRoot = join(cacheRoot, 'test-browser');
for (const directory of [cacheRoot, browserTempRoot]) {
  await mkdir(directory, {recursive:true});
  assert.equal(await realpath(directory), directory, '测试缓存目录不能指向其他位置。');
}
const tmp = await mkdtemp(join(browserTempRoot, 'bytime-browser-'));
const childEnvironment = {...process.env, TMP:tmp, TEMP:tmp, TMPDIR:tmp};
const failLog = [];
const freePort = async () => {
  const server = createServer(); server.listen(0, '127.0.0.1'); await once(server,'listening');
  const port=server.address().port; await new Promise(ok=>server.close(ok)); return port;
};
const run = (exe,args) => {
  const child=spawn(exe,args,{cwd:root,env:childEnvironment,windowsHide:true,stdio:['ignore','ignore','pipe']});
  child.stderr.on('data',data=>{failLog.push(String(data));if(failLog.length>10)failLog.shift()});
  child.on('error',err=>failLog.push(String(err)));return child;
};
const wait = async (fn,reason,ms=15000) => {
  const end = Date.now()+ms;
  let error;
  while(Date.now()<end){try {const val=await fn(); if(val)return val;}catch(err){error=err}await sleep(100);}
  throw Error(reason+(error?' '+error.message:''));
};
let app, chrome, ws;
try {
  const port=await freePort(), url='http://127.0.0.1:'+port;
  app=run(process.env.BYTIME_PYTHON||'python',agentDemo
    ? ['scripts/agent_demo.py','--port',String(port),'--temporary-root',tmp]
    : ['server.py','--port',String(port),'--db',join(tmp,'test.sqlite3')]);
  await wait(async()=>app.exitCode===null && (await localJSON(url+'/api/state?mode=demo')).mode==='demo','应用启动失败');
  const userDir=join(tmp,'browser');
  chrome=run(browserPath,['--headless=new','--disable-gpu','--disable-extensions','--disable-background-networking',
    '--disable-component-update','--disable-sync','--no-first-run','--no-default-browser-check',
    '--remote-debugging-port=0','--remote-debugging-address=127.0.0.1','--lang=zh-CN',
    '--user-data-dir='+userDir,'about:blank']);
  const devPort=await wait(async()=>String(await readFile(join(userDir,'DevToolsActivePort'),'utf8')).split(/\r?\n/)[0],'浏览器调试端口未就绪');
  const targets=await localJSON('http://127.0.0.1:'+devPort+'/json/list');
  ws=new WebSocket(targets.find(x=>x.type==='page').webSocketDebuggerUrl);
  await new Promise((ok,no)=>{ws.onopen=ok;ws.onerror=no});
  let id=0,nextConfirm; const pending=new Map(), errors=[], outside=[];
  const confirmOnce=pattern=>{
    assert.ok(agentDemo&&!nextConfirm&&pattern instanceof RegExp,'只允许临时演示按文案确认一次');
    nextConfirm=pattern;
  };
  ws.onmessage=({data})=>{const msg=JSON.parse(data);
    if(msg.method==='Page.javascriptDialogOpening'&&nextConfirm){
      const accept=msg.params.type==='confirm'&&nextConfirm.test(msg.params.message);
      nextConfirm=undefined;
      if(!accept)errors.push('出现意外的确认弹窗，已取消');
      send('Page.handleJavaScriptDialog',{accept}).catch(()=>errors.push('浏览器未能处理确认'));
    }
    if(msg.id&&pending.has(msg.id)){const {ok,no,timer}=pending.get(msg.id);pending.delete(msg.id);clearTimeout(timer);
      msg.error?no(Error(msg.error.message)):ok(msg.result);}
    if(msg.method==='Network.requestWillBeSent'){const dest=msg.params.request?.url||'';if(/^https?:/.test(dest)&&new URL(dest).origin!==url)outside.push(new URL(dest).origin)}
    if(msg.method==='Runtime.exceptionThrown')errors.push(msg.params.exceptionDetails.exception?.description||msg.params.exceptionDetails.text);
  };
  const send=(method,params={})=>new Promise((ok,no)=>{const n=++id;
    const timer=setTimeout(()=>{pending.delete(n);no(Error('浏览器指令超时 '+method))},8000);
    pending.set(n,{ok,no,timer});ws.send(JSON.stringify({id:n,method,params}));});
  const js=async(expression)=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value};
  // A reload clears page-level download mocks. Never leave a synthetic diary,
  // photo or export in the user's default downloads directory.
  await send('Browser.setDownloadBehavior',{behavior:'deny'});
  await send('Network.enable');await send('Runtime.enable');await send('Page.enable');await send('Emulation.setLocaleOverride',{locale:'zh-CN'});
  if (!onboarding) {
    await send('Page.addScriptToEvaluateOnNewDocument',{source:`
      try {
        if (localStorage.getItem('bytime-training-intro-v1') === null) {
          localStorage.setItem('bytime-training-intro-v1', JSON.stringify({experience:'experienced',seen:false}));
        }
      } catch {}
    `});
  }
  const view=async(width,height)=>send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:width<700});
  const click=async(selector)=>{const q=JSON.stringify(selector);
    await wait(()=>js('Array.from(document.querySelectorAll('+q+')).some(e=>e.getClientRects().length&&!e.disabled)'),'未找到控件 '+selector);
    await js('Array.from(document.querySelectorAll('+q+')).find(e=>e.getClientRects().length&&!e.disabled).click()')};
  const language=async(label)=>{
    const info=await js(`(()=>{
      const shown=e=>e.getClientRects().length>0&&getComputedStyle(e).visibility!=='hidden';
      const ss=[...document.querySelectorAll('[aria-label],[title],[placeholder],[alt]')].filter(shown)
        .flatMap(el=>['aria-label','title','placeholder','alt'].map(k=>el.getAttribute(k)||''));
      const words=[...new Set([document.title,document.body.innerText,...ss].flatMap(s=>
        s.replace(/维生素(?:A|B12|C|D|K)(?![A-Za-z0-9])/g,'维生素').match(/[A-Za-z]+/g)||[]))];
      return {words,lang:document.documentElement.lang,x:document.documentElement.scrollWidth,w:window.innerWidth}
    })()`);
    assert.match(info.lang,/^zh(-|$)/,label+' 页面语言');assert.deepEqual(info.words,[],label+' 包含英文');
    assert.ok(info.x<=info.w+1,label+' 存在横向溢出 '+info.x+' / '+info.w);
  };
  const shot=async(name)=>{await wait(()=>js('!document.querySelector("#shell-toast")?.textContent'),'等待保存提示收起',4500);await sleep(200);await mkdir(testDir,{recursive:true});const r=await send('Page.captureScreenshot',{format:'png'});await writeFile(join(testDir,name+'.png'),Buffer.from(r.data,'base64'))};
  const fill=async(q,v)=>{const quoted=JSON.stringify(q);await wait(()=>js('!!document.querySelector('+quoted+')'),'缺少字段 '+q);await js('(()=>{const el=document.querySelector('+quoted+');el.value='+JSON.stringify(v)+';el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}))})()')};
  const submit=async()=>{await click('dialog button[type=submit]');await wait(()=>js('!document.querySelector("dialog[open]")'),'保存后弹窗未关闭')};
  await suite({js,send,view,click,wait,fill,submit,shot,language,url,sleep,confirmOnce,fixture:tmp});
  assert.equal(nextConfirm,undefined,'缺少预期的确认弹窗');
  assert.deepEqual(outside,[],'浏览器不应访问外部服务');
  assert.deepEqual(errors,[],'浏览器脚本异常');
  console.log('通过 桌面与手机首页、窄屏溢出、可见文案及辅助标签中文检查。截图位于 test-results。');
} catch(err) {
  console.error(failLog.join('').slice(-2400));throw err;
} finally {
  if(ws && ws.readyState===1)ws.close();
  for(const child of [chrome,app])if(child&&child.exitCode===null){const exit=once(child,'exit').catch(()=>{});child.kill();await Promise.race([exit,sleep(3000)])}
  // Remove only the unique directory created inside this checkout for the current run.
  if (dirname(tmp) === browserTempRoot && /^bytime-browser-[\w-]+$/.test(basename(tmp)) &&
      await realpath(tmp).catch(() => null) === tmp) {
    await rm(tmp,{recursive:true,force:true,maxRetries:8,retryDelay:150}).catch(()=>{});
  }
}

}
async function regression({js,send,view,click,wait,fill,submit,shot,language,url,sleep}){
  await view(1440,900);await send('Page.navigate',{url});
  await wait(()=>js('document.readyState==="complete" && /千卡/.test(document.body.innerText)'),'首页数据未加载');
  await language('电脑首页');await shot('desktop');
  await view(390,844);await sleep(120);await language('手机首页');
  assert.ok(await js('(()=>{const e=document.querySelector(".date-badge");return e && getComputedStyle(e).whiteSpace==="nowrap"})()'),'手机日期应在同一行显示');
  await shot('mobile');
  await click('[data-range="7"]');await wait(()=>js('document.querySelector(\'[data-range="7"]\')?.getAttribute("aria-pressed")==="true"'),'近七天范围未选中');await language('七日趋势');
  await click('[data-range="30"]');
  await view(320,720);await sleep(120);await language('窄屏首页');await view(390,844);
  for(const key of ['photo','motion','review']){
    await click('[data-action="'+key+'"]');await wait(()=>js('!!document.querySelector("dialog[open]")'),'快捷入口未打开 '+key);
    await language('首页快捷操作');await click('dialog [data-close]');
  }
  await click('[data-action="theme"]');await language('浅色首页');await click('[data-action="theme"]');
  const screens=[['nutrition','[data-fx=meal]','饮食'],['training','[data-bt=library]','训练'],['insights','[data-fx=metrics]','分析'],['profile','[data-fx=profile]','档案']];
  for(const [route,selector,label] of screens){
    await click('#mobile-nav a[href="#'+route+'"]');await click(selector);
    await wait(()=>js('!!document.querySelector("dialog[open]")'),'表单未打开 '+label);
    await language(label+'表单');await click('dialog [data-close]');await language(label+'页');
    console.log('通过 '+label+' 页和表单');
  }
  await click('[data-fx="switch-mode"]');await wait(()=>js('document.body.innerText.includes("当前为个人档案")'),'未切换个人档案');
  await click('[data-fx="profile"]');await fill('dialog input[name=name]','验证用户');
  await submit();
  await wait(()=>js('document.body.innerText.includes("验证用户")'),'档案未更新');
  await click('[data-fx=goal-settings],[data-action=goal-settings],[data-bt=goal-settings]');await click('[data-bt-goal="提升力量"]');await click('[data-bt-goal="减脂"]');await click('[data-bt=save-goals]');
  await wait(()=>js('document.querySelector(".fx-goals")?.innerText.includes("提升力量")'),'主要目标未保存');
  await click('#mobile-nav a[href="#nutrition"]');await click('[data-fx="meal"]');
  await click('[data-tab="text"]');await fill('dialog [data-desc]','米饭150克');await click('[data-fx="parse"]');
  await wait(()=>js('!!document.querySelector("dialog [data-grams]")'),'食物未匹配');
  await fill('dialog [data-grams]','200');await submit();
  await wait(()=>js('document.body.innerText.includes("232")'),'餐食能量未按修正重量更新');
  await click('[data-fx="edit-meal"]');await fill('dialog [data-grams]','100');await submit();
  await wait(()=>js('document.body.innerText.includes("116")'),'编辑餐食未保存');
  await click('#mobile-nav a[href="#training"]');await click('[data-bt=plan-library]');await click('[data-bt-exercise="1"]');
  const rows='dialog [data-workout-set]';
  await wait(()=>js(`!!document.querySelector(${JSON.stringify(rows)})`),'没有逐组计划表单');
  const rowCount=()=>js(`document.querySelectorAll(${JSON.stringify(rows)}).length`);
  for(let count=await rowCount();count<3;count++)await click('dialog [data-set-add]');
  assert.equal(await rowCount(),3);
  for(let i=1;i<=3;i++){
    const row=rows+`:nth-child(${i})`;
    await fill(row+' [data-set-field=reps]','5');
    await fill(row+' [data-set-field=weight]','60');
  }
  await submit();
  await click('[data-bt-tab=plans]');
  for(let i=0;i<3;i++){
    await click('[data-bt=complete]');
    await wait(()=>js(`document.body.innerText.includes("${(i+1)*300}")`),'逐组完成量未更新');
  }
  await click('[data-bt-tab=records]');await wait(()=>js('document.body.innerText.includes("900")&&document.body.innerText.includes("70")'),'训练完成量或估计重量有误');
  await click('#mobile-nav a[href="#insights"]');await click('[data-fx="metrics"]');
  await fill('dialog [name=weight]','76.5');await fill('dialog [name=sleep]','7.5');await submit();
  await wait(()=>js('document.body.innerText.includes("76.5")'),'体重记录未保存');
  await click('#mobile-nav a[href="#profile"]');await click('[data-fx="coach"]');await language('个人教练');await click('dialog [data-close]');
  await send('Page.reload');await wait(()=>js('document.body.innerText.includes("验证用户")'),'刷新后个人资料丢失');
  console.log('通过 切换个人档案、设置目标、解析与修正餐食、训练打卡、记录身体状态、刷新读回');
}
if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url))await runBrowser(regression);
