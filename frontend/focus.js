(() => {
  'use strict';
  const icon=window.btIcon;
  const esc=v=>String(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const button=(key,text,cls='')=>`<button type="button" class="fx-btn ${cls}" data-focus-do="${key}">${text}</button>`;
  function request(ctx,w,action,fields,requestId=crypto.randomUUID()){
    const body=JSON.stringify({id:w.id,date:w.date,action,revision:ctx.state.workoutRevision,requestId,...fields});
    return {body,requestId,date:w.date,action,id:w.id};
  }
  function matches(r,op){
    return r?.ok===true&&r.requestId===op.requestId&&r.action===op.action&&r.date===op.date&&
      r.sourceId===op.id&&Number.isSafeInteger(r.id)&&r.id>0&&typeof r.alreadySaved==='boolean';
  }
  const rejected=e=>e?.status>=400&&e.status<500;
  async function lookup(ctx,op){
    try{
      const r=await ctx.api('workout-step/receipt',{method:'POST',body:op.body});
      if(r?.found===true&&r.alreadySaved===true&&matches(r,op))return r;
      if(r?.found===false&&r.requestId===op.requestId&&Object.keys(r).length===2)return r;
    }catch(e){if(rejected(e))throw e}
    throw Error('暂时无法核对本组，请先查看训练进度。');
  }
  async function submit(ctx,op){
    try{
      const r=await ctx.api('workout-step',{method:'POST',body:op.body});
      if(matches(r,op))return r;
    }catch(e){if(rejected(e))throw e}
    // A lost reply is not an invitation to start another set. This endpoint
    // only reads the existing request and checks the affected row revisions.
    const r=await lookup(ctx,op);
    if(!r.found)throw Object.assign(Error('未查到本组回执，请核对后再试。'),{absent:true});
    return r;
  }
  function step(ctx,w,action,fields={},requestId){
    return submit(ctx,request(ctx,w,action,fields,requestId));
  }
  function counter(key,value,label,step,min,max,optional=false){
    const control=(delta,name,svg)=>`<button type="button" data-delta="${delta}" title="${name}${label}" aria-label="${name}${label}">${icon(svg,21)}</button>`;
    return `<div class="focus-counter"><label for="focus-${key}">${label}</label><div>${control(-step,'减少','minus')}
      <input id="focus-${key}" type="number" name="${key}" inputmode="decimal" min="${min}" max="${max}" step="${key==='reps'?1:'any'}" ${optional?'placeholder="未填"':'required'} value="${value}" >${control(step,'增加','plus')}</div></div>`;
  }
  const timeLabel=s=>Math.floor(s/60)+':'+String(s%60).padStart(2,'0');
  const shown=w=>[
    w.weightUnknown?'负重未填':w.weight>0?w.weight+' 公斤':'',
    w.measure==='seconds'?w.durationSeconds+' 秒':w.measure==='activity'?'已完成':(w.failed?0:w.reps)+' 次'+(w.perSide?'／侧':''),
    w.failedReps?'未完成 '+w.failedReps+' 次':w.failed?'未完成':'',
    w.effort!=null?'强度 '+w.effort:'',w.reserve!=null?'余 '+w.reserve+' 次':''
  ].filter(Boolean).join(' · ');
  function field(name,id,label,value,min,max,step=1,required=false){
    return `<label class="fx-field"><span>${label}</span><input type="number" id="focus-${id}" name="${name}"
      inputmode="${step===1?'numeric':'decimal'}" min="${min}" max="${max}" step="${step}"
      ${required?'required':'placeholder="选填"'} value="${value??''}"></label>`;
  }
  function feedback(w,editing=false){
    return `<div class="focus-pair">${field('effort','effort','主观强度',editing?w.effort:null,1,10,'any')}
      ${field('reserve','reserve','剩余次数',editing?w.reserve:null,0,10)}</div>`;
  }
  const collect=form=>Object.fromEntries([...new FormData(form)].filter(([,v])=>v!=='').map(([k,v])=>[k,Number(v)]));
  async function open(ctx,options={}){
    const m=window.ByTimeFeatures.layer('专注训练',ctx.mode==='demo'?'演示数据':'今日计划','正在读取训练…');
    m.dialog.classList.add('focus-dialog');
    const host=m.body,date=ctx.state.today;
    let session,current,previous,restUntil=0,timer,busy=false,editing=false,dirty=false,checking=false,pending=null;
    let scope=options.session||'',scopeTotal;
    const task=()=>session.agenda.items.find(t=>t.key==='training');
    const held=()=>task().timeHeld;
    const attempts=s=>JSON.stringify([s.retryChoices||[],s.retryFeedback||[]]);
    const status=value=>ctx.api(`daily-task?date=${date}`,{method:'PUT',body:JSON.stringify({
      task:'training',status:value,revision:task().revision
    })});
    const stop=()=>clearInterval(timer);
    const seconds=until=>Math.max(0,Math.ceil((until-Date.now())/1000));
    const valid=s=>s&&s.mode===ctx.mode&&s.today===date&&s.journalVersion===ctx.state.journalVersion&&ctx.isCurrent?.()!==false;
    const showError=message=>{
      stop();host.innerHTML=button('reload','重新读取训练','fx-secondary');m.error(message);
    };
    // A resume from another window can supersede the rest or the next movement.
    // Keep unsubmitted input on screen; a stale step is also rejected server-side.
    async function verify(){
      if(document.hidden||!host.isConnected||busy||!session||checking||pending)return;
      checking=true;
      const first=session;
      try{
        const next=await ctx.api('state');
        if(!host.isConnected||busy||pending||session!==first)return;
        if(!valid(next)){showError('日期或档案已变更，请重新打开训练。');return}
        if(next.workoutRevision!==session.workoutRevision||next.focus?.version!==session.focus?.version||
            next.schedule.minutes!==session.schedule.minutes||attempts(next)!==attempts(session)){
          if(editing||dirty){
            host.querySelectorAll('form button[type=submit], [data-focus-do=replace], [data-focus-retry], [data-focus-do=miss]').forEach(b=>b.disabled=true);
            if(!host.querySelector('[data-focus-do=reload]'))host.insertAdjacentHTML('afterbegin',button('reload','按最新记录继续','fx-secondary'));
            m.error('另一端有更新。核对后再填写这组。');
          }else {session=next;draw()}
        }
      }catch{if(host.isConnected&&!busy)m.error('暂时无法核对进度，保存时会再检查。')}
      finally{checking=false}
    }
    const poll=setInterval(verify,30000);
    document.addEventListener('visibilitychange',verify);
    window.addEventListener('focus',verify);
    m.dialog.addEventListener('close',()=>{
      stop();clearInterval(poll);window.removeEventListener('focus',verify);
      document.removeEventListener('visibilitychange',verify);
    },{once:true});
    function progress(){
      const a=scopeTotal||session.agenda;
      return (held()?'<p class="fx-note">时段待核对 · 仅记录实际组次</p>':'')+
        `<div class="focus-progress"><progress value="${a.completed}" max="${a.total||1}" aria-label="训练进度"></progress>
        <span>${a.completed} / ${a.total} 组</span>${current&&session.focus?'<span data-focus-time></span>':''}</div>`;
    }
    function ticking(){
      const time=host.querySelector('[data-focus-time]'),block=host.querySelector('.focus-rest');
      function tick(){
        if(!host.isConnected){stop();return}
        if(time){
          const left=seconds((session.focus.startedAt+session.schedule.minutes*60)*1000);
          time.textContent=left?'还剩 '+timeLabel(left):'计划用时已到';
        }
        if(block?.isConnected){
          const r=seconds(restUntil);
          if(!r){
            block.remove();
            if(!host.querySelector('[data-focus-do=reload]'))host.querySelectorAll('[data-focus-complete],[data-focus-do=miss],[data-focus-retry]').forEach(b=>b.disabled=false);
            stop();if(time)timer=setInterval(tick,1000);return;
          }
          block.querySelector('[role=timer]').textContent=timeLabel(r);
        }
      }
      if(time||block){timer=setInterval(tick,500);tick()}
    }
    function edit(action){
      stop();m.error('');editing=true;
      const correct=action==='correct',w=correct?previous:current;
      const note=correct?(session.focus?.lastId===w.id?'更正上一组':'更正这条记录'):'未完成';
      host.innerHTML=progress()+`<div class="focus-edit-title"><strong>${esc(w.name)}</strong>${note}</div>
        <form>${counter('weight',w.weightUnknown?'':w.weight,'重量（公斤）',2.5,0,1200,!!w.weightUnknown)}
        <div class="focus-pair">${field('reps','success','成功次数',correct?w.reps:'',correct?1:0,500,1,true)}
          ${field('failedReps','misses','未完成次数',correct?w.failedReps||0:1,correct?0:1,500,1,true)}</div>
        ${feedback(w,correct)}
        <p class="fx-note">${correct?'仅修改这一组。':'只统计成功的次数。填 0 保留原组。'}</p>
        <div class="focus-buttons">${button('cancel','返回','fx-secondary')}<button class="fx-btn fx-primary" type="submit" data-focus-save>${correct?'保存更正':'记录本组'}</button></div></form>`;
      const f=host.querySelector('form');
      f.onsubmit=e=>{
        e.preventDefault();
        const data=collect(f);
        if(correct){
          data.setNumber=w.completedSets;
          for(const name of ['effort','reserve']){
            if(data[name]===w[name])delete data[name];
            else if(data[name]==null&&w[name]!=null)data[name]=null;
          }
          perform('correct',data);
        }else if(data.reps===0){
          delete data.reps;perform('fail',data);
        }else perform('complete',data);
      };
      f.elements.reps.focus({preventScroll:true});
      m.dialog.scrollTop=0;ticking();
    }
    function draw(){
      stop();m.error('');dirty=false;editing=false;
      const {agenda,exercises,workouts,focus}=session;
      const today=workouts.filter(w=>w.date===date);
      const sessions=session.trainingSessions;
      if(!scope&&sessions&&focus?.lastId){
        scope=Object.keys(sessions).find(k=>sessions[k].includes(focus.lastId))||'';
      }
      const ids=scope&&sessions?.[scope];
      if(scope&&!ids)return showError('训练场次已变化，请从今天的训练单重新进入。');
      const byId=new Map(today.map(w=>[w.id,w]));
      const list=ids?ids.map(id=>byId.get(id)).filter(Boolean):today;
      scopeTotal=ids?list.reduce((a,w)=>{
        if(!w.failed){a.total+=w.sets;a.completed+=w.completedSets}return a;
      },{total:0,completed:0}):null;
      const groups=window.ByTimeTraining.groupSets(list.filter(w=>!w.failed));
      current=list.find(w=>(ids||w.id===agenda.exercise)&&!w.done&&!w.failed);
      const attemptsHere=(session.retryChoices||[]).filter(c=>c.id===current?.id);
      const retry=attemptsHere[0];
      const group=groups.find(g=>g.includes(current));
      const rows=groups.flat();
      const finished=['done','skipped'].includes(task().status);
      const completed=rows.filter(w=>w.completedSets);
      const recent=current?.flowAnchor==null?null:list.filter(w=>w.flowAnchor===current.flowAnchor&&
        w.historyOrder&&(w.completedSets||w.failed)).sort((a,b)=>b.historyOrder-a.historyOrder)[0];
      previous=list.find(w=>w.id===focus?.lastId&&(w.completedSets||w.failed))||recent||
        completed.filter(w=>w.flowPosition&&w.flowStart===current?.flowStart).sort((a,b)=>b.flowPosition-a.flowPosition)[0]||
        completed.filter(w=>w.setGroup&&w.setGroup===current?.setGroup).at(-1)||completed.at(-1);
      restUntil=(focus?.restUntil||0)*1000;
      const guarded=(session.retryFeedback||[]).find(r=>r.id===previous?.id);
      const canUndo=!retry&&previous&&(guarded?guarded.canUndo:!previous.failed||previous.id===focus?.lastId);
      const canCorrect=!guarded&&!retry&&previous&&!previous.failed&&!previous.videoTiming&&(previous.measure||'reps')==='reps';
      const lastLabel=focus?.lastId===previous?.id?'上组':recent===previous?'刚记录':'已记';
      const last=previous?`<div class="focus-previous"><div data-focus-last><span>${lastLabel} · ${esc(previous.name)}</span>
        ${previous.historyPending?'<small>本机记录 · 待同步核对</small>':''}
        <strong>${esc(shown(previous))}</strong>${guarded&&!guarded.canUndo&&!retry?'<small>修改或撤销请到原日记核对。</small>':''}</div>${canCorrect?button('correct','更正'):''}</div>`:'';
      const tools=`<footer>${canUndo?button('undo',icon('undo',16)+(previous.failed?'撤销尝试':'撤销一组')):''}
        ${current&&!finished&&!held()&&!retry&&!ids?button('shorten','只改余组'):''}
        ${current&&!finished?button('chat','调整余组 · 和小步聊训练'):''}
        ${retry||ids?button('close','关闭'):button('end',held()||finished?'关闭':'结束训练')}</footer>`;
      if(!current||finished){
        const review=window.ByTimeBenchFeedback.launch(rows,session.benchFeedback);
        host.innerHTML=progress()+`<h3>${current?'本次训练已结束':ids?'本场计划已完成':agenda.total?'今日计划已完成':'暂无待训练动作'}</h3>`+
          last+review+(current?button('resume','继续未完成的组','fx-primary'):'')+tools;
      }else if(retry&&(attemptsHere.length!==1||!retry.canRetry)){
        host.innerHTML=progress()+`<h3>${esc(current.name)} · 失败组待核对</h3>
          <p class="fx-note">请在原日记中核对失败组，再同步最新进度。</p>`+
          button('reload','重新读取训练','fx-primary')+tools;
      }else{
        const w=current, phase=w.setRole?window.ByTimeTrainingImport.phaseLabel(w):w.phase==='warmup'?'热身组':w.phase==='mobility'?'活动度':'正式组';
        const target=window.ByTimeTrainingImport.targetLabel(w),cue=window.ByTimeBenchFeedback.current(session,w);
        const index=w.flowPosition!=null?w.flowPosition+w.completedSets:w.setGroup==null?w.completedSets+1:group.indexOf(w)+1;
        const total=w.flowSize??(w.setGroup==null?w.sets:group.length);
        const options=exercises.filter(x=>x.id!==w.exerciseId).map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('');
        const resting=seconds(restUntil)>0;
        const rest=resting?`<div class="focus-rest"><div><span>组间休息</span><strong role="timer"></strong></div>
          ${button('extend','加 15 秒','fx-secondary')}${button('skip','跳过休息','fx-secondary')}</div>`:'';
        const side=w.perSide?'每侧':w.side==='left'?'左侧':w.side==='right'?'右侧':null;
        host.innerHTML=progress()+rest+`<section class="focus-exercise">${window.ByTimeExerciseMotion.player(w)}<div><h3>${esc(window.ByTimeTrainingImport.displayName(w))}</h3>
          <p>${phase} <strong>${retry?'第 '+retry.setNumber+' 组 · 重试':index+' / '+total}</strong>${side?' · '+side:''}</p></div></section>${last}
          ${retry?'<p class="fx-note">上次失败记录保留。完成后填写这次实际重量和次数。</p>':''}
          ${window.ByTimeBenchFeedback.hint(cue)}
          ${target?`<p class="fx-note" data-focus-target>计划 · ${esc(target)}</p>`:''}
          <form>${w.measure==='activity'?'':`<div class="focus-numbers">${counter('weight',w.weightUnknown?'':w.weight,'重量（公斤）',2.5,0,1200,!!w.weightUnknown)}
            ${w.measure==='seconds'?counter('durationSeconds',w.durationSeconds,'计时（秒）',5,.01,86400):counter('reps',w.reps,'次数（次）',1,1,500)}</div>`}
          ${w.distanceMeters?`<p>距离 ${w.distanceMeters} 米</p>`:''}${w.pain?`<p role="alert">不适记录 · ${esc(w.pain)}</p>`:''}
          ${w.notes?`<p class="fx-note">${esc(w.notes)}</p>`:''}
          <details><summary>记录强度与余力</summary>${feedback(w)}</details>
          <div class="focus-buttons">${!retry&&(w.measure||'reps')==='reps'?button('miss','未完成','fx-secondary'):''}
          ${retry?`<button type="button" data-focus-retry class="fx-btn fx-primary">重试第 ${retry.setNumber} 组并记入</button>`:
            `<button type="submit" data-focus-complete class="fx-btn fx-primary">${icon('check',20)}完成本组</button>`}</div></form>`+
          (retry?'':`<details><summary>替换动作</summary><label class="fx-field">仅替换剩余组，重新填写重量<select data-replacement><option value="">选择动作</option>${options}</select></label>
          ${button('replace','确认替换','fx-secondary')}</details>`)+tools;
        if(resting)host.querySelectorAll('[data-focus-complete],[data-focus-do=miss],[data-focus-retry]').forEach(b=>b.disabled=true);
        const form=host.querySelector('form');
        if(retry)host.querySelector('[data-focus-retry]').onclick=e=>{
          if(!busy&&e.detail<2&&!seconds(restUntil)&&!host.querySelector('[data-focus-do=reload]')&&form.reportValidity())
            perform('complete',{...collect(form),retryOf:retry.failedId});
        };
        form.onsubmit=e=>{
          e.preventDefault();
          if(!retry&&!seconds(restUntil)&&!host.querySelector('[data-focus-do=reload]'))perform('complete',collect(form));
        };
      }
      m.dialog.scrollTop=0;ticking();
      host.querySelector('[data-focus-do=skip],[data-focus-complete]:enabled,[data-focus-do=end]')?.focus({preventScroll:true});
    }
    async function refresh(){
      const snapshot=await ctx.refresh();
      if(!valid(snapshot))throw Error('日期或档案已变更，请重新打开训练。');
      session=snapshot;
    }
    function unresolved(absent){
      stop();
      const label={complete:'保存本组',fail:'记录未完成',undo:'撤销本组',correct:'更正本组',replace:'替换动作'}[pending.action];
      const data=JSON.parse(pending.body),row=session.workouts.find(w=>w.id===pending.id);
      const description=pending.action==='replace'?'换为'+(session.exercises.find(e=>e.id===data.exerciseId)?.name||'所选动作'):
        shown({...row,...data,failed:pending.action==='fail'||row.failed,
          weightUnknown:row.weightUnknown&&data.weight==null,
          ...(['complete','fail'].includes(pending.action)?{effort:data.effort,reserve:data.reserve,failedReps:data.failedReps}:{})});
      host.innerHTML=`<h3>${label}</h3><strong data-focus-pending>${esc(row.name)} · ${esc(description)}</strong>
        <p role="status">${absent?'未查到本次记录。重试前会再次核对。':'暂时无法确认是否已保存。请先核对回执。'}</p>
        <div class="focus-buttons">${button('reload','只看最新进度','fx-secondary')}
          ${absent?button('retry-save','重试原请求','fx-primary'):button('check-save','核对回执','fx-primary')}</div>`;
      m.dialog.scrollTop=0;
    }
    async function recordStep(action,fields){
      const checking=action==='check-save'||action==='retry-save';
      if(checking&&!pending)return false;
      const w=['undo','correct'].includes(action)?previous:current;
      const op=pending||request({state:session},w,action,{...fields,focusVersion:session.focus?.version??null});
      pending=op;
      try{
        if(checking){
          const found=await lookup(ctx,op);
          if(!host.isConnected)return false;
          if(!found.found){
            const next=await ctx.api('state');
            if(!host.isConnected)return false;
            if(!valid(next)||next.workoutRevision!==session.workoutRevision||
              next.focus?.version!==session.focus?.version||attempts(next)!==attempts(session)){
              pending=null;showError('日期、组次或档案已变化，请重新读取。');return false;
            }
            if(action!=='retry-save'){unresolved(true);return false}
            await submit(ctx,op);
          }
        }else await submit(ctx,op);
      }catch(e){
        if(!host.isConnected)return false;
        if(ctx.isCurrent?.()!==false&&!rejected(e)){
          unresolved(!!e.absent);
          return false;
        }
        pending=null;throw e;
      }
      pending=null;
      try{await refresh()}
      catch{
        if(host.isConnected)showError('已收到回执，暂时无法刷新训练。请重新读取。');
        return false;
      }
      return true;
    }
    async function perform(action,fields={}){
      if(busy)return;
      busy=true;m.error('');
      const lock=[...host.querySelectorAll('button,input,select')];lock.forEach(b=>b.disabled=true);
      try{
        if(action==='end'){
          if(!held()&&!['done','skipped'].includes(task().status)){
            await status('done');ctx.toast('训练已结束，仅统计实际完成组');
          }
          m.finish();await ctx.refresh();return;
        }
        if(action==='start'||action==='resume'){
          const old=session?.workoutRevision||ctx.state.workoutRevision;
          await refresh();
          if(!host.isConnected)return;
          if(old===session.workoutRevision&&!held()&&session.agenda.exercise&&!session.focus&&
              (action==='resume'||!['done','skipped'].includes(task().status))){
            await status('active');await refresh();
          }
        }else if(action==='extend'||action==='skip'){
          session.focus=await ctx.api(`schedule/rest?date=${date}`,{method:'POST',body:JSON.stringify({version:session.focus.version,action})});
          const next=await ctx.api('state');
          if(!valid(next))throw Error('日期或档案已变更。');
          if(next.workoutRevision===session.workoutRevision&&next.focus?.version===session.focus?.version&&attempts(next)===attempts(session)){
            restUntil=next.focus.restUntil*1000;
            lock.forEach(b=>b.disabled=false);
            if(seconds(restUntil))host.querySelectorAll('[data-focus-complete],[data-focus-do=miss],[data-focus-retry]').forEach(b=>b.disabled=true);
            stop();ticking();return;
          }
          session=next;
        }else if(action==='reload'){
          pending=null;await refresh();
        }else if(!await recordStep(action,fields))return;
        if(host.isConnected)draw();
      }catch(error){if(host.isConnected)showError(error.message)}
      finally{busy=false}
    }
    host.oninput=()=>{dirty=true};
    host.onclick=e=>{
      const b=e.target.closest('button');if(!b||busy)return;
      if(b.dataset.bt==='bench-feedback'){
        e.stopPropagation();
        return window.ByTimeBenchFeedback.open({...ctx,state:session},b.dataset.id,{fromDay:date});
      }
      if(b.hasAttribute('data-bench-source'))return window.ByTimeBenchFeedback.source(ctx,session.benchFeedback.cue);
      if(b.matches('[data-bt-motion-player]'))return window.ByTimeExerciseMotion.play(b);
      if(b.dataset.delta){
        dirty=true;
        const input=b.parentNode.querySelector('input');
        input.value=Math.max(+input.min,Math.min(+input.max,Number((+input.value+Number(b.dataset.delta)).toFixed(2))));return;
      }
      if(e.detail>1){e.preventDefault();return}
      const a=b.dataset.focusDo;
      if(a==='chat')return window.ByTimeTrainingChat.open({...ctx,state:session},{
        parent:m,date,current:current.id,afterChange:verify,fromFocus:true,
        resumeSession:key=>{
          if(key!==scope&&key){scope=key;perform('reload')}
          else verify();
        }
      });
      if(a==='close')return m.finish();
      if(a==='shorten'){
        m.finish();return window.ByTimeDayAgent.open({...ctx,state:session},{shorten:true,restUntil});
      }else if(a==='miss'||a==='correct'){
        const prior=a==='miss'?collect(host.querySelector('form')):{};
        edit(a);
        for(const key of ['weight','effort','reserve']){
          if(prior[key]!=null)host.querySelector('form').elements[key].value=prior[key];
        }
      }else if(a==='cancel')draw();
      else if(a==='replace'){
        const exerciseId=Number(host.querySelector('[data-replacement]').value);
        if(!exerciseId)return m.error('请选择替换动作。');
        perform('replace',{exerciseId});
      }else if(a)perform(a);
    };
    await perform('start');
  }
  window.ByTimeFocus=Object.freeze({open,step});
})();
