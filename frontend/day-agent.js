(() => {
  'use strict';
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const change=(a,b,unit='')=>a===b?esc(b)+unit:`<s>${esc(a)}</s> → <b>${esc(b)}${unit}</b>`;
  const btn=(key,text,primary=false)=>`<button type="button" class="fx-btn ${primary?'fx-primary':'fx-secondary'}" data-da-${key}>${text}</button>`;
  const field=(name,label,type,value,attrs='')=>`<label>${label}<input type="${type}" name="${name}" value="${esc(value)}" ${attrs}></label>`;
  const checkbox=(attr,label,on=false)=>`<label class="da-check"><input type="checkbox" ${attr} ${on?'checked':''}>${label}</label>`;
  const dose=w=>[w.weightUnknown?'重量待填':w.weight?w.weight+' 公斤':'',
    w.sets+' 组',w.measure==='seconds'?w.durationSeconds+' 秒':w.measure==='activity'?'':w.reps+' 次',
    w.perSide?'每侧':'',w.side==='left'?'左侧':w.side==='right'?'右侧':''].filter(Boolean).join(' · ');
  const blocks=rows=>rows.map(w=>`<li><span>${esc(w.name)}${w.phase==='warmup'?' · 热身':''}</span><b>${dose(w)}</b></li>`).join('');
  const mealLabel=(c,option)=>c.dinner.movable?'晚餐 '+change(option.before.dinner,option.after.dinner):'晚餐不变';
  const methods={rest:'休息',set:'练习',change:'换器械',prepare:'准备',setup:'调器械'};
  function rationale(c,option){
    const exercise=option.kept.find(w=>w.exerciseId===option.mainExercise)?.name;
    const last=c.previous, reference=last?.reference;
    const metrics=c.recovery;
    const proof=reference&&reference.reps&&reference.weight!=null
      ?`${esc(last.date)} · ${reference.weight} 公斤 · ${reference.sets} 组 × ${reference.reps} 次`:'近四周暂无同条件重量';
    const clauses=[
      `${esc(exercise)}，${proof}`,
      metrics.sleepCount?`近七晚记了 ${metrics.sleepCount} 晚，平均 ${metrics.average} 小时`:'近七晚未记睡眠',
      c.goal?'当前目标 · '+esc(c.goal):'',
      ...option.assumptions.map(esc)
    ].filter(Boolean);
    return `<details class="da-rationale"><summary>查看依据和分段用时</summary>
      <ul>${clauses.map(x=>'<li>'+x+'</li>').join('')}</ul>
      <ol class="da-parts">${option.segments.map(p=>`<li><span>${esc(p.name||'')} ${methods[p.type]}</span><b>${p.seconds} 秒</b></li>`).join('')}</ol></details>`;
  }
  function editor(c,values,shorten){
    const t=c.training, active=t.status==='active';
    const list=new Map(t.rows.filter(r=>r.phase!=='warmup'&&r.phase!=='mobility'&&!r.done&&!r.failed).map(w=>[w.exerciseId,w.name]));
    const first=values.keep??t.main?.exerciseId;
    const choices=[...list].map(([id,name])=>`<option value="${id}" ${id===first?'selected':''}>${esc(name)}</option>`).join('');
    return `<form class="da-edit">
      <div class="da-before"><span>${esc(t.main?.name||'今日计划')} · ${t.clock} 开练</span><span>${t.minutes} 分钟</span></div>
      <details class="da-note" data-da-note>
        <summary>用一句话填写</summary>
        <div>
          <textarea data-da-text aria-label="今天的变化" rows="2" maxlength="300" autocomplete="off"
            placeholder="${active?'还剩十二分钟，保留卧推':'昨晚睡了六小时，今晚七点半练四十分钟，保留卧推'}"></textarea>
          <div><small>仅在本机提取。重新填写会清空旧睡眠和会议。</small>${btn('parse','填入条件')}</div>
        </div>
      </details>
      <div class="da-fields">${active?'':field('clock','改到','time',values.clock||t.clock,'required')}
        ${field('minutes',active?'还剩（分钟）':'可练（分钟）','number',values.minutes??(shorten?Math.min(30,Math.max(1,t.minutes-(t.elapsed??0))):t.minutes),'required min="1" max="360" inputmode="numeric"')}
        <label>保留<select name="keep" required>${choices}</select></label>
        ${field('sleep','昨晚睡眠（小时）','number',values.sleep??'','min="0" max="24" step="0.01" placeholder="选填" inputmode="decimal"')}
        ${active?'':field('commute','单程（分钟）','number',values.commute??'','min="0" max="240" placeholder="选填" inputmode="numeric"')}
        ${c.dinner.movable?`<label>晚餐 · ${c.dinner.clock}<select name="dinner"><option value="flex">可调整</option><option value="lock" ${values.lockDinner?'selected':''}>固定时间</option></select></label>`:''}
      </div>
      <div class="da-tools">
        ${checkbox('name="meeting"','有会议',!!values.meeting)}
        ${c.equipmentChoices.length?`<details><summary>本次器械</summary><div class="da-gear">${c.equipmentChoices.map(x=>checkbox('name="equipment" value="'+esc(x)+'"',esc(x),!values.equipment||values.equipment.includes(x))).join('')}</div></details>`:''}
      </div>
      <div class="da-meeting" ${values.meeting?'':'hidden'}>
        ${field('meetingStart','会议开始（选填）','time',values.meeting?.start)}
        ${field('meetingEnd','会议结束','time',values.meeting?.end)}
      </div>
      <div data-da-question role="status"></div>
      <button type="submit" class="fx-btn fx-primary" data-da-preview>查看可行方案</button>
      <small>仅试排今天，确认后才会保存。</small>
    </form>`;
  }
  function changes(previous,current){
    const a=previous.training,b=current.training,items=[];
    const compare=(label,old,value,unit='')=>{
      if(old!==value)items.push(`<li><span>${label}</span><b>${esc(old)}${unit} → ${esc(value)}${unit}</b></li>`);
    };
    compare('开练',a.clock,b.clock);
    compare('时长',a.minutes,b.minutes,' 分钟');
    compare('已完成',a.done,b.done,' 组');
    compare('计划',a.total,b.total,' 组');
    const dinner=d=>d.movable?d.clock:d.status==='done'?'已吃':'不可移动';
    compare('晚餐',dinner(previous.dinner),dinner(current.dinner));
    const sleep=r=>r.sleep!=null?r.sleep+' 小时':r.hasSleep?'已记录':'未记录';
    compare('睡眠',sleep(previous.recovery),sleep(current.recovery));
    const prior=new Map(a.rows.map(w=>[w.id,w]));
    // Completing a set splits a former multi-set prescription into several
    // rows. Its retained row ID is no longer the whole original prescription.
    const changed=b.rows.filter(w=>{
      const old=prior.get(w.id);
      return old&&w.completedSets===old.completedSets&&old.failed===w.failed&&
        (old.name!==w.name||dose(old)!==dose(w)||old.rest!==w.rest);
    });
    for(const w of changed.slice(0,2)){
      const old=prior.get(w.id);
      if(old.name!==w.name)compare('动作',old.name,w.name);
      else if(dose(old)!==dose(w))compare(esc(w.name),dose(old),dose(w));
      else compare('组间休息',old.rest==null?'未填':old.rest+' 秒',w.rest==null?'未填':w.rest+' 秒');
    }
    if(!items.length&&JSON.stringify(previous.busy)!==JSON.stringify(current.busy))
      items.push('<li>已录入的忙碌时间有变化。</li>');
    if(!items.length)items.push('<li>记录或可用时段已变化，请按新方案核对。</li>');
    return items.join('');
  }
  function notice(previous,current,message){
    return `<aside class="da-recheck" data-da-recheck role="status">
      <strong>原方案已失效</strong><ul>${changes(previous,current)}</ul><p>${esc(message)}</p></aside>`;
  }
  function picker(view,index,ui){
    const {context:c,options}=view;
    const choices=`<div class="da-options" role="group" aria-label="今天的方案">${options.map((o,i)=>`<button type="button" data-da-pick="${i}" aria-pressed="${i===index}">
        <strong>${o.title}</strong><span>${o.keptSets} 组 · ${new Set(o.kept.map(w=>w.exerciseId)).size} 个动作</span>
        ${index<0?`<span>${o.start} – ${o.end}</span>`:''}
      </button>`).join('')}</div>`;
    if(index<0)return choices+btn('back','改条件');
    const option=options[index];
    const {before,after}=option;
    const moved=option.reminders.map(r=>r.enabled&&!r.muted?
      (r.task==='training'?'开练提醒 ':'晚餐提醒 ')+change(r.before,r.after):'').filter(Boolean);
    const names=[...new Set(option.kept.map(w=>w.name))];
    return `<section class="da-plan">
      <div class="da-change"><p>${view.constraints.remaining?'剩余时间':'今天开练'}</p>
      <h3><time>${view.constraints.remaining?option.start:change(before.clock,after.clock)}</time> <span>${view.constraints.remaining?option.window+' 分钟':change(before.minutes,after.minutes,' 分钟')}</span></h3>
      <p>${option.end} 前结束 · ${mealLabel(c,option)}</p></div>
      ${choices}
      <div class="da-track" aria-label="训练顺序">${names.map((n,i)=>`<span>${i+1}　${esc(n)}</span>`).join('')}</div>
      <details class="da-detail"><summary data-da-cuts>保留 ${option.keptSets} 组${option.removedSets?' · 移走 '+option.removedSets+' 组':''}</summary>
        <ul>${blocks(option.kept)}</ul>${option.removed.length?`<h4>从今天的计划中减去</h4><ul>${blocks(option.removed)}</ul>`:''}
      </details>
      <div class="da-sub">${moved.length?moved.join(' · ')+'<br>':''}${esc(c.tasks.filter(t=>option.unchanged.includes(t.key)&&t.key!=='recovery'&&t.key!=='dinner'&&!t.actual).map(t=>t.label).join('、'))}等时段不变</div>
      ${rationale(c,option)}
      <div class="da-checks">
        ${view.constraints.sleep!=null&&!c.recovery.hasSleep?checkbox('data-da-sleep','记下睡眠 '+view.constraints.sleep+' 小时',ui.record):''}
        ${view.constraints.sleep!=null&&c.recovery.hasSleep?'<small>已有睡眠，保留原记录。</small>':''}
        ${c.dinner.movable&&!view.constraints.lockDinner?checkbox('data-da-lock','晚餐固定在 '+before.dinner,ui.lock):''}
      </div>
      <div class="da-confirm">${btn('back','改条件')}${btn('apply',ui.lock&&after.dinner!==before.dinner?'按固定晚餐重排':'采用这一方案',true)}</div>
    </section>`;
  }
  function confirmation(result){
    const {before:b,after:a}=result;
    const sleep={saved:'睡眠已记下',existing:'相同睡眠已记录',conflict:'已有睡眠，请在身体记录核对'};
    return `<section class="da-receipt" role="status">
      <div class="da-change"><p>${result.applied?'今天的安排已更新':'已保留原训练'}</p>
      ${result.applied?`<h3><time>${change(b.clock,a.clock)}</time> <span>${change(b.minutes,a.minutes,' 分钟')}</span></h3>
        <p>晚餐 ${change(b.dinner,a.dinner)}</p>`:''}
      ${sleep[result.sleep]?'<p>'+sleep[result.sleep]+'</p>':''}</div>
      ${result.preview?'<p>原方案和固定晚餐冲突，新的方案需要再确认。</p>':''}
      ${result.undoToken?btn('undo','撤销本次修改'):''}
      ${result.applied?btn('done','回到今天',true):''}
      <small>撤销仅限十五分钟内未被修改的记录。本机保存时长，日记按原授权同步。</small>
    </section>`;
  }

  async function open(ctx,options={}){
    const {today:date,journalVersion}=ctx.state;
    const m=window.ByTimeFeatures.layer('调整今天','训练与晚餐','<div data-day-adjust role="status">正在读取本机日程…</div>');
    m.dialog.classList.add('da-dialog');
    const root=m.body.querySelector('[data-day-adjust]');
    const post=(action,data)=>ctx.api('day-agent/'+action,{method:'POST',body:JSON.stringify({date,...data})});
    let view,index=0,ui={},waiting=false,attempt,receipt,reset=false,recheck='',restUntil=options.restUntil;
    const fresh=()=>root.isConnected&&ctx.isCurrent?.()!==false;
    const top=()=>{m.dialog.scrollTop=0;m.body.scrollTop=0};
    function expire(){
      reset=true;attempt=receipt=view=null;recheck='';ui={};
      root.innerHTML='<p role="status" data-da-expired>日期、档案或同步授权已变，请回到今天重新打开。</p>'+btn('done','回到今天',true);
      top();
    }
    async function verify(current){
      if(!fresh()||reset)return false;
      const state=current??await ctx.api('state');
      if(!fresh())return false;
      if(!journalVersion||state?.mode!==ctx.mode||state?.today!==date||state?.journalVersion!==journalVersion){
        expire();
        return false;
      }
      return true;
    }
    function form(info){
      const values=info.constraints;
      const c=info.context,t=c.training;
      const prefix=recheck+(receipt?confirmation(receipt):'');
      if(!t.total||!t.main||t.locked||t.held||c.syncPending||['skipped','done'].includes(t.status)){
        root.innerHTML=prefix+'<p>'+esc(info.reason||'没有能调整的未完成组。')+'</p>'+btn('reload','重新读取');
        return;
      }
      root.innerHTML=prefix+editor(c,values,options.shorten);
      const f=root.querySelector('form'),fields=f.elements;
      fields.meeting.onchange=()=>{
        root.querySelector('.da-meeting').hidden=!fields.meeting.checked;
        if(!fields.meeting.checked)fields.meetingStart.value=fields.meetingEnd.value='';
      };
      const note=f.querySelector('[data-da-text]'),notice=f.querySelector('[data-da-question]');
      const report=(message,focus)=>{
        notice.textContent=message;
        if(focus)requestAnimationFrame(()=>{if(fresh())focus.focus()});
      };
      const parse=f.querySelector('[data-da-parse]');
      const defaults={clock:t.clock,minutes:options.shorten?Math.min(30,Math.max(1,t.minutes-(t.elapsed??0))):t.minutes,
        keep:t.main.exerciseId};
      const filled=new Set(Object.keys(values));
      const blankKeep=()=>{
        if(!fields.keep.querySelector('option[value=""]'))fields.keep.add(new Option('请重新选择',''),0);
        fields.keep.value='';
      };
      note.oninput=()=>{parse.disabled=!note.value.trim()};
      note.oninput();
      parse.onclick=()=>run(async()=>{
        const text=note.value.trim();
        if(!text||!await verify())return;
        const {fields:parts,unresolved}=await post('describe',{text});
        if(!fresh()||!note.isConnected||text!==note.value.trim())return;
        // Only a clear reply to the open meeting question supplements the
        // previous note. A replacement must not silently reuse its facts.
        const followup=fields.meeting.checked&&!fields.meetingEnd.value&&parts.meeting?.end&&
          !unresolved.length&&!text.includes('睡')&&Object.keys(parts).every(k=>k==='meeting'||k==='lockDinner');
        if(!followup){
          fields.sleep.value='';
          fields.meeting.checked=false;
          fields.meeting.onchange();
          if(fields.commute)fields.commute.value='';
          if(fields.dinner&&filled.has('lockDinner'))fields.dinner.value='flex';
          for(const [key,value] of Object.entries(defaults)){
            if(filled.has(key)&&fields.namedItem(key))fields.namedItem(key).value=String(value);
          }
          filled.clear();
        }
        for(const k of Object.keys(parts))filled.add(k);
        if(unresolved.includes('会议时间')){
          fields.meeting.checked=true;
          fields.meeting.onchange();
        }
        if(unresolved.includes('保留动作'))blankKeep();
        if(unresolved.includes('开始时间')&&fields.clock)fields.clock.value='';
        if(unresolved.includes('训练时长'))fields.minutes.value='';
        const assigned=[];
        for(const [k,label] of Object.entries({clock:'开始时间',minutes:'时长',keep:'主项',sleep:'睡眠',commute:'通勤'})){
          if(!(k in parts))continue;
          const element=fields.namedItem(k);
          if(!element||(k==='keep'&&![...element.options].some(o=>o.value===String(parts[k])))){
            unresolved.push(label);continue;
          }
          element.value=String(parts[k]);
          assigned.push(label);
        }
        if(parts.lockDinner&&fields.dinner){fields.dinner.value='lock';assigned.push('晚餐')}
        if(parts.meeting){
          fields.meeting.checked=true;
          fields.meeting.onchange();
          fields.meetingStart.value=parts.meeting.start||(followup?fields.meetingStart.value:'');
          fields.meetingEnd.value=parts.meeting.end||'';
          assigned.push('会议');
        }
        if(assigned.length){
          note.value='';
          note.oninput();
          note.closest('details').open=false;
        }
        const hint=unresolved.length?'请核对'+unresolved.join('、')+'，未确定的条件请手动填写。':
          assigned.length?'已填入'+assigned.join('、')+'，请核对。':'请直接填写下方条件。';
        const ask=fields.meeting.checked&&!fields.meetingEnd.value;
        report(ask?'会议几点结束？'+(unresolved.length?' '+hint:''):hint,ask?fields.meetingEnd:null);
      });
      fields.meetingEnd.oninput=()=>{notice.textContent=''};
      f.onsubmit=e=>{
        e.preventDefault();
        if(waiting||!f.reportValidity())return;
        if(note.value.trim()){
          note.closest('details').open=true;
          report('请先填入文字条件，或清空文字后按表单试排。',note);
          return;
        }
        const next={keep:+fields.keep.value,minutes:+fields.minutes.value};
        if(fields.clock)next.clock=fields.clock.value;
        else{
          next.remaining=true;
          if(restUntil)next.restRemaining=Math.min(3600,Math.max(0,Math.ceil((restUntil-Date.now())/1000)));
        }
        if(fields.dinner?.value==='lock')next.lockDinner=true;
        if(fields.sleep.value!=='')next.sleep=fields.sleep.valueAsNumber;
        if(fields.commute?.value)next.commute=fields.commute.valueAsNumber;
        if(fields.meeting.checked){
          next.meeting={};
          if(fields.meetingStart.value)next.meeting.start=fields.meetingStart.value;
          if(fields.meetingEnd.value)next.meeting.end=fields.meetingEnd.value;
        }
        if(f.querySelector('[name=equipment]')&&f.querySelector('[name=equipment]:not(:checked)'))
          next.equipment=new FormData(f).getAll('equipment');
        run(async()=>{
          if(!await verify())return;
          const answer=await post('preview',{constraints:next});
          if(!fresh())return;
          if(answer.context.date!==date)return expire();
          if(answer.context.training.done!==t.done||answer.context.training.status!==t.status&&
            [t.status,answer.context.training.status].some(status=>['active','done','skipped'].includes(status)))
            return rebase(c,answer);
          if(!answer.options.length){
            root.querySelector('[data-da-question]').textContent=answer.question?.text||answer.reason;
            if(answer.question)report(answer.question.text,fields.meetingEnd);
            return;
          }
          show(answer);
        });
      };
      top();
    }
    function choose(){
      root.innerHTML=recheck+(receipt?confirmation(receipt):'')+picker(view,index,ui);
      if(recheck&&index>=0)root.querySelector('[data-da-recheck] p').textContent='请核对新安排后再采用。';
      const remember=root.querySelector('[data-da-sleep]'),lock=root.querySelector('[data-da-lock]');
      if(remember)remember.onchange=()=>{ui.record=remember.checked;attempt=null};
      if(lock)lock.onchange=()=>{
        ui.lock=lock.checked;attempt=null;
        const choice=view.options[index];
        root.querySelector('[data-da-apply]').textContent=ui.lock&&choice.before.dinner!==choice.after.dinner?
          '按固定晚餐重排':'采用这一方案';
      };
    }
    function show(answer){
      view=answer;index=recheck?-1:0;ui={};attempt=null;
      if(!view.options.length)root.innerHTML=recheck+(receipt?confirmation(receipt):'')+'<p>'+esc(view.reason)+'</p>'+btn('back','改条件');
      else choose();
      top();
    }
    async function read(){
      if(!await verify())return;
      const answer=await post('preview',{constraints:{}});
      if(!fresh())return;
      if(answer.context.date!==date)return expire();
      receipt=null;attempt=null;recheck='';form(answer);
    }
    function rebase(previous,answer,reason){
      const now=answer.context,t=now.training;
      const inProgress=t.status==='active';
      const stageChanged=inProgress!==(previous.training.status==='active');
      const needsTime=stageChanged||inProgress&&previous.training.done!==t.done;
      const blocked=t.locked||t.held||now.syncPending||!t.main||['done','skipped'].includes(t.status);
      const edit=blocked||needsTime||!answer.options.length||!!reason;
      const message=blocked?'已完成组保持不变。':needsTime?
        (inProgress?'已开练，请填写还剩几分钟。':'请重新核对开练时间和时长。'):
        edit?reason||answer.question?.text||answer.reason:'已按最新记录试排，请重新选择。';
      recheck=notice(previous,now,message);
      if(!edit)return show(answer);
      let constraints={...answer.constraints};
      if(needsTime)constraints={minutes:'',keep:t.main?.exerciseId};
      if(now.recovery.hasSleep)delete constraints.sleep;
      form({...answer,constraints});
      top();
    }
    async function revisit(error){
      const previous=view.context;
      const limits={...attempt.body.constraints};
      if(attempt.body.lockDinner)limits.lockDinner=true;
      delete limits.restRemaining;
      attempt=null;receipt=null;restUntil=0;ui={};
      root.innerHTML='<p>正在按最新日程核对…</p>';
      if(!await verify(await ctx.refresh()))return;
      // Read the authoritative context before carrying over any optional
      // constraint. The main lift may be gone, or training may have begun.
      const latest=await post('preview',{constraints:{}});
      if(!await verify())return;
      if(latest.context.date!==date)return expire();
      const c=latest.context,t=c.training;
      const keep=t.rows.some(w=>w.exerciseId===limits.keep&&!w.failed&&!w.done&&w.completedSets<w.sets&&
        w.phase!=='warmup'&&w.phase!=='mobility');
      const gear=limits.equipment?.every(g=>c.equipmentChoices.includes(g))??true;
      if(c.recovery.hasSleep)delete limits.sleep;
      if(t.status!==previous.training.status||t.done!==previous.training.done||
        !keep||!gear||t.locked||t.held||c.syncPending||['done','skipped'].includes(t.status)){
        return rebase(previous,latest,!keep?'原主项已变化，请重新选择。':!gear?'器械已变化，请重新选择。':null);
      }
      const answer=await post('preview',{constraints:limits});
      if(!await verify())return;
      if(answer.context.date!==date)return expire();
      if(answer.token===view.token){
        root.innerHTML='<p>'+esc(error.message||'记录无法调整，请重新核对。')+'</p>'+btn('reload','重新读取');
        return;
      }
      rebase(previous,answer);
    }
    async function sendAttempt(){
      const sent=attempt;
      if(!sent||!await verify())return;
      const undo=sent.action==='undo';
      let result;
      try{
        result=await post(sent.action,sent.body);
        if(!fresh())return;
        if(result?.date!==date||undo&&!result.undone||!undo&&typeof result?.applied!=='boolean')
          throw Error('没有收到完整回执。');
      }catch(error){
        if(!fresh())return;
        if(error.status===409&&!undo)return revisit(error);
        if(error.status>=400&&error.status<500){
          attempt=null;
          if(!await verify())return;
          root.innerHTML='<p>'+esc(error.message)+'</p>'+btn('reload','重新读取');
        }else{
          root.innerHTML='<p role="status">尚未收到'+(undo?'撤销':'保存')+'回执，请核对原请求。</p>'+
            btn('retry','重试原请求',true);
        }
        top();
        return;
      }
      // Only an unknown write outcome calls for replaying the same body.
      // A failed Home refresh does not turn an acknowledged write into a new one.
      attempt=null;recheck='';
      try{if(!await verify(await ctx.refresh()))return}
      catch{if(!fresh())return;m.error('已收到回执，首页暂未刷新。')}
      if(undo){
        receipt=null;
        root.innerHTML='<p data-da-restored>已撤销本次修改。</p>'+btn('done','回到今天',true);
        top();return;
      }
      receipt=result;
      if(result.preview)show(result.preview);
      else {root.innerHTML=confirmation(result);top()}
    }
    async function run(work){
      if(waiting||!fresh())return;
      waiting=true;m.error('');root.setAttribute('aria-busy','true');root.inert=true;
      try{await work()}
      catch(error){
        if(!fresh())return;
        m.error(error?.message||'没有收到回执，请重新读取。');
        if(!root.querySelector('[data-da-reload]'))root.insertAdjacentHTML('beforeend',btn('reload','重新读取'));
      }finally{
        waiting=false;root.inert=false;root.removeAttribute('aria-busy');
      }
    }
    root.onclick=e=>{
      const target=e.target.closest('button');if(!target||waiting)return;
      const a=target.dataset;
      if('daPick' in a){index=+a.daPick;attempt=null;choose();root.querySelector('[aria-pressed=true]').focus({preventScroll:true});return}
      if('daBack' in a){form(view);return}
      if('daDone' in a){
        m.finish();
        if(reset&&ctx.isCurrent?.()!==false)ctx.refresh().catch(()=>ctx.toast?.('请重新载入今天。'));
        return;
      }
      if('daReload' in a)return void run(read);
      if('daRetry' in a)return void run(sendAttempt);
      if('daUndo' in a&&receipt?.undoToken){
        attempt={action:'undo',body:{confirm:true,undoToken:receipt.undoToken}};
        return void run(sendAttempt);
      }
      if('daApply' in a&&index>=0){
        attempt={action:'apply',body:{token:view.token,constraints:view.constraints,choice:view.options[index].id,
                 confirm:true,requestId:crypto.randomUUID(),recordSleep:!!ui.record,lockDinner:!!ui.lock}};
        return void run(sendAttempt);
      }
    };
    await run(read);
  }
  window.ByTimeDayAgent=Object.freeze({open});
})();
