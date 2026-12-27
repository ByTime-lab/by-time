import assert from 'node:assert/strict';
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
      if(action==="mode"&&data.mode==="demo")return {code:"paused",enabled:false};
      if(action==="enable"||action==="login"){
        if(data.target==="embedded")info.code="grant";
        else Object.assign(info,{code:"browserGrant",claimed:false,browser:true,seconds:599,
          scopes:data.scopes||info.scopes,device:"12345678",first:data.first||info.first});
      }
      if(action==="copy"||data.target==="copy")return {...info,loginUrl:info.origin+"/sync/browser#8767."+"a".repeat(64)};
      if(action==="cancel")Object.assign(info,{code:info.enabled?"login":"off",browser:false});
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
  await fill('#ad-form [name=origin]','https://unsafe.invalid/path');
  await click('#ad-form button[type=submit]');
  await has("请填写完整的私有日记地址");
  assert.equal(await js("requests.filter(x=>x[0]==='enable').length"),0);
  await fill('#ad-form [name=origin]','https://synthetic.example.chatgpt.site/');
  await click('#ad-form button[type=submit]');
  await has('再次复制登录链接');
  assert.equal(await js('window.copied'),"https://synthetic.example.chatgpt.site/sync/browser#8767."+"a".repeat(64));
  assert.equal(await js('document.body.innerText.includes(window.copied)'),false);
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
    code:"on",browser:false,checked:"2026-01-12T10:30:00Z",enabled:true});true`);
  await simulate();await has('已开启自动同步');await fits();
  await has('复制登录链接，换浏览器连接');
  await js("info.code='queued'");await simulate();await has('本机有改动，等待同步');
  await js("info.code='on'");
  const explain=async(kind,row)=>js(`ByTimeDiaryDescription({kind:${JSON.stringify(kind)}},${JSON.stringify(row)})`);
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
  await js(`Object.assign(info,{count:2,conflicts:${JSON.stringify(changes)}});true`);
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
  await js("window.confirm=()=>true;true");
  await click('[data-ad=disable]');await has("复制登录链接");
  assert.notEqual(await js("document.querySelector('#ad-form [name=first]').value"),'2025-05-16');
  await click('.ad-dialog [data-close]');
  await click('[data-fx="switch-mode"]');await has('使用个人档案');
  assert.equal(await js("!!document.querySelector('[data-diary-status]')"),false);
  assert.equal(await js("!!document.querySelector('[data-auto-row]')"),false);
  console.log("通过 自动同步授权范围、冲突变更、编辑保护、登录过期和停用。");
});
