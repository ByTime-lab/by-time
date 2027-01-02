/* 日历的选中日期与饮食图表选择只保存在本次页面会话中。 */
(() => {
  'use strict';
  const DAYS=86400000, prefs=new Map(), str=v=>String(v??'');
  const html=v=>str(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const fmt=(v,d=0)=>v==null?'—':Number(v).toLocaleString('zh-CN',{maximumFractionDigits:d});
  const num=d=>Number(d.slice(8,10));
  const monthOf=d=>d.slice(0,7);
  const epoch=d=>Date.parse(d+'T00:00:00Z');
  const iso=t=>new Date(t).toISOString().slice(0,10);
  const shift=(d,n)=>iso(epoch(d)+n*DAYS);
  const first=m=>m+'-01', nextMonth=(m,n)=>{const d=new Date(epoch(first(m)));d.setUTCMonth(d.getUTCMonth()+n);return monthOf(iso(d))};
  const last=m=>shift(first(nextMonth(m,1)),-1);
  const sm=d=>Number(d.slice(5,7))+'月'+num(d)+'日', monthLabel=m=>m.slice(0,4)+'年'+Number(m.slice(5))+'月';
  const names={below:'低于范围',within:'范围内',above:'高于范围',empty:'未记录',partial:'未记完',unknown:'目标未知',
    loading:'读取中',unavailable:'汇总不可用'};
  const knownStatus=s=>Object.hasOwn(names,s)?s:'unknown';
  const statusLabel=d=>d.pending?'读取中':d.failed?'汇总不可用':
    d.status==='unknown'&&d.completeByNutrient?.kcal===false?'营养待补':names[knownStatus(d.status)];
  const dot=s=>'<i class="nut-dot" data-status="'+knownStatus(s)+'" aria-hidden="true"></i>';
  const nutrientNames={kcal:'能量',protein:'蛋白质',carbs:'碳水',fat:'脂肪'};
  const sourceNames={weighed:'称重',estimate:'估算',recipe:'菜品参考',reference:'资料库',label:'标签',photo:'照片估算'};
  function dayDiff(d) {
    if(d.pending||d.failed)return '';
    if(d.kcal==null)return d.unknownMeals?'尚未填写营养':'尚无餐食记录';
    const prefix=d.completed?'':'截至目前，';
    if(d.completeByNutrient?.kcal===false)return '仅计已知营养，待补食材';
    if(d.target==null)return prefix+'历史目标未知，暂不判定';
    const diff=d.remaining?.kcal;
    if(diff==null)return prefix+'待补';
    if(diff===0)return prefix+'与目标相同';
    const excess=d.aboveKcal;
    return prefix+(diff>0?'距目标还差 ':'超过目标值 ')+fmt(Math.abs(diff),2)+' 千卡'
      +(excess>0?' · 超出目标上限 '+fmt(excess,2)+' 千卡':'');
  }
  function newPrefs(ctx) {
    let p=prefs.get(ctx.mode);
    if(!p||p.today!==ctx.state.today){
      const t=ctx.state.today;
      p={today:t,selected:t,month:monthOf(t),end:t,span:7,metric:"kcal"};
      prefs.set(ctx.mode,p);
    }
    if(!p.draftOwner?.()||p.grant!==ctx.state.journalVersion){
      p.menus=new Map();p.draftOwner=ctx.isCurrent;p.grant=ctx.state.journalVersion;
    }
    return p;
  }
  function group(list){const groups=new Map();for(const m of list){if(!groups.has(m.date))groups.set(m.date,[]);groups.get(m.date).push(m)}return groups}
  const mins=(a,b)=>a<b?a:b;
  const todayOf=ctx=>ctx.state.today;
  const genericTitles=new Set(['早餐','早午餐','早饭','午餐','午饭','中餐','晚餐','晚饭','加餐','夜宵','餐食','未命名','其他']);
  function dishes(meal){
    if(meal.photoParts?.length)return meal.photoParts.map(part=>part.name);
    const entries=meal.dishes?.length?meal.dishes.map(d=>typeof d==='string'?d:d.name):meal.dishNames||[];
    const clean=entries.map(v=>str(v).trim()).filter(Boolean);
    if(clean.length)return clean;
    const name=str(meal.dishName||meal.name).trim();
    if(name&&!genericTitles.has(name))return [name];
    // Flat ingredient rows predate dish records. Don't invent a recipe or
    // ask the user to fill in a meal whose nutritional values are known.
    return meal.items?.length?['食材 '+fmt(meal.items.length)+' 项']:[];
  }
  function labelsFor(meals){
    return [...new Set(meals.flatMap(m=>{const names=dishes(m);return names.length?names:['待补菜名']}))];
  }
  function previewDishes(foods,limit){
    return foods.slice(0,limit).map(name=>'<span>'+html(name)+'</span>').join('');
  }
  function selectDate(ctx,value,focusPlan=null,fromActivity=null,mealId=null){
    if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value)||!Number.isFinite(epoch(value))||iso(epoch(value))!==value)return;
    const selected=mins(value,todayOf(ctx));
    const p=newPrefs(ctx);
    const lookedUp=fromActivity&&[1,7,28].includes(fromActivity.days)&&fromActivity.end<=p.today
      &&selected<=fromActivity.end&&selected>=shift(fromActivity.end,1-fromActivity.days);
    const exact=Number.isSafeInteger(mealId)&&ctx.state.meals.some(m=>m.id===mealId&&m.date===selected);
    Object.assign(p,{selected,month:monthOf(selected),end:lookedUp?fromActivity.end:selected,
      focusPlan:exact?null:focusPlan,fromActivity:!!lookedUp,
      opened:exact?{date:selected,id:mealId,index:0,focus:true}:null});
    if(lookedUp){p.span=fromActivity.days;p.metric='kcal'}
  }
  // Day history and next-meal previews render the same server projection.
  // The formulas, including partial labels and releases, live in meal_budget.py.
  function budgetMarkup(budget,mealName='',displayTimes){
    if(!budget)return '';
    const {status,plans,released,remaining,reserved,available}=budget;
    const inPreview=!!mealName,empty=status==='empty',unknown=status==='unknown';
    const suffix=k=>k==='kcal'?'千卡':'克';
    const missing=(k,field)=>field==='actual'?(empty?'未记':'待补'):budget.targets[k]==null?'无目标':
      empty?'未记':unknown||!budget.completeByNutrient[k]?'待补':'无目标';
    const signed=(key,v,field)=>{
      if(v==null)return '<b>'+missing(key,field)+'</b>';
      return (v<0?'<em>超出</em> ':'')+'<b>'+fmt(Math.abs(v),2)+'</b>';
    };
    const todayLabel=empty?'当日目标':inPreview?'今日剩余':'当日剩余';
    const labels={targets:'目标',actual:'实吃',remaining:todayLabel,
      reserved:plans.length===1?plans[0].name+'预留':'计划预留',
      available:plans.some(p=>p.name===mealName)?'另可安排':mealName+'可安排'};
    const shown=empty?'targets':'remaining';
    const info=empty?(budget.targets.kcal==null?'未记餐 · 无目标':'未记餐 · 按目标安排'):unknown?'待补营养':status==='partial'?'部分已知':
      (budget.estimated?'含估算 · ':'')+(budget.completed?'已记完':'未记完');
    const chip=(field,value)=>'<div data-budget="'+field+'" data-over="'+(value<0)+'"><span>'+labels[field]+
      '</span><strong>'+signed('kcal',value,field)+'</strong></div>';
    const summary=chip(shown,empty?budget.targets.kcal:remaining.kcal)+chip('reserved',reserved.kcal)+chip('available',available.kcal);
    const columns=Object.entries(nutrientNames).map(([k,v])=>'<th scope="col">'+v+'<small>'+suffix(k)+'</small></th>').join('');
    const rows=['targets','actual','remaining','reserved','available'].map(field=>{
      const cells=Object.keys(nutrientNames).map(k=>{
        const v=budget[field][k];
        const amount=field==='targets'&&v==null?'—':
          field==='actual'&&v!=null&&!budget.completeByNutrient[k]?'已知 '+fmt(v,2):signed(k,v,field);
        return '<td data-over="'+(v<0)+'">'+amount+'</td>';
      }).join('');
      return '<tr data-budget-row="'+field+'"><th scope="row">'+
        ({remaining:'剩余',reserved:'预留',available:'可安排'}[field]||labels[field])+'</th>'+cells+'</tr>';
    }).join('');
    const sources=plans.map(p=>{
      const time=displayTimes?.[p.key]||p.start;
      return '<button type="button" data-n-plan-source="'+html(p.key)+'">'+
        html(p.name)+(time?' '+html(time):'')+' · '+fmt(p.totals.kcal,2)+' 千卡</button>';
    }).join('');
    const note=released?'已扣除其他计划，'+released.name+'原预留 '+fmt(released.totals.kcal,2)+' 千卡已在预览中释放。':
      plans.length?'预留仅包含未完成的计划，确认吃过后按实吃计算。':'';
    const measured=budget.actual.kcal!=null?(!budget.completeByNutrient.kcal?'已知 ':'实吃 ')+fmt(budget.actual.kcal,2)+' 千卡':'';
    return '<section class="nut-budget" data-budget-status="'+status+'" aria-label="餐食预算">'+
      '<header><span>能量 · 千卡</span><small>'+(inPreview&&measured?measured+' · ':'')+info+'</small></header>'+
      '<div class="nut-budget-values">'+summary+'</div><details><summary>查看三大营养素'+
      (plans.length?'与预留明细':'')+'</summary><table aria-label="目标、实吃与预留">'+
      '<thead><tr><th scope="col">当日</th>'+columns+'</tr></thead><tbody>'+rows+'</tbody></table>'+
      (note?'<p>'+html(note)+'</p>':'')+(sources?'<div class="nut-budget-sources">'+sources+'</div>':'')+'</details></section>';
  }
  function legend(hasPlans){
    return '<div class="nut-legend" aria-label="摄入状态图例"><span><i class="nut-dash"></i>目标线</span>'
      +['below','within','above','partial'].map(s=>'<span>'+dot(s)+(s==='partial'?'未判定':names[s])+'</span>').join('')
      +(hasPlans?'<span><i class="nut-hatch"></i>计划预留</span>':'')+'</div>';
  }
  function evidenceText(p,d){
    if(!d)return '';
    const k=p.metric, suffix=k==='kcal'?' 千卡':' 克';
    if(!d.targetEvidence)return '';
    const evidence=d.targetEvidence[k];
    const target=evidence&&d.target!=null?'目标 '+fmt(d.target,2)+suffix+
      '<small>'+html(evidence.source)+' · '+evidence.date.slice(0,4)+'年'+sm(evidence.date)+'生效</small>':'无已存目标';
    const over=(v,label)=>'<strong data-over="'+(v<0)+'">'+(v<0?(label==='余 '?'超出 ':'计入计划后超出 '):label)+
      fmt(Math.abs(v),2)+suffix+'</strong>';
    const delta=d.complete?d.remaining?.[k]:null;
    const available=d.budget?.available[k];
    const plan=d.budget?.plans??[];
    const after=plan.length&&d.target!=null&&available!=null?over(available,'可安排 '):'';
    const balance=delta==null?'':delta===0?'达到目标':over(delta,'余 ');
    return '<span data-n-evidence class="nut-chart-goal">'+target+balance+after+'</span>';
  }
  function contributions(p,d,meals){
    if(!d)return '';
    const k=p.metric, suffix=k==='kcal'?' 千卡':' 克', selected=nutrientNames[k];
    const plan=d.budget?.plans??[];
    const labels=meals.map(meal=>genericTitles.has(meal.name)?meal.name:'餐食'),counts=new Map(),seen=new Map();
    for(const name of labels)counts.set(name,(counts.get(name)||0)+1);
    const records=meals.map((meal,index)=>{
      const name=labels[index];
      seen.set(name,(seen.get(name)||0)+1);
      const label=counts.get(name)>1?name+' '+seen.get(name):name;
      const value=meal.source?.actual[k];
      const amount=value==null?'待补':(meal.source.complete[k]?'':'已知 ')+fmt(value,2)+suffix;
      const names=dishes(meal).join('、');
      const detail=html(sm(d.date)+' '+label+' '+names+' · '+selected+' '+amount);
      return '<button type="button" data-n-source="'+meal.id+'" title="'+detail+'" aria-label="'+detail+'">'+
        '<span>'+html(label)+'</span><b>'+amount+'</b></button>';
    });
    for(const entry of plan){
      const amount=fmt(entry.totals[k],2)+suffix;
      records.push('<button type="button" data-n-chart-plan="'+html(entry.key)+'" aria-label="'+html(entry.name)+'预留 '+amount+'">'+
        '<span><i class="nut-hatch"></i>'+html(entry.name)+'预留</span><b>'+amount+'</b></button>');
    }
    return records.length?'<div class="nut-contributions" role="group" aria-label="'+selected+'分餐明细">'+records.join('')+'</div>':'';
  }
  function chart(p,gets,summary,meals) {
    const key=p.metric, title=nutrientNames[key], suffix=key==='kcal'?'千卡':'克';
    const values=Array.from({length:p.span},(_,i)=>gets(shift(p.end,i+1-p.span))).map(d=>{
      const target=d.targets?.[key],value=d.known?.[key],complete=!!d.completeByNutrient?.[key];
      const status=d.nutrientStatus?.[key]??d.status;
      const reserved=d.budget?.plans.length?d.budget.reserved[key]:null;
      return {...d,target,value,complete,status,reserved};
    });
    const recorded=summary?.recordedDays??'—', valid=summary?.valid[key]??'—';
    const mean=summary?.mean[key]==null?'—':fmt(summary.mean[key],2)+' '+suffix;
    const hasPlans=values.some(d=>d.reserved!=null);
    const max=Math.max(1,...values.flatMap(d=>[d.value||0,d.target||0,d.reserved||0]));
    const unit=max>=2500?1000:max>=1000?500:max>=250?100:max>=50?25:10;
    const ceiling=Math.ceil(max/unit)*unit,y=v=>100-v/ceiling*100,dx=100/values.length;
    let path='',prev=null;
    values.forEach((d,i)=>{
      if(d.target==null){prev=null;return}
      const x=i*dx,cur=y(d.target);
      path+=(prev===null?'M '+x+' '+cur:' V '+cur)+' H '+((i+1)*dx)+' ';prev=cur;
    });
    const rows=values.map(d=>{
      const status=knownStatus(d.status),rate=d.value==null?0:Math.min(100,d.value/ceiling*100);
      const amount=d.value==null?(d.mealCount?'待补':'未记录'):(d.complete?'':'已知 ')+fmt(d.value,2)+' '+suffix;
      const delta=d.remaining?.[key];
      const label=d.date.slice(0,4)+'年'+sm(d.date)+'，'+title+' ';
      const desc=d.pending||d.failed?label+statusLabel(d):label+amount+(d.estimated?'，含估算':'')+
        (d.target==null?'，无目标':'，目标 '+fmt(d.target,2)+' '+suffix)+
        (delta!=null&&d.complete?(delta<0?'，超出 ':'，余 ')+fmt(Math.abs(delta),2)+' '+suffix:'')+
        (d.reserved==null?'':'，计划预留 '+fmt(d.reserved,2)+' '+suffix)+
        (d.mealCount?'，'+(d.completed?'已记完':'未记完'):'');
      const state=d.pending||d.failed?knownStatus(d.status):d.value==null?(d.mealCount?'missing':'empty'):d.value===0?'zero':'known';
      const plan=d.reserved==null?'':'<span class="nut-hatch" data-n-reserved="'+d.reserved+
        '" aria-hidden="true" style="height:'+(d.reserved/ceiling*100).toFixed(3)+'%"></span>';
      return '<button type="button" data-n-point="'+d.date+'" data-n-state="'+state+'" aria-pressed="'+(d.date===p.selected)+
        '" tabindex="'+(d.date===p.selected?'0':'-1')+'" aria-label="'+html(desc)+'" title="'+html(desc)+'">'+
        '<span class="nut-column" data-status="'+status+'" style="height:'+rate.toFixed(3)+'%"></span>'+plan+'</button>';
    }).join('');
    const labels=values.map((d,i)=>'<span>'+((i%3===0&&i<=values.length-3)||i===values.length-1?
      Number(d.date.slice(5,7))+'/'+num(d.date):'')+'</span>').join('');
    const chosen=values.find(d=>d.date===p.selected);
    const readout=chosen?.pending?'读取中':chosen?.failed?'汇总不可用':chosen?.value==null?(chosen?.mealCount?'待补':'未记录'):
      (chosen.complete?'':'已知 ')+fmt(chosen.value,2)+' '+suffix+(chosen.estimated?' · 估算':'');
    const progress=!chosen?.pending&&!chosen?.failed&&chosen?.mealCount?(chosen.completed?(chosen.complete?'已记完':'营养待补'):'未记完'):'';
    const range=day=>(values[0].date.slice(0,4)===values.at(-1).date.slice(0,4)?'':day.slice(0,4)+'年')+sm(day);
    return `<section class="fx-card nut-chart-card" aria-label="摄入趋势">
      <header class="nut-card-header"><h2>摄入趋势</h2><div class="nut-segments" role="group" aria-label="趋势天数">
        ${[1,7,14,28].map(v=>`<button type="button" data-n-span="${v}" aria-pressed="${v===p.span}">${v===1?'单日':v+' 天'}</button>`).join('')}</div></header>
      <div class="nut-metric-row"><div class="nut-segments" role="group" aria-label="营养指标">${Object.entries(nutrientNames).map(([k,label])=>
        `<button type="button" data-n-metric="${k}" aria-pressed="${k===key}">${label}</button>`).join('')}</div>
        <div class="nut-mean">有记录 ${recorded} 天 · 有效 ${valid} 天${p.span===1?'':' · 日均 <b>'+mean+'</b>'}</div></div>
      <div class="nut-chart-top">
        <div data-n-readout aria-live="polite">
          <span>${sm(p.selected)} · ${title} <b>${readout}</b></span>${progress?`<small>${progress}</small>`:''}
          ${chosen?.reserved==null?'':`<span class="nut-reserved"><i class="nut-hatch"></i>预留 ${fmt(chosen.reserved,2)} ${suffix}</span>`}
          ${evidenceText(p,chosen)}
        </div>
        <span>${p.span===1?'单日':range(values[0].date)+' 至 '+range(values.at(-1).date)}（${suffix}）</span></div>
      <div class="nut-chart"><div class="nut-y"><span>${fmt(ceiling)}</span><span>${fmt(ceiling/2,1)}</span><span>0</span></div>
        <div class="nut-chart-scroll"><div class="nut-chart-window" style="--count:${p.span}"><div class="nut-plot"><div class="nut-bars" role="group" aria-label="${title}，左右键选日期，回车查看餐食">${rows}</div>
        <svg class="nut-target-line" aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none"><path d="${path}" vector-effect="non-scaling-stroke"/></svg></div>
        <div class="nut-x">${labels}</div></div></div></div>
      ${legend(hasPlans)}
      ${chosen?.pending||chosen?.failed?'':contributions(p,chosen,meals)}
      <details class="nut-help"><summary>统计口径</summary>
        仅已记完且该项完整的日期参与日均。颜色按当天目标上下各一成划分。圆点表示零，问号表示待补，空白表示无餐食。斜纹是待吃的计划，不计入实吃和日均。自动估算不作为历史目标。
      </details></section>`;
  }
  function calendar(p,ctx,gets,meals){
    const m=p.month,today=ctx.state.today,mon=first(m),n=num(last(m)),offset=(new Date(epoch(mon)).getUTCDay()+6)%7;
    const yrMonths=new Set([...meals.keys()].map(monthOf));yrMonths.add(m);yrMonths.add(monthOf(today));
    const opts=[...yrMonths].sort().reverse().map(v=>'<option value="'+v+'"'+(m===v?' selected':'')+'>'+monthLabel(v)+'</option>').join('');
    let cells='<span aria-hidden="true"></span>'.repeat(offset);
    const weekStart=shift(p.selected,-(new Date(epoch(p.selected)).getUTCDay()+6)%7);
    const weekEnd=shift(weekStart,6);
    const dayCards=[];
    for(let i=1;i<=n;i++){
      const date=shift(mon,i-1),d=gets(date),list=meals.get(date)||[],future=date>today;
      const foods=labelsFor(list);
      const s=knownStatus(d.status),active=p.selected===date,isToday=date===today;
      const planned=!!d.budget?.plans.length;
      const lab=sm(date)+(isToday?'，今天':'')+'，'+(future?'未来日期':statusLabel(d))+'，'+(foods.join('、')||'暂无餐食')+
        (planned?'，待吃 '+d.budget.plans.map(p=>p.name).join('、'):'');
      const label=html(lab),title=foods.length?' title="'+label+'"':'';
      const dateBadge=isToday?' aria-current="date"':'';
      const monthMore=foods.length>2?'<small class="nut-cell-more" aria-hidden="true">＋'+fmt(foods.length-2)+'</small>':'';
      cells+='<button class="nut-cell'+(list.length?' nut-cell-filled':'')+'" type="button" data-n-day="'+date+
        '" aria-label="'+label+'" aria-pressed="'+active+'"'+dateBadge+title+(future?' disabled':'')+
        '><span class="nut-day-no"><b>'+i+'</b>'+monthMore+(list.length?dot(s):'')+(planned?'<i class="nut-hatch"></i>':'')+'</span>'+
        (foods.length?'<span class="nut-cell-info">'+previewDishes(foods,2)+'</span>':'')+'</button>';
      if(date>=weekStart&&date<=weekEnd&&!future&&(list.length||active)){
        const weekMore=foods.length>3?'<small aria-hidden="true">＋'+fmt(foods.length-3)+' 道</small>':'';
        dayCards.push('<button type="button" data-n-week-day="'+date+'" class="nut-week-day" aria-label="'+label+
          '" aria-pressed="'+active+'"'+dateBadge+title+'><span class="nut-week-label"><b>'+sm(date)+'</b>'+
          (list.length?dot(s):'')+(active?'<small>已选</small>':'')+'</span><span class="nut-week-dishes">'+
          (previewDishes(foods,3)||'<span>暂无餐食</span>')+weekMore+'</span></button>');
      }
    }
    return '<section class="fx-card nut-calendar"><header class="nut-card-header"><h2>餐食日历</h2><button type="button" class="nut-small" data-n-today>回到今天</button></header>'
      +'<div class="nut-month"><label><span class="nut-sr">选择记录月份</span><select data-n-month>'+opts+'</select></label><div><button type="button" aria-label="上一月" data-n-shift="-1"'+(m<='1900-01'?' disabled':'')+'>‹</button><button type="button" aria-label="下一月" data-n-shift="1"'+(m>=monthOf(today)?' disabled':'')+'>›</button></div></div>'
      +'<div class="nut-grid nut-week" aria-hidden="true">'+[...'一二三四五六日'].map(v=>'<span>周'+v+'</span>').join('')+'</div><div class="nut-grid nut-month-grid">'+cells+'</div>'
      +'<div class="nut-calendar-legend" role="group" aria-label="日历摄入状态">'+['below','within','above','partial'].map(s=>'<span>'+dot(s)+(s==='partial'?'未判定':names[s])+'</span>').join('')+'</div>'
      +'<div class="nut-week-menu"><h3>'+sm(weekStart)+'至'+sm(mins(weekEnd,today))+' 的菜品</h3><div class="nut-week-grid">'+dayCards.join('')+'</div></div></section>';
  }
  function linkedTraining(load){
    if(!load)return '当天暂无训练记录';
    const labels=[];
    if(load.exerciseCount)labels.push('已练 '+fmt(load.exerciseCount)+' 项',fmt(load.completedSets)+' 组');
    if(load.knownVolume!=null)labels.push((load.unknownSets?'已知训练量 ':'负重训练量 ')+fmt(load.knownVolume,2)+' 公斤');
    if(load.unknownSets)labels.push(fmt(load.unknownSets)+' 组未填负重');
    if(load.attempts)labels.push(fmt(load.attempts)+' 组尝试未完成');
    if(load.pendingExercises)labels.push(fmt(load.pendingExercises)+' 项待完成');
    return labels.join(' · ')||'当天暂无训练记录';
  }
  function links(d,ctx){
    const training=linkedTraining(ctx.state.trainingCalendar?.days[d.date]);
    const photos=(ctx.state.mealPhotos||[]).filter(p=>p.date===d.date);
    const thumbs=photos.slice(0,6).map(p=>{
      const source='/api/meal-photos/'+encodeURIComponent(p.id)+'?mode='+encodeURIComponent(ctx.mode);
      return '<img loading="lazy" decoding="async" src="'+source+'" alt="当日餐食照片">';
    }).join('');
    return '<div class="nut-day-links">'
      +'<div class="nut-linked-training"><div><b>当天训练</b><p>'+training+'</p></div>'
      +'<button type="button" class="nut-small" data-journal-route="training" data-journal-date="'+d.date+'">查看训练</button></div>'
      +'<div class="nut-linked-training"><div><b>饮食照片'+(photos.length?' · '+photos.length+' 张':'')+'</b>'+(thumbs?'<div class="nut-thumbs">'+thumbs+'</div>':'')+'</div>'
      +'<button type="button" class="nut-small" data-photo-day="'+d.date+'">'+(photos.length?'打开相册':'添加照片')+'</button></div></div>';
  }
  function linkOptions(p,ctx) {
    const ids=p.matchedMealIds||[];
    if(!ids.length)return '';
    const blocked=p.blockedMealIds||[];
    const matches=ctx.state.meals.filter(m=>ids.includes(m.id)&&!blocked.includes(m.id));
    return '<div class="nut-plan-overlap"><span>当天已有相同食物</span>'+
      matches.map((m,i)=>'<button type="button" class="nut-text" data-menu-action="link" data-meal-id="'+m.id+'">关联已记'+
        html(m.name)+(matches.length>1?' '+(i+1):'')+' · '+fmt(m.totals?.kcal,2)+' 千卡</button>').join('')+
      (blocked.length?'<small>照片记录不自动关联，可跳过计划。</small>':'')+'</div>';
  }
  function planAlert(plan){
    return plan.planExclusions?.length?'<p class="nut-plan-alert">原计划可能含有已排除的'+
      html(plan.planExclusions.join('、'))+'，请核对配料。</p>':'';
  }
  function planned(date,ctx,allowSwap,displayTimes) {
    const clock=m=>displayTimes?.[m.key]||m.start||
      (date===ctx.state.today&&ctx.state.agenda?.items.find(t=>t.key===m.key&&!t.customTime)?.time);
    const plans=(ctx.state.plannedMeals||[]).filter(m=>m.date===date)
      .sort((a,b)=>(clock(a)||'24:00').localeCompare(clock(b)||'24:00'));
    if(!plans.length)return '';
    return '<section aria-label="待用餐" class="nut-records">'+plans.map(p=>
      '<article class="nut-meal" tabindex="-1" data-menu="'+p.key+'"><div><h3>'+html((clock(p)||'')+' '+p.name)+' · 计划</h3>'+
      '<strong>约 '+fmt(p.totals.kcal,2)+' <small>千卡</small></strong></div><ul>'+
      p.items.map(item=>'<li>'+html(item.name)+' <small>'+fmt(item.grams,2)+' 克</small></li>').join('')+'</ul>'+
      '<section data-menu-allergens>'+planAlert(p)+'</section><details><summary>核对实际份量</summary><div class="nut-plan-rows">'+
      p.items.map((item,i)=>'<div><label for="nut-'+p.key+'-'+i+'">'+html(item.name)+'<small>计划 '+fmt(item.grams,2)+' 克</small></label>'+
        '<input id="nut-'+p.key+'-'+i+'" type="number" inputmode="decimal" min=".1" max="10000" step=".01" required data-grams="'+i+'" value="'+item.grams+'">'+
        '<button type="button" class="nut-small" data-menu-half="'+i+'" aria-pressed="false" aria-label="'+html(item.name)+'按计划估算半份" '+(item.grams<.2?'disabled':'')+'>半份</button></div>').join('')+
      '</div><button type="button" data-menu-reset class="nut-text">恢复计划份量</button></details>'+
      '<section data-menu-preview aria-live="polite"></section>'+
      linkOptions(p,ctx)+'<footer>'+
      (allowSwap?'<button type="button" class="nut-text" data-n-change-plan>换一餐</button>':'')+
      '<button type="button" class="nut-text" data-menu-action="skip">跳过</button>'+
      '<button type="button" class="nut-text" data-menu-action="eat">'+(p.matchedMealIds?.length?'额外吃了一份':'确认吃过')+'</button></footer></article>').join('')+'</section>';
  }
  // A gram edit is local to this tab. Never carry a preview or consent into a new day revision.
  function menuEditor(card,p,ctx,plan){
    const key=plan.date+'/'+plan.key, draft=p.menus.get(key);
    const slotRevision=plan.date===ctx.state.today&&ctx.state.agenda?.items.find(t=>t.key===plan.key)?.revision;
    const dayRevision=plan.date===ctx.state.today&&ctx.state.energyDay?.revision;
    const original=JSON.stringify(plan.items.map(i=>[i.foodId,i.grams]));
    const fields=[...card.querySelectorAll('[data-grams]')],details=card.querySelector('details');
    const halves=[...card.querySelectorAll('[data-menu-half]')];
    const estimated=i=>halves[i].getAttribute('aria-pressed')==='true';
    const note=card.querySelector('[data-menu-preview]');
    const invalid=()=>fields.find(el=>!el.validity.valid);
    const intent=()=>({date:plan.date,key:plan.key,token:plan.token,
      items:plan.items.map((item,i)=>({foodId:item.foodId,grams:fields[i].valueAsNumber,...(estimated(i)?{amountSource:'estimate'}:{})})),
      extra:!!plan.matchedMealIds?.length});
    const names=()=>plan.items.map((item,i)=>item.name+(estimated(i)?' 约 ':' ')+(fields[i].value||'—')+' 克').join('、');
    function remember(){
      if(fields.every((el,i)=>el.valueAsNumber===plan.items[i].grams))p.menus.delete(key);
      else p.menus.set(key,{token:plan.token,slotRevision,dayRevision,original,open:details.open,
        values:fields.map((el,i)=>({value:el.value,estimate:estimated(i)}))});
    }
    const current=()=>card.isConnected&&ctx.isCurrent()&&p.selected===plan.date;
    let request, timer, saving=false;
    function onError(error){
      request=null;
      note.textContent=error.message||'实吃份量未核对，请再试一次。';
      if(error.status!==409)return;
      const reload=document.createElement('button');
      reload.type='button';reload.className='nut-text';reload.dataset.menuReload='';
      reload.textContent='重新核对';
      reload.onclick=async()=>{
        if(saving||!current())return;
        saving=true;
        reload.disabled=true;
        p.focusPlan=plan.key;
        try{await ctx.refresh()}
        catch{if(current())ctx.toast?.('未读到新计划，请再试一次。')}
        finally{
          if(current())p.focusPlan=null;
          saving=false;
          reload.disabled=false;
        }
      };
      note.append(' ',reload);
    }
    function show(data){
      card.querySelector('[data-menu-allergens]').innerHTML=planAlert(data);
      note.replaceChildren();
      const title=document.createElement('b'),balance=document.createElement('div');
      title.textContent=(plan.matchedMealIds?.length?'额外一份约 ':'本餐约 ')+fmt(data.totals.kcal,2)+' 千卡';
      const macros=['protein','carbs','fat'].map(k=>nutrientNames[k]+' '+fmt(data.totals[k],2)+' 克');
      note.append(title,document.createElement('br'),macros.join(' · '),balance);
      const day=data.dayPreview;
      window.ByTimeMealEditor.previewLine(balance,'全天'+(day.after.completeByNutrient.kcal?' ':'已知 ')+
        fmt(day.after.known.kcal,2)+' 千卡',{...day,released:null},'kcal');
    }
    async function preview(){
      clearTimeout(timer);
      if(!current()||invalid())return;
      const body=JSON.stringify(intent());
      if(request?.body===body)return request.promise;
      const pending=request={body};
      pending.promise=ctx.api('meal-plans/preview',{method:'POST',body}).then(data=>{
        if(!current()||request!==pending||body!==JSON.stringify(intent()))return;
        show(data);
        return data;
      }).catch(error=>{
        if(!current()||request!==pending)return;
        onError(error);
      });
      return pending.promise;
    }
    function changed(){
      remember();
      clearTimeout(timer);
      request=null;
      note.textContent=invalid()?'请核对克数。':'正在试算…';
      if(!invalid())timer=setTimeout(preview,180);
    }
    function restore(open){
      fields.forEach((input,i)=>{
        input.value=draft.values[i].value;
        halves[i].setAttribute('aria-pressed',String(draft.values[i].estimate));
      });
      details.open=open;
      changed();
    }
    if(draft?.token===plan.token&&draft.original===original)restore(draft.open);
    else if(draft&&draft.original===original&&(
      (slotRevision&&draft.slotRevision===slotRevision)||(dayRevision&&draft.dayRevision===dayRevision))){
      // Only another slot or the schedule changed. A menu replacement changes
      // both versions, even if the food and grams appear identical.
      const button=document.createElement('button');
      button.type='button';button.className='nut-text';button.dataset.menuRestore='';
      button.textContent='恢复刚填的份量';
      button.onclick=()=>{restore(true);fields[0].focus()};
      note.append(draft.dayRevision===dayRevision?'日程有变化。 ':'当日余量有变化。 ',button);
    }else if(draft){
      p.menus.delete(key);
      note.textContent='计划已变化，请重新核对。';
    }
    details.ontoggle=()=>{
      if(!current()||saving)return;
      if(p.menus.get(key)?.token===plan.token)remember();
      if(details.open&&!draft)preview();
    };
    details.oninput=e=>{
      if(!e.target.matches('[data-grams]'))return;
      halves[Number(e.target.dataset.grams)].setAttribute('aria-pressed','false');
      changed();
    };
    details.onclick=e=>{
      const b=e.target.closest('button');
      if(!b||saving)return;
      if(b.hasAttribute('data-menu-reset'))fields.forEach((el,i)=>{
        el.value=plan.items[i].grams;
        halves[i].setAttribute('aria-pressed','false');
      });
      else if(b.hasAttribute('data-menu-half')){
        const i=Number(b.dataset.menuHalf);
        fields[i].value=Math.round(Math.round(plan.items[i].grams*100)/2)/100;
        b.setAttribute('aria-pressed','true');
      }else return;
      changed();
    };
    async function submit(action,changes){
      const body=JSON.stringify({date:plan.date,key:plan.key,token:plan.token,action,...changes,confirm:true});
      const post=async()=>{
        const result=await ctx.api('meal-plans',{method:'POST',body});
        if(result.ok!==true)throw Error('操作结果待核对。');
        return result;
      };
      try{return await post()}
      catch(e){
        if(!current()||e.status>=400&&e.status<500)throw e;
        // Only eat and link have replay receipts. Never generate a second intent or re-preview.
        if(action!=='skip'){
          try{return await post()}catch{}
        }
        throw Error('操作结果待核对，请刷新当天记录。');
      }
    }
    card.onclick=async e=>{
      const b=e.target.closest('[data-menu-action]');
      if(!b||saving||!current())return;
      e.stopPropagation();
      const action=b.dataset.menuAction;
      if(action==='eat'&&invalid()){details.open=true;invalid().reportValidity();return}
      saving=true;
      const controls=[...card.querySelectorAll('button:enabled,input:enabled')];
      controls.forEach(el=>el.disabled=true);
      try{
        const data=action==='eat'?await preview():null;
        if(!current()||(action==='eat'&&!data))return;
        const warning=data?.planExclusions.length?'请核对可能含有的'+data.planExclusions.join('、')+'。\n':'';
        const {extra,items}=intent();
        const message=action==='link'?'关联这餐并完成计划？摄入量保持不变。':
          action==='eat'?warning+(extra?'已有相同食物，确认还额外吃了 ':'确认已吃过 ')+names()+'，约 '+fmt(data.totals.kcal,2)+' 千卡，记入 '+plan.date+' 的'+plan.name+'？':
          '跳过 '+plan.date+' 的'+plan.name+'计划？已记录的饮食不受影响。';
        if(!confirm(message))return;
        const changes=action==='link'?{mealId:Number(b.dataset.mealId)}:action==='eat'?{items,extra,previewId:data.previewId}:{};
        const result=await submit(action,changes);
        if(!ctx.isCurrent())return;
        const next=await ctx.refresh().catch(()=>null);
        if(!ctx.isCurrent())return;
        if(!next)throw Error('已收到回执，未读到当天记录。请刷新核对。');
        p.menus.delete(key);
        const reopened=next.plannedMeals.some(m=>m.key===plan.key&&m.date===plan.date);
        const verified=action==='skip'||next.meals.some(m=>m.id===result.id&&m.date===plan.date&&m.revision===result.revision);
        if(result.changed||reopened||!verified||next.journalVersion!==ctx.state.journalVersion){
          ctx.toast?.('记录已有变化，请核对当天。');
        }else if(action==='eat'){
          const message='已记入'+plan.name+'。';
          if(result.undo)window.ByTimeMealEditor.receipt(ctx,result,plan.date,message);
          else ctx.toast?.(message+'请在当天记录里修改。');
        }else ctx.toast?.(action==='link'?'已关联，无新增摄入。':'已跳过这餐计划。');
      }catch(err){
        if(current())onError(err);
      }finally{saving=false;controls.forEach(el=>el.disabled=false)}
    };
  }
  function mealDetails(d,list,ctx,failed,p) {
    const totals=d.known||{};
    const foodNames=new Map(ctx.state.foods.map(f=>[f.id,f.name]));
    const portion=(id,index,item=0)=>'<button class="nut-text" type="button" data-n-portion="'+index+
      '" data-item="'+item+'" data-mid="'+id+'">改份量</button>';
    function dishDetails(m,dish,name,i){
      const part=m.photoParts?.[i];
      if(part){
        const values=Object.entries(nutrientNames).map(([key,title])=>'<span>'+title+' '+
          fmt(part.totals[key],2)+(key==='kcal'?' 千卡':' 克')+'</span>').join('');
        return '<li><details class="nut-dish" data-n-dish="'+i+'" data-photo-part><summary>'+html(name)+
          ' <small>'+fmt(part.grams,2)+' 克 · '+fmt(part.totals.kcal,2)+' 千卡</small></summary>'+
          '<div class="nut-source">'+(part.source==='library'?'资料库换算':'照片估算，已核对')+'</div>'+
          '<div class="nut-dish-stats">'+values+'</div></details></li>';
      }
      if(!dish){
        if(!m.items?.length)return '<li>'+html(name)+'</li>';
        const ingredients=m.items.map(row=>'<div class="nut-part"><span>'+
          html(row.name||foodNames.get(row.foodId)||'待匹配食材')+'</span><span>'+
          (row.grams==null?'待补':fmt(row.grams,2)+' 克')+'</span></div>').join('');
        return '<li><details class="nut-dish" data-n-dish="'+i+'"><summary>'+html(name)+
          '</summary>'+ingredients+'</details></li>';
      }
      const parts=dish.ingredients||dish.items||[];
      const source=dish.labelSource||sourceNames[dish.amountSource]||(dish.referenceDishId?'菜品参考':'食材参考');
      const grams=dish.portionGrams??(parts.length===1?parts[0].grams:null);
      const values=dish.labelValues||dish.totals;
      const items=parts.map((part,j)=>{
        const title=part.name||foodNames.get(part.foodId)||'待匹配食材';
        return '<div class="nut-part"><span>'+html(title)+(part.ratio!=null?' · '+fmt(part.ratio,2)+'%':'')+'</span>'+
          '<span>'+(part.grams==null?'待补':fmt(part.grams,2)+' 克')+'</span>'+
          (!dish.ingredients&&!dish.referenceDishId&&!dish.batch&&!dish.labelValues?portion(m.id,i,j):'')+'</div>';
      }).join('');
      const nutrients=Object.entries(nutrientNames).map(([key,title])=>'<span>'+title+' '+
        (values?.[key]==null?'待补':fmt(values[key],2)+(key==='kcal'?' 千卡':' 克'))+'</span>').join('');
      return '<li><details class="nut-dish" data-n-dish="'+i+'"><summary>'+html(name)+
        (grams!=null?' <small>'+fmt(grams,2)+' 克</small>':'')+
        (dish.totalsKnown===false?' <small>营养待补</small>':'')+'</summary>'+
        '<div class="nut-source">'+html(source)+(dish.weightBasis?' · '+html(window.ByTimeFoodReview.basis[dish.weightBasis]):'')+
        (dish.batch?' · 成品总重 '+fmt(dish.batch.yieldGrams,2)+' 克':'')+'</div>'+
        (values?'<div class="nut-dish-stats">'+nutrients+'</div>':'')+
        (items||'<small>'+(dish.labelValues?'使用整份营养数值':'尚未补充食材')+'</small>')+
        (!dish.labelValues&&(dish.ingredients||dish.referenceDishId||dish.batch||!parts.length)?portion(m.id,i):'')+'</details></li>';
    }
    const current=d.date===ctx.state.today&&d.budget?.targets;
    const estimate=!!current&&d.budget?.targetMode==='自动';
    const targetLabel=d.pending?'正在读取汇总':d.failed?'汇总不可用':estimate?(current.kcal==null?'配餐资料待补':'配餐估算 '+fmt(current.kcal)+' 千卡'):
      d.target==null?'当天目标未知':'当天目标 '+fmt(d.target)+' 千卡';
    const btn=(a,label,id)=>'<button class="nut-text" type="button" data-fx="'+a+'" data-mid="'+id+'">'+label+'</button>';
    const records=list.map(m=>{
      const names=dishes(m);
      const photo=m.labelSource==='照片估算'||m.dishes?.some(d=>d.amountSource==='photo');
      const receipt={queued:'等待同步',sending:'等待回执',stale:'请核对私有日记，勿重复记入',acknowledged:'已同步',changed:'本机有修改，需另行同步'};
      const note=photo?'<small class="nut-source" data-n-photo-status>照片估算'+
        (m.photoParts?.length?' · '+fmt(m.dishes[0].portionGrams,2)+' 克':'')+
        ' · '+(receipt[m.photoSync]||'无同步回执')+'</small>':'';
      const heading=genericTitles.has(m.name)?m.name:(m.mealType||m.mealTime||'餐食');
      const value=m.source?m.source.actual.kcal:m.labelValues?.kcal??(m.totalsKnown?m.totals?.kcal:null);
      const kcal=value!=null
        ?(m.source?.complete.kcal===false?'<small>已知</small> ':'')+fmt(value,2)+' <small>千卡</small>'
        :'<small>营养待补</small>';
      return '<article class="nut-meal" tabindex="-1" data-rv-row="'+m.id+'"><div><h3>'+html(heading)+'</h3><strong>'+kcal+'</strong></div>'
        +(names.length?'<ul>'+names.map((name,i)=>dishDetails(m,m.dishes?.[i],name,i)).join('')+'</ul>':'<p>待补菜名</p>')
        +note+(m.notes?'<p>'+html(m.notes)+'</p>':'')
        +'<footer>'+btn('edit-meal','编辑',m.id)+btn('delete-meal','删除',m.id)+'</footer></article>';
    }).join('');
    const hasPlans=!!d.budget?.plans.length;
    const remaining=d.budget?.remaining.kcal,over=d.aboveKcal>0?'超出目标上限 '+fmt(d.aboveKcal,2)+' 千卡':'';
    const single=!hasPlans&&remaining!=null;
    const difference=single?'<span data-budget="available" data-over="'+(remaining<0)+'">'+
      (remaining<0?'超出 ':'剩余可安排 ')+'<b>'+fmt(Math.abs(remaining),2)+'</b> 千卡</span>'+
      (over?' · '+over:''):estimate?'仅供配餐参考':hasPlans&&remaining!=null?over:html(dayDiff(d));
    const back=p.fromActivity?'<button class="nut-small nut-return" type="button" data-n-return-activity>返回训练对照</button>':'';
    return '<section class="fx-card nut-details" aria-label="当日餐食" tabindex="-1"><header class="nut-card-header"><div><h2>'+sm(d.date)+'的饮食</h2><span class="nut-chip" data-n-status="'+knownStatus(d.status)+'">'+dot(d.status)+statusLabel(d)+'</span></div><div class="nut-tools nut-day-actions">'+back+'<button class="nut-small" type="button" data-share-period="day" data-share-date="'+d.date+'">分享这一天</button><button class="nut-small" type="button" data-notebook-export="'+d.date+'">导出文本</button></div></header>'
      +'<div class="nut-facts"><div><div class="nut-kcal"><b>'+fmt(d.known?.kcal??d.kcal,2)+'</b><span>千卡'+(d.estimated?' · 含估算':'')+'</span></div><div class="nut-readout"><span>'+ targetLabel+'</span>'+(difference?'<strong>'+difference+'</strong>':'')+'</div>'
      +(d.target!=null?'<p class="nut-limits">参考范围 '+fmt(d.low)+' 至 '+fmt(d.high)+' 千卡</p>':'')
      +'</div><div class="nut-macros">'+[['protein','蛋白质'],['carbs','碳水'],['fat','脂肪']].map(([k,l])=>{
        const target=estimate?current[k]:d.targets?.[k];
        const complete=d.completeByNutrient?.[k],amount=totals[k];
        const percentage=amount!=null&&target>0?Math.min(100,100*amount/target):null;
        const left=d.budget?.remaining[k]??d.remaining?.[k];
        const help=d.pending||d.failed?statusLabel(d):amount==null?list.length?'待补':'未记':!complete?'已知小计':left==null?'无目标':
          (left<0?'超出 ':'余 ')+fmt(Math.abs(left),2)+' 克';
        return '<button type="button" data-n-jump-metric="'+k+'" title="查看'+l+'趋势"><small>'+l+' ↗</small><span>'+fmt(amount,2)+' <em>克</em></span>'
          +(percentage!==null?'<div class="nut-macro-track"><span style="width:'+percentage+'%"></span></div>':'')
          +'<small>'+(target!=null?(estimate?'估算 ':'目标 ')+fmt(target,2)+' 克<br>':'')+help+'</small></button>';
      }).join('')+'</div></div>'
      +(hasPlans?budgetMarkup(d.budget,'',d.displayTimes):'')
      +'<div class="nut-tools"><button type="button" class="fx-btn fx-secondary" data-fx="meal">添加这天的餐食</button><button type="button" class="fx-btn fx-secondary" data-fx="photo">拍照识别</button>'+(list.length&&!failed?'<button type="button" class="nut-small" data-n-confirm="'+(!d.completed)+'">'+(d.completed?'撤销记完':'本日记完')+'</button>':'')+'</div>'
      +(!d.pending?planned(d.date,ctx,d.date===ctx.state.today&&!d.completed&&!failed,d.displayTimes):'')
      +(records?'<div class="nut-records">'+records+'</div>':'<p class="nut-empty">这一天还没有餐食记录。</p>')+links(d,ctx)+'</section>';
  }
  function render(container,ctx){
    const p=newPrefs(ctx),today=ctx.state.today,groups=group(ctx.state.meals||[]);
    const root=document.createElement('div');root.className='fx-page nut-page';container.replaceChildren(root);
    let rows=new Map(),trends={},sources={},failed=false,version=0,ready=false;
    function revealPoint(){
      const strip=root.querySelector('.nut-chart-scroll');
      const column=strip?.querySelector('[aria-pressed=true]');
      if(!column||strip.clientWidth>=strip.scrollWidth)return;
      const selected=column.getBoundingClientRect(),viewport=strip.getBoundingClientRect();
      if(selected.left<viewport.left||selected.right>viewport.right)
        strip.scrollLeft+=selected.left-viewport.left+(selected.width-viewport.width)/2;
    }
    const watcher=new ResizeObserver(()=>{if(root.isConnected)revealPoint();else watcher.disconnect()});
    watcher.observe(root);
    function gets(date){
      const d=rows.get(date);
      if(d)return {...d,kcal:d.known.kcal};
      const list=groups.get(date)||[];
      // Keep original meals operable while totals are loading; never approximate them in the browser.
      return {date,target:null,low:null,high:null,completed:false,mealCount:list.length,known:{},kcal:null,
        status:failed?'unavailable':'loading',pending:!failed,failed};
    }
    function draw(focus){
      const d=gets(p.selected),mode=ctx.viewMode||ctx.state.profile.viewMode;
      const meals=(groups.get(d.date)||[]).map(meal=>({...meal,source:sources[meal.id]}));
      root.innerHTML='<header class="fx-head nut-head"><div><div class="fx-kicker"><i></i>'+(ctx.mode==='personal'?'个人档案':'演示数据')+'</div><h1>饮食日记</h1></div><div class="nut-head-actions"><button type="button" class="fx-btn fx-secondary" data-fx="diet-patterns">饮食模式资料库</button><button type="button" class="fx-btn fx-secondary" data-action="next-meal">下一餐</button><button type="button" class="fx-btn fx-secondary" data-photo-archive>打包饮食</button><button type="button" class="fx-btn fx-secondary" data-fx="meal-photo-gallery">饮食照片</button><button type="button" class="fx-btn fx-primary" data-fx="meal">'+(window.btIcon?window.btIcon('plus',16):'＋')+'记录饮食</button></div></header>'
        +(mode==='goal'?'<div class="nut-guidance"><span>图表按日期展示当时生效的能量目标。</span><button class="nut-text" type="button" data-n-plan>查看能量建议</button></div>':'')
        +(failed?'<div class="nut-guidance" role="status"><span>暂时无法读取每日目标，餐食记录仍可查看。</span><button class="nut-text" data-n-retry>重新读取</button></div>':'')
        +(window.ByTimeReviews?.tools(ctx,d.date,'meal')||'')+chart(p,gets,trends[p.end]?.[p.span],meals)+'<div class="nut-day-view">'+calendar(p,ctx,gets,groups)+mealDetails(d,meals,ctx,failed||!ready,p)+'</div>';
      if(ready||failed)window.ByTimeReviews?.badge(root);
      for(const card of root.querySelectorAll('[data-menu]')){
        const plan=ctx.state.plannedMeals.find(m=>m.date===p.selected&&m.key===card.dataset.menu);
        if(plan)menuEditor(card,p,ctx,plan);
      }
      if(focus)root.querySelector(focus)?.focus({preventScroll:true});
      revealPoint();
      if(ready&&p.focusPlan==='details'){
        p.focusPlan=null;
        jumpToDetails();
      }else if(ready&&p.focusPlan){
        const selected=[...root.querySelectorAll('[data-menu]')].find(el=>el.dataset.menu===p.focusPlan);
        p.focusPlan=null;
        if(selected){selected.scrollIntoView({block:'center'});selected.focus({preventScroll:true})}
        else ctx.toast?.('该计划已更新，请核对当天记录。');
      }else if(ready&&p.opened?.date===p.selected){
        const {id,index,focus:restore}=p.opened;
        revealMeal(id,index,restore&&!focus);
      }
    }
    root.addEventListener('toggle',event=>{
      const dish=event.target, row=dish.closest?.('[data-rv-row]');
      if(!row||!dish.hasAttribute('data-n-dish')||!root.contains(dish))return;
      const id=Number(row.dataset.rvRow),index=Number(dish.dataset.nDish);
      if(dish.open)p.opened={date:p.selected,id,index,focus:false};
      else if(p.opened?.id===id&&p.opened.index===index)p.opened=null;
    },true);
    function revealMeal(id,index=0,focus=true){
      const entry=root.querySelector('[data-rv-row="'+id+'"]');
      if(!entry){p.opened=null;return}
      const dish=entry.querySelector('[data-n-dish="'+index+'"]');
      if(dish)dish.open=true;
      p.opened={date:p.selected,id,index,focus:false};
      if(focus){entry.focus({preventScroll:true});entry.scrollIntoView({block:'center'})}
    }
    async function load(focus){const seq=++version,end=mins([last(p.month),p.end].sort().at(-1),today);ready=false;
      // Include the earliest selectable day of a full previous month and its own 28-day window.
      try{const res=await ctx.api('energy?date='+end+'&days=85&trend=1');
        if(seq!==version||!root.isConnected)return;
        if(!ctx.state.mealSnapshot||ctx.state.mealSnapshot!==res.mealSnapshot||
            !ctx.state.profileRevision||ctx.state.profileRevision!==res.profileRevision){
          if(!ctx.state.mealSnapshot||p.lastMismatch!=null)throw Error('请重新读取餐食。');
          p.lastMismatch=ctx.state.mealSnapshot;
          await ctx.refresh();
          if(root.isConnected)throw Error('请重新读取餐食。');
          return;
        }
        p.lastMismatch=null;
        rows=new Map(res.items.map(d=>[d.date,d]));trends=res.trends||{};sources=res.sources||{};failed=false;ready=true;
      }catch{if(seq!==version||!root.isConnected)return;rows=new Map();trends={};sources={};failed=true;ready=true}
      draw(focus);
    }
    function setDay(date,fromChart=false){p.selected=date;const m=monthOf(date),changed=m!==p.month;p.month=m;
      p.opened=null;p.focusPlan=null;
      if(!fromChart)p.end=date;
      const target='[data-n-'+(fromChart?'point':'day')+'="'+date+'"]';
      if(changed){ready=false;draw();load(target)}else draw(target);
    }
    function setMonth(m){const end=mins(last(m),today),destination=mins(m+'-'+p.selected.slice(8,10),end);setDay(destination)}
    function jumpToDetails(){
      if(!ready)p.focusPlan='details';
      const details=root.querySelector('.nut-details');
      details?.scrollIntoView({block:'start'});
      details?.focus({preventScroll:true});
    }
    root.onkeydown=e=>{
      const current=e.target.closest('[data-n-point]');
      if(!current||!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
      e.preventDefault();
      const bars=[...root.querySelectorAll('[data-n-point]')];
      const i=bars.indexOf(current),next=e.key==='Home'?0:e.key==='End'?bars.length-1:i+(e.key==='ArrowRight'?1:-1);
      if(bars[next])setDay(bars[next].dataset.nPoint,true);
    };
    root.onchange=e=>{if(e.target.matches('[data-n-month]'))setMonth(e.target.value)};
    root.onclick=async e=>{
      const b=e.target.closest('button');if(!b||b.disabled)return;
      if(b.dataset.nMetric){p.metric=b.dataset.nMetric;draw('[data-n-metric="'+p.metric+'"]');return}
      if(b.hasAttribute('data-n-return-activity')){
        const days=p.span===14?28:p.span,end=shift('1900-01-01',days-1);
        p.fromActivity=false;
        window.ByTimeActivityTrends.focusNutrition(ctx,p.selected,days,end>p.end?end:p.end);
        return;
      }
      if(b.dataset.nJumpMetric){
        p.metric=b.dataset.nJumpMetric;draw('[data-n-metric="'+p.metric+'"]');
        root.querySelector('.nut-chart-card').scrollIntoView({block:'start'});return;
      }
      if(b.hasAttribute('data-n-source'))return revealMeal(Number(b.dataset.nSource));
      if(b.dataset.nPlanSource||b.dataset.nChartPlan){
        const item=[...root.querySelectorAll('[data-menu]')].find(el=>el.dataset.menu===(b.dataset.nPlanSource||b.dataset.nChartPlan));
        if(item){item.scrollIntoView({block:'center'});item.focus({preventScroll:true})}
        return;
      }
      if(b.hasAttribute('data-n-change-plan')){
        const key=b.closest('[data-menu]').dataset.menu;
        const plan=ctx.state.plannedMeals.find(m=>m.date===p.selected&&m.key===key);
        if(plan&&p.selected===today)window.ByTimeNextMeal.open({...ctx,mealSlot:plan.name,replaceMeal:key});
        return;
      }
      if(b.hasAttribute('data-n-portion')){
        p.opened={date:p.selected,id:Number(b.dataset.mid),index:Number(b.dataset.nPortion),focus:true};
        window.ByTimeFeatures.open('meal-portion',ctx,{meal:Number(b.dataset.mid),dish:Number(b.dataset.nPortion),item:Number(b.dataset.item)});return
      }
      if(b.dataset.fx){
        if(b.dataset.fx==='edit-meal')p.opened={date:p.selected,id:Number(b.dataset.mid),
          index:p.opened?.id===Number(b.dataset.mid)?p.opened.index:0,focus:true};
        window.ByTimeFeatures.open(b.dataset.fx,{...ctx,entryDate:p.selected},Number(b.dataset.mid));return
      }
      if(b.hasAttribute('data-n-today')){setDay(today);return}
      if(b.dataset.nDay){setDay(b.dataset.nDay);if(!matchMedia('(max-width: 600px)').matches)jumpToDetails();return}
      if(b.dataset.nWeekDay){setDay(b.dataset.nWeekDay);jumpToDetails();return}
      if(b.dataset.nPoint){setDay(b.dataset.nPoint,true);jumpToDetails();return}
      if(b.dataset.nShift){setMonth(nextMonth(p.month,Number(b.dataset.nShift)));return}
      if(b.dataset.nSpan){
        p.span=Number(b.dataset.nSpan);
        // Narrowing a chart must not strand its selected day outside the
        // window (which would also leave every column out of the tab order).
        if(p.selected<shift(p.end,1-p.span))p.end=shift(p.selected,p.span-1);
        draw('[data-n-span="'+p.span+'"]');return
      }
      if(b.hasAttribute('data-n-plan')){ctx.navigate('home');return}
      if(b.hasAttribute('data-n-retry')){p.lastMismatch=null;ctx.refresh().catch(()=>ctx.toast?.('请稍后重新读取。'));return}
      if(b.hasAttribute('data-n-confirm')){b.disabled=true;const date=p.selected,completed=b.dataset.nConfirm==='true';
        const dayRevision=rows.get(date)?.revision;
        if(!ready||failed||!dayRevision){b.disabled=false;ctx.toast?.('请重新读取当天记录。');return}
        try{await ctx.api('nutrition-day',{method:'PUT',body:JSON.stringify({date,completed,dayRevision})});await ctx.refresh();ctx.toast?.(completed?'已确认本日饮食记录。':'已撤销记完标记。')}
        catch(err){
          b.disabled=false;
          if(err.status===409)await ctx.refresh().catch(()=>{});
          ctx.toast?.(err.message||'保存失败，请重试。');
        }
      }
    };
    draw();load();return true;
  }
  window.ByTimeNutrition=Object.freeze({render,selectDate,budgetMarkup,planAlert});
})();
