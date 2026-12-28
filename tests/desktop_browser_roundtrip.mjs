// Run against a separate, locally built private Site. No account or external requests.
import {existsSync} from 'node:fs';
import {mkdir} from 'node:fs/promises';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {resolve,join} from 'node:path';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
import {createDiary} from '../integrations/chatgpt/diary-client.mjs';

const checkout=resolve(process.argv[2]);
const {chromium}=await import(pathToFileURL(resolve(process.argv[3])));
const executablePath=[process.env.BYTIME_BROWSER,'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','/usr/bin/chromium'].filter(Boolean).find(existsSync);
assert.ok(executablePath&&existsSync(join(checkout,'dist/server/index.js')));
const origin='https://synthetic.example.chatgpt.site';
const pause=ms=>new Promise(ok=>setTimeout(ok,ms));
const outside=[],errors=[],actions=[],singleMealUploads=[];
const out=resolve('test-results');
await mkdir(out,{recursive:true});
function pipe(command,argv,cwd){
  const child=spawn(command,argv,{cwd,windowsHide:true,stdio:['pipe','pipe','inherit']});
  const exited=new Promise(resolveExit=>child.once('close',resolveExit));
  const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
  let tail=Promise.resolve();
  const send=msg=>{
    const run=tail.then(async()=>{
      if(msg!==undefined)child.stdin.write((typeof msg==='string'?msg:JSON.stringify(msg))+'\n');
      const {value,done}=await lines.next();
      if(done)throw Error('测试服务已关闭');
      const r=JSON.parse(value);
      assert.ok(!r?.error,r?.error);
      return r;
    });
    tail=run.catch(()=>{});
    return run;
  };
  return Object.assign(send,{end:async()=>{
    child.stdin.end();
    assert.equal(await exited,0,command+' 测试进程未正常退出');
  }});
}
const pc=pipe('python',['-B','tests/desktop_browser_fixture.py'],process.cwd());
const site=pipe(process.execPath,['--no-warnings',resolve('tests/desktop_site_worker.mjs')],checkout);
const cloud=(name,args)=>site({name,args});
let browser,ctx,page,local;
async function waitFor(check,seconds=20){
  const until=Date.now()+seconds*1000;
  let last;
  while(Date.now()<until){
    last=await pc('tick');
    if(await check(last))return last;
    await pause(140);
  }
  throw Error('超时，电脑状态 '+last?.code+'，已请求 '+actions.join(','));
}
const shot=async (p,name)=>{
  await p.waitForTimeout(160);
  await p.screenshot({path:join(out,'diary-browser-'+name+'.png'),fullPage:true,animations:'disabled'});
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
};
async function open(url){
  const p=await ctx.newPage();
  p.on('pageerror',e=>errors.push('站点页面异常'));
  try{await p.goto(url)}catch{throw Error('隔离浏览器未能打开测试站点')}
  return p;
}
async function visible(p,text){
  try{await p.getByText(text).first().waitFor({timeout:11000})}
  catch{throw Error('未出现预期的测试页面状态')}
}
try{
  const started=await pc();
  local=started.local;
  const date=started.day;
  const access={tools:['connect','history','nutrition','log_day','estimate_meal','update_meals'].map(k=>'bytime_'+k),
    write:new Set(['bytime_log_day','bytime_update_meals'])};
  let loseReceipt=false;
  const diary=createDiary({getAccess:()=>access,invoke:async(tool,args)=>{
    const result=await cloud(tool.slice('bytime_'.length),args);
    if(loseReceipt&&tool==='bytime_update_meals'){loseReceipt=false;throw Error('模拟回执丢失')}
    return result;
  }});
  const lunch=await diary.said('帮我记午饭米饭160克');
  assert.equal(lunch.status,'saved');
  assert.equal(lunch.date,date);
  assert.equal(lunch.totals.kcal,185.6);
  assert.equal((await diary.said('帮我记午饭米饭160克')).status,'same');
  await cloud('save_analysis',{date,summary:'卧推逐次复盘',limits:'仅测试',analysis:{kind:'动作视频',name:'卧推',view:'侧面',
    duration:6,sampleSeconds:.1,reps:[{start:1,bottom:2,rise:2.5,end:3.5}],marks:[{at:2,label:'最低点',observation:'观察'}]}});
  browser=await chromium.launch({executablePath,headless:true,args:['--disable-background-networking','--no-first-run']});
  ctx=await browser.newContext({locale:'zh-CN',serviceWorkers:'block',viewport:{width:960,height:760}});
  // Normal browser permission, confined to the synthetic test origin.
  const session=await browser.newBrowserCDPSession();
  const {browserContextIds}=await session.send('Target.getBrowserContexts');
  assert.equal(browserContextIds.length,1);
  const permission=setting=>session.send('Browser.setPermission',{permission:{name:'loopback-network'},setting,
    origin,browserContextId:browserContextIds[0]});
  let granular=true;
  try{await permission('denied')}catch{granular=false;await ctx.grantPermissions(['local-network-access'],{origin})}
  await ctx.route('**/*',async route=>{
    const req=route.request();
    const u=new URL(req.url());
    if(u.origin===new URL(local).origin&&u.pathname==='/api/desktop/diary-browser'&&
       !u.search&&['OPTIONS','POST'].includes(req.method()))return route.continue();
    if(u.origin!==origin){outside.push('unexpected');return route.abort()}
    try{
      const body=req.postData();
      if(u.pathname==='/api/sync/auto'){
        const {action,args}=JSON.parse(body);
        actions.push(action);
        if(args?.operation==='confirmedPhotoMeal'){
          assert.equal(action,'upload');
          assert.deepEqual(Object.keys(args).sort(),['confirm','date','id','meal','operation','totals','version']);
          assert.doesNotMatch(body,/临时餐图|data:image|base64|photoParts|\.png|dataURL|每百克/i);
          singleMealUploads.push(args);
        }
      }
      const r=await site({url:req.url(),method:req.method(),body,headers:await req.allHeaders()});
      await route.fulfill({status:r.status,contentType:r.type,body:Buffer.from(r.data,'base64')});
    }catch(e){errors.push('隔离服务异常');await route.abort().catch(()=>{})}
  });
  const login=await pc('start');
  page=await open(login);
  if(granular){
    await visible(page,'暂时无法连接');
    assert.equal((await pc('tick')).claimed,false);
    await permission('granted');
    await page.getByRole('button',{name:'重试连接'}).click();
  }
  await visible(page,'允许自动同步');
  assert.equal(new URL(page.url()).hash,'');
  assert.equal((await pc('tick')).enabled,false);
  assert.ok(!actions.includes('enroll'));
  assert.equal(await page.evaluate(()=>JSON.stringify(sessionStorage).includes('ticket')),false);
  await shot(page,'authorize');
  await page.setViewportSize({width:345,height:795});
  await shot(page,'narrow');
  const duplicate=await open(login);
  await visible(duplicate,'这条链接已使用');
  await duplicate.close();
  await page.reload();
  await visible(page,'允许自动同步');
  await page.getByRole('button',{name:'允许自动同步'}).click();
  await visible(page,'已连接步时');
  const first=await waitFor(x=>x.checked&&x.enabled&&x.code==='on'&&x.verified);
  assert.ok(first.connectionCheck.connected&&first.connectionCheck.verified);
  assert.deepEqual(await pc('inspect'),{meals:1,training:0,reviews:1});
  await shot(page,'linked');
  await pc('write');
  await waitFor(x=>x.outgoing===1&&x.code==='on');
  const history=async()=>(await cloud('history',{end:date,days:1,details:true})).daily[0];
  let records=await history();
  assert.equal(records.workouts.length,1);
  assert.equal(records.training.volumeKg,700);
  assert.ok(!JSON.stringify(records).includes('不要上传这条备注'));
  await cloud('log_day',{date,workouts:[{name:'深蹲',sets:2,kg:40,reps:5}]});
  await pc('restart');
  const second=await waitFor(x=>x.incoming===1&&x.code==='on',32);
  assert.equal(first.device,second.device);
  assert.deepEqual(await pc('inspect'),{meals:1,training:2,reviews:1});
  await page.close();
  const other=await pc('reconnect');
  page=await open(origin+'/sync/browser');
  await visible(page,'如果登录时丢失了链接');
  await page.locator('form input').fill(other);
  await page.getByRole('button',{name:'连接本机'}).click();
  await visible(page,'重新连接这台电脑');
  await page.getByRole('button',{name:'重新连接'}).click();
  await visible(page,'已连接步时');
  await waitFor(x=>x.code==='on');
  assert.equal(actions.filter(x=>x==='enroll').length,1);
  assert.equal((await history()).workouts.length,2);
  // The local UI talks to the same live DesktopDiary as the signed-in tab.
  // Only this test page can call the temporary fixture. Browser and Worker
  // exchange actual requests. Never attach the native bridge to the Site.
  const desk=await browser.newContext({locale:'zh-CN',serviceWorkers:'block'});
  await desk.route('**/*',route=>{
    if(new URL(route.request().url()).origin===new URL(local).origin)return route.continue();
    outside.push('unexpected');return route.abort();
  });
  const app=await desk.newPage();
  app.on('pageerror',()=>errors.push('本地界面异常'));
  await app.exposeBinding('driveTestDiary',({frame},action,data)=>{
    assert.equal(frame,app.mainFrame());
    assert.equal(new URL(frame.url()).origin,new URL(local).origin);
    return pc({action,data});
  });
  await app.addInitScript(localOrigin=>{
    if(location.origin!==localOrigin)return;
    localStorage.setItem('bytime-mode','personal');
    localStorage.setItem('bytime-training-intro-v1',JSON.stringify({experience:'experienced',seen:true}));
    window.pywebview={api:{auto_diary:window.driveTestDiary}};
    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>window.testText=text}});
  },new URL(local).origin);
  await app.setViewportSize({width:1280,height:900});
  const sync=async()=>{const g=(await pc('tick')).generation;await pc({action:'sync',data:{}});
    await waitFor(x=>x.generation>g&&x.code==='on')};
  const read=()=>app.evaluate(async()=>(await fetch('/api/state?mode=personal')).json());
  const nutrientPreview=()=>app.evaluate(async()=>(await fetch('/api/next-meal?mode=personal')).json());
  async function checkLunch(kcal){
    const desktop=await read();
    assert.equal(desktop.meals.filter(m=>m.date===date).length,1);
    assert.equal(desktop.summary.kcal,kcal);
    const next=await nutrientPreview();
    assert.equal(next.intake.totals.kcal,kcal);
    assert.equal(next.remaining.kcal,Math.round((2150-kcal)*100)/100);
    await app.waitForFunction(value=>{
      const label=document.querySelector('.nut-details .nut-kcal b')?.textContent;
      return Math.round(Number(label))===Math.round(value);
    },kcal,{timeout:10000});
    for (const n of [7,28]){
      await app.locator('[data-n-span="'+n+'"]').click();
      assert.equal(await app.locator('[data-n-point]').count(),n);
      const bar=app.locator('[data-n-point="'+date+'"]');
      assert.ok((await bar.getAttribute('aria-label')).includes(kcal.toLocaleString('zh-CN',{maximumFractionDigits:2})+' 千卡'));
      await bar.click();
      assert.equal(await app.locator('.nut-records article').count(),1);
    }
    const cloudDay=await history();
    assert.deepEqual(cloudDay.meals.map(m=>m.id),[lunch.id]);
    assert.equal(cloudDay.nutrition.totals.kcal,kcal);
  }
  await app.goto(local+'#nutrition');
  await checkLunch(185.6);
  const portion=await diary.said('午餐米饭其实是125克');
  assert.equal(portion.id,lunch.id);
  assert.equal(portion.status,'saved');
  await sync();
  await checkLunch(145);
  await shot(app,'portion-28');
  const undo=await diary.undo(portion);
  assert.equal(undo.status,'saved');
  await sync();
  await checkLunch(185.6);
  loseReceipt=true;
  const retried=await diary.said('午餐米饭改成125克');
  assert.equal(retried.status,'recovered');
  await sync();
  await checkLunch(145);
  await pc('restart');
  await waitFor(x=>x.enabled&&x.code==='on');
  await app.reload();
  await checkLunch(145);
  await app.goto(local+'#home');
  await visible(app,'145');
  assert.equal(await app.locator('.meter-number').innerText(),'145');
  await app.locator('[data-action="next-meal"]').click();
  await app.locator('.nm-targets').waitFor();
  assert.match(await app.locator('.nm-targets').innerText(),/2,?005/);
  await shot(app,'portion-next');
  await app.locator('dialog [data-close]').click();
  await app.goto(local+'#nutrition');
  await app.locator('[data-diary-status]').click();
  const firstInput=app.locator('#ad-policy [name=first]');
  await firstInput.waitFor();
  assert.equal(await firstInput.inputValue(),date);
  await app.locator('.ad-proof summary').click();
  await app.locator('[data-proof="diary"][data-ok="true"]').waitFor();
  assert.match(await app.locator('[data-proof="mode"]').innerText(),/关闭标签页/);
  assert.match(await app.locator('[data-proof="analysis"]').innerText(),/已开启/);
  assert.equal(await app.locator('[data-proof="schedule"]').innerText(),'未启用');
  await app.locator('[data-read-check]').click();
  const probe=await app.evaluate(()=>window.testText);
  assert.ok(probe.includes('bytime_history')&&probe.includes('bytime_connect')&&!probe.includes(origin));
  assert.ok(![first.account,first.device,login,date].filter(Boolean).some(v=>probe.includes(v)));
  assert.ok((await app.locator('.ad-proof').innerText()).includes('尚未验证'));
  await app.locator('.ad-proof summary').click();
  await app.locator('#ad-policy [data-days="29"]').click();
  const firstDay=await firstInput.inputValue();
  assert.ok(firstDay<date);
  await cloud('log_day',{date:firstDay,meals:[{slot:'加餐',items:[{name:'米饭',grams:80}]}]});
  await app.locator('#ad-policy button[type=submit]').click();
  await waitFor(x=>x.first===firstDay&&x.code==='on'&&x.checked);
  assert.equal((await pc('inspect')).meals,2);
  assert.equal((await pc('tick')).device,first.device);
  await app.locator('dialog [data-close]').click();
  await cloud('save_analysis',{date,summary:'午后加餐',limits:'按一份估算',analysis:{kind:'餐食照片',
    dish:{slot:'加餐',description:'香蕉牛奶',nutrients:{kcal:210,protein:9,carbs:30,fat:6}},basis:['一杯牛奶和半根香蕉']}});
  await cloud('save_analysis',{date,summary:'拉力训练',limits:'强度来自自述',analysis:{kind:'训练内容',status:'已训练',
    moves:[{name:'坐姿划船',sets:3,reps:10,kg:42.5,rpe:7,description:'肘部贴近躯干，拉向腹部。',note:'私有备注不能传入桌面'}]}});
  await sync();
  await app.goto(local+'#home');
  await app.locator('[data-ra-today] button').first().waitFor();
  assert.equal(await app.locator('[data-ra-today] button').count(),2);
  const before=await read();
  assert.equal(before.meals.length,2);
  await app.goto(local+'#nutrition');
  await app.locator('.ra-card').first().click();
  await app.locator('[data-ra-kind="餐食照片"]').click();
  const prompt=await app.evaluate(()=>window.testText);
  assert.ok(prompt.includes(date)&&prompt.includes('bytime_save_analysis'));
  assert.ok(!prompt.includes('chatgpt.site')&&!prompt.includes('香蕉'));
  await app.locator('[data-ra-decision="确认记入"]').first().click();
  const editor=app.locator('.ra-editor');
  await editor.locator('[name=protein]').fill('10.5');
  await editor.locator('[name=kcal]').fill('226');
  await editor.locator('button[type=submit]:enabled').waitFor();
  assert.ok((await editor.locator('[data-ra-output]').innerText()).includes('226'));
  assert.ok((await editor.locator('.ra-after').innerText()).includes(String(Math.round((before.summary.kcal+226)*100)/100)));
  await shot(app,'review-meal');
  await app.setViewportSize({width:374,height:840});
  await shot(app,'review-meal-mobile');
  assert.equal((await read()).meals.length,2);
  await editor.locator('button[type=submit]').click();
  await waitFor(async x=>x.code==='on'&&(await pc('inspect')).meals===3);
  await visible(app,'已关联');
  await app.locator('dialog [data-close]').click();
  await app.setViewportSize({width:1240,height:880});
  const saved=await read();
  const snack=saved.meals.find(m=>m.date===date&&m.name==='加餐');
  assert.equal(snack.totals.kcal,226);
  assert.equal(snack.totals.protein,10.5);
  assert.equal(snack.labelSource,'照片估算');
  assert.equal(snack.dishes[0].amountSource,'photo');
  assert.equal((await history()).meals.length,2);
  await app.goto(local+'#training');
  await app.locator('.ra-card').first().click();
  await visible(app,'肘部贴近躯干');
  assert.ok(!(await app.locator('.rv-day').innerText()).includes('私有备注不能传入桌面'));
  await app.locator('[data-ra-decision="确认记入"]').first().click();
  await editor.locator('[name=kg]').fill('45');
  await editor.locator('[name=completedSets]').fill('2');
  await editor.locator('button[type=submit]:enabled').waitFor();
  assert.ok((await editor.locator('[data-ra-output]').innerText()).includes('900'));
  assert.ok((await editor.locator('.ra-after').innerText()).includes('2000'));
  await shot(app,'review-strength');
  await editor.locator('button[type=submit]').click();
  await waitFor(async x=>x.code==='on'&&(await pc('inspect')).training===3);
  await app.locator('dialog [data-close]').click();
  const latest=await history();
  assert.equal(latest.workouts.length,3);
  assert.equal(latest.training.volumeKg,2000);
  const result=await read();
  assert.equal(result.workouts.reduce((n,w)=>n+w.volume,0),2000);
  await app.locator('[data-rv-row] [data-ra-cue]').filter({hasText:'肘部贴近躯干'}).first().waitFor({timeout:11000});
  await app.goto(local+'#home');
  await app.locator('.energy-card').waitFor();
  await app.waitForTimeout(3200);
  assert.equal(await app.locator('[data-ra-today] button').count(),0);
  assert.equal((await history()).meals.length,2);
  assert.equal(actions.filter(x=>x==='enroll').length,1);

  // Use a synthetic picture and a fixed model response. Exercise the real
  // editor, consent checks, relay, receipt and both temporary databases.
  await app.goto(local+'#nutrition');
  const totalsBefore=(await read()).summary.known;
  const totals={kcal:340,protein:14.75,carbs:56.8,fat:6.4};
  await app.evaluate(()=>{
    window.modelCalls=0;
    window.pywebview.api.estimate_meal_photo=async request=>{
      if(!request.confirm||!request.rgb||request.netGrams!==300)return {error:'未确认餐图。'};
      window.modelCalls++;
      return {dishes:[
        {name:'米饭',grams:120,source:'library',referenceId:1,locked:false,
          per100:{kcal:116,protein:2.6,carbs:25.9,fat:.3},
          totals:{kcal:139.2,protein:3.12,carbs:31.08,fat:.36}},
        {name:'合成测试菜',grams:180,source:'model',referenceId:null,locked:false,
          per100:{kcal:132,protein:8,carbs:16,fat:4},
          totals:{kcal:237.6,protein:14.4,carbs:28.8,fat:7.2}}
      ]};
    };
  });
  await app.locator('[data-action=photo-review]').click();
  await app.locator('.dish-form [name=name]').selectOption({label:'晚餐'});
  await app.locator('[data-photo]').evaluate(async input=>{
    const canvas=document.createElement('canvas');
    canvas.width=320;canvas.height=224;
    canvas.getContext('2d').fillRect(0,0,320,224);
    const data=new DataTransfer();
    const blob=await new Promise(ok=>canvas.toBlob(ok));
    data.items.add(new File([blob],'临时餐图.png',{type:blob.type}));
    input.files=data.files;
    input.dispatchEvent(new Event('change',{bubbles:true}));
  });
  await app.locator('[data-fr-run]:enabled').waitFor();
  await app.locator('[data-photo-preview-only]').click();
  const net=app.locator('[data-plate-net]'),grant=app.locator('[data-plate-sync]');
  await net.fill('300');
  await app.locator('[data-plate-start]').click();
  assert.equal(await app.evaluate(()=>window.modelCalls),0);
  await app.locator('[data-plate-confirm]').click();
  await app.locator('[data-plate-recalc]:enabled').waitFor({timeout:8000});
  await grant.waitFor({timeout:8000});
  assert.equal(await grant.isChecked(),false);
  await grant.check();
  for(const weight of ['327.01','300']){
    await net.fill(weight);
    await app.locator('[data-plate-summary] strong').filter({hasText:weight+' 克'}).waitFor();
    assert.equal(await grant.isChecked(),false);
  }
  const supplement=async()=>{
    await grant.check();
    await app.locator('[data-plate-add]').click();
    assert.equal(await grant.isChecked(),false);
    await app.locator('[data-plate-search]').fill('苹果');
    await app.locator('[data-plate-extra-grams]').fill('50');
    await app.locator('[data-plate-append]').click();
    await grant.waitFor();
    assert.equal(await grant.isChecked(),false);
    assert.deepEqual(await app.locator('[data-plate-grams]').evaluateAll(items=>items.map(e=>e.valueAsNumber)),[100,150,50]);
  };
  await supplement();
  await grant.check();
  await app.locator('[data-plate-remove]').last().click();
  await grant.waitFor();
  assert.equal(await grant.isChecked(),false);
  assert.deepEqual(await app.locator('[data-plate-grams]').evaluateAll(items=>items.map(e=>e.valueAsNumber)),[120,180]);
  await supplement();
  assert.equal(await app.evaluate(()=>window.modelCalls),1);
  assert.equal(singleMealUploads.length,0);
  assert.equal((await history()).meals.length,2);
  assert.equal((await read()).meals.length,3);
  await grant.check();
  await app.locator('.dish-form button[type=submit]').evaluate(b=>{b.click();b.click()});
  await app.locator('dialog[open]').waitFor({state:'hidden'});
  await waitFor(async s=>s.code==='on'&&(await read()).meals.some(
    m=>m.name==='晚餐'&&m.photoSync==='acknowledged'));
  const checkDinner=async()=>{
    const desktop=await read(),remote=await history();
    assert.equal(singleMealUploads.length,1);
    assert.equal(singleMealUploads[0].confirm,true);
    assert.equal(desktop.meals.length,4); // Also includes a previous day's snack.
    assert.equal(desktop.mealPhotos.length,0);
    assert.equal(remote.meals.length,3);
    const dinner=desktop.meals.find(m=>m.name==='晚餐');
    const savedDinner=remote.meals.find(m=>m.slot==='晚餐');
    assert.equal(dinner.photoSync,'acknowledged');
    assert.deepEqual(dinner.photoParts.map(d=>d.grams),[100,150,50]);
    assert.equal(dinner.photoParts[2].name,'苹果');
    assert.equal(savedDinner.id,singleMealUploads[0].id);
    assert.equal(savedDinner.source,'照片估算');
    for(const [key,value] of Object.entries(totals)){
      assert.equal(dinner.totals[key],value);
      assert.equal(savedDinner.totals[key],value);
      assert.equal(desktop.summary.known[key],Math.round(100*(totalsBefore[key]+value))/100);
      assert.equal(remote.nutrition.totals[key],desktop.summary.known[key]);
    }
  };
  await checkDinner();
  await pc('restart');
  await waitFor(s=>s.enabled&&s.verified&&s.code==='on',32);
  await checkDinner();
  assert.equal(actions.filter(x=>x==='enroll').length,1);

  // A future, untimed meal plan must keep its title, note and ID on a
  // desktop skip. Withdrawing it must leave no meal or reminder behind.
  const next=new Date(date+'T00:00:00Z');
  next.setUTCDate(next.getUTCDate()+15);
  const planDay=next.toISOString().slice(0,10);
  const task={type:'用餐',title:'周末加餐安排',note:'这份说明应保留',
    meal:{slot:'加餐',items:[{foodId:12,name:'苹果',grams:75}]}};
  const planned=await cloud('schedule',{date:planDay,version:0,tasks:[task]});
  const planRows=async()=>(await read()).plannedMeals.filter(m=>m.date===planDay);
  const noIntake=async version=>{
    const info=await cloud('nutrition',{date:planDay,details:false});
    assert.equal(info.version,version);
    assert.deepEqual(info.meals,[]);
    assert.ok(!(await read()).meals.some(m=>m.date===planDay));
  };
  await sync();
  await noIntake(1);
  const rows=await planRows();
  assert.equal(rows.length,1);
  const [{token,key,start}]=rows;
  assert.equal(key,'snack');
  assert.ok(!start);
  const skipped=await app.evaluate(async body=>{
    const r=await fetch('/api/meal-plans?mode=personal&date='+body.date,{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    return r.ok&&(await r.json()).ok;
  },{date:planDay,key,token,action:'skip',confirm:true});
  assert.equal(skipped,true);
  // A push alone need not change the local refresh generation. Check the
  // received version and wait for the automatic send, without forcing sync.
  const future=async()=>(await cloud('history',{end:planDay,days:1,details:true})).daily;
  await waitFor(async s=>s.code==='on'&&s.verified&&(await future())[0]?.version===2);
  assert.deepEqual((await future())[0].tasks,[{...task,id:planned.ids[0],status:'跳过'}]);
  await noIntake(2);
  await cloud('correct',{date:planDay,version:2,id:planned.ids[0],action:'撤销'});
  await sync();
  assert.deepEqual(await future(),[]);
  assert.deepEqual(await planRows(),[]);
  await noIntake(3);
  await checkDinner();
  await app.close();
  await pc('disable');
  await visible(page,'已停用这台电脑');
  assert.equal(actions.at(-1),'forget');
  assert.equal((await pc('tick')).enabled,false);
  assert.deepEqual(outside,[]);
  assert.deepEqual(errors,[]);
}finally{
  if(errors.length)console.error(errors.slice(-2));
  await browser?.close();
  await Promise.all([pc.end(),site.end()]);
}
console.log('通过 合成对话改餐、撤销、断线回查、七天与二十八天图表、余量、隔离浏览器、一次性链接、刷新、改日期补查、餐食与力量草稿核对、增量去重、重启续接、重连、撤销和正常退出。');
console.log('通过 整餐净重改动后重新授权、双击只记一次、两端营养一致、无时间的计划跳过和撤销。');
