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
          <div><small>仅在本机提取，原话不保存。</small>${btn('parse','填入条件')}</div>
        </div>
      </details>
      <div class="da-fields">${active?'':field('clock','改到','time',values.clock||t.clock,'required')}
        ${field('minutes',active?'还剩（分钟）':'可练（分钟）','number',values.minutes??(shorten?Math.min(30,Math.max(1,t.minutes-(t.elapsed??0))):t.minutes),'required min="1" max="360" inputmode="numeric"')}
        <label>保留<select name="keep">${choices}</select></label>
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
  function picker(view,index,ui){
    const {context:c,options}=view;
    const option=options[index];
    const {before,after}=option;
    const moved=option.reminders.map(r=>r.enabled&&!r.muted?
      (r.task==='training'?'开练提醒 ':'晚餐提醒 ')+change(r.before,r.after):'').filter(Boolean);
    const names=[...new Set(option.kept.map(w=>w.name))];
    return `<section class="da-plan">
      <div class="da-change"><p>${view.constraints.remaining?'剩余时间':'今天开练'}</p>
      <h3><time>${view.constraints.remaining?option.start:change(before.clock,after.clock)}</time> <span>${view.constraints.remaining?option.window+' 分钟':change(before.minutes,after.minutes,' 分钟')}</span></h3>
      <p>${option.end} 前结束 · ${mealLabel(c,option)}</p></div>
      <div class="da-options" role="group" aria-label="今天的方案">${options.map((o,i)=>`<button type="button" data-da-pick="${i}" aria-pressed="${i===index}">
        <strong>${o.title}</strong><span>${o.keptSets} 组 · ${new Set(o.kept.map(w=>w.exerciseId)).size} 个动作</span>
      </button>`).join('')}</div>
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
    const date=ctx.state.today;
    const m=window.ByTimeFeatures.layer('调整今天','训练与晚餐','<div data-day-adjust role="status">正在读取本机日程…</div>');
    m.dialog.classList.add('da-dialog');
    const root=m.body.querySelector('[data-day-adjust]');
    const post=(action,data)=>ctx.api('day-agent/'+action,{method:'POST',body:JSON.stringify({date,...data})});
    let view,index=0,values={},ui={},waiting=false,attempt,receipt;
    const fresh=()=>root.isConnected&&ctx.isCurrent?.()!==false;
    const top=()=>{m.dialog.scrollTop=0;m.body.scrollTop=0};
    function form(info){
      values=info.constraints;
      const c=info.context,t=c.training;
      if(!t.total||!t.main||t.locked||t.held||c.syncPending||['skipped','done'].includes(t.status)){
        root.innerHTML='<p>'+esc(info.reason||'没有能调整的未完成组。')+'</p>'+btn('reload','重新读取');
        return;
      }
      root.innerHTML=editor(c,values,options.shorten);
      const f=root.querySelector('form'),fields=f.elements;
      fields.meeting.onchange=()=>root.querySelector('.da-meeting').hidden=!fields.meeting.checked;
      const note=f.querySelector('[data-da-text]'),notice=f.querySelector('[data-da-question]');
      const report=(message,focus)=>{
        notice.textContent=message;
        if(focus)requestAnimationFrame(()=>{if(fresh())focus.focus()});
      };
      const parse=f.querySelector('[data-da-parse]');
      note.oninput=()=>{parse.disabled=!note.value.trim()};
      note.oninput();
      parse.onclick=()=>run(async()=>{
        const text=note.value.trim();
        if(!text)return;
        const {fields:parts,unresolved}=await post('describe',{text});
        if(!fresh()||!note.isConnected||text!==note.value.trim())return;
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
          fields.meetingStart.value=parts.meeting.start||'';
          fields.meetingEnd.value=parts.meeting.end||'';
          assigned.push('会议');
        }
        if(assigned.length){
          note.value='';
          note.oninput();
          note.closest('details').open=false;
        }
        const hint=unresolved.length?'请核对'+unresolved.join('、')+'，这些条件未改动。':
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
          if(options.restUntil)next.restRemaining=Math.min(3600,Math.max(0,Math.ceil((options.restUntil-Date.now())/1000)));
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
          const answer=await post('preview',{constraints:next});
          if(!fresh())return;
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
      root.innerHTML=(receipt?confirmation(receipt):'')+picker(view,index,ui);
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
      view=answer;index=0;ui={};attempt=null;
      if(!view.options.length)root.innerHTML=(receipt?confirmation(receipt):'')+'<p>'+esc(view.reason)+'</p>'+btn('back','改条件');
      else choose();
      top();
    }
    async function read(){
      const answer=await post('preview',{constraints:{}});
      if(!fresh())return;
      receipt=null;attempt=null;form(answer);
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
      if('daDone' in a){m.finish();return}
      if('daReload' in a)return void run(read);
      if('daUndo' in a)return void run(async()=>{
        await post('undo',{confirm:true,undoToken:receipt.undoToken});
        await ctx.refresh();
        if(!fresh())return;
        receipt=null;
        root.innerHTML='<p data-da-restored>已撤销本次修改。</p>'+btn('done','回到今天',true);
        top();
      });
      if('daApply' in a)run(async()=>{
        attempt??={token:view.token,constraints:view.constraints,choice:view.options[index].id,
                   confirm:true,requestId:crypto.randomUUID(),recordSleep:!!ui.record,lockDinner:!!ui.lock};
        const result=await post('apply',attempt);
        await ctx.refresh();
        if(!fresh())return;
        receipt=result;
        if(result.preview)show(result.preview);
        else {root.innerHTML=confirmation(result);top()}
      });
    };
    await run(read);
  }
  window.ByTimeDayAgent=Object.freeze({open});
})();
