(() => {
  'use strict';
  const $=s=>document.querySelector(s), icon=window.btIcon;
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const pages={home:['首页','今日总览','home'],nutrition:['饮食','饮食记录','nutrition'],training:['训练','训练计划','barbell'],insights:['分析','运动能力与身体分析','insights'],profile:['我的','我的档案','profile']};
  const read=(k,f)=>{try{return localStorage.getItem(k)||f}catch{return f}};
  const save=(k,v)=>{try{localStorage.setItem(k,v)}catch{}};
  const disposable=document.documentElement.hasAttribute('data-disposable');
  const initialMode=document.documentElement.hasAttribute('data-training-preview')?'personal':'demo';
  let mode=!disposable&&read('bytime-mode',initialMode)==='personal'?'personal':'demo',state=null,period=30,revision=0,noticeTimer;
  const route=()=>{const k=location.hash.slice(1);return Object.hasOwn(pages,k)?k:'home'};
  const navigate=k=>{if(Object.hasOwn(pages,k)){if(route()===k)render();else location.hash=k}};
  const n=(v,d=0)=>Number.isFinite(Number(v))?Number(v).toLocaleString('zh-CN',{maximumFractionDigits:d}):'—';
  const part=(v,total)=>total>0?Math.max(0,Math.min(100,100*v/total)):0;
  const date=d=>new Date(d+'T12:00:00');
  const shortDate=d=>(d.getMonth()+1)+'月'+d.getDate()+'日';
  const toast=t=>{clearTimeout(noticeTimer);$('#shell-toast').textContent=t;noticeTimer=setTimeout(()=>$('#shell-toast').textContent='',2600)};
  const api=async(path,options={},owner=mode)=>{
    const url=new URL('/api/'+path.replace(/^\/?api\//,'').replace(/^\//,''),location.origin);
    url.searchParams.set('mode',owner);
    let r;try{r=await fetch(url,{cache:'no-store',...options,headers:{'Content-Type':'application/json',...options.headers}})}catch{throw Error('无法连接本地服务，请检查服务是否已启动。')}
    const result=await r.json().catch(()=>({}));if(!r.ok)throw Object.assign(Error(result.error||'未能读取或保存记录，请重试。'),{status:r.status});return result;
  };
  const currentView=()=>state?.profile?.viewMode==='goal'?'goal':'record';
  const context=()=>{
    const owner=mode,generation=profileGeneration;
    const isCurrent=()=>owner===mode&&generation===profileGeneration;
    const request=async(path,options)=>{
      if(!isCurrent())throw Error('档案已变更，请重新打开。');
      const data=await api(path,options,owner);
      if(!isCurrent())throw Error('档案已变更，请重新打开。');
      return data;
    };
    // Keep the version the user actually saw. Re-reading at confirmation
    // could make a stale editor overwrite new sets after a sync.
    const workoutGuard=Object.freeze({journalVersion:state?.journalVersion,workoutRevision:state?.workoutRevision});
    return {state,mode,isCurrent,workoutGuard,api:request,refresh,navigate,setMode,viewMode:currentView(),toast};
  };
  let switching=false;
  async function switchView(value){
    if(!state||switching)return;
    const view=value==='goal'?'goal':'record';
    if(currentView()===view){navigate('home');return}
    switching=true;
    const buttons=[...document.querySelectorAll('[data-view-mode]')];buttons.forEach(b=>b.disabled=true);
    try{await api('profile',{method:'PUT',body:JSON.stringify({viewMode:view,profileRevision:state.profileRevision})});await refresh();navigate('home');window.scrollTo(0,0)}
    catch(e){toast(e.message)}finally{switching=false;buttons.forEach(b=>b.disabled=false)}
  }
  let changingProfile=false,profileGeneration=0;
  async function fetchProfile(owner){
    const next=await api('state',{},owner);
    if(next.mode!==owner)throw Error('档案不一致，请重新读取。');
    return next;
  }
  async function refresh(){
    if(changingProfile)return;
    const owner=mode,call=++revision,next=await fetchProfile(owner);
    if(call===revision&&owner===mode){state=next;render();return next}
  }
  async function setMode(v){
    const target=v==='personal'?'personal':'demo';
    if(disposable||target===mode||changingProfile)return;
    changingProfile=true;++revision;
    const main=$('#content');
    main.inert=true;
    main.setAttribute('aria-busy','true');
    try{
      const next=await fetchProfile(target);
      window.ByTimeFeatures?.close();
      window.ByTimeShare?.close();
      window.ByTimeMealEditor?.dismissReceipt?.();
      window.ByTimeNextTraining?.dismissReceipt?.();
      ++profileGeneration;mode=target;state=next;
      save('bytime-mode',mode);toast('');
      render();
    }finally{
      main.inert=false;main.removeAttribute('aria-busy');changingProfile=false;
    }
  }
  function nav(){const current=route(),links=Object.entries(pages).map(([key,[label,,glyph]])=>'<a class="nav-link" href="#'+key+'"'+(key===current?' aria-current="page"':'')+'>'+icon(glyph,20)+'<span>'+label+'</span></a>').join('');$('#desktop-nav').innerHTML=links;$('#mobile-nav').innerHTML=links;$('#crumb-name').textContent=pages[current][0];document.title=pages[current][1]+' · 步时'}
  function theme(){const light=document.documentElement.dataset.theme==='light',label=light?'切换深色外观':'切换浅色外观',svg=icon(light?'moon':'sun',18);$('.theme-action').innerHTML=svg+label;$('.mobile-theme').innerHTML=svg;$('.mobile-theme').setAttribute('aria-label',label);document.querySelector('meta[name="theme-color"]').content=light?'#f5f6f2':'#111312'}
  document.documentElement.dataset.theme=read('bytime-theme','dark')==='light'?'light':'dark';theme();
  const title=(i,t)=>'<h2 class="card-title"><span class="title-icon">'+icon(i)+'</span>'+t+'</h2>';
  function cardHead(i,t,extra=''){return '<div class="card-head">'+title(i,t)+extra+'</div>'}
  function gauge(value,target,automatic){const xy=(a,r)=>[(118+r*Math.sin(a*Math.PI/180)).toFixed(2),(109-r*Math.cos(a*Math.PI/180)).toFixed(2)].join(' '),arc='M '+xy(-115,86)+' A 86 86 0 1 1 '+xy(115,86);let ticks='';for(let j=0;j<=40;j++){const a=-115+j*5.75;ticks+='<path d="M '+xy(a,j%5?99:97)+' L '+xy(a,102)+'"/>'}const pct=part(value,target);
    return '<div class="meter"><svg viewBox="0 0 236 152" aria-hidden="true"><g class="ticks">'+ticks+'</g><path class="arc" d="'+arc+'"/>'+(pct?'<path class="fill" pathLength="100" stroke-dasharray="'+pct+' 100" d="'+arc+'"/>':'')+'</svg><div class="meter-center"><p class="meter-kicker">已摄入</p><p class="meter-number">'+(value==null?'—':n(value,1))+'</p><p class="meter-target">'+(automatic?"估算":"目标")+' <strong>'+(target==null?"—":n(target))+'</strong> 千卡</p></div></div>'
  }
  function entryButton(action,label){return '<button type="button" class="entry-open" data-action="'+action+'" aria-label="'+label+'">'+icon('plus',16)+'<span>'+label+'</span></button>'}
  function pendingEnergy(s){
    const meals=s.meals.filter(meal=>meal.date===s.today&&meal.totalsKnown===false);
    if(!meals.length)return '';
    const entries=meals.slice(0,2).map(meal=>{
      const unresolved=meal.dishes.filter(dish=>dish.totalsKnown===false).map(dish=>dish.name);
      const names=(unresolved.length?unresolved:meal.dishNames).join('、')||meal.name;
      return '<button type="button" class="energy-pending" data-energy-pending="'+Number(meal.id)+'">'+
        '<span title="'+esc(names)+'">'+esc(names)+'</span><strong>'+(meal.labelValues?'补营养素':'补热量')+' ›</strong></button>';
    }).join('');
    const remaining=meals.length-2;
    const more=remaining>0?'<button type="button" class="energy-pending" data-journal-route="nutrition">'+
      '<span>另有 '+n(remaining)+' 餐待补</span><strong>查看 ›</strong></button>':'';
    return '<div class="energy-pending-list" aria-label="今日热量待补">'+entries+more+'</div>';
  }
  function energy(s){
    const profile=s.profile, summary=s.summary, today=s.energyDay;
    const hasMeals=summary.mealCount>0, hasEstimate=today?.kcal!=null;
    const partial=hasEstimate&&summary.nutritionIncomplete;
    const value=hasEstimate?summary.kcal:null;
    const automatic=s.nutritionMode==='自动';
    const target=s.dailyTargets?s.dailyTargets.kcal:today?.target??profile.energyTarget;
    const difference=Math.round((value-target)*10)/10;
    let caption;
    if(!hasMeals)caption='今天还没有饮食记录';
    else if(!hasEstimate)caption='已记菜品，补充食材和分量后可计算能量';
    else if(partial)caption=summary.completeByNutrient?.kcal?'已记热量，部分营养素待补充':'已计入可计算部分，还有食材待补充';
    else if(target==null)caption=automatic?'补全个人档案后可估算':'尚未设置能量目标';
    else if(automatic)caption='按档案估算，仅作配餐参考';
    else if(difference===0)caption='已达到今日目标';
    else caption=(difference>0?'超出目标':'距目标还差')+' <b>'+n(Math.abs(difference),1)+'</b> 千卡';
    const macros=[['蛋白质','protein'],['碳水','carbs'],['脂肪','fat']].map(([label,key])=>
      '<div><div class="macro-top">'+label+'</div><div class="macro-amount">'+
      (summary.known?.[key]!=null?(summary.completeByNutrient?.[key]?'':'已知 ')+n(summary.known[key],1):'—')+'<small><span class="macro-target"> / '+(s.dailyTargets&&s.dailyTargets[key]==null?'—':n(s.dailyTargets?.[key]??profile[key+'Target'],1))+'</span> 克</small></div><div class="bar"><span style="width:'+
      part(summary.known?.[key]??0,s.dailyTargets?s.dailyTargets[key]:profile[key+'Target'])+'%"></span></div></div>').join('');
    const budget=today?.budget;
    const available=budget?.available?.kcal;
    const planned=budget?.plans?.length?
      '<button class="day-budget" data-journal-route="nutrition"><span>已预留 <b>'+n(budget.reserved.kcal,1)+'</b> 千卡</span><span>'+
        (available==null?'可安排待核对':(available<0?'安排已超 ':'还可安排 ')+'<b>'+n(Math.abs(available),1)+'</b> 千卡')+' ›</span></button>':'';
    return '<section class="dash-card energy-card entry-card">'+cardHead('flame','能量摄入',entryButton('meal','记饮食'))+
      gauge(value,target,automatic)+'<p class="energy-difference'+(!partial&&difference>0?' above':'')+'">'+caption+
      '</p>'+planned+'<div class="macro-grid">'+macros+'</div>'+pendingEnergy(s)+'</section>';
  }
  const workoutDoneSets=w=>w.failed?0:Number(w.completedSets??(w.done?w.sets:0));
  function workEntry(rows){
    const workout=rows[0], grouped=workout.setGroup!=null, name=esc(window.ByTimeTrainingImport.displayName(workout));
    const toggle=rows.find(w=>!w.done&&!w.failed)||rows.findLast(w=>w.done&&!w.failed)||workout;
    const id=Number(toggle.id);
    const timed=workout.measure==='seconds', activity=workout.measure==='activity';
    let weight=activity?(workout.distanceMeters?n(workout.distanceMeters,2)+' 米':workout.phase==='mobility'?'活动度':'活动'):workout.weightUnknown||workout.weight==null?'未记录重量':
      workout.weight===0&&workout.notes?.startsWith('空杆')?'空杆，重量待补':n(workout.weight,2)+' 公斤';
    const amount=timed?n(workout.durationSeconds,2)+' 秒':n(workout.reps)+' 次';
    let sets=activity?(workout.distanceMeters?n(workout.sets)+' 组':'仅记动作'):(workout.completedSets?workout.completedSets+' / ':'')+n(workout.sets)+' 组 × '+amount+(workout.perSide?'／侧':'');
    if(grouped){
      const logged=rows.filter(w=>!w.failed&&w.measure!=='activity'&&!w.weightUnknown&&w.weight!=null);
      const working=logged.filter(w=>w.phase==='work');
      const weights=(working.length?working:logged).flatMap(w=>!w.done&&w.targets?.weight?[w.weight,...w.targets.weight]:[w.weight]);
      if(weights.length){
        const lowest=Math.min(...weights),highest=Math.max(...weights);
        weight=highest===0&&rows.every(w=>w.phase==='warmup'||w.measure==='seconds')?amount:n(lowest,2)+(lowest===highest?'':'–'+n(highest,2))+' 公斤';
      }
      sets=n(rows.reduce((sum,w)=>sum+workoutDoneSets(w),0))+' / '+n(rows.filter(w=>!w.failed).length)+' 组';
    }
    if(grouped&&toggle.failed)sets='尝试未完成';
    const role=grouped?(rows.every(w=>w.phase==='warmup')?'热身':''):workout.failed?'尝试未完成':workout.phase==='warmup'?'热身':'';
    const picture=window.ByTimeExerciseMotion?.icon(workout)||'';
    const isDone=!!toggle.done,setLabel=grouped?'第 '+toggle.setIndex+' 组':'';
    return '<li class="work-entry"'+(grouped?' data-work-group="'+workout.setGroup+'"':'')+'><button type="button" class="work-toggle" data-work="'+id+
      '" aria-pressed="'+isDone+'"'+(toggle.failed?' disabled':'')+' aria-label="'+(toggle.failed?'尝试未完成，':isDone?'撤销一组，':'完成一组，')+name+setLabel+'"><span class="work-check'+
      (isDone?' completed':'')+'" aria-hidden="true">'+(isDone?icon('check',11):'')+'</span></button>'+
      '<button type="button" class="work-row" data-work-edit="'+Number(workout.id)+'" aria-label="编辑 '+name+'，'+weight+'，'+sets+
      '"><span class="work-label">'+picture+'<span class="work-name">'+name+'</span></span><span class="work-metrics"><span class="work-weight">'+weight+
      '</span><span class="work-detail">'+sets+(role?' · '+role:'')+'</span></span></button></li>';
  }
  function training(s){
    const ws=s.workouts.filter(w=>w.date===s.today),groups=window.ByTimeTraining.groupSets(ws);
    const done=ws.reduce((sum,w)=>sum+workoutDoneSets(w),0),total=ws.reduce((sum,w)=>sum+(w.failed?0:Number(w.sets)),0);
    const pct=Math.round(part(done,total));
    const video='<button class="lv-entry" type="button" data-action="lift-video">'+icon('video',16)+'动作分析</button>';
    const entries=groups.length?'<div class="work-heading"><h3>'+n(new Set(ws.map(w=>w.exerciseId)).size)+' 个动作</h3>'
      +video+'<span class="work-sum">'+n(done)+' / '+n(total)+' 组</span></div>'
      +'<ul class="work-list" data-list-key="'+esc(mode+s.today)+'" tabindex="0" aria-label="今日训练动作，可上下滚动">'+groups.map(workEntry).join('')+'</ul>'
      :'<div class="work-heading"><h3>今天还没有训练记录。</h3>'+video+'</div><button class="quiet-button" data-action="library">记录第一个动作</button>';
    return '<section class="dash-card training-card entry-card">'+cardHead('barbell','今日训练','<div class="tc-home-actions"><button class="tc-entry" data-action="training-chat">'+icon('spark',16)+'和小步聊训练</button>'+entryButton('library','记训练')+'</div>')+entries
      +'<div class="work-progress"><div class="work-bottom"><span>训练完成度</span><strong>'+pct+'%</strong></div><div class="bar"><span style="width:'+pct+'%"></span></div></div></section>';
  }
  const quick=(name,label,sub,i)=>'<button type="button" class="quick-btn" data-action="'+name+'"><span class="quick-icon">'+icon(i,22)+'</span><span class="quick-copy"><strong>'+label+'</strong><small>'+sub+'</small></span><span class="quick-go">'+icon('chevron',14)+'</span></button>';
  function trend(s){
    const buttons='<div class="range-set" role="group" aria-label="体重趋势时间范围">'+
      [7,30].map(k=>'<button type="button" data-range="'+k+'" aria-pressed="'+(k===period)+'">'+
        (k===7?'近七天':'近三十天')+'</button>').join('')+'</div>';
    return '<section class="dash-card trend-card">'+cardHead('chart','体重趋势',buttons)+
      window.ByTimeWeight.plot(s.metrics,s.today,period)+'</section>';
  }
  function todaysReadings(s){
    const latest={};
    for(const row of s.metrics){
      if(row.date!==s.today)continue;
      for(const key of ['sleep','fatigue','pulse','respiratoryRate']){
        if(row[key]!=null&&(!latest[key]||row.id>latest[key].id))latest[key]=row;
      }
    }
    return Object.fromEntries(Object.entries(latest).map(([key,row])=>[key,row[key]]));
  }
  function auxiliary(s){const recovery=todaysReadings(s),recent=s.workouts.filter(w=>w.completedSets>0&&!w.failed&&(w.phase??'work')==='work'&&w.date<=s.today&&w.weight>0).sort((a,b)=>b.date.localeCompare(a.date)||b.e1rm-a.e1rm)[0];return '<div class="aux-row"><section class="dash-card aux-card">'+cardHead('heart','恢复记录','<button type="button" class="quiet-button" data-action="metrics">记录</button>')+'<div class="aux-info"><div><b class="aux-num">'+(recovery?.sleep!=null?n(recovery.sleep,2):'—')+'</b><span class="aux-unit">小时睡眠</span></div><span class="aux-note">'+(recovery?.fatigue!=null?'疲劳感 '+n(recovery.fatigue)+' / 10':'暂无疲劳记录')+'</span></div></section><section class="dash-card aux-card">'+cardHead('medal','近期表现','<button class="quiet-button" type="button" data-route="training">查看</button>')+'<div class="aux-info"><div><b class="aux-num">'+(recent?n(recent.weight,1):'—')+'</b><span class="aux-unit">公斤</span></div><span class="aux-note">'+(recent?esc(recent.name)+' · '+n(recent.reps)+' 次':'暂无负重记录')+'</span></div></section></div>'}
  function vitalCard(key,glyph,label,value){
    const measured=typeof value==='number'&&Number.isFinite(value)&&value>0;
    return '<section class="dash-card aux-card" data-vital="'+key+'">'+cardHead(glyph,label)+
      '<div class="aux-info"><div><b class="aux-num">'+(measured?n(value,2):'—')+
      '</b><span class="aux-unit">次／分</span></div><span class="aux-note">'+
      (measured?'今日身体记录':'暂无数据')+'</span></div></section>';
  }
  function vitalSigns(s){
    const today=todaysReadings(s);
    return '<div class="aux-row vital-row">'+vitalCard('pulse','heart','静息心率',today?.pulse)+
      vitalCard('respiratory-rate','chart','呼吸频率',today?.respiratoryRate)+'</div>';
  }
  function intro(s,heading,sub){const today=date(s.today);return '<header class="dash-intro"><div><div class="intro-title"><h1>'+heading+'</h1><span class="space-tag">'+(mode==='demo'?'演示数据':'个人空间')+'</span></div><p>'+sub+'</p></div><div class="date-badge">'+icon('calendar',16)+'<time datetime="'+esc(s.today)+'">'+shortDate(today)+' · 星期'+'日一二三四五六'[today.getDay()]+'</time></div></header>'}
  function coachLoop(s=state){
    const remaining=s.energyDay?.budget?.remaining?.kcal;
    const recovery=s.companion?.current?.fatigue;
    const entries=[
      ['next-meal','nutrition','下一餐',remaining==null?'菜品与份量':(remaining<0?'超出 ':'余量 ')+n(Math.abs(remaining),2)+' 千卡'],
      ['next-training','barbell','下一练',recovery==null?'训练方案':'疲劳 '+recovery+' 级']
    ];
    return '<section class="coach-loop" aria-label="接下来的饮食和训练">'+entries.map(([action,mark,title,detail])=>
      '<button type="button" class="coach-loop-card" data-action="'+action+'">'+
      '<span class="coach-loop-icon">'+icon(mark,23)+'</span><span class="coach-loop-copy"><strong>'+title+
      '</strong><small>'+detail+'</small></span><span class="coach-loop-arrow">'+icon('chevron',18)+'</span></button>'
    ).join('')+'</section>';
  }
  function journalTools(){
    return '<div class="journal-tools"><button class="fx-btn fx-secondary" type="button" data-action="training-import">'+icon('calendar',15)+'导入训练</button><button class="fx-btn fx-secondary" type="button" data-share-period="day">'+icon('chart',15)+'分享记录</button>'+
      '<button class="fx-btn fx-secondary" type="button" data-notebook-export="">'+icon('calendar',15)+'按日期导出</button></div>';
  }
  function home(s){
    if(currentView()==='goal'){
      const markup=window.ByTimeTraining?.recommendations(context())||'';
      return intro(s,'目标规划','')+'<section class="goal-direction"><h2>'+esc(s.profile.goals?.join(' · ')||'待设置目标')+'</h2><button class="fx-btn fx-secondary" data-action="goal-settings">管理目标</button></section>'+coachLoop()+markup;
    }
    return '<div class="daily-head">'+intro(s,'今日总览','')+'</div>'+window.ByTimeDaily.render(context())+
      (window.ByTimeReviewAssistant?.home(s)||'')+
      '<div class="daily-focus">'+energy(s)+training(s)+'</div>'+
      '<div class="daily-stats">'+trend(s)+'<div class="daily-vitals">'+auxiliary(s)+vitalSigns(s)+'</div></div>'+
      '<div class="daily-tools">'+window.ByTimeCompanion.card(s)+'<div><div class="quick-grid">'+quick('photo','拍照记饮食','','camera')+quick('recipe','识别菜谱','','nutrition')+
        quick('motion','深蹲分析','','video')+quick('review','训练复盘','','chat')+quick('meal-photo-gallery','饮食相册','','camera')+quick('fitness-gallery','健身相册','','profile')+'</div>'+journalTools()+'</div></div>';
  }
  function demoClock(){
    const bar=$('[data-disposable-label]'),clock=state.simulation;
    if(!bar||!clock)return;
    bar.querySelector('b').textContent='临时演示 · '+clock.clock;
    const button=bar.querySelector('button');
    button.hidden=!clock.training||route()!=='home';
    if(button.hidden)return;
    const body=JSON.stringify({date:state.today,clock:clock.training});
    button.textContent='跳到开练 · '+clock.training;
    button.onclick=async()=>{
      button.disabled=true;
      try{
        await api('demo/time',{method:'POST',body});
        window.ByTimeDaily.followTime();
        await refresh();
      }catch(error){toast(error.message)}
      finally{button.disabled=false}
    };
  }
  function render(){
    nav();if(!state)return;const ctx=context(),name=state.profile.name||(mode==='demo'?'演示用户':'本地用户');
    if(disposable)demoClock();
    $('#identity-name').textContent=name;$('#identity-mode').textContent=mode==='demo'?'演示空间':'个人空间';$('#avatar').textContent=Array.from(name)[0];
    document.querySelectorAll('[data-view-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.viewMode===ctx.viewMode)));
    const oldList=$('.training-card .work-list'),lastOffset=oldList?.scrollTop;
    const main=$('#content'),key=route();main.onclick=null;main.className=key==='home'?(ctx.viewMode==='goal'?'goal-view':'home-view'):'feature-view';
    if(key==='home'){main.innerHTML=home(state);if(ctx.viewMode==='goal'){document.title='目标规划 · 步时';window.ByTimeTraining?.bindRecommendations(main,ctx)}else {window.ByTimeDaily.bind(main,ctx,coachLoop());window.ByTimeWeight.bind(main,ctx)}}
    else if(key==='nutrition'&&window.ByTimeNutrition)window.ByTimeNutrition.render(main,ctx);
    else if(key==='training'&&window.ByTimeTraining)window.ByTimeTraining.render('training',main,ctx);
    else {
      window.ByTimeFeatures.render(key,main,ctx);
      if(key==='insights'){
        window.ByTimePerformance?.mount(main,ctx);
        window.ByTimeBodyHeatmap?.mount(main,ctx);
        window.ByTimeActivityTrends?.mount(main,ctx);
      }
      if(key==='profile'){
        window.ByTimeTrainingPlanner?.profile(main,ctx);
        window.ByTimeShortcuts?.profile(main,ctx);
      }
    }
    const newList=$('.training-card .work-list');
    if(newList&&lastOffset&&oldList.dataset.listKey===newList.dataset.listKey)newList.scrollTop=lastOffset;
    window.ByTimeAutoDiary?.bind(ctx);
    window.ByTimeSchedule.bind(ctx);
    window.ByTimeCompanion.bind(state);
  }
  function refreshHome(){
    if(state&&route()==='home'&&currentView()==='record'&&!document.querySelector('dialog[open]'))refresh().catch(()=>{});
  }
  window.addEventListener('hashchange',()=>{
    document.querySelector('dialog[open] [data-close]')?.click();
    render();
    window.scrollTo(0,0);
    $('#content').focus({preventScroll:true});
    refreshHome();
  });
  window.addEventListener('focus',refreshHome);
  let lastInput=Date.now();
  for(const type of ['keydown','pointerdown','scroll'])document.addEventListener(type,()=>{lastInput=Date.now()},{passive:true});
  setInterval(()=>{
    if(!document.hidden&&Date.now()-lastInput>45000&&!document.activeElement?.closest('main,dialog')&&!document.querySelector('.task-stage [aria-pressed=true]'))refreshHome();
  },60000);
  window.addEventListener('bytime-pet-open',event=>{
    if(!window.pywebview?.api?.pet_status||!state||document.querySelector('dialog[open]'))return;
    const ctx=context();
    if(event.detail==='growth')window.ByTimeCompanion.open(ctx);
    if(event.detail==='meal')window.ByTimeNextMeal.open(ctx);
    if(event.detail==='training')window.ByTimeNextTraining.open(ctx);
  });
  document.addEventListener('click',async e=>{const b=e.target.closest('[data-route],[data-action],[data-range],[data-work],[data-work-edit],[data-view-mode],[data-share-period],[data-notebook-export],[data-photo-day],[data-photo-archive],[data-journal-route],[data-energy-pending]');if(!b)return;
    if(b.dataset.viewMode){await switchView(b.dataset.viewMode);return}
    if(b.dataset.route){navigate(b.dataset.route);return}
    const action=b.dataset.action;if(action==='theme'){const v=document.documentElement.dataset.theme==='light'?'dark':'light';document.documentElement.dataset.theme=v;save('bytime-theme',v);theme();return}
    if(action==='retry'){start();return}if(!state)return;
    const ctx=context();
    if(action==='auto-diary'&&mode==='personal'){window.ByTimeAutoDiary?.open();return}
    if(action==='private-diary'&&mode==='personal'){
      if(window.pywebview?.api?.open_private_diary){
        if(!await window.pywebview.api.open_private_diary())toast('未能打开系统浏览器，请检查默认浏览器设置。');
      }else window.open('/diary.html','_blank','noopener');
      window.addEventListener('focus',()=>{if(mode==='personal'&&!document.querySelector('dialog[open]'))refresh().catch(e=>toast(e.message))},{once:true});
      return;
    }
    if(action==='lift-video'){window.ByTimeLiftVideo.open(ctx);return}
    if(action==='bench-video'){window.ByTimeBench.open(ctx,b.dataset.rvDate);return}
    if(action==='motion'&&b.dataset.rvDate){window.ByTimeSquat.open({...ctx,entryDate:b.dataset.rvDate});return}
    if(action==='day-reviews'){window.ByTimeReviews.open(ctx,b.dataset.rvDate,b.dataset.rvKind||b.dataset.rvSection,b.dataset.rvInline,b.dataset.raId);return}
    if(action==='photo-review'){window.ByTimeFeatures.open('photo',{...ctx,entryDate:b.dataset.rvDate});return}
    if(action==='companion'){window.ByTimeCompanion.open(ctx);return}
    if(action==='next-meal'){window.ByTimeNextMeal.open(ctx);return}
    if(action==='next-training'){window.ByTimeNextTraining.open(ctx);return}
    if(action==='training-chat'){window.ByTimeTrainingChat.open(ctx);return}
    if(action==='week-agent'){window.ByTimeWeekAgent.open(ctx);return}
    if(action==='training-planner'){
      window.ByTimeTrainingPlanner?.open(ctx,b.dataset.plannerGoal);return;
    }
    if(action==='training-import'){
      window.ByTimeTrainingImport?.open(ctx,b.dataset.importDate,b.dataset.importKind);return;
    }
    if(b.dataset.energyPending){
      window.ByTimeFeatures.open('edit-meal',ctx,Number(b.dataset.energyPending));return;
    }
    if(b.hasAttribute('data-share-period')){
      window.ByTimeShare.open(ctx,{period:b.dataset.sharePeriod,date:b.dataset.shareDate||state.today,training:b.dataset.shareFocus==='training'});return;
    }
    if(b.hasAttribute('data-notebook-export')){
      window.ByTimeShare.exportDialog(ctx,{date:b.dataset.notebookExport||state.today});return;
    }
    if(b.hasAttribute('data-photo-day')){
      window.ByTimeMealPhotos.open(ctx,b.dataset.photoDay);return;
    }
    if(b.hasAttribute('data-photo-archive')){
      const download=document.createElement('a');
      download.href=window.ByTimeMealPhotos.archiveUrl(ctx);
      download.download='步时饮食日记.zip';document.body.append(download);download.click();download.remove();return;
    }
    if(b.dataset.journalRoute){
      const module=b.dataset.journalRoute==='training'?window.ByTimeTraining:window.ByTimeNutrition;
      module?.selectDate?.(ctx,b.dataset.journalDate||state.today);
      navigate(b.dataset.journalRoute);return;
    }

    if(b.dataset.range){period=Number(b.dataset.range)===7?7:30;$('.trend-card').outerHTML=trend(state);window.ByTimeWeight.bind($('.trend-card'),ctx);document.querySelector('[data-range="'+period+'"]').focus({preventScroll:true});return}
    if(b.dataset.workEdit){
      window.ByTimeTraining?.open('edit-workout',ctx,Number(b.dataset.workEdit));
      return;
    }
    if(b.dataset.work){
      const w=state.workouts.find(x=>x.id===Number(b.dataset.work));
      if(!w||w.failed||e.detail>1)return;
      b.disabled=true;
      try{
        await window.ByTimeFocus.step(ctx,w,w.done?'undo':'complete');
        await refresh();
        const focus=w.setGroup==null?'[data-work="'+w.id+'"]':'[data-work-group="'+w.setGroup+'"] [data-work]';
        document.querySelector(focus)?.focus({preventScroll:true});
        toast(w.done?'已撤销一组':'已完成一组');
      }catch(err){b.disabled=false;toast(err.message)}
      return;
    }
    if(action)window.ByTimeFeatures.open(action,context());
  });
  async function start(){nav();try{await refresh();if(!disposable)window.ByTimeTutorial?.maybeStart(context())}catch(e){$('#content').innerHTML='<div class="loading"><h1>暂时无法打开工作台</h1><p>'+esc(e.message)+'</p><button type="button" data-action="retry" class="quiet-button">重新读取</button></div>'}}
  start();
})();
