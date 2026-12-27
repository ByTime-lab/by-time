(() => {
  'use strict';

  const periods = {day:'按日', week:'按周', year:'按年'};
  const labels = {nutrition:'饮食', training:'训练内容', pr:'个人纪录提升', load:'动作负重变化', weight:'体重变化', trend:'饮食与训练趋势'};
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = value => Number(value).toLocaleString('zh-CN', {maximumFractionDigits:2});
  const kg = value => fmt(value)+' 公斤';
  const kcal = value => fmt(value)+' 千卡';
  const dateOf = value => new Date(value+'T00:00:00Z');
  const dateKey = d => d.toISOString().slice(0,10);
  const dateLabel = value => value.replace(/^(\d{4})-(\d\d)-(\d\d)$/, (_,y,m,d) => y+'年'+Number(m)+'月'+Number(d)+'日');
  const query = (element, selector) => element.querySelector(selector);
  const fileName = (label, start, end, ext) => '步时-'+label+'-'+start+(start===end?'':'至'+end)+'.'+ext;
  const chosen = d => [...d.querySelectorAll('[name=include]:checked:not(:disabled)')].map(e => e.value);
  const btn = (label, attr, primary=false) => '<button type="button" '+attr+' class="fx-btn fx-'+(primary?'primary':'secondary')+'">'+label+'</button>';
  const dateInput = (label, name, value, today) => '<label class="fx-field"><span>'+label+'</span><input type="date" name="'+name+'" value="'+esc(value)+'" min="1900-01-01" max="'+esc(today)+'" required></label>';
  const checkboxes = (values, defaults) => values.map(key => '<label><input type="checkbox" name="include" value="'+key+'" '+(defaults.includes(key)?'checked':'')+'><span>'+labels[key]+'</span></label>').join('');
  const variableDate = (value, fallback) => /^\d{4}-\d\d-\d\d$/.test(value) ? value : fallback;
  let active = null;
  let dialogId = 0;

  function box(title, contents) {
    active?.close();
    const previouslyFocused = document.activeElement;
    const dialog = document.createElement('dialog');
    const id = 'bs-heading-'+(++dialogId);
    dialog.className = 'bs-dialog fx-dialog';
    dialog.setAttribute('aria-labelledby',id);
    dialog.innerHTML = '<div class="fx-sheet"><header class="fx-dialog-head"><h2 id="'+id+'">'+title+'</h2>'+btn('关闭','data-close')+'</header>'+contents+'</div>';
    active = {dialog, close(){
      if (!dialog.isConnected) return;
      if (dialog.open) dialog.close();
      dialog.remove();
      document.documentElement.classList.remove('fx-modal-open');
      active = null;
      if (previouslyFocused?.isConnected) previouslyFocused.focus({preventScroll:true});
    }};
    const close=active.close;
    query(dialog,'[data-close]').onclick = close;
    dialog.addEventListener('cancel', e => {e.preventDefault(); close()});
    dialog.addEventListener('click', e => {if(e.target===dialog) close()});
    document.body.append(dialog);
    document.documentElement.classList.add('fx-modal-open');
    dialog.showModal();
    return dialog;
  }

  function bounds(period, date) {
    if(period==='year') return [date.slice(0,4)+'-01-01', date.slice(0,4)+'-12-31'];
    if(period==='week') {
      const from=dateOf(date);
      from.setUTCDate(from.getUTCDate()-(from.getUTCDay()+6)%7);
      const to=new Date(from);
      to.setUTCDate(from.getUTCDate()+6);
      return [dateKey(from),dateKey(to)];
    }
    return [date,date];
  }

  const load = (ctx, start, end, period, fields=null) => ctx.api('report?'+new URLSearchParams({from:start,to:end,bucket:period,...(fields?{view:'card',fields:fields.join(',')}:{})}));
  const operations = (w, planned=false) => {
    const count=planned?w.sets:w.actualSets;
    const phase={warmup:'热身 ',mobility:'活动度 '}[w.phase]||'';
    const reps=w.measure==='seconds'||w.measure==='activity'?'':' × '+w.reps+' 次'+(w.perSide?'／侧':'');
    const duration=w.durationSeconds?(w.measure==='seconds'?' × ':'，每组 ')+fmt(w.durationSeconds)+' 秒':
      (w.minutes&&(planned||w.actualSets===w.sets)?'，'+fmt(w.minutes)+' 分钟':'');
    return phase+count+' 组'+reps+duration+(w.distanceMeters?'，每组 '+fmt(w.distanceMeters)+' 米':'')+
      (w.weight?'，'+kg(w.weight):'')+(w.rest!=null?'，组间休息 '+fmt(w.rest)+' 秒':'');
  };
  const mealEnergy = m => m.kcal==null?'能量未填':kcal(m.kcal)+(m.known?'':'（部分已算）');

  function download(blob,name) {
    const url=URL.createObjectURL(blob);
    const link=document.createElement('a');
    link.href=url;
    link.download=name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1200);
  }

  const output='<div class="bs-result"><p class="bs-feedback" role="status"></p><article class="bs-card" aria-label="分享卡预览" hidden></article></div>'+
    '<div class="bs-actions">'+btn('保存图片','data-share-download disabled',true)+btn('复制文字','data-share-copy disabled')+
    '<span class="bs-info" role="status"></span><textarea hidden readonly aria-label="分享短文"></textarea></div>';
  const credit='<label class="bs-credit"><input type="checkbox" data-public-link>附公开项目链接</label>';
  function publisher(d,ctx){
    const article=query(d,'.bs-card'),feedback=query(d,'.bs-feedback'),note=query(d,'.bs-info');
    const save=query(d,'[data-share-download]'),copy=query(d,'[data-share-copy]'),fallback=query(d,'textarea');
    let file,text,sequence=0,expired=false;
    const live=()=>!expired&&d.open&&d.isConnected&&ctx.isCurrent?.()!==false;
    function clear(message=''){
      sequence++;file=text=null;
      fallback.hidden=article.hidden=save.disabled=copy.disabled=true;
      fallback.value=note.textContent='';
      article.replaceChildren();feedback.textContent=expired?'记录有变动，请关闭后重新选择。':message;
    }
    const project=()=>query(d,'[data-public-link]').checked;
    async function draw(render){
      clear();
      if(!live())return;
      const n=sequence;
      try{
        const result=render(project());
        if(!result)return clear('所选内容暂无可展示的记录。');
        const {canvas,description}=result;
        article.replaceChildren(canvas,description);article.hidden=false;
        const draft='BT '+result.text+(project()?'\nhttps://github.com/ByTime-lab/by-time':'');
        const image=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
        if(!live()||n!==sequence)return;
        if(!image)throw Error();
        file=image;text=draft;save.disabled=copy.disabled=false;
      }catch{if(n===sequence)clear('暂时无法生成卡片，请重新选择。')}
    }
    save.onclick=()=>{if(file&&live())download(file,'步时-分享卡.png')};
    copy.onclick=async()=>{
      if(!text||!live())return;
      const n=sequence;
      try{
        await navigator.clipboard.writeText(text);
        if(live()&&n===sequence)note.textContent='已复制所选内容';
      }catch{
        if(!live()||n!==sequence)return;
        fallback.value=text;fallback.hidden=false;fallback.select();
        note.textContent='请手动复制下方文字';
      }
    };
    const changed=()=>{expired=true;clear()};
    window.addEventListener('bytime-diary-update',changed);
    d.addEventListener('close',()=>{window.removeEventListener('bytime-diary-update',changed);clear()},{once:true});
    return {clear,draw};
  }

  function open(context,{period='day',date=context.state.today}={}) {
    date=variableDate(date,context.state.today);
    const defaults=['training'];
    const d=box('制作分享卡','<div class="bs-studio"><div class="bs-options"><div class="bs-fields"><label class="fx-field"><span>范围</span><select name="share-period">'+
      Object.entries(periods).map(([k,v])=>'<option value="'+k+'" '+(k===period?'selected':'')+'>'+v+'</option>').join('')+'</select></label>'+
      dateInput('日期','share-date',date,context.state.today)+'</div><fieldset class="bs-toggles"><legend>卡片内容</legend>'+
      checkboxes(Object.keys(labels),defaults)+'</fieldset>'+credit+'<details class="bs-picks" hidden><summary>展示动作</summary><div></div></details>'+
      '<div class="bs-gallery">'+btn('饮食照片','data-share-photo="meal"')+btn('健身照片','data-share-photo="fitness"')+'</div></div>'+
      output+'</div>');
    d.classList.add('bs-share');
    const p=query(d,'[name=share-period]'),anchor=query(d,'[name=share-date]'),art=publisher(d,context);
    const trend=query(d,'[value=trend]');
    const picker=query(d,'.bs-picks');
    let report,sequence=0,ids=new Set(),selectedIds=null;
    function refreshChoices(){
      picker.hidden=!report||!chosen(d).some(k=>['training','load','pr','trend'].includes(k))||report.movements.length<1;
      query(picker,'summary').textContent='展示动作　'+ids.size+' / '+(report?.movements.length||0)+' 项';
      picker.querySelectorAll('input').forEach(el=>{el.disabled=!el.checked&&ids.size>=6});
    }
    function choices(){
      // Once the user narrows the selection, changing dates must not
      // reintroduce a hidden exercise or add newly observed movements.
      const available=report.movements.map(m=>m.exerciseId);
      ids=new Set(selectedIds?available.filter(id=>selectedIds.has(id)):available.slice(0,6));
      picker.open=false;
      query(picker,'div').innerHTML='<small>最多六项，只统计选中的动作。</small>'+report.movements.map(m=>
        '<label><input type="checkbox" value="'+m.exerciseId+'" '+(ids.has(m.exerciseId)?'checked':'')+'><span>'+esc(m.name)+'</span></label>').join('');
      refreshChoices();
    }
    picker.onchange=event=>{
      const id=Number(event.target.value);
      if(event.target.checked)ids.add(id);else ids.delete(id);
      selectedIds=new Set(ids);
      paint();
    };
    function paint(){
      if(!report)return;
      refreshChoices();
      const selection=chosen(d);
      if(!selection.length)return art.clear('请选择至少一项卡片内容。');
      if(selection.includes('training')&&report.movements.length&&!ids.size){
        picker.open=true;
        return art.clear('请为这个日期选择要展示的动作。');
      }
      return art.draw(link=>window.ByTimeShareCard.make(report,selection,p.value,ids,link));
    }
    async function prepare(){
      const current=++sequence;
      trend.disabled=trend.closest('label').hidden=p.value==='day';
      report=null;
      picker.hidden=true;
      art.clear('正在读取记录…');
      if(!anchor.validity.valid) return art.clear('请选择有效的日期。');
      try {
        const [start,end]=bounds(p.value,anchor.value);
        const fields=chosen(d);
        if(!fields.length)return art.clear('请选择至少一项卡片内容。');
        const result=await load(context,start,end,p.value,fields);
        if(!d.isConnected||current!==sequence) return;
        if(result.mode!==context.mode||result.start!==start||result.end!==end)throw Error();
        // Older servers return the full notebook for unknown query options.
        // Never render that response as a minimized card.
        if(!Array.isArray(result.cardFields)||JSON.stringify(result.cardFields)!==JSON.stringify(fields.sort())||
          result.days.some(day=>!Number.isInteger(day.meals)))
          return art.clear('请更新步时服务后再制作分享卡。');
        report=result;
        choices();
        await paint();
      }catch(e){if(d.isConnected&&current===sequence) art.clear('无法读取所选记录，请重试。')}
    }
    anchor.oninput=()=>{sequence++;report=null;picker.hidden=true;art.clear('请确认日期。')};
    p.onchange=anchor.onchange=prepare;
    query(d,'.bs-toggles').onchange=prepare;
    query(d,'[data-public-link]').onchange=paint;
    d.querySelectorAll('[data-share-photo]').forEach(button => {
      button.onclick = () => {
        const [from, to] = bounds(p.value, anchor.validity.valid ? anchor.value : context.state.today);
        active?.close();
        window.ByTimePhotoGallery.open(context, button.dataset.sharePhoto, {from, to});
      };
    });
    prepare();
  }

  function compare(context,source){
    const previous=source.previous;
    const flags=[['movement','动作名称'],['icon','动作图标'],...(previous?[['comparison','与上次对比']]:[])];
    const d=box('分享这一组','<div class="bs-studio"><div class="bs-options"><p class="bs-range">'+
      dateLabel(source.date)+'</p><fieldset class="bs-toggles"><legend>展示内容</legend>'+
      flags.map(([key,label])=>'<label><input type="checkbox" name="include" value="'+key+'" checked>'+label+'</label>').join('')+
      '</fieldset>'+credit+'<p class="bs-note">仅显示选中的正式组。'+(previous?'上次取同动作、同次数的已知最高负重。':'没有可比记录。')+
      '</p></div>'+output+'</div>');
    d.classList.add('bs-share','bs-single');
    const art=publisher(d,context);
    const icon=query(d,'[value=icon]'),movement=query(d,'[value=movement]');
    function paint(){
      icon.disabled=!movement.checked;
      if(icon.disabled)icon.checked=false;
      art.draw(project=>window.ByTimeShareCard.comparison(source,chosen(d),project));
    }
    d.onchange=paint;
    paint();
  }

  function notebook(reports,selection) {
    const first=reports[0], last=reports.at(-1);
    const span=dateLabel(first.start)+(first.start===last.end?'':' 至 '+dateLabel(last.end));
    const blocks=reports.flatMap(r=>r.days).flatMap(d=>{
      const section=[];
      if(selection.includes('training')&&d.workouts.length){
        const actual=d.workouts.filter(w=>w.actualSets), failed=d.workouts.filter(w=>w.failed);
        const pending=d.workouts.filter(w=>w.actualSets<w.sets&&!w.failed);
        if(actual.length) section.push('训练记录',...actual.map(w=>w.name+'  '+operations(w)));
        if(failed.length) section.push('未完成的尝试',...failed.map(w=>w.name+'  '+operations(w,true)));
        if(pending.length) section.push('未完成的计划',...pending.map(w=>w.name+'  计划 '+operations(w,true)+'，已做 '+w.actualSets+' 组'));
      }
      if(selection.includes('nutrition')&&d.meals.length){
        if(section.length) section.push('');
        section.push('饮食记录');
        for(const m of d.meals){
          section.push(m.name+'  '+mealEnergy(m));
          section.push(...(m.dishes.length?m.dishes:['待补菜名']).map((name,i)=>{
            const grams=m.portions?.[i];
            return '  '+name+(grams!=null?'  '+fmt(grams)+' 克':'');
          }));
        }
      }
      return section.length?[dateLabel(d.date)+'\n'+'─'.repeat(12)+'\n'+section.join('\n')]:[];
    });
    return '步时 · '+(first.mode==='demo'?'演示':'')+'日志\n'+span+'\n\n'+(blocks.join('\n\n')||'所选日期没有对应的记录。')+'\n';
  }

  function exportDialog(context,{date=context.state.today}={}) {
    date=variableDate(date,context.state.today);
    const d=box('导出饮食与训练文本','<div class="bs-fields">'+dateInput('开始日期','range-start',date,context.state.today)+
      dateInput('结束日期','range-end',date,context.state.today)+'</div><fieldset class="bs-toggles"><legend>导出内容</legend>'+
      checkboxes(['nutrition','training'],['nutrition','training'])+'</fieldset><p class="bs-feedback" role="status"></p><label class="bs-preview-text"><span>文本预览</span>'+
      '<textarea readonly rows="12"></textarea></label><div class="bs-actions">'+btn('下载文本','data-text-download',true)+btn('复制文本','data-text-copy')+'</div>');
    const inputs=[...d.querySelectorAll('input[type=date]')], area=query(d,'textarea'), feedback=query(d,'.bs-feedback');
    const save=query(d,'[data-text-download]'), copy=query(d,'[data-text-copy]');
    let reports=[],sequence=0;
    function available(yes){save.disabled=copy.disabled=!yes}
    function paint(){
      const selected=chosen(d);
      available(selected.length>0&&reports.length>0);
      area.value=reports.length&&selected.length?notebook(reports,selected):'';
      if(reports.length) feedback.textContent=selected.length?'':'请选择要导出的内容。';
    }
    async function prepare(){
      const current=++sequence;
      const [from,to]=inputs.map(e=>e.value);
      reports=[];area.value='';available(false);
      if(inputs.some(e=>!e.validity.valid)||from>to){
        feedback.textContent='请选择有效的起止日期，结束日期须等于或晚于开始日期。';return;
      }
      feedback.textContent='正在整理所选日期的记录…';
      try{
        const collected=[];
        for(let start=from;start<=to;){
          const part=dateOf(start);
          part.setUTCDate(part.getUTCDate()+365);
          const end=dateKey(part)>to?to:dateKey(part);
          const result=await load(context,start,end,'day');
          if(!d.isConnected||current!==sequence) return;
          collected.push(result);
          const next=dateOf(end);
          next.setUTCDate(next.getUTCDate()+1);
          start=dateKey(next);
        }
        reports=collected;paint();
      }catch(e){if(d.isConnected&&current===sequence) feedback.textContent=e.message}
    }
    inputs.forEach(x=>x.onchange=prepare);
    query(d,'.bs-toggles').onchange=paint;
    save.onclick=()=>{
      if(!area.value) return;
      const contents=new Blob(['\ufeff',area.value.replaceAll('\n','\r\n')],{type:'text/plain;charset=utf-8'});
      download(contents,fileName('饮食训练日志',reports[0].start,reports.at(-1).end,'txt'));
    };
    copy.onclick=async()=>{
      try{await navigator.clipboard.writeText(area.value);feedback.textContent='已复制文本。'}
      catch{area.focus();area.select();feedback.textContent='已选中文本，可使用系统复制。'}
    };
    prepare();
  }

  window.ByTimeShare=Object.freeze({open,compare,exportDialog,close:()=>active?.close()});
})();
