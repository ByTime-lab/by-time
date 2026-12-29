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
  const names={below:'低于范围',within:'范围内',above:'高于范围',empty:'未记录',partial:'未记完',unknown:'目标未知'};
  const knownStatus=s=>Object.hasOwn(names,s)?s:'unknown';
  const statusLabel=d=>d.status==='unknown'&&d.unknownMeals?'营养待补':names[knownStatus(d.status)];
  const dot=s=>'<i class="nut-dot" data-status="'+knownStatus(s)+'" aria-hidden="true"></i>';
  const nutrientNames={kcal:'能量',protein:'蛋白质',carbs:'碳水',fat:'脂肪'};
  const sourceNames={weighed:'称重',estimate:'估算',recipe:'菜品参考',reference:'资料库',label:'标签',photo:'照片估算'};
  function dayDiff(d) {
    if(d.kcal==null)return d.unknownMeals?'尚未填写营养':'尚无餐食记录';
    const prefix=d.unknownMeals?'仅计已知营养，':d.completed?'':'截至目前，';
    if(d.completeByNutrient?.kcal===false)return '仅计已知营养，待补食材';
    if(d.target==null)return prefix+'历史目标未知，暂不判定';
    const diff=d.remaining?.kcal;
    if(diff==null)return prefix+'待补';
    if(diff===0)return prefix+'与目标相同';
    const excess=(d.known.kcal-d.high);
    return prefix+(diff>0?'距目标还差 ':'超过目标值 ')+fmt(Math.abs(diff),2)+' 千卡'
      +(excess>0?' · 超出目标上限 '+fmt(excess,2)+' 千卡':'');
  }
  function newPrefs(ctx) {
    let p=prefs.get(ctx.mode);
    if(!p){const t=ctx.state.today;p={selected:t,month:monthOf(t),end:t,span:7,metric:"kcal"};prefs.set(ctx.mode,p)}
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
    return name&&!genericTitles.has(name)?[name]:[];
  }
  function labelsFor(meals){
    return [...new Set(meals.flatMap(m=>{const names=dishes(m);return names.length?names:['待补菜名']}))];
  }
  function previewDishes(foods,limit){
    return foods.slice(0,limit).map(name=>'<span>'+html(name)+'</span>').join('');
  }
  function selectDate(ctx,value,focusPlan=null){
    if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value)||!Number.isFinite(epoch(value))||iso(epoch(value))!==value)return;
    const selected=mins(value,todayOf(ctx));
    Object.assign(newPrefs(ctx),{selected,month:monthOf(selected),end:selected,focusPlan});
  }
  // Day history and next-meal previews render the same server projection.
  // The formulas, including partial labels and releases, live in meal_budget.py.
  function budgetMarkup(budget,mealName=''){
    if(!budget)return '';
    const {status,plans,released,remaining,reserved,available}=budget;
    const inPreview=!!mealName,empty=status==='empty',unknown=status==='unknown';
    const suffix=k=>k==='kcal'?'千卡':'克';
    const missing=k=>empty?'未记':unknown||!budget.completeByNutrient[k]?'待补':'无目标';
    const signed=(key,v,unit=false)=>{
      if(v==null)return '<b>'+missing(key)+'</b>';
      return (v<0?'<em>超出</em> ':'')+'<b>'+fmt(Math.abs(v),2)+'</b>'+(unit?' '+suffix(key):'');
    };
    const todayLabel=empty?'当日目标':inPreview?'今日剩余':'当日剩余';
    const labels={targets:'目标',actual:'实吃',remaining:todayLabel,
      reserved:plans.length===1?plans[0].name+'预留':'计划预留',available:mealName+'可安排'};
    const shown=empty?'targets':'remaining';
    const info=empty?'未记餐 · 按目标安排':unknown?'待补营养':status==='partial'?'部分已知':
      (budget.estimated?'含估算 · ':'')+(budget.completed?'已记完':'未记完');
    const chip=(field,value)=>'<div data-budget="'+field+'" data-over="'+(value<0)+'"><span>'+labels[field]+
      '</span><strong>'+signed('kcal',value)+'</strong></div>';
    const summary=chip(shown,empty?budget.targets.kcal:remaining.kcal)+chip('reserved',reserved.kcal)+chip('available',available.kcal);
    const columns=Object.entries(nutrientNames).map(([k,v])=>'<th scope="col">'+v+'<small>'+suffix(k)+'</small></th>').join('');
    const rows=['targets','actual','remaining','reserved','available'].map(field=>{
      const cells=Object.keys(nutrientNames).map(k=>{
        const v=budget[field][k];
        const amount=field==='targets'&&v==null?'—':
          field==='actual'&&v!=null&&!budget.completeByNutrient[k]?'已知 '+fmt(v,2):signed(k,v);
        return '<td data-over="'+(v<0)+'">'+amount+'</td>';
      }).join('');
      return '<tr data-budget-row="'+field+'"><th scope="row">'+
        ({remaining:'剩余',reserved:'预留',available:'可安排'}[field]||labels[field])+'</th>'+cells+'</tr>';
    }).join('');
    const sources=plans.map(p=>'<button type="button" data-n-plan-source="'+html(p.key)+'">'+
      html(p.name)+(p.start?' '+html(p.start):'')+' · '+fmt(p.totals.kcal,2)+' 千卡</button>').join('');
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
  function chart(p,gets) {
    const key=p.metric, title=nutrientNames[key], suffix=key==='kcal'?'千卡':'克';
    const values=Array.from({length:p.span},(_,i)=>gets(shift(p.end,i+1-p.span))).map(d=>{
      const target=d.targets?.[key],value=d.known?.[key],complete=!!d.completeByNutrient?.[key];
      const status=key==='kcal'?d.status:!d.mealCount?'empty':!d.completed?'partial':!complete||!target?'unknown'
        :value<target*.9?'below':value>target*1.1?'above':'within';
      const reserved=d.budget?.plans.length?d.budget.reserved[key]:null;
      return {...d,target,value,complete,status,reserved};
    });
    const recorded=values.filter(d=>d.mealCount>0).length;
    const full=values.filter(d=>d.completed&&d.complete&&d.value!=null);
    const mean=full.length?fmt(full.reduce((s,d)=>s+d.value,0)/full.length,1)+' '+suffix:'—';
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
      const desc=d.date.slice(0,4)+'年'+sm(d.date)+'，'+title+' '+amount+(d.estimated?'，含估算':'')+
        (d.target==null?'，无目标':'，目标 '+fmt(d.target,2)+' '+suffix)+
        (delta!=null&&d.complete?(delta<0?'，超出 ':'，余 ')+fmt(Math.abs(delta),2)+' '+suffix:'')+
        (d.reserved==null?'':'，计划预留 '+fmt(d.reserved,2)+' '+suffix)+
        (d.mealCount?'，'+(d.completed?'已记完':'未记完'):'');
      const state=d.value==null?(d.mealCount?'missing':'empty'):d.value===0?'zero':'known';
      const plan=d.reserved==null?'':'<span class="nut-hatch" data-n-reserved="'+d.reserved+
        '" aria-hidden="true" style="height:'+(d.reserved/ceiling*100).toFixed(3)+'%"></span>';
      return '<button type="button" data-n-point="'+d.date+'" data-n-state="'+state+'" aria-pressed="'+(d.date===p.selected)+
        '" tabindex="'+(d.date===p.selected?'0':'-1')+'" aria-label="'+html(desc)+'" title="'+html(desc)+'">'+
        '<span class="nut-column" data-status="'+status+'" style="height:'+rate.toFixed(3)+'%"></span>'+plan+'</button>';
    }).join('');
    const labels=values.map((d,i)=>'<span>'+(i===0||i===values.length-1||i===Math.floor(values.length/2)?Number(d.date.slice(5,7))+'/'+num(d.date):'')+'</span>').join('');
    const chosen=values.find(d=>d.date===p.selected);
    const readout=chosen?.value==null?(chosen?.mealCount?'待补':'未记录'):
      (chosen.complete?'':'已知 ')+fmt(chosen.value,2)+' '+suffix+(chosen.estimated?' · 估算':'');
    const goal=chosen?.target==null?'无已存目标':'目标 '+fmt(chosen.target,2)+' '+suffix;
    const gap=chosen?.complete?chosen.remaining?.[key]:null;
    const balance=gap==null?'':gap===0?'达到目标':(gap<0?'超出 ':'余 ')+fmt(Math.abs(gap),2)+' '+suffix;
    const progress=chosen?.mealCount?(chosen.completed?(chosen.complete?'已记完':'营养待补'):'未记完'):'';
    const range=day=>(values[0].date.slice(0,4)===values.at(-1).date.slice(0,4)?'':day.slice(0,4)+'年')+sm(day);
    return `<section class="fx-card nut-chart-card" aria-label="摄入趋势">
      <header class="nut-card-header"><h2>摄入趋势</h2><div class="nut-segments" role="group" aria-label="趋势天数">
        ${[1,7,14,28].map(v=>`<button type="button" data-n-span="${v}" aria-pressed="${v===p.span}">${v===1?'单日':v+' 天'}</button>`).join('')}</div></header>
      <div class="nut-metric-row"><div class="nut-segments" role="group" aria-label="营养指标">${Object.entries(nutrientNames).map(([k,label])=>
        `<button type="button" data-n-metric="${k}" aria-pressed="${k===key}">${label}</button>`).join('')}</div>
        <div class="nut-mean">有记录 ${recorded} 天 · 有效 ${full.length} 天 · 日均 <b>${mean}</b></div></div>
      <div class="nut-chart-top">
        <div data-n-readout aria-live="polite">
          <span>${sm(p.selected)} · ${title} <b>${readout}</b></span>${progress?`<small>${progress}</small>`:''}
          ${chosen?.reserved==null?'':`<span class="nut-reserved"><i class="nut-hatch"></i>预留 ${fmt(chosen.reserved,2)} ${suffix}</span>`}
          <span class="nut-chart-goal">${goal}${balance?` · <strong data-over="${gap<0}">${balance}</strong>`:''}</span>
        </div>
        <span>${p.span===1?'单日':range(values[0].date)+' 至 '+range(values.at(-1).date)}（${suffix}）</span></div>
      <div class="nut-chart"><div class="nut-y"><span>${fmt(ceiling)}</span><span>${fmt(ceiling/2,1)}</span><span>0</span></div>
        <div><div class="nut-plot"><div class="nut-bars" style="--count:${p.span}" role="group" aria-label="${title}，左右键选日期，回车查看餐食">${rows}</div>
        <svg class="nut-target-line" aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none"><path d="${path}" vector-effect="non-scaling-stroke"/></svg></div>
        <div class="nut-x" style="--count:${p.span}">${labels}</div></div></div>
      ${legend(hasPlans)}<details class="nut-help"><summary>统计口径</summary>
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
  function links(d,ctx){
    const workouts=ctx.state.workouts.filter(w=>w.date===d.date&&(w.completedSets>0||w.done));
    const volume=workouts.reduce((t,w)=>t+(w.volume||0),0);
    const photos=(ctx.state.mealPhotos||[]).filter(p=>p.date===d.date);
    const thumbs=photos.slice(0,6).map(p=>{
      const source='/api/meal-photos/'+encodeURIComponent(p.id)+'?mode='+encodeURIComponent(ctx.mode);
      return '<img loading="lazy" decoding="async" src="'+source+'" alt="当日餐食照片">';
    }).join('');
    return '<div class="nut-day-links">'
      +'<div class="nut-linked-training"><div><b>当天训练</b><p>'+(workouts.length?'已练 '+workouts.length+' 项'+(volume>0?' · 负重训练量 '+fmt(volume,1)+' 公斤':''):'当天暂无训练记录')+'</p></div>'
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
  function planned(date,ctx,allowSwap) {
    const plans=(ctx.state.plannedMeals||[]).filter(m=>m.date===date);
    if(!plans.length)return '';
    return '<section aria-label="待用餐" class="nut-records">'+plans.map(p=>
      '<article class="nut-meal" tabindex="-1" data-menu="'+p.key+'"><div><h3>'+html((p.start||'')+' '+p.name)+' · 计划</h3>'+
      '<strong>约 '+fmt(p.totals.kcal)+' <small>千卡</small></strong></div><ul>'+
      p.items.map((item,i)=>'<li>'+html(item.name)+' <small>'+fmt(item.grams,2)+' 克</small></li>').join('')+'</ul>'+
      '<details><summary>核对实际份量</summary><div class="fx-fieldgrid">'+
      p.items.map((item,i)=>'<label class="fx-field"><span>'+html(item.name)+'（克）</span><input type="number" min=".1" max="10000" step=".01" required data-grams="'+i+'" value="'+item.grams+'"></label>').join('')+'</div></details>'+
      linkOptions(p,ctx)+'<footer><span>未计入摄入</span>'+
      (allowSwap?'<button type="button" class="nut-text" data-n-change-plan>换一餐</button>':'')+
      '<button type="button" class="nut-text" data-menu-action="skip">跳过</button>'+
      '<button type="button" class="nut-text" data-menu-action="eat">'+(p.matchedMealIds?.length?'额外吃了一份':'确认吃过')+'</button></footer></article>').join('')+'</section>';
  }
  function mealDetails(d,list,ctx,failed) {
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
      if(!dish)return '<li>'+html(name)+'</li>';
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
    const current=d.date===ctx.state.today&&ctx.state.dailyTargets;
    const estimate=!!current&&ctx.state.nutritionMode==='自动';
    const targetLabel=estimate?(current.kcal==null?'配餐资料待补':'配餐估算 '+fmt(current.kcal)+' 千卡'):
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
      const kcal=m.totals&&(m.totalsKnown!==false||m.items?.length||m.labelValues)
        ?(m.totalsKnown===false?'<small>部分约</small> ':'')+fmt(m.totals.kcal,2)+' <small>千卡</small>'
        :'<small>营养待补</small>';
      return '<article class="nut-meal" data-rv-row="'+m.id+'"><div><h3>'+html(heading)+'</h3><strong>'+kcal+'</strong></div>'
        +(names.length?'<ul>'+names.map((name,i)=>dishDetails(m,m.dishes?.[i],name,i)).join('')+'</ul>':'<p>待补菜名</p>')
        +note+(m.notes?'<p>'+html(m.notes)+'</p>':'')
        +'<footer>'+btn('edit-meal','编辑',m.id)+btn('delete-meal','删除',m.id)+'</footer></article>';
    }).join('');
    return '<section class="fx-card nut-details" aria-label="当日餐食" tabindex="-1"><header class="nut-card-header"><div><h2>'+sm(d.date)+'的饮食</h2><span class="nut-chip" data-n-status="'+knownStatus(d.status)+'">'+dot(d.status)+statusLabel(d)+'</span></div><div class="nut-tools nut-day-actions"><button class="nut-small" type="button" data-share-period="day" data-share-date="'+d.date+'">分享这一天</button><button class="nut-small" type="button" data-notebook-export="'+d.date+'">导出文本</button></div></header>'
      +'<div class="nut-facts"><div><div class="nut-kcal"><b>'+fmt(d.known?.kcal??d.kcal,2)+'</b><span>千卡'+(d.estimated?' · 含估算':'')+'</span></div><div class="nut-readout"><span>'+ targetLabel+'</span><strong>'+html(estimate?'仅供配餐参考':dayDiff(d))+'</strong></div>'
      +(d.target!=null?'<p class="nut-limits">参考范围 '+fmt(d.low)+' 至 '+fmt(d.high)+' 千卡</p>':'')
      +'</div><div class="nut-macros">'+[['protein','蛋白质'],['carbs','碳水'],['fat','脂肪']].map(([k,l])=>{
        const target=estimate?current[k]:d.targets?.[k];
        const complete=d.completeByNutrient?.[k],amount=totals[k];
        const percentage=amount!=null&&target>0?Math.min(100,100*amount/target):null;
        const left=d.budget?.remaining[k]??d.remaining?.[k];
        const help=amount==null?list.length?'待补':'未记':!complete?'已知小计':left==null?'无目标':
          (left<0?'超出 ':'余 ')+fmt(Math.abs(left),2)+' 克';
        return '<div><small>'+l+'</small><span>'+fmt(amount,2)+' <em>克</em></span>'
          +(percentage!==null?'<div class="nut-macro-track"><span style="width:'+percentage+'%"></span></div>':'')
          +'<small>'+(target!=null?(estimate?'估算 ':'目标 ')+fmt(target,2)+' 克<br>':'')+help+'</small></div>';
      }).join('')+'</div></div>'
      +((d.date===ctx.state.today||d.budget?.plans.length)?budgetMarkup(d.budget):'')
      +'<div class="nut-tools"><button type="button" class="fx-btn fx-secondary" data-fx="meal">添加这天的餐食</button><button type="button" class="fx-btn fx-secondary" data-fx="photo">拍照识别</button>'+(list.length&&!failed?'<button type="button" class="nut-small" data-n-confirm="'+(!d.completed)+'">'+(d.completed?'撤销记完':'本日记完')+'</button>':'')+'</div>'
      +planned(d.date,ctx,d.date===ctx.state.today&&!d.completed&&!failed)
      +(records?'<div class="nut-records">'+records+'</div>':'<p class="nut-empty">这一天还没有餐食记录。</p>')+links(d,ctx)+'</section>';
  }
  function render(container,ctx){
    const p=newPrefs(ctx),today=ctx.state.today,groups=group(ctx.state.meals||[]);
    const root=document.createElement('div');root.className='fx-page nut-page';container.replaceChildren(root);
    let rows=new Map(),failed=false,version=0,ready=false;
    function gets(date){
      const d=rows.get(date);
      const list=groups.get(date)||[];
      const known=list.filter(m=>m.totals&&(m.totalsKnown!==false||m.items?.length||m.labelValues));
      const unknownMeals=list.filter(m=>m.totalsKnown===false).length;
      const kcal=d?.known?.kcal??d?.kcal??(known.length?known.reduce((t,m)=>t+m.totals.kcal,0):null);
      return {date,target:null,low:null,high:null,completed:false,mealCount:list.length,known:{kcal},...d,kcal,unknownMeals,
        status:d?.status??(list.length?'partial':'empty')};
    }
    function draw(focus){
      const d=gets(p.selected),mode=ctx.viewMode||ctx.state.profile.viewMode;
      root.innerHTML='<header class="fx-head nut-head"><div><div class="fx-kicker"><i></i>'+(ctx.mode==='personal'?'个人档案':'演示数据')+'</div><h1>饮食日记</h1></div><div class="nut-head-actions"><button type="button" class="fx-btn fx-secondary" data-fx="diet-patterns">饮食模式资料库</button><button type="button" class="fx-btn fx-secondary" data-action="next-meal">下一餐</button><button type="button" class="fx-btn fx-secondary" data-photo-archive>打包饮食</button><button type="button" class="fx-btn fx-secondary" data-fx="meal-photo-gallery">饮食照片</button><button type="button" class="fx-btn fx-primary" data-fx="meal">'+(window.btIcon?window.btIcon('plus',16):'＋')+'记录饮食</button></div></header>'
        +(mode==='goal'?'<div class="nut-guidance"><span>图表按日期展示当时生效的能量目标。</span><button class="nut-text" type="button" data-n-plan>查看能量建议</button></div>':'')
        +(failed?'<div class="nut-guidance" role="status"><span>暂时无法读取每日目标，餐食记录仍可查看。</span><button class="nut-text" data-n-retry>重新读取</button></div>':'')
        +(window.ByTimeReviews?.tools(ctx,d.date,'meal')||'')+chart(p,gets)+'<div class="nut-day-view">'+calendar(p,ctx,gets,groups)+mealDetails(d,groups.get(d.date)||[],ctx,failed||!ready)+'</div>';
      if(ready||failed)window.ByTimeReviews?.badge(root);
      if(focus)root.querySelector(focus)?.focus({preventScroll:true});
      if(ready&&p.focusPlan==='details'){
        p.focusPlan=null;
        jumpToDetails();
      }else if(ready&&p.focusPlan){
        const selected=[...root.querySelectorAll('[data-menu]')].find(el=>el.dataset.menu===p.focusPlan);
        p.focusPlan=null;
        if(selected){selected.scrollIntoView({block:'center'});selected.focus({preventScroll:true})}
        else ctx.toast?.('该计划已更新，请核对当天记录。');
      }
    }
    async function load(focus){const seq=++version,end=mins([last(p.month),p.end].sort().at(-1),today);ready=false;
      try{const res=await ctx.api('energy?date='+end+'&days=63');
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
        rows=new Map(res.items.map(d=>[d.date,d]));failed=false;ready=true;
      }catch{if(seq!==version||!root.isConnected)return;rows=new Map();failed=true;ready=true}
      draw(focus);
    }
    function setDay(date,fromChart=false){p.selected=date;const m=monthOf(date),changed=m!==p.month;p.month=m;
      if(!fromChart)p.end=date;
      const target='[data-n-'+(fromChart?'point':'day')+'="'+date+'"]';if(changed){rows=new Map();draw();load(target)}else draw(target);
    }
    function setMonth(m){const end=mins(last(m),today),destination=mins(m+'-'+p.selected.slice(8,10),end);setDay(destination)}
    function jumpToDetails(){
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
      if(b.dataset.nPlanSource){
        const item=[...root.querySelectorAll('[data-menu]')].find(el=>el.dataset.menu===b.dataset.nPlanSource);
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
        window.ByTimeFeatures.open('meal-portion',ctx,{meal:Number(b.dataset.mid),dish:Number(b.dataset.nPortion),item:Number(b.dataset.item)});return
      }
      if(b.dataset.menuAction){
        const card=b.closest('[data-menu]'),action=b.dataset.menuAction;
        const plan=ctx.state.plannedMeals.find(m=>m.date===p.selected&&m.key===card.dataset.menu);
        if(!plan)return;
        const inputs=[...card.querySelectorAll('[data-grams]')];
        const invalid=inputs.find(x=>!x.validity.valid);
        if(action==='eat'&&invalid){card.querySelector('details').open=true;invalid.reportValidity();return}
        const items=plan.items.map((item,i)=>({foodId:item.foodId,grams:inputs[i].valueAsNumber}));
        const text=plan.items.map((x,i)=>x.name+' '+items[i].grams+' 克').join('、');
        const extra=action==='eat'&&!!plan.matchedMealIds?.length;
        const message=action==='link'?'关联这餐并完成计划？摄入量保持不变。':
          action==='eat'?(extra?'已有相同食物，确认还额外吃了 ':'确认已吃过 ')+text+'，并记入 '+p.selected+' 的'+plan.name+'？':
          '跳过 '+p.selected+' 的'+plan.name+'计划？已记录的饮食不受影响。';
        if(!confirm(message))return;
        const changes=action==='link'?{mealId:Number(b.dataset.mealId)}:action==='eat'?{items,extra}:{};
        b.disabled=true;
        try{const result=await ctx.api('meal-plans',{method:'POST',body:JSON.stringify({date:p.selected,key:plan.key,token:plan.token,action,...changes,confirm:true})});
          await ctx.refresh();ctx.toast?.(result.changed?'已处理，记录有变动，请核对当天。':action==='link'?'已关联，无新增摄入。':action==='eat'?'已记入当天饮食。':'已跳过这餐计划。')}
        catch(err){b.disabled=false;ctx.toast?.(err.message||'请刷新后重试。')}
        return;
      }
      if(b.dataset.fx){window.ByTimeFeatures.open(b.dataset.fx,{...ctx,entryDate:p.selected},Number(b.dataset.mid));return}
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
  window.ByTimeNutrition=Object.freeze({render,selectDate,budgetMarkup});
})();
