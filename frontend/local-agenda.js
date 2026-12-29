(() => {
  'use strict';
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const stamp=value=>esc(value.replace('T',' ').slice(0,16));
  const request=(ctx,path,body,method='POST')=>ctx.api(path,{method,body:JSON.stringify(body)});
  const btn=(op,text,primary=false)=>`<button type="button" class="fx-btn ${primary?'fx-primary':'fx-secondary'}" data-agenda-op="${op}">${text}</button>`;
  const clock=(key,label,value)=>`<label class="fx-field">${label}<input type="time" required name="${key}" value="${value}"></label>`;
  const status={scheduled:'待提醒',later:'已延后',cancel:'已取消',claimed:'已领取',
    accepted:'渠道已受理',failed:'受理失败',unknown:'回执未知',dismissed:'已关闭'};
  const clockAt=at=>at.slice(5,16).replace('T',' ');
  function lastReceipt(row){
    const proof=row.receipt;
    if(!proof)return '';
    const time=t=>esc(t.slice(0,10)===row.date?t.slice(11,16):clockAt(t));
    const source={test:'测试',tray:'系统',web:'页面'}[proof.channel]||'渠道';
    const result=proof.status==='failed'?'失败':proof.channel==='web'?'显示':'受理';
    return `<small data-ag-receipt>安排 ${time(proof.startAt)} · 提醒 ${time(proof.at)} · ${source}${result} ${time(proof.receivedAt)}</small>`;
  }
  function eventStatus(e){
    if(e.status==='cancel'||e.status==='dismissed')return status[e.status];
    if(e.syncPending)return '暂停提醒 · 等待同步核对';
    if(e.status==='accepted'&&e.channel==='test')return '本机测试 · 未发送系统通知';
    if(e.status==='accepted')return e.channel==='web'?'页面已显示':'渠道已受理 · 无送达回执';
    if(e.status==='unknown'||e.status==='claimed')return status[e.status];
    if(e.muted||e.quiet)return e.muted?'当日静音':'免打扰时段';
    if(e.status==='failed')return e.retryAt?'受理失败 · '+e.retryAt.slice(11)+' 重试':'受理失败 · 不再补发';
    return status[e.status];
  }
  const names={settings:'日程',calendar:'忙闲',reminders:'提醒',devices:'设备'};
  const eventTools=(e,i)=>`<div class="ag-line ag-event" data-event="${i}"><button type="button" data-agenda-op="view">${esc(e.label)}
    <small>${clockAt(e.at)} · ${eventStatus(e)}</small></button>
    ${e.status==='cancel'?(e.syncPending?'':btn('restore','恢复')):(e.syncPending?'':btn('later','延后 10 分'))+btn('cancel','取消')}</div>`;
  function conflict(data){
    const s=data.schedule;
    if(!s.conflict)return '';
    return `<section class="ag-conflict"><h3>${s.clock} 训练 · 时段冲突</h3><div>${s.choices.map((c,i)=>btn('choose-'+i,
      (c.date!==data.today?'改至明天 ':'')+c.clock+(c.minutes<s.minutes?' · 缩短至 '+c.minutes+' 分钟':' 开始'))).join('')||'窗口内暂无空档，请调整训练时间。'}</div>
      <p>${s.linked?'计划已关联日记或正在同步。暂时只能改今天的时间。':'只移动尚未开始的计划。'}缩短时段后可在下一练调整动作。</p></section>`;
  }
  function settings(data){
    const p=data.settings;
    return `<form data-agenda-settings><h3>每日训练窗口</h3><div class="ag-grid">${clock('training','首选开始',p.training)}${clock('end','最晚结束',p.end)}
      <label class="fx-field">时长（分钟）<input type="number" min="5" max="180" required name="duration" value="${p.duration}"></label></div>
      <h3>作息时间</h3><div class="ag-grid">${Object.entries({recovery:'晨间恢复',measure:'身体测量',breakfast:'早餐',lunch:'午餐',dinner:'晚餐',bed:'就寝'}).map(([k,l])=>clock(k,l,p[k])).join('')}</div>
      <p>单日改时优先。点首页任务时间，可恢复默认安排。</p><button class="fx-btn fx-primary">保存日程</button></form>`;
  }
  function fileInput(kind,label,accept){
    return `<label class="fx-field ag-file">${label}<input type="file" data-agenda-file="${kind}" accept="${accept}"></label><div class="ag-preview" aria-live="polite"></div>`;
  }
  function calendar(data){
    const list=rows=>rows.map(r=>`<div class="ag-line"><div>${stamp(r.start)} 至 ${r.start.slice(0,10)===r.end.slice(0,10)?r.end.slice(11,16):stamp(r.end)}<small>${r.origin==='file'?'文件导入':'手动添加'}</small></div>${btn('remove-'+r.id,'移除')}</div>`).join('');
    return `<h3>日历服务 · 未连接</h3><p>只在本机提取忙碌时段。不会保存标题、地点或参与者。重复事件请先展开。</p>${fileInput('schedule','导入日历文件','.ics,text/calendar')}
      <form data-agenda-busy><h3>添加忙碌时段</h3><div class="ag-grid"><label class="fx-field">日期<input type="date" required name="day" min="${data.today}" value="${data.today}"></label>${clock('start','开始','')}${clock('end','结束','')}</div>
      <button class="fx-btn fx-secondary">添加时段</button></form><h3>未来三十一天</h3>${list(data.busy)||'<p>暂无已登记的忙碌时段。</p>'}
      ${data.otherBusy.length?`<details><summary>其他日期 · ${data.otherBusy.length} 项</summary>${list(data.otherBusy)}</details>`:''}`;
  }
  function reminders(data){
    const p=data.settings;
    const history=data.deliveries.map(e=>`<div class="ag-line"><span>${esc(e.label)} · ${esc(clockAt(e.at))}
      · ${eventStatus(e)}${e.superseded?' · 原时段':''}${lastReceipt(e)}</span></div>`).join('');
    return `<form data-agenda-alerts><h3>每日提醒</h3><div class="ag-alert-types">${Object.entries({notifyTraining:'训练前 15 分钟',notifyMeal:'餐次未记录',notifyBed:'就寝前 30 分钟',notifyRecovery:'晨间恢复待补'}).map(([k,v])=>`<label class="ag-switch"><input name="${k}" type="checkbox" ${p[k]?'checked':''}>${v}</label>`).join('')}</div>
      <div class="ag-grid">${clock('quietFrom','免打扰开始',p.quietFrom)}${clock('quietTo','免打扰结束',p.quietTo)}</div>
      <p>起止相同则关闭免打扰。桌面版最小化到托盘后仍可提醒，完全退出后停止。网页版仅在页面可见时提示。</p>
      <button class="fx-btn fx-primary">保存提醒</button></form>
      <div class="ag-line"><h3>近期提醒</h3>${btn('mute',data.muted?'恢复今天提醒':'今天静音')}</div>
      ${data.muted?'<p>今天已静音，明天自动恢复。</p>':''}
      ${data.events.some(e=>e.syncPending)?'<p>关联日记的任务待核对。同步完成后只检查仍在提醒时段内的任务。</p>':''}
      ${data.events.map(eventTools).join('')||'<p>暂无提醒。训练提醒需先保存训练计划。</p>'}
      <details data-alert-history><summary>近七天的提醒状态</summary>
        <p>仅列最近一次处理和上次回执。系统受理后，设备是否送达仍未知。未收到回执时不自动重发。</p>
        ${history||'<p>暂无处理记录。</p>'}</details>`;
  }
  function devices(data){
    const {history,fields}=data.device;
    const current=Object.entries(fields).filter(([key])=>data.readings[key]!=null);
    const trends=data.trends.map(t=>`<div class="ag-line"><span>${fields[t.field]?.name||'主观疲劳'}</span><strong>${t.current} ／ ${t.previous} ${fields[t.field]?.unit||'级'}</strong></div>`).join('');
    return `<h3>可穿戴设备 · 未连接</h3><p>${history.length?'最近导入 '+stamp(history[0].imported)+' · '+esc(history[0].source):'暂无导入记录'}。健康数据文件仅在本机处理。</p>
      <div class="ag-readings">${current.map(([k,f])=>`<div><small>${f.name}</small>${data.readings[k]} ${f.unit}</div>`).join('')||'<p>今天暂无设备或手动指标。</p>'}</div>
      ${btn('metric','手动记录')}${fileInput('devices','导入每日健康汇总','.json,application/json')}
      <details><summary>文件格式与单位</summary><p>按采集时间归入本机日期，按天取各指标最后一次汇总。下载空白模板，可手填每日数据，未测项目可删除。</p>${btn('template','下载空白模板')}</details>
      <details><summary>个人趋势 · 近三天与此前七天</summary>${trends||'<p>可用记录不足。两个时段分别需要至少两天、三天的记录。</p>'}<p>比较已记录的平均值。结合实际训练、睡眠与主观疲劳解读。</p></details>
      <details><summary>采集来源与时间</summary>${history.map(r=>`<div class="ag-line"><div>${fields[r.field].name} · ${esc(r.source)}<small>${esc(r.collected.replace('T',' '))} · 本机日期 ${r.date}</small></div></div>`).join('')||'<p>暂无设备来源记录。</p>'}</details>`;
  }
  function template(){
    const data={source:'填写设备名称',records:[{at:'填写带时区的采集时间', values:{sleep:[null,'h'],sleepQuality:[null,'score'],pulse:[null,'bpm'],hrv:[null,'ms'],respiratoryRate:[null,'rpm'],steps:[null,'count'],activeEnergy:[null,'kcal'],activeMinutes:[null,'min'],completedWorkouts:[null,'count']}}]};
    const now=new Date(),off=-now.getTimezoneOffset(),digits=x=>String(Math.abs(x)).padStart(2,'0');
    data.records[0].at=new Date(now.valueOf()+off*60000).toISOString().slice(0,16)+(off<0?'-':'+')+digits(Math.trunc(off/60))+':'+digits(off%60);
    const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));a.download='每日健康汇总模板.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
  }
  function preview(kind,batch){
    if(kind==='schedule')return `<p>新增 ${batch.spans.length} 个时段 · 已忽略 ${batch.ignored} 项空闲、取消或无时长事件</p>
      <ul>${batch.spans.map(([a,b])=>`<li>${stamp(a)} 至 ${stamp(b)}</li>`).join('')}</ul>${batch.spans.length?btn('import','确认导入',true):''}`;
    const conflicts=batch.rows.filter(x=>x.old!=null);
    return `<p>待核对 ${batch.rows.length} 项 · 重复或较早 ${batch.duplicates} 项</p>
      <ul>${batch.rows.map(r=>`<li>${r.date} · ${batch.fields[r.field].name} ${r.old==null?'':`原值 ${r.old} → `}${r.value} ${batch.fields[r.field].unit}<small>${esc(r.source)} · ${esc(r.at.replace('T',' '))}</small></li>`).join('')}</ul>
      ${conflicts.length?`<label class="ag-switch"><input type="checkbox" data-overwrite>允许替换上列 ${conflicts.length} 项已有数值（默认保留）</label>`:''}${batch.rows.length?btn('import','确认导入',true):''}`;
  }
  async function open(ctx,section='settings',parent=null){
    const m=window.ByTimeFeatures.layer('日程与提醒',ctx.mode==='demo'?'演示数据':'个人档案','正在读取…',parent);
    m.dialog.classList.add('ag-dialog');
    let data,pending,busy=false,seq=0;
    const host=m.body;
    function show(key,message=''){
      section=key;seq++;pending=null;m.error('');
      host.innerHTML=`<div class="ag-tabs">${Object.entries(names).map(([k,v])=>`<button type="button" aria-pressed="${k===key}" data-agenda-tab="${k}">${v}</button>`).join('')}</div>
        <div role="status">${esc(message)}</div>${['calendar','settings'].includes(key)?conflict(data):''}${({settings,calendar,devices,reminders})[key](data)}`;
      m.dialog.scrollTop=0;
    }
    async function load(message=''){
      data=await ctx.api('schedule');if(host.isConnected)show(section,message);
    }
    async function save(path,body,message,method){
      if(busy)return;
      busy=true;host.inert=true;m.error('');
      try{
        const saved=await request(ctx,path,body,method);
        if(path==='devices/import')message=`已导入 ${saved.saved} 项，保留原值 ${saved.skipped} 项`;
        await ctx.refresh();if(host.isConnected)await load(message);
      }catch(error){
        if(path==='schedule/remove'&&host.isConnected){
          try{await load()}catch{/* Keep the original error and the existing view. */}
        }
        m.error(error.message);
      }finally{busy=false;host.inert=false}
    }
    host.onsubmit=e=>{
      e.preventDefault();const form=e.target, values=Object.fromEntries(new FormData(form));
      if(form.matches('[data-agenda-busy]'))return save(`schedule/busy?date=${values.day}`,{start:values.start,end:values.end},'已添加忙碌时段');
      if('duration' in values)values.duration=Number(values.duration);
      for(const field of form.querySelectorAll('[type=checkbox]'))values[field.name]=field.checked;
      save('schedule',{...values,revision:data.revision},'已保存','PUT');
    };
    host.onchange=async e=>{
      const field=e.target,kind=field.dataset.agendaFile;if(!kind)return;
      const file=field.files[0],version=++seq;pending=null;m.error('');
      const box=host.querySelector('.ag-preview');box.textContent='';if(!file)return;
      if(file.size>1024*1024)return m.error('请选择一兆字节以内的文件。');
      try{
        const text=await file.text();const payload=kind==='schedule'?{text}:{file:JSON.parse(text.replace(/^\uFEFF/,''))};
        const batch=await request(ctx,kind+'/preview',payload);
        if(version!==seq||!field.isConnected)return;
        pending={kind,payload:{...payload,token:batch.token,confirm:true}};box.innerHTML=preview(kind,batch);
      }catch(error){if(version===seq)m.error(error instanceof SyntaxError?'无法解析健康数据文件，请核对格式。':error.message)}
    };
    host.onclick=e=>{
      const b=e.target.closest('button');if(!b||busy)return;
      if(b.dataset.agendaTab){show(b.dataset.agendaTab);host.querySelector('[aria-pressed=true]').focus();return}
      const op=b.dataset.agendaOp;if(!op)return;
      if(op==='template')return template();
      if(op==='mute')return save('reminders/mute',{date:data.today,muted:!data.muted,muteRevision:data.muteRevision},'已更新今天的提醒');
      if(op==='metric')return window.ByTimeFeatures.open('metrics',ctx);
      if(op==='import'&&pending){
        const {kind,payload}=pending;
        if(kind==='devices')payload.overwrite=!!host.querySelector('[data-overwrite]')?.checked;
        save(kind+'/import',payload,'已导入日程');return;
      }
      if(op.startsWith('remove-')){
        const id=Number(op.slice(7)),span=[...data.busy,...data.otherBusy].find(row=>row.id===id);
        if(!span?.revision)return m.error('请重新打开忙闲日程后再移除。');
        return save('schedule/remove',{id,revision:span.revision},'已移除时段');
      }
      if(op.startsWith('choose-')){
        const choice=data.schedule.choices[Number(op.slice(7))];
        return save('schedule/choose?date='+data.today,{choice,token:data.schedule.token},`已安排 ${choice.date} ${choice.clock} · ${choice.minutes} 分钟`);
      }
      const row=b.closest('[data-event]');
      if(!row)return;
      const event=data.events[row.dataset.event];
      if(op==='view'){m.finish();return details(ctx,event)}
      save('reminders/change',{...event,action:op},'已更新提醒');
    };
    try{await load()}catch(error){m.error(error.message)}
  }
  let live,checking=false,nativeMode,banner,pendingOpen;
  let pendingBridge=false;
  const same=(a,b)=>a&&b&&a.date===b.date&&a.task===b.task&&a.revision===b.revision;
  const labels={planned:'已计划',active:'进行中',done:'已完成',skipped:'已跳过'};
  const primary=key=>key==='training'?'开始训练':key==='bed'?'完成就寝安排':key==='recovery'?'记录恢复':'记录餐食';
  function clearBanner(){
    if(!banner)return;
    clearTimeout(banner.timer);banner.el.remove();banner=null;
  }
  async function resolve(ctx,event){
    const {events}=await ctx.api('reminders');
    return events.find(e=>same(e,event));
  }
  async function runTask(ctx,event,op='run'){
    const state=await ctx.refresh();
    if(!state||state.mode!==ctx.mode||live?.mode!==ctx.mode||state.today!==event.date)
      throw Error('日期或档案已变化，请重新打开日程。');
    const task=state.agenda.items.find(t=>t.key===event.task);
    if(!task||task.revision!==event.taskRevision||task.status!=='planned'||task.actual)
      throw Error('这项日程已更新，请核对最新状态。');
    const current=await resolve(ctx,event);
    if(!current||ctx.mode!==live?.mode||ctx.isCurrent?.()===false||
       current.status==='cancel'||current.syncPending||current.taskRevision!==task.revision)
      throw Error('原提醒已变化，请打开日程核对。');
    if(document.querySelector('dialog[open]'))return;
    if(op==='options'||op==='reschedule')return window.ByTimeDaily.options(live,task,op==='reschedule');
    if(op==='review')return window.ByTimeNextTraining.open(live);
    return window.ByTimeDaily.execute(live,task);
  }
  async function details(ctx,event){
    if(!ctx||ctx.mode!==live?.mode||!/^\d{4}-\d{2}-\d{2}$/.test(event?.date))return;
    if(document.querySelector('dialog[open]')){pendingOpen={...event,mode:ctx.mode};return}
    clearBanner();
    const m=window.ByTimeFeatures.layer('日程详情',ctx.mode==='demo'?'演示数据':'本机提醒','正在核对日程…');
    m.dialog.classList.add('ag-dialog');
    try{
      const [day,current]=await Promise.all([ctx.api('schedule/day?date='+event.date),resolve(ctx,event)]);
      if(!m.body.isConnected)return;
      if(ctx.mode!==live?.mode){m.finish();return}
      const task=day.items.find(t=>t.key===event.task);
      if(!task)throw Error('未找到这项日程。');
      const active=current&&current.taskRevision===task.revision&&current.status!=='cancel'&&!current.syncPending;
      const today=day.date===day.today;
      const label=task.key==='training'&&day.total?` · 完成 ${day.completed} / ${day.total} 组`:'';
      m.body.innerHTML=`<section class="ag-summary"><strong>${esc(task.label)} · ${task.timeHeld?'时段待核对':esc(task.time)}</strong>
        <small>${esc(day.date)} · ${labels[task.status]}${label}</small>
        <p>${current?.syncPending?'等待同步核对，暂不提醒。':active?'提醒 '+clockAt(current.at)+' · '+eventStatus(current):'原提醒已失效，以上为当前日程。'}</p></section>
        <div class="ag-actions">
        ${active&&today?btn('run',primary(task.key),true):''}
        ${active?btn('later','延后 10 分钟'):''}
        ${active&&today?btn('reschedule','改时间'):''}
        ${active?btn('skip',today?'今天跳过':'跳过这项日程'):''}
        ${active&&today?btn('options','记录完成情况'):''}
        ${active&&today&&task.key==='training'?btn('review','复核下一练'):''}
        ${btn('settings','查看近期提醒')}</div>`;
      m.body.onclick=async e=>{
        const op=e.target.closest('button')?.dataset.agendaOp;
        if(!op||m.body.inert)return;
        m.body.inert=true;
        try{
          if(op==='settings'){m.finish();return open(ctx,'reminders')}
          if(!active||ctx.mode!==live?.mode)return;
          if(['run','options','review','reschedule'].includes(op)){m.finish();await runTask(ctx,current,op);return}
          await request(ctx,'reminders/change',{...current,action:op});
          m.finish();await ctx.refresh();ctx.toast(op==='skip'?'已跳过日程':'提醒已延后 10 分钟');
        }catch(error){if(m.body.isConnected)m.error(error.message);else ctx.toast(error.message)}
        finally{m.body.inert=false}
      };
    }catch(error){m.body.textContent='暂时无法读取这项日程。';m.error(error.message)}
  }
  async function reviewDeliveries(ctx){
    clearBanner();
    const m=window.ByTimeFeatures.layer('近期提醒',ctx.mode==='demo'?'演示数据':'本机提醒','正在核对提醒…');
    m.dialog.classList.add('ag-dialog');
    m.dialog.dataset.deliveryList='';
    try{
      const data=await ctx.api('reminders/history');
      if(!m.body.isConnected)return;
      if(ctx.mode!==live?.mode){m.finish();return}
      const rows=data.deliveries;
      m.body.innerHTML=rows.map((row,i)=>`<div class="ag-line ag-event">
        <button type="button" data-delivery-row="${i}" data-agenda-op="view">${esc(row.label)} · ${esc(clockAt(row.at))}
          <small>${eventStatus(row)}${row.superseded?' · 原时段':''}</small>${lastReceipt(row)}</button>
        </div>`).join('')||'<p>近七天暂无提醒记录。</p>';
      m.body.onclick=e=>{
        const b=e.target.closest('[data-delivery-row]');
        if(!b||ctx.mode!==live?.mode)return;
        const row=rows[b.dataset.deliveryRow];
        const current=!row.superseded&&row.status==='accepted'&&data.events.find(e=>
          e.date===row.date&&e.task===row.task&&e.at===row.at&&e.status==='accepted');
        m.finish();
        details(ctx,current||row);
      };
    }catch{m.body.textContent='暂时无法读取近期提醒。'}
  }
  async function nativeProfile(){
    const bridge=window.pywebview?.api?.reminder_profile;
    if(!bridge||!live||pendingBridge)return;
    const mode=live.state.schedule?.enabled?live.mode:null;
    if(mode===nativeMode)return;
    pendingBridge=true;
    try{if(await bridge(mode))nativeMode=mode}catch{nativeMode=undefined}
    finally{
      pendingBridge=false;
      if(mode!==(live.state.schedule?.enabled?live.mode:null))nativeProfile();
    }
  }
  function surface(ctx,event){
    const el=document.createElement('aside');el.className='ag-banner';el.setAttribute('role','status');
    el.innerHTML=`<button type="button" data-agenda-op="view"><strong>${ctx.mode==='demo'?'演示 · ':''}${esc(event.label)}</strong>
      <small>${clockAt(event.startAt)} · 查看日程</small></button>
      ${event.date===ctx.state.today?btn('run',primary(event.task),true):''}
      ${btn('later','延后 10 分钟')}${event.date===ctx.state.today?btn('reschedule','改时间'):''}${btn('dismiss','关闭')}`;
    el.onclick=async e=>{
      const op=e.target.closest('button')?.dataset.agendaOp;
      if(!op||el.inert||ctx.mode!==live?.mode)return;
      el.inert=true;clearBanner();
      try{
        if(op==='view')return details(live,event);
        if(op==='run'||op==='reschedule')return await runTask(live,event,op);
        await request(ctx,'reminders/change',{...event,action:op});
        if(op==='later')ctx.toast('提醒已延后 10 分钟');
      }catch(error){ctx.toast(error.message)}
    };
    document.body.append(el);
    banner={el,event,timer:setTimeout(clearBanner,60000)};
  }
  async function checkBanner(ctx){
    if(!banner||banner.el.inert||checking)return;
    const old=banner;
    try{
      const found=await resolve(ctx,old.event);
      if(old===banner&&(!found||found.muted||found.quiet||found.syncPending||found.status!=='accepted'||found.channel!=='web'||
          found.taskRevision!==old.event.taskRevision||found.at!==old.event.at))clearBanner();
    }catch{if(old===banner)clearBanner()}
  }
  function openPending(){
    if(!pendingOpen||document.hidden||document.querySelector('dialog[open]'))return;
    const event=pendingOpen;pendingOpen=null;
    if(live?.mode!==event.mode)return;
    if(event.review===true)reviewDeliveries(live);
    else details(live,event);
  }
  async function poll(){
    const ctx=live;
    if(checking||document.hidden||!ctx||document.querySelector('dialog[open]'))return;
    if(pendingOpen)return openPending();
    if(banner)return checkBanner(ctx);
    if(!ctx.state.schedule?.enabled)return;
    checking=true;
    try{
      const {event}=await request(ctx,'reminders/claim',{});
      if(!event)return;
      let shown=null;
      try{
        const checked=await request(ctx,'reminders/validate',event);
        if(same(checked,event)&&checked.status==='claimed'&&checked.at===event.at&&checked.channel==='web'&&
            !checked.muted&&!checked.quiet&&!checked.syncPending&&!document.hidden&&ctx.mode===live.mode&&ctx.isCurrent?.()!==false&&
            !document.querySelector('dialog[open]')){
          surface(ctx,event);
          shown=banner;
          shown.el.inert=true;
        }
      }finally{
        try{
          const receipt=await request(ctx,'reminders/receipt',{...event,outcome:shown?'accepted':'failed'});
          if(shown&&shown===banner){
            if(!same(receipt,event)||receipt.status!=='accepted'||receipt.channel!=='web'||receipt.muted||
                receipt.quiet||receipt.syncPending||document.hidden||ctx.isCurrent?.()===false)clearBanner();
            else shown.el.inert=false;
          }
        }catch{
          if(shown&&shown===banner)clearBanner();
        }
      }
    }catch{/* A disconnected local service can be retried on the next tick. */}finally{checking=false}
  }
  function bind(ctx){
    if(live&&live.mode!==ctx.mode){clearBanner();pendingOpen=null}
    live=ctx;nativeProfile();
    if(banner)checkBanner(ctx);
  }
  window.addEventListener('bytime-reminder',e=>{
    if(!window.pywebview?.api?.reminder_profile||e.detail?.mode!==live?.mode)return;
    if(e.detail.review===true&&document.querySelector('dialog[open][data-delivery-list]'))return;
    pendingOpen=pendingOpen?{mode:live.mode,review:true}:e.detail;
    openPending();
  });
  window.addEventListener('pywebviewready',nativeProfile);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)clearBanner();else poll()});
  document.addEventListener('close',()=>queueMicrotask(openPending),true);
  setInterval(poll,20000);
  window.ByTimeSchedule=Object.freeze({open,bind});
})();
