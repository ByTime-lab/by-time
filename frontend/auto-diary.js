(() => {
  'use strict';
  const $=s=>document.querySelector(s);
  const labels={meals:'餐食与计划',training:'训练与计划',recovery:'睡眠与身体',performance:'体能成绩',schedule:'日程时段',goals:'目标与偏好',reviews:'已保存分析（只下载）'};
  const esc=x=>String(x??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
  const dateAgo=n=>{const d=new Date();d.setDate(d.getDate()-n);return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')};
  const time=iso=>iso?new Date(iso).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}):'等待首次同步';
  const bridge=()=>window.pywebview?.api?.auto_diary;
  let current,mode=null,dialog=null,state=null,pending=false,seen=null,updates=false,refreshing=false,request=0;
  let busy=false,choices={},names,signature='',notified='';
  const personal=()=>current?.mode==='personal';
  function updateButton(s){
    const holder=$('[data-auto-row]'),badge=$('.local-status'),status=document.querySelector('[data-diary-status]');
    if(holder)holder.hidden=!bridge()||!personal();
    const alert=s&&(s.count||['invalid','holds','legacy','checkMeals'].some(k=>s[k]?.length||s[k]>0)||s.status&&(s.enabled||s.code!=='cancel'));
    const active=!!(s&&(s.enabled||alert||s.code==='grant')&&personal());
    if(holder&&s){
      holder.querySelector('[data-auto-note]').textContent=s.count?'有 '+s.count+' 处改动需要你选择。':
        s.status|| (s.code==='queued'?'本机有改动，等待同步。':s.enabled?'上次核对 · '+time(s.checked):'登录一次，启动和保存时自动更新。');
      holder.querySelector('button').textContent=s.count?'处理冲突':'自动同步';
    }
    if(!badge)return;
    badge.hidden=active;
    if(!active){status?.remove();return}
    const b=status||document.createElement('button');
    if(!status){b.type='button';b.dataset.action='auto-diary';b.dataset.diaryStatus='';badge.after(b)}
    b.dataset.alert=String(!!alert);
    b.dataset.phase=s.code;
    b.textContent=s.count?s.count+' 项冲突':s.code==='grant'?'等待授权':s.code==='syncing'?'同步中':
      s.code==='offline'?'离线待同步':s.code==='login'?'重新登录':alert?'同步待核对':s.code==='queued'?'待同步':s.checked?'已同步':'准备同步';
    b.title=s.status||('上次核对 · '+time(s.checked));
    if(s.count&&notified!==String(s.count)&&!document.querySelector('dialog[open]')){
      current.toast('日记有 '+s.count+' 项冲突，其他记录照常同步。');
      notified=String(s.count);
    }
    if(!s.count)notified='';
  }
  async function ask(action,data={}){
    const r=await bridge()?.(action,data);
    if(!r)throw Error('桌面同步暂不可用。');
    if(r.error)throw Error(r.error);
    return r;
  }
  function noteError(e){if(dialog?.dialog.open)dialog.error(e.message);else current?.toast(e.message)}
  async function syncMode(){
    if(!current||!bridge()||pending||mode===current.mode)return;
    pending=true;
    const next=current.mode;
    try{
      const snapshot=await ask('mode',{mode:next});
      mode=next;editing=null;
      if(current.mode===next){
        state=next==='personal'?snapshot:null;
        seen=snapshot.generation;
        updateButton(state);setEditor();
      }
    }catch{mode=null}
    finally{
      pending=false;
      if(current.mode!==next)void syncMode();
    }
  }
  async function poll(){
    if(!bridge()||!current)return;
    if(current.mode!==mode)return syncMode();
    if(!personal()||busy||pending||document.hidden)return;
    setEditor();
    const detail=!!dialog?.dialog.open;
    if(!detail&&!state?.enabled&&!state?.status&&state?.code!=='grant')return;
    pending=true;
    const turn=request;
    try{
      const s=await ask('status',{detail});
      if(turn!==request||!personal())return;
      if(seen!=null&&s.generation!==seen&&s.enabled)updates=true;
      seen=s.generation;state=s;
      updateButton(s);
      if(detail&&dialog.dialog.open)render(s);
      if(updates&&!refreshing&&!$('dialog[open]')&&!document.activeElement?.closest('input,textarea,select,[contenteditable="true"]')){
        refreshing=true;
        try{await current.refresh();updates=false}finally{refreshing=false}
      }
    }catch(e){if(detail)dialog.error(e.message)}
    finally{
      pending=false;
      if(current.mode!==mode)void syncMode();
    }
  }
  function bind(ctx){
    if(current&&ctx.mode!==current.mode){
      request++;state=seen=null;updates=false;names=null;dialog?.finish();
    }
    current=ctx;updateButton(state);
    void syncMode();
  }
  let editing=null;
  function hasEditor(){
    return !!$('dialog[open]:not(.ad-dialog) :is(form,input,textarea,select,[contenteditable="true"])');
  }
  function setEditor(){
    if(!personal()||!bridge()||!state?.enabled){editing=null;return}
    const open=hasEditor();
    if(open===editing)return;
    editing=open;
    void ask('editing',{open}).catch(()=>{editing=null});
  }
  new MutationObserver(setEditor).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['open']});
  const btn=(key,title,primary=false)=>'<button type="button" class="fx-btn '+(primary?'fx-primary':'fx-secondary')+'" data-ad="'+key+'">'+title+'</button>';
  function contents(){
    return '<div class="ad-box"><div class="ad-state" role="status"></div><div class="ad-body"></div><div class="ad-errors"></div></div>';
  }
  function configure(s){
    return '<form id="ad-form"><label class="ad-field">私有日记地址<input name="origin" required autocomplete="off" spellcheck="false" type="url" placeholder="粘贴私有日记首页地址" value="'+esc(s.origin)+'" '+(s.account?'readonly':'')+'></label>'+
      '<fieldset class="ad-scopes"><legend>自动更新的内容</legend>'+
      Object.entries(labels).map(([k,v])=>'<label><input name="scope" type="checkbox" value="'+k+'" '+(['meals','training'].includes(k)?'checked':'')+'>'+v+'</label>').join('')+'</fieldset>'+
      '<label class="ad-date">同步起始日<input type="date" required name="first" value="'+dateAgo(6)+'" min="1900-01-01" max="'+dateAgo(0)+'"></label>'+
      '<p>启动、记录和托盘运行时自动同步。分析仅下载讲解、食材和时间点，不重复记账。单边删除会同步，双方改动冲突时由你选择。</p>'+
      '<details><summary>隐私与登录</summary><p>交换范围限于所选日记。原始图片、视频、私人备注、密钥和数据库留在本机。照片估算和深蹲节奏仍需手动确认。登录状态保存在这台电脑，可随时停用。</p></details>'+
      '<div class="ad-actions"><button type="submit" class="fx-btn fx-primary">登录并核对授权</button></div></form>';
  }
  function compare(p,side){
    const v=p[side];
    if(v==null)return '已删除 · 选择后将从两端移除';
    const rows=p.action==='overlap'?v:[v];
    return rows.map(x=>window.ByTimeDiaryDescription(p,x,names||{})).join('，');
  }
  function conflict(p,i){
    const overlap=p.action==='overlap';
    const options=overlap?['local','cloud','both']:['local','cloud'];
    return '<fieldset class="ad-conflict"><legend>'+esc(p.date)+' · '+(overlap?(p.kind==='meal'?'餐食可能重复':'训练可能重复'):esc(p.label||'记录冲突'))+'</legend>'+
      options.map(k=>'<label><input type="radio" data-key="'+esc(p.token)+'" name="decision-'+i+'" value="'+k+'" '+(choices[p.token]===k?'checked':'')+'><span><b>'+
        ({local:'本机',cloud:'私有日记',both:'两份都保留'})[k]+'</b>'+esc(k==='both'?(p.kind==='meal'?'两边的餐食都计入摄入量':'两边的组数都计入训练量'):compare(p,k))+'</span></label>').join('')+'</fieldset>';
  }
  function render(s){
    const body=dialog.body.querySelector('.ad-body');
    const prompt=dialog.body.querySelector('.ad-state');
    const error=dialog.body.querySelector('.ad-errors');
    const login=['login','account','scope','cancel'].includes(s.code);
    const title=s.code==='grant'?'请在登录窗口确认':s.count?'有 '+s.count+' 项冲突':s.status|| (s.code==='syncing'?'正在核对日记':s.code==='queued'?'本机有改动，等待同步':s.enabled?'已开启自动同步':'仅连接自己的电脑');
    prompt.textContent=title;
    prompt.dataset.warn=String(!!(s.status||s.count));
    const issues=[['invalid','请检查这些日期的记录'],['legacy','旧版整日餐食合计已跳过'],['holds','手动批次等待回执'],['checkMeals','可能与未授权餐食重复，请在「同步日记」中核对照片估算餐食']].flatMap(([k,t])=>s[k]?.length?[t+'　'+s[k].join('、')]:[]);
    error.textContent=issues.join('\n');
    const stamp=s.enabled?JSON.stringify([s.device,s.account,s.first,s.scopes,s.conflicts?.map(x=>x.token),s.checkMeals,login]):
      s.code==='grant'?'grant':'new';
    if(stamp!==signature){
      signature=stamp;
      const keys=new Set(s.conflicts?.map(p=>p.token));
      choices=Object.fromEntries(Object.entries(choices).filter(([k])=>keys.has(k)));
      if(s.code==='grant')body.innerHTML='<p>请核对站点和授权范围。关闭登录窗口可取消。</p><div class="ad-actions">'+btn('cancel','取消连接')+btn('show','查看登录窗口',true)+'</div>';
      else if(!s.enabled)body.innerHTML=configure(s);
      else body.innerHTML='<article class="ad-summary"><strong>'+esc(s.origin)+'</strong><span>账号 '+esc(s.account)+'　电脑 '+esc(s.device)+'</span>'+
        '<div class="ad-tags">'+s.scopes.map(k=>'<span>'+labels[k]+'</span>').join('')+'</div><span>'+esc(s.first)+' 起 · <span class="ad-last"></span></span></article>'+
        (s.count?'<div class="ad-picks"><p>只需处理有差异的记录。选中的内容将更新到两边。</p>'+s.conflicts.map(conflict).join('')+'</div>':'')+
        '<div class="ad-actions">'+(s.checkMeals?.length?'<button type="button" class="fx-btn" data-action="private-diary">核对餐食</button>':'')+btn('disable','停用自动同步')+
        (login?btn('login','重新登录',true):s.count?btn('resolve','应用所选版本',true):btn('sync','立即同步',true))+'</div>';
    }
    const summary=body.querySelector('.ad-last');
    if(summary)summary.textContent=(s.checked?'上次核对 ':'')+time(s.checked);
    const resolve=body.querySelector('[data-ad="resolve"]');
    if(resolve)resolve.disabled=!Object.keys(choices).length||s.code==='syncing';
    const run=body.querySelector('[data-ad="sync"]');
    if(run)run.disabled=s.code==='syncing';
  }
  async function perform(action,data={}){
    if(busy||!personal())return;
    busy=true;request++;
    dialog.error('');
    try{
      const r=await ask(action,{...data,detail:true});
      if(action==='disable')current.toast('本机已停用。两端的记录都会保留。');
      if(action==='resolve'){choices={};signature='';current.toast('已提交选择，将核对最新版本。')}
      if(r.enabled&&!r.conflicts)return;
      if(r.enabled&&seen!=null&&seen!==r.generation)updates=true;
      state=r;updateButton(r);
      if(dialog.dialog.open)render(r);
    }catch(e){noteError(e)}
    finally{busy=false}
  }
  async function open(){
    if(!personal()||!bridge()||dialog?.dialog.open)return;
    request++;signature='';choices={};
    dialog=window.ByTimeFeatures.layer('自动同步','私有日记',contents());
    dialog.dialog.classList.add('ad-dialog');
    dialog.body.addEventListener('change',e=>{
      const el=e.target;
      if(el.dataset.key){
        choices[el.dataset.key]=el.value;
        dialog.body.querySelector('[data-ad="resolve"]').disabled=false;
      }
    });
    dialog.body.addEventListener('submit',e=>{
      e.preventDefault();
      const data=new FormData(e.target),origin=String(data.get('origin')).trim().replace(/\/+$/,'');
      if(!/^https:\/\/[a-z0-9-]+(?:\.[a-z0-9-]+)*\.chatgpt\.site$/.test(origin))return dialog.error('请填写完整的私有日记地址。');
      const scopes=data.getAll('scope');
      if(!scopes.length)return dialog.error('请至少选一项记录。');
      void perform('enable',{origin,scopes,first:data.get('first'),confirm:true});
    });
    dialog.body.addEventListener('click',e=>{
      const key=e.target.closest('[data-ad]')?.dataset.ad;
      if(!key)return;
      if(key==='disable'&&!confirm('停止本机自动同步？未传出的改动会留在本机，两端已有记录都会保留。'))return;
      void perform(key,key==='resolve'?{choices}:key==='disable'?{confirm:true}:{});
    });
    if(!names){
      try{
        const ref=await current.api('diary/status',{method:'POST',headers:{'X-ByTime':'diary'},body:'{}'});
        names={labels:ref.labels,foods:ref.foods};
      }catch{names={labels:{},foods:{}}}
    }
    await perform('open');
  }
  window.addEventListener('pywebviewready',syncMode);
  window.addEventListener('focus',poll);
  document.addEventListener('visibilitychange',poll);
  window.addEventListener('online',()=>{if(state?.enabled&&state.code==='offline')void ask('sync').catch(()=>{})});
  window.setInterval(poll,2500);
  window.ByTimeAutoDiary=Object.freeze({bind,open});
})();