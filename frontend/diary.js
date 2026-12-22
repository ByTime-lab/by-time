(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const protocol='bytime/1';
  const dates=offset=>{
    const d=new Date();d.setDate(d.getDate()+offset);
    return [d.getFullYear(),...([d.getMonth()+1,d.getDate()].map(n=>String(n).padStart(2,'0')))].join('-');
  };
  function period(n){$('first').value=dates(1-n);$('lastDate').value=dates(0);clearPreview()}
  function message(value='',error=false){$('message').classList.toggle('error',error);$('message').textContent=value}
  function node(type,str,cls){
    const el=document.createElement(type);el.textContent=str;
    if(cls)el.className=cls;
    return el;
  }
  const api=async(action,value={})=>{
    const response=await fetch('/api/diary/'+action+'?mode=personal',{method:'POST',cache:'no-store',
      headers:{'Content-Type':'application/json','X-ByTime':'diary'},body:JSON.stringify(value)});
    const result=await response.json();
    if(!response.ok)throw Error(result.error||'本机日记未响应。');
    return result;
  };
  let state=null,peer=null,site='',timer,ackTimer,identity=null,nonce='',input=null,result=null,manual=null,waiting='',busy=false;
  function clearPreview(){
    input=result=null;
    $('changes').hidden=true;$('list').replaceChildren();$('confirmAnalysis').checked=false;
  }
  function lock(value){
    busy=value;
    document.querySelectorAll('#select input,#select button,#changes button,#changes input,#connect,#authorize,#file,#pending button,#revoke')
      .forEach(x=>x.disabled=value);
    $('preview').disabled=value||!state?.connection;
    $('origin').disabled=value||!!state?.connection;
  }
  async function run(fn){
    if(busy)return;
    lock(true);
    try{await fn()}catch(e){message(e.message||'连接中断，请核对同步状态。',true)}
    finally{lock(false)}
  }
  const short=account=>account.slice(0,8).toUpperCase();
  async function refresh(){
    state=await api('status');
    const conn=state.connection;
    $('last').textContent=state.last?'上次同步　'+new Date(state.last).toLocaleString('zh-CN',{hour12:false}):conn?'已绑定账号，选择日期比对。':'首次使用需在两端确认账号。';
    $('badge').textContent=conn?'已绑定 · '+short(conn.account):'未绑定';
    $('revoke').hidden=!conn;
    $('origin').value=conn?.origin||state.suggestedOrigin||'';
    $('hint').textContent=conn?'只与上方站点和绑定的账号交换记录，断开授权后保留两边的日记。':'登录后核对两边的账号标识。打开页面不会上传记录。';
    $('pending').hidden=!state.pending.length;
    $('pending').replaceChildren(node('h2','等待回执'));
    for(const row of state.pending){
      const group=node('div','','actions');
      group.append(node('span',row.days+' 天尚未确认'));
      const retry=node('button','重试上次同步');
      retry.onclick=()=>run(async()=>{
        if(!confirm('仅重发上次已确认的变更，包括当时勾选的识别结果。继续吗？'))return;
        const packet=await api('retry',{batch:row.batch,confirm:true});
        transmit(packet);
      });
      const cancel=node('button','放弃批次','quiet');
      cancel.onclick=()=>run(async()=>{
        if(!confirm('放弃未确认的批次？已经保存的记录不会撤销，下次请重新比对。'))return;
        await api('discard',{batch:row.batch,confirm:true});clearPreview();await refresh();message('已清除等待中的批次，请重新读取差异。');
      });
      group.append(retry,cancel);$('pending').append(group);
    }
  }
  const settings=()=>({first:$('first').value,last:$('lastDate').value,analysis:$('analysis').checked,
    scopes:[...document.querySelectorAll('#scopes :checked')].map(x=>x.value).sort()});
  function recipient(origin){
    const s=origin.trim().replace(/\/+$/,'');
    if(!/^https:\/\/[a-z0-9-]+(?:\.[a-z0-9-]+)*\.chatgpt\.site$/.test(s))throw Error('请填写步时私有站点的完整安全地址。');
    return s;
  }
  function closeChannel(){
    clearInterval(timer);clearTimeout(ackTimer);waiting='';nonce='';peer=null;identity=null;
    $('grant').hidden=true;
  }
  function send(action,args){
    if(waiting)throw Error('上一项请求仍在等待私有日记确认。');
    if(!peer||peer.closed)throw Error('请先打开私有日记，或使用文件交换。');
    const request=crypto.randomUUID();
    waiting=request;
    peer.postMessage({protocol,nonce,action,args,request},site);
    clearTimeout(ackTimer);
    ackTimer=setTimeout(()=>{
      if(waiting!==request)return;
      waiting='';message('还未收到回执。请在私有日记窗口核对，或重试待确认的批次。',true);
      run(refresh);
    },120000);
  }
  function connect(){
    closeChannel();clearPreview();manual=null;
    site=recipient($('origin').value);
    if(state.connection&&site!==state.connection.origin)throw Error('请先断开原账号授权。');
    nonce=crypto.randomUUID();
    peer=window.open(site+'/sync','_blank');
    if(!peer)throw Error('浏览器拦截了窗口，请允许打开私有日记，或使用文件交换。');
    message('请在新窗口登录并允许本次连接。');
    const start=Date.now();
    timer=setInterval(()=>{
      if(!peer||peer.closed||Date.now()-start>180000){
        closeChannel();message('浏览器未保留两个窗口的连接。可以在下方用文件交换。',true);$('manual').open=true;return;
      }
      peer.postMessage({protocol,action:'hello',nonce},site);
    },650);
  }
  async function receiveIdentity(info){
    const origin=recipient(info.origin);
    if(!manual&&origin!==site)throw Error('登录站点与本机选择的地址不同，已停止连接。');
    if(!/^[0-9a-f]{64}$/.test(info.account)||info.protocol!==protocol)throw Error('连接信息不完整。');
    if(state.connection&&(origin!==state.connection.origin||state.connection.account!==info.account))
      throw Error('当前账号与绑定账号不同，已停止。');
    identity={protocol,account:info.account,origin};
    site=origin;$('origin').value=origin;
    if(!state.connection){
      $('finger').textContent='请核对私有日记显示的标识　'+short(info.account)+'。仅授权比对所选日期和类别，写入前仍需确认。';
      $('grant').hidden=false;
      message('请确认站点地址和账号标识。');
    }else if(manual)await showPreview(manual);
    else message('已连接，请选择日期和记录类别。');
  }
  const labels={heightCm:'身高（厘米）',age:'年龄（岁）',sex:'性别',nutrition:'配餐方式',weightKg:'体重（公斤）',waistCm:'腰围（厘米）',bodyFatPct:'体脂率（%）',sleepHours:'睡眠（小时）',bedtime:'入睡',wakeTime:'起床',
    sleepQuality:'睡眠质量',fatigue:'疲劳',soreness:'酸痛',motivation:'训练意愿',pulse:'静息心率（次/分）',respiratoryRate:'呼吸（次/分）',
    hrvMs:'心率变异性（毫秒）',steps:'步数',activeKcal:'活动能量（千卡）',activeMinutes:'活动分钟',completedWorkouts:'已完成运动',
    kcal:'能量（千卡）',carbs:'碳水（克）',fat:'脂肪（克）',protein:'蛋白质（克）',goal:'主目标',split:'分化',method:'训练方法',
    trainingDays:'每周训练天数',equipment:'器材',emphasis:'专项',allergens:'过敏原',avoid:'不喜欢的食物',targetWeightKg:'目标体重（公斤）',
    priorities:'目标顺序',pantry:'现有食材',cookMinutes:'备餐时间（分钟）',budget:'每餐预算（元）',kitchen:'厨具',prices:'每百克价格',experienced:'已有训练经验',customDays:'自定义部位',breakfast:'早餐',lunch:'午餐',dinner:'晚餐',training:'训练',bed:'就寝',recovery:'晨间恢复',measure:'身体测量'};
  function describe(p,v){
    if(v==null)return '无记录';
    if(p.kind==='work')return [v.name,v.phase,(v.failed?'失败尝试':v.completedSets?'完成 '+v.completedSets+'/'+v.sets+' 组':'计划 '+v.sets+' 组'),
      v.kg?v.kg+' 公斤':'',v.reps?v.reps+' 次':'',v.seconds?v.seconds+' 秒':'',v.distanceM?v.distanceM+' 米':'',
      v.rpe?'强度 '+v.rpe+(v.rpeMax?' 至 '+v.rpeMax:'')+' 级':'',v.restSeconds!=null?'休息 '+v.restSeconds+' 秒':'',v.rir!=null?'剩余 '+v.rir+' 次':'',v.fatigue?'疲劳 '+v.fatigue+' 级':'',v.perSide?'每侧':'',v.failed?'未完成':'',v.timing?'含 '+v.timing.segments.length+' 次节奏':''].filter(Boolean).join(' · ');
    if(p.kind==='menu')return [labels[p.id]||({snack:'加餐',other:'其他'})[p.id],v.start,
      ({planned:'待用餐',done:'已用餐',skipped:'已跳过'})[v.status],v.items.map(i=>state.foods[i.foodId]+' '+i.grams+' 克').join('、')].filter(Boolean).join(' · ');
    if(p.kind==='meal')return v.slot+' · '+v.dishes.map(d=>d.name+(d.portionGrams?' '+d.portionGrams+' 克':d.items?.length?' '+d.items.map(i=>(state.foods[i.foodId]||'食材')+' '+i.grams+' 克').join('、'):'' )+(d.amountSource==='photo'?'（照片估算）':'')).join('、')+(v.nutrients?' · '+v.nutrients.kcal+' 千卡':'');
    if(p.kind==='complete')return '饮食已记完';
    if(p.kind==='busy')return v.start+' 至 '+v.end;
    const key=labels[p.id]||p.label;
    if(p.kind==='slot')return [key,v.clock,({planned:'待办',done:'完成',active:'进行中',skipped:'跳过'})[v.status]].filter(Boolean).join(' · ');
    if(p.kind==='test')return (state.labels?.[v.metric]||v.metric)+' · '+v.value+(v.loadKg?' · '+v.loadKg+' 公斤':'');
    if(p.kind==="setting"&&p.id==="canteen")return "食堂计价 · "+v.yuanPerUnit+" 元／"+v.unitGrams+" 克"+(v.riceGramsPerBowl?" · 每碗米饭 "+v.riceGramsPerBowl+" 克":"");
    if(p.kind==="setting"&&["minutes","bedtime","wakeTime","sleepHours","targetWaistCm","diet"].includes(p.id))
      return ({minutes:"单次训练（分钟）",bedtime:"目标入睡",wakeTime:"目标起床",sleepHours:"睡眠目标（小时）",targetWaistCm:"目标腰围（厘米）",diet:"饮食模式"})[p.id]+" · "+(state.labels?.[v]||v);
    if(p.id==="prices")return key+" · "+v.map(i=>state.foods[i.foodId]+" "+i.value+" 元").join("、");
    const display=x=>Array.isArray(x)?x.map(display).join('、'):typeof x==='boolean'?x?'是':'否':state.labels?.[x]??x;
    return key+' · '+display(v);
  }
  const actions={overlap:'组数相同，记录方式不同',conflict:'两端有差异',delete:'一端已删',pull:'接收到本机',push:'发送到日记',clear:'重新确认饮食'};
  async function showPreview(bundle){
    clearPreview();
    if(manual){
      $('first').value=bundle.first;$('lastDate').value=bundle.last;
      for(const x of document.querySelectorAll('#scopes input'))x.checked=bundle.scopes.includes(x.value);
      $('analysis').checked=bundle.analysis;
      $('personalNote').hidden=!bundle.scopes.includes('personal');
    }
    const value={...settings(),bundle};
    const data=await api('preview',value);
    input=value;result=data;
    const counts={};
    const list=$('list');
    data.changes.forEach((p,i)=>{
      counts[p.action]=(counts[p.action]||0)+1;
      const row=node('article','');
      const choose=['delete','conflict','overlap'].includes(p.action);
      row.append(node('b',p.date+'　'+actions[p.action],choose?'warn':''));
      if(choose){
        const overlap=p.action==='overlap';
        const options=[['local','本机'],['cloud','私有日记']];
        if(overlap){
          row.append(node('p','如果是同一次训练，选择要保留的记录方式，另一端的对应组会被替换。'));
          options.push(['both','两份都保留，分别计入训练量']);
        }
        for(const [side,text] of options){
          const label=node('label',''),radio=document.createElement('input');
          radio.type='radio';radio.name='decision'+i;radio.value=side;radio.dataset.key=p.key;
          const title=side==='both'?text:p[side]==null?'按'+text+'删除另一端记录':
            '保留'+text+' · '+(overlap?p[side].length+' 条 · '+describe(p,p[side][0]):describe(p,p[side]));
          label.append(radio,document.createTextNode(title));
          row.append(label);
          if(overlap&&p[side]?.length>1){
            const details=node('details','');
            details.append(node('summary','核对'+text+'各组'));
            p[side].forEach(v=>details.append(node('p',describe(p,v))));
            row.append(details);
          }
        }
      }else row.append(node('p',p.action==='clear'?'餐食有变化，撤销记完标记。':describe(p,p.action==='pull'?p.cloud:p.local)));
      list.append(row);
    });
    $('count').textContent=data.changes.length?'共 '+data.changes.length+' 项':'没有待修改的记录';
    $('stats').replaceChildren(...Object.entries(counts).map(([k,v])=>node('span',actions[k]+' '+v)),
      node('span','已匹配 '+data.matching),node('span','跳过 '+data.excluded));
    if(data.legacyMeals?.length)list.prepend(node("p","已跳过 "+data.legacyMeals.join("、")+" 的餐食。私有日记已有旧版合计，核对并移除旧合计后才能同步逐餐明细。","warn"));
    $('recipient').textContent='接收方　'+site+' · '+short(identity.account)+'。用于更新个人日记与计划。仅在两边确认后完成。';
    $('extra').hidden=!input.analysis;
    $('confirm').textContent=manual?'生成变更包':data.changes.length?'确认本次同步':'确认已比对';
    $('changes').hidden=false;$('changes').scrollIntoView({block:'start'});
    message('请核对所选日期的变化。');
  }
  function save(packet){
    const a=document.createElement('a');a.download='步时-变更-'+packet.batch.slice(0,8)+'.json';
    a.href=URL.createObjectURL(new Blob([JSON.stringify(packet)],{type:'application/json'}));
    a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }
  function transmit(packet){
    if(!packet.days.length){message('所选日期没有增量。');return}
    if(manual||!peer||peer.closed||!identity){
      if(!manual&&!confirm('私有日记窗口未连接。将已确认的变更下载为本机文件，手动带回日记吗？'))return;
      save(packet);$('manual').open=true;message('请在私有日记打开变更包，确认后将回执带回本页。');
    }else{
      message('请在私有日记窗口确认接收。');send('upload',packet);peer.focus();
    }
  }
  async function receipt(packet){
    const done=await api('receipt',packet);clearPreview();manual=null;await refresh();
    message(done.stale.length?'以下日期有新变化，请重新比对　'+done.stale.join('、'):
      done.done.length?'已核对 '+done.done.length+' 天，两端同步完成。':'回执已处理，没有重复写入。',!!done.stale.length);
  }
  window.addEventListener('message',e=>{
    const m=e.data;
    if(!peer||e.source!==peer||e.origin!==site||!m||m.protocol!==protocol||m.nonce!==nonce)return;
    if(m.action==='identity'){
      if(identity)return;
      clearInterval(timer);run(()=>receiveIdentity(m.value));return;
    }
    if(!waiting||m.request!==waiting)return;
    waiting='';clearTimeout(ackTimer);
    run(async()=>{
      if(m.action==='error'){await refresh();throw Error(m.message||'私有日记未授权本次操作。')}
      if(m.action==='download')await showPreview(m.value);
      else if(m.action==='upload')await receipt(m.value);
    });
  });
  $('connect').onclick=()=>run(connect);
  $('authorize').onclick=()=>run(async()=>{
    if(!identity||identity.origin!==recipient($('origin').value))throw Error('站点地址发生变化，请重新连接。');
    await api('authorize',{...identity,confirm:true});$('grant').hidden=true;await refresh();
    if(manual)await showPreview(manual);
    else message('绑定完成。请核对同步范围。');
  });
  $('revoke').onclick=()=>run(async()=>{
    if(!confirm('断开本机与该账号的授权，并清除本机待发送批次和比对标记？已保存的日记不受影响。'))return;
    closeChannel();clearPreview();manual=null;
    await api('revoke',{confirm:true});await refresh();message('已断开，个人记录保留。');
  });
  $('preview').onclick=()=>run(async()=>{
    if(!peer||peer.closed||!identity||manual){connect();return}
    if(waiting)throw Error('请先在私有日记完成上次请求。');
    clearPreview();
    const q=await api('query',settings());send('download',q);message('请在私有日记窗口允许读取所选日期。');peer.focus();
  });
  $('confirm').onclick=()=>run(async()=>{
    if(waiting)throw Error('请先在私有日记完成上次请求。');
    if(!input||!result)throw Error('请先比对记录。');
    const choices=Object.fromEntries([...document.querySelectorAll('#list input:checked')].map(x=>[x.dataset.key,x.value]));
    const packet=await api('confirm',{...input,token:result.token,choices,confirm:true,confirmAnalysis:$('confirmAnalysis').checked});
    clearPreview();await refresh();transmit(packet);
  });
  $('select').onchange=()=>{clearPreview();$('personalNote').hidden=!settings().scopes.includes('personal');$('goalNote').hidden=!settings().scopes.includes('goals')};
  $('origin').oninput=()=>{closeChannel();clearPreview();manual=null};
  document.querySelectorAll('[data-days]').forEach(el=>el.onclick=()=>period(Number(el.dataset.days)));
  $('file').onchange=e=>run(async()=>{
    const file=e.target.files?.[0];e.target.value='';
    if(!file)return;
    if(file.size>12000000||!file.name.endsWith('.json'))throw Error('请选择十二兆字节以内的日记交换文件。');
    let data;
    try{data=JSON.parse(await file.text())}catch{throw Error('文件无法解析。')}
    if(data?.protocol!==protocol)throw Error('只接受步时日记包或回执。');
    if(data.receipts)return receipt(data);
    if(!Array.isArray(data.days)||data.batch)throw Error('请选择从私有日记下载的日记包。');
    closeChannel();manual=data;
    await receiveIdentity(data);
  });
  period(7);run(refresh);
})();
