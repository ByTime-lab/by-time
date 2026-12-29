(() => {
  'use strict';
  const results={met:'做到了',missed:'没做到',unclear:'没拍清'};
  const esc=t=>String(t??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[k]);
  const attempt=w=>w?.exerciseId===4 && !w.perSide && (w.phase||'work')==='work' && (w.measure||'reps')==='reps';
  const bench=w=>attempt(w)&&!w.failed;
  const pause=goal=>goal==null?'最低点停顿':'最低点停顿 '+goal+' 秒';
  function launch(rows,feedback){
    const first=rows.find(w=>bench(w)&&w.completedSets>0);
    if(!first)return '';
    const found=feedback?.items.find(i=>rows.some(w=>i.id===w.id));
    const label=!found?'停顿反馈':found.stale?'重新核对':results[found.outcome];
    return `<button type="button" class="fx-btn fx-secondary" data-bt="bench-feedback" data-id="${found?.id??first.id}">${label}</button>`;
  }
  function source(ctx,cue){
    if(!cue||ctx.isCurrent?.()===false)return;
    window.ByTimeFeatures.close();
    window.ByTimeTraining.selectDate(ctx,cue.date);
    ctx.navigate('training');
    requestAnimationFrame(()=>{
      if(ctx.isCurrent?.()===false)return;
      const row=[...document.querySelectorAll('[data-rv-row]')].find(el=>el.dataset.rvRow.split(',').includes(String(cue.id)));
      if(!row)return;
      row.closest('details.fx-more')?.setAttribute('open','');
      const open=row.querySelector('[data-bt=bench-feedback]');
      open?.focus({preventScroll:true});
      row.scrollIntoView({block:'center'});
    });
  }
  function hint(cue){
    return cue?`<div class="br-cue" data-bench-cue><span>${pause(cue.goal)}</span>
      <button type="button" data-bench-source>${esc(cue.date)} 反馈 ›</button></div>`:'';
  }
  function current(state,w){
    const cue=state.benchFeedback?.cue;
    return cue && cue.target===state.today && bench(w) && w.date===state.today ? cue : null;
  }
  function dose(w,index,total){
    const prefix=w.setIndex?'第 '+w.setIndex+' 组':total>1?'记录 '+(index+1):'';
    return [prefix,w.side==='left'?'左侧':w.side==='right'?'右侧':'',
      w.weightUnknown?'负重未填':w.weight+' 公斤',w.completedSets+' 组 × '+w.reps+' 次',
      w.failedReps?'未完成 '+w.failedReps+' 次':''].filter(Boolean).join(' · ');
  }
  function open(ctx,id,{fromDay,seconds,videoSource,group=false}={}){
    const {workouts,benchFeedback:feedback}=ctx.state;
    const source=workouts.find(w=>w.id===Number(id));
    const when=fromDay||source?.date;
    const rows=workouts.filter(w=>w.date===when&&w.completedSets>0&&bench(w)&&
      (!videoSource||!id||w.id===Number(id))&&
      (fromDay||w.id===source?.id||(group&&source?.setGroup!=null&&w.setGroup===source.setGroup)));
    if(!rows.length||!feedback)return ctx.toast('没有对应的平板卧推正式组，请先核对当天记录。');
    rows.sort((a,b)=>a.setGroup!=null&&a.setGroup===b.setGroup?a.setIndex-b.setIndex:a.id-b.id);
    const ambiguous=fromDay&&rows.length>1&&!rows.some(w=>w.id===Number(id));
    const modal=window.ByTimeFeatures.layer('停顿反馈','平板卧推 · '+when,`<form class="br-feedback">
      <label class="fx-field">对应记录<select name="entry" required>
        ${ambiguous?'<option value="">请核对对应的正式组</option>':''}
        ${rows.map((w,i)=>`<option value="${w.id}" ${w.id===Number(id)?'selected':''}>${esc(dose(w,i,rows.length))}</option>`).join('')}
      </select></label>
      <p class="fx-note" data-bench-note></p>
      <label class="fx-field">原计划停顿（秒，可留空）<input type="number" name="goal" inputmode="decimal" min="0.1" max="30" step="0.01" placeholder="只记有停顿计划"></label>
      <fieldset><legend>实际执行</legend>${Object.entries(results).map(([value,label])=>
        `<label><input type="radio" name="outcome" value="${value}" required> ${label}</label>`).join('')}</fieldset>
      <label class="br-next"><input type="checkbox" name="remind"> 下次平板卧推正式组前提示</label>
      <p class="fx-note">仅留本机。反馈不改变重量、组数或提醒时间。</p>
      <footer><button type="button" class="fx-btn fx-secondary" data-bench-remove>删除反馈</button>
        <button type="submit" class="fx-btn fx-primary" data-bench-save>保存反馈</button></footer>
      </form>`);
    const form=modal.body.querySelector('form');
    const {entry,goal,outcome,remind}=form.elements;
    const note=form.querySelector('[data-bench-note]'),del=form.querySelector('[data-bench-remove]');
    const later=workouts.some(w=>w.date>when&&(w.completedSets>0||w.failed)&&attempt(w));
    function load(){
      const prior=feedback.items.find(r=>r.id===Number(entry.value));
      const selected=rows.find(w=>w.id===Number(entry.value));
      goal.value=prior?prior.goal??'':seconds??'';
      for(const el of form.querySelectorAll('[name=outcome]'))el.checked=el.value===prior?.outcome;
      remind.disabled=!!later;
      remind.checked=!later&&!!prior?.remind;
      del.hidden=!prior;
      note.textContent=[
        prior?.stale?'训练或关联分析有变化，请重新核对。':'',
        selected?.completedSets>1?'针对这条记录整体反馈，不指定视频对应第几组。':'',
        seconds&&!prior?'已带入待核对的停顿时长。':'',
        videoSource?'保存时将视频关联到所选记录。':'',
        later?'已有更新的卧推尝试，请从最近一次正式组设置提示。':
          feedback.cue&&feedback.cue.id!==selected?.id?'启用后替换已有的下次提示。':''
      ].join(' ');
    }
    entry.onchange=load;load();
    let busy=false;
    async function submit(action){
      if(busy||!entry.value||ctx.isCurrent?.()===false)return;
      const data={action,confirm:true,id:Number(entry.value),date:when,revision:feedback.revision};
      if(videoSource)data.videoSource=videoSource;
      if(action==='save')Object.assign(data,{goal:goal.value===''?null:goal.valueAsNumber,
        outcome:outcome.value,remind:!later&&remind.checked});
      busy=true;form.inert=true;modal.error('');
      try{
        await ctx.api('bench-feedback',{method:'POST',body:JSON.stringify(data)});
        if(ctx.isCurrent?.()===false)return;
        if(form.isConnected)modal.finish();
        await ctx.refresh();
        if(ctx.isCurrent?.()!==false)ctx.toast(action==='save'?'已保存停顿反馈':'反馈已删除');
      }catch(error){if(form.isConnected)modal.error(error.message);}
      finally{busy=false;form.inert=false;}
    }
    form.onsubmit=e=>{e.preventDefault();submit('save');};
    del.onclick=()=>{if(window.confirm('删除这条反馈？原训练记录会保留。'))submit('remove');};
  }
  window.ByTimeBenchFeedback=Object.freeze({launch,open,hint,source,current});
})();
