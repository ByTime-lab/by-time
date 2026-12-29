import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const inspection=readFileSync(new URL('../docs/DOT_CHECK.md',import.meta.url),'utf8')
  .split(/\r?\n/).find(line=>line.startsWith('> 只做一次连接检查')).slice(2);
import {runBrowser} from './browser.mjs';

await runBrowser(async({view,send,js,url,click,wait,shot,sleep,fill})=>{
  const has=text=>wait(()=>js("document.body.innerText.includes("+JSON.stringify(text)+")"),"未显示 "+text);
  const simulate=()=>js(`window.dispatchEvent(new Event('focus'));true`);
  const fits=async()=>assert.equal(await js(`[document.documentElement,...document.querySelectorAll('.ad-dialog,.ad-dialog .fx-dialog-body,.ad-box,.ad-picks')].every(x=>x.scrollWidth<=x.clientWidth+1)`),true);
  await view(1260,850);
  await send("Page.navigate",{url:url+"/#profile"});
  await has("使用个人档案");
  await click('[data-fx="switch-mode"]');
  await has("同步日记");
  assert.equal(await js("document.querySelector('[data-auto-row]').getClientRects().length"),0);
  await js(`(()=>{
    window.requests=[];
    window.info={enabled:false,generation:0,checked:null,conflicts:[],count:0,status:"",code:"off",legacy:[],invalid:[],holds:[],
      origin:'https://synthetic.example.chatgpt.site',canBrowser:true};
    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async v=>{window.copied=v}}});
    window.pywebview={api:{auto_diary:async(action,data)=>{
      requests.push([action,data]);
      if(action==='status'&&window.temporaryFailure)throw new Error('synthetic-bridge-detail');
      if(action==="mode"&&data.mode==="demo")return {code:"paused",enabled:false};
      if(action==="login"&&window.deferLogin){
        const response={...structuredClone(info),code:"browserGrant",claimed:false,seconds:90,
          browser:true,loginUrl:"delayed-login-placeholder"};
        return new Promise(resolve=>{window.finishLogin=()=>resolve(response)});
      }
      if(action==="enable"||action==="login"||action==="renew"){
        if(data.target==="embedded")info.code="grant";
        else Object.assign(info,{code:"browserGrant",claimed:false,browser:true,seconds:599,
          scopes:data.scopes||info.scopes,device:"12345678",first:data.first||info.first});
      }
      if(action==="copy"||data.target==="copy")return {...info,loginUrl:info.origin+"/sync/browser#8767."+"a".repeat(64)};
      if(action==="cancel")Object.assign(info,{code:info.enabled?"login":"off",browser:false});
      if(action==="policy")Object.assign(info,{policy:{first:data.first,scopes:data.scopes},updating:true,code:'queued'});
      if(action==="resolve"){info.conflicts=[];info.count=0;info.generation++}
      if(action==="disable")Object.assign(info,{enabled:false,code:"off"});
      return structuredClone(info);
    }}};
    window.dispatchEvent(new Event("pywebviewready"))
  })()`);
  await has("开启自动同步");
  assert.equal(await js("requests.some(([action])=>action==='enable')"),false);
  await js("location.hash='#home';true");
  await wait(()=>js("!!document.querySelector('.home-view')"),'未返回首页');
  await click('[data-diary-status]');
  await has('复制登录链接');
  assert.equal(await js("requests.some(([action])=>action==='enable')"),false);
  await click('.ad-dialog [data-close]');
  await js("location.hash='#profile';true");
  await has("我的档案");
  await click('[data-auto-row] [data-action="auto-diary"]');
  await has('复制登录链接');
  await fits();
  assert.deepEqual(await js("[...document.querySelectorAll('#ad-form :checked')].map(e=>e.value)"),['meals','training']);
  await shot("diary-automatic");
  await view(1024,640);await fits();
  assert.ok(await js(`document.querySelector('#ad-form [value=copy]').getBoundingClientRect().bottom<=innerHeight-10`));
  await view(320,700);await fits();
  const checkField=k=>js(`document.querySelector('[data-proof="${k}"]').textContent`);
  await click('.ad-proof summary');
  await has('复制只读检查指令');await has('状态未知');await has('尚未验证');
  const remote=()=>js(`Array.from(document.querySelectorAll('.ad-proof dt')).slice(-4)
    .map(n=>[n.textContent,n.nextElementSibling.textContent])`);
  const initial=[['助手只读','尚未验证'],['定时授权','尚未验证'],['手机推送','状态未知'],['设备送达','状态未知']];
  assert.deepEqual(await remote(),initial);
  await wait(async()=>await checkField('local')==='未开启','桌面开关未读取');
  await js("document.querySelector('.ad-proof dl').scrollIntoView({block:'start'});true");
  await fits();await shot('diary-check-320');
  await click('[data-read-check]');await has('已复制指令');
  assert.deepEqual(await remote(),initial);
  assert.match(inspection,/同步时间未知/);
  assert.match(inspection,/不要展示明细、改日记、创建定时任务或发送通知/);
  assert.equal(await js('window.copied'),inspection);
  assert.equal(await js("requests.some(([name])=>!['mode','open','status','editing'].includes(name))"),false);
  assert.equal(await js("!!document.querySelector('.ad-proof .ad-link')"),false);
  await click('.ad-proof summary');
  await fill('#ad-form [name=origin]','https://unsafe.invalid/path');
  await click('#ad-form button[type=submit]');
  await has("请填写完整的私有日记地址");
  assert.equal(await js("requests.filter(x=>x[0]==='enable').length"),0);
  await fill('#ad-form [name=origin]','https://synthetic.example.chatgpt.site/');
  await click('#ad-form button[type=submit]');
  await has('再次复制登录链接');
  assert.equal(await js('window.copied'),"https://synthetic.example.chatgpt.site/sync/browser#8767."+"a".repeat(64));
  assert.equal(await js('document.body.innerText.includes(window.copied)'),false);
  assert.equal(await js("document.querySelector('.ad-proof').hidden"),true);
  await fits();
  await js("Object.defineProperty(navigator,'clipboard',{value:undefined});document.execCommand=()=>false;true");
  await click('[data-ad=copy]');
  await has('请手动复制下方链接');
  assert.equal(await js("document.querySelector('.ad-link').value===window.copied"),true);
  await js('info.claimed=true;true');await simulate();await has('请在网页确认');
  assert.equal(await js("!!document.querySelector('.ad-link')"),false);
  await click('[data-ad=cancel]');await has("用默认浏览器打开");
  await click('#ad-form [value=reviews]');
  await js("document.querySelector('#ad-form [name=first]').value='2025-05-16';true");
  await click('#ad-form [value=browser]');await has('等待浏览器连接');
  await click('[data-ad=cancel]');await has("用内置窗口登录");
  assert.equal(await js("document.querySelector('#ad-form [name=first]').value"),'2025-05-16');
  assert.equal(await js("document.querySelector('#ad-form [value=reviews]').checked"),true);
  await click('#ad-form [value=browser]');await has('等待浏览器连接');
  await js("Object.assign(info,{code:'expired',browser:false,status:'登录链接已过期，请重新生成。'});true");
  await simulate();await has('登录链接已过期');
  assert.equal(await js("document.querySelector('#ad-form [name=first]').value"),'2025-05-16');
  assert.equal(await js("document.querySelector('#ad-form [value=reviews]').checked"),true);
  await click('#ad-form [value=reviews]');
  await js("info.status='';true");
  await click('#ad-form [value=embedded]');
  await has('查看登录窗口');
  assert.deepEqual(await js("requests.find(x=>x[0]==='enable')[1].scopes"),['meals','training']);
  await js(`Object.assign(info,{account:"12345678",device:"00889900",first:"2026-01-12",scopes:["meals","training"],
    code:"on",browser:false,editableRange:true,checked:"2026-01-12T10:30:00Z",enabled:true});true`);
  await simulate();await has('已开启自动同步');await fits();
  await has('复制登录链接，换浏览器连接');
  assert.equal(await js("document.querySelector('#ad-policy [name=first]').value"),"2026-01-12");
  await click('.ad-proof summary');
  assert.equal(await checkField('diary'),'等待重新核对');
  const warning=()=>js("document.querySelector('[data-diary-status]').dataset.alert");
  assert.equal(await warning(),'true');
  assert.equal(await js("document.querySelectorAll('.ad-proof dl>div').length"),8);
  assert.equal(await checkField('analysis'),'未启用');
  await has('使用内置窗口同步');
  await js(`Object.assign(info,{checked:new Date().toISOString(),verified:true,connectionCheck:{
    connected:true,verified:true,steps:true,clock:true},browser:true});true`);
  await simulate();await has('已连接 · 已核对');await has('关闭标签页');
  assert.deepEqual(await remote(),initial);
  assert.equal(await warning(),'false');
  await js("window.temporaryFailure=true");
  await simulate();await has('暂时无法核对桌面连接');
  assert.equal(await warning(),'true');
  assert.equal(await checkField('diary'),'连接暂停');
  assert.equal(await js("document.body.innerText.includes('synthetic-bridge-detail')"),false);
  await js("window.temporaryFailure=false");
  await simulate();await has('已连接 · 已核对');
  assert.equal(await warning(),'false');
  await click('[data-read-check]');await has('请手动复制选中的指令');
  assert.equal(await js("document.querySelector('.ad-proof textarea').value"),inspection);
  assert.doesNotMatch(inspection,/https?:|\d{8}|#|@/);
  await fits();
  await click('.ad-proof summary');
  await click('#ad-policy [data-days="29"]');
  assert.equal(await js("document.querySelector('#ad-policy button[type=submit]').disabled"),false);
  await js("(()=>{const el=document.querySelector('#ad-policy [name=first]');el.value='2025-10-01';el.dispatchEvent(new Event('input',{bubbles:true}))})()");
  await click('#ad-policy summary');await click('#ad-policy [value=reviews]');
  await view(1280,850);await fits();await shot("diary-date-change");
  await view(390,840);await fits();await shot("diary-date-mobile");
  await js("info.code='login'");await simulate();await has("在已登录的浏览器中重连");
  assert.equal(await js("document.querySelector('#ad-policy [name=first]').value"),"2025-10-01");
  await click('#ad-policy button[type=submit]');await has('新范围待同步');
  assert.deepEqual(await js("requests.find(x=>x[0]==='policy')[1].previous"),{first:"2026-01-12",scopes:['meals','training']});
  assert.deepEqual(await js("info.policy.scopes"),['meals','training','reviews']);
  assert.equal(await js("requests.some(x=>x[0]==='disable')"),false);
  await js("Object.assign(info,info.policy,{policy:null,updating:false,code:'on'});true");await simulate();
  await wait(()=>js("document.querySelector('#ad-policy [name=first]')?.value==='2025-10-01'"),'设置未生效');
  await js("Object.assign(info,{scopes:[...info.scopes,'schedule'],canConfirm:true});true");
  await simulate();await click('.ad-proof summary');await has('已开启 · 可确认');await has('时段与组次');
  await has('仅开始时间');
  await js("info.connectionCheck.minutes=true;true");await simulate();await has('含时长');
  await js("Object.assign(info,{holds:['2026-01-12'],waitMinutes:['2026-01-12']});true");
  await simulate();await has('暂不支持训练时长');await fits();
  assert.equal(await js("document.body.innerText.includes('手动批次等待回执')"),false);
  await js("Object.assign(info,{holds:[],waitMinutes:[]});true");await simulate();await has('含时长');
  await js("Object.assign(info,{holds:['2026-01-12'],waitRetries:['2026-01-12']});true");
  await simulate();await has('失败组需要核对');await fits();
  assert.equal(await js("document.body.innerText.includes('手动批次等待回执')"),false);
  await js("Object.assign(info,{holds:[],waitRetries:[]});true");await simulate();await has('含时长');
  await js("Object.assign(info,{holds:['2026-01-12','2026-01-13'],waitPairs:['2026-01-12','2026-01-13']});true");
  await simulate();await has('跨日改餐待核对');await has('2026-01-12、2026-01-13');await fits();
  assert.equal(await js("document.body.innerText.includes('手动批次等待回执')"),false);
  await js("Object.assign(info,{holds:[],waitPairs:[]});true");await simulate();await has('含时长');
  await js("document.querySelector('.ad-proof').scrollIntoView({block:'center'});true");
  await fits();await shot("diary-connection-check-390");
  await view(1280,850);
  await js("document.querySelector('.ad-proof').scrollIntoView({block:'center'});true");
  await fits();await shot("diary-connection-check");
  await click('#ad-policy [data-days="29"]');
  const draftDate=await js("document.querySelector('#ad-policy [name=first]').value");
  await click('[data-local-settings]');await has('每日提醒');
  assert.ok(await js("!!document.querySelector('.ag-dialog [data-agenda-tab=reminders][aria-pressed=true]')"));
  await click('.ag-dialog [data-close]');
  assert.equal(await js("document.querySelector('#ad-policy [name=first]').value"),draftDate);
  assert.equal(await js("document.querySelectorAll('dialog[open]').length"),1);
  // Probe only the status endpoint. No enrollment, claim or native channel.
  await js("window.originalFetch=window.fetch;window.localState={enabled:true,muted:false,quiet:false};"+
    "window.fetch=(input,...args)=>new URL(input,location.href).pathname==='/api/reminders/status'?"+
    "Promise.resolve(Response.json(window.localState)):window.originalFetch(input,...args);"+
    "window.pywebview.api.reminder_profile=async mode=>mode==='personal-status'?'native':false;true");
  await simulate();await wait(async()=>await checkField('local')==='可用 · 仅运行时','未核对桌面状态');
  await js('window.localState.quiet=true');await simulate();
  await wait(async()=>await checkField('local')==='免打扰时段','静音变化未更新');
  await js('window.localState.quiet=false;delete window.pywebview.api.reminder_profile;true');await simulate();
  await wait(async()=>await checkField('local')==='暂时无法核对','断开后仍显示旧状态');
  assert.equal(await js("document.querySelector('#ad-policy [name=first]').value"),draftDate);
  await js('window.fetch=window.originalFetch;true');
  await js("info.scopes=info.scopes.filter(x=>x!=='schedule');info.code='queued'");await simulate();await has('本机有改动，等待同步');
  assert.equal(await checkField('diary'),'有改动待同步');
  assert.equal(await js("document.querySelector('.ad-state').dataset.warn"),'true');
  assert.equal(await checkField('analysis'),'已选择 · 待核对');
  await click('.ad-proof summary');
  await js("info.code='on'");
  await js("info.editableRange=false");await simulate();await has('复制新授权链接');
  await click('#ad-policy [data-days="6"]');
  await click('#ad-policy button[type=submit]');await has('请手动复制下方链接');
  assert.ok(await js("document.querySelector('.ad-link').value===window.copied"));
  assert.equal(await js("requests.filter(x=>x[0]==='renew').length"),1);
  assert.equal(await js("requests.find(x=>x[0]==='renew')[1].previous.first"),"2025-10-01");
  assert.equal(await js("requests.filter(x=>x[0]==='disable').length"),0);
  await click('[data-ad="cancel"]');
  await js("Object.assign(info,{code:'on',device:'00889900',first:'2025-10-01',browser:false,editableRange:true});true");
  await simulate();await has('保存同步设置');
  const explain=async(kind,row)=>js(`ByTimeDiaryDescription({kind:${JSON.stringify(kind)}},${JSON.stringify(row)})`);
  const windowText=value=>js(`ByTimeDiaryDescription({kind:'slot',id:'training'},${JSON.stringify(value)})`);
  assert.match(await windowText({clock:'19:30',minutes:35}),/19:30 · 35 分钟/);
  assert.match(await windowText({clock:'19:30'}),/未单独设置时长/);
  assert.match(await windowText({minutes:35}),/未设开始时间 · 35 分钟/);
  const meal=await explain("meal",{slot:"午餐",dishes:[{name:"牛肉面",portionGrams:300,ingredients:[{name:"牛肉",ratio:25}]}]});
  assert.match(meal,/牛肉 25%/);
  const label=await explain("meal",{slot:"加餐",dishes:[{name:"牛奶"}],nutrients:{kcal:105,protein:8,fat:0}});
  assert.match(label,/蛋白质 8 克、脂肪 0 克/);
  const training=await explain("work",{name:"卧推",sets:2,setRole:"top",targets:{weight:[70,80]}});
  assert.match(training,/顶单.*70 至 80 公斤/);
  const changes=[{action:'conflict',date:"2026-01-13",kind:"meal",token:"a".repeat(64),label:"午餐",
    local:{slot:"午餐",dishes:[{name:"番茄牛肉",portionGrams:125}]},cloud:{slot:"午餐",dishes:[{name:"番茄牛肉",portionGrams:165}]}},
    {action:'conflict',date:"2026-01-12",kind:"work",token:"b".repeat(64),label:"训练",
     local:null,cloud:{name:"平板卧推",phase:"正式",sets:3,completedSets:3,reps:8,kg:70}}];
  const paired=changes.map((p,i)=>({...changes[0],date:p.date,token:p.token,pairedWith:changes[1-i].date}));
  await js(`Object.assign(info,{count:2,conflicts:${JSON.stringify(paired)},waitPairs:${JSON.stringify(paired.map(p=>p.date))}});true`);
  await simulate();await has("有 2 项冲突");
  await click('[name=decision-0][value=cloud]');
  assert.equal(await js("document.querySelector('[data-ad=resolve]').disabled"),true);
  await has("还需选择 1 项");await fits();
  await click('[name=decision-1][value=local]');
  assert.equal(await js("document.querySelector('[data-ad=resolve]').disabled"),false);
  await js("info.conflicts[0].token='e'.repeat(64);info.conflicts[1].token='f'.repeat(64)");
  await simulate();await sleep(100);
  assert.equal(await js("document.querySelectorAll('.ad-conflict input:checked').length"),0);
  assert.equal(await js("document.querySelector('[data-ad=resolve]').disabled"),true);
  await js(`Object.assign(info,{count:2,conflicts:${JSON.stringify(changes)},waitPairs:[]});true`);
  await simulate();await has("有 2 项冲突");await has("已删除");await fits();
  assert.equal(await js("document.querySelector('[data-ad=resolve]').disabled"),true);
  await click('[name=decision-0][value=cloud]');
  await simulate();await sleep(100);
  assert.equal(await js("document.querySelector('[name=decision-0][value=cloud]').checked"),true);
  await view(1280,850);await fits();await shot("diary-conflicts");
  await js('info.conflicts[0].token="c".repeat(64);info.conflicts[0].local.dishes[0].portionGrams=145');
  await simulate();await has("145 克");
  assert.equal(await js("document.querySelector('[data-ad=resolve]').disabled"),true);
  await click('[name=decision-0][value=local]');
  await click('[data-ad=resolve]');
  await has("立即同步");
  assert.deepEqual(await js("requests.find(x=>x[0]==='resolve')[1].choices"),{["c".repeat(64)]:"local"});
  await click('.ad-dialog [data-close]');
  await js(`(()=>{const modal=ByTimeFeatures.layer('输入测试','',"<form><input value='保留'></form>");window.sample=modal;})()`);
  await wait(()=>js("requests.some(([action,data])=>action==='editing'&&data.open)"),'未通知本机暂缓接收');
  await js("info.generation++;true");await simulate();await sleep(150);
  assert.equal(await js("document.querySelector('dialog input').value"),"保留");
  await js("sample.finish()");
  await wait(()=>js("requests.filter(x=>x[0]==='editing').at(-1)[1].open===false"),'编辑结束后没有恢复');
  await js('info.code="login";info.status="登录已过期，请重新登录。"');
  await simulate();await has('重新登录');
  await click('[data-diary-status]');await has("停用自动同步");
  await js("Object.defineProperty(navigator,'clipboard',{value:{writeText:async v=>{window.copied=v}}});true");
  await click('[data-ad=login-copy]');await has("再次复制登录链接");
  assert.equal(await js("requests.filter(x=>x[0]==='login').at(-1)[1].target"),'copy');
  await click('[data-ad=cancel]');await has("停用自动同步");
  await click('[data-ad=login-browser]');await has("等待浏览器连接");
  assert.equal(await js("requests.filter(x=>x[0]==='login').at(-1)[1].target"),'browser');
  await click('[data-ad=cancel]');await has("停用自动同步");

  // A late reply must not copy a stale link or replace a subsequent window.
  await js("window.copied='';window.deferLogin=true");
  await click('[data-ad=login-copy]');
  await wait(()=>js("typeof window.finishLogin==='function'"),'未进入延迟登录');
  await click('.ad-dialog [data-close]');
  await click('[data-diary-status]');await has('停用自动同步');
  await js('window.deferLogin=false;window.finishLogin();true');
  assert.equal(await js('window.copied'),'');
  assert.equal(await js("!!document.querySelector('[data-ad=login-copy]')"),true);

  // A rejected clipboard operation after a round trip through the demo
  // profile must never put a previous login link in the new personal form.
  await js("Object.defineProperty(navigator,'clipboard',{value:{writeText:()=>new Promise((_,reject)=>window.rejectCopy=reject)}});true");
  await click('[data-ad=login-copy]');
  await wait(()=>js("typeof window.rejectCopy==='function'"),'未进入延迟复制');
  await click('.ad-dialog [data-close]');
  await click('[data-fx="switch-mode"]');await has('使用个人档案');
  await js("Object.assign(info,{code:'login',browser:false});true");
  await click('[data-fx="switch-mode"]');await has('重新登录');
  await click('[data-diary-status]');await has('停用自动同步');
  await js('window.rejectCopy();true');
  assert.equal(await js("!!document.querySelector('.ad-link')"),false);
  assert.equal(await js("document.body.innerText.includes('请手动复制下方链接')"),false);
  await js("window.confirm=()=>true;true");
  await click('[data-ad=disable]');await has("复制登录链接");
  assert.notEqual(await js("document.querySelector('#ad-form [name=first]').value"),'2025-05-16');
  await click('.ad-dialog [data-close]');
  await click('[data-fx="switch-mode"]');await has('使用个人档案');
  assert.equal(await js("!!document.querySelector('[data-diary-status]')"),false);
  assert.equal(await js("!!document.querySelector('[data-auto-row]')"),false);
  console.log("通过 自动同步授权范围、冲突变更、编辑保护、登录过期和停用。");
});
