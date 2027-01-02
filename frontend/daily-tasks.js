(() => {
  'use strict';
  const icon = window.btIcon;
  const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const labels = {done:'已完成',skipped:'已跳过',active:'进行中',planned:'已计划'};
  const symbols = {training:'barbell',recovery:'heart',measure:'scale',bed:'moon'};
  const meal = task => !symbols[task.key];
  const button = (key, label, text, cls='') => `<button class="${cls}" type="button" data-task-do="${key}" aria-label="${label}" title="${label}">${text}</button>`;
  let pinned, owner, selectedWhilePending;
  const pending=t=>t?.status==='planned'||t?.status==='active';
  function followTime(){pinned=null;selectedWhilePending=false}
  function panel(ctx, task) {
    const {agenda:a,workouts,profile,energyDay,metrics,today} = ctx.state;
    const w = workouts.find(x=>x.id===a.exercise);
    const training = task?.key==='training';
    const goals = profile.goals.slice(0,2).join(' · ');
    const metric = metrics.find(x=>x.date===today);
    let heading = task?.label || '今日计划已结束';
    let detail = '', action='记录身体状态', extra='', art='';
    if(!task){detail=a.completed?`训练完成 ${a.completed} 组`:'日程已处理';action='回看今日记录'}
    else if(training){
      if(w){
        heading=esc(w.name);
        const quantity=w.measure==='activity'?(w.distanceMeters?w.distanceMeters+' 米':w.phase==='mobility'?'活动度':'活动'):w.measure==='seconds'?`${w.durationSeconds} 秒`:`${w.reps} 次`;
        const phase=w.phase==='warmup'||w.setRole?window.ByTimeTrainingImport.phaseLabel(w):'';
        detail=[phase,w.weight?`${w.weight} 公斤`:'',quantity+(w.perSide?'／侧':''),`已完成 ${a.completed} / ${a.total} 组`].filter(Boolean).join(' · ');
        action=window.ByTimeFocus?(a.completed||task.status==='active'?'继续训练':'开始训练'):'查看训练';
        art=window.ByTimeExerciseMotion.player(w);
        extra=`<div class="task-progress" aria-hidden="true"><i style="width:${a.completed*100/a.total}%"></i></div>`;
      }else{action=a.total?'训练复盘':'选择训练';detail=a.total?`完成 ${a.completed} 组`:'暂无已保存计划'}
    }else if(meal(task)){
      const budget=energyDay?.budget;
      const intake=budget?.actual?budget.actual.kcal:energyDay?.kcal;
      const kcal=n=>n.toLocaleString('zh-CN',{maximumFractionDigits:2})+' 千卡';
      const partial=budget?.completeByNutrient?.kcal===false;
      detail=budget?.status==='empty'?'今日摄入待记录':
        intake==null?(budget?.mealCount?'已记餐食，热量待补':'今日摄入待记录'):
        (partial?'已知摄入 ':budget?.estimated?'估算摄入 ':'已摄入 ')+kcal(intake)+(partial?'，其余待补':'');
      if(budget?.reserved?.kcal>0)detail+=' · 已预留 '+kcal(budget.reserved.kcal);
      action=task.actual?'查看记录':task.mealStatus==='planned'?'核对用餐计划':'选择餐食';
      extra=button('manual','手动记录'+task.label,task.actual?'再记一份':'手动记录','task-secondary');
    }else if(task.key==='bed'){
      detail=`待处理 ${a.items.filter(x=>x!==task&&x.status==='planned').length} 项`;
      action='完成就寝安排';
    }else if(task.key==='recovery'){
      detail=metric?.sleep==null?'睡眠时长 · 睡眠质量 · 疲劳程度':`睡眠 ${metric.sleep} 小时`;
    }else detail='体重 · 腰围 · 体脂率';
    const conflict=training&&ctx.state.schedule?.conflict;
    if(conflict){detail=`${task.time} 与忙碌时段或训练窗口冲突`;action='调整时段'}
    const canAdjust=training&&w&&!task.timeHeld&&['planned','active'].includes(task.status);
    const meta=task?.timeHeld?'时段待核对 · 提醒暂停':task?`${task.time}　${canAdjust?ctx.state.schedule.minutes+' 分钟':labels[task.status]}`:'今日回顾';
    const changes=canAdjust?button('shorten','缩短训练','缩短','task-secondary')+
      (task.status==='planned'?button('move-time','调整训练和晚餐时间','改时间','task-secondary'):''):'';
    return `<section class="task-stage" data-current-task="${task?.key||'review'}" aria-label="当前任务">
      <div class="task-line"><span>${icon('clock',16)}${meta}</span>${button('goal','管理目标',esc(goals||'设置目标')+icon('chevron',14),'task-goal')}</div>
      <div class="task-center"><div><h2>${heading}</h2><p>${detail}</p>${training?extra:''}</div>
      ${art||`<span class="task-symbol">${icon(symbols[task?.key]||(task?'nutrition':'check'),58)}</span>`}</div>
      <div class="task-actions">${button(conflict?'schedule':'execute',action,(training&&w&&!conflict?icon('play',16):'')+action,'task-primary')}${conflict?button('execute',w?'按原计划开始':'选择训练',w?'仍然开始':'选择训练','task-secondary'):''}${training||!task?'':extra}
      ${changes}${pinned?button('auto','恢复按时间显示','自动','task-secondary'):''}</div></section>`;
  }
  function render(ctx){
    const {mode,state:s}=ctx, a=s.agenda;
    if(owner!==mode+s.today){owner=mode+s.today;followTime()}
    // A selected pending task yields to the agenda when completed, even on another screen.
    // Deliberately selecting an already finished task is a request to review it.
    if(pinned){
      const selected=a.items.find(t=>t.key===pinned);
      if(!selected||selectedWhilePending&&!pending(selected))followTime();
      else selectedWhilePending=pending(selected);
    }
    const task=a.items.find(t=>t.key===(pinned||a.current));
    const items=a.items.map(t=>{
      const title=esc(t.label),active=t===task;
      return `<li data-daily-item="${t.key}" data-status="${t.status}" class="${active?'selected':''}">
        ${t.timeHeld?button('options','核对训练时段','待核对','task-time'):button('time',`修改${title}时间`,t.time,'task-time')}
        <button class="task-select" type="button" data-task-do="select" aria-pressed="${active}">${icon(symbols[t.key]||'nutrition',16)}<span>${title}</span><small>${labels[t.status]}</small></button>
        ${button('options',`${title}操作`,icon('more',19),'task-options')}</li>`;
    }).join('');
    return `<div class="task-layout"><div class="task-lead">${panel(ctx,task)}<div data-task-links></div></div>
      <section class="day-list" aria-label="今日计划"><header><h2>今日计划</h2>${window.ByTimeSchedule?button('schedule','日程与提醒',icon('adjust',18)):`<span>${a.items.filter(t=>t.status==='done').length} / ${a.items.length} 项</span>`}</header>${s.schedule?.conflict?button('schedule','处理训练时段冲突',`${s.schedule.clock} 训练 · 时段冲突，查看空档`,'ag-issue'):''}<ol>${items}</ol></section></div>`;
  }
  function execute(ctx,t,manual=false){
    const {agenda:a}=ctx.state;
    if(!t)return ctx.navigate('insights');
    if(meal(t)){
      if(!manual&&t.actual){
        window.ByTimeNutrition.selectDate(ctx,ctx.state.today,'details',null,t.mealId);
        return ctx.navigate('nutrition');
      }
      if(!manual&&t.mealStatus==='planned'){
        window.ByTimeNutrition.selectDate(ctx,ctx.state.today,t.key);
        return ctx.navigate('nutrition');
      }
      const next={...ctx,mealSlot:t.label};
      return manual?window.ByTimeFeatures.open('meal',next):window.ByTimeNextMeal.open(next);
    }
    if(t.key==='training'){
      if(!a.total)return window.ByTimeNextTraining.open(ctx);
      if(!a.exercise)return window.ByTimeFeatures.open('review',ctx);
      if(window.ByTimeFocus)return window.ByTimeFocus.open(ctx);
      return ctx.navigate('training');
    }
    if(t.key==='bed')return save(ctx,t,{status:'done'});
    window.ByTimeFeatures.open('metrics',ctx);
  }
  async function save(ctx,t,patch,modal){
    try{
      await ctx.api('daily-task?date='+ctx.state.today,{method:'PUT',body:JSON.stringify({task:t.key,revision:t.revision,...patch})});
      modal?.finish();followTime();await ctx.refresh();
    }catch(e){if(modal?.dialog.open)modal.error(e.message);else ctx.toast(e.message)}
  }
  function options(ctx,t,editTime){
    if(t.timeHeld){
      const m=window.ByTimeFeatures.layer('训练时段待核对','今日计划',`
        <p>这一天有多场训练，或两端修改了时间。训练准备提醒已暂停，已完成的组数仍会统计。</p>
        <p class="fx-note">请在私有日记核对各场安排，或在自动同步里处理时间冲突。下次同步确认时段后恢复提醒。</p>
        <div class="daily-edit-actions">${button('run','查看训练','查看训练','fx-btn fx-primary')}
          ${button('sync','查看同步设置','同步设置','fx-btn fx-secondary')}</div>`);
      m.body.onclick=e=>{
        const op=e.target.closest('[data-task-do]')?.dataset.taskDo;
        if(op==='run'||op==='sync'){
          m.finish();
          ctx.navigate(op==='run'?'training':'profile');
        }
      };
      return;
    }
    const reverted=t.manual||t.status==='done';
    const m=window.ByTimeFeatures.layer(t.label,'今日计划',`<form class="daily-edit">
      <label class="fx-field"><span>计划时间</span><input name="clock" type="time" lang="zh-CN" required value="${t.time}"></label>
      <button class="fx-btn fx-primary" type="submit">保存时间</button>
      ${t.customTime?button('reset','恢复默认时间','恢复默认时间','task-secondary'):''}</form>
      <div class="daily-edit-actions">${button('run','打开'+t.label,t.key==='bed'?'完成就寝安排':meal(t)?'记录餐食':t.key==='training'?'查看训练':'记录数据','fx-btn fx-secondary')}
      ${t.status!=='done'&&t.key!=='bed'?button('done','标记日程完成','标为完成','fx-btn fx-secondary'):''}
      ${t.status!=='skipped'?button('skipped','跳过日程','跳过','fx-btn fx-secondary'):''}
      ${reverted?button('undo','撤销日程状态',icon('undo',16)+'撤销','fx-btn fx-secondary'):''}</div>
      <p class="fx-note">日程标记独立保存。餐食、组数与身体数据以实际记录为准。</p>`);
    const form=m.body.querySelector('form');
    form.onsubmit=e=>{e.preventDefault();save(ctx,t,{clock:form.elements.clock.value},m)};
    if(editTime)form.elements.clock.focus();
    m.body.onclick=e=>{
      const op=e.target.closest('[data-task-do]')?.dataset.taskDo;
      if(op==='run'){m.finish();execute(ctx,t,true)}
      else if(op==='reset')save(ctx,t,{clock:null},m);
      else if(op)save(ctx,t,{status:op==='undo'?(t.manual?null:'planned'):op},m);
    };
  }
  function bind(root,ctx,links){
    const layout=root.querySelector('.task-layout');
    layout.querySelector('[data-task-links]').innerHTML=links;
    layout.onclick=e=>{
      const player=e.target.closest('[data-bt-motion-player]');
      if(player){window.ByTimeExerciseMotion.play(player);return}
      const el=e.target.closest('[data-task-do]');if(!el)return;
      const key=el.closest('[data-daily-item]')?.dataset.dailyItem||layout.querySelector('[data-current-task]').dataset.currentTask;
      const t=ctx.state.agenda.items.find(x=>x.key===key),op=el.dataset.taskDo;
      if(op==='select'||op==='auto'){
        if(op==='auto')followTime();
        else{pinned=key;selectedWhilePending=pending(t)}
        const chosen=pinned||ctx.state.agenda.current;
        layout.querySelector('.task-stage').outerHTML=panel(ctx,ctx.state.agenda.items.find(x=>x.key===chosen));
        layout.querySelectorAll('[data-daily-item]').forEach(row=>{
          const active=row.dataset.dailyItem===chosen;
          row.classList.toggle('selected',active);row.querySelector('.task-select').setAttribute('aria-pressed',String(active));
        });
        layout.querySelector('.task-primary').focus({preventScroll:true});
        if(innerWidth<880)layout.scrollIntoView({block:'start'});
      }else if(op==='goal')window.ByTimeFeatures.open('goal-settings',ctx);
      else if(op==='shorten'||op==='move-time')window.ByTimeDayAgent.open(ctx,{shorten:op==='shorten'});
      else if(op==='schedule')window.ByTimeSchedule.open(ctx);
      else if(op==='execute'||op==='manual')execute(ctx,t,op==='manual');
      else options(ctx,t,op==='time');
    };
  }
  window.ByTimeDaily=Object.freeze({render,bind,execute,options,followTime});
})();
