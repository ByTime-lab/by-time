(() => {
  'use strict';

  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const num=v=>Number(v).toLocaleString('zh-CN',{maximumFractionDigits:2});
  const qty=(v,label)=>v==null?'':num(v)+' '+label;
  const join=parts=>parts.filter(Boolean).join(' · ');
  const short=day=>Number(day.slice(5,7))+'月'+Number(day.slice(8))+'日';
  const button=(text,attrs,primary=false)=>'<button type="button" class="fx-btn fx-'+
    (primary?'primary':'secondary')+'" '+attrs+'>'+esc(text)+'</button>';
  const actionName={move:'顺延',shorten:'缩短',skip:'跳过',add:'安排训练'};
  const stateName={fixed:'已固定',adjustable:'可调整',tentative:'待定'};
  const dose=row=>join([row.name,row.setRole==='top'?'顶组':row.setRole==='backoff'?'回退组':'',
    row.perSide?'每侧':row.side==='left'?'左侧':row.side==='right'?'右侧':'',
    row.reps!=null?(row.weight==null?'重量待填':qty(row.weight,'公斤')):'',
    (row.beforeSets!=null&&row.sets!==row.beforeSets?num(row.beforeSets)+' → ':'')+qty(row.sets,'组')+
      (row.reps!=null?' × '+qty(row.reps,'次'):row.durationSeconds?' × '+qty(row.durationSeconds,'秒'):''),
    qty(row.minutes,'分钟'),qty(row.meters,'米')]);
  const slot=row=>row?short(row.date)+' '+row.clock+' · '+qty(row.minutes,'分钟'):'';
  const lock=d=>d.canLock?button(d.locked?'解锁':'锁定这一项','data-wa-lock="'+esc(d.date)+'"'):'';

  function loadMarkup(data,period) {
    const l=data.load[period], history=l.sources.slice().reverse();
    const strength=l.unknownSets?'已知 '+(qty(l.knownVolume,'公斤')||'重量不足')+' · '+qty(l.unknownSets,'组缺重量'):
      qty(l.volume,'公斤');
    const hypertrophy=data.goalKind==='hypertrophy';
    const cards=[[hypertrophy?'增肌训练量':'力量训练',l.strengthSets?qty(l.strengthSets,'组'):'暂无实绩',
      join([hypertrophy&&l.strengthSets?qty(l.strengthReps,'次'):'',strength])],
      ['训练天数',qty(l.days,'天'),l.fatigue==null?'疲劳未填':qty(l.fatigueDays,'天')+'平均疲劳 '+qty(l.fatigue,'级')],
      ['睡眠',l.sleepDays?qty(l.sleepHours,'小时'):'未记录','有记录 '+l.sleepDays+' / '+period+' 天']];
    if(l.runDays)cards.push(['跑步',qty(l.runMeters,'米')||'距离未填',qty(l.runMinutes,'分钟')||'时长不全']);
    if(l.sportDays)cards.push(['球类',qty(l.sportDays,'天'),qty(l.sportMinutes,'分钟')||'时长不全']);
    if(l.otherDays)cards.push(['其他训练',qty(l.otherDays,'天'),qty(l.otherMinutes,'分钟')||'时长不全']);
    const numbers=cards.map(([label,value,extra])=>'<div><dt>'+label+'</dt><dd>'+esc(value)+
      '</dd><small>'+esc(extra)+'</small></div>').join('');
    const tabs=['7','28'].map(p=>'<button type="button" data-wa-load-period="'+p+'" aria-pressed="'+
      (period===p)+'" class="'+(period===p?'is-selected':'')+'">近 '+p+' 天</button>').join('');
    const sources=history.length?'<details data-wa-sources><summary>查看原始训练 · '+esc(short(l.start)+' 至 '+short(l.end))+
      '</summary><ol>'+history.map(r=>'<li><button class="wa-source" type="button" data-wa-source="'+r.id+
        '"><time datetime="'+esc(r.date)+'">'+short(r.date)+'</time><span>'+esc(dose(r))+'</span><b>查看</b></button></li>').join('')+
      '</ol></details>':'';
    const comparison=data.comparison;
    const weeks=period==='28'&&comparison.sets.some(v=>v!==null)?'<details data-wa-weeks>'+
      '<summary>每七天的力量组数与平均疲劳</summary><ol>'+
      comparison.sets.map((sets,index)=>'<li><span>'+['前三周','前两周','上一周','近七天'][index]+
        '</span><strong>'+esc(qty(sets,'组')||'未记')+'</strong><span>'+
        esc(qty(comparison.fatigue[index],'级')||'未记')+'</span></li>').join('')+
      '</ol><p class="fx-note">由早到晚。每天优先用恢复记录，没填时取实际训练各组的平均疲劳。</p></details>':'';
    return '<header><strong>实际负荷</strong><div class="fx-tabs">'+tabs+'</div></header>'+
      '<dl>'+numbers+'</dl>'+weeks+sources;
  }

  function selectOptions(entries,selected) {
    return entries.map(([value,title])=>'<option value="'+esc(value)+'"'+
      (value===selected?' selected':'')+'>'+esc(title)+'</option>').join('');
  }

  function localOptions(data) {
    return '<details data-wa-options><summary>临时限制</summary>'+
      '<form class="wa-options"><label class="fx-field"><span>日期</span><select name="day">'+
      selectOptions(data.days.map(d=>[d.date,short(d.date)]),data.date)+'</select></label>'+
      '<label class="fx-field"><span>可用分钟</span><input type="number" name="minutes" step="1" min="5" max="180" placeholder="按日程"></label>'+
      '<label class="fx-field"><span>缺少器械</span><select name="missing">'+
      selectOptions([['','未指定'],...data.equipment.map(s=>[s,s])],'')+'</select></label>'+
      '<label class="wa-sport"><input type="checkbox" name="sport"> 有球赛</label>'+
      '<p class="fx-note">仅本轮试排，不写入实绩。可逐天设置。</p>'+
      button('重新试排','data-wa-replan')+'</form></details>';
  }

  function calendar(data) {
    const days=data.days.map(day=>'<li><div><strong>'+esc(short(day.date))+' · '+
      esc(day.status==='done'?'已完成':day.status==='skipped'?'已跳过':day.status==='active'?'进行中':
        day.names.length||day.manualSport?stateName[day.state]:'未安排')+'</strong><p class="fx-note">'+
      esc(join([day.names.join('、'),day.names.length?day.clock:null,day.manualSport?'本次有球赛':'',day.reason]))+
      '</p></div>'+lock(day)+'</li>').join('');
    return '<details data-wa-days><summary>全部日程与锁定</summary><ul>'+days+'</ul></details>';
  }

  function currentChoice(change,c) {
    const labels=join([actionName[c.kind],c.from?slot(c.from):null]);
    const after=c.to?slot(c.to):'原任务跳过';
    const table=c.workouts.map(r=>{
      const last=r.reference;
      const evidence=last?'<button type="button" class="wa-reference" data-wa-source="'+last.recordIds[0]+'">'+
        esc(join([short(last.date)+' 实绩',last.weightUnknown?'重量未填':qty(last.weight,'公斤'),
          qty(last.sets,'组')+' × '+qty(last.reps,'次'),'查看']))+'</button>':'';
      return '<li>'+esc(dose(r))+evidence+'</li>';
    }).join('');
    const cost=c.to?'按现有组次约 '+qty(c.to.required,'分钟')+'。':'';
    return '<div data-wa-current="'+esc(c.kind)+'"><p>'+esc(labels)+'</p><strong>'+esc(after)+'</strong>'+
      '<p class="fx-note">'+esc(c.impact)+'</p>'+
      (table?'<details><summary>'+esc(join([qty(c.afterSets,'组'),cost]))+'</summary><ul>'+table+
        '</ul><p class="fx-note">'+esc(c.assumptions.join(''))+'</p></details>':'')+'</div>'+
      '<footer>'+button('采用','data-wa-accept',true)+(change.choices.length>1?button('换方案','data-wa-next'):'')+
      lock(change)+'</footer>';
  }

  function changesMarkup(data) {
    const fixed=data.blocked.map(d=>'<article class="wa-blocked"><div><strong>'+esc(join([short(d.date),d.names.join('、')]))+
      '</strong><p>'+esc(d.reason)+(d.state==='fixed'?'，已固定':'')+'，暂不更改。</p></div>'+lock(d)+'</article>').join('');
    const changes=data.changes.map(d=>'<article class="wa-change" data-wa-change="'+d.date+'"><header><h3>'+
      esc(d.names.join('、'))+'</h3><small>'+esc(stateName[d.state])+'</small></header><p class="wa-reason">'+
      esc(d.reason)+'</p><div data-wa-choice>'+currentChoice(d,d.choices[0])+'</div></article>').join('');
    return '<div class="wa-summary"><strong>'+esc(data.summary)+'</strong><span>'+esc(join([data.goal,
      data.frequency?'每周 '+qty(data.frequency,'天'):'']))+'</span></div>'+fixed+changes;
  }

  function savedMarkup(receipt) {
    if(!receipt)return '';
    if(receipt.undone)return '<p data-wa-undone role="status">已撤销本次修改。</p>';
    const summary=join([actionName[receipt.kind]+'已保存',receipt.before?slot(receipt.before):null,
      receipt.after?'调整为 '+slot(receipt.after):null]);
    return '<aside data-wa-receipt><div><strong>'+esc(summary)+'</strong>'+
      '<p class="fx-note">仅撤销本机未变更的任务，当天十五分钟内有效。</p></div>'+
      button('撤销本次修改','data-wa-undo')+'</aside>';
  }

  async function open(ctx) {
    const modal=window.ByTimeFeatures.layer('未来七天','训练计划',
      '<div data-week-agent role="status">正在核对日程和训练进度…</div>');
    modal.dialog.classList.add('wa-dialog');
    const root=modal.body.querySelector('[data-week-agent]');
    const post=(action,data)=>ctx.api('week-agent/'+action,{method:'POST',body:JSON.stringify(data)});
    const current=()=>root.isConnected && ctx.isCurrent?.()!==false;
    let period='7', constraints={}, receipt=null, running=false, attempt=null;

    async function readSource(data,id){
      const source=data.load['28'].sources.find(r=>r.id===id);
      const state=await ctx.refresh();
      if(!current())return;
      const proof=await post('preview',{constraints:data.constraints});
      if(!current())return;
      if(!source||proof.token!==data.token || state?.mode!==ctx.mode || !state.workouts.some(r=>
          r.id===id&&r.exerciseId===source.exerciseId&&r.date===source.date))
        throw Error('记录或档案已变化，请刷新后重试。');
      const fresh={...ctx,state,workoutGuard:{journalVersion:state.journalVersion,workoutRevision:state.workoutRevision}};
      window.ByTimeTraining.selectDate(fresh,source.date);
      window.ByTimeTraining.open('edit-workout',fresh,id);
    }

    function render(data){
      constraints=data.constraints;
      root.innerHTML='<div data-wa-ready>'+savedMarkup(receipt)+changesMarkup(data)+
        '<section class="wa-load">'+loadMarkup(data,period)+'</section>'+
        (data.recovery.length?'<p class="fx-note">'+esc(data.recovery.join('。'))+'。</p>':'')+
        localOptions(data)+calendar(data)+'<p class="fx-note">只改选中事项。训练与日程沿用已有同步范围，锁定与时长留在本机。</p>'+
        button('重新读取','data-wa-reload')+'</div>';
      const form=root.querySelector('form');
      const {day,minutes,missing,sport}=form.elements;
      function fields(){
        minutes.value=constraints.minutes[day.value]??'';
        missing.value=constraints.unavailable[day.value]?.[0]??'';
        sport.checked=constraints.ballDates.includes(day.value);
      }
      fields();
      day.onchange=fields;
      const replan=()=>{
        if(!form.reportValidity())return;
        const next=structuredClone(constraints);
        if(minutes.value)next.minutes[day.value]=minutes.valueAsNumber;
        else delete next.minutes[day.value];
        if(missing.value)next.unavailable[day.value]=[missing.value];
        else delete next.unavailable[day.value];
        next.ballDates=next.ballDates.filter(d=>d!==day.value);
        if(sport.checked)next.ballDates.push(day.value);
        run(()=>refresh(next));
      };
      form.onsubmit=event=>{event.preventDefault();replan();};
      root.querySelector('[data-wa-replan]').onclick=replan;
      root.querySelector('[data-wa-reload]').onclick=()=>run(()=>refresh(constraints));
      const undo=root.querySelector('[data-wa-undo]');
      if(undo)undo.onclick=()=>run(()=>mutate('undo',{undoToken:receipt.undoToken,confirm:true}));
      const load=root.querySelector('.wa-load');
      load.onclick=e=>{
        const tab=e.target.closest('[data-wa-load-period]');
        if(tab){period=tab.dataset.waLoadPeriod;load.innerHTML=loadMarkup(data,period);}
      };
      for(const element of root.querySelectorAll('[data-wa-change]')){
        const change=data.changes.find(entry=>entry.date===element.dataset.waChange);
        let position=0;
        element.onclick=e=>{
          if(e.target.closest('[data-wa-next]')){
            position=(position+1)%change.choices.length;
            element.querySelector('[data-wa-choice]').innerHTML=currentChoice(change,change.choices[position]);
            element.querySelector('[data-wa-next]').focus({preventScroll:true});
          }
          if(e.target.closest('[data-wa-accept]')){
            const choice=change.choices[position].key;
            if(attempt?.choice!==choice || attempt.token!==data.token)
              attempt={choice,requestId:crypto.randomUUID(),token:data.token,constraints:data.constraints,confirm:true};
            run(()=>mutate('apply',attempt));
          }
        };
      }
      root.onclick=e=>{
        const source=e.target.closest('[data-wa-source]');
        if(source){run(()=>readSource(data,Number(source.dataset.waSource)));return;}
        const control=e.target.closest('[data-wa-lock]');
        if(!control)return;
        const date=control.dataset.waLock;
        const entry=[...data.days,...data.changes,...data.blocked].find(r=>r.date===date);
        run(()=>mutate('lock',{date,locked:!entry.locked,token:data.token,constraints:data.constraints,confirm:true}));
      };
    }

    async function refresh(limits) {
      const data=await post('preview',{constraints:limits});
      if(current())render(data);
    }
    async function mutate(action,data) {
      const saved=await post(action,data);
      if(!current())return;
      if(action!=='lock')receipt=saved;
      attempt=null;
      root.innerHTML=savedMarkup(receipt)+'<p class="fx-note">正在核对最新记录…</p>';
      await ctx.refresh();
      if(current())await refresh(constraints);
    }
    async function run(fn) {
      if(!current()||running)return;
      running=true;modal.error('');root.inert=true;
      root.querySelector('[data-wa-ready]')?.setAttribute('aria-busy','true');
      try{await fn();}
      catch(error){
        if(!current())return;
        if(!root.querySelector('[data-wa-ready]')){
          root.innerHTML=savedMarkup(receipt)+button('重新读取','data-wa-retry');
          root.querySelector('[data-wa-retry]').onclick=()=>run(()=>refresh(constraints));
          const undo=root.querySelector('[data-wa-undo]');
          if(undo)undo.onclick=()=>run(()=>mutate('undo',{undoToken:receipt.undoToken,confirm:true}));
        }
        modal.error(error.message);
        modal.dialog.querySelector('.fx-error').scrollIntoView({block:'nearest'});
      }finally{
        running=false;root.inert=false;root.querySelector('[data-wa-ready]')?.removeAttribute('aria-busy');
      }
    }
    await run(()=>refresh({}));
  }

  window.ByTimeWeekAgent=Object.freeze({open});
})();
