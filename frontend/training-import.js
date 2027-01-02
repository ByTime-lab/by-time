(() => {
  'use strict';
  const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[char]);
  const format=value=>Number(value).toLocaleString('zh-CN',{maximumFractionDigits:2});
  const phaseLabels={warmup:'热身',work:'正式',top:'顶单',backoff:'回退',mobility:'活动度'};
  const measureLabels={reps:'按次数',seconds:'按时间',activity:'仅记动作'};
  const sample='肩袖外旋 2×12\n平板卧推\n20公斤 × 8（60秒）\n45公斤 × 5（90秒）\n顶单\n60–65公斤 × 1（主观强度 7–8）\n回退组\n50公斤 3×6\n组间休息 2–3 分钟';
  const option=(value,label,selected)=>'<option value="'+esc(value)+'"'+(String(value)===String(selected)?' selected':'')+'>'+esc(label)+'</option>';
  const choices=(values,selected)=>Object.entries(values).map(([key,label])=>option(key,label,selected)).join('');
  const field=(label,input)=>'<label class="fx-field"><span>'+label+'</span>'+input+'</label>';
  const numeric=(key,value,min,max,step='1')=>'<input type="number" inputmode="decimal" data-import-field="'+key+'" min="'+min+'" max="'+max+'" step="'+step+'" value="'+esc(value)+'"'+
    (['sets','reps','weight','completedSets'].includes(key)?' required':'')+'>';
  const normalizeName=s=>(s||'').normalize('NFKC').replace(/\s+/g,'').toLowerCase();
  const phaseLabel=row=>row.setRole&&row.phase==='work'?'正式 · '+phaseLabels[row.setRole]:phaseLabels[row.phase||'work'];
  const spanLabel=span=>span.map(format).join('–');
  const displayName=row=>row.technique?.variant==='pause'?({4:'停顿卧推',1:'停顿深蹲'}[row.exerciseId]||row.name):
    row.technique?.variant==='hammer'?'悍马机大剪刀下拉':row.name;
  const cue=row=>row.technique?.pause?(row.exerciseId===4?'胸口停':'底部停')+spanLabel(row.technique.pause)+' 秒':
    row.technique?.brace?'每次落地后重新建立腹压':'';
  const targetLabel=({targets={},technique={},exerciseId})=>{
    const {weight,reps,durationSeconds,effort,rest}=targets;
    return [weight&&spanLabel(weight)+' 公斤',reps&&spanLabel(reps)+' 次',durationSeconds&&spanLabel(durationSeconds)+' 秒',
      effort&&(technique.ceiling?'强度不超过 ':'强度 ')+spanLabel(effort)+' 级',rest&&'休息 '+restLabel(rest),cue({technique,exerciseId})].filter(Boolean).join(' · ');
  };
  const restLabel=span=>span.every(s=>s>=60&&s%60===0)?spanLabel(span.map(s=>s/60))+' 分钟':spanLabel(span)+' 秒';
  const adjustedValues=row=>Object.entries(row.targets||{}).filter(([key,span])=>
    key!=='effort'&&row[key]!=null&&row[key]!==span[0]).map(([key])=>format(row[key])+
    ({weight:' 公斤',reps:' 次',durationSeconds:' 秒',rest:' 秒休息'}[key]||'')).join('、');
  const needsActual=row=>['weight','reps','durationSeconds'].some(k=>row.targets?.[k]&&row[k]==null);

  function rowDescription(row,kind){
    const plan=kind==='plan', parts=[];
    const quantity=k=>plan&&row.targets?.[k]?spanLabel(row.targets[k]):row[k]==null?'待填':format(row[k]);
    const amount=row.measure==='seconds'?quantity('durationSeconds')+' 秒':quantity('reps')+' 次';
    if(row.weightUnknown)parts.push('负重待填');
    else if(row.weight>0||row.targets?.weight)parts.push(quantity('weight')+' 公斤');
    if(row.measure!=='activity')parts.push(format(row.sets)+' 组 × '+amount+(row.perSide?'／侧':''));
    if(row.measure==='activity'&&!row.distanceMeters)parts.push('仅记动作');
    if(row.distanceMeters>0)parts.push((row.measure==='activity'&&row.sets>1?format(row.sets)+' 组 × ':'')+format(row.distanceMeters)+' 米');
    if(row.measure!=='seconds'&&row.durationSeconds)parts.push(format(row.durationSeconds)+' 秒');
    if(cue(row))parts.push(cue(row));
    if(plan&&row.targets?.effort)parts.push((row.technique?.ceiling?'强度不超过 ':'强度 ')+spanLabel(row.targets.effort)+' 级');
    else if(row.effort!=null)parts.push('强度 '+format(row.effort)+' 级');
    if(plan&&row.targets?.rest)parts.push('休息 '+restLabel(row.targets.rest));
    else if(row.rest!=null)parts.push('休息 '+restLabel([row.rest]));
    const adjusted=plan&&adjustedValues(row);
    if(adjusted)parts.push('已预填 '+adjusted);
    if(!plan){
      if(row.failed)parts.push('尝试未完成');
      else if(row.completedSets<row.sets)parts.push('已完成 '+format(row.completedSets)+' 组');
    }
    return parts.join(' · ');
  }

  function open(ctx,entryDate,entryKind){
    window.ByTimeTraining?.close();
    const initialKind=entryKind||(ctx.viewMode==='goal'?'plan':'actual');
    const initialDate=entryDate||ctx.state.today;
    const dialog=window.ByTimeFeatures.layer('导入训练文字','训练日历',
      '<div class="work-import"><div class="fx-fieldgrid work-import-meta">'+
      field('导入到','<select data-import-kind>'+option('actual','实际训练记录',initialKind)+option('plan','训练计划',initialKind)+'</select>')+
      field('训练日期','<input type="date" data-import-date-field value="'+esc(initialDate)+'" required>')+
      '</div><div data-import-entry>'+field('训练文字','<textarea rows="7" data-import-text maxlength="12000" spellcheck="false" placeholder="粘贴训练计划或实做记录，动作和组次可以分行写"></textarea>')+
      '<div data-import-shortcuts></div><div class="work-import-actions"><button type="button" class="fx-btn fx-secondary" data-import-example>填入示例</button>'+
      '<button type="button" class="fx-btn fx-primary" data-import-preview>解析并预览</button></div></div>'+
      '<section class="work-import-review" hidden data-import-review aria-label="待确认训练">'+
      '<div class="work-import-overview"><div><strong data-import-title></strong><p class="work-import-count" data-import-summary role="status"></p></div>'+
      '<button type="button" class="fx-btn fx-secondary" data-import-edit>修改原文</button></div>'+
      '<p class="fx-note" data-import-hint></p><div data-import-warnings></div><div data-import-rows></div>'+
      '<div class="fx-form-foot"><span data-import-status role="status"></span><button type="button" class="fx-btn fx-primary" data-import-apply>确认导入</button></div></section></div>');
    dialog.dialog.classList.add('work-import-dialog');
    const by=selector=>dialog.body.querySelector(selector);
    const entry=by('[data-import-text]'), kind=by('[data-import-kind]'), date=by('[data-import-date-field]');
    const preview=by('[data-import-preview]'), confirm=by('[data-import-apply]'), review=by('[data-import-review]');
    const list=by('[data-import-rows]'), summary=by('[data-import-summary]'), status=by('[data-import-status]');
    const exercises=ctx.state.exercises;
    const nameById=new Map(exercises.map(exercise=>[exercise.id,exercise.name]));
    const nameOf=row=>nameById.get(row.exerciseId)||row.newExercise?.name||row.name||'待匹配动作';
    const identity=row=>row.exerciseId||normalizeName(row.newExercise?.name||row.name)||row.line;
    const related=row=>row.unmatched?rows.filter(other=>other.unmatched===row.unmatched):[row];
    const metadata=(key,label,value)=>{
      const items=[...new Set([value,...exercises.map(x=>x[key])])];
      return field(label,'<select data-import-new="'+key+'">'+items.map(x=>option(x,x,value)).join('')+'</select>');
    };
    let automaticTimer;
    let rows=[], result, revision=0, saving=false, lastPayload='', requestId, manualKind=false, manualDate=false;

    function invalidate(){
      clearTimeout(automaticTimer);
      revision++;
      preview.textContent="解析并预览";
      review.hidden=true;
      by('[data-import-entry]').hidden=false;
      list.replaceChildren();
      dialog.error('');
    }
    function updateSummary(){
      const chosen=rows.filter(row=>row.selected);
      const pending=chosen.filter(row=>!row.exerciseId&&!row.newExercise);
      const missing=chosen.filter(needsActual);
      const added=new Set(chosen.filter(r=>r.newExercise).map(identity));
      const count=phase=>chosen.filter(r=>!phase||r.phase===phase).reduce((n,r)=>n+(r.sets||0),0);
      const moves=chosen.filter((r,i)=>!i||identity(chosen[i-1])!==identity(r)).length;
      const phases=['warmup','work','mobility'].filter(k=>count(k)).map(k=>phaseLabels[k]+' '+count(k)+' 组');
      summary.textContent=[moves+' 个动作',count()+' 组',...phases].join(' · ');
      status.classList.remove('is-error');
      status.textContent=pending.length?pending.length+' 项待匹配':missing.length?missing.length+' 项待填实做值':
        added.size?'同时新增 '+added.size+' 个动作':chosen.length?'点击组次可修改':'请选中要导入的组次';
      confirm.textContent=kind.value==='plan'?'确认导入计划':'确认导入实做';
      confirm.disabled=saving||!chosen.length||pending.length>0||missing.length>0;
    }

    function drawMatch(row,index){
      if(row.invalid)return '<p class="work-import-warning">'+esc(row.warning)+' 请修改原文或跳过。</p>';
      if(row.exerciseId||!row.name||!row.unmatched||rows.findIndex(other=>other.unmatched===row.unmatched)!==index)return '';
      return '<div class="work-import-match" data-import-match><div class="work-import-question"><span>未收录，添加为新动作？</span>'+
        '<button type="button" class="fx-btn fx-secondary" data-import-add aria-expanded="false">添加新动作</button></div>'+
        '<div class="fx-fieldgrid" data-import-new-fields hidden>'+
        field('新动作名称','<input type="text" maxlength="60" required data-import-new="name" value="'+esc(row.name)+'">')+
        metadata('kind','类型','力量')+metadata('bodyPart','部位','未指定')+metadata('equipment','器材','未指定')+'</div>'+
        '<small>确认导入后才会保存到当前档案。'+(related(row).length>1?'同名组次一起匹配。':'')+'</small></div>';
    }

    function drawRow(row,index){
      const movement=exercises.map(exercise=>option(exercise.id,exercise.name,row.exerciseId)).join('');
      const actual=kind.value==='actual';
      const flags=actual?'<label class="work-import-check"><input type="checkbox" data-import-field="failed"'+(row.failed?' checked':'')+'>尝试未完成</label>':'';
      const expanded=!row.invalid&&(!row.exerciseId&&(!row.unmatched||rows.findIndex(r=>r.unmatched===row.unmatched)===index)||needsActual(row));
      const target=targetLabel(row);
      return '<article class="work-import-row" data-import-row="'+index+'">'+
        '<label class="work-import-include"><input type="checkbox" data-import-include'+(row.selected?' checked':'')+' aria-label="纳入第 '+(index+1)+' 项"></label>'+
        '<select data-import-field="phase" aria-label="第 '+(index+1)+' 项阶段">'+choices(phaseLabels,row.setRole||row.phase)+'</select>'+
        '<details'+(expanded?' open':'')+'><summary><b data-import-name></b><span data-import-description></span></summary>'+
        '<div class="work-import-fields">'+drawMatch(row,index)+
        (row.text?'<p class="fx-note work-import-source">第 '+format(row.line)+' 行 · '+esc(row.text)+'</p>':'')+
        (target?'<p class="work-import-target">原定 '+esc(target)+(actual&&needsActual(row)?'，请填写实做值':'')+'</p>':'')+
        '<div class="fx-fieldgrid">'+field('匹配已有动作','<select data-import-field="exerciseId">'+option('','请选择动作',row.exerciseId)+movement+'</select>')+
        field('记录单位','<select data-import-field="measure">'+choices(measureLabels,row.measure)+'</select>')+
        field('组数',numeric('sets',row.sets,1,100))+field(actual?'实做次数／组':'每组次数',numeric('reps',row.reps,1,500))+
        field(actual?'实做重量（公斤）':'预填重量（公斤）',numeric('weight',row.weightUnknown?'':row.weight,0,1200,'any'))+
        field('每组用时（秒）',numeric('durationSeconds',row.durationSeconds,0.01,86400,'any'))+
        field('组间休息（秒）',numeric('rest',row.rest,0,3600))+
        field('距离（米）',numeric('distanceMeters',row.distanceMeters,0.01,200000,'any'))+
        (actual?field('已完成组数',numeric('completedSets',row.completedSets,0,row.sets))+field('主观强度（级）',numeric('effort',row.effort,1,10,'any')):'')+'</div>'+
        '<div class="work-import-flags"><label class="work-import-check"><input type="checkbox" data-import-field="perSide"'+(row.perSide?' checked':'')+'>每侧计量</label>'+flags+'</div>'+
        field('备注','<textarea rows="2" maxlength="500" data-import-field="notes">'+esc(row.notes)+'</textarea>')+
        '</div></details></article>';
    }

    function updateRow(node,row){
      node.querySelector('[data-import-name]').textContent=displayName({...row,name:nameOf(row)});
      const problem=row.invalid?row.warning:!row.exerciseId&&!row.newExercise?'待匹配':row.newExercise?'待新增':'';
      node.querySelector('[data-import-description]').textContent=[problem,!row.invalid&&rowDescription(row,kind.value)].filter(Boolean).join(' · ');
      const reps=node.querySelector('[data-import-field="reps"]');
      const weight=node.querySelector('[data-import-field="weight"]');
      weight.required=!row.weightUnknown;
      weight.placeholder=row.weightUnknown?'负重待填':'';
      reps.closest('label').hidden=row.measure!=='reps';
      reps.disabled=row.measure!=='reps';
      node.querySelector('[data-import-field="durationSeconds"]').required=row.measure==='seconds';
      const completed=node.querySelector('[data-import-field="completedSets"]');
      if(completed){
        completed.max=row.sets;
        if(completed.value!==String(row.completedSets??''))completed.value=row.completedSets??'';
        completed.disabled=row.failed;
      }
      const phase=node.querySelector('[data-import-field="phase"]');
      phase.dataset.phase=row.phase;
      phase.title=phaseLabel(row)+(row.phaseSource==='inferred'?'（自动推断）':'');
      const match=node.querySelector('[data-import-match]');
      if(match){
        match.hidden=!!row.exerciseId;
        match.querySelector('.work-import-question span').textContent=row.newExercise?'待加入动作库':'未收录，添加为新动作？';
        const button=match.querySelector('[data-import-add]');
        match.querySelector('[data-import-new-fields]').hidden=!row.newExercise;
        button.textContent=row.newExercise?'取消新增':'添加新动作';
        button.setAttribute('aria-expanded',String(!!row.newExercise));
      }
      node.querySelector('[data-import-field="exerciseId"]').value=row.exerciseId||'';
      node.classList.toggle('is-skipped',!row.selected);
      node.classList.toggle('is-unmatched',!!problem);
      node.querySelector('[data-import-include]').disabled=!!row.invalid;
    }

    function refresh(){
      const nodes=list.querySelectorAll('[data-import-row]');
      nodes.forEach((node,i)=>{
        updateRow(node,rows[i]);
        const prev=rows[i-1], next=rows[i+1];
        node.classList.toggle('has-prev',!!prev&&identity(prev)===identity(rows[i]));
        node.classList.toggle('has-next',!!next&&identity(next)===identity(rows[i]));
      });
      updateSummary();
    }

    function draw(automatic=false){
      const warningBox=by('[data-import-warnings]');
      const warnings=result.warnings.filter(w=>!rows.some(r=>r.line===w.line&&r.warning===w.message&&!r.invalid));
      warningBox.innerHTML=warnings.length?'<details class="work-import-unread" open><summary>'+warnings.length+' 行需要核对</summary><ul>'+
        warnings.map(row=>'<li><b>第 '+format(row.line)+' 行</b> '+esc(row.text)+'<br>'+esc(row.message)+'</li>').join('')+
        '</ul></details>':'';
      updateHint();
      by('[data-import-title]').textContent=result.title||(kind.value==='plan'?'训练计划':'实际训练');
      list.innerHTML=rows.map(drawRow).join('');
      by('[data-import-entry]').hidden=!automatic;
      if(automatic)preview.textContent="核对拆解结果";
      review.hidden=false;
      refresh();
      if(!automatic)dialog.dialog.scrollTop=0;
    }

    function updateHint(){
      const hint=[];
      if(result.shortcutLines?.length){
        const {unit,notation}=result.shortcut;
        hint.push('第 '+result.shortcutLines.join('、')+' 行按'+(unit==='lb'?'磅换算为公斤':'公斤记录')+'，'+(notation==='reps'?'次数在前。':'组数在前。'));
      }
      if(kind.value==='plan'&&rows.some(r=>r.targets&&Object.values(r.targets).some(t=>t.length>1)))hint.push('区间按下限预填，训练时可调整。');
      if(kind.value==='actual'&&rows.some(needsActual))hint.push('请补齐实际重量、次数或秒数。');
      if(result.date&&result.date!==date.value)hint.push('文字日期为 '+result.date+'，将使用上方日期。');
      by('[data-import-hint]').textContent=hint.join(' ');
    }

    entry.oninput=event=>{
      if(!manualKind)kind.value=initialKind;
      if(!manualDate)date.value=initialDate;
      invalidate();
      if(!event?.isComposing&&entry.value.trim().length>=3){
        automaticTimer=setTimeout(()=>{if(dialog.dialog.isConnected&&!saving)runPreview(true)},480);
      }
    };
    const shortcuts=by('[data-import-shortcuts]');
    const shorthand=window.ByTimeShortcuts?.training(shortcuts,ctx,()=>entry.oninput(),entry);
    dialog.dialog.addEventListener('close',()=>clearTimeout(automaticTimer),{once:true});
    date.oninput=()=>{
      manualDate=true;
      if(!review.hidden)updateHint();
    };
    kind.onchange=()=>{
      manualKind=true;
      const reviewing=!review.hidden;
      invalidate();
      if(reviewing)preview.click();
    };
    by('[data-import-example]').onclick=()=>{entry.value=sample;entry.oninput();entry.focus()};
    by('[data-import-edit]').onclick=()=>{invalidate();entry.focus()};
    preview.onclick=()=>{
      if(review.hidden)return runPreview(false);
      // The auto preview is already editable. Focusing it must not discard corrections.
      by('[data-import-entry]').hidden=true;
      dialog.dialog.scrollTop=0;
      by('[data-import-edit]').focus({preventScroll:true});
    };
    async function runPreview(automatic){
      clearTimeout(automaticTimer);
      const text=entry.value.trim();
      dialog.error('');
      if(!text){dialog.error('请先粘贴训练文字。');entry.focus();return}
      const submitted=++revision;
      preview.disabled=!automatic;
      const shortcut=shorthand?.();
      const parse=mode=>ctx.api('workout-import/preview',{method:'POST',body:JSON.stringify({kind:mode,text,shortcut})});
      const stale=()=>!dialog.dialog.isConnected||submitted!==revision;
      try{
        let parsed=await parse(kind.value);
        if(stale())return;
        // A range is a prescription. Only auto-switch toward a plan, never into completed data.
        if(!manualKind&&parsed.suggestedKind==='plan'&&kind.value!=='plan'){
          parsed=await parse('plan');
          if(stale())return;
          kind.value='plan';
        }
        result={...parsed,shortcut};
        if(result.date&&!manualDate)date.value=result.date;
        rows=result.rows.map(row=>({...row,selected:!row.invalid,
          unmatched:!row.exerciseId&&!row.invalid&&row.name?normalizeName(row.name):null}));
        draw(automatic);
      }catch(error){
        if(!stale()&&!automatic)dialog.error(error.message);
      }finally{if(submitted===revision||review.hidden)preview.disabled=false}
    };

    list.onclick=event=>{
      const button=event.target.closest('[data-import-add]');
      if(!button||saving)return;
      const node=button.closest('[data-import-row]'), row=rows[Number(node.dataset.importRow)];
      const draft=row.newExercise?null:{confirm:true};
      if(draft)node.querySelectorAll('[data-import-new]').forEach(control=>{draft[control.dataset.importNew]=control.value});
      for(const other of related(row)){
        if(draft)other.newExercise=draft;
        else delete other.newExercise;
        other.exerciseId=null;
      }
      refresh();
      if(draft)node.querySelector('[data-import-new=name]').focus();
    };

    function edit(event){
      const target=event.target, node=target.closest('[data-import-row]');
      if(!node||saving)return;
      const row=rows[Number(node.dataset.importRow)];
      if(target.hasAttribute('data-import-include'))row.selected=target.checked;
      if(target.dataset.importNew&&row.newExercise){
        row.newExercise[target.dataset.importNew]=target.value;
        refresh();
        return;
      }
      const key=target.dataset.importField;
      if(key==='exerciseId'){
        for(const other of related(row)){
          other.exerciseId=target.value?Number(target.value):null;
          delete other.technique;
          delete other.newExercise;
        }
        refresh();
        return;
      }
      if(key==='phase'){
        row.phaseSource='manual';
        if(['top','backoff'].includes(target.value)){
          row.setRole=target.value;
          row.phase='work';
        }else{
          delete row.setRole;
          row.phase=target.value;
        }
      }else if(key){
        const prior=row[key];
        row[key]=target.type==='checkbox'?target.checked:target.type==='number'?target.value===''?null:Number(target.value):target.value;
        if(key==='weight'&&row.weightUnknown){
          if(row.weight===null)row.weight=0;
          else delete row.weightUnknown;
        }
        if(key==='sets')row.completedSets=prior===row.completedSets&&!row.failed?row.sets:Math.min(row.completedSets,row.sets);
        if(key==='failed')row.completedSets=row.failed?0:row.sets;
        if(key==='measure'){
          if(row.measure!=='reps'){row.reps=1;if(row.targets)delete row.targets.reps}
          if(row.measure!=='seconds'&&row.targets)delete row.targets.durationSeconds;
        }
      }
      updateRow(node,row);
      updateSummary();
      if(needsActual(row)||row.targets)updateHint();
    }
    list.oninput=event=>{if(event.target.matches('input[type="number"],input[type="text"],textarea'))edit(event)};
    list.onchange=edit;

    confirm.onclick=async()=>{
      if(saving||review.hidden)return;
      dialog.error('');
      if(!date.checkValidity()){date.reportValidity();return}
      const invalid=[...list.querySelectorAll('input[type="number"],input[data-import-new]')].find(input=>{
        const row=rows[Number(input.closest('[data-import-row]').dataset.importRow)];
        return row.selected&&(!input.dataset.importNew||row.newExercise)&&!input.disabled&&!input.validity.valid;
      });
      if(invalid){invalid.closest('details').open=true;invalid.focus();invalid.reportValidity();return}
      const chosen=rows.filter(row=>row.selected).map(({selected,unmatched,name,text,line,warning,phaseSource,...row})=>row);
      if(!chosen.length||chosen.some(row=>!row.exerciseId&&!row.newExercise||row.invalid||needsActual(row)))return;
      const day=date.value, importKind=kind.value;
      // Keep simple existing imports compact. A mixed prescription uses the per-set editor.
      const individualSets=chosen.some((row,i)=>row.targets||row.setRole||
        importKind==='plan'&&i>0&&identity(chosen[i-1])===identity(row));
      const payload={date:day,kind:importKind,confirm:true,individualSets,rows:chosen};
      if(importKind==='plan'&&result.title)payload.title=result.title.slice(0,80);
      const hints=rows.flatMap((row,i)=>row.selected?[result.shortcutHints?.[i]??null]:[]);
      if(importKind==='actual'&&entry.value.trim()!==sample&&hints.some(Boolean))payload.shortcutHints=hints;
      const signature=JSON.stringify(payload);
      if(signature!==lastPayload){requestId=crypto.randomUUID?.();lastPayload=signature}
      saving=true;
      list.inert=shortcuts.inert=true;
      entry.disabled=kind.disabled=date.disabled=preview.disabled=true;
      by('[data-import-edit]').disabled=by('[data-import-example]').disabled=true;
      updateSummary();
      let committed=false, failure='';
      try{
        const saved=await ctx.api('workout-import/apply',{method:'POST',body:JSON.stringify({...payload,requestId,...ctx.workoutGuard})});
        committed=true;
        if(dialog.dialog.isConnected){
          dialog.finish();
          window.ByTimeTraining?.selectDate(ctx,day);
          ctx.navigate('training');
        }
        await ctx.refresh();
        ctx.toast?.(saved.alreadyImported?'这些训练已经导入。':'已导入 '+chosen.reduce((sum,row)=>sum+row.sets,0)+' 组'+(importKind==='plan'?'训练计划':'实际记录')+'。');
      }catch(error){
        if(dialog.dialog.isConnected)failure=error.message;
        else ctx.toast?.(committed?'训练已保存，刷新页面即可查看。':'暂未确认导入结果，请查阅训练日历。');
      }finally{
        saving=false;
        list.inert=shortcuts.inert=false;
        entry.disabled=kind.disabled=date.disabled=preview.disabled=false;
        by('[data-import-edit]').disabled=by('[data-import-example]').disabled=false;
        updateSummary();
        if(failure){status.textContent=failure;status.classList.add('is-error')}
      }
    };
  }

  window.ByTimeTrainingImport=Object.freeze({open,phaseLabel,targetLabel,rowDescription,adjustedValues,displayName,cue});
})();
