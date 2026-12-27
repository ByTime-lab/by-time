(() => {
  'use strict';
  const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[char]);
  const fmt=value=>Number(value).toLocaleString('zh-CN',{maximumFractionDigits:2});
  const short=day=>Number(day.slice(5,7))+'月'+Number(day.slice(8,10))+'日';
  const options=(items,selected)=>items.map(([value,label,disabled])=>'<option value="'+esc(value)+'"'+
    (String(value)===String(selected)?' selected':'')+(disabled?' disabled':'')+'>'+esc(label)+'</option>').join('');
  const btn=(label,action,primary=false)=>'<button type="button" class="fx-btn fx-'+(primary?'primary':'secondary')+'" data-tp="'+action+'">'+label+'</button>';
  const field=(label,content)=>'<label class="fx-field"><span>'+label+'</span>'+content+'</label>';
  const perGoal=goals=>{
    const groups=new Map();
    for(const goal of goals){
      if(!groups.has(goal.category))groups.set(goal.category,[]);
      groups.get(goal.category).push(goal);
    }
    return groups;
  };
  const send=(ctx,path,method,body)=>ctx.api(path,{method,body:JSON.stringify(body)});

  const study=(pmid,label)=>Number.isSafeInteger(pmid)?'<a target="_blank" rel="noreferrer noopener" href="https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/">'+label+' ↗</a>':'';
  function evidence(row,withHeading=true){
    if(!row)return '';
    const heading=withHeading?'<header><b>'+esc(row.name)+'</b><span>证据'+esc(row.grade)+'</span></header>':'';
    return '<article class="tp-study" data-tp-study="'+esc(row.id)+'">'+heading+'<strong>'+esc(row.outcome)+'</strong>'+
      '<p>'+esc(row.trial)+'</p><p>'+esc(row.finding)+'</p><p class="tp-limit">'+esc(row.caveat)+'</p>'+
      '<footer>'+study(row.primary,'原始试验')+study(row.review,'研究综述')+'</footer></article>';
  }
  function methodCard(method, catalog=null){
    if(!method)return '';
    const guide=method.guide;
    const grade=guide&&method.active!=='base'?'<small>证据'+esc(guide.grade)+'</small>':'';
    const extra=catalog?[catalog.splitEvidence,...catalog.methods.filter(row=>row.id!==guide?.id)]:[];
    return '<section class="tp-method" data-method="'+esc(method.active)+'"><header><b>'+esc(method.name)+'</b>'+grade+'</header>'+
      '<p>'+esc(method.reason)+'</p>'+(guide||extra.length?'<details><summary>'+
      (guide?(method.active==='base'?esc(guide.name)+'的研究依据':'研究依据'):'训练方法与研究依据')+'</summary>'+
      '<p>等级只针对所列研究结局。课表可调整，不构成正式推荐。</p>'+
      evidence(guide,method.active==='base')+(extra.length?'<details class="tp-studies"><summary>比较其他训练方法与分化</summary>'+
        extra.map(row=>evidence(row)).join('')+'</details>':'')+'</details>':'')+'</section>';
  }

  function quantity(row){
    const dose=row.durationSeconds||row.minutes?
      (row.sets>1?row.sets+' 组 × ':'')+fmt((row.durationSeconds||row.minutes*60)/60)+' 分钟':
      row.sets+' 组 × '+row.reps+' 次'+(row.weight>0?' · '+fmt(row.weight)+' 公斤':'');
    return dose+(row.rest&&row.sets>1?' · 休 '+fmt(row.rest)+' 秒':'');
  }

  function profile(container,ctx){
    const host=container.querySelector('[data-training-goal-overview]');
    if(!host)return;
    ctx.api('training-planner').then(data=>{
      if(!host.isConnected)return;
      const {settings,catalog}=data;
      const goal=catalog.goals.find(row=>row.id===settings.goal);
      const specialty=ctx.state.exercises.find(row=>row.id===settings.specialtyExerciseId);
      const current=goal?goal.name+(specialty?' · '+specialty.name:''):(ctx.state.profile.goals?.join('、')||'待选择');
      host.innerHTML='<div class="tp-profile-current"><strong>'+esc(current)+'</strong><button type="button" class="fx-btn fx-secondary" data-action="training-planner">编辑训练目标</button></div>'+
        '<details class="tp-goal-catalog" open><summary>全部 '+catalog.goals.length+' 项训练目标</summary>'+
        [...perGoal(catalog.goals)].map(([category,list])=>'<div><h4>'+esc(category)+'</h4><div class="tp-chips">'+list.map(row=>
          '<button type="button" data-action="training-planner" data-planner-goal="'+esc(row.id)+'">'+esc(row.name)+'</button>').join('')+'</div></div>').join('')+'</details>';
    }).catch(()=>{
      if(host.isConnected)host.innerHTML='<button type="button" class="fx-btn fx-secondary" data-action="training-planner">编辑训练目标</button>';
    });
  }

  function open(ctx, initialGoal){
    window.ByTimeTraining?.close();
    const modal=window.ByTimeFeatures.layer('训练分化与推荐','训练计划','<div data-tp-host><p class="fx-note">正在读取训练设置…</p></div>');
    modal.dialog.classList.add('tp-dialog');
    const host=modal.body.querySelector('[data-tp-host]');
    let state, pending, ai=null, active='local', busy=false, arming=false;
    let preview=null, previewTimer, previewController;
    const get=selector=>host.querySelector(selector);
    const serialize=value=>JSON.stringify(value);
    const dirty=()=>serialize(pending)!==serialize(state.settings);
    const isOpen=()=>modal.dialog.open&&host.isConnected;
    const today='?date='+encodeURIComponent(ctx.state.today);

    function cancelPreview(){
      clearTimeout(previewTimer);
      previewController?.abort();
    }
    modal.dialog.addEventListener('close',cancelPreview,{once:true});

    function selectedSplit(){
      return state.catalog.splits.find(row=>row.id===pending.split);
    }

    function editableDays(){
      pending.splitDays??={};
      return pending.splitDays[pending.split]??=structuredClone(selectedSplit().days);
    }

    function config(){
      const catalog=state.catalog, split=selectedSplit();
      const groups=[...perGoal(catalog.goals)].map(([name,list])=>'<optgroup label="'+esc(name)+'">'+
        options(list.map(row=>[row.id,row.name]),pending.goal)+'</optgroup>').join('');
      const custom=pending.split==='custom';
      const sequence=custom?pending.customDays:pending.splitDays?.[pending.split]||split?.days||[];
      const primaryParts=new Set(sequence.map(day=>day[0]));
      const duplicatePrimary=!custom&&primaryParts.size!==sequence.length;
      const rows=sequence.map((day,i)=>custom?'<fieldset class="tp-custom-day"><legend>第 '+(i+1)+' 练</legend><div class="tp-chips">'+
        catalog.bodyParts.map(part=>'<label><input type="checkbox" data-tp-part="'+esc(part.id)+'" data-tp-day="'+i+'"'+(day.includes(part.id)?' checked':'')+'> '+esc(part.name)+'</label>').join('')+
        '</div>'+(sequence.length>1?'<button type="button" class="tp-link" data-tp="remove-day" data-tp-index="'+i+'">删除这天</button>':'')+'</fieldset>':
        '<li><fieldset class="tp-preset-day"><legend>第 '+(i+1)+' 练</legend>'+
        field('主要部位','<select data-tp-primary="'+i+'">'+
          options(catalog.bodyParts.map(({id,name})=>[id,name,id!==day[0]&&primaryParts.has(id)]),day[0])+'</select>')+
        '<details><summary>辅助部位'+(day.length>1?' · '+(day.length-1)+' 项':'')+'</summary><div class="tp-chips">'+
        catalog.bodyParts.filter(row=>row.id!==day[0]).map(part=>'<label><input type="checkbox" data-tp-secondary="'+esc(part.id)+'" data-tp-day="'+i+'"'+(day.includes(part.id)?' checked':'')+'> '+esc(part.name)+'</label>').join('')+
        '</div></details></fieldset></li>').join('');
      const presets=!custom&&split?.presets?.length?'<div class="tp-presets" aria-label="常用组合">'+split.presets.map((preset,index)=>
        '<button type="button" class="fx-btn fx-secondary" data-tp="preset" data-tp-index="'+index+'">'+esc(preset.name)+'</button>').join('')+'</div>':'';
      const specialty=pending.goal==='movement-specialty';
      const exerciseOptions=options(ctx.state.exercises.filter(row=>!row.custom).map(row=>[row.id,row.name]),pending.specialtyExerciseId);
      return '<section class="tp-settings"><div class="fx-fieldgrid tp-config-fields">'+
        field('训练分化','<select data-tp-setting="split">'+options(catalog.splits.map(row=>[row.id,row.name]),pending.split)+'</select>')+
        field('主要训练目标','<select data-tp-setting="goal">'+options([['','沿用档案的优先目标']],pending.goal||'')+groups+'</select>')+
        field('训练方法','<select data-tp-setting="method">'+options([['auto','按目标与恢复匹配'],...catalog.methods.map(row=>[row.id,row.name])],pending.method)+'</select>')+'</div>'+
        (specialty?field('专项动作','<select data-tp-setting="specialtyExerciseId">'+options([['','请选择动作']],pending.specialtyExerciseId||'')+exerciseOptions+'</select>'):'')+
        presets+(rows?custom?'<div class="tp-custom">'+rows+(sequence.length<7?btn('增加一天','add-day'):'')+'</div>':'<ol class="tp-sequence" aria-label="分化部位安排">'+rows+'</ol>':'')+
        (duplicatePrimary?'<p class="fx-note" role="status">请为重复的主要部位重新选择。</p>':'')+
        (!custom&&pending.splitDays?.[pending.split]?'<button type="button" class="tp-link" data-tp="reset-split">恢复此分化的默认部位</button>':'')+
        '<div class="tp-actions"><p class="fx-note" data-tp-save-hint></p>'+btn('保存设置','save',true)+'</div></section>';
    }

    function readiness(draft){
      const state=draft.readiness||{};
      const stats=[['近期训练','recentSessions','次'],['近期主观强度','avgEffort','级'],['近期平均睡眠','avgSleepHours','小时'],['近期睡眠质量','avgSleepQuality','级']];
      const info=stats.map(([label,key,unit])=>'<div><small>'+label+'</small><b>'+(state[key]!=null?fmt(state[key])+' '+unit:'待记录')+'</b></div>').join('');
      const reasons=(state.reasons||[]).slice(0,4).map(reason=>'<li>'+esc(reason)+'</li>').join('');
      return '<section class="tp-readiness"><h3>训练与恢复依据</h3><div class="tp-facts">'+info+'</div>'+(reasons?'<ul>'+reasons+'</ul>':'')+'</section>';
    }

    function draftRows(workouts,schedule,model){
      const expected=new Map(schedule.map(day=>[day.date,day]));
      const days=new Map(model?[]:schedule.map(day=>[day.date,[]]));
      const existing=new Set(ctx.state.workouts.map(row=>row.date+'|'+row.exerciseId));
      workouts.forEach((row,index)=>{
        if(!days.has(row.date))days.set(row.date,[]);
        const taken=existing.has(row.date+'|'+row.exerciseId);
        const role=row.role?'<small class="tp-workout-role">'+esc(row.role)+'</small>':'';
        const facts='<span><b>'+esc(row.name)+role+'</b><small>'+esc(quantity(row))+(taken?' · 已安排':'')+'</small>'+
          (model&&row.expectedSets!=null?'<small class="tp-forecast">日记估计 · 可能完成 '+fmt(row.expectedSets)+' 组</small>':'')+
          (row.reason?'<small>'+esc(row.reason)+'</small>':'')+'</span>';
        days.get(row.date).push(preview?'<div class="tp-workout tp-preview-workout">'+facts+'</div>':
          '<label class="tp-workout"><input type="checkbox" data-tp-workout="'+index+'"'+(taken?' disabled':'')+'>'+facts+'</label>');
      });
      return [...days].map(([day,rows])=>{
        const planned=expected.get(day);
        const splitDay=planned?.splitDay?'<span class="tp-split-index">第 '+fmt(planned.splitDay)+' 练</span>':'';
        const parts=(planned?.bodyParts||[]).join('、');
        const missing=!model&&planned?.missingBodyParts?.length?'<p class="fx-note">暂无可用动作 · '+esc(planned.missingBodyParts.join('、'))+'</p>':'';
        return '<div class="tp-day"><h4>'+splitDay+'<time datetime="'+esc(day)+'">'+short(day)+'</time>'+
          (parts?' <small>'+esc(parts)+'</small>':'')+'</h4>'+rows.join('')+missing+'</div>';
      }).join('');
    }

    function renderDraft(){
      if(preview&&preview.status!=='ready'){
        return readiness(state.draft)+'<section class="tp-draft" data-tp-preview="'+preview.status+'"><h3>本地训练预览</h3>'+
          '<p class="fx-note" role="status">'+esc(preview.message||'正在根据当前设置更新建议…')+'</p></section>';
      }
      const local=preview?.draft||state.draft, model=active==='model'&&ai;
      const workouts=model?ai.workouts:local.workouts;
      const schedule=local.days||[];
      const title=preview?'本地训练预览':model?'模型建议草案':'本地训练草案';
      return methodCard(local.method,state.catalog)+readiness(local)+'<section class="tp-draft"'+(preview?' data-tp-preview="ready"':'')+'><header class="tp-heading"><div><h3>'+title+'</h3>'+
        '<p class="fx-note">'+(preview?'保存设置后可将推荐动作加入训练日历。':'勾选动作后可加入训练日历。')+'</p></div>'+
        (preview?'<span class="tp-preview-tag" role="status">未保存</span>':model?btn('查看本地草案','local'):
          '<div class="tp-model-options">'+btn('日记对照','diary-preview')+btn('让模型判断','model-preview')+'</div>')+'</header>'+
        (model&&ai.diary?'<p class="tp-model-note">'+(workouts.some(row=>row.expectedSets!=null)?
          '日记估计只预测下一次可能完成的组数，不改变课表。':'暂无可比估计。需要同一负重动作近六周至少两次正式训练，且样本足够。')+'</p>':'')+
        (preview?'':'<div data-tp-consent></div>')+(model&&ai.goalName?'<div class="tp-suggested-goal"><div><b>建议目标 · '+esc(ai.goalName)+'</b><p class="fx-note">'+esc(ai.goalReason)+'</p></div>'+btn('采用建议目标','save-model-goal')+'</div>':'')+
        (workouts.length||!model&&schedule.length?'<div data-tp-workouts>'+draftRows(workouts,schedule,model)+'</div>':
          '<p class="fx-note">'+esc(model?'模型没有选出可加入的动作，可继续使用本地草案。':local.notes?.at(-1)||'当前设置暂无可用动作。')+'</p>')+
        (!preview&&workouts.length?'<div class="tp-actions">'+btn('全选可用动作','check-all')+btn('加入所选动作','apply',true)+'</div>':'')+'</section>';
    }

    function sync(){
      const changed=dirty();
      get('[data-tp-save-hint]').textContent=changed?'有待保存的设置。':'按已保存的分化和目标推荐。';
      for(const control of host.querySelectorAll('.tp-settings :is(button,select,input)'))control.disabled=busy;
      for(const action of ['apply','model-preview','diary-preview','check-all','save-model-goal']){
        const button=get('[data-tp="'+action+'"]');
        if(button)button.disabled=changed||busy;
      }
      const apply=get('[data-tp="apply"]');
      if(apply&&!get('[data-tp-workout]:checked'))apply.disabled=true;
    }

    function drawDraft(){
      get('[data-tp-draft-host]').innerHTML=renderDraft();
      sync();
    }

    function draw(){
      host.innerHTML='<div class="tp-layout">'+config()+'<div class="tp-draft-host" data-tp-draft-host></div></div>';
      drawDraft();
    }

    function settingsChanged(rebuild=true){
      cancelPreview();
      arming=false;
      ai=null;
      active='local';
      preview=dirty()?{status:'loading'}:null;
      modal.error('');
      if(rebuild)draw();
      else drawDraft();
      if(!preview)return;

      const body=serialize(pending);
      const controller=new AbortController();
      previewController=controller;
      previewTimer=setTimeout(async()=>{
        if(!isOpen()||controller.signal.aborted)return;
        let result;
        try{
          const {draft}=await ctx.api('training-planner/preview'+today,{method:'POST',body,signal:controller.signal});
          result={status:'ready',draft};
        }catch(error){result={status:'error',message:error.message}}
        if(!isOpen()||controller.signal.aborted)return;
        preview=result;
        drawDraft();
      },210);
    }

    async function run(button,work){
      if(busy||button.disabled)return;
      busy=true;
      button.disabled=true;
      modal.error('');
      sync();
      try { await work(); }
      catch(error){if(modal.dialog.isConnected)modal.error(error.message)}
      finally{busy=false;button.disabled=false;if(state&&modal.dialog.isConnected)sync()}
    }

    async function save(next){
      state=await send(ctx,'training-planner'+today,'PUT',{...next,profileRevision:state.profileRevision});
      cancelPreview();
      preview=null;
      pending=structuredClone(state.settings);
      ai=null;
      active='local';
      arming=false;
      if(!modal.dialog.isConnected)return;
      draw();
      await ctx.refresh();
      ctx.toast('训练设置已保存');
    }

    host.addEventListener('change',event=>{
      if(busy)return;
      const target=event.target, key=target.dataset.tpSetting;
      if(key){
        pending[key]=key==='specialtyExerciseId'?Number(target.value)||null:target.value||null;
        if(key==='split'&&pending.split==='custom'&&!pending.customDays.length)pending.customDays=[[]];
        if(key==='goal'&&pending.goal!=='movement-specialty')pending.specialtyExerciseId=null;
        settingsChanged();
        get('[data-tp-setting="'+key+'"]').focus({preventScroll:true});
      }else if(target.hasAttribute('data-tp-primary')){
        const i=Number(target.dataset.tpPrimary), option=target.selectedOptions[0];
        const [previous,...helpers]=(pending.splitDays?.[pending.split]||selectedSplit().days)[i];
        if(!option||option.disabled){target.value=previous;return}
        if(option.value===previous)return;
        editableDays()[i]=[option.value,...helpers.filter(part=>part!==option.value)];
        settingsChanged();
        get('[data-tp-primary="'+i+'"]').focus({preventScroll:true});
      }else if(target.dataset.tpSecondary){
        const days=editableDays(), i=Number(target.dataset.tpDay), part=target.dataset.tpSecondary;
        days[i]=target.checked?[...days[i],part]:days[i].filter(key=>key!==part);
        target.closest('details').querySelector('summary').textContent='辅助部位'+(days[i].length>1?' · '+(days[i].length-1)+' 项':'');
        settingsChanged(false);
      }else if(target.dataset.tpPart){
        const i=Number(target.dataset.tpDay), part=target.dataset.tpPart;
        pending.customDays[i]=target.checked?[...pending.customDays[i],part]:pending.customDays[i].filter(key=>key!==part);
        settingsChanged(false);
      }else if(target.matches('[data-tp-workout]'))sync();
    });

    host.addEventListener('click',event=>{
      const button=event.target.closest('[data-tp]');
      if(!button||busy||!state)return;
      const action=button.dataset.tp;
      if(action==='save')return run(button,()=>save(pending));
      if(action==='add-day'||action==='remove-day'){
        if(action==='add-day')pending.customDays.push([]);
        else pending.customDays.splice(Number(button.dataset.tpIndex),1);
        settingsChanged();return;
      }
      if(action==='preset'||action==='reset-split'){
        pending.splitDays??={};
        if(action==='preset')pending.splitDays[pending.split]=structuredClone(selectedSplit().presets[Number(button.dataset.tpIndex)].days);
        else delete pending.splitDays[pending.split];
        settingsChanged();
        return;
      }
      if(action==='local'){active='local';arming=false;draw();return}
      if(action==='check-all'){
        host.querySelectorAll('[data-tp-workout]:not(:disabled)').forEach(box=>{box.checked=true});sync();return;
      }
      if(action==='save-model-goal'&&ai?.goalId)return run(button,()=>save({...pending,goal:ai.goalId,
        specialtyExerciseId:ai.goalId==='movement-specialty'?pending.specialtyExerciseId:null}));
      if(action==='apply')return run(button,async()=>{
        const rows=active==='model'?ai.workouts:state.draft.workouts;
        const workouts=[...host.querySelectorAll('[data-tp-workout]:checked')].map(box=>rows[Number(box.dataset.tpWorkout)]);
        if(!workouts.length)return;
        const result=await send(ctx,'plan/apply','POST',{confirm:true,...ctx.workoutGuard,planRevision:state.planRevision,workouts:workouts.map(({expectedSets,...plan})=>plan)});
        modal.finish();
        window.ByTimeTraining?.selectDate(ctx,workouts[0].date);
        ctx.navigate('training');
        try { await ctx.refresh();ctx.toast('已加入 '+result.created+' 项训练安排'); }
        catch { ctx.toast('训练安排已保存，请刷新查看。'); }
      });
      if(action==='model-preview'||action==='diary-preview')return run(button,async()=>{
        const diary=action==='diary-preview';
        const query=today+(diary?'&engine=diary':'');
        arming=false;
        const bound=await ctx.api('training-planner/model-preview'+query);
        const consent=get('[data-tp-consent]');
        if(!consent||!modal.dialog.isConnected)return;
        arming=true;
        if(!bound.destination.configured){
          consent.innerHTML='<div class="tp-consent"><p>请先配置文字模型，仍可使用本地训练草案。</p>'+btn('打开模型服务','model-settings')+'</div>';
          return;
        }
        const privateEngine=bound.destination.kind==='local-training';
        const purpose=diary?'本机服务根据训练与恢复记录复核课表。另用近期正式组数对照公开日记，试验估计仅供查看，不用于训练模型。':
          privateEngine?'本机服务根据以下训练与恢复数据调整候选草案。':'用途为判断训练目标和安排。发送内容如下，模型服务可能计费。';
        consent.innerHTML='<div class="tp-consent"><b>确认发送本次规划摘要</b><p>接收方 '+esc(bound.destination.baseUrl)+' · '+esc(bound.destination.model)+'</p>'+
          '<p>'+purpose+'</p><pre>'+esc(bound.outboundSummary)+'</pre>'+btn('确认发送并生成草案','model-generate',true)+'</div>';
        const confirm=consent.querySelector('[data-tp=model-generate]');
        confirm.onclick=()=>{
          if(!arming||dirty())return;
          return run(confirm,async()=>{
            ai=await send(ctx,'training-planner/model-generate'+query,'POST',{confirm:true,previewToken:bound.previewToken});
            active='model';
            arming=false;
            if(modal.dialog.isConnected)draw();
          });
        };
        consent.scrollIntoView({block:'nearest'});
      });
      if(action==='model-settings'){
        modal.finish();
        window.ByTimeTraining?.open('service-settings',ctx);
      }
    });

    ctx.api('training-planner'+today).then(data=>{
      if(!modal.dialog.isConnected)return;
      state=data;
      pending=structuredClone(data.settings);
      const goal=data.catalog.goals.find(goal=>goal.id===initialGoal);
      if(goal){
        pending.goal=goal.id;
        if(goal.id!=='movement-specialty')pending.specialtyExerciseId=null;
      }
      settingsChanged();
    }).catch(error=>{
      if(modal.dialog.isConnected){host.innerHTML='';modal.error(error.message)}
    });
  }

  window.ByTimeTrainingPlanner=Object.freeze({open,profile,methodCard,quantity});
})();
