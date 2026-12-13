(() => {
  'use strict';
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const stamp=value=>esc(value.replace('T',' ').slice(0,16));
  const request=(ctx,path,body,method='POST')=>ctx.api(path,{method,body:JSON.stringify(body)});
  const btn=(op,text,primary=false)=>`<button type="button" class="fx-btn ${primary?'fx-primary':'fx-secondary'}" data-agenda-op="${op}">${text}</button>`;
  const clock=(key,label,value)=>`<label class="fx-field">${label}<input type="time" required name="${key}" value="${value}"></label>`;
  const status={scheduled:'待提醒',later:'已延后',cancel:'已取消',sent:'已提醒'};
  const names={settings:'日程',calendar:'忙闲',reminders:'提醒',devices:'设备'};
  const eventTools=(e,i)=>`<div class="ag-line" data-event="${i}"><div>${e.label} · ${e.at.slice(5).replace('T',' ')}<small>${status[e.status]}${e.quiet?' · 免打扰':''}</small></div>
    ${e.status==='cancel'?btn('restore','恢复'):btn('later','延后 10 分')+btn('cancel','取消')}</div>`;
  function conflict(data){
    const s=data.schedule;
    if(!s.conflict)return '';
    return `<section class="ag-conflict"><h3>${s.clock} 训练 · 时段冲突</h3><div>${s.choices.map((c,i)=>btn('choose-'+i,
      (c.date!==data.today?'改至明天 ':'')+c.clock+(c.minutes<s.minutes?' · 缩短至 '+c.minutes+' 分钟':' 开始'))).join('')||'窗口内暂无空档，请调整训练时间。'}</div>
      <p>改期会移动未开始的当日计划。缩短时段后，可在下一练核对调整建议，原有动作保留。</p></section>`;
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
    return `<form data-agenda-alerts><h3>每日提醒</h3>${Object.entries({notifyTraining:'训练前 15 分钟',notifyMeal:'用餐时间',notifyBed:'就寝前 30 分钟'}).map(([k,v])=>`<label class="ag-switch"><input name="${k}" type="checkbox" ${p[k]?'checked':''}>${v}</label>`).join('')}
      <div class="ag-grid">${clock('quietFrom','免打扰开始',p.quietFrom)}${clock('quietTo','免打扰结束',p.quietTo)}</div>
      <p>起止相同则关闭免打扰。桌面版最小化到托盘后仍可提醒，完全退出后停止。网页版仅在页面可见时提示。</p>
      <button class="fx-btn fx-primary">保存提醒</button></form><h3>近期提醒</h3>${data.events.map(eventTools).join('')||'<p>暂无提醒。训练提醒需先保存训练计划。</p>'}`;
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
  async function open(ctx,section='settings'){
    const m=window.ByTimeFeatures.layer('日程与提醒',ctx.mode==='demo'?'演示数据':'个人档案','正在读取…');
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
      }catch(error){m.error(error.message)}finally{busy=false;host.inert=false}
    }
    host.onsubmit=e=>{
      e.preventDefault();const form=e.target, values=Object.fromEntries(new FormData(form));
      if(form.matches('[data-agenda-busy]'))return save(`schedule/busy?date=${values.day}`,{start:values.start,end:values.end},'已添加忙碌时段');
      if('duration' in values)values.duration=Number(values.duration);
      for(const field of form.querySelectorAll('[type=checkbox]'))values[field.name]=field.checked;
      save('schedule',values,'已保存','PUT');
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
      if(op==='metric')return window.ByTimeFeatures.open('metrics',ctx);
      if(op==='import'&&pending){
        const {kind,payload}=pending;
        if(kind==='devices')payload.overwrite=!!host.querySelector('[data-overwrite]')?.checked;
        save(kind+'/import',payload,'已导入日程');return;
      }
      if(op.startsWith('remove-'))return save('schedule/remove',{id:Number(op.slice(7))},'已移除时段');
      if(op.startsWith('choose-')){
        const choice=data.schedule.choices[Number(op.slice(7))];
        return save('schedule/choose?date='+data.today,{choice,token:data.schedule.token},`已安排 ${choice.date} ${choice.clock} · ${choice.minutes} 分钟`);
      }
      const row=b.closest('[data-event]');if(row)save('reminders/change',{...data.events[row.dataset.event],action:op},'已更新提醒');
    };
    try{await load()}catch(error){m.error(error.message)}
  }
  let live,checking=false,nativeMode;
  let pendingBridge=false;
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
  async function poll(){
    const ctx=live;
    if(checking||document.hidden||!ctx?.state.schedule?.enabled||document.querySelector('dialog[open],.ag-banner'))return;
    checking=true;
    try{
      const {event}=await request(ctx,'reminders/claim',{});
      if(!event||ctx.mode!==live.mode)return;
      const el=document.createElement('aside');el.className='ag-banner';el.setAttribute('role','status');
      el.innerHTML=`<strong>${ctx.mode==='demo'?'演示 · ':''}${event.label}</strong>${btn('later','延后 10 分')}${btn('cancel','关闭')}`;
      document.body.append(el);
      const timeout=setTimeout(()=>el.remove(),60000);
      el.onclick=async e=>{const b=e.target.closest('button');if(!b)return;
        el.inert=true;try{await request(ctx,'reminders/change',{...event,action:b.dataset.agendaOp})}catch(error){ctx.toast(error.message)}finally{clearTimeout(timeout);el.remove()}};
    }catch{/* A disconnected local service can be retried on the next tick. */}finally{checking=false}
  }
  function bind(ctx){
    if(live&&live.mode!==ctx.mode)document.querySelector('.ag-banner')?.remove();
    live=ctx;nativeProfile();
  }
  window.addEventListener('pywebviewready',nativeProfile);
  setInterval(poll,20000);
  window.ByTimeSchedule=Object.freeze({open,bind});
})();
