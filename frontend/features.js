/* Local feature views. All persisted user data goes through the local HTTP interface. */
(() => {
  "use strict";
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const fmt = (v, digits=0) => v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? "—" : Number(v).toLocaleString("zh-CN",{maximumFractionDigits:digits});
  const dateText = d => d ? String(d).replace(/^(\d{4})-(\d{2})-(\d{2})$/,(_,y,m,a)=>Number(m)+"月"+Number(a)+"日") : "日期未填";
  const qs = (r,q) => r.querySelector(q);
  const iconPaths = {
    plus:'<path d="M12 5v14m-7-7h14"/>',close:'<path d="m6 6 12 12M18 6 6 18"/>',
    edit:'<path d="m15 5 4 4M4 20l4-1L20 7a2.8 2.8 0 0 0-4-4L4 15z"/>',check:'<path d="m5 12 4 4L19 6"/>',
    food:'<path d="M5 3v6a3 3 0 0 0 6 0V3M8 3v18M17 21V4c-3 2-3 6-3 9h3"/>',
    training:'<path d="m3 13 8 8m2-18 8 8M2 16l6 6m8-20 6 6M8 16l8-8"/>',
    scale:'<rect x="3" y="3" width="18" height="18" rx="4"/><path d="M7 9a6 6 0 0 1 10 0l-5 3zM12 12l2-5"/>',
    coach:'<path d="m12 3 2.1 5.9L20 11l-5.9 2.1L12 19l-2.1-5.9L4 11l5.9-2.1zM19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
    photo:'<path d="M4 7h4l2-3h4l2 3h4v13H4z"/><circle cx="12" cy="13" r="3.2"/>',
    video:'<rect x="3" y="5" width="13" height="14" rx="3"/><path d="m16 10 5-3v10l-5-3"/>',
    profile:'<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    trend:'<path d="m3 17 6-6 4 3 8-9m-6 0h6v6"/>',
    sleep:'<path d="M20 14a8 8 0 0 1-10-10A9 9 0 1 0 20 14z"/>',
    clock:'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    file:'<path d="M5 4h9l5 5v11H5zM14 4v6h5"/>',arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
    trash:'<path d="M4 7h16M8 7V4h8v3M6 7l1 13h10l1-13M10 10v7m4-7v7"/>',
    lock:'<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>'
  };
  const ico = n => '<svg class="fx-ico" aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">'+(iconPaths[n]||"")+'</svg>';
  const button = (label, action, kind="secondary", icon="", id="") => '<button type="button" class="fx-btn fx-'+kind+'" data-fx="'+action+'"'+(id!==""?' data-id="'+esc(id)+'"':'')+'>'+(icon?ico(icon):"")+esc(label)+'</button>';
  const header = (k,t,sub,action="") => '<header class="fx-head"><div><div class="fx-kicker"><i></i>'+esc(k)+'</div><h1>'+esc(t)+'</h1><p>'+esc(sub)+'</p></div>'+action+'</header>';
  const section = (title,kicker,content,side="") => '<section class="fx-card"><header class="fx-card-head"><div><span class="fx-mini">'+esc(kicker)+'</span><h2>'+esc(title)+'</h2></div>'+side+'</header>'+content+'</section>';
  const stat = (label,val,unit,icon) => '<div class="fx-stat"><span>'+ico(icon)+esc(label)+'</span><div><b>'+esc(val)+'</b><small>'+esc(unit)+'</small></div></div>';
  const empty = (title,detail,icon) => '<div class="fx-empty">'+ico(icon)+'<b>'+esc(title)+'</b><span>'+esc(detail)+'</span></div>';
  const rows = (arr,title,detail,value,actions) => {
    const row=i=>'<div class="fx-row"><div class="fx-row-main"><b>'+esc(title(i))+'</b><small>'+esc(detail(i))+'</small></div><div class="fx-row-end"><strong>'+esc(value(i))+'</strong>'+actions(i)+'</div></div>';
    return '<div class="fx-list">'+arr.slice(0,7).map(row).join("")+'</div>'+(arr.length>7?'<details class="fx-more"><summary>其余 '+fmt(arr.length-7)+' 条记录</summary><div class="fx-list">'+arr.slice(7).map(row).join("")+'</div></details>':"");
  };
  const iconButton = (label,act,id,icon) => '<button type="button" class="fx-iconbtn" aria-label="'+esc(label)+'" title="'+esc(label)+'" data-fx="'+act+'" data-id="'+esc(id)+'">'+ico(icon)+'</button>';
  const progress = (part,total) => Math.min(100,Math.max(0,Math.round(total>0?100*part/total:0)));
  const uid = (()=>{let id=0;return ()=>'fx-'+(++id)})();
  let currentDialog=null;
  function layer(title,sub,body,parent=null){
    // A child settings panel can return to the exact live editor, including
    // unsubmitted scope choices. All other navigation closes both layers.
    const previous=parent&&parent===currentDialog&&parent.dialog.open?parent:null;
    if(!previous)while(currentDialog)currentDialog.finish();
    const oldFocus=document.activeElement;
    const dialog=document.createElement("dialog"), id=uid();
    dialog.className="fx-dialog";
    dialog.setAttribute("aria-labelledby",id);
    dialog.innerHTML='<section class="fx-sheet"><header class="fx-dialog-head"><div><span class="fx-mini">'+esc(sub)+'</span><h2 id="'+id+'">'+esc(title)+'</h2></div><button type="button" aria-label="关闭弹窗" class="fx-iconbtn" data-close>'+ico("close")+'</button></header><div class="fx-dialog-body">'+body+'</div><p class="fx-error" aria-live="assertive" hidden></p></section>';
    document.body.append(dialog);
    const urls=[];
    const obj={dialog,body:qs(dialog,'.fx-dialog-body'),urls,error:msg=>{const el=qs(dialog,'.fx-error');el.textContent=msg;el.hidden=!msg}};
    let finished=false;
    obj.finish=()=>{
      if(finished)return;
      if(obj.child)obj.child.finish();
      finished=true;
      if(previous)previous.child=null;
      if(currentDialog===obj)currentDialog=previous?.dialog.open?previous:null;
      urls.forEach(u=>URL.revokeObjectURL(u));
      if(dialog.open)dialog.close();
      dialog.remove();
      if(!currentDialog)document.documentElement.classList.remove("fx-modal-open");
      if(oldFocus?.isConnected)oldFocus.focus({preventScroll:true});
    };
    if(previous)previous.child=obj;
    currentDialog=obj;
    qs(dialog,"[data-close]").onclick=obj.finish;
    dialog.addEventListener('cancel',e=>{e.preventDefault();obj.finish()});
    dialog.addEventListener('click',e=>{if(e.target===dialog)obj.finish()});
    document.documentElement.classList.add("fx-modal-open");dialog.showModal();return obj;
  }
  function field(label,name,value="",options={}){
    const {type="text",required=false,min,max,step,placeholder="",choices,wide=false}=options;
    let input;
    if(choices){input='<select name="'+name+'"'+(required?' required':'')+'>'+choices.map(c=>{const [v,l]=Array.isArray(c)?c:[c,c];return '<option value="'+esc(v)+'"'+(String(v)===String(value)?' selected':'')+'>'+esc(l)+'</option>'}).join("")+'</select>'}
    else {input='<input name="'+name+'" type="'+type+'" value="'+esc(value)+'"'+(required?' required':'')+(min!==undefined?' min="'+min+'"':'')+(max!==undefined?' max="'+max+'"':'')+(step!==undefined?' step="'+step+'"':'')+(placeholder?' placeholder="'+esc(placeholder)+'"':'')+(type==="number"?' inputmode="decimal"':'')+'>'}
    return '<label class="fx-field'+(wide?' fx-wide':'')+'"><span>'+esc(label)+'</span>'+input+'</label>';
  }
  const dateField = d => field("记录日期","date",d,{required:true,placeholder:"例如 2026-12-08"});
  const saveButton = text => '<div class="fx-form-foot"><button class="fx-btn fx-primary" type="submit">'+ico("check")+esc(text)+'</button></div>';
  const formVals = form => Object.fromEntries(new FormData(form).entries());
  function valid(form,err){
    const reviewing=form.classList.contains("plate-reviewing");
    const invalid=[...form.elements].find(x=>x.validity&&!x.validity.valid&&
      (!reviewing||x===form.elements.date||x===form.elements.name||x.closest(".plate-assist")));
    if(invalid){const label=invalid.closest('label')?.querySelector('span')?.textContent||"必填项";err("请检查「"+label+"」的填写内容。");invalid.focus();return false}
    const date=form.elements.date;if(date && !/^\d{4}-\d{2}-\d{2}$/.test(date.value)){err("日期请填写为四位年、两位月和两位日，中间用短横线分隔。");date.focus();return false}
    return true;
  }
  async function api(ctx,path,method="GET",body){
    if(ctx.api)return ctx.api(path,{method,...(body?{body:JSON.stringify(body)}:{})});
    const url="/api/"+path+(path.includes("?")?"&":"?")+"mode="+encodeURIComponent(ctx.mode==="personal"?"personal":"demo");
    let res,obj;try{res=await fetch(url,{method,headers:body?{"Content-Type":"application/json"}:undefined,body:body?JSON.stringify(body):undefined});obj=await res.json()}catch{throw new Error("无法连接本地服务，请稍后再试。")}
    if(!res.ok)throw new Error(obj.error||"未能保存，请检查输入后重试。");return obj;
  }
  function submit(m,ctx,form,action){
    form.noValidate=true;
    form.onsubmit=async e=>{e.preventDefault();m.error("");if(!valid(form,m.error))return;const b=qs(form,'button[type=submit]');if(b.disabled)return;b.disabled=true;
      try{
        const result=await action(formVals(form));
        m.finish();
        try{
          const next=await ctx.refresh();
          if(result?.saved){
            let {saved,date,message}=result;
            if(saved.completedPlan&&(!next||next.journalVersion!==ctx.state.journalVersion||
                !next.meals.some(m=>m.id===saved.id&&m.date===date&&m.revision===saved.revision)||
                next.plannedMeals.some(m=>m.key===saved.completedPlan&&m.date===date))){
              saved={changed:true};
            }
            window.ByTimeMealEditor.receipt(ctx,saved,date,message);
          }else ctx.toast?.(result||"记录已保存");
        }catch{notice("记录已保存，但页面未能刷新。请重新打开页面查看。")}
      }catch(err){m.error(err.message)}finally{b.disabled=false}
    };
  }
  const reqNum=(l,n,v,min,max,step=1,required=true)=>field(l,n,v,{type:"number",min,max,step,required});
  function foodTrend(s){
    const totals=new Map();for(const meal of s.meals)totals.set(meal.date,(totals.get(meal.date)||0)+meal.totals.kcal);
    const end=Date.parse(s.today+"T00:00:00Z");
    const days=Array.from({length:7},(_,i)=>{const d=new Date(end-(6-i)*86400000).toISOString().slice(0,10);return {d,val:totals.get(d)}});
    const max=Math.max(1,...days.map(x=>x.val||0));
    if(!days.some(x=>x.val!=null))return empty("近七天暂无餐食","有记录的日期会显示当天已记入的能量。","food");
    return '<div class="fx-food-chart" aria-label="近七天饮食摄入">'+days.map(({d,val})=>'<div><b>'+fmt(val)+'</b><div class="fx-food-bar"><i style="height:'+progress(val,max)+'%"></i></div><span>'+dateText(d)+'</span></div>').join("")+'</div><p class="fx-note">单位为千卡。横线表示当天没有餐食记录。</p>';
  }
  function nutrition(ctx){
    const s=ctx.state, p=s.profile, sum=s.summary, records=[...s.meals].sort((a,b)=>String(b.date).localeCompare(String(a.date))||b.id-a.id);
    const targets=[["蛋白质","protein","proteinTarget"],["碳水化合物","carbs","carbsTarget"],["脂肪","fat","fatTarget"]];
    return header("营养管理","饮食记录","从每一餐开始，了解今天的能量与营养摄入。",button("记录饮食","meal","primary","plus"))
    +'<div class="fx-columns">'+section("今日能量","摄入概览",'<div class="fx-energy"><b>'+fmt(sum.kcal)+'</b><span>千卡</span></div><div class="fx-meter"><i style="width:'+progress(sum.kcal,p.energyTarget)+'%"></i></div><p class="fx-note">每日目标 '+fmt(p.energyTarget)+' 千卡</p>')
    +section("三大营养素","营养分布",targets.map(([l,k,t])=>'<div class="fx-nutrient"><div><span>'+l+'</span><b>'+fmt(sum[k],1)+' <small>／ '+fmt(p[t])+' 克</small></b></div><div class="fx-meter"><i style="width:'+progress(sum[k],p[t])+'%"></i></div></div>').join(""))+'</div>'
    +section("近七天摄入","能量趋势",foodTrend(s))+section("餐食记录","饮食日记",records.length?rows(records,m=>m.name,m=>dateText(m.date)+" · "+m.items.map(i=>i.name+" "+fmt(i.grams,1)+"克").join("、"),m=>fmt(m.totals.kcal)+" 千卡",m=>'<div class="fx-row-tools">'+iconButton("编辑餐食","edit-meal",m.id,"edit")+iconButton("删除餐食","delete-meal",m.id,"trash")+'</div>'):empty("还没有餐食记录","选择食物并填入重量，第一餐的营养就会显示在这里。","food"));
  }
  function training(ctx){
    const s=ctx.state, list=[...s.workouts].sort((a,b)=>String(b.date).localeCompare(String(a.date))||a.id-b.id);
    const today=list.filter(x=>x.date===s.today),other=list.filter(x=>x.date!==s.today);const timed=today.filter(w=>w.done&&w.minutes!=null);
    const workRow=a=>rows(a,w=>w.name,w=>dateText(w.date)+" · "+fmt(w.sets)+"组 × "+fmt(w.reps)+"次 · "+(w.weightUnknown?"未填负重":fmt(w.weight,2)+" 公斤"),w=>w.done?"已完成":"待完成",w=>'<div class="fx-row-tools">'+iconButton(w.done?"撤销完成":"标记完成","toggle-workout",w.id,w.done?"clock":"check")+iconButton("编辑训练","edit-workout",w.id,"edit")+iconButton("删除训练","delete-workout",w.id,"trash")+'</div>');
    return header("训练管理","训练计划","安排每一组训练，记录完成情况和表现。",button("添加训练","training","primary","plus"))
    +'<div class="fx-stats">'+stat("今日完成",fmt(today.filter(w=>w.done).length)+"／"+fmt(today.length),"项","check")+stat(s.summary.unknownSets?"已知训练量":"今日训练量",s.summary.knownVolume==null?"—":fmt(s.summary.knownVolume,2),s.summary.knownVolume==null?"":"公斤","training")+stat("已完成时长",(timed.length?fmt(timed.reduce((a,w)=>a+Number(w.minutes),0)):"—"),"分钟","clock")+'</div>'
    +section("今日安排","训练清单",today.length?workRow(today):empty("今日还没有训练安排","添加一个动作，完成后即可打卡。","training"))
    +section("其他日期","训练日历",other.length?workRow(other):empty("暂无其他日期的安排","添加训练时可以调整日期。","clock"))
    +section("训练表现","完成记录",list.some(w=>w.done)?rows(list.filter(w=>w.done),w=>w.name,w=>dateText(w.date)+" · "+(w.weightUnknown?"未填负重":w.phase==="warmup"?"热身":w.measure&&w.measure!=="reps"?"按时间或距离记录":"负重训练量 "+fmt(w.volume,2)+" 公斤"),w=>w.e1rm?"估计最大重量 "+fmt(w.e1rm,1)+"公斤":"暂无重量估计",()=> "")+'<p class="fx-note fx-after">单次最大重量根据已完成的负重和次数估算，仅显示每组一至十次的记录。</p>':empty("暂无已完成训练","完成负重训练后可查看力量估计。","trend"));
  }
  const BODY_ROWS=6;
  const readingDate=d=>d.slice(0,4)+"年"+dateText(d);
  function metricTable(list,index=0){
    const page=Math.max(0,Math.min(index,Math.ceil(list.length/BODY_ROWS)-1));
    const start=page*BODY_ROWS;
    const data=list.slice(start,start+BODY_ROWS);
    const fields=[
      ["weight","体重","公斤"],["sleep","睡眠","小时"],["bedtime","入睡"],["wakeTime","起床"],
      ["sleepQuality","睡眠质量","级"],["fatigue","疲劳","级"],["bodyFat","体脂率","%"],
      ["waist","腰围","厘米"],["soreness","酸痛","级"],["motivation","训练意愿","级"],
      ["pulse","静息心率","次／分"],["respiratoryRate","呼吸频率","次／分"],["hrv","心率变异性","毫秒"],
      ["steps","日常步数","步"],["activeEnergy","活动能量","千卡"],["activeMinutes","运动时长","分钟"],
      ["completedWorkouts","完成运动","次"]
    ];
    const details=row=>fields.filter(([k])=>row[k]!=null).map(([k,name,unit])=>
      name+" "+(unit?fmt(row[k],2)+" "+unit:row[k])).join(" · ");
    const btn=(label,idx,locked)=>'<button type="button" class="fx-btn fx-secondary" data-body-page="'+idx+'"'+(locked?' disabled':'')+'>'+label+'</button>';
    return rows(data,m=>readingDate(m.date),details,()=>"",m=>'<div class="fx-row-tools">'+
      iconButton("编辑身体记录","edit-metric",m.id,"edit")+iconButton("删除身体记录","delete-metric",m.id,"trash")+'</div>')+
      (list.length>BODY_ROWS?'<div class="wt-pages">'+btn("较新",page-1,!page)+'<span aria-live="polite">第 '+
        (start+1)+' 至 '+(start+data.length)+' 条，共 '+list.length+' 条</span>'+
        btn("较早",page+1,start+BODY_ROWS>=list.length)+'</div>':"");
  }
  const metricHistory=s=>[...s.metrics].sort((a,b)=>b.date.localeCompare(a.date)||b.id-a.id);
  function insights(ctx){
    const s=ctx.state,list=metricHistory(s);
    const weights=list.filter(w=>w.weight>0&&w.date<=s.today),latest=weights[0];
    const rest=list.find(x=>x.sleep!=null&&x.date<=s.today);
    let trend=empty("暂无体重趋势","记录体重后，变化会按日期显示在这里。","trend");
    if(latest){
      const end=Date.parse(latest.date+"T00:00:00Z");
      const recent=weights.filter(x=>Date.parse(x.date+"T00:00:00Z")>=end-6*86400000);
      const mean=recent.reduce((sum,item)=>sum+item.weight,0)/recent.length;
      trend=window.ByTimeWeight.plot(weights,latest.date,30)+
        '<p class="fx-note fx-after">截至 '+esc(readingDate(latest.date))+'，近七天平均体重 '+fmt(mean,2)+
        ' 公斤，按 '+recent.length+' 天记录计算。缺测处断开。</p>';
    }
    const history=list.length?'<div data-metric-history tabindex="-1">'+metricTable(list)+'</div>':
      empty("还没有身体记录","可以先记录一项，例如昨晚的睡眠时长。","scale");
    return header("个人分析","运动能力与身体趋势","",
      '<div class="lp-actions">'+button("健身照片","fitness-gallery","secondary","photo")+button("记录身体状态","metrics","primary","plus")+'</div>')
    +'<div class="fx-stats">'+stat("最近体重",fmt(latest?.weight,2),"公斤","scale")+stat("最近睡眠",fmt(rest?.sleep,2),"小时","sleep")+stat("身体记录",fmt(list.length),"条","trend")+'</div>'
    +section("体重变化","截至最近记录，近三十天",trend,button("查看周报","weekly","secondary","file"))+section("身体与恢复记录","个人记录",history);
  }
  function profile(ctx){
    const s=ctx.state,p=s.profile,demo=ctx.mode!=="personal",goals=p.goals||[];
    const pairs=[["年龄",p.age?fmt(p.age)+"岁":"未填写"],["身高",p.height?fmt(p.height,1)+"厘米":"未填写"],["档案体重",p.weight?fmt(p.weight,1)+"公斤":"未填写"],["目标体重",p.targetWeight?fmt(p.targetWeight,1)+"公斤":"未填写"],["每周训练",p.trainingDays!=null?fmt(p.trainingDays)+"天":"未填写"],["训练设备",p.equipment||"未填写"]];
    return header("个人中心","我的档案","",button("编辑档案","profile","primary","edit"))
    +'<div class="fx-columns">'+section(p.name||"我的档案","运动档案",'<div class="fx-facts">'+pairs.map(([k,v])=>'<div><span>'+esc(k)+'</span><b>'+esc(v)+'</b></div>').join("")+'</div>')
    +section("训练目标","主要目标与专项",'<div data-training-goal-overview><button type="button" class="fx-btn fx-secondary" data-action="training-planner">编辑训练目标</button></div>'+
        (goals.length?'<details class="tp-goal-catalog" open><summary>档案目标优先级</summary><ol class="fx-goals">'+goals.map((g,i)=>'<li><i>'+String(i+1).padStart(2,"0")+'</i><b>'+esc(g)+'</b>'+(i===0?'<small>首要目标</small>':'')+'</li>').join("")+'</ol></details>':""),button("管理目标优先级","goal-settings","secondary","edit"))+'</div>'
    +section("数据空间","本地设置",'<div class="fx-setting"><div><b>'+ (demo?"当前为演示档案":"当前为个人档案")+'</b><p>'+(demo?"这里的示例记录用于体验页面，切换后可开始记录自己的数据。":"仅在授权范围内同步，演示档案始终独立。")+'</p></div>'+button(demo?"使用个人档案":"查看演示档案","switch-mode","secondary","profile")+'</div>'+(demo?'':'<div class="fx-setting" data-auto-row hidden><div><b>自动同步</b><p data-auto-note>启动和保存时更新私有日记。</p></div><button type="button" class="fx-btn fx-secondary" data-action="auto-diary">自动同步</button></div><div class="fx-setting"><div><b>手动同步</b><p>指定日期，或单独确认识别结果。</p></div>'+'<button type="button" class="fx-btn fx-secondary" data-action="private-diary">'+ico("calendar")+'同步日记</button>'+'</div>')+'<div class="fx-setting"><div><b>导出当前档案</b><p>将档案和记录保存为本地数据文件。</p></div>'+button("导出数据","export","secondary","file")+'</div>')
    +section("分享与下载","记录管理",
      '<div class="fx-setting"><div><b>饮食和训练记录</b><p>生成分享卡，按日期导出文字，或下载全部饮食和照片。</p></div><div class="fx-setting-actions"><button type="button" class="fx-btn fx-secondary" data-share-period="day">制作分享卡</button><button type="button" class="fx-btn fx-secondary" data-notebook-export="">按日期导出</button><button type="button" class="fx-btn fx-secondary" data-photo-archive>打包全部饮食</button></div></div>'+
      '<div class="fx-setting"><div><b>照片相册</b><p>按日期生成拼图或压缩包。健身照片仅保存在本机。</p></div><div class="lp-actions">'+
        button("饮食照片","meal-photo-gallery","secondary","photo")+button("健身照片","fitness-gallery","secondary","photo")+'</div></div>')
    +section("新手教程","训练入门",'<div class="fx-setting"><div><b>从第一条记录开始</b><p>了解组数、次数、饮食记录和目标规划。</p></div>'+button("打开教程","tutorial","secondary","file")+'</div>')
    +section("训练后教练","模型服务",'<div class="fx-setting"><div><b>训练表现复盘</b><p>根据实际完成组数与历史同动作生成复盘。需要更详细的解读时，可选用自己的文字模型。</p></div>'+button("查看复盘","review","secondary","training")+'</div><div class="fx-setting"><div><b>'+ (s.ai.configured||s.ai.visionConfigured?'已配置模型':'尚未配置模型')+'</b><p>训练复盘可选文字服务，饮食照片由本机分析。</p></div>'+button("模型服务","service-settings","secondary","lock")+'</div>')
    +section("日常问答","本地建议",'<div class="fx-setting"><div><b>'+esc(s.coach.title)+'</b><p>'+esc(s.coach.body)+'</p></div>'+button("查看教练建议","coach","secondary","coach")+'</div>');
  }
  function render(route,container,ctx){
    const name=({diet:"nutrition",analysis:"insights",me:"profile"})[route]||route;
    const fn=({nutrition,training,insights,profile})[name];if(!fn)return false;
    container.innerHTML='<div class="fx-page">'+fn(ctx)+'</div>';
    const page=qs(container,".fx-page");
    if(name==="insights"){
      window.ByTimeWeight.bind(page,ctx);
      const history=qs(page,"[data-metric-history]");
      if(history)history.onclick=e=>{
        const b=e.target.closest("[data-body-page]");
        if(!b||b.disabled)return;
        history.innerHTML=metricTable(metricHistory(ctx.state),Number(b.dataset.bodyPage));
        history.focus();
      };
    }
    const badge=document.createElement("span");badge.className="fx-mode-badge";badge.textContent=ctx.mode==="personal"?"个人档案":"演示数据";qs(page,".fx-kicker").append(badge);
    page.addEventListener("click",async e=>{
      const b=e.target.closest("[data-fx]");if(!b)return;
      const act=b.dataset.fx,id=Number(b.dataset.id);
      if(act==="toggle-workout"){
        const w=ctx.state.workouts.find(x=>x.id===id);if(!w)return;
        b.disabled=true;try{await api(ctx,"workouts/"+id,"PUT",{done:!w.done,...ctx.workoutGuard});await ctx.refresh();ctx.toast?.(w.done?"已标记为待完成":"已记录完成")}catch(err){b.disabled=false;notice(err.message)}return;
      }
      if(act==="switch-mode"){try{await ctx.setMode(ctx.mode==="personal"?"demo":"personal")}catch{notice("无法切换档案，请重试。")}return}
      if(act==="export"){const a=document.createElement("a");a.href="/api/export?mode="+encodeURIComponent(ctx.mode);a.download="运动档案-"+ctx.state.today+".json";document.body.append(a);a.click();a.remove();return}
      open(act,ctx,id);
    });return true;
  }
  function notice(message){
    const m=layer("操作提示","当前状态",'<p class="fx-copy">'+esc(message)+'</p>'+button("知道了","okay","primary"));qs(m.body,"button").onclick=m.finish;
  }
  const versionOf=row=>({date:row.date,metricIdentity:row.metricIdentity,metricVersion:row.metricVersion});
  function metricRequest(ctx){
    const journalVersion=ctx.state.journalVersion;
    let signature=null,requestId;
    return async(method,rec,data)=>{
      const key=JSON.stringify([method,rec,data]);
      if(signature!==key){signature=key;requestId=crypto.randomUUID()}
      const result=await ctx.api("metrics/change",{method:"POST",body:JSON.stringify({method,rec,data:{...data,requestId,journalVersion}})});
      if(!result.ok)throw Error("身体记录保存结果待核对。");
      return result;
    };
  }
  function removeRecord(ctx,resource,id,label){
    const meal=resource==="meals"&&ctx.state.meals.find(x=>x.id===id);
    const metric=resource==="metrics"&&ctx.state.metrics.find(x=>x.id===id);
    if(resource==="meals"&&!meal||resource==="metrics"&&!metric)return;
    const applyMetric=metric&&metricRequest(ctx);
    const send=meal&&window.ByTimeMealEditor.mealRequest(ctx);
    const photo=meal&&(meal.labelSource==="照片估算"||meal.dishes?.some(d=>d.amountSource==="photo"));
    const message=metric?"将删除 "+dateText(metric.date)+" 的全部身体和恢复数据。只清除一项请返回编辑。":
      photo?"将移除本机摄入，已保存的照片保留。私有日记中的估算需另行处理，同步中的记录可能无法撤销。":
      meal?"将移除这餐的摄入，已保存的照片保留在本机。":"删除后无法恢复，这条记录的统计也会随之更新。";
    const m=layer("删除"+label,"记录管理",'<p class="fx-copy">'+message+'</p><div class="fx-form-foot">'+button("保留记录","keep")+button("确认删除","remove","danger")+'</div>');
    qs(m.body,'[data-fx=keep]').onclick=m.finish;
    const b=qs(m.body,'[data-fx=remove]');
    b.onclick=async()=>{
      b.disabled=true;
      try{
        const saved=meal?await send("meals/"+id,"DELETE",{revision:meal.revision}):
          metric?await applyMetric("DELETE",id,versionOf(metric)):await api(ctx,resource+"/"+id,"DELETE",ctx.workoutGuard);
        m.finish();await ctx.refresh();
        if(meal)window.ByTimeMealEditor.receipt(ctx,saved,meal.date,"已删除"+meal.name);
        else ctx.toast?.("记录已删除");
      }catch(e){if(m.dialog.isConnected)m.error(e.message);else notice("记录已删除，请刷新页面查看。");b.disabled=false}
    };
  }
  function labelDialog(ctx,entry){
    const send=window.ByTimeMealEditor.mealRequest(ctx);
    const fields=[["热量（千卡）","kcal",30000],["蛋白质（克）","protein",2000],["碳水（克）","carbs",5000],
      ["脂肪（克）","fat",2000],["膳食纤维（克）","fiber",1000]];
    const dish=entry.dishes[0];
    const m=layer("编辑餐食","营养标签",'<form class="fx-form"><div class="fx-fieldgrid">'+dateField(entry.date)+
      field("餐次","slot",entry.name,{choices:[...new Set(["早餐","午餐","晚餐","加餐","其他",entry.name])]})+
      field("菜品","name",dish.name,{required:true})+field("来源","source",entry.labelSource,{choices:["标签","估算","实测","照片估算"]})+
      fields.map(([title,k,max])=>reqNum(title,k,entry.labelValues[k]??"",0,max,.01,k==="kcal")).join("")+
      '</div><p class="fx-note">'+(entry.photoParts?.length?'这里编辑整餐合计。修改菜名或营养后将清除原来的分项估算。':'填写实际吃下这一份的数值。未知项留空。')+'</p>'+
      '<details class="meal-day-preview" data-label-preview></details>'+saveButton("保存餐食")+'</form>');
    if(entry.labelSource==="照片估算")qs(m.body,"[name=source]").disabled=true;
    const form=qs(m.body,'form');
    function draft(v){
      const labelValues=Object.fromEntries(fields.filter(([,k])=>v[k]!=="").map(([,k])=>[k,Number(v[k])]));
      return {revision:entry.revision,date:v.date,name:v.slot,labelValues,labelSource:entry.labelSource==="照片估算"?entry.labelSource:v.source,
        dishes:[{name:v.name,items:[],...(dish.portionGrams==null?{}:{portionGrams:dish.portionGrams})}]};
    }
    const refresh=window.ByTimeMealEditor.nutritionPreview(form,ctx,()=>({...draft(formVals(form)),editId:entry.id}));
    form.addEventListener('input',refresh);
    refresh();
    submit(m,ctx,form,async v=>{
      const body=draft(v);
      const replay=await send.recover();
      if(replay)return {saved:replay,date:v.date,message:"已核对上次保存结果。"};
      const checked=await api(ctx,"meals/preview","POST",{...body,editId:entry.id});
      if(!m.dialog.isConnected)return;
      if(JSON.stringify(body)!==JSON.stringify(draft(formVals(form))))throw Error("内容已变更，请重新确认。");
      if(!checked.dayPreview?.revision)throw Error("当日记录尚未读完，请稍后再试。");
      refresh.verify(checked);
      const saved=await send("meals/"+entry.id,"PUT",{...body,dayRevision:checked.dayPreview.revision,
        budgetRevision:checked.dayPreview.budgetRevision});
      return {saved,date:v.date,message:v.slot+"已更新"};
    });
  }
  function mealDialog(ctx,mode="manual",existing=null,suggestion=null,portion=null){
    const send=window.ByTimeMealEditor.mealRequest(ctx);
    if(existing?.labelValues)return labelDialog(ctx,existing);
    const {foods}=ctx.state;
    const slots=["早餐","午餐","晚餐","加餐","早午餐"];
    const standard=existing?.dishes||[];
    const legacyName=slots.includes(existing?.name)||existing?.name==="餐食"?"":existing?.name||"";
    const dishes=suggestion?[{
      name:suggestion.name,portionGrams:suggestion.grams,referenceDishId:suggestion.id,items:[],amountSource:"recipe"
    }]:standard.length?standard.map(d=>({
      name:d.name,portionGrams:d.portionGrams,referenceDishId:d.referenceDishId,
      items:Array.isArray(d.ingredients)||d.referenceDishId?[]:(d.batch?.items||d.items).map(i=>({...i})),
      yieldGrams:d.batch?.yieldGrams??null,
      ingredients:Array.isArray(d.ingredients)?d.ingredients.map(i=>({...i})):null,
      amountSource:d.amountSource??"",weightBasis:d.weightBasis,photoOrigin:d.amountSource==="photo"
    })):
      [{name:legacyName,items:(existing?.items||[]).map(i=>({...i}))}];
    const foodById=new Map(foods.map(f=>[Number(f.id),f]));
    const nameKey=name=>name.normalize("NFKC").replace(/\s/g,"").toLowerCase();
    const dishReferences=new Map();
    for(const dish of ctx.state.dishReferences||[]){
      for(const key of new Set([dish.name,...dish.aliases].map(nameKey))){
        if(!dishReferences.has(key))dishReferences.set(key,[]);
        dishReferences.get(key).push(dish);
      }
    }
    const when=existing?.date||ctx.entryDate||ctx.state.today;
    const kinds=slots.includes(existing?.name)||!existing?slots:[...slots,existing.name];
    const pill=(label)=>'<button type="button" data-tab="text" aria-pressed="false">'+label+'</button>';
    const m=layer(existing?"编辑餐食":"记录一餐","饮食日记",
      '<form class="fx-form dish-form" novalidate><div class="meal-main"><div class="fx-fieldgrid">'+
      field("餐次","name",existing?.name||ctx.mealSlot||suggestion?.mealName||"午餐",{choices:kinds})+dateField(when)+
      '</div><div class="meal-input-options"><details class="fx-details recipe-entry" data-recipe-entry'+(mode==="recipe"?" open":"")+'><summary>'+ico("file")+'识别菜谱</summary>'+
      '<label class="fx-field"><span>菜名与分量，或一道菜的配料表</span><textarea rows="3" maxlength="1800" data-recipe-text placeholder="红烧牛肉150克，半碗米饭"></textarea></label>'+
      '<div class="recipe-example"><span>填入示例</span><button type="button" data-recipe-example="0">一餐多菜</button><button type="button" data-recipe-example="1">整锅分餐</button></div>'+
      '<div data-recipe-result></div><p class="fx-note" role="status" data-recipe-note></p>'+
      '<div class="recipe-controls"><button type="button" class="fx-btn fx-secondary" data-recipe-read>本机识别</button>'+
      '<button type="button" hidden class="fx-btn fx-primary" data-recipe-accept>加入草稿</button></div></details><div data-meal-attachment></div>'+
      '<details class="fx-details canteen-entry" data-canteen><summary>'+ico("plus")+'食堂称重</summary></details></div>'+
      '<section class="dish-form-section" aria-label="本餐菜品"><div data-dish-list></div>'+
      '<button class="fx-btn fx-secondary" type="button" data-add-dish>'+ico("plus")+'再加一道菜</button></section>'+
      '<details class="fx-details meal-batch" data-yield-group hidden><summary>整锅分餐<span data-yield-name></span></summary>'+
      '<div class="meal-batch-fields"><label class="fx-field"><span>成品总重（克）</span><input type="number" data-yield min=".1" max="100000" step=".01" inputmode="decimal" placeholder="出锅后的总重量"></label>'+
      '<div data-yield-chart hidden><span data-yield-share></span></div></div><p class="fx-note" data-yield-note></p></details></div>'+
      '<details class="fx-details dish-nutrition" open><summary>食材明细</summary><label class="fx-field" data-active-field><span>当前菜品</span><select data-dish-picker></select></label>'+
      '<div class="dish-nut-actions"><button type="button" data-tab="manual" aria-pressed="true">按克数记</button>'+pill("用文字添加")+'<button type="button" data-tab="ratio" aria-pressed="false">按比例记</button></div>'+
      '<div data-quick-match></div><div data-method></div><div data-items></div></details>'+
      '<div class="meal-commit"><div class="meal-summary"><strong data-summary role="status">热量待估算</strong><div data-meal-macros></div></div>'+
      saveButton(mode==="photo"?"确认并记录":"保存餐食")+'</div></form>');
    m.dialog.classList.add("meal-dialog");
    const form=qs(m.body,"form"),list=qs(form,"[data-dish-list]"),items=qs(form,"[data-items]");
    const picker=qs(form,"[data-dish-picker]"),method=qs(form,"[data-method]");
    const matched=qs(form,"[data-quick-match]");
    const allergenMarkup=(info,note)=>window.ByTimeDietReference.allergenMarkup(info,note,{collapsible:true});
    const yieldGroup=qs(form,"[data-yield-group]"), yieldInput=qs(form,"[data-yield]");
    const yieldNote=qs(form,"[data-yield-note]"),yieldChart=qs(form,"[data-yield-chart]");
    let active=Math.max(0,standard.findIndex(dish=>dish.totalsKnown===false)),attachment=null,currentTab="manual";
    const clampGrams=g=>Number.isFinite(Number(g))&&Number(g)>=.1&&Number(g)<=10000;
    const isRatio=dish=>Array.isArray(dish.ingredients);
    const recipesFor=dish=>dishReferences.get(nameKey(dish.name))||[];
    const referenceChoices=dish=>!isRatio(dish)&&!dish.items.length?recipesFor(dish):[];
    function dishReference(dish){
      const choices=referenceChoices(dish);
      return choices.length===1?choices[0]:choices.find(row=>row.id===dish.referenceDishId);
    }
    const reference=food=>food?fmt(food.kcal,2)+" 千卡／百克":"暂无参考值";
    const isVerified=food=>food?.source?.kind==="nutrition-data";
    function sourceLink(food){
      if(!isVerified(food)||!/^https:\/\/fdc\.nal\.usda\.gov\/food-details\/\d+\/nutrients$/.test(food.source.url))return "";
      return '<a class="dish-source" href="'+esc(food.source.url)+'" target="_blank" rel="noopener noreferrer">查看来源</a>';
    }
    function matchingChoices(query,selected){
      const search=String(query??"").trim().normalize("NFKC").toLowerCase();
      const filtered=foods.filter(food=>[food.name,...(food.aliases||[]),...(food.photoAliases||[]),food.source?.preparation]
        .some(label=>label?.normalize("NFKC").toLowerCase().includes(search)));
      const choice=food=>'<option value="'+food.id+'">'+esc(food.name)+' · '+reference(food)+'</option>';
      const group=(label,rows)=>rows.length?'<optgroup label="'+label+'">'+rows.map(choice).join("")+'</optgroup>':"";
      const current=foodById.get(Number(selected));
      const previous=current&&!filtered.includes(current)?group("当前选择",[current]):"";
      return '<option value="">'+(filtered.length?"请选择参考食材":"没有匹配项")+'</option>'+previous+
        group("营养资料库",filtered.filter(isVerified))+group("步时内置参考",filtered.filter(food=>!isVerified(food)));
    }
    function inputFor(dish,preview=false){
      const standard=dishReference(dish);
      const base={name:dish.name.trim()||(preview?"待填菜名":""),portionGrams:dish.portionGrams??null,amountSource:dish.photoOrigin?"photo":dish.amountSource||null};
      if(dish.amountSource==="photo"&&dish.weightBasis)base.weightBasis=dish.weightBasis;
      if(preview&&dish.estimate?.grams===dish.portionGrams&&dish.estimate?.min!=null&&dish.amountSource==="photo"){
        base.photoRange={minGrams:dish.estimate.min,maxGrams:dish.estimate.max};
      }
      if(isRatio(dish))return {...base,ingredients:dish.ingredients.map(i=>({
        name:i.name.trim()||(preview?"待填食材":""),ratio:i.ratio??null,foodId:i.foodId??null
      }))};
      if(standard&&clampGrams(dish.portionGrams))return {...base,referenceDishId:standard.id};
      const single=autoFood(dish);
      if(single)return {...base,items:[{foodId:single.id,grams:dish.portionGrams}]};
      return {...base,items:dish.items.map(i=>({foodId:i.foodId,grams:Number(i.grams)})),yieldGrams:dish.yieldGrams??null};
    }
    function previewReady(result){
      result.dishes.forEach((data,i)=>{
        const status=qs(list,'[data-dish-energy-status="'+i+'"]');
        if(!status)return;
        const messages=[];
        if(status.dataset.base)messages.push(status.dataset.base);
        if(data.totals)messages.push((data.complete?"这份约 ":"已匹配约 ")+fmt(data.totals.kcal,2)+" 千卡");
        if(data.kcalRange)messages.push("按照片分量约 "+data.kcalRange.map(n=>fmt(n,1)).join(" 至 ")+" 千卡");
        if(data.matchedPercent!=null&&data.matchedPercent<100)messages.push("已匹配 "+fmt(data.matchedPercent)+"%");
        if(data.potKcal!=null){
          if(i===active){
            yieldChart.hidden=false;
            yieldChart.style.setProperty("--portion",data.sharePercent+"%");
            qs(yieldChart,"[data-yield-share]").textContent="食用 "+fmt(data.sharePercent,2)+"%";
            yieldNote.textContent="整锅 "+fmt(data.potKcal,2)+" 千卡 · 本次食用 "+fmt(dishes[i].portionGrams,2)+" 克";
          }else messages.push("食用整锅的 "+fmt(data.sharePercent,2)+"%");
        }
        status.textContent=messages.join(" · ");
        if(i!==active)return;
        if(isRatio(dishes[i])){
          data.parts.forEach((entry,index)=>{
            const row=qs(items,'[data-ingredient="'+index+'"]');
            if(!row)return;
            qs(row,"[data-ingredient-weight]").textContent=entry.grams==null?"分量待确认":entry.grams<.01?"少于 0.01 克":fmt(entry.grams,2)+" 克";
            qs(row,"[data-ingredient-kcal]").textContent=entry.kcal==null?"热量待估算":fmt(entry.kcal,2)+" 千卡";
          });
        }else{
          items.querySelectorAll("[data-item-energy]").forEach((node,index)=>{
            const part=data.parts[index];
            node.textContent=part?(data.potKcal!=null?"吃了 "+fmt(part.grams,2)+" 克 · ":"")+fmt(part.kcal,2)+" 千卡":"";
          });
        }
      });
    }
    const refreshPreview=window.ByTimeMealEditor.nutritionPreview(form,ctx,()=>({
      date:form.elements.date.value,name:form.elements.name.value,...(existing?{editId:existing.id,revision:existing.revision}:{}),
      dishes:dishes.map(dish=>inputFor(dish,true))
    }),previewReady);
    form.elements.date.addEventListener("change",refreshPreview);
    form.elements.name.addEventListener("change",refreshPreview);
    function totalRatio(dish){
      return Math.round(dish.ingredients.reduce((sum,i)=>sum+Number(i.ratio||0),0)*100)/100;
    }
    function exactFood(dish){
      const key=nameKey(dish.name);
      if(!key)return null;
      return foods.find(food=>nameKey(food.name)===key)||
        foods.find(food=>food.photoAliases?.some(a=>nameKey(a)===key))||
        foods.find(food=>food.aliases?.some(a=>nameKey(a)===key));
    }
    function autoFood(dish){
      if(isRatio(dish)||dish.items.length||recipesFor(dish).length||dish.estimate||dish.amountSource==="photo"||!clampGrams(dish.portionGrams))return null;
      const food=exactFood(dish);
      return food&&nameKey(food.name)===nameKey(dish.name)?food:null;
    }
    function drawOptions(){
      picker.innerHTML=dishes.map((d,i)=>'<option value="'+i+'">'+esc(d.name.trim()||"第 "+(i+1)+" 道菜")+'</option>').join("");
      picker.value=active;
      picker.closest("label").hidden=dishes.length<2;
      list.querySelectorAll(".dish-form-entry").forEach((e,i)=>e.classList.toggle("active",active===i&&dishes.length>1));
    }
    function drawDishes(focus){
      const amountLabels={"":"未标明","weighed":"称重","label":"按包装分量","estimate":"目测或份量估算","photo":"照片估算","recipe":"参考配方估算"};
      list.innerHTML=dishes.map((d,i)=>{
        const range=d.estimate&&d.estimate.min!==null&&d.estimate.max!==null
          ? "照片估算 "+fmt(d.estimate.min,1)+" 至 "+fmt(d.estimate.max,1)+" 克"
          : d.estimate?.grams!=null?"照片仅给出估计重量，请核对":d.estimate?"分量难以判断，可自行填写":"";
        return '<div class="dish-form-entry"><div class="dish-form-row"><label class="fx-field"><span>'+(!i?"菜品名称":"另加菜品")+'</span><input data-dish-name="'+i+'" aria-describedby="dish-energy-'+i+'" required maxlength="60" placeholder="例如 红烧牛肉" value="'+esc(d.name)+'"></label>'+
          '<label class="fx-field dish-portion"><span>分量（克）</span><input type="number" inputmode="decimal" min=".1" max="10000" step=".01" placeholder="选填" data-dish-portion="'+i+'" value="'+esc(d.portionGrams??"")+'"></label>'+
          (dishes.length>1?'<button type="button" class="fx-iconbtn" data-remove-dish="'+i+'" aria-label="删除这道菜">'+ico("close")+'</button>':"")+
          '</div><div class="dish-source-row"><label class="fx-field"><span>分量来源</span><select data-dish-amount-source="'+i+'"'+(d.photoOrigin?' disabled title="保留照片来源，仅同步经授权的估算结果"':'')+'>'+
          Object.entries(amountLabels).map(([key,label])=>'<option value="'+key+'"'+(key===(d.amountSource??"")?' selected':'')+'>'+label+'</option>').join("")+
          '</select></label>'+(dishes.length>1?'<button type="button" class="dish-edit-link" data-edit-parts="'+i+'">核对食材</button>':'')+'</div><div data-dish-similar="'+i+'"></div>'+(d.weightBasis&&d.amountSource==="photo"?'<small class="fx-note" data-photo-basis>重量依据 · '+esc(window.ByTimeFoodReview.basis[d.weightBasis])+'</small>':'')+(range?'<small class="fx-note">'+range+'</small>':"")+
          '<p class="dish-energy-status" id="dish-energy-'+i+'" data-dish-energy-status="'+i+'" role="status"></p>'+
          '<label class="fx-field dish-reference-choice" hidden><span>选择参考配方</span><select data-dish-reference="'+i+'"></select></label>'+
          '<div data-dish-allergens="'+i+'" aria-live="polite"></div>'+
          '<p class="dish-estimate-links" data-dish-estimate-links="'+i+'" hidden><span data-dish-source-group><a class="dish-source" data-dish-source target="_blank" rel="noopener noreferrer">配方来源</a> · </span><a class="dish-source" href="https://bytime-lab.github.io/nutrition-data/site/#source-comparisons" target="_blank" rel="noopener noreferrer">不同来源对照</a></p></div>';
      }).join("");
      drawOptions();
      if(Number.isInteger(focus))qs(list,'[data-dish-name="'+focus+'"]')?.focus();
    }
    function totals(){
      qs(yieldGroup,"[data-yield-name]").textContent=dishes.length>1?" · "+dishes[active].name:"";
      yieldChart.hidden=true;
      yieldNote.textContent="食材按整锅输入，菜品分量填本次吃的克数。";
      dishes.forEach((dish,i)=>{
        const status=qs(list,'[data-dish-energy-status="'+i+'"]');
        const standardDish=dishReference(dish);
        const choices=referenceChoices(dish), select=qs(list,'[data-dish-reference="'+i+'"]');
        const links=qs(list,'[data-dish-estimate-links="'+i+'"]');
        links.hidden=!choices.length;
        const source=qs(links,'[data-dish-source]');
        qs(links,'[data-dish-source-group]').hidden=!standardDish;
        if(standardDish)source.href=standardDish.source.kind==="dish-recipe"
          ?"https://bytime-lab.github.io/nutrition-data/site/?q="+encodeURIComponent(standardDish.name)
          :standardDish.source.url;
        select.closest('label').hidden=choices.length<2;
        if(choices.length>1){
          const markup='<option value="">选择参考做法</option>'+choices.map(row=>
            '<option value="'+row.id+'">'+esc([row.source.name,row.category,row.preparation,reference(row)].filter(Boolean).join(' · '))+'</option>').join('');
          if(select.dataset.choices!==markup){select.innerHTML=markup;select.dataset.choices=markup}
          select.value=standardDish?.id??"";
        }
        const allergy=qs(list,'[data-dish-allergens="'+i+'"]');
        const directFood=choices.length||isRatio(dish)||dish.items.length?null:exactFood(dish);
        let allergyWarning="";
        if(standardDish||directFood){
          allergyWarning=allergenMarkup(standardDish?.allergen_info||directFood?.allergen_info,
            !standardDish?.allergen_info&&!directFood?.allergen_info?"请核对参考配方及实际配料。":undefined);
        }else if(choices.length>1){
          const possible=[...new Set(choices.flatMap(row=>[...(row.allergen_info?.contains||[]),...(row.allergen_info?.possible||[])]))];
          allergyWarning=allergenMarkup({possible,unknown:true},"提示汇总自同名参考配方。实际配料请向制作者确认。");
        }else if(!dish.estimate&&dish.name.trim()&&!dish.items.length&&!dish.ingredients?.length){
          allergyWarning=allergenMarkup(null,"暂无配方可供查阅，请核对实际配料。");
        }
        if(dish.estimate){
          allergyWarning+=allergenMarkup({possible:dish.estimate.allergens,unknown:true},
            "过敏原提示来自原照片识别草稿。照片无法核实过敏原，请核对实际食材、调味料和共用器具。");
        }
        if(allergy.dataset.markup!==allergyWarning){allergy.innerHTML=allergyWarning;allergy.dataset.markup=allergyWarning}
        const similar=qs(list,'[data-dish-similar="'+i+'"]');
        const key=nameKey(dish.name);
        const alternatives=key.length>=2&&!choices.length&&!directFood&&!isRatio(dish)&&!dish.items.length?
          [...new Set(ctx.state.dishReferences.filter(row=>[row.name,...row.aliases].some(a=>nameKey(a).includes(key))).map(row=>row.name))].slice(0,3):[];
        similar.innerHTML=alternatives.map(name=>'<button type="button" data-similar="'+i+'" value="'+esc(name)+'">'+esc(name)+'</button>').join('');
        let message="";
        if(standardDish){
          message=reference(standardDish)+(clampGrams(dish.portionGrams)?"":" · 填分量可估算");
          if(standardDish.source.kind==="research-recipe")message+=" · 研究配方换算";
          if(standardDish.note)message+=" · "+standardDish.note;
        }else if(choices.length>1)message="同名菜有多个参考配方，请选择做法。";
        else if(key&&!dish.items.length&&!dish.ingredients?.length){
          if(autoFood(dish))message=reference(directFood);
          else if(directFood)message="已找到参考值，请核对食材和重量。";
          else message="未匹配到这道菜，请补充食材和克数。";
        }else if(isRatio(dish)&&dish.ingredients.some(part=>!part.foodId||!part.ratio)){
          message="部分食材待确认";
        }
        status.dataset.base=message;
        status.textContent=message;
      });
      items.querySelectorAll("[data-item-energy]").forEach(node=>node.textContent="");
      refreshPreview();
    }
    function quickMatch(){
      const dish=dishes[active];
      const food=!referenceChoices(dish).length&&!isRatio(dish)&&!dish.items.length&&clampGrams(dish.portionGrams)
        ? exactFood(dish):null;
      matched.innerHTML=food?'<button type="button" class="fx-btn fx-secondary" data-match-food>'+esc(autoFood(dish)?"查看食材明细":"按 "+food.name+" "+fmt(dish.portionGrams,2)+" 克计算")+'</button>':"";
      const control=qs(matched,"button");
      if(control)control.onclick=()=>{addItem(food.id,dish.portionGrams);dish.linked=true;drawItems()};
      if(dish.estimate&&isRatio(dish)&&recipesFor(dish).length){
        matched.innerHTML='<button type="button" class="fx-btn fx-secondary" data-use-recipe>改用整菜参考</button>';
        qs(matched,"button").onclick=()=>{
          dish.savedParts=dish.ingredients;dish.ingredients=null;currentTab="manual";showActive();
        };
      }else if(dish.savedParts&&!dish.items.length){
        matched.innerHTML='<button type="button" class="fx-btn fx-secondary" data-restore-parts>恢复食材草稿</button>';
        qs(matched,"button").onclick=()=>{
          dish.ingredients=dish.savedParts;dish.savedParts=null;dish.referenceDishId=null;showActive();
        };
      }
    }
    function ratioUpdate(){
      const dish=dishes[active];
      for(const [index,part] of dish.ingredients.entries()){
        const row=qs(items,'[data-ingredient="'+index+'"]');
        if(!row)continue;
        const food=foodById.get(Number(part.foodId));
        qs(row,"[data-ingredient-weight]").textContent="分量待确认";
        qs(row,"[data-ingredient-reference]").textContent=reference(food);
        qs(row,"[data-ingredient-source]").innerHTML=food?
          (isVerified(food)?'<span>'+esc(food.source.preparation)+' · '+esc(food.source.name)+'</span> '+sourceLink(food):'<span>步时内置参考</span>'):
          '<span>未匹配，请搜索并手动选择参考食材。</span>';
        const allergy=qs(row,"[data-ingredient-allergens]");
        const warning=food?allergenMarkup(food.allergen_info,"请以实际配料和包装标示为准。"):
          part.name.trim()?allergenMarkup(null,"选择参考食材后可查看对应标注。"):"";
        if(allergy.dataset.markup!==warning){allergy.innerHTML=warning;allergy.dataset.markup=warning}
        qs(row,"[data-ingredient-kcal]").textContent="热量待估算";
        const hints=qs(row,"[data-part-hints]"),needle=nameKey(part.name).replace(/片$|块$|丝$/,"");
        hints.innerHTML=food||needle.length<2?"":foods.filter(f=>isVerified(f)&&nameKey(f.name).includes(needle)).slice(0,4).map(f=>
          '<button type="button" data-choose-part="'+f.id+'">'+esc(f.name)+'</button>').join("");
      }
      const ratio=totalRatio(dish), status=qs(method,"[data-ratio-summary]");
      if(status)status.textContent=ratio>100?"占比合计 "+fmt(ratio,2)+"%，请调整到不超过 100%。":
        "占比已填 "+fmt(ratio,2)+"%"+(ratio<100?"，剩余部分暂不计入热量。":"。");
    }
    function drawRatioItems(dish){
      items.innerHTML=dish.ingredients.map((part,i)=>'<div class="dish-component" data-ingredient="'+i+'">'+
        '<div class="dish-component-inputs"><label class="fx-field"><span>食材名称</span><input type="text" data-part-name maxlength="60" required value="'+esc(part.name)+'"></label>'+
        '<label class="fx-field"><span>占比（%）</span><input type="number" inputmode="decimal" min=".01" max="100" step=".01" data-part-ratio placeholder="待确认" value="'+esc(part.ratio??"")+'"></label>'+
        '<button type="button" class="fx-iconbtn" data-remove-part aria-label="移除这项食材">'+ico("close")+'</button></div>'+
        '<div data-part-hints></div><div class="dish-reference-picker"><label class="fx-field"><span>搜索参考食材</span><input type="search" data-part-search placeholder="例如 水煮鸡蛋"></label>'+
        '<label class="fx-field"><span>参考食材</span><select data-part-food>'+matchingChoices("",part.foodId)+'</select></label></div>'+
        '<p class="dish-reference"><span data-ingredient-weight></span><span data-ingredient-reference></span><strong data-ingredient-kcal></strong></p><p class="dish-reference fx-note" data-ingredient-source></p><div data-ingredient-allergens aria-live="polite"></div></div>').join("");
      dish.ingredients.forEach((part,i)=>{
        qs(items,'[data-ingredient="'+i+'"] select').value=part.foodId??"";
      });
      ratioUpdate();
    }
    function drawItems(){
      const dish=dishes[active];
      yieldGroup.hidden=isRatio(dish)||!dish.items.length;
      yieldGroup.open=dish.yieldGrams!=null;
      yieldInput.value=dish.yieldGrams??"";
      if(isRatio(dish))drawRatioItems(dish);
      else items.innerHTML=dish.items.map((x,i)=>{
        const food=foodById.get(Number(x.foodId)),name=food?.name||"食材";
        return '<div class="fx-draft-row"><div><b>'+esc(name)+'</b><small class="dish-unit-kcal">'+reference(food)+'</small><small data-item-energy></small>'+allergenMarkup(food?.allergen_info,"请以实际配料和包装标示为准。")+'</div><label><input data-grams="'+i+'" type="number" step=".01" min=".1" max="10000" required aria-label="'+esc(name)+'重量（克）" value="'+esc(x.grams)+'"><span>克</span></label>'+iconButton("移除食材","remove-food",i,"close")+'</div>';
      }).join("");
      quickMatch();
      totals();
    }
    function addItem(foodId,grams,dish=dishes[active]){
      dish.linked=false;
      const found=dish.items.find(x=>x.foodId==foodId);
      if(found)found.grams=Math.round(100*(Number(found.grams||0)+Number(grams)))/100;
      else dish.items.push({foodId:Number(foodId),grams:Number(grams)});
    }
    yieldInput.oninput=()=>{
      dishes[active].yieldGrams=yieldInput.value===""?null:Number(yieldInput.value);
      dishes[active].linked=false;
      totals();
    };
    list.oninput=e=>{
      if(e.target.hasAttribute("data-dish-name")){
        const dish=dishes[Number(e.target.dataset.dishName)];
        if(nameKey(dish.name)!==nameKey(e.target.value)){
          dish.referenceDishId=null;
          if(dish.linked){dish.items=[];dish.linked=false;if(dish===dishes[active])drawItems()}
        }
        dish.name=e.target.value;
        drawOptions();
        quickMatch();
        totals();
      }
      if(e.target.hasAttribute("data-dish-portion")){
        const dish=dishes[Number(e.target.dataset.dishPortion)];
        dish.portionGrams=e.target.value===""?null:Number(e.target.value);
        if(["recipe","portion"].includes(dish.weightBasis)){
          dish.weightBasis="estimate";
          const basis=e.target.closest(".dish-form-entry").querySelector("[data-photo-basis]");
          if(basis)basis.textContent="重量依据 · 自行估算";
        }
        if(dish.linked&&dish.items.length===1){
          dish.items[0].grams=dish.portionGrams??"";
          if(dish===dishes[active])qs(items,'[data-grams]').value=dish.items[0].grams;
        }
        if(dish===dishes[active]&&isRatio(dish))ratioUpdate();
        quickMatch();totals();
      }
    };
    list.onchange=e=>{
      if(e.target.matches("[data-dish-amount-source]")){
        const current=dishes[Number(e.target.dataset.dishAmountSource)];
        if(current.photoOrigin){e.target.value="photo";return}
        current.amountSource=e.target.value;
        if(current.amountSource!=="photo"){
          delete current.weightBasis;
          e.target.closest(".dish-form-entry").querySelector("[data-photo-basis]")?.remove();
        }
        totals();
        return;
      }
      if(!e.target.matches("[data-dish-reference]"))return;
      dishes[Number(e.target.dataset.dishReference)].referenceDishId=Number(e.target.value)||null;
      totals();
    };
    list.onclick=e=>{
      const similar=e.target.closest("[data-similar]");
      if(similar){
        const name=qs(list,'[data-dish-name="'+similar.dataset.similar+'"]');
        name.value=similar.value;name.dispatchEvent(new Event("input",{bubbles:true}));name.focus();return;
      }
      const edit=e.target.closest("[data-edit-parts]");
      if(edit){
        active=Number(edit.dataset.editParts);drawOptions();showActive();
        const panel=qs(form,".dish-nutrition");panel.open=true;panel.scrollIntoView({block:"nearest"});
        return;
      }
      const remove=e.target.closest("[data-remove-dish]");
      if(!remove)return;
      const i=Number(remove.dataset.removeDish);
      dishes.splice(i,1);
      active=Math.max(0,Math.min(active-(i<active?1:0),dishes.length-1));
      drawDishes(active);showActive();
    };
    qs(form,"[data-add-dish]").onclick=()=>{
      if(dishes.length>=30){m.error("每餐最多添加三十道菜。");return}
      dishes.push({name:"",items:[]});active=dishes.length-1;drawDishes(active);showActive();
    };
    picker.onchange=()=>{active=Number(picker.value);drawOptions();showActive()};
    items.onclick=e=>{
      const choose=e.target.closest("[data-choose-part]");
      if(choose){
        const select=qs(choose.closest("[data-ingredient]"),"[data-part-food]");
        select.innerHTML=matchingChoices("",null);select.value=choose.dataset.choosePart;
        select.dispatchEvent(new Event("change",{bubbles:true}));return;
      }
      const removedPart=e.target.closest("[data-remove-part]");
      if(removedPart){
        dishes[active].ingredients.splice(Number(removedPart.closest("[data-ingredient]").dataset.ingredient),1);
        drawItems();return;
      }
      const remove=e.target.closest("[data-fx=remove-food]");
      if(remove){
        const dish=dishes[active];dish.items.splice(Number(remove.dataset.id),1);
        if(!dish.items.length){dish.yieldGrams=null;if(dish.linked){dish.portionGrams=null;drawDishes()}}
        dish.linked=false;drawItems();
      }
    };
    items.oninput=e=>{
      if(e.target.hasAttribute("data-grams")){
        const dish=dishes[active];
        dish.items[Number(e.target.dataset.grams)].grams=e.target.value;
        if(dish.linked&&dish.items.length===1){
          dish.portionGrams=e.target.value===""?null:Number(e.target.value);
          if(["recipe","portion"].includes(dish.weightBasis)){
            dish.weightBasis="estimate";
            const basis=list.children[active]?.querySelector("[data-photo-basis]");
            if(basis)basis.textContent="重量依据 · 自行估算";
          }
          qs(list,'[data-dish-portion="'+active+'"]').value=e.target.value;
        }
        totals();
      }
      const row=e.target.closest("[data-ingredient]");
      if(row&&e.target.matches("[data-part-ratio],[data-part-name]")){
        const part=dishes[active].ingredients[Number(row.dataset.ingredient)];
        if(e.target.hasAttribute("data-part-ratio"))part.ratio=e.target.value===""?null:Number(e.target.value);
        else {
          if(nameKey(part.name)!==nameKey(e.target.value)){
            part.foodId=null;
            qs(row,"[data-part-food]").value="";
          }
          part.name=e.target.value;
        }
        ratioUpdate();totals();
      }
      if(row&&e.target.matches("[data-part-search]")){
        const part=dishes[active].ingredients[Number(row.dataset.ingredient)];
        const select=qs(row,"[data-part-food]");
        select.innerHTML=matchingChoices(e.target.value,part.foodId);
        select.value=part.foodId??"";
      }
    };
    items.onchange=e=>{
      if(!e.target.hasAttribute("data-part-food"))return;
      const row=e.target.closest("[data-ingredient]");
      const part=dishes[active].ingredients[Number(row.dataset.ingredient)];
      part.foodId=e.target.value?Number(e.target.value):null;
      if(!part.name.trim()&&part.foodId){
        part.name=foodById.get(part.foodId).name;
        qs(row,"[data-part-name]").value=part.name;
      }
      ratioUpdate();totals();
    };
    function showActive(){
      selectTab(isRatio(dishes[active])?"ratio":currentTab==="text"?"text":"manual");
    }
    function selectTab(tab){
      m.error("");
      const dish=dishes[active];
      if(tab==="ratio"&&!isRatio(dish)){
        if(dish.items.length){
          m.error("这道菜已有称重食材。如需改为按比例，请先移除这些食材。");
          return;
        }
        dish.ingredients=[];
      }
      if(tab!=="ratio"&&isRatio(dish)){
        if(dish.ingredients.length){
          m.error("这道菜已有比例食材。如需改为按克数，请先移除这些食材。");
          return;
        }
        dish.ingredients=null;
      }
      currentTab=tab;
      form.querySelectorAll("[data-tab]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.tab===tab)));
      if(tab==="ratio"){
        method.innerHTML='<p class="fx-note" data-ratio-summary></p><button type="button" class="fx-btn fx-secondary" data-add-ingredient>'+ico("plus")+'添加食材比例</button>';
        qs(method,"button").onclick=()=>{
          if(dish.ingredients.length>=30){m.error("每道菜最多添加三十项食材。");return}
          dish.ingredients.push({name:"",ratio:null,foodId:null});drawItems();
          items.querySelectorAll("[data-part-name]")[dish.ingredients.length-1]?.focus();
        };
        drawItems();return;
      }
      if(tab==="text"){
        method.innerHTML='<div class="fx-pick"><label class="fx-field"><span>输入食材和分量</span><textarea data-desc rows="2" maxlength="1800" placeholder="例如 米饭150克，烤鸡胸肉100克"></textarea></label>'+button("解析并添加","parse","secondary","plus")+'<p data-feedback class="fx-note" aria-live="polite"></p></div>';
        const parse=qs(method,"button");
        parse.onclick=async()=>{
          const text=qs(method,"textarea").value.trim(), dish=dishes[active];
          if(!text){m.error("请先输入食材和重量。");return}
          parse.disabled=true;m.error("");
          try{
            const {dishes:rows}=await api(ctx,"recipes/parse","POST",{text});
            if(!parse.isConnected||dish!==dishes[active]||text!==qs(method,"textarea").value.trim())return;
            if(rows.some(row=>row.match!=="food"||!row.items.length)){
              if(!qs(importPanel,"textarea").value.trim()){
                importPanel.open=true;
                qs(importPanel,"textarea").value=text;
                qs(importPanel,"[data-recipe-read]").click();
                qs(importPanel,"textarea").focus();
              }
              m.error("有整道菜或待核对的食材，请在「识别菜谱」中确认。");
              return;
            }
            for(const row of rows)addItem(row.items[0].foodId,row.items[0].grams,dish);
            if(!dish.photoOrigin&&rows.some(row=>row.amountSource==="estimate"))dish.amountSource="estimate";
            if(!dish.name.trim()&&rows.length===1) dish.name=rows[0].name;
            drawDishes();
            qs(method,"textarea").value="";
            qs(method,"[data-feedback]").textContent="已添加 "+rows.length+" 项，请核对食材和重量。";
            drawItems();
          }catch(e){m.error(e.message)}finally{parse.disabled=false}
        };
        drawItems();
        return;
      }
      method.innerHTML='<div class="fx-pick"><label class="fx-field"><span>搜索食材</span><input type="search" placeholder="例如 鸡肉、米饭" data-search></label><div class="fx-fieldgrid"><label class="fx-field"><span>食材</span><select data-food></select></label><label class="fx-field"><span>食材重量（克）</span><input type="number" data-amount min=".1" max="10000" step=".01" value="100"></label></div>'+button("添加到所选菜品","add-food","secondary","plus")+'</div>';
      const pick=qs(method,"[data-food]"),search=qs(method,"[data-search]"),amount=qs(method,"[data-amount]");
      const renderFoods=()=>{
        pick.innerHTML=matchingChoices(search.value,null);
        if(search.value.trim()&&pick.options.length===2)pick.selectedIndex=1;
      };
      search.oninput=renderFoods;renderFoods();
      const unit=document.createElement("p");
      unit.className="fx-note";
      pick.closest(".fx-fieldgrid").after(unit);
      const allergy=document.createElement("div");
      allergy.setAttribute("aria-live","polite");
      unit.after(allergy);
      const showReference=()=>{
        const selected=foodById.get(Number(pick.value));
        unit.textContent=selected?reference(selected):"选择食材后显示每百克参考值。";
        allergy.innerHTML=selected?allergenMarkup(selected.allergen_info,"请以实际配料和包装标示为准。"):"";
        allergy.hidden=!selected;
      };
      search.oninput=()=>{renderFoods();showReference()};
      pick.onchange=showReference;showReference();
      qs(method,"button").onclick=()=>{
        if(!pick.value||!amount.validity.valid||!Number(amount.value)){m.error("请选择食材并填写重量。");return}
        m.error("");addItem(pick.value,amount.value);drawItems();
      };
      drawItems();
    }
    form.querySelectorAll("[data-tab]").forEach(b=>b.onclick=()=>selectTab(b.dataset.tab));
    for(const dish of dishes){
      dish.linked=Boolean(!dish.yieldGrams&&dish.items.length===1&&dish.items[0].grams===dish.portionGrams&&exactFood(dish)?.id===dish.items[0].foodId);
    }
    const importPanel=qs(form,"[data-recipe-entry]");
    function appendDraft(suggestions){
      const keep=dishes.filter(d=>d.name.trim()||d.items.length||d.ingredients?.length||d.portionGrams!=null);
      if(keep.length+suggestions.length>30)throw Error("每餐最多三十道菜，请删减后再识别。");
      dishes.splice(0,dishes.length,...keep,...suggestions);
      active=keep.length;drawDishes();showActive();
      qs(form,".dish-nutrition").open=true;
      qs(form,'button[type=submit]').lastChild.textContent="确认并记录";
    }
    const hasPendingPrice=window.ByTimeMealEditor.canteenEntry(qs(form,"[data-canteen]"),ctx,rows=>{
      if(rows.some(r=>r.name==="米饭")&&dishes.some(d=>/米饭|白饭/.test(d.name)))throw Error("草稿中已经有米饭，请先核对是否重复。");
      appendDraft(rows);
      list.scrollIntoView({block:"nearest"});
    },existing?null:send);
    if(existing)window.ByTimeShortcuts?.comparison(qs(form,".meal-main"),ctx,existing);
    const hasPendingText=window.ByTimeMealEditor.textEntry(importPanel,ctx,result=>{
      appendDraft(result.dishes.map(row=>({
        name:row.name,portionGrams:row.portionGrams??null,referenceDishId:row.referenceDishId,
        items:row.items.map(i=>({foodId:i.foodId,grams:i.grams})),yieldGrams:row.yieldGrams??null,
        linked:row.match==="food"&&row.items.length===1,amountSource:row.amountSource||""
      })));
      if(!existing&&result.mealName)form.elements.name.value=result.mealName;
      qs(list,'[data-dish-name="'+active+'"]')?.focus({preventScroll:true});
    });
    if(mode==="recipe")qs(importPanel,'textarea').focus();
    drawDishes();
    selectTab(isRatio(dishes[active])?"ratio":mode==="text"?"text":"manual");
    const photoHost=qs(form,"[data-meal-attachment]");
    if(window.ByTimeMealPhotos){
      const acceptSuggestions=recognized=>{
        const suggestions=recognized.map(row=>row.local?{
          ...row,linked:!row.yieldGrams&&row.items.length===1,photoOrigin:true,amountSource:"photo"
        }:({
          name:row.name,portionGrams:row.grams,items:[],ingredients:row.ingredients?.length?row.ingredients.map(i=>({...i})):null,
          estimate:{grams:row.grams,min:row.minGrams,max:row.maxGrams,allergens:row.allergen_info?.possible||[]},photoOrigin:true,amountSource:"photo"
        }));
        appendDraft(suggestions);
        const photoDetails=qs(photoHost,"details");
        if(photoDetails&&ctx.state.mealPhotoConsent!=null)photoDetails.open=false;
        list.scrollIntoView({block:"nearest"});
      };
      const save=qs(form,'button[type=submit]');
      const original=save.lastChild.textContent;
      attachment=window.ByTimeMealPhotos.attach(photoHost,ctx,m,mode==="photo",acceptSuggestions,{
        enabled:!existing&&!suggestion,
        editMeal:(id,date)=>{
          const item=ctx.state.meals.find(r=>r.id===id&&r.date===date);
          if(!item)return m.error("餐食已变化，请刷新后再核对。");
          if(!window.confirm("放下这份未保存的估算，打开原餐食？"))return;
          mealDialog(ctx,"manual",item);
        },
        canStart:()=>dishes.some(d=>d.name.trim()||d.items.length||d.ingredients?.length||d.portionGrams!=null)||
          hasPendingPrice()||hasPendingText()||qs(method,"textarea")?.value.trim()
          ?"已有餐食草稿。请先保存或清空，再分析整餐。":"",
        change:plate=>{
          const reviewing=!!plate?.pending();
          form.classList.toggle("plate-reviewing",reviewing);
          if(reviewing)qs(photoHost,"details").open=true;
          save.lastChild.textContent=reviewing?plate.saveLabel():original;
        }
      });
      const photoDetails=qs(photoHost,"details");
      const photoHeader=qs(photoDetails,"summary");
      photoHeader.innerHTML=ico('photo')+'饮食照片';
      if(mode==="photo"){
        form.prepend(photoHost);
        photoHost.classList.add("fr-wide");
      }
    }
    submit(m,ctx,form,async v=>{
      if(hasPendingPrice())throw Error("还有称重菜未加入草稿。请先加入或清空称重信息。");
      if(hasPendingText()){
        importPanel.open=true;qs(importPanel,"textarea").focus();
        throw Error("还有菜谱文字未加入草稿，请先识别并加入，或清空文字。");
      }
      if(attachment?.plate?.pending()){
        const packet=attachment.plate.ready();
        await attachment.ready();
        const replay=await send.recover();
        if(replay)return {saved:replay,date:v.date,message:"已核对上次保存结果。"};
        if(!m.dialog.isConnected)return;
        if(!packet||JSON.stringify(packet)!==JSON.stringify(attachment.plate.ready())||
            v.name!==form.elements.name.value||v.date!==form.elements.date.value)
          throw Error("餐次、日期或分量有变化，请重新核对。");
        const saved=await send("meals/photo-confirm","POST",{...packet,name:v.name,date:v.date});
        const result={saved,date:v.date,message:(saved.completedPlan?v.name+"已按实吃完成。":v.name+"已记入本机。")+
          (saved.photoQueued?"等待核对同步回执。":"")};
        if(!saved.replayed){
          try{await attachment.save(v.date)}catch{
            result.message="餐食已保存，照片归档失败。可从饮食日历重新添加照片。";
          }
        }
        return result;
      }
      if(!dishes.every(d=>d.name.trim()))throw Error("请补齐菜品名称再保存。");
      if(dishes.some(d=>!isRatio(d)&&d.items.some(i=>!clampGrams(i.grams))))throw Error("请核对各道菜的食材重量。");
      for(const dish of dishes.filter(isRatio)){
        if(totalRatio(dish)>100)throw Error("「"+dish.name.trim()+"」的食材占比合计不能超过 100%。");
        if(dish.ingredients.some(i=>!i.name.trim()||i.ratio!=null&&(!Number.isFinite(i.ratio)||i.ratio<.01||i.ratio>100))){
          throw Error("请核对「"+dish.name.trim()+"」的食材名称与占比。");
        }
      }
      if(attachment)await attachment.ready();
      const replay=await send.recover();
      if(replay)return {saved:replay,date:existing?.date||v.date,message:"已核对上次保存结果。"};
      const input=(name,date)=>({name,date,dishes:dishes.map(d=>inputFor(d)),...refreshPreview.selection()});
      const body=input(v.name,v.date);
      let checked,saved;
      try{
        checked=await api(ctx,"meals/preview","POST",{...body,...(existing?{editId:existing.id,revision:existing.revision}:{})});
        if(!m.dialog.isConnected)return;
        if(JSON.stringify(body)!==JSON.stringify(input(form.elements.name.value,form.elements.date.value))){
          throw Error("分量或计划已变更，请重新确认。");
        }
        if(!checked.dayPreview?.revision)throw Error("当日记录尚未读完，请稍后再试。");
        refreshPreview.verify(checked);
        saved=await send(existing?"meals/"+existing.id:"meals",existing?"PUT":"POST",{
          ...body,...(existing?{revision:existing.revision}:{}),dayRevision:checked.dayPreview.revision,
          budgetRevision:checked.dayPreview.budgetRevision
        });
      }catch(error){
        if(body.completeMealPlan&&error.status===409&&m.dialog.isConnected)refreshPreview();
        throw error;
      }
      const result={saved,date:v.date,message:v.name+(existing?"已更新":saved.completedPlan?"已记入，计划已完成。":"已记入")};
      if(attachment&&!saved.replayed){
        try{await attachment.save(v.date)}catch(e){
          return {...result,message:"餐食已保存，照片保存失败。可从饮食日历重新添加照片。"};
        }
      }
      if(!checked.complete)result.message="餐食已保存，待补的热量暂未计入当天摄入。";
      return result;
    });
    if(portion&&dishes[portion.dish]){
      active=portion.dish;
      drawOptions();showActive();
      requestAnimationFrame(()=>{
        const d=dishes[active];
        // Only a linked, single-food dish keeps portion and ingredient weight in sync.
        // For a recipe the user is editing one ingredient, not the whole serving.
        const target=!d.linked&&d.items.length&&!d.yieldGrams&&!isRatio(d)&&!d.referenceDishId
          ?items.querySelectorAll("[data-grams]")[portion.item||0]:qs(list,'[data-dish-portion="'+active+'"]');
        if(target){
          target.focus({preventScroll:true});
          target.select();
          target.scrollIntoView({block:"center",behavior:"instant"});
        }
      });
    }
  }
  function metricDialog(ctx,entry=null){
    const data=[["体重（公斤）","weight",20,450,.1],["睡眠（小时）","sleep",0,24,.1],["睡眠质量（一级至十级）","sleepQuality",1,10,1],["疲劳程度（一级至十级）","fatigue",1,10,1],["体脂率（百分比）","bodyFat",1,75,.1],["腰围（厘米）","waist",30,300,.1],["肌肉酸痛（一级至十级）","soreness",1,10,1],["训练意愿（一级至十级）","motivation",1,10,1],["静息心率（每分钟次数）","pulse",20,240,1],
      ["呼吸频率（次／分）","respiratoryRate",1,100,.01],["心率变异性（毫秒）","hrv",0,2000,.01],
      ["日常步数（步）","steps",0,300000,1],["活动能量（千卡）","activeEnergy",0,30000,.01],
      ["运动时长（分钟）","activeMinutes",0,1440,.01],["已完成运动（次）","completedWorkouts",0,100,1]];
    const initial=entry?.date||ctx.entryDate||ctx.state.today;
    const send=metricRequest(ctx), clocks=["bedtime","wakeTime"], sleep=[...clocks,"sleep"];
    const original=entry||ctx.state.metrics.find(r=>r.date===initial);
    let current=original;
    const controls=fields=>fields.map(([l,k,min,max,step])=>
      reqNum(l,k,original?.[k]??"",min,max,step===1?1:"any",false)).join("");
    const basic=[data[0],data[1],data[2],data[3],data[6],data[7]];
    const extra=data.filter(item=>!basic.includes(item));
    const m=layer(entry?"编辑身体记录":"记录身体状态","身体与恢复",
      '<form class="fx-form" novalidate><div class="fx-fieldgrid">'+
      field("记录日期","date",initial,{type:"date",max:ctx.state.today,wide:true,required:true})+
      controls(basic.slice(0,2))+field("入睡时间","bedtime",original?.bedtime||"",{type:"time"})+
      field("起床时间","wakeTime",original?.wakeTime||"",{type:"time"})+controls(basic.slice(2))+
      '</div><details data-metric-extra><summary>围度、体脂与设备读数</summary><div class="fx-fieldgrid">'+
      controls(extra)+'</div></details><p class="fx-note" data-metric-source></p>'+saveButton("保存记录")+'</form>');
    const form=qs(m.body,"form"),stamp=form.elements.date,ui=qs(form,"[data-metric-source]");
    m.dialog.classList.add("metric-dialog");
    const showError=m.error;
    m.error=message=>{
      showError(message);
      if(message)qs(m.dialog,'.fx-error').scrollIntoView({block:'nearest'});
    };
    form.addEventListener("submit",()=>{
      if(form.querySelector("[data-metric-extra] :invalid"))qs(form,"[data-metric-extra]").open=true;
    });
    const keys=[...clocks,...data.map(row=>row[1])];
    let editing=initial;
    function values(v){
      return Object.fromEntries(keys.map(k=>[k,v[k]===""?null:clocks.includes(k)?v[k]:Number(v[k])]));
    }
    function delta(v){
      return Object.fromEntries(Object.entries(values(v)).filter(([k,x])=>(current?.[k]??null)!==x));
    }
    function describe(){
      ui.textContent=(current?"已带入当天记录，只更新改动项。":"可只填写一项。")+"睡眠记在醒来日。";
    }
    describe();
    if(!entry)stamp.addEventListener("change",()=>{
      if(!stamp.value||stamp.value===editing)return;
      const found=ctx.state.metrics.find(row=>row.date===stamp.value);
      const edits=delta(formVals(form));
      if(Object.keys(edits).length&&(current||found)&&!confirm("切换日期会放弃本次修改，读取指定日期的记录。继续吗？")){
        stamp.value=editing;return;
      }
      if(current||found)for(const k of keys)form.elements[k].value=found?.[k]??"";
      editing=stamp.value;current=found;describe();
    });
    submit(m,ctx,form,async v=>{
      if(!entry&&v.date!==editing)throw Error("请先确认记录日期。");
      const changes=delta(v),before={};
      if(entry&&v.date!==initial)changes.date=v.date;
      if(!Object.keys(changes).length){
        if(current)return "身体记录没有变化。";
        throw Error("请至少填写一项身体或恢复数据。");
      }
      if(current){
        for(const k of Object.keys(changes))before[k]=current[k]??null;
        if(sleep.some(k=>Object.hasOwn(changes,k)))for(const k of sleep)before[k]=current[k]??null;
      }
      try{
        const result=await send(current?"PUT":"POST",current?.id??null,
          {...(current?versionOf(current):{date:v.date}),before,changes});
        return result.repeated?"已核对这条身体记录。":result.merged?"已保存，保留了其他窗口更新的指标。":"身体记录已保存。";
      }catch(error){
        if(error.status===409&&m.dialog.isConnected&&!form.querySelector("[data-metric-refresh]")){
          const reset=document.createElement("button");
          reset.type="button";reset.className="fx-btn fx-secondary";reset.dataset.metricRefresh="";
          reset.textContent="重新读取原记录";
          reset.onclick=async()=>{
            const d=current?.date||editing;
            if(!confirm("将放弃尚未保存的修改，读取当天最新记录。继续吗？"))return;
            try{
              const state=await ctx.refresh();
              if(!state||!m.dialog.isConnected)return;
              m.finish();
              metricDialog({...ctx,state,entryDate:d},entry?state.metrics.find(row=>row.date===d):null);
            }catch{m.error("暂时无法刷新，请稍后重试。")}
          };
          qs(form,".fx-form-foot").prepend(reset);
        }
        throw error;
      }
    });
  }
  function profileDialog(ctx){
    const p=ctx.state.profile;
    // Fixed goals are dated separately. The profile may still hold a stale
    // template, and today's automatic estimate must never populate this form.
    const fixed=ctx.state.fixedTargets||{};
    const fields=[
      ["energyTarget","kcal","能量（千卡）",1200,8000,1],
      ["proteinTarget","protein","蛋白质（克）",10,400,.01],
      ["carbsTarget","carbs","碳水化合物（克）",10,1000,.01],
      ["fatTarget","fat","脂肪（克）",10,350,.01]
    ];
    const missing=fields.filter(([,key])=>fixed[key]==null).length;
    const modes=[["自动","按档案估算"],["固定","使用固定值"]];
    if(!p.nutritionMode)modes.unshift(["","沿用当前设置"]);
    const nutrition='<details data-fixed-targets class="fx-details"'+(missing&&p.nutritionMode!=="自动"?' open':'')+'>'+
      '<summary>每日营养目标</summary>'+field("配餐目标","nutritionMode",p.nutritionMode||"",{choices:modes})+
      '<p class="fx-note" data-target-note></p><div data-target-values class="fx-fieldgrid">'+
      fields.map(([name,key,label,min,max,step])=>field(label,name,fixed[key]??"",{type:"number",min,max,step,
        required:fixed[key]!=null,placeholder:"未设置"})).join("")+'</div></details>';
    const extra='<details class="fx-details"><summary>训练时长与恢复目标</summary><div class="fx-fieldgrid">'+
      reqNum("单次训练（分钟）","sessionMinutes",p.sessionMinutes??"",5,180,1,false)+
      reqNum("目标腰围（厘米）","targetWaist",p.targetWaist??"",30,300,.01,false)+
      reqNum("睡眠目标（小时）","sleepGoal",p.sleepGoal??"",.01,24,.01,false)+
      field("目标入睡","bedGoal",p.bedGoal||"",{type:"time"})+field("目标起床","wakeGoal",p.wakeGoal||"",{type:"time"})+
      '</div><p class="fx-note">目标时间不会开启或更改系统提醒。</p></details>'+
      '<details class="fx-details"><summary>配餐与食堂计价</summary><div class="fx-fieldgrid">'+
      field("默认饮食模式","dietPattern",p.dietPattern||"",{choices:[["","不限"],...(ctx.state.mealPatterns||[]).map(x=>[x.id,x.title])]})+
      reqNum("计价金额（元）","yuanPerUnit",p.canteenPrice?.yuanPerUnit??"",.01,10000,.01,false)+
      reqNum("对应重量（克）","unitGrams",p.canteenPrice?.unitGrams??"",.01,10000,.01,false)+
      reqNum("每碗米饭（克）","riceGramsPerBowl",p.canteenPrice?.riceGramsPerBowl??"",.01,2000,.01,false)+
      '</div></details>';
    const m=layer("编辑个人档案","个人设置",'<form class="fx-form" novalidate><h3>基本资料</h3><div class="fx-fieldgrid">'+field("称呼","name",p.name,{required:true})+field("性别","sex",p.sex||"未填写",{choices:["未填写","男","女"]})+reqNum("年龄（岁）","age",p.age??"",18,110,1,false)+reqNum("身高（厘米）","height",p.height??"",70,260,.01,false)+reqNum("当前体重（公斤）","weight",p.weight??"",20,450,.01,false)+reqNum("目标体重（公斤）","targetWeight",p.targetWeight??"",20,450,.01,false)+'</div><h3>训练与目标</h3><div class="fx-fieldgrid">'+reqNum("每周训练天数","trainingDays",p.trainingDays??"",0,7,1,false)+field("目标日期","deadline",p.deadline||"",{placeholder:"例如 2027-03-01"})+field("训练经验","experience",p.experience||"")+field("可用设备","equipment",p.equipment||"")+field("饮食偏好或限制","diet",p.diet||"")+field("运动表现目标","performanceGoal",p.performanceGoal||"")+'</div>'+nutrition+extra+saveButton("保存档案")+'</form>');
    const form=qs(m.body,"form"),mode=form.elements.namedItem("nutritionMode");
    function updateTargets(){
      const automatic=mode.value==="自动";
      const count=fields.filter(([name])=>!form.elements.namedItem(name).value).length;
      const panel=qs(form,"[data-target-values]");
      panel.hidden=automatic;
      for(const input of panel.querySelectorAll("input"))input.disabled=automatic;
      qs(form,"[data-fixed-targets] summary").textContent="每日营养目标"+
        (automatic?" · 按档案估算":count?" · "+count+" 项未设置":"");
      qs(form,"[data-target-note]").textContent=automatic?"采用档案估算，本次不修改固定值。":
        count?"补齐四项后可推荐下一餐。":"修改从今天开始生效。";
    }
    mode.addEventListener("change",updateTargets);
    qs(form,"[data-target-values]").addEventListener("input",updateTargets);
    updateTargets();
    submit(m,ctx,form,async v=>{const numeric=["age","height","weight","targetWeight","trainingDays","targetWaist","sessionMinutes","sleepGoal"];
      const b={...v},price={};
      for(const [name,key] of fields){
        if(!v[name]||mode.value==="自动"){delete b[name];continue}
        b[name]=Number(v[name]);
        if(!ctx.state.fixedTargets)continue;
        if(b[name]===fixed[key]&&!(mode.value==="固定"&&p.nutritionMode!=="固定"))delete b[name];
        else b.fixedTargetDate=ctx.state.today;
      }
      for(const k of ["yuanPerUnit","unitGrams","riceGramsPerBowl"]) {
        if(v[k])price[k]=Number(v[k]);delete b[k];
      }
      b.canteenPrice=Object.keys(price).length?price:null;
      for(const k of numeric){if(v[k]!=="")b[k]=Number(v[k]);else b[k]=null}await api(ctx,"profile","PUT",{...b,profileRevision:ctx.state.profileRevision})});
  }
  function coachDialog(ctx){
    const c=ctx.state.coach;
    const m=layer("综合教练","本地规则建议",'<div class="fx-coach-highlight">'+ico("coach")+'<div><h3>'+esc(c.title)+'</h3><p>'+esc(c.body)+'</p></div></div><ul class="fx-advice">'+(c.items||[]).map(i=>'<li>'+esc(i)+'</li>').join("")+'</ul><div class="fx-chat" aria-live="polite"></div><form class="fx-form" novalidate><label class="fx-field"><span>向教练提问</span><textarea rows="2" required maxlength="500" name="question" placeholder="例如：我今天的训练完成得怎么样？"></textarea></label><div class="fx-form-foot"><button type="submit" class="fx-btn fx-primary">'+ico("arrow")+'发送问题</button></div></form><p class="fx-note">建议由本地规则根据当前档案生成，不会发送到外部服务。仅作一般运动与生活记录参考。</p>');
    const form=qs(m.body,"form"),chat=qs(m.body,".fx-chat");
    form.onsubmit=async e=>{e.preventDefault();m.error("");const q=form.elements.question.value.trim();if(!q){m.error("请先输入问题。");form.elements.question.focus();return}const b=qs(form,"button");if(b.disabled)return;b.disabled=true;try{const r=await api(ctx,"coach","POST",{text:q});chat.insertAdjacentHTML("beforeend",'<div><b>我的问题</b><p>'+esc(q)+'</p></div><div><b>教练建议</b><p>'+esc(r.reply)+'</p></div>');form.elements.question.value="";chat.lastElementChild.scrollIntoView({block:"nearest"})}catch(err){m.error(err.message)}finally{b.disabled=false}};
  }
  async function weeklyDialog(ctx){
    const m=layer("近七天周报","训练与营养回顾",'<p class="fx-note" role="status">正在汇总当前档案…</p>');
    try{const w=await api(ctx,"weekly");if(!m.dialog.isConnected)return;
      const facts=[["饮食记录",fmt(w.foodDays)+" 天"],["日均能量 · "+fmt(w.validDays)+" 天",w.averageKcal==null?"暂无记完的日期":fmt(w.averageKcal)+" 千卡"],["完成组数",fmt(w.completedSets)+" ／ "+fmt(w.plannedSets)+" 组"],["训练天数",fmt(w.trainingDays)+" 天"],[w.unknownSets?"已知训练量":"累计训练量",(w.knownVolume==null?"—":fmt(w.knownVolume,2)+" 公斤")+(w.unknownSets?" · "+w.unknownSets+" 组未填负重":"")],["身体记录",fmt(w.metricDays)+" 天"]];
      m.body.innerHTML='<p class="fx-copy">'+esc(dateText(w.start))+' 至 '+esc(dateText(w.end))+'</p><div class="fx-facts">'+facts.map(([k,v])=>'<div><span>'+esc(k)+'</span><b>'+esc(v)+'</b></div>').join("")+'</div><p class="fx-note">'+esc(w.message)+'</p>';
    }catch(e){m.body.textContent="无法读取本周报告。";m.error(e.message)}
  }
  function open(action,ctx,id){
    if(!ctx?.state)return false;const s=ctx.state;
    if(['library','plan-library','goal-settings','review','service-settings','training','workout','edit-workout'].includes(action)&&window.ByTimeTraining){
      return window.ByTimeTraining.open(action==='workout'||action==='training'?(ctx.viewMode==='goal'?'plan-library':'library'):action,ctx,id);
    }
    switch(action){
      case "meal":case "nutrition":mealDialog(ctx);break;case "photo":mealDialog(ctx,"photo");break;
      case "recipe":mealDialog(ctx,"recipe");break;
      case "suggested-meal":mealDialog(ctx,"manual",null,id);break;
      case "meal-portion":{const meal=s.meals.find(m=>m.id===id.meal);if(meal)mealDialog(ctx,"manual",meal,null,id);break}
      case "edit-meal":{const meal=s.meals.find(m=>m.id===id);if(meal)mealDialog(ctx,"manual",meal);break}
      case "metrics":case "metric":metricDialog(ctx);break;case "edit-metric":metricDialog(ctx,s.metrics.find(m=>m.id===id));break;
      case "weekly":weeklyDialog(ctx);break;case "profile":profileDialog(ctx);break;case "coach":coachDialog(ctx);break;case "motion":case "video":window.ByTimeSquat?.open(ctx);break;
      case "tutorial":window.ByTimeTutorial?.open(ctx);break;
      case "diet-patterns":window.ByTimeDietReference.open(ctx);break;
      case "meal-photo-gallery":window.ByTimePhotoGallery.open(ctx,"meal");break;
      case "fitness-gallery":window.ByTimePhotoGallery.open(ctx,"fitness");break;
      case "delete-meal":removeRecord(ctx,"meals",id,"餐食");break;case "delete-workout":removeRecord(ctx,"workouts",id,"训练");break;case "delete-metric":removeRecord(ctx,"metrics",id,"身体记录");break;
      default:return false;
    }return true;
  }
  window.ByTimeFeatures=Object.freeze({render,open,layer,close:()=>{while(currentDialog)currentDialog.finish()}});
})();
