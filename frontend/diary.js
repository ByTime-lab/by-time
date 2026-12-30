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
  const describe=(p,v)=>window.ByTimeDiaryDescription(p,v,state);
  const actions={overlap:'可能重复',conflict:'两端有差异',delete:'一端已删',pull:'接收到本机',push:'发送到日记',clear:'重新确认饮食'};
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
          row.append(node('p',p.kind==='meal'?'同一餐次有两种记录。选择一边会替换另一边列出的餐食。':'如果是同一次训练，选择要保留的记录方式，另一端的对应组会被替换。'));
          options.push(['both',p.kind==='meal'?'两份都保留，分别计入摄入量':'两份都保留，分别计入训练量']);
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
            details.append(node('summary','核对'+text+(p.kind==='meal'?'餐食':'各组')));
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
    if(data.reviewDays?.length)list.prepend(node('p','更新 '+data.reviewDays.length+' 天的分析副本，仅供回看，不计入训练或餐食。'));
    if(data.heldTraining?.length)list.prepend(node('p',data.heldTraining.join('、')+' 的训练时段不唯一。确认同步后暂停这些日期的训练提醒，保留各动作记录。','warn'));
    if(data.heldMeals?.length)list.prepend(node('p','已暂缓 '+data.heldMeals.join('、')+' 的部分餐食。请勾选已核对的照片估算餐食后重新比对，避免重复。','warn'));
    if(data.legacyMeals?.length)list.prepend(node("p","已跳过 "+data.legacyMeals.join("、")+" 的餐食。私有日记已有旧版合计，核对并移除旧合计后才能同步逐餐明细。","warn"));
    $('recipient').textContent='接收方　'+site+' · '+short(identity.account)+'。用于更新个人日记与计划。仅在两边确认后完成。';
    $('extra').hidden=!input.analysis;
    $('confirm').textContent=manual?'生成变更包':data.changes.length||data.reviewDays?.length?'确认本次同步':'确认已比对';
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
    const review=done.review??{},notes=[];
    for(const [days,label] of [
      [done.stale,'有新变化，请重新比对'],
      [review.training,'请再比对一次，核对逐组记录和余组'],
      [review.trainingTime,'请核对训练时段，相关提醒已暂停'],
      [review.legacyMeals,'旧版当天合计待核对，餐食已跳过'],
      [review.remaining,'部分记录仍需核对，请重新比对']
    ])if(days?.length)notes.push(days.join('、')+' '+label+'。');
    if(done.pending?.some(row=>row.batch===packet.batch))notes.push('另有日期等待本批回执。');
    if(notes.length)return message(notes.join(' '),true);
    message(done.done.length?'已核对 '+done.done.length+' 天，两端同步完成。':'回执已处理，没有重复写入。');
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
  // Open the review independently. It must never become the sync peer.
  function addReviewPanel(){
    const area=node('section','','panel');
    area.id='gpt-review';
    const row=node('div','','row'),open=node('button','查看分析','quiet');
    open.type='button';
    row.append(node('h2','私有日记分析'),open);
    const note=node('p','可复制指令并在对话中提供已核对的文字和时间点。原片留在本机。勾选「已保存分析」后，结果会出现在对应日期。');
    const status=node('p','');
    status.setAttribute('role','status');
    const controls=node('div','','actions');
    const prompts=[
      ['动作视频','只统计完整动作，逐次标注原片中的下放、最低点、推起结束时间。写明机位限制、可见证据和改进提示。重量和主观强度以我的自述为准。'],
      ['餐食照片','分餐拆出食材和重量，标明称量、价格换算或目测。区分生熟重，单列米饭和调料，估算热量与蛋白质、碳水和脂肪。'],
      ['训练内容','核对实际完成的动作、组次、重量和主观强度，每项附一句动作说明。分别列出热身、正式组、失败尝试和未完成计划。']
    ];
    for(const [label,detail] of prompts){
      const action=node('button',label);
      action.type='button';
      action.onclick=async()=>{
        const instruction='@步时 请分析这份'+label+'。'+detail+'先核对日期、已有日记与分析，用步时的保存分析工具存为草稿，暂不新增训练或饮食记录。';
        try{
          await navigator.clipboard.writeText(instruction);
          status.textContent='已复制'+label+'指令。请在步时对话中粘贴。';
        }catch{
          status.textContent=instruction;
        }
      };
      controls.append(action);
    }
    open.onclick=()=>{
      try{
        if(!state)throw Error('请先读取本机绑定状态。');
        const target=recipient($('origin').value);
        if(state.connection&&target!==state.connection.origin)throw Error('请核对已绑定的私有站点地址。');
        window.open(target+'/#review','_blank','noopener,noreferrer');
        status.textContent='请在私有日记的「分析」页核对结果。若没有新窗口，请允许弹出窗口。';
      }catch(e){status.textContent=e.message}
    };
    area.append(row,note,controls,status);
    $('select').before(area);
  }
  addReviewPanel();
  period(7);run(refresh);
})();
