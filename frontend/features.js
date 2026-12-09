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
  function layer(title,sub,body){
    if(currentDialog) currentDialog.finish();
    const oldFocus=document.activeElement;
    const dialog=document.createElement("dialog"), id=uid();
    dialog.className="fx-dialog";
    dialog.setAttribute("aria-labelledby",id);
    dialog.innerHTML='<section class="fx-sheet"><header class="fx-dialog-head"><div><span class="fx-mini">'+esc(sub)+'</span><h2 id="'+id+'">'+esc(title)+'</h2></div><button type="button" aria-label="关闭弹窗" class="fx-iconbtn" data-close>'+ico("close")+'</button></header><div class="fx-dialog-body">'+body+'</div><p class="fx-error" aria-live="assertive" hidden></p></section>';
    document.body.append(dialog);
    const urls=[];
    const obj={dialog,body:qs(dialog,'.fx-dialog-body'),urls,error:msg=>{const el=qs(dialog,'.fx-error');el.textContent=msg;el.hidden=!msg}};
    let finished=false;
    obj.finish=()=>{if(finished)return;finished=true;if(currentDialog===obj)currentDialog=null;urls.forEach(u=>URL.revokeObjectURL(u));if(dialog.open)dialog.close();dialog.remove();document.documentElement.classList.remove("fx-modal-open");if(oldFocus?.isConnected)oldFocus.focus({preventScroll:true});};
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
    const invalid=[...form.elements].find(x=>x.validity&&!x.validity.valid);
    if(invalid){const label=invalid.closest('label')?.querySelector('span')?.textContent||"必填项";err("请检查「"+label+"」的填写内容。");invalid.focus();return false}
    const date=form.elements.date;if(date && !/^\d{4}-\d{2}-\d{2}$/.test(date.value)){err("日期请填写为四位年、两位月和两位日，中间用短横线分隔。");date.focus();return false}
    return true;
  }
  async function api(ctx,path,method="GET",body){
    const url="/api/"+path+(path.includes("?")?"&":"?")+"mode="+encodeURIComponent(ctx.mode==="personal"?"personal":"demo");
    let res,obj;try{res=await fetch(url,{method,headers:body?{"Content-Type":"application/json"}:undefined,body:body?JSON.stringify(body):undefined});obj=await res.json()}catch{throw new Error("无法连接本地服务，请稍后再试。")}
    if(!res.ok)throw new Error(obj.error||"未能保存，请检查输入后重试。");return obj;
  }
  function submit(m,ctx,form,action){
    form.noValidate=true;
    form.onsubmit=async e=>{e.preventDefault();m.error("");if(!valid(form,m.error))return;const b=qs(form,'button[type=submit]');if(b.disabled)return;b.disabled=true;
      try{const message=await action(formVals(form));m.finish();try{await ctx.refresh();ctx.toast?.(message||"记录已保存")}catch{notice("记录已保存，但页面未能刷新。请重新打开页面查看。")}}catch(err){m.error(err.message)}finally{b.disabled=false}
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
    const workRow=a=>rows(a,w=>w.name,w=>dateText(w.date)+" · "+fmt(w.sets)+"组 × "+fmt(w.reps)+"次 · "+fmt(w.weight,1)+"公斤",w=>w.done?"已完成":"待完成",w=>'<div class="fx-row-tools">'+iconButton(w.done?"撤销完成":"标记完成","toggle-workout",w.id,w.done?"clock":"check")+iconButton("编辑训练","edit-workout",w.id,"edit")+iconButton("删除训练","delete-workout",w.id,"trash")+'</div>');
    return header("训练管理","训练计划","安排每一组训练，记录完成情况和表现。",button("添加训练","training","primary","plus"))
    +'<div class="fx-stats">'+stat("今日完成",fmt(today.filter(w=>w.done).length)+"／"+fmt(today.length),"项","check")+stat("今日训练量",fmt(today.filter(w=>w.done).reduce((a,w)=>a+Number(w.volume||0),0)),"公斤","training")+stat("已完成时长",(timed.length?fmt(timed.reduce((a,w)=>a+Number(w.minutes),0)):"—"),"分钟","clock")+'</div>'
    +section("今日安排","训练清单",today.length?workRow(today):empty("今日还没有训练安排","添加一个动作，完成后即可打卡。","training"))
    +section("其他日期","训练日历",other.length?workRow(other):empty("暂无其他日期的安排","添加训练时可以调整日期。","clock"))
    +section("训练表现","完成记录",list.some(w=>w.done)?rows(list.filter(w=>w.done),w=>w.name,w=>dateText(w.date)+" · 总训练量 "+fmt(w.volume)+"公斤",w=>w.e1rm?"估计最大重量 "+fmt(w.e1rm,1)+"公斤":"暂无重量估计",()=> "")+'<p class="fx-note fx-after">单次最大重量根据已完成的负重和次数估算，仅显示每组一至十次的记录。</p>':empty("暂无已完成训练","完成负重训练后可查看力量估计。","trend"));
  }
  function insights(ctx){
    const s=ctx.state, list=[...s.metrics].sort((a,b)=>String(a.date).localeCompare(String(b.date))||a.id-b.id);
    const weights=list.filter(w=>w.weight!=null && w.weight>0);const latest=weights.at(-1);const rest=[...list].reverse().find(x=>x.sleep!=null);
    const grouped=[...new Map(weights.map(w=>[w.date,w])).values()];
    let trend=empty("暂无体重趋势","记录晨起体重后，变化会按日期显示在这里。","trend");
    if(grouped.length){
      const times=grouped.map(x=>new Date(x.date+"T00:00:00Z").getTime()), vals=grouped.map(x=>Number(x.weight)),lo=Math.min(...vals)-.25,hi=Math.max(...vals)+.25;
      const points=vals.map((v,i)=>[times.at(-1)===times[0]?300:14+572*(times[i]-times[0])/(times.at(-1)-times[0]),115-96*(v-lo)/(hi-lo)]);
      trend='<div class="fx-chart-label"><strong>'+fmt(latest.weight,1)+'</strong><small>公斤</small><span>最近一次记录</span></div><svg class="fx-chart" viewBox="0 0 600 130" role="img" aria-label="体重趋势，从'+fmt(vals[0],1)+'公斤到'+fmt(vals.at(-1),1)+'公斤"><path d="M12 22h576m-576 40h576m-576 40h576" fill="none" stroke="currentColor" opacity=".2" stroke-dasharray="4 5"/><polyline points="'+points.map(p=>p.join(",")).join(" ")+'" fill="none" stroke="var(--fx-accent)" stroke-width="3" stroke-linejoin="round"/>'+points.map(([x,y])=>'<circle cx="'+x+'" cy="'+y+'" r="2.8" fill="var(--fx-accent)"/>').join("")+'</svg><div class="fx-chart-axis"><span>'+dateText(grouped[0].date)+'</span><span>'+dateText(grouped.at(-1).date)+'</span></div>';
    }
    const details=m=>[m.weight!=null?"体重 "+fmt(m.weight,1)+" 公斤":"",m.sleep!=null?"睡眠 "+fmt(m.sleep,1)+" 小时":"",m.sleepQuality!=null?"睡眠质量 "+fmt(m.sleepQuality)+" 级":"",m.fatigue!=null?"疲劳 "+fmt(m.fatigue)+" 级":"",m.bodyFat!=null?"体脂率 "+fmt(m.bodyFat,1)+"%":"",m.waist!=null?"腰围 "+fmt(m.waist,1)+" 厘米":"",m.soreness!=null?"酸痛 "+fmt(m.soreness)+" 级":"",m.motivation!=null?"训练意愿 "+fmt(m.motivation)+" 级":"",m.pulse!=null?"静息心率 "+fmt(m.pulse)+" 次／分":""].filter(Boolean).join(" · ");
    if(grouped.length){
      const end=Date.parse(latest.date+"T00:00:00Z"), recent=grouped.filter(x=>Date.parse(x.date+"T00:00:00Z")>=end-6*86400000);
      const mean=recent.reduce((sum,item)=>sum+item.weight,0)/recent.length;
      trend+='<p class="fx-note fx-after">截至 '+esc(dateText(latest.date))+'，近七天平均体重 '+fmt(mean,1)+' 公斤，共有 '+fmt(recent.length)+' 天记录。</p>';
    }
    return header("身体分析","身体趋势","把零散的身体记录连成趋势，观察自己的节奏。",button("记录身体状态","metrics","primary","plus"))
    +'<div class="fx-stats">'+stat("最近体重",fmt(latest?.weight,1),"公斤","scale")+stat("最近睡眠",fmt(rest?.sleep,1),"小时","sleep")+stat("身体记录",fmt(list.length),"条","trend")+'</div>'
    +section("体重变化","身体趋势",trend,button("查看周报","weekly","secondary","file"))+section("身体与恢复记录","个人记录",list.length?rows([...list].reverse(),m=>dateText(m.date),details,()=>"",m=>'<div class="fx-row-tools">'+iconButton("编辑身体记录","edit-metric",m.id,"edit")+iconButton("删除身体记录","delete-metric",m.id,"trash")+'</div>'):empty("还没有身体记录","可以先记录一项，例如昨晚的睡眠时长。","scale"));
  }
  function profile(ctx){
    const s=ctx.state,p=s.profile,demo=ctx.mode!=="personal",goals=p.goals||[];
    const pairs=[["年龄",p.age?fmt(p.age)+"岁":"未填写"],["身高",p.height?fmt(p.height,1)+"厘米":"未填写"],["档案体重",p.weight?fmt(p.weight,1)+"公斤":"未填写"],["目标体重",p.targetWeight?fmt(p.targetWeight,1)+"公斤":"未填写"],["每周训练",p.trainingDays!=null?fmt(p.trainingDays)+"天":"未填写"],["训练设备",p.equipment||"未填写"]];
    return header("个人中心","我的档案","管理你的基本资料、每日目标和本地数据。",button("编辑档案","profile","primary","edit"))
    +'<div class="fx-columns">'+section(p.name||"我的档案","运动档案",'<div class="fx-facts">'+pairs.map(([k,v])=>'<div><span>'+esc(k)+'</span><b>'+esc(v)+'</b></div>').join("")+'</div>')
    +section("当前目标","目标优先级",goals.length?'<ol class="fx-goals">'+goals.map((g,i)=>'<li><i>'+String(i+1).padStart(2,"0")+'</i><b>'+esc(g)+'</b>'+(i===0?'<small>首要目标</small>':'')+'</li>').join("")+'</ol>':empty("尚未设置目标","选择目标并调整优先级，决定推荐动作的方向。","trend"),button("管理目标","goal-settings","secondary","edit"))+'</div>'
    +section("数据空间","本地设置",'<div class="fx-setting"><div><b>'+ (demo?"当前为演示档案":"当前为个人档案")+'</b><p>'+(demo?"这里的示例记录用于体验页面，切换后可开始记录自己的数据。":"个人记录仅保存在本机，和演示档案分别存储。")+'</p></div>'+button(demo?"使用个人档案":"查看演示档案","switch-mode","secondary","profile")+'</div><div class="fx-setting"><div><b>导出当前档案</b><p>将档案和记录保存为本地数据文件。</p></div>'+button("导出数据","export","secondary","file")+'</div>')
    +section("分享与下载","记录管理",'<div class="fx-setting"><div><b>饮食和训练记录</b><p>生成分享卡，按日期导出文字，或下载全部饮食和照片。</p></div><div class="fx-setting-actions"><button type="button" class="fx-btn fx-secondary" data-share-period="day">制作分享卡</button><button type="button" class="fx-btn fx-secondary" data-notebook-export="">按日期导出</button><button type="button" class="fx-btn fx-secondary" data-photo-archive>打包全部饮食</button></div></div>')
    +section("新手教程","训练入门",'<div class="fx-setting"><div><b>从第一条记录开始</b><p>了解组数、次数、饮食记录和目标规划。</p></div>'+button("打开教程","tutorial","secondary","file")+'</div>')
    +section("训练后教练","模型服务",'<div class="fx-setting"><div><b>训练表现复盘</b><p>根据实际完成组数与历史同动作生成复盘。需要更详细的解读时，可选用自己的文字模型。</p></div>'+button("查看复盘","review","secondary","training")+'</div><div class="fx-setting"><div><b>'+ (s.ai.configured||s.ai.visionConfigured?'已配置模型':'尚未配置模型')+'</b><p>可分别设置训练复盘用的文字模型和饮食照片识别用的图像模型。</p></div>'+button("模型服务","service-settings","secondary","lock")+'</div>')
    +section("日常问答","本地建议",'<div class="fx-setting"><div><b>'+esc(s.coach.title)+'</b><p>'+esc(s.coach.body)+'</p></div>'+button("查看教练建议","coach","secondary","coach")+'</div>');
  }
  function render(route,container,ctx){
    const name=({diet:"nutrition",analysis:"insights",me:"profile"})[route]||route;
    const fn=({nutrition,training,insights,profile})[name];if(!fn)return false;
    container.innerHTML='<div class="fx-page">'+fn(ctx)+'</div>';
    const page=qs(container,".fx-page");
    const badge=document.createElement("span");badge.className="fx-mode-badge";badge.textContent=ctx.mode==="personal"?"个人档案":"演示数据";qs(page,".fx-kicker").append(badge);
    page.addEventListener("click",async e=>{
      const b=e.target.closest("[data-fx]");if(!b)return;
      const act=b.dataset.fx,id=Number(b.dataset.id);
      if(act==="toggle-workout"){
        const w=ctx.state.workouts.find(x=>x.id===id);if(!w)return;
        b.disabled=true;try{await api(ctx,"workouts/"+id,"PUT",{done:!w.done});await ctx.refresh();ctx.toast?.(w.done?"已标记为待完成":"已记录完成")}catch(err){b.disabled=false;notice(err.message)}return;
      }
      if(act==="switch-mode"){try{await ctx.setMode(ctx.mode==="personal"?"demo":"personal")}catch{notice("无法切换档案，请重试。")}return}
      if(act==="export"){const a=document.createElement("a");a.href="/api/export?mode="+encodeURIComponent(ctx.mode);a.download="运动档案-"+ctx.state.today+".json";document.body.append(a);a.click();a.remove();return}
      open(act,ctx,id);
    });return true;
  }
  function notice(message){
    const m=layer("操作提示","当前状态",'<p class="fx-copy">'+esc(message)+'</p>'+button("知道了","okay","primary"));qs(m.body,"button").onclick=m.finish;
  }
  function removeRecord(ctx,resource,id,label){
    const m=layer("删除"+label,"记录管理",'<p class="fx-copy">删除后无法恢复，这条记录的统计也会随之更新。</p><div class="fx-form-foot">'+button("保留记录","keep")+button("确认删除","remove","danger")+'</div>');
    qs(m.body,'[data-fx=keep]').onclick=m.finish;const b=qs(m.body,'[data-fx=remove]');
    b.onclick=async()=>{b.disabled=true;try{await api(ctx,resource+"/"+id,"DELETE");m.finish();await ctx.refresh();ctx.toast?.("记录已删除")}catch(e){if(m.dialog.isConnected)m.error(e.message);else notice("记录已删除，请刷新页面查看。");b.disabled=false}};
  }
  function mealDialog(ctx,mode="manual",existing=null){
    const {foods}=ctx.state;
    const slots=["早餐","午餐","晚餐","加餐","早午餐"];
    const standard=existing?.dishes||[];
    const legacyName=slots.includes(existing?.name)||existing?.name==="餐食"?"":existing?.name||"";
    const dishes=standard.length?standard.map(d=>({name:d.name,portionGrams:d.portionGrams,items:d.items.map(i=>({...i}))})):
      [{name:legacyName,items:(existing?.items||[]).map(i=>({...i}))}];
    const when=existing?.date||ctx.entryDate||ctx.state.today;
    const kinds=slots.includes(existing?.name)||!existing?slots:[...slots,existing.name];
    const pill=(label)=>'<button type="button" data-tab="text" aria-pressed="false">'+label+'</button>';
    const m=layer(existing?"编辑餐食":"记录一餐","饮食日记",
      '<form class="fx-form dish-form" novalidate><div class="fx-fieldgrid">'+
      field("餐次","name",existing?.name||"午餐",{choices:kinds})+dateField(when)+
      '</div><section class="dish-form-section" aria-label="本餐菜品"><div data-dish-list></div>'+
      '<button class="fx-btn fx-secondary" type="button" data-add-dish>'+ico("plus")+'再加一道菜</button></section>'+
      '<details class="fx-details dish-nutrition"><summary>估算营养（选填）</summary><p class="fx-note">可以只记菜名。有分量时，可为每道菜添加食材来估算营养。</p><label class="fx-field"><span>食材归入</span><select data-dish-picker></select></label>'+
      '<div class="dish-nut-actions"><button type="button" data-tab="manual" aria-pressed="true">按食材添加</button>'+pill("用文字添加")+'</div>'+
      '<div data-method></div><div data-items></div><p class="fx-note" data-summary></p></details>'+
      '<div data-meal-attachment></div>'+saveButton(mode==="photo"?"确认并记录":"保存餐食")+'</form>');
    const form=qs(m.body,"form"),list=qs(form,"[data-dish-list]"),items=qs(form,"[data-items]");
    const picker=qs(form,"[data-dish-picker]"),method=qs(form,"[data-method]"),summary=qs(form,"[data-summary]");
    let active=0,attachment=null;
    function drawOptions(){
      picker.innerHTML=dishes.map((d,i)=>'<option value="'+i+'">'+esc(d.name.trim()||"第 "+(i+1)+" 道菜")+'</option>').join("");
      picker.value=active;
    }
    function drawDishes(focus){
      list.innerHTML=dishes.map((d,i)=>{
        const range=d.estimate&&d.estimate.min!==null&&d.estimate.max!==null
          ? "照片估算 "+fmt(d.estimate.min,1)+" 至 "+fmt(d.estimate.max,1)+" 克"
          : d.estimate?"分量难以判断，可自行填写":"";
        return '<div class="dish-form-entry"><div class="dish-form-row"><label class="fx-field"><span>'+(!i?"菜品名称":"另加菜品")+'</span><input data-dish-name="'+i+'" required maxlength="60" placeholder="例如 红烧牛肉面" value="'+esc(d.name)+'"></label>'+
          '<label class="fx-field dish-portion"><span>分量（克）</span><input type="number" inputmode="decimal" min=".1" max="10000" step=".01" placeholder="选填" data-dish-portion="'+i+'" value="'+esc(d.portionGrams??"")+'"></label>'+
          (dishes.length>1?'<button type="button" class="fx-iconbtn" data-remove-dish="'+i+'" aria-label="删除这道菜">'+ico("close")+'</button>':"")+
          '</div>'+(range?'<small class="fx-note">'+range+'</small>':"")+'</div>';
      }).join("");
      drawOptions();
      if(Number.isInteger(focus))qs(list,'[data-dish-name="'+focus+'"]')?.focus();
    }
    function totals(){
      const kcal=dishes.flatMap(d=>d.items).reduce((sum,i)=>sum+(foods.find(f=>f.id==i.foodId)?.kcal||0)*Number(i.grams||0)/100,0);
      const missing=dishes.some(d=>!d.items.length);
      summary.textContent=dishes.some(d=>d.items.length)?(missing?"已估算部分约 ":"全餐约 ")+fmt(kcal)+" 千卡":"未提供食材重量，暂不估算能量。";
    }
    function drawItems(){
      items.innerHTML=dishes[active].items.map((x,i)=>{
        const name=foods.find(f=>f.id==x.foodId)?.name||"食材";
        return '<div class="fx-draft-row"><b>'+esc(name)+'</b><label><input data-grams="'+i+'" type="number" step=".01" min=".1" max="10000" required aria-label="'+esc(name)+'重量（克）" value="'+esc(x.grams)+'"><span>克</span></label>'+iconButton("移除食材","remove-food",i,"close")+'</div>';
      }).join("");
      totals();
    }
    function addItem(foodId,grams,dish=dishes[active]){
      const found=dish.items.find(x=>x.foodId==foodId);
      if(found)found.grams=Math.round(100*(Number(found.grams||0)+Number(grams)))/100;
      else dish.items.push({foodId:Number(foodId),grams:Number(grams)});
    }
    list.oninput=e=>{
      if(e.target.hasAttribute("data-dish-name")){
        dishes[Number(e.target.dataset.dishName)].name=e.target.value;
        drawOptions();
      }
      if(e.target.hasAttribute("data-dish-portion")){
        const dish=dishes[Number(e.target.dataset.dishPortion)];
        dish.portionGrams=e.target.value===""?null:Number(e.target.value);
      }
    };
    list.onclick=e=>{
      const remove=e.target.closest("[data-remove-dish]");
      if(!remove)return;
      const i=Number(remove.dataset.removeDish);
      dishes.splice(i,1);
      active=Math.max(0,Math.min(active-(i<active?1:0),dishes.length-1));
      drawDishes(active);drawItems();
    };
    qs(form,"[data-add-dish]").onclick=()=>{
      if(dishes.length>=30){m.error("每餐最多添加三十道菜。");return}
      dishes.push({name:"",items:[]});active=dishes.length-1;drawDishes(active);drawItems();
    };
    picker.onchange=()=>{active=Number(picker.value);drawItems()};
    items.onclick=e=>{
      const remove=e.target.closest("[data-fx=remove-food]");
      if(remove){dishes[active].items.splice(Number(remove.dataset.id),1);drawItems()}
    };
    items.oninput=e=>{
      if(e.target.hasAttribute("data-grams")){
        dishes[active].items[Number(e.target.dataset.grams)].grams=e.target.value;
        totals();
      }
    };
    function selectTab(tab){
      m.error("");
      form.querySelectorAll("[data-tab]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.tab===tab)));
      if(tab==="text"){
        method.innerHTML='<div class="fx-pick"><label class="fx-field"><span>输入食材和分量</span><textarea data-desc rows="2" placeholder="例如 米饭150克，鸡肉100克"></textarea></label>'+button("解析并添加","parse","secondary","plus")+'<p data-feedback class="fx-note" aria-live="polite"></p></div>';
        const parse=qs(method,"button");
        parse.onclick=async()=>{
          const text=qs(method,"textarea").value.trim(), dish=dishes[active];
          if(!text){m.error("请先输入食材和重量。");return}
          parse.disabled=true;m.error("");
          try{
            const parsed=await api(ctx,"parse","POST",{text});
            if(!parse.isConnected||!dishes.includes(dish))return;
            for(const i of parsed.items)addItem(i.foodId,i.grams,dish);
            const onlyFood=parsed.items.length===1 && text.includes(parsed.items[0].name);
            if(!dish.name.trim()&&onlyFood){
              dish.name=parsed.items[0].name;drawDishes();
            }
            qs(method,"[data-feedback]").textContent=parsed.message;
            drawItems();
          }catch(e){m.error(e.message)}finally{parse.disabled=false}
        };
        return;
      }
      method.innerHTML='<div class="fx-pick"><label class="fx-field"><span>搜索食材</span><input type="search" placeholder="例如 鸡肉、米饭" data-search></label><div class="fx-fieldgrid"><label class="fx-field"><span>食材</span><select data-food></select></label><label class="fx-field"><span>食材重量（克）</span><input type="number" data-amount min=".1" max="10000" step=".01" value="100"></label></div>'+button("添加到所选菜品","add-food","secondary","plus")+'</div>';
      const pick=qs(method,"[data-food]"),search=qs(method,"[data-search]"),amount=qs(method,"[data-amount]");
      const renderFoods=()=>{
        pick.innerHTML=foods.filter(f=>f.name.includes(search.value.trim())).map(f=>'<option value="'+f.id+'">'+esc(f.name)+'</option>').join("")||'<option value="">没有匹配的食材</option>';
      };
      search.oninput=renderFoods;renderFoods();
      qs(method,"button").onclick=()=>{
        if(!pick.value||!amount.validity.valid||!Number(amount.value)){m.error("请选择食材并填写重量。");return}
        m.error("");addItem(pick.value,amount.value);drawItems();
      };
    }
    form.querySelectorAll("[data-tab]").forEach(b=>b.onclick=()=>selectTab(b.dataset.tab));
    drawDishes();drawItems();
    if(dishes.some(d=>d.items.length))qs(form,".dish-nutrition").open=true;
    selectTab(mode==="text"?"text":"manual");
    const photoHost=qs(form,"[data-meal-attachment]");
    if(window.ByTimeMealPhotos){
      const acceptSuggestions=recognized=>{
        const suggestions=recognized.map(row=>({
          name:row.name,portionGrams:row.grams,items:[],estimate:{min:row.minGrams,max:row.maxGrams}
        }));
        const keep=dishes.filter(d=>d.name.trim()||d.items.length||d.portionGrams!=null);
        if(keep.length+suggestions.length>30)throw Error("这餐已接近三十道菜，请删减后再识别。");
        dishes.splice(0,dishes.length,...keep,...suggestions);
        active=keep.length;drawDishes(active);drawItems();
        qs(form,'button[type=submit]').lastChild.textContent="确认并记录";
      };
      attachment=window.ByTimeMealPhotos.attach(photoHost,ctx,m,mode==="photo",acceptSuggestions);
      if(mode==="photo")photoHost.parentElement.prepend(photoHost);
    }
    submit(m,ctx,form,async v=>{
      if(!dishes.every(d=>d.name.trim()))throw Error("请补齐菜品名称再保存。");
      if(dishes.some(d=>d.items.some(i=>!Number.isFinite(Number(i.grams))||Number(i.grams)<.1||Number(i.grams)>10000)))throw Error("请核对各道菜的食材重量。");
      if(attachment)await attachment.ready();
      const body={
        name:v.name,date:v.date,
        dishes:dishes.map(d=>({
          name:d.name.trim(),portionGrams:d.portionGrams??null,
          items:d.items.map(i=>({foodId:i.foodId,grams:Number(i.grams)}))
        }))
      };
      await api(ctx,existing?"meals/"+existing.id:"meals",existing?"PUT":"POST",body);
      if(attachment){
        try{await attachment.save(v.date)}catch(e){
          return "餐食已保存，照片保存失败。可从饮食日历重新添加照片。";
        }
      }
    });
  }
  function workoutDialog(ctx,w=null){
    const s=ctx.state, ex=s.exercises.map(x=>[x.id,x.name]);
    const extra='<details class="fx-details"><summary>训练感受与其他指标</summary><div class="fx-fieldgrid">'+reqNum("主观强度（一级至十级）","effort",w?.effort??"",1,10,.1,false)+reqNum("剩余次数","reserve",w?.reserve??"",0,10,1,false)+reqNum("组间休息（秒）","rest",w?.rest??"",0,3600,1,false)+reqNum("训练时长（分钟）","minutes",w?.minutes??"",0,1440,1,false)+reqNum("疲劳程度（一级至十级）","fatigue",w?.fatigue??"",1,10,1,false)+field("疼痛或不适","pain",w?.pain||"",{placeholder:"选填"})+'</div></details>';
    const m=layer(w?"编辑训练":"添加训练","训练计划",'<form class="fx-form" novalidate><div class="fx-fieldgrid">'+field("训练动作","exerciseId",w?.exerciseId||ex[0]?.[0],{choices:ex,required:true})+dateField(w?.date||s.today)+reqNum("组数","sets",w?.sets??3,1,100)+reqNum("每组次数","reps",w?.reps??8,1,500)+reqNum("负重（公斤）","weight",w?.weight??0,0,1200,.1)+field("完成状态","done",w?.done?"1":"0",{choices:[["0","待完成"],["1","已完成"]]})+'</div>'+extra+saveButton("保存训练")+'</form>');
    submit(m,ctx,qs(m.body,"form"),async v=>{const body={exerciseId:Number(v.exerciseId),date:v.date,sets:Number(v.sets),reps:Number(v.reps),weight:Number(v.weight),done:v.done==="1",pain:v.pain.trim()};for(const k of ["effort","reserve","rest","minutes","fatigue"]){if(v[k]!=="")body[k]=Number(v[k]);else if(w&&w[k]!=null)body[k]=null}await api(ctx,w?"workouts/"+w.id:"workouts",w?"PUT":"POST",body)});
  }
  function metricDialog(ctx,entry=null){
    const data=[["体重（公斤）","weight",20,450,.1],["睡眠（小时）","sleep",0,24,.1],["睡眠质量（一级至十级）","sleepQuality",1,10,1],["疲劳程度（一级至十级）","fatigue",1,10,1],["体脂率（百分比）","bodyFat",1,75,.1],["腰围（厘米）","waist",30,300,.1],["肌肉酸痛（一级至十级）","soreness",1,10,1],["训练意愿（一级至十级）","motivation",1,10,1],["静息心率（每分钟次数）","pulse",20,240,1]];
    const m=layer(entry?"编辑身体记录":"记录身体状态","身体与恢复",'<form class="fx-form" novalidate><p class="fx-note">可只填写一项。主观感受数值越高，代表感受越强。</p><div class="fx-fieldgrid">'+dateField(entry?.date||ctx.state.today)+data.map(([l,k,min,max,step])=>reqNum(l,k,entry?.[k]??"",min,max,step,false)).join("")+'</div>'+saveButton("保存记录")+'</form>');
    submit(m,ctx,qs(m.body,"form"),async v=>{const body={date:v.date};let count=0;for(const [,k] of data)if(v[k]!==""){body[k]=Number(v[k]);count++}else if(entry&&entry[k]!=null){body[k]=null}if(!count)throw new Error("请至少填写一项身体或恢复数据。");await api(ctx,entry?"metrics/"+entry.id:"metrics",entry?"PUT":"POST",body)});
  }
  function profileDialog(ctx){
    const p=ctx.state.profile;
    const m=layer("编辑个人档案","个人设置",'<form class="fx-form" novalidate><h3>基本资料</h3><div class="fx-fieldgrid">'+field("称呼","name",p.name,{required:true})+field("性别","sex",p.sex||"未填写",{choices:["未填写","男","女"]})+reqNum("年龄（岁）","age",p.age??"",18,110,1,false)+reqNum("身高（厘米）","height",p.height??"",70,260,.1,false)+reqNum("当前体重（公斤）","weight",p.weight??"",20,450,.1,false)+reqNum("目标体重（公斤）","targetWeight",p.targetWeight??"",20,450,.1,false)+'</div><h3>训练与目标</h3><div class="fx-fieldgrid">'+reqNum("每周训练天数","trainingDays",p.trainingDays??"",0,7,1,false)+field("目标日期","deadline",p.deadline||"",{placeholder:"例如 2027-03-01"})+field("训练经验","experience",p.experience||"")+field("可用设备","equipment",p.equipment||"")+field("饮食偏好或限制","diet",p.diet||"")+field("运动表现目标","performanceGoal",p.performanceGoal||"")+'</div><details class="fx-details"><summary>每日营养目标</summary><div class="fx-fieldgrid">'+reqNum("能量（千卡）","energyTarget",p.energyTarget,1200,8000,1)+reqNum("蛋白质（克）","proteinTarget",p.proteinTarget,10,400,.1)+reqNum("碳水化合物（克）","carbsTarget",p.carbsTarget,10,1000,.1)+reqNum("脂肪（克）","fatTarget",p.fatTarget,10,350,.1)+'</div></details>'+saveButton("保存档案")+'</form>');
    submit(m,ctx,qs(m.body,"form"),async v=>{const numeric=["age","height","weight","targetWeight","trainingDays","energyTarget","proteinTarget","carbsTarget","fatTarget"];const b={...v};for(const k of numeric){if(v[k]!=="")b[k]=Number(v[k]);else b[k]=null}await api(ctx,"profile","PUT",b)});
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
      const facts=[["饮食记录",fmt(w.foodDays)+" 天"],["有记录日的平均能量",w.averageKcal==null?"暂无记录":fmt(w.averageKcal)+" 千卡"],["训练完成",fmt(w.done)+" ／ "+fmt(w.planned)+" 项"],["累计训练量",fmt(w.volume,1)+" 公斤"],["身体记录",fmt(w.metricDays)+" 天"]];
      m.body.innerHTML='<p class="fx-copy">'+esc(dateText(w.start))+' 至 '+esc(dateText(w.end))+'</p><div class="fx-facts">'+facts.map(([k,v])=>'<div><span>'+esc(k)+'</span><b>'+esc(v)+'</b></div>').join("")+'</div><p class="fx-note">'+esc(w.message)+'</p>';
    }catch(e){m.body.textContent="无法读取本周报告。";m.error(e.message)}
  }
  function open(action,ctx,id){
    if(!ctx?.state)return false;const s=ctx.state;
    if(['library','plan-library','goal-settings','review','service-settings','training','workout'].includes(action)&&window.ByTimeTraining){
      return window.ByTimeTraining.open(action==='workout'||action==='training'?(ctx.viewMode==='goal'?'plan-library':'library'):action,ctx,id);
    }
    switch(action){
      case "meal":case "nutrition":mealDialog(ctx);break;case "photo":mealDialog(ctx,"photo");break;
      case "edit-meal":{const meal=s.meals.find(m=>m.id===id);if(meal)mealDialog(ctx,"manual",meal);break}
      case "training":case "workout":workoutDialog(ctx);break;case "edit-workout":workoutDialog(ctx,s.workouts.find(w=>w.id===id));break;
      case "metrics":case "metric":metricDialog(ctx);break;case "edit-metric":metricDialog(ctx,s.metrics.find(m=>m.id===id));break;
      case "weekly":weeklyDialog(ctx);break;case "profile":profileDialog(ctx);break;case "coach":coachDialog(ctx);break;case "motion":case "video":window.ByTimeSquat?.open(ctx);break;
      case "tutorial":window.ByTimeTutorial?.open(ctx);break;
      case "delete-meal":removeRecord(ctx,"meals",id,"餐食");break;case "delete-workout":removeRecord(ctx,"workouts",id,"训练");break;case "delete-metric":removeRecord(ctx,"metrics",id,"身体记录");break;
      default:return false;
    }return true;
  }
  window.ByTimeFeatures=Object.freeze({render,open,layer,close:()=>currentDialog?.finish()});
})();
