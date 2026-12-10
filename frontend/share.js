(() => {
  'use strict';

  const periods = {day:'按日', week:'按周', year:'按年'};
  const labels = {nutrition:'饮食', training:'训练内容', pr:'个人纪录提升', load:'动作负重变化', weight:'体重变化', trend:'饮食与训练趋势'};
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = value => Number(value).toLocaleString('zh-CN', {maximumFractionDigits:2});
  const kg = value => fmt(value)+' 公斤';
  const kcal = value => fmt(value)+' 千卡';
  const signed = value => value>0?'+'+fmt(value):value<0?'−'+fmt(Math.abs(value)):'0';
  const dateOf = value => new Date(value+'T00:00:00Z');
  const dateKey = d => d.toISOString().slice(0,10);
  const dateLabel = value => value.replace(/^(\d{4})-(\d\d)-(\d\d)$/, (_,y,m,d) => y+'年'+Number(m)+'月'+Number(d)+'日');
  const short = value => Number(value.slice(5,7))+'月'+(value.length===7?'':Number(value.slice(8,10))+'日');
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

  const load = (ctx, start, end, period) => ctx.api('report?'+new URLSearchParams({from:start,to:end,bucket:period}));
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

  function cardParts(report, selection, period) {
    const s=report.summary, w=report.weight, parts=[];
    if(selection.includes('training')) {
      const rows=period==='day'?report.days[0].workouts.filter(x=>x.actualSets>0).map(x=>x.name+' · '+operations(x)):
        report.movements.map(m=>m.name+' · '+m.count+' 条记录，共 '+m.sets+' 组');
      const shown=rows.slice(0,period==='day'?12:6);
      if(shown.length<rows.length) shown.push('另有 '+(rows.length-shown.length)+' 项，详见训练文本。');
      const summary=s.workoutCount?s.trainingDays+' 个训练日 · '+s.sets+' 组 · 负重训练量 '+kg(s.volume):'这段时间没有实际完成的训练。';
      parts.push({title:period==='day'?'训练内容':'常练动作',summary,rows:shown});
    }
    if(selection.includes('nutrition')) {
      const meals=period==='day'?report.days[0].meals:[];
      const rows=period==='day'?
        meals.slice(0,12).map(m=>m.name+' · '+(m.dishes.join('、')||'待补菜名')+' · '+mealEnergy(m)):
        report.dishes.slice(0,6).map(d=>d.name+' · 记录 '+d.count+' 次');
      if(rows.length<meals.length) rows.push('另有 '+(meals.length-rows.length)+' 餐，详见饮食文本。');
      const energy=s.energyDays?kcal(s.kcal)+(s.incompleteMeals?'（已知部分）':'（已记录）'):'未记录能量';
      parts.push({title:'饮食',summary:s.meals?s.mealDays+' 个记录日 · '+s.meals+' 餐 · '+energy:'这段时间没有饮食记录。',rows});
    }
    if(selection.includes('pr')) {
      const rows=report.improvements.slice(0,6).map(r=>r.name+' · '+kg(r.previous)+' → '+kg(r.weight)+'（+'+kg(r.delta)+'）');
      if(rows.length<report.improvements.length) rows.push('共有 '+report.improvements.length+' 个动作刷新历史负重。');
      parts.push({title:'个人纪录提升',summary:rows.length?'实际使用的最高负重与此前纪录对比。':'这段时间没有可确认的负重纪录提升。',rows});
    }
    if(selection.includes('load')) {
      const rows=report.loadChanges.slice(0,8).map(r=>r.name+' · '+kg(r.first)+' → '+kg(r.last)+'（'+signed(r.delta)+' 公斤）'+
        ' · '+dateLabel(r.firstDate)+' 至 '+dateLabel(r.lastDate));
      if(rows.length<report.loadChanges.length) rows.push('共有 '+report.loadChanges.length+' 个动作可对比。');
      parts.push({title:'动作负重变化',summary:rows.length?'比较同一动作两天实际使用的最高负重。':'没有两天的同一动作负重可供比较。',rows});
    }
    if(selection.includes('weight')){
      const summary=w.change==null?(w.count?'记录 '+kg(w.last)+' · '+short(w.lastDate):'这段时间没有体重记录。'):
        kg(w.first)+' → '+kg(w.last)+'（'+signed(w.change)+' 公斤）';
      parts.push({title:'体重变化',summary,rows:w.change==null?[]:[short(w.firstDate)+' 至 '+short(w.lastDate)+' · '+w.count+' 次记录']});
    }
    if(selection.includes('trend') && period!=='day') {
      const summary=period==='year'?'各月有数据日的已记能量均值与实际负重训练量。':'逐日对照已记能量与实际负重训练量。';
      const partial=report.trend.some(point=>point.partial)?'，浅绿柱包含营养未填全的餐食':'';
      parts.push({title:'饮食与训练趋势',summary,rows:['灰线表示缺少记录'+partial+'。'],chart:report.trend});
    }
    return parts;
  }

  function chartScales(points) {
    return [
      {key:'kcal',label:'饮食（千卡）',color:'#b1ef6b'},
      {key:'volume',label:'训练量（公斤）',color:'#81bddb'}
    ].map(series=>{
      const max=Math.max(0,...points.map(x=>x[series.key]||0));
      return {...series,max:max||1,legend:series.label+(max?' · 最高 '+fmt(max):'')};
    });
  }

  function chartPreview(points) {
    const data = chartScales(points).map(series => {
      const label = series.label+'。'+points.map(p=>short(p.date)+(p[series.key]==null?'无记录':' '+fmt(p[series.key]))).join('、');
      const bars = points.map(p=>{
        const value=p[series.key];
        const name=short(p.date)+(value==null?' · 无记录':' · '+fmt(value));
        const state=value==null?' data-missing':p.partial&&series.key==='kcal'?' data-partial':'';
        return '<span title="'+esc(name)+'"'+state+'><i style="height:'+(value==null?0:value/series.max*100)+'%"></i></span>';
      }).join('');
      return '<div><p>'+series.legend+'</p><div class="bs-bars" role="img" aria-label="'+esc(label)+'" style="--bs-bar:'+series.color+'">'+bars+'</div></div>';
    }).join('');
    return '<div class="bs-chart">'+data+'<div class="bs-chart-axis"><span>'+short(points[0].date)+'</span><span>'+short(points.at(-1).date)+'</span></div></div>';
  }

  function cardHead(report, period) {
    const title={day:'这一日',week:'这一周',year:'这一年'}[period]+'的运动与饮食';
    const sub=dateLabel(report.start)+(report.start===report.end?'':' 至 '+dateLabel(report.end));
    return {title,sub,brand:'步时'+(report.mode==='demo'?' · 演示数据':'')};
  }

  function preview(article, heading, parts) {
    article.innerHTML='<header><span>'+esc(heading.brand)+'</span><h3>'+heading.title+'</h3><p>'+heading.sub+'</p></header>'+
      parts.map(p=>'<section><h4>'+p.title+'</h4><p>'+esc(p.summary)+'</p>'+p.rows.map(r=>'<div class="bs-line">'+esc(r)+'</div>').join('')+(p.chart?chartPreview(p.chart):'')+'</section>').join('');
  }

  function wrap(ctx,text,width) {
    const lines=[];
    let line='';
    for(const char of text) {
      if(line&&ctx.measureText(line+char).width>width) {
        lines.push(line);
        line='';
      }
      line+=char;
    }
    return [...lines,line];
  }

  function canvasCard(heading,parts) {
    const canvas=document.createElement('canvas'), ctx=canvas.getContext('2d');
    const width=780,left=45,inner=width-2*left;
    const fontFamily='"Microsoft YaHei UI","Microsoft YaHei","PingFang SC",sans-serif';
    const queue=[];
    let y=72;
    const line=(text,size,color,weight=500,step=size*1.55)=>{
      const font=weight+' '+size+'px '+fontFamily;
      ctx.font=font;
      for(const part of wrap(ctx,text,inner)) {
        const baseline=y;
        queue.push(()=>{ctx.font=font;ctx.fillStyle=color;ctx.fillText(part,left,baseline)});
        y+=step;
      }
    };
    line(heading.brand,21,'#b1ef6b',700,52);
    line(heading.title,42,'#edf2e8',700,43);
    line(heading.sub,20,'#bdc6b7',500,44);
    for(const p of parts) {
      const division=y;
      queue.push(()=>{ctx.fillStyle='#394336';ctx.fillRect(left,division,inner,1)});
      y+=38;
      line(p.title,25,'#b1ef6b',700,38);
      line(p.summary,22,'#edf2e8',600,33);
      p.rows.forEach(row=>line(row,19,'#d1dacd',500,31));
      if(p.chart) {
        const step=inner/p.chart.length;
        for(const series of chartScales(p.chart)) {
          y+=5;
          line(series.legend,18,'#d1dacd',600,16);
          const bottom=y+70;
          queue.push(()=>{
            ctx.fillStyle='#394336';
            ctx.fillRect(left,bottom,inner,1);
            p.chart.forEach((point,i)=>{
              const value=point[series.key], x=left+i*step+step/4;
              const ht=value==null?2:Math.max(2,value/series.max*65);
              ctx.fillStyle=value==null?'#6c7966':series.color;
              ctx.globalAlpha=point.partial&&series.key==='kcal'?0.56:1;
              ctx.fillRect(x,bottom-ht,step/2,ht);
              ctx.globalAlpha=1;
            });
          });
          y+=110;
        }
        const dateY=y-14;
        queue.push(()=>{
          ctx.fillStyle='#bdc6b7';
          ctx.font='500 16px '+fontFamily;
          const first=short(p.chart[0].date), last=short(p.chart.at(-1).date);
          ctx.fillText(first,left,dateY);
          ctx.fillText(last,width-left-ctx.measureText(last).width,dateY);
        });
      }
      y+=16;
    }
    canvas.width=width;
    canvas.height=Math.ceil(y+20);
    ctx.fillStyle='#161c16';
    ctx.fillRect(0,0,width,canvas.height);
    ctx.fillStyle='#b1ef6b';
    ctx.fillRect(left,24,55,5);
    queue.forEach(draw=>draw());
    return new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(Error('无法生成图片，请重试。')),'image/png'));
  }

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

  function open(context,{period='day',date=context.state.today}={}) {
    date=variableDate(date,context.state.today);
    const d=box('制作分享卡','<div class="bs-fields"><label class="fx-field"><span>时间范围</span><select name="share-period">'+
      Object.entries(periods).map(([k,v])=>'<option value="'+k+'" '+(k===period?'selected':'')+'>'+v+'</option>').join('')+'</select></label>'+
      dateInput('以此日期为准','share-date',date,context.state.today)+'</div><fieldset class="bs-toggles"><legend>卡片内容</legend>'+
      checkboxes(Object.keys(labels),Object.keys(labels).filter(key=>key!=='load'))+'</fieldset><p class="bs-feedback" role="status"></p><article class="bs-card" aria-label="分享卡预览" hidden></article>'+
      '<div class="bs-actions">'+btn('饮食照片','data-share-photo="meal"')+btn('健身照片','data-share-photo="fitness"')+
      btn('保存图片','data-share-download',true)+btn('分享图片','data-native-share hidden')+'</div>');
    const p=query(d,'[name=share-period]'), anchor=query(d,'[name=share-date]'), feedback=query(d,'.bs-feedback');
    const article=query(d,'.bs-card'), save=query(d,'[data-share-download]'), native=query(d,'[data-native-share]');
    const trend=query(d,'[value=trend]');
    let report,file,sequence=0,drawing=0;
    function unavailable(message) {
      article.hidden=true;
      feedback.textContent=message;
      save.disabled=true;
      native.hidden=true;
      file=null;
    }
    async function paint(){
      const current=++drawing;
      if(!report) return;
      if(!report.days.some(x=>x.meals.length||x.workouts.some(w=>w.actualSets)||x.weight!=null)) return unavailable('这段时间没有可分享的记录。');
      const parts=cardParts(report,chosen(d),p.value);
      if(!parts.length) return unavailable('请选择至少一项卡片内容。');
      const heading=cardHead(report,p.value);
      preview(article,heading,parts);
      article.hidden=false;
      feedback.textContent='';
      save.disabled=true;
      native.hidden=true;
      file=null;
      try {
        const blob=await canvasCard(heading,parts);
        if(!d.isConnected||current!==drawing) return;
        file=new File([blob],fileName('分享卡',report.start,report.end,'png'),{type:'image/png'});
        save.disabled=false;
        try{native.hidden=!navigator.canShare?.({files:[file]})}catch{native.hidden=true}
      }catch(e){if(d.isConnected&&current===drawing) feedback.textContent=e.message}
    }
    async function prepare(){
      const current=++sequence;
      drawing++;
      trend.disabled=trend.closest('label').hidden=p.value==='day';
      report=null;
      unavailable('正在读取记录…');
      if(!anchor.validity.valid) return unavailable('请选择有效的日期。');
      try {
        const [start,end]=bounds(p.value,anchor.value);
        const result=await load(context,start,end,p.value);
        if(!d.isConnected||current!==sequence) return;
        report=result;
        await paint();
      }catch(e){if(d.isConnected&&current===sequence) unavailable(e.message)}
    }
    p.onchange=anchor.onchange=prepare;
    query(d,'.bs-toggles').onchange=paint;
    save.onclick=()=>{if(file) download(file,file.name)};
    d.querySelectorAll('[data-share-photo]').forEach(button => {
      button.onclick = () => {
        const [from, to] = bounds(p.value, anchor.validity.valid ? anchor.value : context.state.today);
        active?.close();
        window.ByTimePhotoGallery.open(context, button.dataset.sharePhoto, {from, to});
      };
    });
    native.onclick=async()=>{
      if(!file) return;
      try{await navigator.share({files:[file],title:'步时运动与饮食记录'})}
      catch(e){if(e.name!=='AbortError') feedback.textContent='系统分享暂不可用，可先保存图片。'}
    };
    prepare();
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

  window.ByTimeShare=Object.freeze({open,exportDialog,close:()=>active?.close()});
})();
