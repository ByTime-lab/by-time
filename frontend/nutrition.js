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
  function dayDiff(d) {
    if(d.kcal==null)return d.unknownMeals?'尚未填写营养':'尚无餐食记录';
    if(d.unknownMeals&&d.target==null)return '仅显示已知营养，历史目标未知';
    if(d.target==null)return '历史目标未知，暂不判定';
    const prefix=d.unknownMeals?'仅计已知营养，':d.completed?'':'截至目前，';
    const diff=Math.round(d.kcal-d.target),gap=Math.round(d.kcal-d.high);
    if(d.high!=null&&gap>0)return prefix+'超出目标上限 '+fmt(gap)+' 千卡';
    return prefix+(diff===0?'与目标相同':(diff<0?'距目标还差 ':'超过目标值 ')+fmt(Math.abs(diff))+' 千卡');
  }
  function newPrefs(ctx) {
    let p=prefs.get(ctx.mode);
    if(!p){const t=ctx.state.today;p={selected:t,month:monthOf(t),end:t,span:7};prefs.set(ctx.mode,p)}
    return p;
  }
  function group(list){const groups=new Map();for(const m of list){if(!groups.has(m.date))groups.set(m.date,[]);groups.get(m.date).push(m)}return groups}
  const mins=(a,b)=>a<b?a:b;
  const todayOf=ctx=>ctx.state.today;
  const genericTitles=new Set(['早餐','早午餐','早饭','午餐','午饭','中餐','晚餐','晚饭','加餐','夜宵','餐食','未命名','其他']);
  function dishes(meal){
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
  function selectDate(ctx,value){
    if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value)||!Number.isFinite(epoch(value))||iso(epoch(value))!==value)return;
    const selected=mins(value,todayOf(ctx));
    Object.assign(newPrefs(ctx),{selected,month:monthOf(selected),end:selected});
  }
  function legend(){
    return '<div class="nut-legend" aria-label="摄入状态图例"><span><i class="nut-dash"></i>目标线</span>'
      +['below','within','above','partial'].map(s=>'<span>'+dot(s)+(s==='partial'?'未判定':names[s])+'</span>').join('')+'</div>';
  }
  function chart(p,gets) {
    const values=Array.from({length:p.span},(_,i)=>gets(shift(p.end,i+1-p.span)));
    const max=Math.max(1,...values.flatMap(d=>[d.kcal||0,d.target||0]));
    const unit=max>=2500?1000:max>=1000?500:max>=250?100:max>=50?25:10;
    const ceiling=Math.ceil(max/unit)*unit, y=v=>100-v/ceiling*100, dx=100/values.length;
    let path='',prev=null;
    values.forEach((d,i)=>{
      if(d.target==null){prev=null;return}
      const x=i*dx,cur=y(d.target);
      path+=(prev===null?'M '+x+' '+cur:' V '+cur)+' H '+((i+1)*dx)+' ';prev=cur;
    });
    const rows=values.map(d=>{
      const status=knownStatus(d.status),rate=d.kcal==null?0:Math.min(100,d.kcal/ceiling*100);
      const desc=sm(d.date)+'，'+(d.kcal==null?(d.unknownMeals?'营养待补':'未记录'):fmt(d.kcal)+' 千卡')+'，'+statusLabel(d);
      return '<button type="button" data-n-point="'+d.date+'" aria-pressed="'+(d.date===p.selected)+'" aria-label="'+html(desc)+'" title="'+html(desc)+'"><span class="nut-column" data-status="'+status+'" style="height:'+rate.toFixed(3)+'%"></span></button>';
    }).join('');
    const labels=values.map((d,i)=>'<span>'+(i===0||i===values.length-1||i===Math.floor(values.length/2)?Number(d.date.slice(5,7))+'/'+num(d.date):'')+'</span>').join('');
    return '<section class="fx-card nut-chart-card"><header class="nut-card-header"><div><small>每日记录</small><h2>能量趋势</h2></div><div class="nut-segments" role="group" aria-label="趋势天数">'+[7,14,28].map(v=>'<button type="button" data-n-span="'+v+'" aria-pressed="'+(v===p.span)+'">'+(v===7?'七天':v===14?'十四天':'二十八天')+'</button>').join('')+'</div></header>'
      +'<div class="nut-chart-top"><span>能量（千卡）</span><span>'+sm(values[0].date)+' 至 '+sm(values.at(-1).date)+'</span></div>'
      +'<div class="nut-chart"><div class="nut-y"><span>'+fmt(ceiling)+'</span><span>'+fmt(ceiling/2)+'</span><span>0</span></div><div><div class="nut-plot"><div class="nut-bars" style="--count:'+p.span+'">'+rows+'</div><svg class="nut-target-line" aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none"><path d="'+path+'" vector-effect="non-scaling-stroke"/></svg></div><div class="nut-x" style="--count:'+p.span+'">'+labels+'</div></div></div>'
      +legend()+'<p class="nut-help">虚线是各日生效的能量目标。记完全天后，按目标上下各一成的范围着色。</p></section>';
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
      const lab=sm(date)+(isToday?'，今天':'')+'，'+(future?'未来日期':statusLabel(d))+'，'+(foods.join('、')||'暂无餐食');
      const label=html(lab),title=foods.length?' title="'+label+'"':'';
      const dateBadge=isToday?' aria-current="date"':'';
      const monthMore=foods.length>2?'<small class="nut-cell-more" aria-hidden="true">＋'+fmt(foods.length-2)+'</small>':'';
      cells+='<button class="nut-cell'+(list.length?' nut-cell-filled':'')+'" type="button" data-n-day="'+date+
        '" aria-label="'+label+'" aria-pressed="'+active+'"'+dateBadge+title+(future?' disabled':'')+
        '><span class="nut-day-no"><b>'+i+'</b>'+monthMore+(list.length?dot(s):'')+'</span>'+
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
  function planned(date,ctx) {
    const plans=(ctx.state.plannedMeals||[]).filter(m=>m.date===date);
    if(!plans.length)return '';
    return '<section aria-label="待用餐" class="nut-records">'+plans.map(p=>
      '<article class="nut-meal" data-menu="'+p.key+'"><div><h3>'+html((p.start||'')+' '+p.name)+' · 计划</h3>'+
      '<strong>约 '+fmt(p.totals.kcal)+' <small>千卡</small></strong></div><ul>'+
      p.items.map((item,i)=>'<li>'+html(item.name)+' <small>'+fmt(item.grams,2)+' 克</small></li>').join('')+'</ul>'+
      '<details><summary>核对实际份量</summary><div class="fx-fieldgrid">'+
      p.items.map((item,i)=>'<label class="fx-field"><span>'+html(item.name)+'（克）</span><input type="number" min=".1" max="10000" step=".01" required data-grams="'+i+'" value="'+item.grams+'"></label>').join('')+'</div></details>'+
      '<footer><span>未计入摄入</span><button type="button" class="nut-text" data-menu-action="skip">跳过</button><button type="button" class="nut-text" data-menu-action="eat">确认吃过</button></footer></article>').join('')+'</section>';
  }
  function mealDetails(d,list,ctx,failed) {
    const known=list.filter(m=>m.totals&&(m.totalsKnown!==false||m.items?.length||m.labelValues)), totals={protein:0,carbs:0,fat:0};
    known.forEach(m=>Object.keys(totals).forEach(k=>totals[k]+=Number(m.totals[k]||0)));
    const current=d.date===ctx.state.today&&ctx.state.dailyTargets;
    const estimate=!!current&&ctx.state.nutritionMode==='自动';
    const targetLabel=estimate?(current.kcal==null?'配餐资料待补':'配餐估算 '+fmt(current.kcal)+' 千卡'):
      d.target==null?'当天目标未知':'当天目标 '+fmt(d.target)+' 千卡';
    const btn=(a,label,id)=>'<button class="nut-text" type="button" data-fx="'+a+'" data-mid="'+id+'">'+label+'</button>';
    const records=list.map(m=>{
      const names=dishes(m);
      const heading=genericTitles.has(m.name)?m.name:(m.mealType||m.mealTime||'餐食');
      const kcal=m.totals&&(m.totalsKnown!==false||m.items?.length||m.labelValues)
        ?(m.totalsKnown===false?'<small>部分约</small> ':'')+fmt(m.totals.kcal)+' <small>千卡</small>'
        :'<small>营养待补</small>';
      return '<article class="nut-meal" data-rv-row="'+m.id+'"><div><h3>'+html(heading)+'</h3><strong>'+kcal+'</strong></div>'
        +(names.length?'<ul>'+names.map((name,i)=>{
          const dish=m.dishes?.[i];
          const grams=dish?.portionGrams;
          return '<li>'+html(name)+(grams!=null?' <small>'+fmt(grams,2)+' 克</small>':'')+
            (dish?.weightBasis?' <small>'+html(window.ByTimeFoodReview.basis[dish.weightBasis])+'</small>':'')+
            (dish?.labelValues?' <small>'+html(dish.labelSource)+(dish.totalsKnown?'':' · 部分营养待补')+'</small>':dish?.totalsKnown===false?' <small>热量待补</small>':'')+'</li>';
        }).join('')+'</ul>':'<p>待补菜名</p>')
        +(m.notes?'<p>'+html(m.notes)+'</p>':'')
        +'<footer>'+btn('edit-meal','编辑',m.id)+btn('delete-meal','删除',m.id)+'</footer></article>';
    }).join('');
    return '<section class="fx-card nut-details" aria-label="当日餐食" tabindex="-1"><header class="nut-card-header"><div><h2>'+sm(d.date)+'的饮食</h2><span class="nut-chip" data-n-status="'+knownStatus(d.status)+'">'+dot(d.status)+statusLabel(d)+'</span></div><div class="nut-tools nut-day-actions"><button class="nut-small" type="button" data-share-period="day" data-share-date="'+d.date+'">分享这一天</button><button class="nut-small" type="button" data-notebook-export="'+d.date+'">导出文本</button></div></header>'
      +'<div class="nut-facts"><div><div class="nut-kcal"><b>'+fmt(d.kcal)+'</b><span>千卡</span></div><div class="nut-readout"><span>'+ targetLabel+'</span><strong>'+html(estimate?'仅供配餐参考':dayDiff(d))+'</strong></div>'
      +(d.target!=null?'<p class="nut-limits">参考范围 '+fmt(d.low)+' 至 '+fmt(d.high)+' 千卡</p>':'')
      +'</div><div class="nut-macros">'+[['protein','蛋白质'],['carbs','碳水'],['fat','脂肪']].map(([k,l])=>{
        const target=current?current[k]:null;
        const complete=known.length&&known.every(m=>!m.labelValues||m.labelValues[k]!=null);
        const percentage=complete&&target>0?Math.min(100,100*totals[k]/target):null;
        return '<div><small>'+l+'</small><span>'+ (complete?fmt(totals[k],1):'—')+' <em>克</em></span>'
          +(percentage!==null?'<div class="nut-macro-track"><span style="width:'+percentage+'%"></span></div><small>'+(estimate?'估算 ':'目标 ')+fmt(target)+' 克</small>':'')
          +'</div>';
      }).join('')+'</div></div>'
      +'<div class="nut-tools"><button type="button" class="fx-btn fx-secondary" data-fx="meal">添加这天的餐食</button><button type="button" class="fx-btn fx-secondary" data-fx="photo">拍照识别</button>'+(list.length&&!failed?'<button type="button" class="nut-small" data-n-confirm="'+(!d.completed)+'">'+(d.completed?'撤销记完':'本日记完')+'</button>':'')+'</div>'
      +planned(d.date,ctx)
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
      const kcal=d?.kcal??(known.length?known.reduce((t,m)=>t+m.totals.kcal,0):null);
      return {date,target:null,low:null,high:null,completed:false,...d,kcal,unknownMeals,
        status:d?.status??(list.length?'partial':'empty')};
    }
    function draw(focus){
      const d=gets(p.selected),mode=ctx.viewMode||ctx.state.profile.viewMode;
      root.innerHTML='<header class="fx-head nut-head"><div><div class="fx-kicker"><i></i>'+(ctx.mode==='personal'?'个人档案':'演示数据')+'</div><h1>饮食日记</h1></div><div class="nut-head-actions"><button type="button" class="fx-btn fx-secondary" data-fx="diet-patterns">饮食模式资料库</button><button type="button" class="fx-btn fx-secondary" data-action="next-meal">下一餐</button><button type="button" class="fx-btn fx-secondary" data-photo-archive>打包饮食</button><button type="button" class="fx-btn fx-secondary" data-fx="meal-photo-gallery">饮食照片</button><button type="button" class="fx-btn fx-primary" data-fx="meal">'+(window.btIcon?window.btIcon('plus',16):'＋')+'记录饮食</button></div></header>'
        +(mode==='goal'?'<div class="nut-guidance"><span>图表按日期展示当时生效的能量目标。</span><button class="nut-text" type="button" data-n-plan>查看能量建议</button></div>':'')
        +(failed?'<div class="nut-guidance" role="status"><span>暂时无法读取每日目标，餐食记录仍可查看。</span><button class="nut-text" data-n-retry>重新读取</button></div>':'')
        +(window.ByTimeReviews?.tools(ctx,d.date,'meal')||'')+calendar(p,ctx,gets,groups)+mealDetails(d,groups.get(d.date)||[],ctx,failed||!ready)+chart(p,gets);
      if(ready||failed)window.ByTimeReviews?.badge(root);
      if(focus)root.querySelector(focus)?.focus({preventScroll:true});
    }
    async function load(focus){const seq=++version,end=mins(last(p.month),today);ready=false;
      try{const res=await ctx.api('energy?date='+end+'&days=63');
        if(seq!==version||!root.isConnected)return;
        rows=new Map(res.items.map(d=>[d.date,d]));failed=false;ready=true;
      }catch{if(seq!==version||!root.isConnected)return;rows=new Map();failed=true;ready=true}
      draw(focus);
    }
    function setDay(date,fromChart=false){p.selected=date;const m=monthOf(date),changed=m!==p.month;p.month=m;
      if(!fromChart||changed)p.end=date;
      const target='[data-n-'+(fromChart?'point':'day')+'="'+date+'"]';if(changed){rows=new Map();draw();load(target)}else draw(target);
    }
    function setMonth(m){const end=mins(last(m),today),destination=mins(m+'-'+p.selected.slice(8,10),end);setDay(destination)}
    function jumpToDetails(){
      const details=root.querySelector('.nut-details');
      details?.scrollIntoView({block:'start'});
      details?.focus({preventScroll:true});
    }
    root.onchange=e=>{if(e.target.matches('[data-n-month]'))setMonth(e.target.value)};
    root.onclick=async e=>{
      const b=e.target.closest('button');if(!b||b.disabled)return;
      if(b.dataset.menuAction){
        const card=b.closest('[data-menu]'),action=b.dataset.menuAction;
        const plan=ctx.state.plannedMeals.find(m=>m.date===p.selected&&m.key===card.dataset.menu);
        if(!plan)return;
        const inputs=[...card.querySelectorAll('[data-grams]')];
        const invalid=inputs.find(x=>!x.validity.valid);
        if(action==='eat'&&invalid){card.querySelector('details').open=true;invalid.reportValidity();return}
        const items=plan.items.map((item,i)=>({foodId:item.foodId,grams:inputs[i].valueAsNumber}));
        const text=plan.items.map((x,i)=>x.name+' '+items[i].grams+' 克').join('、');
        if(!confirm(action==='eat'?'确认已吃过 '+text+'，并记入 '+p.selected+' 的'+plan.name+'？':'跳过 '+p.selected+' 的'+plan.name+'计划？已记录的饮食不受影响。'))return;
        b.disabled=true;
        try{await ctx.api('meal-plans',{method:'POST',body:JSON.stringify({date:p.selected,key:plan.key,token:plan.token,action,items,confirm:true})});
          await ctx.refresh();ctx.toast?.(action==='eat'?'已记入当天饮食。':'已跳过这餐计划。')}
        catch(err){b.disabled=false;ctx.toast?.(err.message||'请刷新后重试。')}
        return;
      }
      if(b.dataset.fx){window.ByTimeFeatures.open(b.dataset.fx,{...ctx,entryDate:p.selected},Number(b.dataset.mid));return}
      if(b.hasAttribute('data-n-today')){setDay(today);return}
      if(b.dataset.nDay){setDay(b.dataset.nDay);if(!matchMedia('(max-width: 600px)').matches)jumpToDetails();return}
      if(b.dataset.nWeekDay){setDay(b.dataset.nWeekDay);jumpToDetails();return}
      if(b.dataset.nPoint){setDay(b.dataset.nPoint,true);jumpToDetails();return}
      if(b.dataset.nShift){setMonth(nextMonth(p.month,Number(b.dataset.nShift)));return}
      if(b.dataset.nSpan){p.span=Number(b.dataset.nSpan);draw('[data-n-span="'+p.span+'"]');return}
      if(b.hasAttribute('data-n-plan')){ctx.navigate('home');return}
      if(b.hasAttribute('data-n-retry')){load();return}
      if(b.hasAttribute('data-n-confirm')){b.disabled=true;const date=p.selected,completed=b.dataset.nConfirm==='true';
        try{await ctx.api('nutrition-day',{method:'PUT',body:JSON.stringify({date,completed})});await ctx.refresh();ctx.toast?.(completed?'已确认本日饮食记录。':'已撤销记完标记。')}
        catch(err){b.disabled=false;ctx.toast?.(err.message||'保存失败，请重试。')}
      }
    };
    draw();load();return true;
  }
  window.ByTimeNutrition=Object.freeze({render,selectDate});
})();
