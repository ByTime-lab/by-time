// The browser opens only on a user click. This module never reads a file,
// transfers media, or talks to a model. Reviewed rows return via the diary.
(() => {
  'use strict';
  const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const isMeal=r=>r.kind==='餐食照片';
  const slots=['早餐','午餐','晚餐','加餐','其他'];
  const macros=[['kcal','热量（千卡）',30000],['protein','蛋白质（克）',2000],['carbs','碳水（克）',5000],
    ['fat','脂肪（克）',2000],['fiber','膳食纤维（克）',1000]];
  const ok='确认记入',keep='仅留分析',release='同步已记餐食';
  const post=window.ByTimeReviews.post;
  const select=(k,label,values,current)=>'<label>'+label+'<select name="'+k+'">'+values.map(x=>
    '<option '+(current===x?'selected':'')+'>'+esc(x)+'</option>').join('')+'</select></label>';
  const number=(key,label,v,max,min=0,required=false,step=.01)=>'<label>'+esc(label)+
    '<input type="number" name="'+key+'" value="'+esc(v)+'" min="'+min+'" max="'+max+'" step="'+step+
    '" inputmode="'+(step===1?'numeric':'decimal')+'" placeholder="未知"'+(required?' required':'')+'></label>';
  const textField=(key,label,v)=>'<label>'+label+'<input type="text" maxlength="60" required name="'+key+'" value="'+esc(v)+'"></label>';
  const btn=(key,text,cls='')=>'<button type="button" '+key+' class="'+cls+'">'+text+'</button>';
  const title=r=>isMeal(r)?r.slot+' · '+(r.description||r.items.map(x=>x.name).join('、')):
    r.kind==='动作视频'?r.name+' · '+r.reps.length+' 次':[...new Set(r.moves.map(w=>w.name))].join('、');
  const tools=(d,t,content,cls='',id='')=>btn((id?'data-ra-id="'+esc(id)+'" ':'')+'data-action="day-reviews" data-rv-section="'+(t?'work':'meal')+'" data-rv-date="'+d+'"',content,cls);

  function home(state){
    const pending=state.pendingReviews;
    if(state.mode!=='personal'||!pending||(!pending.meal&&!pending.work))return '';
    const buttons=[false,true].map(t=>{
      const count=t?pending.work:pending.meal;
      return count?tools(state.selectedDate,t,(t?'训练':'餐食')+' '+count+' 份　›'):'';
    }).join('');
    return '<div class="ra-home" data-ra-today><strong>今日待核对</strong>'+buttons+'<small>尚未计入</small></div>';
  }
  function cards(host,data,training){
    if(!host)return;
    const rows=data.items.filter(x=>isMeal(x)!==training&&x.state==='待确认');
    host.hidden=!rows.length;
    host.innerHTML=rows.slice(0,3).map(r=>{
      const info=isMeal(r)?window.ByTimeReviews.nutrients(r.totals):
        '<span class="ra-sample">'+r.moves.slice(0,3).map(w=>esc(w.name)+'　'+(w.kg!=null?w.kg+' 公斤 · ':'')+w.sets+' 组'+
          (w.reps?' × '+w.reps+' 次':'')+(w.rpe?' · 强度 '+w.rpe:'')).join('<br>')+'</span>';
      return tools(data.date,training,'<span><small>待核对 · 未计入</small><b>'+esc(title(r))+'</b></span>'+info+
        '<span class="ra-forward">核对 ›</span>','ra-card',r.id);
    }).join('')+(rows.length>3?tools(data.date,training,'共 '+rows.length+' 份待核对　›','ra-more'):'');
  }

  function instruction(kind,day,context=''){
    const ask={
      '餐食照片':'按我提供的材料拆解这餐，菜名和餐次分开，列出食材、生熟重、可食克数和估算依据。先查步时食物库，优先用匹配食材计算。没有可靠匹配才填整餐估值，分别给热量（千卡）、蛋白质、碳水、脂肪和可得的膳食纤维（克）。两种算法不要叠加。缺失项留空，问我关键的缺失信息。',
      '力量训练':'按动作、训练阶段和重量拆组。填写总组数、实际完成组数、次数、公斤、休息秒数和主观强度。热身动作单列，失败尝试分开，计划不能当成实绩。若当前工具允许填写动作说明字段 description，每个动作写一句要领。否则将要领写在分析摘要里，不加额外字段或私人备注。',
      '动作视频':'逐次列出可辨的下放起点、最低点、推起起点（有停顿时）和结束秒数。写出机位、证据、动作讲解和看不清的部分。只依据可见片段或我提供的标点，不能从时间点推断姿势、重量或主观强度。若我明确提供实际训练内容，另存训练草稿并附动作说明，没有材料先问我。'
    };
    return '@步时 请分析 '+day+' 的'+kind+'。'+ask[kind]+(context?'我提供的参考信息为 '+context+'。':'')+
      '先用 bytime_history 和 bytime_analyses 核对当天，重复的内容只关联已有记录。用 bytime_save_analysis 保存结构化分析，返回日期和摘要，暂不记入日记。不要保存图片、视频、链接、身份信息或猜测的数字。';
  }
  function resetPrompt(host){
    host.querySelector('[data-ra-prompt]').value='';
    host.querySelector('[data-ra-prompt]').hidden=true;
    host.querySelector('[data-ra-note]').textContent='';
  }
  async function copy(host,kind,date,extra=''){
    const value=instruction(kind,date,extra),field=host.querySelector('[data-ra-prompt]');
    resetPrompt(host);
    try{
      await navigator.clipboard.writeText(value);
      host.querySelector('[data-ra-note]').textContent='已复制。打开对话，选择步时并粘贴。';
    }catch{
      field.value=value;field.hidden=false;field.select();
      host.querySelector('[data-ra-note]').textContent='请手动复制下方文字。';
    }
  }
  function promptBox(){
    return '<p class="br-sub" role="status" data-ra-note></p><textarea hidden readonly rows="4" aria-label="分析指令" data-ra-prompt></textarea>';
  }
  function launcher(m,ctx,date,kind){
    const el=document.createElement('div');
    el.className='ra-start';
    el.innerHTML='<div class="br-row"><b>发起分析</b>'+btn('data-ra-chat','打开对话 ↗')+'</div>'+
      '<div class="ra-choices">'+(kind==='work'?
        ['力量训练','动作视频'].map(x=>btn('data-ra-kind="'+x+'"','复制'+x+'指令')).join(''):
        select('slot','餐次',['待确定',...slots],'待确定')+btn('data-ra-kind="餐食照片"','复制餐食分析指令'))+'</div>'+
      '<p class="br-sub">在对话中选择步时，粘贴指令并提供材料。分析保存后会按日期返回，桌面端不发送原图或视频。</p>'+promptBox();
    el.onclick=async e=>{
      const b=e.target.closest('button');
      if(!b)return;
      m.error('');
      if(b.hasAttribute('data-ra-chat')){
        try{
          if(window.pywebview?.api?.open_assistant){
            if(!await window.pywebview.api.open_assistant())throw Error();
          }else window.open('https://chatgpt.com/','_blank','noopener,noreferrer');
        }catch{m.error('请在已登录的浏览器中打开对话。')}
        return;
      }
      if(!date.value||!date.reportValidity())return;
      const slot=el.querySelector('select')?.value;
      await copy(el,b.dataset.raKind,date.value,slot&&slot!=='待确定'?slot:'');
    };
    el.onchange=()=>resetPrompt(el);
    return el;
  }
  // Opt-in clipboard handoff of a typed dish candidate or checked time
  // markers, never image pixels, video objects, file names, paths or EXIF.
  function localPrompt(host,kind,context){
    const el=document.createElement('div');
    el.className='ra-local';
    el.innerHTML='<details><summary>让对话助手继续分析</summary><small>仅复制下方文字。粘贴前请核对，原片留在本机。</small>'+
      '<p class="br-sub" data-ra-context></p>'+btn('data-ra-copy','复制分析指令','br-link')+promptBox()+'</details>';
    host.append(el);
    const refresh=()=>{
      resetPrompt(el);
      const data=context();
      el.querySelector('[data-ra-context]').textContent=[data.date,data.text].filter(Boolean).join(' · ');
      return data;
    };
    el.querySelector('details').ontoggle=refresh;
    el.querySelector('[data-ra-copy]').onclick=()=>{
      const {date,text}=refresh();
      if(!date)return;
      void copy(el,kind,date,text);
    };
    return ()=>{if(el.querySelector('details').open)refresh()};
  }

  function controls(data,r){
    const pending=r.state==='待确认',meal=isMeal(r);
    if(r.kind==='动作视频'&&!r.detached&&!r.linked.length&&r.reps.length){
      const already=data.targets.work.find(w=>w.name===r.name);
      return already?'<small>已有同名动作，请关联对应记录。</small>':btn('data-ra-set','用可见次数填写一组','fx-btn fx-secondary');
    }
    if(r.source!=='diary'||!pending&&!(meal&&r.recordIds.length&&!r.linked.length&&r.totals))return '';
    const topic=meal?'meals':'training';
    if(!data.auto||!data.scopes.includes(topic)||data.changing)return '<p class="br-sub">请先同步「分析草稿与结果」和'+(meal?'餐食':'训练')+'。</p>';
    const waiting=data.decision?.review_id===r.id;
    if(waiting&&data.decision.state==='queued')return '<p class="ra-ok">正在等待私有日记确认…</p>';
    if(!data.canConfirm||meal&&!data.canRelease){
      if(!pending)return '<p class="br-sub">已记入私有日记。估算餐食需在「同步日记」中单独确认。</p>';
      return '<div class="ra-actions"><small>当前站点支持下载分析，确认记入请在对话中完成。</small>'+
        btn('data-ra-help','复制核对指令','fx-btn fx-secondary')+promptBox()+'</div>';
    }
    const collision=r.linked.length>0;
    return '<div class="ra-actions">'+(waiting?'<small>上次未生效，请重新核对当天记录。</small>':'')+
      (pending?btn('data-ra-decision="'+keep+'"','仅留分析'):'')+
      (!pending?btn('data-ra-decision="'+release+'"','同步这餐估值','fx-btn fx-primary'):
        btn('data-ra-decision="'+ok+'"',collision?'核对同日记录':'核对并填写','fx-btn fx-primary'))+'</div>';
  }
  function mealForm(r){
    return '<div class="ra-names">'+select('slot','餐次',slots,r.slot)+textField('description','菜品',r.description?.slice(0,60)||r.items.map(x=>x.name).join('、').slice(0,60))+'</div>'+
      (r.items.length?'<div class="ra-grid">'+r.items.map((x,i)=>number('g'+i,x.name+'（克）',x.grams,10000,.1,true)).join('')+
        (r.cookedGrams?number('portionGrams','实吃（克）',r.portionGrams,r.cookedGrams,.1,true):'')+'</div>':
        '<div class="ra-grid">'+macros.map(([k,l,max])=>number(k,l,r.totals?.[k],max,0,k==='kcal')).join('')+'</div>')+
      '<small>'+r.basis.map(esc).join(' · ')+(r.cookedGrams?' · 出锅 '+r.cookedGrams+' 克':'')+'</small>';
  }
  function workForm(r){
    return r.moves.map((w,i)=>'<fieldset data-ra-move><legend>动作 '+(i+1)+'</legend><div class="ra-names">'+
      select('phase','阶段',['热身','正式','活动度'],w.phase||'正式')+textField('name','动作',w.name)+'</div>'+
      (w.description?'<small>'+esc(w.description)+'</small>':'')+
      '<div class="ra-grid">'+number('kg','重量（公斤）',w.kg,1200)+number('sets','总组数',w.sets,100,1,true,1)+
      number('completedSets','完成组数',w.completedSets??(w.failed?0:w.sets),100,0,true,1)+
      (w.reps||!w.seconds&&!w.distanceM?number('reps','每组次数',w.reps,500,1,false,1):'')+
      number('rpe','主观强度',w.rpe,10,1)+(w.rpeMax!=null?number('rpeMax','强度上限',w.rpeMax,10,1):'')+
      (w.seconds?number('seconds','每组秒数',w.seconds,86400,.01,true):'')+
      (w.distanceM?number('distanceM','距离（米）',w.distanceM,200000,.01,true):'')+'</div>'+
      '<details><summary>休息与单侧</summary><div class="ra-grid">'+number('restSeconds','休息（秒）',w.restSeconds,3600,0,false,1)+
      number('rir','剩余次数',w.rir,10,0,false,1)+
      ['perSide','failed'].map(k=>'<label><input type="checkbox" name="'+k+'" '+(w[k]?'checked':'')+'>'+(k==='perSide'?'每侧':'未完成尝试')+'</label>').join('')+
      '</div></details></fieldset>').join('');
  }

  function edits(form,r){
    const kind=r.kind;
    if(!isMeal(r))return {kind,moves:[...form.querySelectorAll('fieldset')].map(el=>{
      const row={};
      for(const field of el.elements){
        if(field.type==='checkbox'){if(field.checked)row[field.name]=true}
        else if(field.value!=='')row[field.name]=field.type==='number'?field.valueAsNumber:field.value.trim();
      }
      return row;
    })};
    const data=new FormData(form),base={kind,slot:data.get('slot'),description:data.get('description').trim()};
    if(r.items.length)return {...base,grams:r.items.map((_,i)=>Number(data.get('g'+i))),
      ...(r.cookedGrams?{portionGrams:Number(data.get('portionGrams'))}:{})};
    return {...base,nutrients:Object.fromEntries(macros.filter(([k])=>data.get(k)!=='').map(([k])=>[k,Number(data.get(k))]))};
  }
  function prediction(p){
    if(p.totals){
      const after=macros.slice(0,4).map(([key,label])=>{
        const [name,unit]=label.slice(0,-1).split('（'),value=p.dayTotals[key];
        return '<span>'+name+' <b>'+(value==null?'未知':value+' '+unit)+'</b></span>';
      });
      return '<small>'+(p.plan?esc((p.plan.start?p.plan.start+' · ':'')+p.plan.name+'待办 · 按实吃完成'):'本餐合计')+'</small>'+window.ByTimeReviews.nutrients(p.totals)+
        '<div class="ra-after"><strong>计入后 · 本机当天合计</strong>'+after.join('')+'</div>';
    }
    if(p.completed==null)return '';
    return '<b>本次完成 '+p.completed+' 组 · 正式组 '+p.volume+' 公斤</b><small>'+
      (p.warm?'热身及活动度 '+p.warm+' 组 · ':'')+(p.unknownLoad?'有 '+p.unknownLoad+' 组负重未知':'仅计已完成负重组')+'</small>'+
      '<div class="ra-after"><strong>计入后 · 当天正式组 '+p.dayVolume+' 公斤</strong></div>';
  }
  function bind(box,data,r,ctx,m,load){
    const toSet=box.querySelector('[data-ra-set]');
    if(toSet)toSet.onclick=()=>{
      const aliases={'卧推':'平板卧推','杠铃卧推':'平板卧推','深蹲':'杠铃深蹲'};
      const x=ctx.state.exercises.find(w=>w.name===(aliases[r.name]||r.name))||ctx.state.exercises.find(w=>w.name===r.name);
      if(!x)return m.error('动作库中还没有此动作，请先在训练页添加。');
      if(data.targets.work.some(w=>w.name===x.name)||ctx.state.workouts.some(w=>w.date===data.date&&w.exerciseId===x.id))return m.error('当天已有同一动作，请在训练页核对对应组。');
      window.ByTimeWorkoutSets.open({...ctx,entryDate:data.date,observedReps:r.reps.length,
        videoSource:{id:r.id,source:r.source,date:data.date,revision:data.revision}},x);
    };
    const help=box.querySelector('[data-ra-help]');
    if(help)help.onclick=async()=>{
      const note=box.querySelector('[data-ra-note]'),field=box.querySelector('[data-ra-prompt]');
      const msg='请用步时查询 '+data.date+' 的'+r.kind+'待核对项，先读取当天日记与分析。请展示可选项和营养或组次，等我选中并确认后再记入一次，最后回读。';
      try{await navigator.clipboard.writeText(msg);note.textContent='已复制，请粘贴到已连接步时的对话。'}
      catch{field.hidden=false;field.value=msg;field.select();note.textContent='请手动复制下方文字。'}
    };
    for(const b of box.querySelectorAll('[data-ra-decision]'))b.onclick=()=>{
      if(m.body.querySelector('.ra-editor'))return;
      const decision=b.dataset.raDecision;
      const form=document.createElement('form');
      form.className='ra-editor';form.noValidate=true;
      form.innerHTML=(decision===ok?(isMeal(r)?mealForm(r):workForm(r)):'')+
        '<div data-ra-output aria-live="polite"></div><p class="br-sub">'+
        (decision===keep?'仅保留分析，不记入当天合计。':isMeal(r)?
          (decision===release?'不新增餐食。':'向步时私有日记确认这餐的菜品和营养。')+'只授权这台电脑接收本餐估值，不传原图。更改后需另行核对。':
          '将核对后的动作和组次参数发到步时私有日记，随后同步回本机。')+'</p>'+
        '<div class="ra-actions">'+btn('data-ra-cancel','取消')+'<button type="submit" class="fx-btn fx-primary" disabled>'+
        (decision===ok?'确认记入并同步':decision===keep?'确认仅留分析':'确认同步这餐')+'</button></div>';
      m.dialog.classList.remove('rv-reading');
      const date=m.body.querySelector('input[type=date]');
      date.disabled=true;
      box.classList.add('ra-active');
      box.append(form);
      const submit=form.querySelector('button[type=submit]'),output=form.querySelector('[data-ra-output]'),cancel=form.querySelector('[data-ra-cancel]');
      let snapshot,timer,sequence=0;
      const clear=()=>{clearTimeout(timer);sequence++;snapshot=null;submit.disabled=true};
      const close=()=>{
        clear();form.remove();box.classList.remove('ra-active');date.disabled=false;
        m.dialog.classList.add('rv-reading');m.error('');
      };
      cancel.onclick=close;
      const preview=async()=>{
        clear();
        const turn=sequence;
        const draft={date:data.date,id:r.id,decision,...(decision===ok?{edits:edits(form,r)}:{})};
        if(!form.checkValidity()){output.textContent='请检查名称、分量与数值范围。';return}
        try{
          const p=await post('review-preview',draft);
          if(turn!==sequence||!form.isConnected)return;
          output.innerHTML=prediction(p);
          if(decision===ok)submit.textContent=p.plan?'按实吃完成'+p.plan.name+'并同步':'确认记入并同步';
          snapshot={...draft,token:p.token,...(p.plan?{completeMenu:true}:{})};submit.disabled=false;
        }catch(err){if(sequence===turn)output.textContent=err.message}
      };
      form.oninput=()=>{
        clear();output.textContent='重新计算中…';timer=setTimeout(preview,200);
      };
      form.onsubmit=async e=>{
        e.preventDefault();
        if(!snapshot||submit.disabled)return;
        if(decision===ok&&JSON.stringify(snapshot.edits)!==JSON.stringify(edits(form,r)))return preview();
        const controls=[...form.elements];
        for(const control of controls)control.disabled=true;
        try{
          await post('review-confirm',{...snapshot,confirm:true});
          close();ctx.toast('已提交核对，收到回执后更新当天合计。');
          await load();
          if(window.pywebview?.api?.auto_diary)await window.ByTimeAutoDiary.sync().catch(()=>ctx.toast('确认已排队，连接恢复后重试。'));
        }catch(err){
          for(const control of controls)control.disabled=false;
          submit.disabled=true;m.error(err.message);
          await preview();
        }
      };
      void preview();
      box.scrollIntoView({block:'start'});
    };
  }
  window.ByTimeReviewAssistant=Object.freeze({home,cards,launcher,resetPrompt,controls,bind,localPrompt,instruction});
})();
