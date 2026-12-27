(() => {
  'use strict';
  const icon=window.btIcon;
  const esc=v=>String(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const button=(key,text,cls='')=>`<button type="button" class="fx-btn ${cls}" data-focus-do="${key}">${text}</button>`;
  function step(ctx,w,action,fields={},requestId=crypto.randomUUID()){
    return ctx.api('workout-step',{method:'POST',body:JSON.stringify({id:w.id,date:w.date,action,
      revision:ctx.state.workoutRevision,requestId,...fields})});
  }
  function counter(key,value,label,step,min,max,optional=false){
    const control=(delta,name,svg)=>`<button type="button" data-delta="${delta}" title="${name}${label}" aria-label="${name}${label}">${icon(svg,21)}</button>`;
    return `<div class="focus-counter"><label for="focus-${key}">${label}</label><div>${control(-step,'减少','minus')}
      <input id="focus-${key}" type="number" name="${key}" inputmode="decimal" min="${min}" max="${max}" step="${key==='reps'?1:'any'}" ${optional?'placeholder="未填"':'required'} value="${value}" >${control(step,'增加','plus')}</div></div>`;
  }
  async function open(ctx){
    const m=window.ByTimeFeatures.layer('专注训练',ctx.mode==='demo'?'演示数据':'今日计划','正在读取训练…');
    m.dialog.classList.add('focus-dialog');
    const host=m.body;
    let session, current, lastId, restUntil=0, timer, busy=false;
    const date=ctx.state.today;
    const held=()=>(session||ctx.state).agenda.items.some(t=>t.key==='training'&&t.timeHeld);
    const status=value=>ctx.api(`daily-task?date=${date}`,{method:'PUT',body:JSON.stringify({
      task:'training',status:value,revision:(session||ctx.state).agenda.items.find(t=>t.key==='training').revision
    })});
    const stop=()=>clearInterval(timer);
    m.dialog.addEventListener('close',stop,{once:true});
    function draw(){
      stop();m.error('');
      const {agenda,exercises,workouts}=session;
      const groups=window.ByTimeTraining.groupSets(workouts.filter(w=>w.date===date&&!w.failed));
      const rows=groups.flat(), group=groups.find(g=>g.some(w=>!w.done));
      current=group?.find(w=>!w.done);
      const previous=rows.find(w=>w.id===lastId&&w.completedSets)||rows.findLast(w=>w.completedSets);
      lastId=previous?.id;
      const tools=`<footer>${previous?button('undo',icon('undo',16)+'撤销一组'):''}${button('end',held()?'退出专注':'结束训练')}</footer>`;
      const progress=(held()?'<p class="fx-note">训练时段待核对 · 仅记录实际组次</p>':'')+`<div class="focus-progress"><progress value="${agenda.completed}" max="${agenda.total||1}" aria-label="训练进度"></progress>${agenda.completed} / ${agenda.total} 组</div>`;
      const remaining=()=>Math.max(0,Math.ceil((restUntil-Date.now())/1000));
      if(!current){
        const feedback=window.ByTimeBenchFeedback.launch(rows,session.benchFeedback);
        host.innerHTML=progress+`<h3>${agenda.total?'今日计划已完成':'暂无待训练动作'}</h3>`+feedback+tools;
      }else if(remaining()){
        host.innerHTML=progress+`<section class="focus-rest"><span>组间休息</span><strong role="timer"></strong><p>下一组 · ${esc(current.name)}</p></section>
          <div class="focus-buttons">${button('extend','加 15 秒','fx-secondary')}${button('skip','跳过休息','fx-primary')}</div>`+tools;
        const update=()=>{
          if(!host.isConnected){stop();return}
          const r=remaining();if(!r){draw();return}
          host.querySelector('[role=timer]').textContent=`${Math.floor(r/60)}:${String(r%60).padStart(2,'0')}`;
        };
        timer=setInterval(update,250);update();
      }else{
        const w=current, phase=w.setRole?window.ByTimeTrainingImport.phaseLabel(w):w.phase==='warmup'?'热身组':w.phase==='mobility'?'活动度':'正式组';
        const target=window.ByTimeTrainingImport.targetLabel(w);
        const cue=window.ByTimeBenchFeedback.current(session,w);
        const index=w.setGroup==null?w.completedSets+1:group.indexOf(w)+1;
        const total=w.setGroup==null?w.sets:group.length;
        const options=exercises.filter(x=>x.id!==w.exerciseId).map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('');
        host.innerHTML=progress+`<section class="focus-exercise">${window.ByTimeExerciseMotion.player(w)}<div><h3>${esc(w.name)}</h3>
          <p>${phase} <strong>${index} / ${total}</strong>${w.perSide?' · 每侧':''}</p></div></section>
          ${window.ByTimeBenchFeedback.hint(cue)}
          ${target?`<p class="fx-note" data-focus-target>计划 · ${esc(target)}</p>`:''}
          <form>${w.measure==='activity'?'':counter('weight',w.weightUnknown?'':w.weight,'重量（公斤）',2.5,0,1200,!!w.weightUnknown)+
            (w.measure==='seconds'?counter('durationSeconds',w.durationSeconds,'计时（秒）',5,.01,86400):counter('reps',w.reps,'次数（次）',1,1,500))}
          ${w.distanceMeters?`<p>距离 ${w.distanceMeters} 米</p>`:''}${w.pain?`<p role="alert">不适记录 · ${esc(w.pain)}</p>`:''}
          ${w.notes?`<p class="fx-note">${esc(w.notes)}</p>`:''}
          <button type="submit" data-focus-complete class="fx-btn fx-primary">${icon('check',20)}完成本组</button></form>
          <details><summary>替换动作</summary><label class="fx-field">仅替换剩余组，重新填写重量<select data-replacement><option value="">选择动作</option>${options}</select></label>
          ${button('replace','确认替换','fx-secondary')}</details>`+tools;
        const form=host.querySelector('form');
        form.onsubmit=e=>{e.preventDefault();perform('complete',Object.fromEntries([...new FormData(form)].filter(([,v])=>v!=='').map(([k,v])=>[k,Number(v)])))};
      }
      m.dialog.scrollTop=0;
      host.querySelector('[data-focus-complete],[data-focus-do=skip],[data-focus-do=end]')?.focus({preventScroll:true});
    }
    async function reload(){
      session=await ctx.refresh();
      if(!session||session.mode!==ctx.mode||session.today!==date)throw Error('日期或档案已变更，请重新打开训练。');
      if(host.isConnected)draw();
    }
    async function perform(action,fields={}){
      if(busy)return;
      busy=true;m.error('');
      const lock=[...host.querySelectorAll('button,input,select')];lock.forEach(b=>b.disabled=true);
      try{
        if(action==='end'){
          if(held()){m.finish();await ctx.refresh();return}
          await status('done');m.finish();await ctx.refresh();ctx.toast('训练已结束，仅统计实际完成组');return;
        }
        if(action==='start'){if(!held())await status('active')}
        else if(action!=='reload'){
          const w=action==='undo'?session.workouts.find(x=>x.id===lastId):current;
          const saved=await step({...ctx,state:session},w,action,fields);
          if(action==='complete'){
            lastId=saved.id;
            restUntil=Date.now()+1000*(w.rest??(w.phase==='mobility'?60:90));
          }else restUntil=0;
        }
        await reload();
      }catch(error){
        stop();host.innerHTML=button('reload','重新读取训练','fx-secondary');m.error(error.message);
      }finally{busy=false}
    }
    host.onclick=e=>{
      const b=e.target.closest('button');if(!b||busy)return;
      if(b.dataset.bt==='bench-feedback'){
        e.stopPropagation();
        return window.ByTimeBenchFeedback.open({...ctx,state:session},b.dataset.id,{fromDay:date});
      }
      if(b.hasAttribute('data-bench-source'))return window.ByTimeBenchFeedback.source(ctx,session.benchFeedback.cue);
      if(b.matches('[data-bt-motion-player]'))return window.ByTimeExerciseMotion.play(b);
      if(b.dataset.delta){
        const input=b.parentNode.querySelector('input');
        input.value=Math.max(+input.min,Math.min(+input.max,Number((+input.value+Number(b.dataset.delta)).toFixed(2))));return;
      }
      if(e.detail>1){e.preventDefault();return}
      const a=b.dataset.focusDo;
      if(a==='skip'){restUntil=0;draw()}
      else if(a==='extend'){restUntil+=15000}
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
