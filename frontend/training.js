/* Training workbench: the exercise library is shared by recording and planning. */
(() => {
  'use strict';
  const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const fmt=(v,d=1)=>v===null||v===undefined||v===''?'—':Number(v).toLocaleString('zh-CN',{maximumFractionDigits:d});
  const short=d=>String(d||'').replace(/^(\d{4})-(\d{2})-(\d{2})$/,(_,y,m,a)=>Number(m)+'月'+Number(a)+'日');
  const $=(r,q)=>r.querySelector(q);
  const icon=(n,size=18)=>window.btIcon?window.btIcon(n,size):'';
  const motion=x=>window.ByTimeExerciseMotion?.icon(x)||'';
  const motionPlayer=x=>window.ByTimeExerciseMotion?.player(x)||'';
  const list=x=>Array.isArray(x)?x:x?[x]:[];
  const GOALS=['减脂','增肌','提升力量','维持体重','提升爆发力','提升耐力','改善运动技术'];
  const OPTIONS=ctx=>ctx.state.goalOptions||GOALS;
  const eq=x=>list(x.equipment).join('、');
  const area=x=>list(x.bodyPart).join('、');
  const completed=w=>Number(w.completedSets??(w.done?w.sets:0));
  const done=w=>completed(w)>0;
  const recorded=w=>done(w)||w.failed;
  const api=(ctx,p,method='GET',body)=>ctx.api(p,{method,...(body?{body:JSON.stringify(body)}:{})});
  const button=(t,a,k='secondary',i='',id='')=>'<button type="button" class="fx-btn fx-'+k+'" data-bt="'+a+'"'+(id!==''?' data-id="'+esc(id)+'"':'')+'>'+(i?icon(i,16):'')+esc(t)+'</button>';
  const importButton=(date,kind)=>'<button type="button" class="fx-btn fx-secondary" data-action="training-import" data-import-date="'+esc(date)+'" data-import-kind="'+kind+'">导入训练文字</button>';
  const section=(t,sub,b,extra='')=>'<section class="fx-card"><header class="fx-card-head"><div><span class="fx-mini">'+esc(sub)+'</span><h2>'+esc(t)+'</h2></div>'+extra+'</header>'+b+'</section>';
  const none=(title,text)=>'<div class="bt-empty"><b>'+esc(title)+'</b><span>'+esc(text)+'</span></div>';
  const field=(l,k,v='',o={})=>'<label class="fx-field"><span>'+esc(l)+'</span><input name="'+esc(k)+'" type="'+(o.type||'text')+'" value="'+esc(v)+'"'+(o.required?' required':'')+(o.min!==undefined?' min="'+o.min+'"':'')+(o.max!==undefined?' max="'+o.max+'"':'')+(o.step?' step="'+o.step+'"':'')+(o.placeholder?' placeholder="'+esc(o.placeholder)+'"':'')+(o.autocomplete?' autocomplete="'+o.autocomplete+'"':'')+'></label>';
  const num=(l,k,v,lo,hi,step=1,required=true)=>field(l,k,v,{type:'number',min:lo,max:hi,step,required});
  const choice=(title,name,values,selected)=>'<label class="fx-field"><span>'+esc(title)+'</span><select name="'+name+'">'+values.map(([value,label])=>'<option value="'+value+'"'+(selected===value?' selected':'')+'>'+label+'</option>').join('')+'</select></label>';
  const textList=arr=>arr?.length?'<ul class="bt-bullets">'+arr.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>':'';
  const closeMark='<span aria-hidden="true">×</span>';
  let active=null,dlgId=0;
  function dialog(title,sub,body='',wide=false){
    close();
    window.ByTimeFeatures?.close();
    const d=document.createElement('dialog'),id='bt-title-'+(++dlgId),prev=document.activeElement;
    d.className='fx-dialog bt-dialog'+(wide?' bt-wide':'');d.setAttribute('aria-labelledby',id);
    d.innerHTML='<section class="fx-sheet"><header class="fx-dialog-head"><div><span class="fx-mini">'+esc(sub)+'</span><h2 id="'+id+'">'+esc(title)+'</h2></div><button class="fx-iconbtn bt-close" type="button" data-close aria-label="关闭弹窗">'+closeMark+'</button></header><div class="bt-dialog-body">'+body+'</div><p hidden class="fx-error" role="alert"></p></section>';
    document.body.append(d);const m={d,body:$(d,'.bt-dialog-body'),error(t){const p=$(d,'.fx-error');p.textContent=t||'';p.hidden=!t},finish(){if(active===m)active=null;if(d.open)d.close();d.remove();document.documentElement.classList.remove('fx-modal-open');if(prev?.isConnected)prev.focus({preventScroll:true})}};
    active=m;$(d,'[data-close]').onclick=m.finish;d.oncancel=e=>{e.preventDefault();m.finish()};d.addEventListener('click',e=>{if(e.target===d)m.finish()});d.showModal();document.documentElement.classList.add('fx-modal-open');return m;
  }
  function close(){active?.finish()}
  const loading='<p class="fx-note" role="status">正在读取本地记录…</p>';
  const watch=(m,fn)=>async e=>{m.error('');const b=e.currentTarget;if(b.disabled)return;b.disabled=true;try{await fn()}catch(error){m.error(error?.message||'操作未完成，请重试。')}finally{b.disabled=false}};
  function onSubmit(m,f,fn){f.noValidate=true;f.onsubmit=async e=>{e.preventDefault();m.error('');const bad=[...f.elements].find(x=>x.validity&&!x.validity.valid);if(bad){m.error('请检查「'+(bad.closest('label')?.querySelector('span')?.textContent||'输入项')+'」的内容。');bad.focus();return}const b=$(f,'[type=submit]');if(b.disabled)return;b.disabled=true;try{await fn(Object.fromEntries(new FormData(f).entries()))}catch(error){m.error(error?.message||'未能保存，请重试。')}finally{b.disabled=false}}}
  const submit=t=>'<div class="fx-form-foot"><button type="submit" class="fx-btn fx-primary" data-bt-save>'+icon('check',15)+esc(t)+'</button></div>';
  async function finishSave(ctx,m,t){m.finish();try{await ctx.refresh();ctx.toast?.(t)}catch{ctx.toast?.('已保存，请刷新页面查看。')}}
  function goals(ctx){
    const options=OPTIONS(ctx), saved=ctx.state.profile.goals||[], selected=saved.filter(g=>options.includes(g)),legacy=saved.filter(g=>!options.includes(g));
    const m=dialog('管理运动目标','目标设置','<p class="fx-note">可多选。排在第一位的主目标将优先用于饮食和动作建议。</p><div class="bt-goal-options"></div><div><h3>目标优先级</h3><p class="fx-note" id="bt-priority-help">拖动三横线把手排序，也可以聚焦把手后用上下方向键排序。</p><div class="bt-priorities"></div><p class="sr-only" role="status" data-goal-order-status></p></div>'+(legacy.length?'<p class="fx-note">旧档案中另有自定义目标「'+esc(legacy.join('、'))+'」。保存后将替换为本次选择。</p>':'')+'<div class="fx-form-foot">'+button('保存目标','save-goals','primary','check')+'</div>');
    const priorities=$(m.body,'.bt-priorities');
    const announcement=$(m.body,'[data-goal-order-status]');
    let drag=null,scrollFrame=0;

    function paint(){
      $(m.body,'.bt-goal-options').innerHTML=options.map(g=>'<button type="button" class="bt-goal-chip" data-bt-goal="'+esc(g)+'" aria-pressed="'+selected.includes(g)+'">'+(selected.includes(g)?icon('check',14):icon('plus',14))+esc(g)+'</button>').join('');
      priorities.innerHTML=selected.length?'<ol class="bt-priority-list" aria-label="目标顺序">'+selected.map((goal,index)=>
        '<li class="bt-priority"><span class="bt-index" aria-hidden="true">'+(index+1)+'</span><div><strong>'+esc(goal)+
        '</strong><small>'+(index===0?'当前主目标':'次要目标')+'</small></div><button type="button" class="bt-priority-grip" '+
        'data-goal-grip="'+index+'" aria-label="调整'+esc(goal)+'的优先级" aria-describedby="bt-priority-help"'+
        (selected.length===1?' disabled':'')+'>'+icon('grip',20)+'</button></li>'
      ).join('')+'</ol>':none('尚未选择目标','可以保持空白，继续使用记录模式。');
    }

    function reorder(from,to){
      if(from===to)return;
      const [goal]=selected.splice(from,1);
      selected.splice(to,0,goal);
      paint();
      $(priorities,'[data-goal-grip="'+to+'"]').focus();
      announcement.textContent='已将'+goal+'调整到第 '+(to+1)+' 位。';
    }

    function markDrop(){
      drag.marker?.removeAttribute('data-goal-drop');
      const others=[...priorities.querySelectorAll('.bt-priority')].filter(row=>row!==drag.row);
      drag.to=others.findIndex(row=>{
        const bounds=row.getBoundingClientRect();
        return drag.y<bounds.top+bounds.height/2;
      });
      if(drag.to<0)drag.to=others.length;
      drag.marker=drag.to===drag.from?null:others[drag.to]||others.at(-1);
      if(drag.marker)drag.marker.dataset.goalDrop=drag.to===others.length?'after':'before';
    }

    function scrollWhileDragging(){
      scrollFrame=0;
      if(!drag||!m.d.open)return;
      const bounds=m.d.getBoundingClientRect();
      const step=drag.y<bounds.top+34?-8:drag.y>bounds.bottom-34?8:0;
      const previous=m.d.scrollTop;
      if(step)m.d.scrollTop+=step;
      if(m.d.scrollTop!==previous){
        markDrop();
        scrollFrame=requestAnimationFrame(scrollWhileDragging);
      }
    }

    function finishDrag(commit){
      if(!drag)return;
      const {row,marker,from,to}=drag;
      drag=null;
      cancelAnimationFrame(scrollFrame);
      scrollFrame=0;
      row.classList.remove('bt-priority-dragged');
      marker?.removeAttribute('data-goal-drop');
      if(commit)reorder(from,to);
    }

    priorities.addEventListener('pointerdown',event=>{
      const grip=event.target.closest('[data-goal-grip]');
      if(!grip||grip.disabled||drag||!event.isPrimary||event.button!==0)return;
      event.preventDefault();
      grip.focus({preventScroll:true});
      grip.setPointerCapture(event.pointerId);
      const from=Number(grip.dataset.goalGrip),row=grip.closest('.bt-priority');
      drag={id:event.pointerId,from,to:from,row,y:event.clientY};
      row.classList.add('bt-priority-dragged');
    });
    priorities.addEventListener('pointermove',event=>{
      if(drag?.id!==event.pointerId)return;
      drag.y=event.clientY;
      markDrop();
      if(!scrollFrame)scrollFrame=requestAnimationFrame(scrollWhileDragging);
    });
    priorities.addEventListener('pointerup',event=>{if(drag?.id===event.pointerId)finishDrag(true)});
    for(const kind of ['pointercancel','lostpointercapture']){
      priorities.addEventListener(kind,event=>{if(drag?.id===event.pointerId)finishDrag(false)});
    }
    priorities.addEventListener('keydown',event=>{
      const grip=event.target.closest('[data-goal-grip]');
      if(!grip)return;
      if(drag&&event.key==='Escape'){event.preventDefault();finishDrag(false);return}
      const jump=event.key==='ArrowUp'?-1:event.key==='ArrowDown'?1:0;
      if(!jump||drag)return;
      event.preventDefault();
      const from=Number(grip.dataset.goalGrip);
      reorder(from,Math.max(0,Math.min(selected.length-1,from+jump)));
    });

    paint();
    m.body.addEventListener('click',event=>{
      const chip=event.target.closest('[data-bt-goal]');
      if(!chip||drag)return;
      const goal=chip.dataset.btGoal,index=selected.indexOf(goal);
      if(index>=0)selected.splice(index,1);else selected.push(goal);
      paint();
      [...m.body.querySelectorAll('[data-bt-goal]')].find(el=>el.dataset.btGoal===goal)?.focus({preventScroll:true});
    });
    $(m.body,'[data-bt=save-goals]').onclick=watch(m,async()=>{await api(ctx,'profile','PUT',{goals:selected});await finishSave(ctx,m,'目标顺序已保存')});
  }
  function exerciseBrowser(ctx,kind='record'){
    const planning=kind==='plan',s=ctx.state,ex=s.exercises;
    const m=dialog('选择训练动作',planning?'添加训练计划':'记录一次训练','<label class="fx-field"><span>搜索动作</span><input data-ex-search type="search" placeholder="输入动作、部位或器材" autocomplete="off"></label><div class="bt-filters"></div><div class="bt-discovery"></div><div class="bt-library-head"><h3>动作列表</h3><span data-count></span></div><div class="bt-ex-list"></div>',true);
    const filters=[['kind','类别',x=>list(x.kind)],['bodyPart','部位',x=>list(x.bodyPart)],['equipment','器材',x=>list(x.equipment)],['goals','目标',x=>list(x.goals)]];
    const digest=s.workouts.filter(done).sort((a,b)=>b.date.localeCompare(a.date)||b.id-a.id);
    const freq=new Map();for(const w of digest)freq.set(w.exerciseId,(freq.get(w.exerciseId)||0)+1);
    const recent=[...new Set(digest.map(w=>w.exerciseId))].slice(0,4);const common=[...freq].sort((a,b)=>b[1]-a[1]).slice(0,4).map(x=>x[0]);
    $(m.body,'.bt-filters').innerHTML=filters.map(([key,title,fn])=>'<label class="fx-field"><span>'+title+'</span><select data-filter="'+key+'"><option value="">全部'+title+'</option>'+[...new Set(ex.flatMap(fn))].filter(Boolean).map(v=>'<option>'+esc(v)+'</option>').join('')+'</select></label>').join('');
    function group(label,ids){const items=ids.map(id=>ex.find(x=>x.id===id)).filter(Boolean);return items.length?'<div class="bt-quick-list"><span>'+label+'</span>'+items.map(x=>'<button type="button" data-bt-exercise="'+x.id+'">'+esc(x.name)+'</button>').join('')+'</div>':''}
    const same=recent.length&&recent.length===common.length&&recent.every(id=>common.includes(id));
    $(m.body,'.bt-discovery').innerHTML=same?group('近期常用',recent):group('最近记录',recent)+group('常用动作',common.filter(id=>!recent.includes(id)));
    function paint(){
      const q=$(m.body,'[data-ex-search]').value.trim(),chosen={};m.body.querySelectorAll('select').forEach(el=>chosen[el.dataset.filter]=el.value);
      const hits=ex.filter(x=>[x.name,x.kind,...list(x.equipment),...list(x.bodyPart),...list(x.goals)].some(v=>String(v).includes(q))&&filters.every(([k,,fn])=>!chosen[k]||fn(x).includes(chosen[k])));
      $(m.body,'[data-count]').textContent=fmt(hits.length)+' 个动作';
      $(m.body,'.bt-ex-list').innerHTML=hits.length?hits.map(x=>'<button type="button" class="bt-ex" data-bt-exercise="'+x.id+'">'+motion(x)+'<span class="bt-ex-label"><b>'+esc(x.name)+'</b><small>'+esc([x.kind,area(x),eq(x)].filter(Boolean).join(' · '))+'</small></span>'+icon('chevron',13)+'</button>').join(''):none('没有匹配的动作','换一个关键词，或放宽筛选条件。');
    }
    paint();$(m.body,'[data-ex-search]').oninput=paint;m.body.querySelectorAll('select').forEach(el=>el.onchange=paint);
    m.body.addEventListener('click',e=>{const el=e.target.closest('[data-bt-exercise]');if(el){const x=ex.find(x=>x.id===Number(el.dataset.btExercise));if(x)recordForm(ctx,x,kind)}});
    $(m.body,'[data-ex-search]').focus({preventScroll:true});
  }
  function recordForm(ctx,x,kind='record',old=null){
    const p=kind==='plan',today=ctx.entryDate||ctx.state.today;
    const last=[...ctx.state.workouts].filter(w=>w.exerciseId===x.id&&done(w)).sort((a,b)=>b.date.localeCompare(a.date)||b.id-a.id)[0];
    const preset=k=>old?.[k]??last?.[k]??({sets:3,reps:8,weight:0}[k]??'');
    const mobility=x.kind==='活动度', measure=old?.measure??(old?'reps':mobility?'activity':last?.measure??'reps');
    const phase=old?.phase??(mobility?'mobility':'work');
    const body='<form novalidate class="fx-form"><div class="bt-selected"><span data-motion-player-host>'+motionPlayer(x)+'</span><div><b>'+esc(x.name)+'</b><small>'+esc([x.kind,area(x),eq(x)].filter(Boolean).join(' · '))+'</small></div></div>'
    +(old?'<label class="fx-field"><span>训练动作</span><select name="exerciseId">'+ctx.state.exercises.map(v=>'<option value="'+v.id+'"'+(v.id===x.id?' selected':'')+'>'+esc(v.name)+'</option>').join('')+'</select></label>':'')
    +(last?'<p class="fx-note">最近记录于 '+esc(short(last.date))+' · '+esc(info(last))+'</p>':'')
    +'<div class="fx-fieldgrid">'+field('训练日期','date',old?.date||today,{required:true,placeholder:'例如 2026-12-08'})
    +choice('计量方式','measure',[['reps','按次数'],['seconds','按秒计时'],['activity','活动记录']],measure)
    +choice('训练阶段','phase',[['work','正式训练'],['warmup','热身'],['mobility','活动度']],phase)
    +num('计划组数','sets',preset('sets'),1,100)+num('每组次数','reps',preset('reps'),1,500)
    +num('负重（公斤）','weight',preset('weight'),0,1200,.1)+num('已完成组数','completedSets',old?completed(old):p?0:preset('sets'),0,preset('sets'))
    +num('时长（秒）','durationSeconds',old?.durationSeconds??'','0.01',86400,.01,false)
    +num('距离（米）','distanceMeters',old?.distanceMeters??'','0.01',200000,.01,false)+'</div>'
    +'<div class="bt-record-flags"><label><input name="perSide" type="checkbox"'+(old?.perSide?' checked':'')+'> 每侧分别完成</label>'
    +'<label'+(p?' hidden':'')+'><input name="failed" type="checkbox"'+(old?.failed?' checked':'')+'> 本项尝试未完成</label></div>'
    +'<details class="fx-details"'+(old?.notes||old?.rest!=null?' open':'')+'><summary>组间休息、训练感受与备注</summary><div class="fx-fieldgrid">'+num('组间休息（秒）','rest',old?.rest??'',0,3600,1,false)+num('训练时长（分钟）','minutes',old?.minutes??'',0,1440,1,false)+num('主观强度（一级至十级）','effort',old?.effort??'',1,10,.1,false)+num('剩余次数','reserve',old?.reserve??'',0,10,1,false)+num('主观疲劳（一级至十级）','fatigue',old?.fatigue??'',1,10,1,false)+field('疼痛或不适','pain',old?.pain||'',{placeholder:'选填'})+'</div><label class="fx-field"><span>训练备注</span><textarea name="notes" rows="2" maxlength="500">'+esc(old?.notes||'')+'</textarea></label></details>'+submit(old?'保存修改':p?'保存计划':'保存训练记录')+'</form>';
    const m=dialog(old?'编辑训练':p?'制定动作计划':'记录训练',old?'训练详情':'已选择动作',body);
    const f=$(m.body,'form'),sets=f.elements.sets,c=f.elements.completedSets;let previous=Number(sets.value);
    sets.oninput=()=>{const count=Number(sets.value);if(count>=1){c.max=count;if(!c.disabled&&((!p&&Number(c.value)===previous)||Number(c.value)>count))c.value=count;previous=count}};
    const syncMeasure=()=>{
      const mode=f.elements.measure.value,reps=f.elements.reps,duration=f.elements.durationSeconds;
      reps.closest('label').hidden=mode!=='reps';reps.disabled=mode!=='reps';
      duration.required=mode==='seconds';
      $(duration.closest('label'),'span').textContent=mode==='seconds'?'每组时长（秒）':'计时成绩（秒，可选）';
    };
    const syncFailure=()=>{c.disabled=f.elements.failed.checked;if(c.disabled)c.value=0};
    f.elements.measure.onchange=syncMeasure;syncMeasure();
    f.elements.failed.onchange=syncFailure;syncFailure();
    m.body.addEventListener('click',e=>{const play=e.target.closest('[data-bt-motion-player]');if(play)window.ByTimeExerciseMotion?.play(play)});
    if(old)f.elements.exerciseId.onchange=()=>{
      const v=ctx.state.exercises.find(option=>option.id===Number(f.elements.exerciseId.value));
      if(!v)return;
      $(m.body,'[data-motion-player-host]').innerHTML=motionPlayer(v);
      $(m.body,'.bt-selected b').textContent=v.name;
      $(m.body,'.bt-selected small').textContent=[v.kind,area(v),eq(v)].filter(Boolean).join(' · ');
    };
    onSubmit(m,f,async v=>{
      const data={date:v.date,exerciseId:old?Number(v.exerciseId):x.id,pain:v.pain.trim(),notes:v.notes.trim(),phase:v.phase,measure:v.measure,
        perSide:f.elements.perSide.checked,failed:f.elements.failed.checked};
      for(const k of ['sets','weight','effort','reserve','rest','minutes','fatigue','durationSeconds','distanceMeters'])data[k]=v[k]===''?null:Number(v[k]);
      data.reps=v.measure==='reps'?Number(v.reps):1;
      data.completedSets=data.failed?0:Number(v.completedSets);
      await api(ctx,old?'workouts/'+old.id:'workouts',old?'PUT':'POST',data);
      await finishSave(ctx,m,data.failed?'未完成尝试已记录':data.completedSets?'训练已记录，可查看当日复盘':p?'计划已保存':'修改已保存');
    });
  }
  function status(w){return w.failed?'尝试未完成':done(w)?completed(w)===Number(w.sets)?'已完成':'部分完成':'待完成'}
  function info(w){
    const suffix=w.perSide?'／侧':'',activity=w.measure==='activity';
    return [w.phase==='warmup'?'热身':w.phase==='mobility'?'活动度':'',
      activity&&!w.distanceMeters&&!w.durationSeconds?'动作记录':fmt(completed(w))+'／'+fmt(w.sets)+' 组',
      w.measure==='seconds'?'每组 '+fmt(w.durationSeconds,2)+' 秒'+suffix:activity?'':'每组 '+fmt(w.reps)+' 次'+suffix,
      !activity||w.weight>0?fmt(w.weight)+' 公斤':'',w.distanceMeters?fmt(w.distanceMeters,2)+' 米':'',
      w.measure!=='seconds'&&w.durationSeconds!=null?fmt(w.durationSeconds,2)+' 秒':'',
      w.rest!=null?'组间休息 '+fmt(w.rest)+' 秒':''].filter(Boolean).join(' · ');
  }
  function timingDetails(w){
    const timings=w.videoTiming?.segments;
    if(!done(w)||!timings?.some(row=>[row.descent,row.hold,row.ascent].some(value=>value!=null)))return '';
    const labels={descent:'下蹲',hold:'停顿',ascent:'起身'};
    return '<details class="bt-timing-record"><summary>'+(w.videoTiming.source==='video'?'查看核对过的视频节奏':'查看手动填写的节奏')+'</summary><ol>'
      +timings.map(rep=>'<li>'+ (Object.entries(labels).filter(([key])=>rep[key]!=null)
        .map(([key,name])=>name+' '+fmt(rep[key],2)+' 秒').join(' · ')||'这次未填写节奏')+'</li>').join('')+'</ol></details>';
  }
  function exerciseRows(ctx,records,showDate=false){
    const row=w=>'<div class="bt-record">'+motion(w)+'<div class="bt-rec-main"><strong>'+esc(w.name)+'</strong><small>'+esc((showDate?short(w.date)+' · ':'')+info(w))+'</small>'+(w.notes?'<small class="bt-record-note">'+esc(w.notes)+'</small>':'')+timingDetails(w)+'</div><div class="bt-record-actions"><span class="bt-status'+(w.failed?' is-failed':'')+'">'+status(w)+'</span>'
      +(!w.failed&&completed(w)<w.sets?button('完成','complete','secondary','check',w.id):'')+button('编辑','edit-workout','secondary','',w.id)+button('删除','delete-workout','secondary','',w.id)+'</div></div>';
    return records.slice(0,6).map(row).join('')+(records.length>6?'<details class="fx-more"><summary>查看其余 '+fmt(records.length-6)+' 项</summary>'+records.slice(6).map(row).join('')+'</details>':'');
  }
  function removeWorkout(ctx,id){const w=ctx.state.workouts.find(w=>w.id===id);if(!w)return;
    const m=dialog('删除训练','记录管理','<p class="fx-copy">将删除 '+esc(short(w.date))+' 的「'+esc(w.name)+'」。对应的训练量和复盘会随之更新。</p><div class="fx-form-foot">'+button('保留记录','back')+button('确认删除','confirm-remove','danger')+'</div>');
    $(m.body,'[data-bt=back]').onclick=m.finish;$(m.body,'[data-bt=confirm-remove]').onclick=watch(m,async()=>{await api(ctx,'workouts/'+id,'DELETE');await finishSave(ctx,m,'训练已删除')});
  }
  const weekdayNames=['一','二','三','四','五','六','日'];
  const dateStamp=iso=>new Date(iso+'T00:00:00Z');
  const isoDate=value=>value.toISOString().slice(0,10);
  const firstOfMonth=iso=>iso.slice(0,7)+'-01';
  function offsetDays(iso,count){
    const date=dateStamp(iso);
    date.setUTCDate(date.getUTCDate()+count);
    return isoDate(date);
  }
  function offsetMonth(iso,count){
    const date=dateStamp(firstOfMonth(iso));
    date.setUTCMonth(date.getUTCMonth()+count);
    return isoDate(date);
  }
  function weekStart(iso){
    return offsetDays(iso,-((dateStamp(iso).getUTCDay()+6)%7));
  }
  function monthDays(iso){
    const first=firstOfMonth(iso);
    const days=dateStamp(offsetDays(offsetMonth(first,1),-1)).getUTCDate();
    return Array.from({length:days},(_,i)=>offsetDays(first,i));
  }
  function groupDays(records){
    const byDay=new Map();
    for(const record of records){
      if(!byDay.has(record.date))byDay.set(record.date,[]);
      byDay.get(record.date).push(record);
    }
    return byDay;
  }
  const dayNumber=iso=>Number(iso.slice(8,10));
  const yearMonth=iso=>Number(iso.slice(0,4))+'年'+Number(iso.slice(5,7))+'月';
  const totalVolume=records=>records.reduce((total,w)=>total+Number(w.volume||0),0);
  const totalSets=records=>records.reduce((total,w)=>total+completed(w),0);
  const weightRecords=records=>records.filter(w=>done(w)&&!w.failed&&(!w.phase||w.phase==='work')&&(!w.measure||w.measure==='reps')&&Number(w.weight)>0);
  const dayText=(date,actual,pending)=>short(date)+'，'+(actual.length?('训练记录 '+actual.length+' 项，'+[...new Set(actual.map(w=>w.name))].join('、')+'。'):'无训练记录。')+(pending?'待完成 '+pending+' 项。':'');
  const diaryPreferences=new Map();
  let trainingTab='',tabKey='';
  const trainingKey=ctx=>ctx.mode+'-'+ctx.viewMode;
  function diary(ctx){
    if(!diaryPreferences.has(ctx.mode))diaryPreferences.set(ctx.mode,{selected:ctx.state.today,exerciseId:null,metric:'weight'});
    return diaryPreferences.get(ctx.mode);
  }
  function selectDate(ctx,date){
    if(!/^\d{4}-\d{2}-\d{2}$/.test(date)||!Number.isFinite(dateStamp(date).getTime()))return;
    diary(ctx).selected=date;
    tabKey=trainingKey(ctx);
    trainingTab='records';
  }
  function stats(items){
    return '<div class="bt-numbers">'+items.map(([label,value,unit])=>
      '<div><small>'+label+'</small><b>'+fmt(value)+'</b><span>'+unit+'</span></div>').join('')+'</div>';
  }
  function dayCell(date,pref,byDay,today){
    const records=byDay.get(date)||[];
    const actual=records.filter(recorded);
    const pending=records.length-actual.length;
    const names=[...new Set(actual.map(w=>w.name))];
    const mark=actual.length?'已记 '+actual.length+' 项':pending?'计划 '+pending+' 项':'';
    return '<button type="button" class="bt-calendar-day'+(names.length?' is-logged':pending?' is-pending':'')+'" data-bt-day="'+date+'" aria-pressed="'+String(date===pref.selected)+'"'+(date===today?' aria-current="date"':'')+' aria-label="'+esc(dayText(date,actual,pending))+'">'
      +'<span class="bt-day-number">'+dayNumber(date)+(date===today?'<small>今</small>':'')+'</span>'
      +(mark?'<small class="bt-day-count">'+mark+'</small>':'')
      +(names.length?'<span class="bt-day-names">'+names.slice(0,2).map(name=>'<span>'+esc(name)+'</span>').join('')+(names.length>2?'<small>另有 '+(names.length-2)+' 项</small>':'')+'</span>':'')
      +'</button>';
  }
  function weekAgenda(pref,byDay){
    const week=weekStart(pref.selected);
    const days=Array.from({length:7},(_,i)=>offsetDays(week,i));
    const chips=days.filter(date=>byDay.has(date)).map(date=>{
      const records=byDay.get(date),actual=records.filter(recorded);
      const names=[...new Set(actual.map(w=>w.name))];
      return '<button type="button" data-bt-week-day="'+date+'" aria-pressed="'+String(date===pref.selected)+'">'
        +'<time datetime="'+date+'">'+short(date)+'</time><span>'
        +(names.length?names.map(name=>esc(name)).join('、'):'含 '+records.length+' 项待完成计划')+'</span></button>';
    }).join('');
    return '<div class="bt-week-agenda"><h3>本周训练</h3>'+ (chips||'<p class="fx-note">本周暂无训练或计划。</p>')+'</div>';
  }
  function calendar(ctx,pref,days,byDay){
    const today=ctx.state.today,month=pref.selected.slice(0,7),prev=Number(month.slice(0,4))>1900||Number(month.slice(5,7))>1;
    const trainingDays=days.filter(date=>byDay.get(date)?.some(done)).length;
    const pads='<span aria-hidden="true" class="bt-calendar-pad"></span>'.repeat((dateStamp(days[0]).getUTCDay()+6)%7);
    const recordedMonths=[...new Set([month,today.slice(0,7),...[...byDay.keys()].map(d=>d.slice(0,7))])].sort().reverse();
    const options=recordedMonths.map(m=>'<option value="'+m+'"'+(m===month?' selected':'')+'>'+yearMonth(m)+'</option>').join('');
    return '<section class="fx-card bt-calendar"><header class="fx-card-head"><div><h2>训练日历</h2><p class="fx-note">本月训练 '+trainingDays+' 天</p></div>'
      +'<div class="bt-inline"><button type="button" class="fx-btn fx-secondary" data-bt-calendar-today>回到今天</button>'
      +'<button type="button" class="fx-btn fx-secondary" data-bt-show-day>查看当日</button></div></header>'
      +'<div class="bt-month-nav"><label class="fx-field"><span class="bt-sr-only">查看有记录的月份</span><select data-bt-month aria-label="查看有记录的月份">'+options+'</select></label>'
      +'<div><button type="button" class="fx-iconbtn" data-bt-month-shift="-1" aria-label="上个月"'+(prev?'':' disabled')+'>‹</button><button type="button" class="fx-iconbtn" data-bt-month-shift="1" aria-label="下个月">›</button></div></div>'
      +'<div class="bt-calendar-grid"><div class="bt-weekdays" aria-hidden="true">'+weekdayNames.map(d=>'<span>'+d+'</span>').join('')+'</div>'
      +pads+days.map(date=>dayCell(date,pref,byDay,today)).join('')+'</div><div class="bt-calendar-legend" aria-hidden="true"><span>已练</span><span>待完成</span></div>'
      +weekAgenda(pref,byDay)+'</section>';
  }
  function selectedDay(ctx,date,records){
    const ordered=[...records].sort((a,b)=>a.id-b.id);
    const actual=ordered.filter(done),failed=ordered.filter(w=>w.failed),pending=ordered.filter(w=>!recorded(w));
    const meals=ctx.state.meals.filter(meal=>meal.date===date);
    const hasUnknown=meals.some(meal=>meal.totalsKnown===false);
    const energy=meals.reduce((sum,meal)=>sum+Number(meal.totals?.kcal||0),0);
    let mealText='当天暂无餐食记录';
    if(meals.length){
      mealText=hasUnknown
        ? (energy>0?'已知摄入 '+fmt(energy,0)+' 千卡 · ':'')+'部分菜品未估算'
        : '已记录 '+fmt(energy,0)+' 千卡 · '+fmt(meals.length,0)+' 餐';
    }
    const shared='<button type="button" class="fx-btn fx-secondary" data-share-period="day" data-share-date="'+date+'">分享当日</button>'
      +'<button type="button" class="fx-btn fx-secondary" data-notebook-export="'+date+'">导出文本</button>';
    const daily=actual.length?stats([['实际动作',actual.length,'项'],['完成组数',totalSets(actual),'组'],['负重训练量',totalVolume(actual),'公斤']]) :'';
    const actions=button('添加训练','day-library','primary','plus',date)+importButton(date,'actual')+(actual.length?button('训练复盘','review','secondary','spark',date):'')+shared;
    const pendingBlock=pending.length?'<div class="bt-diary-list"><h3>待完成计划</h3>'+exerciseRows(ctx,pending)+'</div>':'';
    return '<section class="fx-card bt-selected-day" tabindex="-1" aria-label="当日训练"><header class="fx-card-head"><div><h2>'+short(date)+'的训练</h2></div>'
      +'<div class="bt-inline">'+actions+'</div></header>'+daily
      +(actual.length?'<div class="bt-diary-list"><h3>实际训练</h3>'+exerciseRows(ctx,actual)+'</div>':failed.length?'':none('这天还没有实际训练','记录动作和完成组数，训练量会随记录更新。'))
      +(failed.length?'<div class="bt-diary-list"><h3>未完成的尝试</h3>'+exerciseRows(ctx,failed)+'</div>':'')+pendingBlock
      +'<footer class="bt-linked-meals"><div><b>同日饮食</b><p class="fx-note">'+mealText+'</p></div><button type="button" class="fx-btn fx-secondary" data-journal-route="nutrition" data-journal-date="'+date+'">查看饮食</button></footer></section>';
  }
  function ceilingFor(value){
    if(value<=0)return 10;
    const magnitude=10**Math.floor(Math.log10(value));
    return Math.ceil(value/magnitude*2)*magnitude/2;
  }
  function chart(days,series,chosen,today,description,plot){
    const ceiling=ceilingFor(Math.max(...series.filter(v=>v!==null),0));
    const labels=[ceiling,ceiling/2,0].map(v=>'<span>'+fmt(v)+'</span>').join('');
    const bars=days.map((date,i)=>{
      const value=series[i], x=dayNumber(date);
      const tick='<span class="bt-chart-x-label">'+(x===1||x%7===0?x:'')+'</span>';
      if(value===null&&date>today)return '<div><span aria-hidden="true"></span>'+tick+'</div>';
      const label=short(date)+'，'+(value===null?'暂无记录':fmt(value)+' 公斤');
      return '<div><button type="button" data-bt-chart-day="'+date+'" aria-pressed="'+String(date===chosen)+'" aria-label="'+label+'" title="'+label+'">'
        +'<span class="bt-chart-bar'+(value===null?' is-missing':value===0?' is-zero':'')+'" style="--bt-bar:'+((value||0)/ceiling*100).toFixed(2)+'%"></span></button>'+tick+'</div>';
    }).join('');
    return '<div class="bt-chart" data-bt-plot="'+plot+'" aria-label="'+description+'，单位公斤"><div aria-hidden="true" class="bt-chart-y">'+labels+'</div>'
      +'<div class="bt-chart-bars" style="--bt-points:'+days.length+'">'+bars+'</div></div>';
  }
  function trends(ctx,pref,days,byDay){
    const monthRecords=days.flatMap(date=>byDay.get(date)||[]).filter(done);
    const actual=days.map(date=>(byDay.get(date)||[]).filter(done));
    const volume=actual.map(records=>records.length?totalVolume(records):null);
    const monthWeights=weightRecords(monthRecords);
    const allWeights=weightRecords(ctx.state.workouts);
    const names=new Map([...monthWeights,...allWeights].map(w=>[w.exerciseId,w.name]));
    const fallback=weightRecords(byDay.get(pref.selected)||[])[0]||monthWeights.at(-1)||allWeights.at(-1);
    const id=names.has(pref.exerciseId)?pref.exerciseId:fallback?.exerciseId;
    const isEstimate=pref.metric==='estimate';
    const exercise=actual.map(records=>{
      const weights=weightRecords(records).filter(w=>w.exerciseId===id).map(w=>isEstimate?w.e1rm:w.weight).filter(v=>v!=null);
      return weights.length?Math.max(...weights):null;
    });
    const peak=Math.max(...exercise.filter(v=>v!==null),0);
    const controls=id!=null?'<div class="bt-trend-controls"><label class="fx-field"><span>训练动作</span><select data-bt-strength-select>'
      +[...names].map(([key,name])=>'<option value="'+key+'"'+(key===id?' selected':'')+'>'+esc(name)+'</option>').join('')+'</select></label>'
      +'<label class="fx-field"><span>指标</span><select data-bt-strength-metric><option value="weight"'+(!isEstimate?' selected':'')+'>最高实练重量</option><option value="estimate"'+(isEstimate?' selected':'')+'>估计单次最大重量</option></select></label></div>':'';
    const volumeText='<div class="bt-chart-summary"><strong>'+fmt(totalVolume(monthRecords))+'</strong> 公斤<span>'+yearMonth(pref.selected)+'</span></div>';
    const strengthText=peak?'<div class="bt-chart-summary"><strong>'+fmt(peak)+'</strong> 公斤<span>当月最高</span></div>':'';
    // Expose the selected day's existing estimate separately from the selected chart metric.
    const datedEstimate=monthWeights.filter(w=>w.date===pref.selected&&w.e1rm!=null&&w.exerciseId===id).map(w=>w.e1rm);
    const estimateText=datedEstimate.length?'<p class="fx-note">'+short(pref.selected)+'估计单次最大重量 '+fmt(Math.max(...datedEstimate))+' 公斤</p>':'';
    return '<div class="bt-trends">'
      +section('每日负重训练量','公斤',volumeText+(monthRecords.length?chart(days,volume,pref.selected,ctx.state.today,'每日负重训练量','volume')+ '<p class="fx-note">按实际完成组数统计。灰点表示没有已完成记录，零值表示已练但无外部负重。</p>':none('本月暂无已完成训练','记录实际完成的动作后，每日训练量会出现在这里。')))
      +section('动作重量变化','公斤',controls+strengthText+(peak?chart(days,exercise,pref.selected,ctx.state.today,'动作重量变化','strength')+estimateText:none('本月暂无可绘制重量',isEstimate?'完成一至十次的负重训练后，可查看依据次数估计的重量。':'保存这个动作的负重训练后，可以按天查看。')))
      +'</div>';
  }
  function training(ctx){
    const s=ctx.state,key=trainingKey(ctx);
    if(key!==tabKey){tabKey=key;trainingTab=ctx.viewMode==='goal'?'plans':'records'}
    const pref=diary(ctx),isPlan=trainingTab==='plans';
    const sorted=[...s.workouts].sort((a,b)=>b.date.localeCompare(a.date)||b.id-a.id);
    const byDay=groupDays(sorted),days=monthDays(pref.selected);
    const today=byDay.get(s.today)||[],completedToday=today.filter(done);
    const summary=stats([['今日实做动作',completedToday.length,'项'],['实际完成组数',totalSets(completedToday),'组'],['实际训练量',totalVolume(completedToday),'公斤']]);
    const nav='<div class="bt-tabs" aria-label="训练视图">'+[['records','训练日记'],['plans','训练计划']].map(([k,t])=>'<button type="button" data-bt-tab="'+k+'" aria-pressed="'+(trainingTab===k)+'">'+t+'</button>').join('')+'</div>';
    const head='<header class="fx-head"><div><div class="fx-kicker"><i></i>训练管理<span class="fx-mode-badge">'+(ctx.mode==='demo'?'演示数据':'个人档案')+'</span></div><h1>训练工作台</h1></div><div class="bt-head-actions">'+button('记录训练','library','primary','plus')+button('添加计划','plan-library','secondary','calendar')+importButton(isPlan?s.today:pref.selected,isPlan?'plan':'actual')+'<button type="button" class="fx-btn fx-secondary" data-action="next-training">下一练</button><button type="button" class="fx-btn fx-secondary" data-action="training-planner">训练分化与推荐</button></div></header>';
    const plans=sorted.filter(w=>!w.failed&&completed(w)<w.sets),todayPlans=plans.filter(w=>w.date===s.today).sort((a,b)=>a.id-b.id);
    const pending=plans.filter(w=>w.date!==s.today).sort((a,b)=>(a.date>=s.today?0:1)-(b.date>=s.today?0:1)||(a.date>=s.today?a.date.localeCompare(b.date):b.date.localeCompare(a.date)));
    const content=isPlan
      ? summary+section('今日计划','动作安排',todayPlans.length?exerciseRows(ctx,todayPlans):none('今天还没有待完成计划','可导入一段文字，或逐项添加动作。'),button('添加计划','plan-library','secondary','plus'))+section('其他日期的安排','按日期查看',pending.length?exerciseRows(ctx,pending,true):none('暂无其他待完成安排','添加计划时可以填写训练日期。'))
      : calendar(ctx,pref,days,byDay)+selectedDay(ctx,pref.selected,byDay.get(pref.selected)||[])+trends(ctx,pref,days,byDay);
    return '<div class="fx-page bt-page">'+head+nav+content+'</div>';
  }
  function render(route,node,ctx){
    if(route==='goals'){node.innerHTML='<div class="fx-page">'+section('运动目标','个人档案',textList(ctx.state.profile.goals)||none('尚未选择目标','选择一个或多个运动目标。'),button('管理目标','goal-settings','primary','plus'))+'</div>';$(node,'[data-bt]').onclick=()=>goals(ctx);return true}
    if(route!=='training')return false;
    node.innerHTML=training(ctx);
    const page=$(node,'.bt-page'),pref=diary(ctx);
    const redraw=selector=>{render(route,node,ctx);$(node,selector)?.focus({preventScroll:true})};
    function showDetails(){
      const details=$(node,'.bt-selected-day');
      details?.focus({preventScroll:true});
      details?.scrollIntoView({block:'start'});
    }
    page.addEventListener('change',event=>{
      const target=event.target;
      if(target.matches('[data-bt-month]')){
        pref.selected=target.value+'-01';
        redraw('[data-bt-month]');
      }else if(target.matches('[data-bt-strength-select]')){
        pref.exerciseId=Number(target.value);
        redraw('[data-bt-strength-select]');
      }else if(target.matches('[data-bt-strength-metric]')){
        pref.metric=target.value;
        redraw('[data-bt-strength-metric]');
      }
    });
    page.addEventListener('click',async e=>{
      const b=e.target.closest('button');
      if(!b)return;
      if(b.dataset.btTab){trainingTab=b.dataset.btTab;redraw('[data-bt-tab="'+trainingTab+'"]');return}
      if(b.hasAttribute('data-bt-calendar-today')){pref.selected=ctx.state.today;redraw('[data-bt-calendar-today]');return}
      if(b.hasAttribute('data-bt-show-day')){showDetails();return}
      if(b.dataset.btMonthShift){
        const month=offsetMonth(pref.selected,Number(b.dataset.btMonthShift));
        const day=Math.min(dayNumber(pref.selected),monthDays(month).length);
        pref.selected=offsetDays(month,day-1);
        redraw('[data-bt-month-shift="'+b.dataset.btMonthShift+'"]');return;
      }
      const dateControl=['day','week-day','chart-day'].find(k=>b.hasAttribute('data-bt-'+k));
      if(dateControl){
        pref.selected=b.getAttribute('data-bt-'+dateControl);
        const plot=b.closest('[data-bt-plot]')?.dataset.btPlot;
        redraw((plot?'[data-bt-plot="'+plot+'"] ':'')+'[data-bt-'+dateControl+'="'+pref.selected+'"]');
        if(dateControl==='week-day')showDetails();
        return;
      }
      const a=b.dataset.bt,id=b.dataset.id;
      if(a==='day-library'){exerciseBrowser({...ctx,entryDate:id});return}
      if(a==='complete'){
        b.disabled=true;
        try{await api(ctx,'workouts/'+Number(id),'PUT',{done:true});await ctx.refresh();ctx.toast?.('动作已完成，可查看当日复盘')}
        catch(err){b.disabled=false;ctx.toast?.(err.message)}
        return;
      }
      if(a)open(a,ctx,id);
    });
    return true;
  }
  async function serviceSettings(ctx){
    const m=dialog('模型服务','照片识别与训练复盘',loading);
    try{
      const conf=await api(ctx,'model');
      if(!m.d.isConnected)return;
      m.body.innerHTML='<p class="fx-note">使用支持对话补全的服务。照片识别需要支持图片输入的模型。两项可单独配置。</p>'+
        '<form novalidate class="fx-form">'+
        field('服务基础地址','baseUrl',conf.baseUrl||'',{required:true,placeholder:'填写服务商提供的基础地址'})+
        field('文字模型','model',conf.model||'',{placeholder:'用于训练复盘，选填'})+
        field('图像模型','visionModel',conf.visionModel||'',{placeholder:'用于饮食照片识别，选填'})+
        field(conf.hasKey?'服务密钥（已保存，留空保留）':'服务密钥','apiKey','',{type:'password',autocomplete:'off'})+
        '<p class="fx-note">密钥保存在本机。更换服务地址后请重新输入密钥。保存配置不会发出请求。</p>'+
        submit('保存服务设置')+'</form><div class="bt-divider"></div><div data-test-config></div>';
      const form=$(m.body,'form');
      function display(current){
        const slot=$(m.body,'[data-test-config]');
        const test=current.configured?button('测试文字服务','test-service'):'';
        const remove=current.baseUrl?button('移除服务','remove-service'):'';
        const image=current.visionConfigured?'已配置图像模型。选中照片后可按次确认识别。':'尚未配置图像模型。';
        slot.innerHTML='<p class="fx-note">'+(current.configured?'已配置文字模型。':'训练复盘使用本地结果。')+' '+image+'</p>'+
          '<div class="bt-inline">'+test+remove+'</div><div data-test-action></div>';
        const actions=$(slot,'[data-test-action]');
        const testButton=$(slot,'[data-bt=test-service]');
        const removeButton=$(slot,'[data-bt=remove-service]');
        if(testButton)testButton.onclick=()=>{
          actions.innerHTML='<div class="bt-consent"><b>确认发送测试请求</b><p>将向 '+esc(current.baseUrl)+' 的 '+esc(current.model)+
            ' 发送一条测试消息。服务商可能计费。</p>'+button('确认发送测试','confirm-test','primary')+'</div>';
          $(actions,'button').onclick=watch(m,async()=>{
            const result=await api(ctx,'model/test','POST',{confirm:true,baseUrl:current.baseUrl,model:current.model});
            actions.innerHTML='<p class="fx-note" role="status">'+esc(result.message||'服务连接成功。')+'</p>';
          });
        };
        if(removeButton)removeButton.onclick=()=>{
          actions.innerHTML='<div class="bt-consent"><p>移除后，本档案保存的模型配置和密钥将被清除。</p>'+
            button('确认移除','confirm-clear','danger')+'</div>';
          $(actions,'button').onclick=watch(m,async()=>{
            await api(ctx,'model','DELETE');await finishSave(ctx,m,'服务配置已移除');
          });
        };
      }
      display(conf);
      onSubmit(m,form,async values=>{
        const settings={baseUrl:values.baseUrl.trim(),model:values.model.trim(),visionModel:values.visionModel.trim()};
        if(values.apiKey)settings.apiKey=values.apiKey;
        const updated=await api(ctx,'model','PUT',settings);
        form.elements.apiKey.value='';
        form.elements.apiKey.closest('label').querySelector('span').textContent=updated.hasKey?'服务密钥（已保存，留空保留）':'服务密钥';
        display(updated);await ctx.refresh();ctx.toast?.('模型服务已保存');
      });
    }catch(error){if(m.d.isConnected){m.body.innerHTML='';m.error(error.message)}}
  }
  async function review(ctx,when){
    const day=typeof when==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(when)?when:ctx.state.today;
    const m=dialog('训练后复盘',short(day)+' · 本地分析',loading,true);
    try{
      const r=await api(ctx,'review?date='+encodeURIComponent(day));if(!m.d.isConnected)return;
      const logged=ctx.state.workouts.some(w=>w.date===day&&done(w));
      const comps=list(r.comparisons);
      m.body.innerHTML='<div class="bt-review-lead"><span class="bt-ex-icon">'+icon('spark',22)+'</span><div><small>当日回顾</small><h3>'+esc(r.title||'训练回顾')+'</h3></div></div>'+textList(r.items)+(comps.length?'<div><h3>与上次同动作比较</h3><div class="bt-comparisons">'+comps.map(x=>'<div><strong>'+esc(x.name)+'</strong><small>'+esc(x.text)+'</small></div>').join('')+'</div></div>':'')+(logged?'<div class="bt-divider"></div><div class="bt-service-panel"><h3>进一步解读</h3><p class="fx-note">可选用自己的文字模型。先预览将发送的摘要，再决定是否发送。</p><div class="bt-inline">'+button('预览发送内容','review-preview','secondary','chat')+button('模型服务设置','service-settings')+'</div><div data-preview></div></div>':'<div class="fx-form-foot">'+button('记录训练','library','primary','plus')+'</div>');
      const settings=$(m.body,'[data-bt=service-settings]');if(settings)settings.onclick=()=>serviceSettings(ctx);const lib=$(m.body,'[data-bt=library]');if(lib)lib.onclick=()=>exerciseBrowser(ctx);
      const preview=$(m.body,'[data-bt=review-preview]');if(preview)preview.onclick=watch(m,async()=>{
        const conf=await api(ctx,'model');if(!m.d.isConnected)return;const out=$(m.body,'[data-preview]');
        if(!conf.configured){out.innerHTML='<p class="bt-consent">还没有配置文字模型。可在服务设置里添加，也可继续使用上面的本地复盘。</p>';return}
        const fresh=await api(ctx,'review?date='+encodeURIComponent(day));if(!m.d.isConnected)return;const dest=fresh.destination||conf;if(!dest.configured){out.innerHTML='<p class="fx-note">接收服务已经改变，请重新配置后预览。</p>';return}
        out.innerHTML='<div class="bt-consent"><b>本次向外部服务发送训练摘要</b><p>接收地址：'+esc(dest.baseUrl)+'<br>模型：'+esc(dest.model)+'<br>用途：生成本次训练的文字解读。服务商可能计费。</p><pre>'+esc(fresh.outboundSummary)+'</pre><p>只有点下确认按钮才会发送。照片、视频和密钥不会包含在摘要中。</p>'+button('确认发送本次摘要','confirm-send','primary')+'</div>';
        $(out,'button').onclick=watch(m,async()=>{const v=await api(ctx,'review/generate?date='+encodeURIComponent(day),'POST',{confirm:true,previewToken:fresh.previewToken});if(!m.d.isConnected)return;out.innerHTML='<div class="bt-consent"><b>模型解读</b><p class="bt-model-text">'+esc(v.text)+'</p><small>仅供训练回顾参考，未修改计划或记录。</small></div>'});
      });
    }catch(e){if(m.d.isConnected){m.body.innerHTML='';m.error(e.message)}}
  }
  function recommendations(ctx){return '<div data-bt-recommend class="fx-page bt-recommend" role="region" aria-label="能量和动作推荐">'+loading+'</div>'}
  async function bindRecommendations(node,ctx){
    const host=$(node,'[data-bt-recommend]');if(!host)return;
    try{
      const plan=await api(ctx,'plan?date='+encodeURIComponent(ctx.state.today));if(!host.isConnected)return;
      const daily=plan.energyTarget,ws=list(plan.workouts),current=ctx.state.profile.energyTarget;
      const byDay=new Map();ws.forEach((w,i)=>{if(!byDay.has(w.date))byDay.set(w.date,[]);byDay.get(w.date).push([w,i])});
      const energy=daily!=null?'<div class="bt-energy-value">'+fmt(daily,0)+' <span>千卡／天</span></div><p class="fx-note">当前生效目标 '+fmt(current,0)+' 千卡／天</p><p class="bt-reason">'+esc(plan.reason)+'</p>'+button(current===daily?'已是当前目标':'采用能量目标','accept-energy',current===daily?'secondary':'primary','check'):'<p class="bt-reason">'+esc(plan.reason||'暂无法估算。')+'</p>'+(plan.missing?.length?'<p class="fx-note">待补充：'+esc(plan.missing.join('、'))+'</p>':'')+'<div class="bt-inline">'+button('编辑档案','profile')+button('管理目标','goal-settings')+'</div>';
      const exists=w=>ctx.state.workouts.some(o=>o.date===w.date&&o.exerciseId===w.exerciseId);
      const days=ws.length?'<p class="fx-note">勾选希望加入的动作后保存。已有安排会保留，采纳后仍可调整组数、次数和负重。</p>'+[...byDay].map(([date,pairs])=>'<div class="bt-plan-day"><h3>'+short(date)+'</h3>'+pairs.map(([w,i])=>'<label class="bt-plan-row"><input type="checkbox" data-plan-index="'+i+'" '+(exists(w)?'disabled':'')+'>'+motion(w)+'<span><b>'+esc(w.name)+(exists(w)?' <small>已安排</small>':'')+'</b><small>'+fmt(w.sets)+' 组 × '+fmt(w.reps)+' 次 · '+(w.minutes?fmt(w.minutes)+' 分钟':fmt(w.weight)+' 公斤')+'</small><small>'+esc(w.reason)+'</small></span></label>').join('')+'</div>').join('')+'<div class="bt-inline">'+button('选择全部可用动作','select-drafts')+button('加入训练计划','accept-workouts','primary','check')+'</div>':none('暂无动作草案','请检查主要目标、每周训练天数及可用器材。');
      host.innerHTML=section('建议每日能量','饮食规划',energy)+section('未来七天的动作安排','训练规划',days,button('自行添加','plan-library','secondary','plus'))+(plan.notes?.length?'<details class="fx-details"><summary>查看推荐依据和适用范围</summary>'+textList(plan.notes)+'</details>':'')+'<p class="fx-note" data-plan-status role="status"></p>';
      const acc=$(host,'[data-bt=accept-energy]');if(acc&&current===daily)acc.disabled=true;
      const cboxes=[...host.querySelectorAll('[data-plan-index]:not(:disabled)')],as=$(host,'[data-bt=accept-workouts]'),sa=$(host,'[data-bt=select-drafts]');
      const sync=()=>{if(as){const n=cboxes.filter(c=>c.checked).length;as.disabled=n===0;as.textContent=n?'加入训练计划（'+n+' 项）':'加入训练计划'}if(sa)sa.disabled=cboxes.length===0};
      cboxes.forEach(c=>c.onchange=sync);sync();
      host.addEventListener('click',async e=>{const b=e.target.closest('[data-bt]');if(!b||b.disabled)return;const k=b.dataset.bt;const status=$(host,'[data-plan-status]');status.textContent='';
        if(k==='select-drafts'){const next=!cboxes.every(c=>c.checked);cboxes.forEach(c=>c.checked=next);sync();return}
        if(k==='profile'){window.ByTimeFeatures?.open('profile',ctx);return}
        if(k==='goal-settings'||k==='plan-library'){open(k,ctx);return}
        if(k==='accept-workouts'||k==='accept-energy'){
          const controls=[...host.querySelectorAll('button:not(:disabled),input:not(:disabled)')];
          controls.forEach(control=>control.disabled=true);
          try{
            const data=k==='accept-energy'?{energyTarget:daily}:{workouts:cboxes.filter(c=>c.checked).map(c=>ws[Number(c.dataset.planIndex)])};
            const r=await api(ctx,'plan/apply','POST',{confirm:true,...data});
            await ctx.refresh();
            ctx.toast?.(k==='accept-energy'?'新的能量目标已生效':'已加入 '+fmt(r.created??data.workouts.length,0)+' 项训练安排');
          }catch(err){
            controls.forEach(control=>control.disabled=false);
            status.textContent=err.message;
          }
        }
      });
    }catch(e){if(host.isConnected){host.innerHTML='<p class="fx-note">'+esc(e.message)+'</p>'+button('重新读取推荐','retry-plan');$(host,'button').onclick=()=>bindRecommendations(node,ctx)}}
  }
  function open(action,ctx,id){
    if(!ctx?.state)return false;
    switch(action){
      case 'training':case 'workout':exerciseBrowser(ctx,ctx.viewMode==='goal'?'plan':'record');break;
      case 'library':exerciseBrowser(ctx,'record');break;
      case 'plan-library':exerciseBrowser(ctx,'plan');break;
      case 'goal-settings':goals(ctx);break;case 'review':review(ctx,id);break;case 'service-settings':serviceSettings(ctx);break;
      case 'edit-workout':{const w=ctx.state.workouts.find(x=>x.id===Number(id));const ex=w&&ctx.state.exercises.find(x=>x.id===w.exerciseId);if(ex)recordForm(ctx,ex,'record',w);break}
      case 'delete-workout':removeWorkout(ctx,Number(id));break;
      default:return false;
    }return true;
  }
  window.ByTimeTraining=Object.freeze({open,render,recommendations,bindRecommendations,close,selectDate});
})();
