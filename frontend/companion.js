/* The desktop bridge only receives a local drawing of the mascot. No photos, records or metadata. */
(() => {
  'use strict';
  const art=window.ByTimeCompanionArt.draw;
  const icon=window.btIcon;
  const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const dateText=s=>s?Number(s.slice(5,7))+'月'+Number(s.slice(8))+'日':'';
  const fullDate=s=>s.slice(0,4)+'年'+dateText(s);
  const moods={rest:'休息中',steady:'慢慢来',bright:'活力满满',idle:'陪你待机'};
  const reduce=matchMedia('(prefers-reduced-motion: reduce)');
  const native=()=>window.pywebview?.api;
  const styles=new Map();
  const styleKey=mode=>'bytime-athlete-'+mode;
  function outfit(mode,appearance){
    if(!styles.has(mode)){
      let choice;
      try{choice=localStorage.getItem(styleKey(mode))}catch{}
      styles.set(mode,choice==='ponytail'?'ponytail':'short');
    }
    return {...appearance,style:styles.get(mode)};
  }
  let next=null, rendered='', painting=false, visible=null, ticker=null, checking=false;
  const petButton=()=>'<button type="button" class="step-toggle" data-step-toggle hidden></button>';
  function status(value){
    visible=typeof value==='boolean'?value:null;
    if(visible&&ticker===null)ticker=setInterval(checkLocalAppearance,60000);
    if(!visible&&ticker!==null){clearInterval(ticker);ticker=null}
    document.querySelectorAll('[data-step-toggle]').forEach(b=>{
      b.hidden=visible===null;
      b.textContent=visible?'收起桌宠':'显示桌宠';
      b.setAttribute('aria-pressed',String(Boolean(visible)));
    });
    document.querySelectorAll('[data-step-help]').forEach(p=>p.hidden=visible===null);
  }

  // The web and desktop windows can share a local database. Only a visible
  // Windows companion checks for another window's updates and date rollover.
  async function checkLocalAppearance(){
    if(!visible||!native()?.pet_sync||checking||!next)return;
    const source=next;
    checking=true;
    try{
      const response=await fetch('/api/companion?mode='+(source.demo?'demo':'personal'),{
        cache:'no-store',mode:'same-origin',redirect:'error',signal:AbortSignal.timeout(8000)
      });
      if(!response.ok)return;
      const {appearance}=await response.json();
      if(source!==next||!visible||!appearance)return;
      next={appearance:outfit(source.demo?'demo':'personal',appearance),demo:source.demo};
      sync();
    }catch{/* A temporary local service restart must not erase the last pose. */}
    finally{checking=false}
  }

  async function frames(look,demo){
    // Paint only programmatically generated SVG frames in a separate, empty canvas.
    const size=224, canvas=document.createElement('canvas');
    canvas.width=canvas.height=5*size;
    const context=canvas.getContext('2d');
    const snapshots=Array.from({length:25},(_,i)=>{
      const svg=art(look,{phase:i<16?i/16:0,tap:i<16?0:(i-15)/10,demo,sprite:true});
      return '<g transform="translate('+(i%5)*240+' '+Math.floor(i/5)*240+')">'+svg+'</g>';
    });
    const image=new Image();
    const source='<svg xmlns="http://www.w3.org/2000/svg" width="'+canvas.width+'" height="'+canvas.height+
      '" viewBox="0 0 1200 1200">'+snapshots.join('')+'</svg>';
    const url=URL.createObjectURL(new Blob([source],{type:'image/svg+xml'}));
    try{
      image.src=url;
      await image.decode();
      context.drawImage(image,0,0);
      return canvas.toDataURL('image/png').split(',')[1];
    }finally{URL.revokeObjectURL(url)}
  }
  const frameKey=()=>JSON.stringify([next.appearance,next.demo,reduce.matches]);
  async function sync(){
    if(!native()?.pet_sync||!next||painting)return;
    const key=frameKey();
    if(rendered===key)return;
    painting=true;
    try{
      const data=await frames(next.appearance,next.demo);
      if(frameKey()!==key)return;
      const result=await native().pet_sync(data,reduce.matches);
      if(result?.ready){rendered=key;status(result.visible)}
      else {rendered='';status(null)}
    }catch{rendered='';status(null)}
    finally{
      // Only one native paint may be in flight. Even a rapid round trip
      // between profiles must finish with the currently selected profile.
      painting=false;
      if(frameKey()!==key)sync();
    }
  }
  function bind(state){
    const current=state.companion?.current;
    if(!current)return;
    next={appearance:outfit(state.mode,current.appearance),demo:state.mode==='demo'};
    status(visible);
    sync();
  }
  window.addEventListener('pywebviewready',sync);
  reduce.addEventListener('change',sync);
  window.addEventListener('focus',async()=>{
    if(native()?.pet_status)try{status(await native().pet_status())}catch{}
  });
  window.addEventListener('bytime-pet',event=>status(event.detail));
  document.addEventListener('click',async event=>{
    const btn=event.target.closest('[data-step-toggle]');
    if(!btn||!native()?.pet_toggle)return;
    btn.disabled=true;
    try{status(await native().pet_toggle(!visible))}
    catch{btn.textContent='请从托盘切换'}
    finally{btn.disabled=false}
  });

  function card(state){
    if(!state.companion)return '';
    const {current:s,stages}=state.companion, step=stages[s.appearance.stage+1];
    const done=state.workouts.filter(w=>w.date===state.today&&!w.failed&&(w.phase??'work')==='work')
      .reduce((total,w)=>total+w.completedSets,0);
    const line=s.appearance.mood==='rest'?'陪你歇一会儿':done?'今天完成 '+done+' 组':s.days?'一起动一动吧':'从第一次训练开始';
    return `<section class="dash-card step-card" aria-label="训练伙伴">
        <div class="step-title"><h2>训练伙伴</h2><span>${s.stage}</span></div>
        <button type="button" class="step-face" data-action="companion" aria-label="查看小步的成长记录">
          ${art(outfit(state.mode,s.appearance))}
        </button>
        <div class="step-caption"><strong>小步</strong><span>${line}</span></div>
        <div class="step-progress">
          <div><span>已练 ${s.days} 天</span><span>${step?'下一阶 '+step.days+' 天':'已达星耀'}</span></div>
          <div class="bar"><span style="width:${step?s.days/step.days*100:100}%"></span></div>
        </div>
        <div class="step-actions"><button type="button" data-action="companion">成长记录${icon('chevron',13)}</button>${petButton()}</div>
      </section>`;
  }

  const metric=(title,value,hint)=>`<div><span>${title}</span><strong>${esc(value)}</strong><small>${esc(hint)}</small></div>`;
  function details(s){
    const lift=s.strength, weight=s.weight!=null?s.weight+' 公斤':'体重待记';
    const comparison=lift&&lift.date!==lift.baselineDate?
      ' · 较首次 '+(lift.gain>0?'+':'')+lift.gain+'%':'';
    const relative=lift?.relative!=null?' · 约 '+lift.relative+' 倍体重':'';
    return metric('力量 · 单次估计',lift?lift.estimate+' 公斤':'待记录',lift?
      lift.exercise+' · '+dateText(lift.date)+comparison+relative:'需完成负重力量组')+
      metric('疲劳 · '+moods[s.appearance.mood],s.fatigue==null?'待记录':s.fatigue+' / 10',
        s.fatigueDate?dateText(s.fatigueDate)+' '+s.fatigueSource:'取当日或前一天')+
      metric('体脂率',s.bodyFat==null?'待记录':s.bodyFat+'%',s.bodyFatDate?dateText(s.bodyFatDate)+' 记录':'只用手填数据')+
      metric('身高与体重',(s.height?s.height+' 厘米':'身高待填')+' · '+weight,s.weightDate?dateText(s.weightDate)+' 称重':'当前档案');
  }
  function open(ctx){
    const {history,stages,current}=ctx.state.companion;
    const sheet=window.ByTimeFeatures.layer('小步的成长记录',ctx.mode==='demo'?'训练伙伴 · 演示数据':'训练伙伴 · 个人空间',
      `<div class="step-history" role="group" aria-label="记录回看">${history.map((s,i)=>
         '<button type="button" data-step-day="'+i+'" aria-label="'+fullDate(s.date)+'">'+(s.date===current.date?'今天':dateText(s.date))+'</button>').join('')}</div>
       <div class="step-summary" data-step-summary></div>
       <div class="step-sub"><strong>成长阶段</strong><span>点按预览 · 按训练天数解锁</span></div>
       <div class="step-stages">${stages.map((t,i)=>`<button type="button" data-step-stage="${i}" aria-label="预览${t.name}阶段">
          <span></span><b>${t.name}</b><small>${t.days===0?'初始':t.days+' 天'}</small></button>`).join('')}</div>
       <div class="step-footer"><button class="fx-btn fx-primary" type="button" data-step-record>记录身体状态</button>
       <button type="button" data-step-profile>编辑身高体重</button>${petButton()}</div>
       <p class="fx-note" data-step-help hidden>拖动换位置，单击打招呼，双击打开步时。右键可查看成长、下一餐、下一练或收起桌宠。</p>
       <details class="fx-details step-info"><summary>形象如何变化</summary>
       <p>每天完成至少一组正式训练即可累计一天，休息不扣进度。预览沿用所选日期的体型，再点一次即可返回。回看显示今天和各周最后一次记录，最多八周。</p>
       <p>力量取近六周最常练的负重动作，显示最近训练日的最高单次估计。只看一至十次的正式组，排除失败和单侧标记。估计值不等于实测极限。</p>
       <p>肩臂、腿部轮廓和哑铃大小随力量表现变化。体重比使用训练日或更早的称重，只有今天的训练可用档案体重补充。同动作较首日提高百分之五、十五时哑铃会加片。插画不代表实测肌肉量。</p>
       <p>身高沿用当前档案，体重和体脂取截至所选日的最近记录。今天无称重记录时可用档案体重。疲劳取当天或前一天最新自评，同日优先身体状态。七级起切换到休息姿态。缺项使用默认造型，不从照片推断。形象仅用于陪伴，不能评判健康状况。</p></details>`);
    sheet.dialog.classList.add('step-dialog');
    const root=sheet.body;
    function select(i,preview=null){
      const s=history[i], target=root.querySelector('[data-step-summary]');
      const look=outfit(ctx.mode,{...s.appearance,stage:preview??s.appearance.stage});
      root.querySelectorAll('[data-step-day]').forEach(b=>b.setAttribute('aria-pressed',String(Number(b.dataset.stepDay)===i)));
      root.querySelectorAll('[data-step-stage]').forEach((el,j)=>{
        el.classList.toggle('selected',j===s.appearance.stage);
        el.setAttribute('aria-pressed',String(j===look.stage));
        el.querySelector('span').innerHTML=art({...look,stage:j},{phase:j/12});
        el.onclick=()=>select(i,j===s.appearance.stage||preview===j?null:j);
      });
      target.innerHTML=`<div class="step-portrait">
        <button type="button" data-step-play aria-label="和小步打招呼">${art(look)}</button>
        <strong aria-live="polite">${preview==null?s.stage+' · 已练 '+s.days+' 天':'预览 · '+stages[preview].name}</strong>
        <small>${preview==null?fullDate(s.date):'实际阶段 · '+s.stage}</small>
        <div class="step-styles" role="group" aria-label="选择运动员造型">
          <button type="button" data-step-style="short" aria-pressed="${look.style==='short'}">短发</button>
          <button type="button" data-step-style="ponytail" aria-pressed="${look.style==='ponytail'}">高马尾</button>
        </div></div>
        <div class="step-metrics">${details(s)}</div>`;
      target.querySelectorAll('[data-step-style]').forEach(b=>b.onclick=()=>{
        const style=b.dataset.stepStyle;
        if(style===look.style)return;
        styles.set(ctx.mode,style);
        try{localStorage.setItem(styleKey(ctx.mode),style)}catch{ctx.toast?.('本次切换已生效，未能保存造型偏好。')}
        const face=document.querySelector('.step-face');
        if(face)face.innerHTML=art(outfit(ctx.mode,current.appearance));
        // Previewing a different week or stage never dresses the desktop in it.
        bind(ctx.state);
        select(i,preview);
        target.querySelector('[data-step-style="'+style+'"]').focus({preventScroll:true});
      });
      const play=target.querySelector('[data-step-play]');
      play.onclick=()=>{
        if(play.dataset.active)return;
        play.dataset.active='1';
        const start=performance.now();
        let shown=-1;
        function curl(now){
          if(!play.isConnected)return;
          const frame=Math.floor((now-start)/64);
          if(frame>=10){
            play.innerHTML=art(look);
            delete play.dataset.active;
            return;
          }
          const step=reduce.matches?5:frame;
          if(step!==shown){play.innerHTML=art(look,{tap:step/10});shown=step}
          requestAnimationFrame(curl);
        }
        requestAnimationFrame(curl);
      };
    }
    root.querySelectorAll('[data-step-day]').forEach(b=>b.onclick=()=>select(Number(b.dataset.stepDay)));
    root.querySelector('[data-step-record]').onclick=()=>window.ByTimeFeatures.open('metrics',ctx);
    root.querySelector('[data-step-profile]').onclick=()=>window.ByTimeFeatures.open('profile',ctx);
    select(history.length-1);
    status(visible);
  }
  window.ByTimeCompanion=Object.freeze({card,bind,open});
})();
