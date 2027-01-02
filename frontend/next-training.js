(() => {
  'use strict';

  const escape = value => String(value ?? '').replace(/[&<>"']/g, char =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[char]);
  const format = value => Number(value).toLocaleString('zh-CN', {maximumFractionDigits:2});
  const dayLabel = value => value.replace(/^(\d{4})-(\d{2})-(\d{2})$/, (_, year, month, day) =>
    year + '年' + Number(month) + '月' + Number(day) + '日');
  const dayShort = value => dayLabel(value).replace(/^\d{4}年/, '');
  const unit = (value, label) => value == null ? null : format(value) + ' ' + label;
  const line = values => values.filter(Boolean).join(' · ');
  const button = (text, selector, variant='secondary') =>
    '<button type="button" class="fx-btn fx-' + variant + '" ' + selector + '>' + text + '</button>';
  const sideLabel = row => row.perSide ? '每侧' : row.side==='left' ? '左侧' : row.side==='right' ? '右侧' : '';
  const roleLabel = row => row.setRole==='top' ? '顶组' : row.setRole==='backoff' ? '回退' : '';

  function prescription(row) {
    return line([sideLabel(row), unit(row.sets, '组'), unit(row.distanceMeters, '米／组'),
      row.durationSeconds!=null?unit(row.durationSeconds, '秒／组'):row.measure==='activity'?'':unit(row.reps, '次／组'),
      row.weightUnknown ? '负重待填' : row.weight>0 ? unit(row.weight, '公斤') : null,
      row.sets>1 && row.rest!=null ? (row.rest ? '休 '+unit(row.rest,'秒') : '不休息') : null]);
  }

  function blockText(row) {
    const load = row.weightUnknown ? '重量未填' : row.measure==='reps' ? unit(row.weight,'公斤') : null;
    const dose = row.measure==='reps' ? unit(row.reps,'次') : unit(row.durationSeconds,'秒');
    const status = row.failed ? row.failureLabel||'该组尝试未完成' : !row.sets ? '尚未完成' :
      format(row.sets)+(row.sets===row.plannedSets?'':' / '+format(row.plannedSets))+' 组'+(dose?' × '+dose:'');
    return line([roleLabel(row),sideLabel(row),load,status,
      !row.failed&&row.failureLabel?'另有 '+row.failureLabel:null,unit(row.distanceMeters,'米／组')]);
  }

  function feedbackText(row) {
    const effort = row.effort==null ? null : '强度 '+format(row.effort)+
      (row.effortMax!=null && row.effort!==row.effortMax?' 至 '+format(row.effortMax):'')+' 级';
    return line([effort,row.reserve==null?null:'剩余 '+unit(row.reserve,'次'),
      row.fatigue==null?null:'疲劳 '+unit(row.fatigue,'级'),
      row.rest!=null?'休息 '+unit(row.rest,'秒'):row.planRestSeconds!=null?'计划休息 '+unit(row.planRestSeconds,'秒'):null]);
  }

  function performance(actual, sources=false) {
    if(!actual) return '';
    const supporting = new Set((actual.comparison || actual.reference)?.recordIds || []);
    const volume = actual.volume!=null ? '训练量 '+unit(actual.volume,'公斤') :
      actual.unknownSets ? line([actual.knownVolume!=null?'已知 '+unit(actual.knownVolume,'公斤'):null,
        unit(actual.unknownSets,'组重量未填')]) : null;
    const rows = actual.blocks.map(block=>{
      const hit = block.recordIds.some(id=>supporting.has(id));
      const feedback=feedbackText(block);
      const items = !sources ? '' : block.sources.map((source,i)=>{
        const linked=supporting.has(source.id);
        const label = block.sources.length>1?(source.setIndex?'第 '+format(source.setIndex)+' 组':'原记录 '+format(i+1)):
          linked&&actual.comparison?.complete?'查看达标组':'原记录';
        const id = escape(source.id);
        return '<button class="nt-link" type="button" data-nt-source="'+id+'" aria-label="'+
          escape(label+' · '+blockText(block))+'">'+label+'</button>';
      }).join('');
      return '<li class="nt-source-row"'+(hit?' data-nt-match':'')+'><div>'+escape(blockText(block))+
        (feedback?'<small>'+escape(feedback)+'</small>':'')+'</div>'+items+'</li>';
    }).join('');
    return '<div class="nt-performance" data-nt-performance><div class="nt-source-head"><time data-nt-session-date datetime="'+
      escape(actual.date)+'">'+escape(dayLabel(actual.date))+'</time><span>'+escape(volume)+'</span></div>'+
      (actual.pendingSync?'<small>含本机新记录 · 等待同步核对</small>':'')+'<ol>'+rows+'</ol></div>';
  }

  function decisionMarkup(row) {
    const d=row.decision;
    const readout = d ? line([d.maxEffort!=null?'主观强度 '+unit(d.maxEffort,'级'):null,
      d.minReserve!=null?'最少剩余 '+unit(d.minReserve,'次'):null]) : '';
    const explanation = d ? '<div class="nt-decision" data-nt-decision><strong>'+
      (['hold','reduce'].includes(d.action)?'为什么没加重量':'重量依据')+'</strong>'+
      '<p>'+escape(d.reason.replace(/\d{4}-\d{2}-\d{2}/g,dayLabel))+'</p>'+
      (row.actual?'<p>'+escape(readout||'没有可比的主观强度或剩余次数。')+'</p>':'')+
      '<p class="fx-note">'+escape(d.recheck)+'</p></div>' : '';
    return (row.actual?'<p class="fx-note">'+(row.actual.comparable?'最近可比训练':'上次尝试 · 仅供参考')+'</p>'+
      performance(row.actual):'')+(row.actual?.newerAttempt?'<p class="fx-note">最近尝试 · 仅供参考</p>'+
        performance(row.actual.newerAttempt):'')+explanation+
      (d?'<button type="button" class="nt-link" data-nt-history="'+escape(row.key)+'">查询动作历史</button>':'');
  }

  function weekMarkup(draft) {
    const {week,goal,mainExercise:main}=draft.context;
    const label = (week.current?'本周':dayShort(week.start)+'当周')+'已练 '+format(week.done)+
      (week.goal?' / '+format(week.goal):'')+' 天';
    return '<div class="nt-week" data-nt-week><span>'+escape(line([goal?.name, label, main?'主项 '+main.name:null]))+
      '</span><button type="button" class="nt-link" data-nt-history="'+escape(main?.key)+'">动作历史</button></div>';
  }

  function historyAnswer(data) {
    const actual=data.session||data.nearest, match=actual?.comparison;
    const range = dayLabel(data.from)+' 至 '+dayLabel(data.to);
    const scope = line([data.name, sideLabel(data), roleLabel(data)||'正式组',range]);
    const delta = (value,label)=>value===0 ? '' : (value<0?'少 ':'多 ')+unit(Math.abs(value),label);
    const differences = match && line([delta(match.weightDelta,'公斤'),delta(match.setsDelta,'组'),
      delta(match.repsDelta,'次／组')]);
    const detail = data.kind==='complete'&&!data.session ? (actual?'没有完整匹配，以下是最接近的一次。':'没有完整匹配。') :
      !actual ? '所选时段没有可比的训练记录。' : data.kind==='last' ? '上一次' :
        match?.complete ? '上一次完整做到' : '最接近';
    const gap = match ? (match.complete?'达到目标':'未达到目标')+(differences?' · '+differences:'') :
      data.target&&actual?'缺少已知负重的成功组，无法比较。':'';
    const rule = '只比同动作、侧别和正式组型。同场重量和每组次数相同，成功组数足够才算完整。'+
      (data.kind!=='last'?'接近程度按重量差、每组次数差、缺少组数各自占目标的比例相加，差距相同取最近一次。':'');
    const legacy = !actual?.pendingSync && !actual?.verifiedSession && actual?.setGroup==null && actual?.recordIds.length>1 ?
      '<p class="fx-note">同日相邻记录没有场次编号，逐条比较，不跨记录累计达标。</p>':'';
    return '<section data-nt-query-done="'+escape(data.kind)+'"><h3>'+escape(detail)+'</h3>'+
      '<p class="fx-note">'+escape(scope)+'</p>'+
      (gap?'<p class="nt-gap" data-nt-gap>'+escape(gap)+'</p>':'')+
      performance(actual,true)+legacy+
      '<details class="nt-history-detail"><summary>比较条件</summary><p class="fx-note">'+escape(rule)+'</p></details></section>';
  }

  async function openRecord(ctx, revision, actual, id, current) {
    const state=await ctx.refresh();
    if(!current() || ctx.isCurrent?.()===false) return;
    const target=state?.workouts.find(row=>row.id===id);
    if(!revision || !state || state.mode!==ctx.mode || state.workoutRevision!==revision || !target ||
       !actual?.recordIds.includes(id) || target.date!==actual.date || target.exerciseId!==actual.exerciseId)
      throw Error('记录或档案已变更，请重新查询后再打开。');
    const fresh={...ctx,state,workoutGuard:{journalVersion:state.journalVersion,workoutRevision:revision}};
    window.ByTimeTraining.selectDate(fresh,actual.date);
    window.ByTimeTraining.open('edit-workout',fresh,id);
  }

  function openHistory(ctx, initial, parent=null) {
    const choices = ctx.state.exercises.filter(e=>e.kind==='力量'||e.custom||e.id===initial?.exerciseId);
    const options=choices.map(e=>'<option value="'+escape(e.id)+'"'+(e.id===initial?.exerciseId?' selected':'')+'>'+
      escape(e.name)+'</option>').join('');
    const fields = '<div class="nt-history-fields">'+
      '<label class="fx-field"><span>重量（公斤）</span><input name="weight" type="number" min="0" max="1200" step=".01" inputmode="decimal"></label>'+
      '<label class="fx-field"><span>组数</span><input name="sets" type="number" min="1" max="100" step="1" inputmode="numeric"></label>'+
      '<label class="fx-field"><span>每组次数</span><input name="reps" type="number" min="1" max="500" step="1" inputmode="numeric"></label></div>';
    const dates=['from','to'].map((key,i)=>'<label class="fx-field"><span>'+(i?'结束日期':'开始日期')+
      '</span><input name="'+key+'" type="date" min="1900-01-01" max="'+escape(ctx.state.today)+'"></label>').join('');
    const queryButtons=[['last','上一次'],['closest','最接近'],['complete','上一次完整做到']].map(([type,title])=>
      '<button type="button" data-nt-query="'+type+'" aria-pressed="false">'+title+'</button>').join('');
    const filters='<details data-nt-conditions class="nt-history-detail"><summary>日期、组别和侧别</summary>'+
      '<div class="fx-fieldgrid">'+dates+
      '<label class="fx-field"><span>组别</span><select name="setRole"><option value="">全部正式组</option>'+
      '<option value="top">顶组</option><option value="backoff">回退组</option></select></label>'+
      '<label class="fx-field"><span>侧别</span><select name="side"><option value="">常规</option>'+
      '<option value="perSide">两侧各做</option><option value="left">仅左侧</option>'+
      '<option value="right">仅右侧</option></select></label></div></details>';
    const modal=window.ByTimeFeatures.layer('动作历史','训练 · 本机记录',
      '<form data-nt-history-form novalidate><label class="fx-field"><span>动作</span><select name="exerciseId">'+
      options+'</select></label>'+fields+filters+'<div class="fx-tabs" aria-label="查询方式" role="group">'+
      queryButtons+'</div></form><div data-nt-history-result aria-live="polite"></div>',parent);
    modal.dialog.classList.add('nt-history-dialog');
    const form=modal.body.querySelector('form'), out=modal.body.querySelector('[data-nt-history-result]');
    const {exerciseId,weight,sets,reps,setRole,side,from,to}=form.elements;
    const proposal=initial?.proposal;
    if(proposal && (proposal.measure||'reps')==='reps'){
      if(!proposal.weightUnknown){
        weight.value=proposal.weight;
        sets.value=proposal.sets;
        reps.value=proposal.reps;
      }
      setRole.value=initial.setRole||'';
      side.value=proposal.perSide?'perSide':proposal.side||'';
    }
    to.value=ctx.state.today;
    let version=0;
    const actions=[...form.querySelectorAll('[data-nt-query]')];
    function select(kind){
      for(const el of actions){
        const hit=el.dataset.ntQuery===kind;
        el.setAttribute('aria-pressed',String(hit));
        el.classList.toggle('is-selected',hit);
      }
    }
    form.oninput=()=>{++version;out.replaceChildren();modal.error('');select(null);};
    const search=async kind=>{
      const call=++version;
      const current=()=>version===call && out.isConnected && ctx.isCurrent?.()!==false;
      out.replaceChildren();modal.error('');select(kind);
      const data={kind,exerciseId:Number(exerciseId.value)};
      const target=[weight,sets,reps];
      const supplied=target.some(input=>input.value!=='' || input.validity.badInput);
      if(kind!=='last'||supplied){
        const invalid=target.find(el=>el.value===''||!el.validity.valid);
        if(invalid){
          modal.error('请核对重量、组数和每组次数。只查上一次可以把这三项都留空。');
          invalid.focus();return;
        }
        for(const input of target)data[input.name]=input.valueAsNumber;
      }
      for(const input of [from,to]){
        if(!input.validity.valid){
          form.querySelector('details').open=true;modal.error('日期请选到今天或更早。');input.focus();return;
        }
        if(input.value)data[input.name]=input.value;
      }
      if(side.value==='perSide')data.perSide=true;
      else if(side.value)data.side=side.value;
      if(setRole.value)data.setRole=setRole.value;
      out.textContent='正在查找…';
      try{
        const result=await ctx.api('next-training/history',{method:'POST',body:JSON.stringify(data)});
        if(!current())return;
        out.innerHTML=historyAnswer(result);
        for(const link of out.querySelectorAll('[data-nt-source]'))link.onclick=async()=>{
          if(!current())return;
          out.inert=true;
          try{await openRecord(ctx,result.workoutRevision,result.session||result.nearest,Number(link.dataset.ntSource),current);}
          catch(error){if(current())modal.error(error.message);}
          finally{out.inert=false;}
        };
      }catch(error){if(current()){out.replaceChildren();modal.error(error.message);}}
    };
    form.onsubmit=event=>{event.preventDefault();search('last');};
    for(const action of actions) action.onclick=()=>search(action.dataset.ntQuery);
    search('last');
  }

  function metrics(items) {
    return '<dl class="nt-metrics">' + items.map(([name, value, measure]) =>
      '<div><dt>' + name + '</dt><dd>' + unit(value, measure) + '</dd></div>').join('') + '</dl>';
  }

  function evidence(readiness, context) {
    const labels = {soreness:'肌肉酸痛', motivation:'训练意愿', fatigue:'当天疲劳'};
    const {sessions, sleep, signals} = readiness.evidence;
    const byDay = new Map();
    const exercisesByDate = new Map(context.recentSessions.map(row => [row.date, row.exercises]));
    const add = (date, items) => {
      const recorded = items.filter(([, value]) => value != null);
      if (recorded.length) byDay.set(date, [...(byDay.get(date) || []), ...recorded]);
    };
    for (const row of sessions) {
      add(row.date, [['完成组数', row.completedSets, '组'], ['训练强度', row.effort, '级'], ['训练疲劳', row.fatigue, '级']]);
    }
    for (const row of sleep) {
      add(row.date, [['睡眠', row.hours, '小时'], ['睡眠质量', row.quality, '级']]);
    }
    for (const row of signals) {
      if (Object.hasOwn(labels, row.kind)) add(row.date, [[labels[row.kind], row.value, '级']]);
    }
    const dates = [...byDay.keys()].sort().reverse();
    const warnings = readiness.status==='cautious'?'':readiness.reasons.map(reason => '<li>' + escape(reason) + '</li>').join('');
    const headline = readiness.status === 'cautious' ? '近期恢复需留意' :
      readiness.status === 'unknown' ? '恢复记录不足' : '按现有记录安排';
    const summary = [
      ['最近一次完成', sessions[0]?.completedSets, '组'],
      ['平均睡眠', readiness.avgSleepHours, '小时'],
      ['平均训练强度', readiness.avgEffort, '级'],
      ['当天疲劳', readiness.latestBodyFatigue, '级'],
      ['肌肉酸痛', readiness.latestSoreness, '级'],
      ['训练意愿', readiness.latestMotivation, '级'],
      ['平均睡眠质量', readiness.avgSleepQuality, '级'],
      ['平均训练疲劳', readiness.avgWorkoutFatigue, '级']
    ].filter(([, value]) => value != null).slice(0, 3);
    const history = dates.map(date => {
      const exercises = exercisesByDate.get(date);
      return '<li><time datetime="' + escape(date) + '" title="' + escape(dayLabel(date)) + '">'
        + escape(dayShort(date)) + '</time><div>' + metrics(byDay.get(date))
        + (exercises?.length ? '<p class="nt-exercises">' + escape(exercises.join('、')) + '</p>' : '') + '</div></li>';
    }).join('');
    const goal = context.goal ? line([context.goal.name, context.goal.specialtyExerciseName]) : '尚未设置';
    return '<section class="nt-evidence" data-next-training-evidence><div class="nt-section-head"><h3>近期训练与目标</h3>'
      + '<span class="nt-readiness" data-status="' + escape(readiness.status) + '">' + headline + '</span></div>'
      + '<p class="nt-goal">训练目标 <strong>' + escape(goal) + '</strong></p>'
      + (summary.length ? '<div class="nt-overview">' + metrics(summary) + '</div>' : '<p class="fx-note">暂无近期训练或恢复记录</p>')
      + (warnings ? '<ul class="nt-reasons">' + warnings + '</ul>' : '')
      + (history ? '<details class="nt-history-detail"><summary>查看 ' + format(dates.length) + ' 天的训练与恢复记录</summary>'
        + '<ul class="nt-history">' + history + '</ul></details>' : '') + '</section>';
  }

  const fields = {
    sets: ['剩余组数',1,100,1], reps: ['每组次数',1,500,1], weight: ['重量（公斤）',0,1200,'any'],
    rest: ['组间休息（秒）',0,3600,1], durationSeconds: ['每组时长（秒）',0.01,86400,'any']
  };
  function editFields(row) {
    return row.editableFields.map(key=>{
      const [label,min,max,step] = fields[key];
      const value = key==='weight' && row.proposal.weightUnknown ? '' :
        (row.proposal[key] ?? (key==='rest' ? row.restSeconds : ''));
      const cap=key==='sets' && row.completedSets ? row.remainingSets : max;
      return `<label class="fx-field"><span>${key==='sets'&&!row.completedSets?'组数':label}</span>
        <input data-nt-field="${key}" type="number" min="${min}" max="${cap}" step="${step}"
         ${value===''?'placeholder="留空待填"':'required'} inputmode="${step===1?'numeric':'decimal'}" value="${escape(value)}"></label>`;
    }).join('');
  }

  const doseText=(row,rest)=>line([prescription({...row,rest:null}),rest?'休 '+unit(rest,'秒'):'不休息']);
  function option(row) {
    const baseline = row.planned && {...row.planned,sets:row.remainingSets};
    const stage = row.planned && (row.setRole||row.planned.phase!=='work') ?
      window.ByTimeTrainingImport.phaseLabel({...row.planned,setRole:row.setRole}):'';
    const facts=[];
    const target = window.ByTimeTrainingImport.targetLabel(row);
    if(target)facts.push(['目标',target]);
    if(row.equipment)facts.push(['器械',row.equipment+(row.equipmentAvailable===false?' · 待核对':'')]);
    const proposal = doseText(row.proposal,row.restSeconds);
    const name = 'nt-choice-'+escape(row.key);
    const pick=(mode,title,extra='')=>`<label class="nt-choice"><input type="radio" name="${name}" data-nt-mode="${mode}"
      value="${escape(row.key)}" ${extra}><span>${title}</span></label>`;
    return `<li data-next-training-item data-nt-key="${escape(row.key)}">
      <div class="nt-item-head">${window.ByTimeExerciseMotion.icon(row)}
        <div class="nt-option-main"><h4>${escape(line([window.ByTimeTrainingImport.displayName(row),stage]))}</h4>
          ${row.completedSets?`<small>已完成 ${row.completedSets} 组</small>`:''}
          ${baseline && row.canApply ? `<p class="nt-was">原定剩余 · ${escape(prescription(baseline))}</p>`:''}
          <p class="nt-prescription">${baseline&&row.canApply?'建议 · ':''}${escape(proposal)}</p></div>
        <small class="nt-cost">约 ${format(row.estimatedMinutes)} 分钟</small>
      </div>
      ${window.ByTimeBenchFeedback.hint(row.benchCue)}
      <div class="nt-decide" role="group" aria-label="${escape(row.name)}的安排">
        ${pick('keep',baseline?'按原计划':'暂不加入','checked')}
        ${row.canApply?pick('take',baseline?'采用调整':'加入计划','data-next-training-choose'):''}
        ${row.editableFields.length?pick('edit','修改'):''}
      </div>
      <div class="nt-edit" hidden>${editFields(row)}</div>
      <details class="nt-option-detail"><summary>执行提示与依据</summary><p class="fx-note">${escape(row.cue)}</p>
        ${facts.length?'<dl class="nt-comparison">'+facts.map(([title,value])=>'<div><dt>'+title+'</dt><dd>'+escape(value)+'</dd></div>').join('')+'</dl>':''}
        ${decisionMarkup(row)}
        ${row.reasons.length?'<p class="fx-note">'+escape(row.reasons.join(' '))+'</p>':''}</details></li>`;
  }

  // Preserve each group as one movement in the read-only calendar preview.
  // Adjustable proposals keep individual checkboxes and server-issued identifiers.
  function calendarGroup(group) {
    const first=group[0], entries=[];
    for(const row of group){
      const item={...row.proposal,exerciseId:row.exerciseId,setRole:row.setRole,targets:row.targets,technique:row.technique};
      const key=JSON.stringify(item);
      if(entries.at(-1)?.key===key)entries.at(-1).item.sets+=item.sets;
      else entries.push({key,item});
    }
    const phases=['warmup','work','mobility'].map(phase=>{
      const count=group.reduce((sum,r)=>sum+((r.proposal.phase||'work')===phase?r.proposal.sets:0),0);
      return count?window.ByTimeTrainingImport.phaseLabel({phase})+' '+count+' 组':'';
    });
    const details=entries.map(({item})=>'<p class="nt-prescription">'+escape(line([
      window.ByTimeTrainingImport.phaseLabel(item),window.ByTimeTrainingImport.rowDescription(item,'plan')]))+'</p>').join('');
    const past=group.find(row=>row.actual)?.actual;
    return '<li data-next-training-item><div class="nt-item-head">'+window.ByTimeExerciseMotion.icon(first)
      +'<div class="nt-option-main"><h4>'+escape(window.ByTimeTrainingImport.displayName(first))+'</h4><p class="nt-prescription">'+escape(line(phases))+'</p></div>'
      +'<span class="nt-unchanged">沿用已安排</span></div><details class="nt-option-detail"><summary>查看组次和目标</summary>'
      +details+(past?'<p class="fx-note">首个有记录组别的上次表现</p>'+performance(past):'')
      +'</details>'+window.ByTimeBenchFeedback.hint(group.find(row=>row.benchCue)?.benchCue)+'<details class="nt-option-detail"><summary>逐组修改</summary><ul class="nt-options nt-set-list">'
      +group.map(row=>option(row).replace('data-next-training-item','data-nt-group-entry').replace('<h4>','<strong>').replace('</h4>','</strong>')).join('')+'</ul></details></li>';
  }

  function optionList(items) {
    const groups=[];
    for(const item of items){
      const previous=groups.at(-1)?.at(-1);
      if(item.setGroup!=null&&previous?.setGroup===item.setGroup&&previous.exerciseId===item.exerciseId&&
         !item.canApply&&!previous.canApply)groups.at(-1).push(item);
      else groups.push([item]);
    }
    return groups.map(group=>group.length>1?calendarGroup(group):option(group[0])).join('');
  }

  function conditions(options) {
    const parts = options.map(({id, name}) => '<label><input type="checkbox" name="part" value="' + escape(id)
      + '"><span>' + escape(name) + '</span></label>').join('');
    return '<section class="nt-today"><div class="nt-section-head"><h3>训练条件</h3><span>选填</span></div>'
      + '<form class="nt-form" data-next-training-form novalidate>'
      + '<div class="fx-tabs nt-mode" role="group" aria-label="输入方式">'
      + '<button type="button" class="is-selected" aria-pressed="true" data-next-training-mode="form">快捷填写</button>'
      + '<button type="button" aria-pressed="false" data-next-training-mode="text">文字描述</button></div>'
      + '<div class="nt-inputs" data-nt-inputs="form"><fieldset class="nt-parts"><legend>目标部位</legend>'
      + '<div>' + parts + '</div></fieldset>'
      + '<div class="nt-numbers"><label class="fx-field"><span>疲劳程度（1 至 10）</span>'
      + '<input type="number" name="fatigue" inputmode="numeric" min="1" max="10" step="1" placeholder="按近期记录"></label>'
      + '<label class="fx-field"><span>可用时间（分钟）</span>'
      + '<input type="number" name="minutes" inputmode="numeric" min="5" max="180" step="1" placeholder="不限"></label></div>'
      + '<div class="nt-shortcuts">'+[['minutes',[30,45,60],'分钟'],['fatigue',[3,5,8],'级']].map(([k,values,unit])=>'<div>'+values.map(v=>button(v+unit,`data-set-condition="${k}" value="${v}"`)).join('')+'</div>').join('')+'</div></div>'
      + '<div class="nt-inputs" data-nt-inputs="text" hidden><label class="fx-field"><span>训练要求</span>'
      + '<textarea name="description" rows="3" maxlength="300" placeholder="例如：今天练胸和背，疲劳 4 分，有 40 分钟"></textarea></label></div>'
      + '<p class="nt-form-note fx-note" data-next-training-message role="status" tabindex="-1"></p><div class="nt-actions">'
      + '<button type="button" class="fx-btn fx-secondary" data-next-training-parse hidden>识别并填入</button>'
      + '<button type="submit" class="fx-btn fx-primary" data-next-training-generate>生成训练计划</button></div></form></section>';
  }

  function contextReadout({nutrition:n, constraints:c, schedule:s, missing}) {
    const diet = n.mealCount ? line([unit(n.mealCount,'餐'),unit(n.kcal,'千卡'),
      ...[['protein','蛋白质'],['carbs','碳水'],['fat','脂肪']].map(([k,v])=>n[k]!=null?v+' '+unit(n[k],'克'):''),
      n.partial?'记录不完整':'已记完']) : '暂无餐食';
    const at = line([s?.explicitTime ? s.clock : '未指定时间', c.minutes ? unit(c.minutes,'分钟') : '不限时长']);
    return `<dl class="nt-context" data-nt-context>
      <div><dt>可用时间</dt><dd>${escape(at)}</dd></div>
      <div><dt>今日饮食</dt><dd>${escape(diet)}</dd></div>
      ${c.equipment.length?`<div><dt>器械</dt><dd>${escape(c.equipment.join('、'))}</dd></div>`:''}
      ${missing.length?`<div><dt>缺少资料</dt><dd>${escape(missing.join('、'))}</dd></div>`:''}
    </dl>`;
  }

  function resultMarkup(draft, available, reported) {
    const parts = [...new Set(draft.items.map(row=>row.parts?.[0]).filter(Boolean))].join(' · ');
    const estimate = draft.estimatedMinutes == null ? '' : '约 '+unit(draft.estimatedMinutes,'分钟');
    const risk = draft.readiness.status==='cautious' ? '<p class="nt-warning">'+escape(draft.readiness.reasons.join(' '))+'</p>' : '';
    const reasons = [draft.scheduleNote,...draft.sessionReasons].filter(Boolean).join(' ').replace(/\d{4}-\d{2}-\d{2}/g,dayShort);
    const {schedule, todayWorkingSets:actual} = draft.context;
    const main = reported?.main ? draft.context.todayProgress : null;
    const groupName = row=>row.name+(sideLabel(row)?'（'+sideLabel(row)+'）':'');
    const single = main?.length===1 ? main[0] : null;
    const counted=main?(single?.completedSets??null):actual;
    const caption=single?groupName(single)+'已记 '+single.completedSets+' 组':'今日正式组已记 '+format(actual)+' 组';
    const conflict = reported!=null && reported.sets!==counted;
    const progress = reported!=null || actual ? `<div class="${conflict?'nt-warning':'fx-note'}" data-nt-progress>
      ${escape(caption)}${conflict?'，文字提到'+(main?'主项':'共')+' '+format(reported.sets)+' 组。请核对，口述组数不计入记录。':''}
      ${conflict && main?.length>1?`<p>${escape(main.map(r=>groupName(r)+' '+unit(r.completedSets,'组')).join(' · '))}</p>`:''}
      ${conflict?button('按现有记录安排','data-nt-trust'):''}</div>` : '';
    const flags = [schedule?.locked?'已锁定安排。如需调整，请先在未来七天中解锁。':'',
      schedule?.timeHeld?'训练时段待核对，训练准备提醒已暂停。':'',schedule?.conflict?'时间与日程冲突，请先核对时段。':'',
      ['skipped','done'].includes(schedule?.status)?'当日日程已结束或跳过，请核对训练状态。':'',
      draft.items.some(item=>item.equipmentAvailable===false)?'部分器械未在档案中，练前请确认。':''];
    const deferred = draft.deferred.length ? `<details class="nt-deferred"><summary>暂缓 ${draft.deferred.length} 项 · 日历原计划保留</summary>
      <p class="fx-note">${escape(draft.deferred.map(i=>i.name+' '+unit(i.sets,'组')).join('、'))}</p></details>` : '';
    const custom = draft.preferences.parts.length || draft.preferences.minutes || draft.preferences.fatigue;
    const start = draft.canStart ? button((draft.inProgress?'继续训练':'开始训练')+(custom||available?' · 已保存计划':''),'data-nt-start','primary') : '';
    return `<section class="nt-result"><header class="nt-session"><div><h3 class="nt-session-title">${escape(parts||'训练安排')}</h3>
      <p class="fx-note nt-session-meta">${escape(line([dayShort(draft.date),schedule?.explicitTime?schedule.clock:null,estimate,available?'待选草案':'日历计划']))}</p></div>
      ${button(window.btIcon('adjust',16)+'调整','data-nt-adjust')}</header>${weekMarkup(draft)}${risk}${progress}
      ${flags.some(Boolean)?`<p class="nt-warning">${escape(flags.join(''))}</p>`:''}
      ${draft.items.length?'<ul class="nt-options">'+optionList(draft.items)+'</ul>':'<p class="fx-note">当前条件下没有可安排的动作。</p>'+button('检查训练设置','data-action="training-planner"')}
      ${deferred}
      <div class="nt-confirm">
        <p data-nt-review role="status" hidden></p>
        <footer class="nt-actions">
          ${button('刷新差异','data-nt-reload hidden')}
          ${draft.items.length?button('保存所选计划','data-next-training-apply disabled'+(available?'':' hidden'),'primary'):''}
          ${start}
        </footer>
      </div>
      <details class="nt-more"><summary data-nt-info>${window.btIcon('info',16)} 推荐依据与恢复记录</summary>
      <p class="fx-note">${escape(reasons)}</p>${contextReadout(draft.context)}${window.ByTimeTrainingPlanner.methodCard(draft.method||draft.methodReference)}${evidence(draft.readiness,draft.context)}</details></section>`;
  }

  let dismiss;
  function dismissReceipt(){dismiss?.();}
  function savedCard(ctx, saved, date, count, fresh) {
    if(ctx.isCurrent?.()===false)return;
    dismissReceipt();
    window.ByTimeMealEditor?.dismissReceipt?.();
    const card=document.createElement('aside');
    card.className='meal-receipt nt-receipt';
    card.setAttribute('aria-label','训练计划操作');
    const note=document.createElement('span');
    note.setAttribute('role','status');
    note.textContent=dayShort(date)+' · 已保存 '+count+' 项'+(!fresh?'，请刷新核对':'');
    card.append(note);
    let timer;
    const close=()=>{clearTimeout(timer);card.remove();if(dismiss===close)dismiss=null;};
    dismiss=close;
    const control=(name,title,fn)=>{
      const btn=document.createElement('button');
      btn.textContent=title;btn.dataset.ntReceipt=name;btn.type='button';
      btn.onclick=()=>ctx.isCurrent?.()===false?close():fn(btn);
      card.append(btn);
    };
    control('view','查看计划',()=>{
      window.ByTimeTraining.selectDate(ctx,date);ctx.navigate('training');
    });
    if(fresh?.today===date)control('start','开始训练',async(btn)=>{
      btn.disabled=true;
      try{
        const state=await ctx.refresh();
        if(!card.isConnected||ctx.isCurrent?.()===false)return;
        if(!state||state.today!==date||state.mode!==ctx.mode)throw Error('日期或档案已变更，请重新读取。');
        if(!state.workouts.some(w=>w.date===date&&!w.done&&!w.failed))throw Error('当天已没有待练动作。');
        close();
        window.ByTimeFocus.open({...ctx,state});
      }catch(error){if(card.isConnected){btn.disabled=false;note.textContent=error.message;}}
    });
    if(saved.undoToken)control('undo','撤回',async(btn)=>{
      for(const b of card.querySelectorAll('button'))b.disabled=true;
      try{
        const result=await ctx.api('next-training/undo',{method:'POST',body:JSON.stringify({confirm:true,undoToken:saved.undoToken})});
        if(!card.isConnected)return;
        btn.remove();
        card.querySelector('[data-nt-receipt=start]')?.remove();
        note.textContent='已撤回 '+result.restored+' 项'+(result.skipped?' · 有进度或更改的 '+result.skipped+' 项已保留':'');
        await ctx.refresh().catch(()=>{note.textContent+='，请刷新核对';});
        clearTimeout(timer);timer=setTimeout(close,8000);
      }catch(error){note.textContent=error.message;}
      finally{for(const b of card.querySelectorAll('button'))b.disabled=false;}
    });
    control('close','×',close);
    card.lastChild.setAttribute('aria-label','关闭计划操作');
    document.body.append(card);
    timer=setTimeout(close,saved.undoToken?15*60*1000:12000);
  }

  async function open(ctx) {
    const modal = window.ByTimeFeatures.layer('下一练', '训练计划', '<div data-next-training-host><p class="fx-note" role="status">正在读取近期记录…</p></div>');
    modal.dialog.classList.add('nt-dialog');
    const host = modal.body.querySelector('[data-next-training-host]');
    const post = (path, body) => ctx.api('next-training/' + path, {method:'POST', body:JSON.stringify(body)});

    function display(data) {
      host.innerHTML = '<div data-next-training-ready><div data-next-training-result></div>'
        + '<details class="nt-settings"><summary>时长、疲劳与部位</summary>'+conditions(data.partOptions)+'</details></div>';
      const form = host.querySelector('[data-next-training-form]');
      const result = host.querySelector('[data-next-training-result]');
      const notice = form.querySelector('[data-next-training-message]');
      const parse = form.querySelector('[data-next-training-parse]');
      const generate = form.querySelector('[data-next-training-generate]');
      const parts = [...form.querySelectorAll('[name="part"]')];
      const {fatigue, minutes, description} = form.elements;
      const tabs = [...form.querySelectorAll('[data-next-training-mode]')];
      if(data.preferences.minutes)minutes.value=data.preferences.minutes;
      let reported=null;
      let inputMode = 'form';
      let busy = false;

      function switchMode(mode) {
        inputMode = mode;
        for (const tab of tabs) {
          const active = tab.dataset.nextTrainingMode === mode;
          tab.classList.toggle('is-selected', active);
          tab.setAttribute('aria-pressed', String(active));
        }
        for (const panel of form.querySelectorAll('[data-nt-inputs]')) panel.hidden = panel.dataset.ntInputs !== mode;
        parse.hidden = mode !== 'text';
        generate.hidden = mode !== 'form';
        notice.textContent = '';
      }

      function setBusy(value) {
        busy = value;
        for (const control of form.elements) control.disabled = value;
      }

      function showDraft(draft) {
        result.innerHTML = '<button type="button" class="tc-entry" data-nt-chat>'+window.btIcon('spark',16)+'和小步聊训练</button>'+
          resultMarkup(draft, draft.items.some(row => row.canApply),reported);
        result.querySelector('[data-nt-chat]').onclick=()=>window.ByTimeTrainingChat.open(ctx,{
          parent:modal,date:draft.items.some(r=>r.recordId)?draft.date:ctx.state.today,afterChange:load
        });
        const start=result.querySelector('[data-nt-start]');

        for(const el of result.querySelectorAll('[data-bench-source]'))
          el.onclick=()=>window.ByTimeBenchFeedback.source(ctx,draft.context.benchCue);
        const settings=host.querySelector('.nt-settings');
        settings.open=false;
        result.querySelector('[data-nt-adjust]').onclick=()=>{settings.open=true;settings.querySelector('summary').focus();settings.scrollIntoView({block:'start'})};
        const apply = result.querySelector('[data-next-training-apply]');
        const reload=result.querySelector('[data-nt-reload]');
        const trust=result.querySelector('[data-nt-trust]');
        const preview=result.querySelector('[data-nt-review]');
        let checked=!trust, version=0, timer, ready=null, inFlight=null;
        const active=()=>preview.isConnected && ctx.isCurrent?.()!==false;
        const rows=[...result.querySelectorAll('[data-nt-key]')];
        const byKey=new Map(draft.items.map(row=>[row.key,row]));
        for(const control of result.querySelectorAll('[data-nt-history]'))
          control.onclick=()=>openHistory(ctx,byKey.get(control.dataset.ntHistory),modal);
        const meta=result.querySelector('.nt-session-meta');
        const original=meta.textContent;
        const latest=async()=>{
          if(busy)return;
          ++version;clearTimeout(timer);modal.error('');setBusy(true);
          result.inert=true;
          try{
            const updated=await post('preview',{preferences:draft.preferences});
            if(active()){
              showDraft(updated);
              result.querySelector('h3').scrollIntoView({block:'nearest'});
            }
          }catch(error){if(active())modal.error(error.message);}
          finally{result.inert=false;setBusy(false);}
        };
        reload.onclick=latest;

        const warn=(msg,again=false)=>{
          if(!active())return;
          preview.hidden=false;preview.textContent=msg;preview.classList.add('nt-warning');
          if(again)reload.hidden=false;
        };
        if(start){
          start.disabled=!checked;
          start.onclick=async()=>{
            if(busy||!checked)return;
            setBusy(true);result.inert=true;
            try{
              const current=await post('preview',{preferences:draft.preferences});
              if(!active())return;
              if(current.token!==draft.token || !current.canStart)
                return warn('已保存的计划或进度有变化，请先刷新差异。',true);
              const fresh=await ctx.refresh();
              if(!active())return;
              if(!fresh||fresh.today!==draft.date||fresh.mode!==ctx.mode)
                return warn('档案或日期已变，请重新打开。',true);
              window.ByTimeFocus.open({...ctx,state:fresh});
            }catch(error){warn(error.message,true);}
            finally{setBusy(false);result.inert=false;}
          };
        }
        function selection(){
          const edits={},items=[];
          let invalid=false;
          for(const row of rows){
            const mode=row.querySelector('[data-nt-mode]:checked').dataset.ntMode;
            const panel=row.querySelector('.nt-edit');
            panel.hidden=mode!=='edit';
            row.classList.toggle('nt-selected',mode!=='keep');
            const key=row.dataset.ntKey;
            const item=byKey.get(key);
            if(mode!=='keep')items.push(key);
            if(mode==='edit')for(const field of panel.querySelectorAll('input')){
              if(!field.validity.valid){invalid=true;continue;}
              if(field.value==='' || field.defaultValue!=='' && field.valueAsNumber===Number(field.defaultValue))continue;
              (edits[key]??={})[field.dataset.ntField]=field.valueAsNumber;
            }
            const dose={...item.proposal,...edits[key]};
            if(edits[key]?.weight!=null)dose.weightUnknown=false;
            row.querySelector('.nt-prescription').textContent=
              (mode==='edit'?'调整后 · ':item.planned&&item.canApply?'建议 · ':'')+doseText(dose,dose.rest??item.restSeconds);
            row.querySelector('.nt-cost').hidden=mode==='edit';
          }
          return {data:{token:draft.token,preferences:draft.preferences,items,edits},invalid};
        }
        function recalculate(){
          const call=++version;
          clearTimeout(timer);ready=null;
          if(busy||!active())return;
          if(!apply)return;
          const {data,invalid}=selection();
          apply.disabled=true;apply.hidden=!data.items.length&&!draft.items.some(x=>x.canApply);
          if(start){start.hidden=!!data.items.length;start.disabled=!checked;}
          preview.hidden=true;preview.textContent='';preview.classList.remove('nt-warning');
          meta.textContent=data.items.length?dayShort(draft.date)+' · 调整中':original;
          if(!data.items.length)return;
          if(!checked)return warn('请先核对已完成组数。');
          if(invalid)return warn('请核对组数、计时、次数或重量。');
          preview.hidden=false;preview.textContent='正在核对剩余时间…';
          timer=setTimeout(async()=>{
            if(!active()||call!==version)return;
            try{
              const total=await post('review',data);
              if(!active()||call!==version)return;
              const duration=unit(total.minutes,'分钟')+(total.limit?' / 可用 '+unit(total.limit,'分钟'):'');
              meta.textContent=line([dayShort(draft.date),draft.context.schedule?.explicitTime?draft.context.schedule.clock:null,
                  '约 '+unit(total.minutes,'分钟'),'待确认']);
              if(total.over)return warn('预计 '+duration+'。请减少组数或调整时间。');
              preview.textContent=line(['选中 '+unit(total.changes,'项'),total.retained?'沿用 '+unit(total.retained,'项'):'',
                '剩余 '+unit(total.sets,'组'),'约 '+duration]);
              ready=data;apply.disabled=false;
            }catch(error){if(call===version)warn(error.message,error.status===409||!error.status);}
          },110);
        }
        if(trust)trust.onclick=()=>{
          checked=true;trust.parentNode.className='fx-note';trust.parentNode.textContent='已按日记中的 '+draft.context.todayWorkingSets+' 组安排，口述组数未记账。';
          if(start)start.disabled=false;
          recalculate();
        };
        if(!apply)return;
        result.oninput=recalculate;
        apply.onclick=async()=>{
          if(busy||!checked||!ready||!active())return;
          const {data,invalid}=selection();
          if(invalid||JSON.stringify(data)!==JSON.stringify(ready))return recalculate();
          if(!inFlight||JSON.stringify(inFlight.data)!==JSON.stringify(data))
            inFlight={data,requestId:crypto.randomUUID()};
          setBusy(true);result.inert=true;apply.disabled=true;
          modal.error('');
          try{
            const saved=await post('apply',{...data,confirm:true,requestId:inFlight.requestId});
            if(ctx.isCurrent?.()===false)return;
            if(active())modal.finish();
            const fresh=await ctx.refresh().catch(()=>null);
            savedCard(ctx,saved,draft.date,data.items.length,fresh);
          }catch(error){
            if(!active())return;
            if(error.status===409){ready=null;warn(error.message,true);}
            else {modal.error(error.message);apply.disabled=false;}
          }finally{setBusy(false);result.inert=false;}
        };
      }

      for (const tab of tabs) tab.onclick = () => switchMode(tab.dataset.nextTrainingMode);
      for(const shortcut of form.querySelectorAll('[data-set-condition]'))shortcut.onclick=()=>{
        const field=form.elements[shortcut.dataset.setCondition];field.value=shortcut.value;
        field.dispatchEvent(new Event('input',{bubbles:true}));field.focus();
      };
      form.oninput = event => {
        if(event.target===description)reported=null;
        result.replaceChildren();
        notice.textContent = '';
      };
      parse.onclick = async () => {
        const text = description.value.trim();
        if (busy) return;
        if (!text) {
          notice.textContent = '请先填写今天的训练想法。';
          description.focus();
          return;
        }
        setBusy(true);
        modal.error('');
        try {
          const {preferences, unparsed,reportedCompletedSets,reportedMain} = await post('parse', {text});
          if (!host.isConnected) return;
          reported=reportedCompletedSets==null?null:{sets:reportedCompletedSets,main:!!reportedMain};
          if (reported==null && !preferences.parts.length && preferences.fatigue == null && preferences.minutes == null) {
            notice.textContent = '没找到可用的训练条件，可以修改文字或切换为快捷填写。';
            return;
          }
          for (const part of parts) part.checked = preferences.parts.includes(part.value);
          fatigue.value = preferences.fatigue ?? '';
          minutes.value = preferences.minutes ?? '';
          result.replaceChildren();
          switchMode('form');
          notice.textContent = (reported!=null?'口述已完成 '+format(reported.sets)+' 组，只核对，不记账。':'') + (unparsed ? '已填入识别到的条件，仍有部分文字未识别。请核对。' : '已填入，可修改后生成计划。');
        } catch (error) {
          if (host.isConnected) notice.textContent = error.message;
        } finally {
          setBusy(false);
          if (host.isConnected && inputMode === 'form') notice.focus();
        }
      };
      form.onsubmit = async event => {
        event.preventDefault();
        if (busy || inputMode !== 'form') return;
        modal.error('');
        const invalid = !fatigue.validity.valid ? fatigue : !minutes.validity.valid ? minutes : null;
        if (invalid) {
          notice.textContent = invalid === fatigue ? '疲劳程度请填 1 至 10 的整数。' : '可用时间请填 5 至 180 分钟的整数。';
          invalid.focus();
          return;
        }
        const preferences = {parts:parts.filter(part => part.checked).map(part => part.value),
          fatigue:fatigue.value === '' ? null : fatigue.valueAsNumber, minutes:minutes.value === '' ? null : minutes.valueAsNumber};
        result.replaceChildren();
        notice.textContent = '正在生成训练草案…';
        setBusy(true);
        try {
          const draft = await post('preview', {preferences});
          if (host.isConnected) {
            showDraft(draft);
            notice.textContent = '';
            const heading = result.querySelector('h3');
            heading.tabIndex = -1;
            heading.focus();
          }
        } catch (error) {
          if (host.isConnected) notice.textContent = error.message;
        } finally {
          setBusy(false);
        }
      };
      showDraft(data);
    }

    async function load() {
      modal.error('');
      host.textContent = '正在读取近期记录…';
      try {
        const schedule=ctx.state.schedule;
        const data = schedule?.defaultDuration||schedule?.customDuration&&ctx.state.agenda.exercise
          ?await post('preview',{preferences:{minutes:schedule.minutes}}):await ctx.api('next-training');
        if (host.isConnected) display(data);
      } catch (error) {
        if (host.isConnected) {
          host.innerHTML = button('重新读取', 'data-next-training-reload');
          host.querySelector('button').onclick = load;
          modal.error(error.message);
        }
      }
    }

    await load();
  }

  window.ByTimeNextTraining = Object.freeze({open,openHistory,dismissReceipt});
})();
