/* One local conversation per profile, date and evidenced workout session. */
(() => {
  'use strict';
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[c]);
  const icon = window.btIcon;
  const button = (key, label, cls='') =>
    `<button type="button" class="tc-btn ${cls}" data-tc="${key}">${label}</button>`;
  const headers = {'X-ByTime':'training-chat'};
  const empty = '先告诉我今天想练什么、能练多久，也可以从上次做过的动作开始。';
  const inputMemory = new Map();
  const shouldSend=(e,composing)=>e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&!composing&&e.keyCode!==229&&!e.repeat;
  const exportName=data=>data.date+'-'+data.title.replace(/[<>:"/\\|?*\x00-\x1F]/g,'_')+(data.draft?'-草稿':'')+'.txt';
  function exportText(data,key){
    if(key==='bt')return data.btText;
    if(key==='remaining')return data.remainingText;
    if(key==='txt'||key==='copy')return data.text;
    const index=key.startsWith('past-')?Number(key.slice(5)):null;
    const m=index!=null?data.messages[index]:null;
    if(m?.snapshot)return `第 ${index+1} 条回复时的已保存快照\n${m.snapshot}`;
    const v=data.versions.find(item=>item.index===(m?.edition??Number(key.slice(4))));
    if(!v||(!m&&!key.startsWith('old-')))return '';
    return `第 ${v.index} 版（历史${m?.wasDraft?'草稿':''}快照）\n${v.text}`;
  }
  const flags = data => [data.status, data.draft && data.edition ? '第 '+data.edition+' 版' : '',
    data.minutes ? data.minutes+' 分钟' : '', data.failed ? data.failed+' 次未完成尝试' : ''].filter(Boolean).join(' · ');
  const actions = data => `<div class="tc-tools">
    ${data.text ? button('copy', icon('file',15)+(data.draft?'复制草稿':'复制训练单')) + button('txt','导出 TXT') : ''}
    ${data.canUndo ? button('undo',icon('undo',15)+'撤销上次修改') : ''}
    ${data.draft ? button('apply',data.savedText?'应用修改':'采用计划','tc-primary') : ''}
    ${data.canStart ? button('start',icon('play',15)+(data.savedStatus==='训练中'?'继续训练':'开始训练'),'tc-primary') : ''}
    </div>`;
  function sheet(data) {
    const oldText = data.savedText && data.draft ?
      `<details class="tc-compare"><summary>已保存 · ${esc(data.savedStatus)}，展开对照</summary><pre>${esc(data.savedText)}</pre></details>` : '';
    const rows = data.rows.map((r,i)=>`<button type="button" data-tc-row="${i}"
        class="tc-row${r.changed?' tc-changed':''}${r.done?' tc-done':''}" ${r.done?'disabled':''}>
        <span class="tc-no">${r.done?icon('check',14):String(i+1).padStart(2,'0')}</span>
        <span class="tc-move"><b>${esc(r.name)}</b><small>${esc(r.stage)}${r.perSide?' · 每侧':r.side==='left'?' · 左侧':r.side==='right'?' · 右侧':''}${r.suggested?` · <em>${esc(r.source)}</em>`:''}</small></span>
        <span class="tc-load">${esc(r.load)}</span><span class="tc-dose">${esc(r.dose)}</span>
        <span class="tc-effort">${esc(r.intensity || '—')}<small>${esc(r.breakText || '休息未填')}</small></span>
        ${r.cue ? `<small class="tc-cue">${esc(r.cue)}</small>` : ''}
        ${r.actual ? `<small class="tc-cue">已记 · ${r.actual.weightUnknown?'负重未填':esc(r.actual.weight)+'kg'} × ${esc(r.actual.durationSeconds?r.actual.durationSeconds+'秒':r.actual.reps+'次')}${r.actual.effort?' · RPE '+esc(r.actual.effort):''}${r.actual.failedReps?' · 未完成 '+esc(r.actual.failedReps)+' 次':''}</small>` : ''}
      </button>`).join('');
    return `<header class="tc-sheet-head"><div><h3>${esc(data.title)}</h3>
      <p>${esc(flags(data))} · ${data.total} 组</p></div>${data.status!=='已结束'?button('add','＋ 加动作'):''}</header>
      <div class="tc-scroll tc-sheet-scroll" tabindex="0">
        ${oldText}
        ${data.recent ? `<p class="tc-delta"><b>最近改动</b> ${esc(data.recent)}</p>` : ''}
        ${rows?`<div class="tc-row tc-columns"><span></span><span>动作 / 阶段</span><span>重量</span><span>组×次</span><span>目标 / 休息</span></div>${rows}`:
          `<div class="tc-empty">${data.draft?'这版将移除全部未做组。':'这天还没有训练单。'}<br>${data.draft?'采用前请核对原计划。':'可以直接聊，也可以点「加动作」。'}</div>`}
        <details class="tc-exports"><summary>导入版、余组与历史版本</summary>
          ${data.text?`<p>旧版可能只识别基础动作，无法保留器械、停顿与强度上限。请在新版选择「导入训练 → 训练计划」。</p>
          ${button('bt','复制 BT 导入版')}${data.completed&&data.remainingText?button('remaining','只复制余组'):''}`:''}
          ${data.versions.slice().reverse().map(v=>`<details><summary>第 ${v.index} 版 · ${v.adopted?'采用时快照':'草稿快照'}</summary>
            <pre>${esc(v.text)}</pre>${button('old-'+v.index,'复制第 '+v.index+' 版')}</details>`).join('')}
        </details>
        <small class="tc-footnote">${esc(data.sync)} · 变式、动作要求、疲劳偏好与对话仅留本机</small>
      </div>
      ${actions(data)}`;
  }
  function thread(data) {
    const intro = data.savedText ? `${esc(data.title)}，已完成 ${data.completed} 组。可以直接问上一练，或告诉我要改哪一组。` : empty;
    return (data.messages.length?'':`<div class="tc-greeting">${icon('spark',24)}<h3>今天怎么练？</h3><p>${intro}</p></div>`) +
      data.messages.map((m,i)=>{
        const latest=i===data.messages.length-1;
        const version=data.versions.find(v=>v.index===m.edition);
        const show=m.showText&&(m.snapshot??version?.text);
        const current=latest&&show===data.text&&!!m.wasDraft===data.draft;
        const caption=m.edition?'第 '+m.edition+' 版'+(m.wasDraft?'草稿快照':'采用时快照'):'第 '+(i+1)+' 条回复时的已保存快照';
        const retry=!data.draft&&!data.stale&&m.user&&/[×xX*✕]\s*\d/.test(m.user)&&
          /没有明确指定|还包含其他要求|请只指定一个动作|原计划未变|保留当前计划|没有定位到/.test(m.reply);
        const copy=show?`<details class="tc-inline" ${current&&!data.draft?'open':''}>
          <summary>${current?(data.draft?'草稿':'纯文字'):caption}</summary>
          <pre>${esc(show)}</pre>${button(current?'copy':'past-'+i,current?(data.draft?'复制草稿':'复制训练单'):'复制此版本')}</details>`:'';
        return `${m.user?`<div class="tc-user">${esc(m.user)}</div>`:''}
          <div class="tc-answer"><div class="tc-by">${icon('spark',15)}小步 <small>${esc(m.engine)}</small></div>
          <p>${esc(m.reply)}</p>${copy}
          ${retry ? button('retry-plan-'+i,'用这条生成草稿'):''}
          ${latest && data.draft ? (m.preservedDraft?'<small>保留第 '+esc(m.preservedDraft)+' 版草稿，这条没有改动。</small>':
            button('apply',data.savedText?'应用修改':'采用计划','tc-primary')):''}
          ${latest && data.asked && !data.feedback && !data.rating && /累不累/.test(m.reply)?
            `<div class="tc-chips">${button('fresh','今天不累')}${button('tired','今天有点累')}</div>`:''}</div>`;
      }).join('');
  }

  function editor(ctx, parent, row, submit) {
    const target = row?.targets?.effort || [];
    const field = (name,label,value,min,max,step='any',required=false)=>`<label class="fx-field">
      <span>${label}</span><input type="number" name="${name}" min="${min}" max="${max}" step="${step}"
      value="${esc(value)}" ${required?'required':''}></label>`;
    const timer = row?.measure==='seconds';
    const exercises = ctx.state.exercises.map(x=>`<option value="${x.id}" ${row?.exerciseId===x.id?'selected':''}>${esc(x.name)}</option>`).join('');
    const modal = window.ByTimeFeatures.layer(row?'调整这行':'加动作','训练单 · 编辑草稿',
      `<form class="fx-form">
        <label class="fx-field"><span>动作</span><select name="exerciseId">${exercises}</select></label>
        ${row && row.sets>1?`<label class="fx-field"><span>修改范围</span><select name="index"><option value="">这一行全部 ${row.sets} 组</option>
          ${row.keys.map((_,i)=>`<option value="${i+1}">仅第 ${i+1} 组</option>`).join('')}</select></label>`:''}
        <div class="fx-fieldgrid">
          ${!row?field('sets','组数',1,1,100,1,true):''}
          ${field('weight','重量（公斤）',row?.weightUnknown?'':row?.weight,0,1200)}
          ${timer?field('durationSeconds','每组秒数',row.durationSeconds,.01,86400,'any',true):
            field('reps','每组次数',row?.reps??1,1,500,1,true)}
          ${field('rest','休息（秒）',row?.rest,0,3600,1)}
          ${row?field('effort','目标主观强度',target[0],1,10)+field('effortMax','区间上限（可选）',target[1],1,10):''}
        </div>
        ${row?`<label><input type="checkbox" name="ceiling" ${row.technique?.ceiling?'checked':''}> 目标强度为上限</label>`:''}
        <p class="fx-note">仅修改草稿。更换动作后请重新核对重量，已完成的组不受影响。</p>
        <div class="fx-form-foot">${row?button('remove','移除所选组'):''}<button type="submit" class="fx-btn fx-primary">更新草稿</button></div>
      </form>`, parent);
    const form = modal.body.querySelector('form');
    form.elements.exerciseId.onchange=()=>{form.elements.weight.value=''};
    const save=async remove=>{
      const v=Object.fromEntries(new FormData(form)), fields={};
      if (!remove) {
        for(const key of ['exerciseId','weight','reps','durationSeconds','rest','sets']){
          if(v[key] && (!row || Number(v[key])!==row[key] ||
              (key==='weight'&&(row.weightUnknown||Number(v.exerciseId)!==row.exerciseId))))fields[key]=Number(v[key]);
        }
        if(row && (v.effort!==String(target[0]??'')||v.effortMax!==String(target[1]??'')||!!v.ceiling!==!!row.technique?.ceiling)){
          fields.effort=v.effort?Number(v.effort):null;
          fields.effortMax=v.effortMax?Number(v.effortMax):null;
          fields.ceiling=!!v.ceiling;
        }
        if(!Object.keys(fields).length){modal.finish();return}
      }
      form.inert=true;
      try {
        await submit(remove?'remove':row?'edit':'add',{key:row?.key,index:v.index?+v.index:null,fields});
        modal.finish();
      }catch(e){modal.error(e.message)}
      finally{form.inert=false}
    };
    form.onsubmit=e=>{e.preventDefault();save(false)};
    if(row) form.querySelector('[data-tc=remove]').onclick=()=>save(true);
  }

  async function open(ctx, options={}) {
    const modal=window.ByTimeFeatures.layer('和小步聊训练',ctx.mode==='demo'?'演示数据':'本机训练日记',
      `<div class="tc-banner" data-tc-top></div><div class="tc-main">
      <section class="tc-chat"><div class="tc-scroll tc-log" role="log" aria-label="训练对话" tabindex="0"></div>
        <div class="tc-compose">
          <div class="tc-chips">${['今天练什么','按上次安排','只改剩余组','给我可复制版'].map((s,i)=>button('quick-'+i,s)).join('')}</div>
          <div data-tc-model>本机模式 · 输入只在这台电脑处理</div>
          <div class="tc-input"><textarea rows="2" data-tc-input aria-label="说说这次训练" placeholder="想怎么练？也可粘贴多个动作和组次" maxlength="1200"></textarea>
          ${button('send','发送','tc-primary')}</div>
          <div class="tc-bottom"><span data-tc-state role="status">回车发送 · 换行请按上档键和回车</span>
          <button type="button" class="tc-btn" data-tc-cancel hidden>停止等待</button>
          ${button('preferences','偏好与对话')}</div>
          <div data-tc-failure role="alert" hidden></div>
        </div>
      </section>
      <section class="tc-plan" aria-label="训练单"></section></div>`,options.parent);
    modal.dialog.classList.add('tc-dialog');
    const body=modal.body, find=q=>body.querySelector(q);
    const log=find('.tc-log'), input=find('[data-tc-input]'), top=find('[data-tc-top]'), plan=find('.tc-plan');
    const notice=s=>find('[data-tc-state]').textContent=s||'';
    const failure=find('[data-tc-failure]');
    function showFailure(message=''){
      failure.textContent=message;
      failure.hidden=!message;
    }
    let date=options.date||ctx.state.today, data, busy=false, generation=0, composing=false, modified=false;
    let owner='', closed=false;
    const valid=()=>modal.dialog.isConnected&&ctx.isCurrent?.()!==false;
    const call=(route,fields)=>ctx.api(route,{headers,...(fields?{method:'POST',body:JSON.stringify(fields)}:{})});
    const engineNode=find('[data-tc-model]'),sendButton=find('[data-tc=send]');
    let engine='', services=[], draftRequest=null, previewId=0, debounce, waiting=null;
    const stopButton=find('[data-tc-cancel]');
    function engines(result){
      if(result.providers){
        services=result.providers.filter(p=>p.engine!=='codex'||window.pywebview?.api?.send_training_text);
        if(!engine||(engine!=='local'&&!services.some(p=>p.engine===engine)))engine=services[0]?.engine||'local';
        engineNode.innerHTML=services.length?`<div class="tc-engine"><select aria-label="训练对话方式" data-tc-engine>
          <option value="local">本机模式</option>${services.map(p=>`<option value="${p.engine}">${esc(p.label)}</option>`).join('')}
          </select><span data-tc-scope></span></div><div data-tc-outbound></div>`:
          `本机模式 · ${ctx.mode==='demo'?'演示档案不外发':'未接入文字模型，可在「我的」配置'}`;
        if(services.length){
          const select=find('[data-tc-engine]');
          select.value=engine;
          select.onchange=()=>{engine=select.value;preview()};
        }
      }
      preview();
    }
    function preview(){
      const ticket=++previewId;
      draftRequest=null;clearTimeout(debounce);
      const scope=find('[data-tc-scope]'),out=find('[data-tc-outbound]');
      const service=services.find(p=>p.engine===engine);
      sendButton.disabled=busy||!data?.session||!!service&&!!input.value.trim();
      if(!busy)notice('回车发送 · 换行请按上档键和回车');
      if(out)out.replaceChildren();
      if(!service){
        if(scope)scope.textContent='仅此电脑 · 不发送给模型';
        sendButton.textContent='发送';return;
      }
      const text=input.value.trim();
      const gpt=engine==='codex'||/gpt/i.test(service.label);
      scope.textContent=service.destination+' · 讨论训练与修改草稿';
      sendButton.textContent=gpt?'发送给 GPT':'发送给模型';
      out.textContent='仅发送本轮问题和必要训练摘要，使用所选服务额度。';
      if(!text||!data?.session)return;
      const fields={text,engine,action:'say',session:data.session,version:data.version,requestId:crypto.randomUUID()};
      out.textContent='正在本机准备本次摘要…';
      debounce=setTimeout(async()=>{
        try{
          const result=await call('training-chat/preview?date='+date,fields);
          if(!valid()||ticket!==previewId||input.value.trim()!==text)return;
          if(result.localOnly){
            draftRequest={fields,localOnly:true};
            sendButton.textContent='本机处理';
            out.textContent='此操作只读写本机，不发送给外部模型。';
          }else{
            draftRequest={fields,previewToken:result.previewToken};
            out.innerHTML=`<details><summary>本次发送问题和相关训练摘要 · 展开核对</summary>
              <p>点击发送仅授权这一次，可能消耗服务额度。不会读取其他聊天。</p><pre></pre></details>`;
            out.querySelector('pre').textContent=JSON.stringify(JSON.parse(result.summary),null,2);
            notice('回车或点击即授权本次发送 · 可能使用服务额度');
          }
          sendButton.disabled=busy;
        }catch(e){
          if(ticket===previewId&&valid())out.textContent=e.message+' 可以切回本机模式。';
        }
      },160);
    }
    input.addEventListener('input',()=>{showFailure();preview()});
    async function external(request){
      const fields={...request.fields,previewToken:request.previewToken,confirm:true};
      waiting={fields,date};
      stopButton.hidden=false;
      stopButton.disabled=false;
      if(fields.engine==='codex'){
        const response=await window.pywebview.api.send_training_text(date,fields);
        if(!response||response.error)throw Object.assign(Error(response?.error||'未收到本机回复，请核对训练单。'),{status:response?.status});
        return response;
      }
      return call('training-chat/model?date='+date,fields);
    }
    async function cancel(visible){
      const task=waiting;
      if(!task)return;
      stopButton.disabled=true;
      try{
        // Address the original profile even if the UI has just switched owner.
        // This endpoint can only retire an existing request, never send one.
        const resp=await fetch('/api/training-chat/cancel?mode=personal&date='+task.date,{
          method:'POST',headers:{...headers,'Content-Type':'application/json'},
          body:JSON.stringify(task.fields),keepalive:true
        });
        if(!resp.ok)throw Error();
        const result=await resp.json();
        if(!visible||!valid()||waiting!==task)return;
        waiting=null;stopButton.hidden=true;
        ++generation;
        if(!result.cancelled){
          await load(data.session);
          notice('回复已经到达，请核对最新训练单。');return;
        }
        lock(false);preview();notice('已停止等待，不会采用迟到的回复。已发送的内容无法撤回。');
      }catch{
        if(visible&&valid()&&waiting===task){
          stopButton.disabled=false;
          notice('未收到停止回执，请稍后重试。');
        }
      }
    }
    const abandon=()=>cancel(false);
    stopButton.onclick=()=>cancel(true);
    window.addEventListener('pagehide',abandon);
    const remember=()=>{
      if(owner)inputMemory.set(owner,{text:input.value,engine,expanded:body.classList.contains('tc-expanded'),
        scroll:log.scrollTop,sheet:find('.tc-sheet-scroll')?.scrollTop||0});
      if(inputMemory.size>12)inputMemory.delete(inputMemory.keys().next().value);
    };
    const lock=value=>{
      busy=value;
      for(const b of body.querySelectorAll('button:not(.tc-done),input,select'))b.disabled=value;
      input.readOnly=value;
      if(!value)sendButton.disabled=!data?.session||engine!=='local'&&!!input.value.trim()&&!draftRequest;
    };
    const tick=()=>{
      const timer=find('[data-tc-rest]');
      if(timer){
        const left=Math.max(0,Math.ceil(data.restUntil-Date.now()/1000));
        timer.textContent=left?'休息 '+Math.floor(left/60)+'分'+String(left%60).padStart(2,'0')+'秒':'';
      }
    };
    const ticker=setInterval(tick,500);
    modal.dialog.addEventListener('close',()=>{
      clearInterval(ticker);clearTimeout(debounce);remember();
      window.removeEventListener('pagehide',abandon);abandon();
      if(!closed && modified)options.afterChange?.();
    },{once:true});

    function draw(result, entering=false){
      const before=entering?0:find('.tc-sheet-scroll')?.scrollTop;
      data=result;
      showFailure();
      owner=[ctx.mode,ctx.state.journalVersion,date,data.session].join('|');
      const memory=inputMemory.get(owner);
      if(entering){
        input.value=memory?.text||'';
        if(memory?.engine)engine=memory.engine;
        body.classList.toggle('tc-expanded',!!memory?.expanded);
      }
      engines(result);
      const sessions=data.sessions.length>1?`<select data-tc-session aria-label="训练场次">
        <option value="" disabled ${!data.session?'selected':''}>选一场训练</option>${data.sessions.map((s,i)=>
          `<option value="${esc(s.key)}" ${s.key===data.session?'selected':''}>${i+1} · ${esc(s.label)}</option>`).join('')}</select>`:'';
      const feedback=[data.feedback,data.rating!=null?'日记疲劳 '+data.rating+' 级':''].filter(Boolean).join(' · ');
      top.innerHTML=`<div class="tc-context"><input type="date" lang="zh-CN" aria-label="训练日期" data-tc-date value="${date}">
        ${sessions}<b>${esc(data.main||'未选主项')}</b><span>${esc(data.status)} · ${data.completed}/${data.total} 组</span>
        <span data-tc-rest></span>${button('toggle','训练单 · '+data.total+' 组','tc-toggle')}</div>
        <div class="tc-sub">${esc(data.current||'')}${feedback?'　'+esc(feedback):''}
          ${data.stale?'草稿依据已变化，已显示最新日历。'+button('discard','放弃旧草稿'):''}
          ${data.locked?' · 原计划已锁定':''}${data.held?' · 等待日记核对':''}</div>`;
      const dateInput=find('[data-tc-date]');
      if(body.classList.contains('tc-expanded'))find('[data-tc=toggle]').textContent='返回对话';
      dateInput.onchange=()=>{if(dateInput.value){remember();date=dateInput.value;load()}};
      if(sessions)find('[data-tc-session]').onchange=e=>{remember();load(e.target.value)};
      tick();
      log.innerHTML=data.session?thread(data):'<p class="tc-empty">这天有多场训练，请先选一场。</p>';
      plan.innerHTML=sheet(data);
      requestAnimationFrame(()=>{
        if(!valid()||data!==result)return;
        log.scrollTop=entering&&memory?memory.scroll:log.scrollHeight;
        find('.tc-sheet-scroll').scrollTop=entering?memory?.sheet||0:before||0;
      });
      input.disabled=!data.session;
      if(!entering)notice('训练记录 · '+data.sync);
    }
    async function load(session, current){
      const callId=++generation;
      lock(true);modal.error('');
      try{
        const query=new URLSearchParams({date,...(session?{session}:current?{current}:{})});
        const result=await call('training-chat?'+query);
        if(!valid()||callId!==generation)return;
        draw(result,true);
      }catch(e){
        if(valid()&&callId===generation){
          data=null;plan.replaceChildren();log.replaceChildren();
          top.innerHTML=button('reload','重新读取');modal.error(e.message);
        }
      }finally{if(valid()&&callId===generation)lock(false)}
    }
    async function change(action, extra={}, request=null){
      if(busy||!data?.session)throw Error('请先核对当前场次。');
      const fields={action,version:data.version,session:data.session,requestId:crypto.randomUUID(),...extra};
      const callId=++generation;
      lock(true);modal.error('');notice('正在核对训练单…');
      try{
        if(request)notice('正在等模型回复，停止等待无法撤回已发送的内容');
        const result=request?await external(request):await call('training-chat?date='+date,fields);
        if(!valid()||callId!==generation)return;
        if(action==='say'||action==='clear')input.value='';
        if(action==='clear')inputMemory.delete(owner);
        const changed=result.savedText!==data.savedText||result.completed!==data.completed||result.failed!==data.failed;
        draw(result);
        if(changed){
          modified=true;
          try{await ctx.refresh()}catch{notice('已保存，请重新读取主页')}
        }
      }catch(e){
        if(!valid()||callId!==generation)return;
        if(e.status===409){remember();await load(data.session)}
        else if(request)preview();
        throw e;
      }finally{
        if(waiting&&waiting.fields.requestId===request?.fields.requestId){waiting=null;stopButton.hidden=true}
        if(valid()&&callId===generation)lock(false);
      }
    }
    function settings(){
      const layer=window.ByTimeFeatures.layer('偏好与对话','本机 · 当前档案',
        `<label class="tc-pref"><input type="checkbox" ${data.askFirst?'checked':''}> 调整前先确认当日疲劳</label>
        <p class="fx-note">仅沿用偏好。今天的回答不换算成评分，不会带到下一天。</p>
        <p class="fx-note">清除选中日期和场次的对话、草稿、撤销信息及当天口述疲劳。已采用的训练单和实绩保留。</p>
        ${button('clear','清除本机对话')}`,modal);
      layer.body.querySelector('input').onchange=e=>{
        change('preference',{askFirst:e.target.checked}).then(layer.finish).catch(e=>layer.error(e.message));
      };
      layer.body.querySelector('button').onclick=()=>{
        if(window.confirm('清除这场训练的本机对话、草稿和当天口述疲劳？训练记录保留。'))
          change('clear').then(layer.finish).catch(e=>layer.error(e.message));
      };
    }
    async function copy(key){
      const text=exportText(data,key);
      const snapshot=key.startsWith('past-')||key.startsWith('old-');
      if(!text)return notice(snapshot?'这条消息的快照已经过期':'当前没有可复制的训练单');
      if(key==='txt'){
        const url=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}));
        const link=document.createElement('a');link.href=url;
        link.download=exportName(data);
        body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
        notice('已请求保存，请核对文件位置');return;
      }
      try{await navigator.clipboard.writeText(text);notice('已复制'+(snapshot?'历史快照':data.draft?'草稿':'训练单'))}
      catch{
        const layer=window.ByTimeFeatures.layer('选中文字复制','剪贴板不可用',
          '<label class="fx-field"><span>训练单</span><textarea readonly rows="12"></textarea></label>'+button('all','全选文字'),modal);
        const box=layer.body.querySelector('textarea');
        box.value=text;box.select();layer.body.querySelector('button').onclick=()=>box.select();
      }
    }

    async function send(value,local=false){
      const text=(value??input.value).trim();
      if(!text||busy||!valid())return;
      if(value!=null && input.value.trim()){
        input.value+='\n'+value;preview();input.focus();return;
      }
      if(!local&&engine!=='local'&&value!=null){
        input.value=text;preview();input.focus();notice('核对摘要后发送');return;
      }
      if(!local&&engine!=='local'&&(!draftRequest||draftRequest.fields.text!==text)){
        notice('请先核对本次发送摘要');return;
      }
      try{
        showFailure();
        await change('say',{text},local||engine==='local'||draftRequest.localOnly?null:draftRequest);
        input.focus({preventScroll:true});
      }
      catch(e){
        modal.error(e.message);
        showFailure(e.message||'未收到回复，请核对训练单。输入已保留。');
        notice('未确认保存，请核对最新训练单');
      }
    }
    input.oncompositionstart=()=>{composing=true};
    input.oncompositionend=()=>{composing=false};
    input.onkeydown=e=>{
      if(!shouldSend(e,composing))return;
      e.preventDefault();send();
    };
    body.onclick=async e=>{
      const b=e.target.closest('button');
      if(!b||busy||e.detail>1)return;
      const key=b.dataset.tc;
      if(!key&&!b.hasAttribute('data-tc-row'))return;
      try{
        if(key==='reload')return load();
        if(!data?.session)return;
        if(b.hasAttribute('data-tc-row')||key==='add')return editor(ctx,modal,data.rows[+b.dataset.tcRow],change);
        if(key==='toggle'){
          const shown=body.classList.toggle('tc-expanded');
          b.textContent=shown?'返回对话':'训练单 · '+data.total+' 组';return;
        }
        if(key==='preferences')return settings();
        if(key==='send')return send();
        if(key.startsWith('retry-plan-')){
          const prior=data.messages[Number(key.slice(11))]?.user;
          if(!prior||data.draft||data.stale)return;
          if(input.value.trim()){notice('请先处理输入框里的内容，原文已保留');input.focus();return}
          return send(prior,true);
        }
        if(key.startsWith('quick-'))return send(b.textContent,key!=='quick-1');
        if(key==='fresh'||key==='tired')return send(b.textContent,true);
        if(['copy','bt','txt','remaining'].includes(key)||key.startsWith('old-')||key.startsWith('past-'))return await copy(key);
        if(key==='start'){
          const query=new URLSearchParams({date,session:data.session});
          const checked=await call('training-chat?'+query);
          if(!valid())return;
          if(checked.version!==data.version||!checked.canStart){
            draw(checked);notice('训练已有更新，请核对后继续。');return;
          }
          const scope=data.sessions.length>1?data.session:'';
          if(options.fromFocus){closed=true;modal.finish();options.resumeSession?.(scope);return}
          const state=await ctx.refresh();
          if(!state||!valid()||state.today!==date)throw Error('日期或档案已变化，请重新打开。');
          closed=true;modal.finish();options.parent?.finish();
          return window.ByTimeFocus.open({...ctx,state},{session:scope});
        }
        await change(key);
      }catch(error){modal.error(error.message)}
    };
    await load(null,options.current);
    if(valid())input.focus({preventScroll:true});
  }
  window.ByTimeTrainingChat=Object.freeze({open,shouldSend,exportName,exportText});
})();
