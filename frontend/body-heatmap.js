/* Both maps use the same anatomy layer, selected movement and muscle. */
(() => {
  'use strict';

  const $ = (node, selector) => node.querySelector(selector);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, character =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]));
  const format = value => Number(value).toLocaleString('zh-CN', {maximumFractionDigits:2});
  const shortDate = value => value ? Number(value.slice(5,7)) + '月' + Number(value.slice(8,10)) + '日' : '—';
  const anatomy=window.ByTimeMuscleDrawing;
  const loadMessages = {
    estimated:'已结合训练强度',partial:'部分训练有强度记录',
    'volume-only':'按日期和组数估计',none:'近期未记录该肌群训练',unknown:'近期暂无可估记录'
  };
  const roleNames={primary:'主要发力',assist:'协同发力',stabilize:'稳定作用'};
  const layers={surface:'表层',deep:'深层'};
  const views={all:['全身','0 0 240 486'],upper:['上身','17 50 206 184'],lower:['下身','53 195 134 290'],
    shoulder:['肩背','38 49 164 103'],arm:['手臂','5 92 110 157'],trunk:['躯干','55 109 130 125'],thigh:['髋腿','52 198 136 166'],calf:['小腿','60 334 120 130']};
  const options=(items,key)=>Object.entries(items).map(([id,name])=>'<option value="'+escape(id)+'"'+(id===key?' selected':'')+'>'+escape(name)+'</option>').join('');
  // Frame the actual muscle, including lower back and heads that cross layers.
  const zoneByGroup={'肩部':'shoulder','胸部':'shoulder','肩袖':'shoulder','背部':'shoulder',
    '上臂':'arm','手臂':'arm','前臂':'arm','躯干':'trunk','核心':'trunk','髋部':'thigh','大腿':'thigh','小腿':'calf'};
  const zoneById={'erector-spinae':'trunk',multifidus:'trunk','serratus-anterior':'trunk','hip-flexors':'thigh'};
  const frameFor=(muscle,view)=>{
    if(view==='all')return view;
    const zone=zoneById[muscle.id]||zoneByGroup[muscle.group];
    if(!['upper','lower'].includes(view))return zone||view;
    return ['thigh','calf'].includes(zone)?'lower':'upper';
  };
  const phaseRole=(action,key)=>Object.keys(roleNames).find(role=>action?.[role].includes(key));

  function figure(outline,side,metric,model){
    const {details,layer,action,view}=model;
    const isFront=side===0;
    const groups=new Map();
    // The outside group identifies a composite muscle, each inside path a distinct head.
    for(const [key,path] of Object.entries(outline)){
      const m=details[key],parent=m.parent;
      if(!groups.has(parent))groups.set(parent,[]);
      const role=phaseRole(action,key);
      const value=metric==='volume'?format(m.equivalentSets)+' 加权组'
        :m.loadScore==null?'暂无估计':'负担指数 '+format(m.loadScore);
      const label=escape([m.label,roleNames[role],value].filter(Boolean).join('，'));
      const level=metric==='volume'?m.volumeLevel:m.loadLevel;
      const status=metric==='load'&&m.loadStatus==='unknown'?' data-bh-unknown':'';
      groups.get(parent).push('<g class="bh-hotspot" role="button" tabindex="-1" aria-pressed="false" aria-label="'+label+
        '" data-bh-region="'+key+'" data-bh-level="'+(level??0)+'"'+status+(role?' data-role="'+role+'"':'')+'><title>'+label+
        '</title><path d="'+path+'"/><path d="'+path+'" transform="'+anatomy.mirror+'"/></g>');
    }
    const regions=Array.from(groups,([key,parts])=>model.parents.has(key)
      ?'<g class="bh-hotspot bh-composite" data-bh-region="'+key+'" role="group" aria-label="'+escape(model.aggregate[key].label)+'">'+parts.join('')+'</g>'
      :parts.join('')).join('');
    const label=isFront?'正面':'背面';
    const outlinePaths=layer==='deep'?Object.values(anatomy.drawings.surface[side]).map(path=>'<path d="'+path+'"/><path d="'+path+'" transform="'+anatomy.mirror+'"/>').join(''):'';
    return '<figure class="bh-figure"><svg role="group" viewBox="'+views[view][1]+'" aria-label="'+label+layers[layer]+'肌肉">'
      +anatomy.base(isFront)+'<g class="bh-ghost">'+outlinePaths+'</g>'+regions+anatomy.lines(isFront,layer)
      +'</svg><figcaption>'+label+'</figcaption></figure>';
  }

  function mapMarkup(metric,model){
    const {data,layer}=model;
    const volume=metric==='volume',title=volume?'训练量':'近期肌肉负担（估计）';
    const dates=shortDate(volume?data.start:data.recent.start)+'至'+shortDate(data.end);
    const scale=volume?'加权组':'负担指数';
    return '<section class="bh-map" data-bh-metric="'+metric+'" aria-label="'+title+'"><header><h3>'+title+'</h3><span>'+dates+'</span></header>'
      +'<div class="bh-figures" data-bh-view="'+model.view+'">'+anatomy.drawings[layer].map((paths,i)=>figure(paths,i,metric,model)).join('')+'</div>'
      +'<div class="bh-legend" aria-label="'+scale+'，图内相对高低"><span>'+scale+'　低</span>'
      +[0,1,2,3,4].map(i=>'<i aria-hidden="true" data-bh-level="'+i+'"></i>').join('')+'<span>高</span></div></section>';
  }

  function muscleOptions(model){
    const groups=new Map();
    for(const m of Object.values(model.details)){
      if(m.layer!==model.layer)continue;
      if(!groups.has(m.group))groups.set(m.group,[]);
      const list=groups.get(m.group);
      if(model.parents.has(m.parent)&&!list.includes(m.parent))list.push(m.parent);
      list.push(m.id);
    }
    return [...groups].map(([group,keys])=>'<optgroup label="'+escape(group)+'">'+keys.map(key=>{
      const m=model.details[key]||model.aggregate[key];
      return '<option value="'+key+'">'+escape(m.label)+(model.parents.has(key)?'（整体）':'')+'</option>';
    }).join('')+'</optgroup>').join('');
  }

  function exerciseOptions(model){
    const recent=[],others=[];
    for(const ex of model.library){
      const a=model.data.actions[ex.id];
      const recorded=a?(a.work||a.warmup||a.mobility):model.data.unassigned[ex.id];
      const row='<option value="'+ex.id+'"'+(ex.id===model.exercise?' selected':'')+'>'+escape(ex.name)+'</option>';
      (recorded?recent:others).push(row);
    }
    return '<option value="">全部动作</option>'+(recent.length?'<optgroup label="本期已练">'+recent.join('')+'</optgroup>':'')
      +'<optgroup label="动作库">'+others.join('')+'</optgroup>';
  }

  // Public reading links only. No exercise, date or profile information enters the URL.
  const textbooks=[
    ['肩带与上肢','https://openstax.org/books/anatomy-and-physiology-2e/pages/11-5-muscles-of-the-pectoral-girdle-and-upper-limbs'],
    ['躯干与腹壁','https://openstax.org/books/anatomy-and-physiology-2e/pages/11-4-axial-muscles-of-the-abdominal-wall-and-thorax'],
    ['骨盆与下肢','https://openstax.org/books/anatomy-and-physiology-2e/pages/11-6-appendicular-muscles-of-the-pelvic-girdle-and-lower-limbs'],
    ['关节运动','https://pressbooks.bccampus.ca/humanbiomechanics/chapter/9-5-types-of-body-movements/'],
    ['肌肉协作','https://pressbooks.bccampus.ca/humanbiomechanics/chapter/11-1-interactions-of-skeletal-muscles-their-fascicle-arrangement-and-their-lever-systems/']
  ];
  const studies=[
    ['肩外旋姿势',15296366,[47,83]],['卧推握距',34198674,[4,40]],
    ['划船与下拉',15228624,[6,8,9,29,44,45]],['三角肌分束',39593452,[7,30,31,34,42,84,85]],
    ['肩胛运动',12774999,[7,15,16,30,31,60,85]],['屈肘与握法',29409427,[32,33,39,48]],
    ['深蹲幅度',31230110,[1,13,27,37]],['硬拉变式',32107499,[2,5,35,55]],
    ['腿弯举姿势',33009197,[51,65]],['直膝与屈膝提踵',38156065,[22,66]],
    ['间接组折算',41343037,[]]
  ];
  function references(exercise){
    const link=([label,url])=>'<a href="'+url+'" target="_blank" rel="noopener noreferrer">'+label+' ↗</a>';
    const papers=studies.filter(([, ,ids])=>!exercise||!ids.length||ids.includes(exercise));
    return '<div class="bh-links"><b>教材</b>'+textbooks.map(link).join('')+'</div>'
      +'<div class="bh-links"><b>研究</b>'+papers.map(([title,id])=>link([title,'https://pubmed.ncbi.nlm.nih.gov/'+id+'/'])).join('')+'</div>';
  }

  function rolePanel(model){
    const {action,details,exercise}=model;
    if(!exercise)return '';
    if(!action)return '';
    const items=Object.entries(roleNames).map(([role,title])=>{
      const keys=action[role];
      if(!keys.length)return '';
      const buttons=keys.map(k=>'<button type="button" data-bh-muscle="'+k+'" aria-pressed="false">'+escape(details[k].label)+'</button>').join('');
      return '<div data-bh-role="'+role+'"><b>'+title+'</b><div>'+buttons+'</div></div>';
    }).join('');
    const note=!action.included?'只示意参与部位，不折算为力量训练组。':!action.work?'没有已完成的正式组，轮廓仅示意参与部位。':'轮廓表示动作分工，填色表示正式组记录。';
    return '<div class="bh-action"><p>'+escape(action.action)+'</p><div class="bh-roles">'+items+'</div>'
      +'<small>'+note+'</small></div>';
  }

  function detail(m,model){
    const {data}=model;
    const title='<h3>'+escape(m.label)+'</h3>';
    const volume=data.muscleMappedSets?format(m.equivalentSets)+' 加权组':'暂无肌群记录';
    const involved=phaseRole(model.action,m.id);
    const last=m.latest?'最近训练 '+shortDate(m.latest):m.stabilizingSets?'仅参与稳定':
      involved&&model.action.warmup?'热身参与 · 不计正式组':involved?'可能参与 · '+roleNames[involved]:'本期未记录该肌群训练';
    const parts=[m.primarySets&&'主要 '+format(m.primarySets)+' 组',m.secondarySets&&'辅助 '+format(m.secondarySets)+' 组',
      m.stabilizingSets&&'稳定 '+format(m.stabilizingSets)+' 组'].filter(Boolean);
    const summary=parts.length?'<small>'+parts.join(' · ')+'</small>':'';
    const load=m.loadScore==null?'暂无估计':format(m.loadScore);
    const coverage=m.recentSets&&m.recentRatedSets?' · '+format(m.recentRatedSets)+'／'+format(m.recentSets)+' 组有强度记录':'';
    const loadNote=m.loadStatus==='unknown'&&data.recent.completedSets?'近期暂无可归入肌群的训练':loadMessages[m.loadStatus];
    const children=model.parents.has(m.id)?Object.values(model.details).filter(child=>child.parent===m.id):[];
    const pieces=children.map(child=>'<button type="button" data-bh-muscle="'+child.id+'">'+escape(child.label)+'</button>').join('');
    return '<div class="bh-muscle">'+title+'<small>'+last+'</small></div>'
      +(m.function?'<p>'+escape(m.function)+'</p>':pieces?'<div class="bh-children">'+pieces+'</div>':'')
      +'<dl><div><dt>训练量</dt><dd>'+volume+'</dd>'+summary+'</div>'
      +'<div><dt>近期负担指数</dt><dd>'+load+'</dd><small>'+loadNote+coverage+'</small></div></dl>';
  }

  function sources(muscle){
    if(!muscle.exercises?.length)return '';
    const rows=muscle.exercises.map(exercise=>{
      const roles=[exercise.primarySets&&'主要 '+format(exercise.primarySets)+' 组',
        exercise.secondarySets&&'辅助 '+format(exercise.secondarySets)+' 组',
        exercise.stabilizingSets&&'稳定 '+format(exercise.stabilizingSets)+' 组'].filter(Boolean).join(' · ');
      return '<li><button type="button" data-bh-exercise-id="'+exercise.id+'"><span>'+escape(exercise.name)+'<small>'+roles+'</small></span><strong>'
        +(exercise.equivalentSets?format(exercise.equivalentSets)+' 加权组':'不计组')+'</strong></button></li>';
    }).join('');
    return '<h4>涉及动作</h4><ul>'+rows+'</ul>';
  }

  function mount(root,ctx,anchor=$(root,'.pf-shell')||$(root,'.fx-head'),through=ctx.state.today){
    if(!anchor||$(root,'.bh-card'))return;
    const card=document.createElement('section');
    card.className='fx-card bh-card';
    card.tabIndex=-1;
    card.setAttribute('aria-label','全身训练热图');
    card.innerHTML='<header class="bh-header"><h2>全身训练热图</h2>'
      +'<div class="bh-periods" role="group" aria-label="训练量统计时段"><button type="button" data-bh-period="7" aria-pressed="true">近七天</button>'
      +'<button type="button" data-bh-period="28" aria-pressed="false">近二十八天</button></div></header>'
      +'<p class="bh-summary" data-bh-summary role="status"></p><div class="bh-main" data-bh-main></div>'
      +'<details class="bh-method"><summary>热图怎么看</summary>'
      +'<p>按动作的常见做法推断。正式组按主要肌肉一组、协同肌肉半组计算。稳定作用、热身、活动度和未完成组不计。左右侧合并显示，同一组可涉及多块肌肉，各部位不能相加。</p>'
      +'<p>颜色深浅只在同一张图内比较。近七天负担按完成组、日期和已记录的主观强度估计。缺少强度时只看组数和日期。这个指数不能测量肌肉激活、疲劳或损伤。</p>'
      +'<p>图示简化了层次和重叠关系，点肌肉名称可切换到对应层。不同握距、姿势和活动幅度会改变实际分工。</p>'
      +'<small>参考《解剖学与生理学》和《人体运动生物力学》。分工和指数是步时的估计。以下链接打开外部原文。</small><div data-bh-refs></div></details>';
    anchor.after(card);
    const output=$(card,'[data-bh-main]'),summary=$(card,'[data-bh-summary]');
    const throughDate=day=>day&&day<ctx.state.today?day:ctx.state.today;
    const model={library:ctx.state.exercises,date:throughDate(through),period:7,exercise:null,view:'all',layer:'surface',active:null,metric:'volume'};
    function markMetric(key){
      model.metric=key;
      for(const b of card.querySelectorAll('[data-bh-show]'))b.setAttribute('aria-pressed',String(b.dataset.bhShow===key));
    }
    function showMetric(key){
      markMetric(key);
      const slider=$(output,'.bh-layout');
      slider.scrollLeft=key==='volume'?0:slider.scrollWidth;
    }
    let revision=0;
    function choose(key){
      const muscle=model.details[key]||model.aggregate[key];
      if(!muscle)return;
      model.active=key;
      for(const control of card.querySelectorAll('[data-bh-region]')){
        const id=control.dataset.bhRegion;
        const chosen=id===key||model.details[id]?.parent===key;
        if(control.hasAttribute('role')&&control.getAttribute('role')==='button')control.setAttribute('aria-pressed',String(chosen));
        control.classList.toggle('is-selected',chosen);
      }
      for(const button of card.querySelectorAll('.bh-roles [data-bh-muscle]')){
        button.setAttribute('aria-pressed',String(button.dataset.bhMuscle===key));
      }
      $(card,'[data-bh-select]').value=key;
      $(card,'[data-bh-current]').innerHTML=detail(muscle,model);
      if(!model.exercise)$(card,'[data-bh-sources]').innerHTML=sources(muscle);
    }
    function select(key){
      const muscle=model.details[key],old=model.layer;
      if(muscle)model.layer=muscle.layer;
      const item=muscle||model.aggregate[key];
      if(!item)return;
      const zoom=model.view;
      model.view=frameFor(item,zoom);
      if(old!==model.layer||zoom!==model.view){
        model.active=key;
        draw('[data-bh-select]');
      }else choose(key);
    }
    function draw(focus){
      const {action,data,layer,view}=model;
      const buttons=Object.entries(layers).map(([id,label])=>'<button type="button" data-bh-layer="'+id+'" aria-pressed="'+(layer===id)+'">'+label+'</button>').join('');
      output.innerHTML='<div class="bh-controls">'
        +'<label class="bh-select">动作<select data-bh-exercise>'+exerciseOptions(model)+'</select></label>'
        +'<label class="bh-select">肌肉<select data-bh-select>'+muscleOptions(model)+'</select></label>'
        +'<div class="bh-switch"><div class="bh-periods" role="group" aria-label="解剖层次">'+buttons+'</div>'
        +'<label class="bh-select"><select data-bh-zoom aria-label="放大区域">'+options(Object.fromEntries(Object.entries(views).map(([key,item])=>[key,item[0]])),view)+'</select></label></div></div>'
        +'<div class="bh-periods bh-tabs" role="group" aria-label="热图指标"><button type="button" data-bh-show="volume">训练量</button><button type="button" data-bh-show="load">近期负担</button></div>'
        +'<div class="bh-layout">'+mapMarkup('volume',model)+mapMarkup('load',model)+'</div>'
        +'<div class="bh-info"><div class="bh-current" data-bh-current role="status"></div>'
        +(action?rolePanel(model):'<div class="bh-sources" data-bh-sources></div>')+'</div>';
      const slider=$(output,'.bh-layout');
      showMetric(model.metric);
      slider.addEventListener('scroll',()=>{
        if(slider.scrollWidth>slider.clientWidth)markMetric(slider.scrollLeft>slider.clientWidth/2?'load':'volume');
      },{passive:true});
      const available=[...card.querySelectorAll('[data-bh-select] option')].map(el=>el.value);
      const visible=available.filter(k=>{
        const item=model.details[k]||model.aggregate[k];
        return frameFor(item,model.view)===model.view;
      });
      const pool=visible.length?visible:available;
      const best=pool.map(k=>model.details[k]||model.aggregate[k]).sort((a,b)=>b.equivalentSets-a.equivalentSets)[0];
      const candidate=action&&[...action.primary,...action.assist,...action.stabilize].find(k=>pool.includes(k));
      if(model.exercise&&!action){
        $(card,'[data-bh-current]').textContent='这个动作尚未标注参与肌肉，无法估计训练量和近期负担。';
        $(card,'[data-bh-select]').value='';
      }else if(best)choose(pool.includes(model.active)?model.active:candidate||best.id);
      if(focus)$(card,focus)?.focus({preventScroll:true});
    }
    function apply(result){
      model.data=result;
      model.aggregate=Object.fromEntries(result.muscles.map(m=>[m.id,m]));
      model.details=Object.fromEntries(result.anatomy.map(m=>[m.id,m]));
      model.parents=new Set(result.anatomy.filter(m=>m.parent!==m.id).map(m=>m.parent));
      model.action=result.actions[model.exercise];
      $(card,'[data-bh-refs]').innerHTML=references(model.exercise);
      if(!model.active&&model.action){
        const a=model.action,key=a.primary[0]||a.assist[0]||a.stabilize[0];
        model.active=key;
        model.layer=model.details[key].layer;
      }
      if(!model.active&&!model.exercise){
        const best=result.anatomy.reduce((a,b)=>b.equivalentSets>a.equivalentSets?b:a);
        if(best.equivalentSets){
          model.layer=best.layer;
          model.active=best.parent;
        }
      }
      const range=(result.start.slice(0,4)!==ctx.state.today.slice(0,4)?result.start.slice(0,4)+'年':'')
        +shortDate(result.start)+'至'+shortDate(result.end)+' · ';
      const skip=Object.values(result.unassigned).reduce((n,v)=>n+v,0);
      if(model.exercise){
        const a=model.action;
        const label=model.library.find(x=>x.id===model.exercise)?.name||'所选动作';
        const tally=a?[a.work?'正式 '+a.work+' 组':'',a.warmup?'热身 '+a.warmup+' 组':'',a.mobility?'活动度 '+a.mobility+' 组':''].filter(Boolean).join(' · '):'';
        summary.textContent=range+label+' · '+(!a?(skip&&result.unassigned[model.exercise]?'正式 '+result.unassigned[model.exercise]+' 组':'自定义动作'):tally||'这段时间未练习')+(a?.warmup&&!a.work?' · 不计正式组':'');
        return;
      }
      summary.textContent=range+(result.muscleMappedSets
        ? format(result.trainingDays)+' 天有正式训练 · '+format(result.muscleMappedSets)+' 组可归入肌群'
        : result.completedSets?'有正式训练，本期暂无可归入肌群的组数':'本期暂无已完成的正式训练')
        +(!model.exercise&&skip?' · '+skip+' 组自定义动作未归类':'');
    }
    async function load(focus){
      const request=++revision;
      summary.textContent='正在读取训练记录…';
      output.setAttribute('aria-busy','true');
      try{
        const result=await ctx.api('body-heatmap?days='+model.period+'&date='+encodeURIComponent(model.date)+(model.exercise?'&exercise='+model.exercise:''));
        if(request!==revision||!card.isConnected)return;
        apply(result);
        draw(focus);
      }catch(error){
        if(request!==revision||!card.isConnected)return;
        summary.textContent=error.message;
        output.innerHTML='<button class="fx-btn fx-secondary" type="button" data-bh-retry>重新读取</button>';
      }finally{
        if(request===revision)output.removeAttribute('aria-busy');
      }
    }
    function setExercise(id){
      model.exercise=Number(id)||null;
      model.active=null;
      model.view='all';
      model.layer='surface';
      load('[data-bh-exercise]');
    }
    card.addEventListener('bt-through',event=>{
      const date=throughDate(event.detail);
      if(model.date===date)return;
      model.date=date;
      load();
    });
    card.addEventListener('bt-exercise',event=>{
      const {id,date}=event.detail;
      if(model.library.some(x=>x.id===id)){
        model.date=throughDate(date);
        setExercise(id);
        card.scrollIntoView({block:'start'});
      }
    });
    card.addEventListener('click',event=>{
      const target=event.target.closest('button,[data-bh-region]');
      if(!target)return;
      const {bhPeriod,bhLayer,bhMuscle,bhRegion,bhExerciseId}=target.dataset;
      if(bhPeriod&&Number(bhPeriod)!==model.period){
        model.period=Number(bhPeriod);
        for(const btn of card.querySelectorAll('[data-bh-period]'))btn.setAttribute('aria-pressed',String(btn===target));
        load();
      }
      if(target.hasAttribute('data-bh-retry'))load();
      if(target.dataset.bhShow)showMetric(target.dataset.bhShow);
      if(bhExerciseId){
        setExercise(bhExerciseId);
        card.scrollIntoView({block:'start'});
      }
      if(bhLayer&&bhLayer!==model.layer){
        model.layer=bhLayer;
        model.active=null;
        draw('[data-bh-layer="'+bhLayer+'"]');
      }
      if(bhMuscle||bhRegion)select(bhMuscle||bhRegion);
    });
    card.addEventListener('change',event=>{
      if(event.target.matches('[data-bh-select]'))select(event.target.value);
      if(event.target.matches('[data-bh-exercise]'))setExercise(event.target.value);
      if(event.target.matches('[data-bh-zoom]')){
        model.view=event.target.value;
        draw('[data-bh-zoom]');
      }
    });
    card.addEventListener('keydown',event=>{
      const hotspot=event.target.closest('.bh-hotspot');
      if(!hotspot||!['Enter',' '].includes(event.key))return;
      event.preventDefault();
      select(hotspot.dataset.bhRegion);
    });
    load();
  }
  window.ByTimeBodyHeatmap=Object.freeze({mount});
})();
