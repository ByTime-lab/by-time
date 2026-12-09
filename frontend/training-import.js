(() => {
  'use strict';
  const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[char]);
  const format=value=>Number(value).toLocaleString('zh-CN',{maximumFractionDigits:2});
  const phaseLabels={work:'正式训练',warmup:'热身',mobility:'活动度'};
  const measureLabels={reps:'按次数',seconds:'按时间',activity:'仅记动作'};
  const sample='踝关节靠墙活动\n深蹲热身组\n25公斤 × 8（休息60秒）\n正式组\n75公斤 3×5（休息120秒）\n坐姿腿弯举 30公斤 2×10';

  const option=(value,label,selected)=>'<option value="'+esc(value)+'"'+(String(value)===String(selected)?' selected':'')+'>'+esc(label)+'</option>';
  const field=(label,input)=>'<label class="fx-field"><span>'+label+'</span>'+input+'</label>';
  const numeric=(key,value,min,max,step='1')=>'<input type="number" inputmode="decimal" data-import-field="'+key+'" min="'+min+'" max="'+max+'" step="'+step+'" value="'+esc(value)+'"'+
    (['sets','reps','weight','completedSets'].includes(key)?' required':'')+'>';

  function rowDescription(row,kind){
    const parts=[phaseLabels[row.phase]];
    const amount=row.measure==='seconds'?format(row.durationSeconds)+' 秒':row.measure==='reps'?format(row.reps)+' 次':'';
    if(row.measure!=='activity')parts.push(format(row.sets)+' 组 × '+amount+(row.perSide?'／侧':''));
    if(row.weight>0)parts.push(format(row.weight)+' 公斤');
    if(row.distanceMeters>0)parts.push(format(row.distanceMeters)+' 米');
    if(row.rest!=null)parts.push('休息 '+format(row.rest)+' 秒');
    if(kind==='actual'){
      if(row.failed)parts.push('尝试未完成');
      else if(row.completedSets<row.sets)parts.push('已完成 '+format(row.completedSets)+' 组');
    }
    return parts.filter(Boolean).join(' · ');
  }

  function open(ctx,entryDate,entryKind){
    window.ByTimeTraining?.close();
    const initialKind=entryKind||(ctx.viewMode==='goal'?'plan':'actual');
    const dialog=window.ByTimeFeatures.layer('导入训练文字','训练日历',
      '<div class="work-import"><div class="fx-fieldgrid">'+
      field('导入到','<select data-import-kind>'+option('actual','实际训练记录',initialKind)+option('plan','训练计划',initialKind)+'</select>')+
      field('记录日期','<input type="text" data-import-date-field value="'+esc(entryDate||ctx.state.today)+'" placeholder="例如 2026-12-09" maxlength="10" required>')+
      '</div>'+field('训练文字','<textarea rows="6" data-import-text maxlength="12000" spellcheck="false" placeholder="粘贴动作、重量、组数次数和休息时间"></textarea>')+
      '<div class="work-import-actions"><button type="button" class="fx-btn fx-secondary" data-import-example>填入示例</button>'+
      '<button type="button" class="fx-btn fx-primary" data-import-preview>解析并预览</button></div>'+
      '<section class="work-import-review" hidden data-import-review aria-label="待确认训练记录">'+
      '<p class="work-import-count" data-import-summary role="status"></p><div data-import-warnings></div><div data-import-rows></div>'+
      '<div class="fx-form-foot"><button type="button" class="fx-btn fx-primary" data-import-apply>确认导入</button></div></section></div>');
    dialog.dialog.classList.add('work-import-dialog');
    const by=selector=>dialog.body.querySelector(selector);
    const entry=by('[data-import-text]'), kind=by('[data-import-kind]'), date=by('[data-import-date-field]');
    const preview=by('[data-import-preview]'), confirm=by('[data-import-apply]'), review=by('[data-import-review]');
    const list=by('[data-import-rows]'), summary=by('[data-import-summary]');
    const exercises=ctx.state.exercises;
    const nameById=new Map(exercises.map(exercise=>[exercise.id,exercise.name]));
    let rows=[], warnings=[], revision=0, saving=false, lastPayload='', requestId;

    function invalidate(){
      revision++;
      review.hidden=true;
      dialog.error('');
    }

    function updateSummary(){
      const chosen=rows.filter(row=>row.selected);
      const pending=chosen.filter(row=>!row.exerciseId).length;
      summary.textContent='选择了 '+chosen.length+' 项'+(pending?'，其中 '+pending+' 项待匹配':'。');
      confirm.disabled=saving||!chosen.length||pending>0;
    }

    function drawRow(row,index){
      const movement=exercises.map(exercise=>option(exercise.id,exercise.name,row.exerciseId)).join('');
      const status=kind.value==='actual'?'<label class="work-import-check"><input type="checkbox" data-import-field="failed"'+(row.failed?' checked':'')+'>尝试未完成</label>':'';
      const active=row.selected?' checked':'';
      return '<article class="work-import-row" data-import-row="'+index+'"><label class="work-import-check work-import-include">'+
        '<input type="checkbox" data-import-include'+active+'>纳入导入</label><details'+(!row.exerciseId?' open':'')+'>'+
        '<summary><b data-import-name>'+esc(nameById.get(row.exerciseId)||row.name||'待匹配动作')+'</b><span data-import-description>'+esc(rowDescription(row,kind.value))+'</span></summary>'+
        '<div class="work-import-fields">'+
        (row.text?'<p class="fx-note work-import-source">第 '+format(row.line)+' 行 · '+esc(row.text)+'</p>':'')+
        (row.warning?'<p class="work-import-warning">'+esc(row.warning)+'</p>':'')+
        '<div class="fx-fieldgrid">'+field('对应动作','<select data-import-field="exerciseId">'+option('','请选择动作',row.exerciseId)+movement+'</select>')+
        field('阶段','<select data-import-field="phase">'+Object.entries(phaseLabels).map(([key,label])=>option(key,label,row.phase)).join('')+'</select>')+
        field('记录单位','<select data-import-field="measure">'+Object.entries(measureLabels).map(([key,label])=>option(key,label,row.measure)).join('')+'</select>')+
        field('组数',numeric('sets',row.sets,1,100))+field('每组次数',numeric('reps',row.reps,1,500))+
        field('负重（公斤）',numeric('weight',row.weight,0,1200,'any'))+
        field('每组用时（秒）',numeric('durationSeconds',row.durationSeconds,0.01,86400,'any'))+
        field('组间休息（秒）',numeric('rest',row.rest,0,3600))+
        field('距离（米）',numeric('distanceMeters',row.distanceMeters,0.01,200000,'any'))+
        (kind.value==='actual'?field('已完成组数',numeric('completedSets',row.completedSets,0,row.sets)):'')+'</div>'+
        '<div class="work-import-flags"><label class="work-import-check"><input type="checkbox" data-import-field="perSide"'+(row.perSide?' checked':'')+'>每侧计量</label>'+status+'</div>'+
        field('备注','<textarea rows="2" maxlength="500" data-import-field="notes">'+esc(row.notes)+'</textarea>')+
        '</div></details></article>';
    }

    function updateRow(node,row){
      node.querySelector('[data-import-name]').textContent=nameById.get(row.exerciseId)||row.name||'待匹配动作';
      node.querySelector('[data-import-description]').textContent=rowDescription(row,kind.value);
      const reps=node.querySelector('[data-import-field="reps"]');
      reps.closest('label').hidden=row.measure!=='reps';
      reps.disabled=row.measure!=='reps';
      node.querySelector('[data-import-field="durationSeconds"]').required=row.measure==='seconds';
      const completed=node.querySelector('[data-import-field="completedSets"]');
      if(completed){
        completed.max=row.sets;
        if(completed.value!==String(row.completedSets??''))completed.value=row.completedSets??'';
        completed.disabled=row.failed;
      }
      node.classList.toggle('is-skipped',!row.selected);
    }

    function draw(){
      const warningBox=by('[data-import-warnings]');
      warningBox.innerHTML=warnings.length?'<details class="work-import-unread" open><summary>有 '+warnings.length+' 行需要核对</summary><ul>'+
        warnings.map(row=>'<li><b>第 '+format(row.line)+' 行</b> '+esc(row.text)+'<br>'+esc(row.message)+'</li>').join('')+
        '</ul><p class="fx-note">可在下方补选动作，或更正原文后重新解析。未纳入的行不会写入训练记录。</p></details>':'';
      list.innerHTML=rows.map(drawRow).join('');
      list.querySelectorAll('[data-import-row]').forEach((node,index)=>updateRow(node,rows[index]));
      review.hidden=false;
      updateSummary();
    }

    entry.oninput=kind.onchange=invalidate;
    by('[data-import-example]').onclick=()=>{entry.value=sample;invalidate();entry.focus()};
    preview.onclick=async()=>{
      const text=entry.value.trim();
      dialog.error('');
      if(!text){dialog.error('请先粘贴训练文字。');entry.focus();return}
      const submitted=++revision;
      preview.disabled=true;
      try{
        const result=await ctx.api('workout-import/preview',{method:'POST',body:JSON.stringify({kind:kind.value,text})});
        if(!dialog.dialog.isConnected||submitted!==revision)return;
        rows=result.rows.map(row=>({...row,selected:true}));
        warnings=result.warnings;
        draw();
        review.scrollIntoView({block:'nearest'});
      }catch(error){
        if(submitted===revision&&dialog.dialog.isConnected)dialog.error(error.message);
      }finally{preview.disabled=false}
    };

    list.onchange=event=>{
      const target=event.target, node=target.closest('[data-import-row]');
      if(!node)return;
      const row=rows[Number(node.dataset.importRow)];
      if(target.hasAttribute('data-import-include'))row.selected=target.checked;
      const key=target.dataset.importField;
      if(key){
        const prior=row[key];
        row[key]=target.type==='checkbox'?target.checked:target.type==='number'||key==='exerciseId'?target.value===''?null:Number(target.value):target.value;
        if(key==='sets')row.completedSets=prior===row.completedSets&&!row.failed?row.sets:Math.min(row.completedSets,row.sets);
        if(key==='failed'&&row.failed)row.completedSets=0;
      }
      updateRow(node,row);
      updateSummary();
    };

    confirm.onclick=async()=>{
      if(saving||review.hidden)return;
      dialog.error('');
      if(!/^\d{4}-\d{2}-\d{2}$/.test(date.value.trim())){dialog.error('请填写有效日期，例如 2026-12-09。');date.focus();return}
      const invalid=[...list.querySelectorAll('input[type="number"]')].find(input=>{
        const row=rows[Number(input.closest('[data-import-row]').dataset.importRow)];
        return row.selected&&!input.disabled&&!input.validity.valid;
      });
      if(invalid){invalid.closest('details').open=true;invalid.focus();dialog.error('请检查训练分量是否在有效范围内。');return}
      const chosen=rows.filter(row=>row.selected).map(({selected,...row})=>row);
      if(!chosen.length||chosen.some(row=>!row.exerciseId))return;
      const day=date.value.trim(), importKind=kind.value;
      const payload={date:day,kind:importKind,confirm:true,rows:chosen};
      const signature=JSON.stringify(payload);
      if(signature!==lastPayload){requestId=crypto.randomUUID?.();lastPayload=signature}
      saving=true;
      list.inert=true;
      entry.disabled=kind.disabled=date.disabled=preview.disabled=true;
      by('[data-import-example]').disabled=true;
      updateSummary();
      let committed=false;
      try{
        const saved=await ctx.api('workout-import/apply',{method:'POST',body:JSON.stringify({...payload,requestId})});
        committed=true;
        if(dialog.dialog.isConnected){
          dialog.finish();
          window.ByTimeTraining?.selectDate(ctx,day);
          ctx.navigate('training');
        }
        await ctx.refresh();
        ctx.toast?.(saved.alreadyImported?'这些训练已经导入。':'已导入 '+saved.created+' 项'+(importKind==='plan'?'训练计划':'实际记录')+'。');
      }catch(error){
        if(dialog.dialog.isConnected)dialog.error(error.message);
        else ctx.toast?.(committed?'训练已保存，刷新页面即可查看。':'暂未确认导入结果，请查阅训练日历。');
      }finally{
        saving=false;
        list.inert=false;
        entry.disabled=kind.disabled=date.disabled=preview.disabled=false;
        by('[data-import-example]').disabled=false;
        updateSummary();
      }
    };
  }

  window.ByTimeTrainingImport=Object.freeze({open});
})();
