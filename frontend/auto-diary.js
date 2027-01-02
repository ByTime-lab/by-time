(() => {
  'use strict';
  const $=s=>document.querySelector(s);
  const labels={meals:'餐食与计划',training:'训练与计划',recovery:'睡眠与身体',performance:'体能成绩',schedule:'日程时段',goals:'目标与偏好',reviews:'分析草稿与结果'};
  const esc=x=>String(x??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
  const dateAgo=n=>{const d=new Date();d.setDate(d.getDate()-n);return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')};
  const time=iso=>iso?new Date(iso).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}):'等待首次同步';
  const bridge=()=>window.pywebview?.api?.auto_diary;
  let current,mode=null,dialog=null,state=null,pending=false,seen=null,updates=false,refreshing=false,request=0;
  let busy=null,choices={},names,signature='',notified='';
  // Keep unconfirmed form choices only for this personal session. Never cache
  // a login URL, device number, or the contents of the clipboard here.
  let selection=null;
  const personal=()=>current?.mode==='personal';
  function isVerified(s){
    return s.enabled&&s.code==='on'&&s.checked&&s.verified===true&&!reviewPending(s);
  }
  function updateButton(s){
    const holder=$('[data-auto-row]'),badge=$('.local-status'),status=document.querySelector('[data-diary-status]');
    if(holder)holder.hidden=!bridge()||!personal();
    const alert=s&&(s.count||['invalid','holds','legacy','checkMeals'].some(k=>s[k]?.length||s[k]>0)||s.status&&(s.enabled||s.code!=='cancel'));
    const granting=s&&['grant','browserGrant'].includes(s.code);
    const active=!!(s&&personal()&&bridge()&&(s.canBrowser||s.enabled||alert||granting));
    const setup=active&&!s.enabled&&!granting;
    if(holder&&s){
      holder.querySelector('[data-auto-note]').textContent=s.count?'有 '+s.count+' 处改动需要你选择。':
        s.status|| (granting?'等待你在登录页核对授权。':s.code==='queued'?'本机有改动，等待同步。':s.enabled?'上次核对 · '+time(s.checked):'连接已登录的浏览器，自动更新日记。');
      holder.querySelector('button').textContent=s.count?'处理冲突':'自动同步';
    }
    if(!badge)return;
    badge.hidden=active;
    if(!active){status?.remove();return}
    const b=status||document.createElement('button');
    if(!status){b.type='button';b.dataset.action='auto-diary';b.dataset.diaryStatus='';badge.after(b)}
    b.dataset.alert=String(!!alert||s.enabled&&!isVerified(s));
    b.dataset.phase=setup?'setup':s.code;
    const title=setup?'开启自动同步':granting?'等待授权':s.code==='browser'?'连接浏览器':s.count?s.count+' 项冲突':s.code==='syncing'?'同步中':
      s.code==='offline'?'离线待同步':s.code==='login'?'重新登录':alert?'同步待核对':s.code==='queued'?'待同步':isVerified(s)?'已同步':s.checked?'待复核':'准备同步';
    if(b.textContent!==title){
      b.textContent=title;
      if(setup)b.insertAdjacentHTML('afterbegin','<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8h18l-5-5M21 16H3l5 5"/></svg>');
    }
    b.title=s.status||(setup?'当前仅在本机保存。点此选择同步范围和登录方式。':granting?'查看并确认授权范围。':'上次核对 · '+time(s.checked));
    if(s.count&&notified!==String(s.count)&&!document.querySelector('dialog[open]')){
      current.toast('日记有 '+s.count+' 项冲突，其他记录照常同步。');
      notified=String(s.count);
    }
    if(!s.count)notified='';
  }
  async function ask(action,data={}){
    let r;
    try{r=await bridge()?.(action,data)}
    catch{throw Error('暂时无法核对桌面连接，请稍后重试。')}
    if(!r)throw Error('桌面同步暂不可用。');
    if(r.error)throw Error(r.error);
    return r;
  }
  const owns=(owner,ctx,turn)=>owner===dialog&&owner.dialog.open&&personal()&&
    ctx.isCurrent?.()!==false&&turn===request;
  async function syncMode(){
    if(!current||!bridge()||pending||mode===current.mode)return;
    pending=true;
    const ctx=current,next=ctx.mode;
    try{
      const snapshot=await ask('mode',{mode:next});
      if(ctx.isCurrent?.()===false){mode=null;return}
      mode=next;editing=null;
      if(current.mode===next){
        state=next==='personal'?snapshot:null;
        seen=snapshot.generation;
        updateButton(state);setEditor();
      }
    }catch{mode=null}
    finally{
      pending=false;
      if(current.mode!==next||ctx.isCurrent?.()===false)void syncMode();
    }
  }
  // A previous successful check must not survive a disconnected desktop
  // bridge. Keep unsaved inputs and clear the warning on the next good poll.
  function unavailable(){
    if(!personal()||!state?.enabled)return;
    state={...state,verified:false,code:'unavailable',status:'暂时无法核对桌面连接，等待重试。'};
    updateButton(state);
    if(dialog?.dialog.open){
      const prompt=dialog.body.querySelector('.ad-state');
      prompt.dataset.warn='true';prompt.textContent=state.status;
      const panel=dialog.body.querySelector('.ad-proof');
      if(!panel.hidden)showEvidence(state);
    }
  }
  async function poll(event){
    if(!current)return;
    const panel=dialog?.body.querySelector('.ad-proof');
    if(panel?.open)void checkLocal(panel,!!event);
    if(!bridge())return unavailable();
    if(current.mode!==mode)return syncMode();
    if(!personal()||busy?.dialog.open||pending||document.hidden)return;
    setEditor();
    const detail=!!dialog?.dialog.open;
    if(!detail&&!state?.enabled&&!state?.status&&!['grant','browserGrant'].includes(state?.code))return;
    pending=true;
    const turn=request;
    try{
      const s=await ask('status',{detail});
      if(turn!==request||!personal())return;
      if(seen!=null&&s.generation!==seen&&s.enabled){
        updates=true;
        window.dispatchEvent(new Event('bytime-diary-update'));
      }
      seen=s.generation;state=s;
      updateButton(s);
      if(detail&&dialog.dialog.open)render(s);
      if(updates&&!refreshing&&!$('dialog[open]')&&!document.activeElement?.closest('input,textarea,select,[contenteditable="true"]')){
        refreshing=true;
        try{await current.refresh();updates=false}finally{refreshing=false}
      }
    }catch{if(turn===request&&personal())unavailable()}
    finally{
      pending=false;
      if(current.mode!==mode)void syncMode();
    }
  }
  function bind(ctx){
    if(current&&ctx.mode!==current.mode){
      request++;state=seen=selection=null;updates=false;names=null;dialog?.finish();
    }
    current=ctx;updateButton(state);
    void syncMode();
  }
  let editing=null, editorQueue=Promise.resolve(), checkingChat=null;
  function hasEditor(){
    return [...document.querySelectorAll('dialog[open]:not(.ad-dialog,.rv-reading)')].some(el=>
      !(el===checkingChat&&el.matches('.tc-dialog')&&el.querySelector('[data-tc-input]')?.readOnly)&&
      !!el.querySelector('form,input,textarea,select,[contenteditable="true"]'));
  }
  function setEditor(){
    if(!personal()||!bridge()||!state?.enabled){editing=null;return}
    const open=hasEditor();
    if(open===editing)return editorQueue;
    editing=open;
    const turn=request;
    editorQueue=editorQueue.then(()=>{
      if(turn===request&&personal())return ask('editing',{open});
    }).catch(()=>{if(turn===request)editing=null});
    return editorQueue;
  }
  // Only this read-only chat may let the existing desktop sync worker run.
  // Never treat an earlier heartbeat, an upload, or a login screen as a receipt.
  async function syncTraining(owner,date,active){
    if(!personal()||!bridge())throw Error('请在步时桌面版的个人空间同步。');
    if(!state?.enabled)throw Error('请先开启自动同步并勾选「训练与计划」。');
    if(checkingChat||!owner?.open||!owner.querySelector('[data-tc-input]')?.readOnly)
      throw Error('请等当前编辑完成再同步。');
    const turn=request;
    const valid=()=>active()&&owner.open&&personal()&&turn===request&&!hasEditor();
    checkingChat=owner;
    try{
      await setEditor();
      if(!valid()||editing!==false)throw Error('请先保存或关闭其他编辑窗口，再同步训练。');
      const ticket=await ask('training-sync',{date,confirm:true});
      if(!Number.isInteger(ticket.target)||ticket.target<1)throw Error('请重启更新后的步时桌面版再同步。');
      const start=Date.now();
      let check=ticket;
      while(valid()){
        if(check.epoch!==ticket.epoch||check.editing||!['on','queued','syncing','browser'].includes(check.code))
          throw Error(check.status||'连接已变化，请在自动同步里重新核对。');
        if(check.checkedPass>=ticket.target){
          if(check.blocked)throw Error('日记有待核对的改动，请打开自动同步查看。');
          if(check.verified&&!check.again&&check.code==='on')return;
          if(!check.again&&check.code!=='syncing')throw Error('日记还未核对完成，请检查自动同步。');
        }
        if(check.code==='browser'&&Date.now()-start>3500)throw Error('请连接浏览器，并保留已登录的步时日记页。');
        if(Date.now()-start>48000)throw Error('日记尚未返回本轮核对结果，请稍后重试。');
        await new Promise(resolve=>setTimeout(resolve,350));
        if(!valid())break;
        check=await ask('training-status');
      }
      throw Error('本轮核对已中断，请重新读取训练记录。');
    }finally{
      checkingChat=null;
      await setEditor();
      void poll();
    }
  }
  new MutationObserver(setEditor).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['open']});
  const btn=(key,title,primary=false)=>'<button type="button" class="fx-btn '+(primary?'fx-primary':'fx-secondary')+'" data-ad="'+key+'">'+title+'</button>';
  const inspectionText='只做一次连接检查。若能使用步时插件，调用 bytime_connect 核对上海日期，再用 bytime_history 仅读今天的「日程」，回读一次。日期、版本或完成状态不一致时请说明，别报确定数量。仅返回来源、读取时间、日期、总任务数和已完成数。总数含跳过，不含已删除。未提供跨端核对时间就写「同步时间未知」。不要展示明细、改日记、创建定时任务或发送通知。';
  const checkPanel=`<details class="ad-proof" hidden>
    <summary><span>连接与提醒</span><small data-proof-hint>跨端助手待核对</small></summary>
    <div class="ad-proof-inner">
      <dl>
        <div><dt>步时日记</dt><dd data-proof="diary">等待核对</dd></div>
        <div><dt>分析下载</dt><dd data-proof="analysis">未启用</dd></div>
        <div><dt>训练日程</dt><dd data-proof="schedule">未启用</dd></div>
        <div><dt>桌面提醒</dt><dd data-proof="local">等待核对</dd></div>
        <div><dt>助手只读</dt><dd>尚未验证</dd></div>
        <div><dt>定时授权</dt><dd>尚未验证</dd></div>
        <div><dt>手机推送</dt><dd>状态未知</dd></div>
        <div><dt>设备送达</dt><dd>状态未知</dd></div>
      </dl>
      <div class="ad-proof-guide"><p data-proof="mode"></p>
        <button type="button" class="ad-proof-link" data-local-settings>管理桌面提醒</button>
      </div>
      <section class="ad-proof-action">
        <h3>跨端助手 · 只读核对</h3>
        <p>复制到助手对话，核对今天的任务数和完成数。读取时间与同步时间分开看。</p>
        <p data-proof="advice"></p>
        <button type="button" class="fx-btn fx-secondary" data-read-check>复制只读检查指令</button>
        <textarea aria-label="只读检查指令" readonly hidden rows="5" spellcheck="false"></textarea>
        <span data-proof-note role="status"></span>
      </section>
    </div>
  </details>`;
  const reviewPending=s=>!!(s.count||s.policy||s.updating||
    ['invalid','legacy','holds','checkMeals'].some(k=>Array.isArray(s[k])?s[k].length:s[k]>0));
  function showEvidence(s){
    const panel=dialog.body.querySelector('.ad-proof');
    panel.hidden=['grant','browserGrant'].includes(s.code);
    if(panel.hidden){panel.open=false;return}
    const show=(k,value,ok=false)=>{
      const el=panel.querySelector('[data-proof="'+k+'"]');
      if(el.textContent!==value)el.textContent=value;
      el.dataset.ok=String(ok);
    };
    const flags=s.connectionCheck;
    const active=s.enabled&&s.code==='on'&&flags?.connected;
    const verified=active&&isVerified(s)&&flags.verified===true;
    const analysis=s.enabled&&s.scopes?.includes('reviews');
    const schedule=s.enabled&&s.scopes?.includes('schedule');
    show('diary',!s.enabled?'未连接':reviewPending(s)?'有改动待核对':verified?'已连接 · 已核对':
      s.code==='queued'?'有改动待同步':s.code==='syncing'?'同步中':s.code==='on'?'等待重新核对':'连接暂停',verified);
    show('analysis',!analysis?'未启用':!verified?'已选择 · 待核对':s.canConfirm?'已开启 · 可确认':'已开启下载',analysis&&verified);
    show('schedule',!schedule?'未启用':!verified?'已选择 · 待核对':flags?.clock?
      (flags.minutes?(flags.steps?'时段与组次 · 含时长':'开始时间与时长'):(flags.steps?'时段与组次 · 仅开始时间':'仅开始时间')):
      '需核对时段支持',verified&&schedule&&flags?.clock);
    const hint=panel.querySelector('[data-proof-hint]');
    hint.textContent=reviewPending(s)||s.code==='queued'?'日记待核对':'跨端助手待验证';
    show('mode',!s.enabled?'自动同步未启用。桌面提醒可单独设置。':
      s.browser?'请保留连接标签页。关闭标签页或电脑休眠会暂停同步。':'使用内置窗口同步。电脑休眠或完全退出步时会暂停同步。');
    show('advice',!verified?'日记尚未核对，请勿用旧安排判断今天是否完成。':
      !schedule?'如需在两端核对训练时间，请在同步内容中选择「日程时段」。':
      '到点提醒建议只开一个渠道。助手核对数量不会开启定时任务。');
  }
  async function checkLocal(panel,force=true){
    const owner=dialog,ctx=current;
    const visible=()=>owner===dialog&&owner.dialog.open&&!owner.child&&panel.isConnected&&
      panel.open&&!panel.hidden&&!document.hidden&&personal()&&ctx.isCurrent?.()!==false;
    if(!visible())return;
    const el=panel.querySelector('[data-proof="local"]');
    const channelStatus=window.pywebview?.api?.reminder_profile;
    const now=performance.now();
    if(!force&&now<Number(panel.dataset.nextCheck)&&(channelStatus||el.dataset.ok!=='true'))return;
    panel.dataset.nextCheck=String(now+10000);
    const seq=panel.dataset.sequence=String(Number(panel.dataset.sequence||0)+1);
    let result='暂时无法核对',ok=false,timer;
    if(!channelStatus&&el.dataset.ok==='true'){
      el.textContent=result;
      el.dataset.ok='false';
    }
    try{
      const [prefs,channel]=await Promise.race([
        Promise.all([ctx.api('reminders/status'),channelStatus?.('personal-status')]),
        new Promise(resolve=>{timer=setTimeout(()=>resolve([]),5000)})
      ]);
      if(prefs&&[prefs.enabled,prefs.muted,prefs.quiet].every(x=>typeof x==='boolean')){
        result=!prefs.enabled?'未开启':prefs.muted?'今天静音':prefs.quiet?'免打扰时段':
          channel==='isolated'?'测试模式 · 不推送':channel==='native'?'可用 · 仅运行时':
          channel==='foreground'?'仅前台可用':'暂时无法核对';
        ok=prefs.enabled&&!prefs.muted&&!prefs.quiet&&channel==='native';
      }
    }catch{}finally{clearTimeout(timer)}
    if(!visible()||panel.dataset.sequence!==seq)return;
    if(el.textContent!==result)el.textContent=result;
    el.dataset.ok=String(ok);
  }
  async function copyInspection(panel){
    const note=panel.querySelector('[data-proof-note]');
    const box=panel.querySelector('textarea');
    if(panel.hidden||!panel.open||!personal())return;
    try{
      await navigator.clipboard.writeText(inspectionText);
      box.hidden=true;box.value='';
      note.textContent='已复制指令。还没有执行检查。';
    }catch{
      if(!panel.isConnected||!panel.open||!personal())return;
      box.value=inspectionText;box.hidden=false;box.select();
      note.textContent='请手动复制选中的指令。';
    }
  }
  function contents(){
    return '<div class="ad-box"><div class="ad-state" role="status"></div><div class="ad-body"></div><div class="ad-errors"></div>'+checkPanel+'</div>';
  }
  const scopeFields=scopes=>'<fieldset class="ad-scopes"><legend>同步内容</legend>'+
    Object.entries(labels).map(([k,v])=>'<label><input name="scope" type="checkbox" value="'+k+'" '+(scopes.includes(k)?'checked':'')+'>'+v+'</label>').join('')+'</fieldset>';
  const dateField=first=>'<div class="ad-range"><label class="ad-date">同步起始日<input type="date" required name="first" value="'+esc(first)+'" min="1900-01-01" max="'+dateAgo(0)+'"></label>'+
    '<div class="ad-shortcuts">'+[[0,'今天'],[6,'近 7 天'],[29,'近 30 天'],[89,'近 90 天']].map(([n,t])=>'<button type="button" data-days="'+n+'">'+t+'</button>').join('')+'</div></div>';
  function connectedForm(s){
    if(s.policy&&s.code==='renew')return '<article class="ad-summary"><strong>重新核对范围 · '+esc(s.policy.first)+' 起</strong><p>'+
      s.policy.scopes.map(k=>labels[k]).join('、')+'</p>'+btn('renew','重新授权',true)+'</article>';
    if(s.policy)return '<article class="ad-summary"><strong>新范围待同步 · '+esc(s.policy.first)+' 起</strong><p>'+
      s.policy.scopes.map(k=>labels[k]).join('、')+'</p><p>等待私有日记确认，期间暂停交换记录。请保持登录页打开。</p></article>';
    return '<form id="ad-policy">'+dateField(s.first)+
      '<details><summary>同步内容　<span data-ad-topics></span></summary>'+scopeFields(s.scopes)+
      '<p>开启分析后可接收草稿。确认记入的餐食和训练按对应类别同步，原始图片和视频不发送。</p></details>'+
      (!s.editableRange?'<p>修改后需在登录页确认新范围。取消会保留原授权，成功后可在私有日记撤销旧电脑编号。</p>':'')+
      '<div class="ad-save"><span role="status"></span><button class="fx-btn fx-primary" type="submit" disabled>'+
      (s.editableRange?'保存同步设置':s.canBrowser?'复制新授权链接':'核对新范围')+'</button></div></form>';
  }
  function checkForm(form,s){
    if(!form)return;
    const first=form.elements.first.value;
    for(const b of form.querySelectorAll('[data-days]'))b.setAttribute('aria-pressed',String(first===dateAgo(Number(b.dataset.days))));
    if(form.id!=='ad-policy')return;
    const scopes=new FormData(form).getAll('scope').sort();
    form.querySelector('[data-ad-topics]').textContent=scopes.length+' 项 · '+(scopes.includes('reviews')?'含分析':'未选分析');
    const valid=form.elements.first.validity.valid&&scopes.length>0;
    const changed=first!==s.first||JSON.stringify(scopes)!==JSON.stringify([...s.scopes].sort());
    form.querySelector('button[type=submit]').disabled=!changed||!valid;
    form.querySelector('.ad-save span').textContent=!scopes.length?'至少选择一项':!valid?'请选择今天或之前的日期':
      first<s.first?'将补查较早的日记':first>s.first?'更早的日记保留，停止同步':changed?'保存后按新范围双向同步':'含起始日，后续双向同步';
  }
  function configure(s){
    const draft=selection&&(!s.account||s.origin===selection.origin)?selection:null;
    const scopes=draft?.scopes||['meals','training'];
    return '<form id="ad-form"><label class="ad-field">私有日记地址<input name="origin" required autocomplete="off" spellcheck="false" type="url" placeholder="粘贴私有日记首页地址" value="'+esc(draft?.origin||s.origin)+'" '+(s.account?'readonly':'')+'></label>'+
      scopeFields(scopes)+dateField(draft?.first||dateAgo(6))+
      '<p>单边删除会同步，冲突时由你选择。分析草稿需核对后才计入。</p>'+
      '<details><summary>隐私与登录</summary><p>仅交换所选日记。原始图片、视频、私人备注、密钥和数据库留在本机。照片估算和深蹲节奏仍需手动确认。打开步时、保存记录和托盘运行时都会自动同步。可随时停用。</p></details>'+
      (s.canBrowser?'<div class="ad-connect"><p>在这台电脑已登录的浏览器里打开链接，同步时请保留该标签页。</p>'+
        '<div class="ad-actions"><button type="submit" class="fx-btn fx-primary" value="copy">复制登录链接</button>'+
        '<button type="submit" class="fx-btn fx-secondary" value="browser">用默认浏览器打开</button></div>'+
        '<button class="ad-text" type="submit" value="embedded">用内置窗口登录</button></div>':
        '<div class="ad-actions"><button type="submit" class="fx-btn fx-primary">登录并核对授权</button></div>')+'</form>';
  }
  function browserPrompt(s){
    return '<div class="ad-summary"><strong>电脑 '+esc(s.device)+(s.claimed&&s.account?'　账号 '+esc(s.account):'')+'</strong><span>'+esc(s.origin)+'</span>'+
      '<div class="ad-tags">'+s.scopes.map(k=>'<span>'+labels[k]+'</span>').join('')+'</div><span>'+esc(s.first)+' 起</span></div>'+
      (s.claimed?'<p>请在浏览器核对电脑编号和账号，再允许连接。同步期间请保留该标签页。</p>':
        '<p>粘贴到本机浏览器，核对网页上的电脑编号。若浏览器询问，仅允许自己的步时站点连接本机。请勿转发链接。</p>'+
        '<div class="ad-actions">'+btn('copy','复制登录链接',true)+btn('launch','用默认浏览器打开')+'</div>')+
      '<div class="ad-date"><span class="ad-remaining"></span>'+btn('cancel',s.enabled?'取消连接':'取消并修改范围')+'</div>';
  }
  async function copyLink(url,active){
    try{
      await navigator.clipboard.writeText(url);
      return true;
    }catch{
      if(!active())return false;
      const input=document.createElement('input');
      input.value=url;input.readOnly=true;input.className='ad-link';
      input.setAttribute('aria-label','登录链接，请复制后在本机浏览器打开');
      dialog.body.querySelector('.ad-body').append(input);input.select();
      try{if(document.execCommand('copy')){input.remove();return true}}catch{}
      return false;
    }
  }
  function compare(p,side){
    const v=p[side];
    if(v==null)return '已删除 · 选择后将从两端移除';
    const rows=['overlap','split'].includes(p.action)?v:[v];
    if(!rows.length)return '已删除 · 选择后移除另一端对应的记录';
    return rows.map(x=>window.ByTimeDiaryDescription(p,x,names||{})).join('，');
  }
  function conflict(p,i){
    const overlap=p.action==='overlap';
    const options=overlap?['local','cloud','both']:['local','cloud'];
    const names=overlap&&p.kind==='meal'?{
      local:'本机 '+p.local.length+' 笔 · 将替换私有日记 '+p.cloud.length+' 笔',
      cloud:'私有日记 '+p.cloud.length+' 笔 · 将替换本机 '+p.local.length+' 笔',
      both:'全部保留 '+(p.local.length+p.cloud.length)+' 笔'
    }:{local:'本机',cloud:'私有日记',both:'两份都保留'};
    return '<fieldset class="ad-conflict"><legend>'+esc(p.date)+' · '+(overlap?(p.kind==='meal'?'餐食可能重复':'训练可能重复'):esc(p.label||'记录冲突'))+
      (p.pairedWith?' · 关联 '+esc(p.pairedWith):'')+'</legend>'+
      options.map(k=>'<label><input type="radio" data-key="'+esc(p.token)+'" name="decision-'+i+'" value="'+k+'" '+(choices[p.token]===k?'checked':'')+'><span><b>'+
        esc(names[k])+'</b>'+esc(k==='both'?(p.kind==='meal'?'两边的餐食都计入摄入量':'两边的组数都计入训练量'):compare(p,k))+'</span></label>').join('')+'</fieldset>';
  }
  function updateResolve(body,s){
    const button=body.querySelector('[data-ad="resolve"]');
    if(!button)return;
    const paired=(s.conflicts||[]).filter(p=>p.pairedWith);
    const started=new Set(paired.filter(p=>choices[p.token]).flatMap(p=>[p.date,p.pairedWith]));
    const left=paired.filter(p=>started.has(p.date)&&!choices[p.token]).length;
    button.disabled=!!left||!Object.keys(choices).length||s.code==='syncing';
    button.textContent=left?'跨日改餐还需选择 '+left+' 项':'应用所选版本';
  }
  function render(s){
    if(s.enabled)selection=null;
    showEvidence(s);
    const body=dialog.body.querySelector('.ad-body');
    const prompt=dialog.body.querySelector('.ad-state');
    const error=dialog.body.querySelector('.ad-errors');
    const login=['login','account','scope','cancel','browser','expired'].includes(s.code);
    const title=s.code==='browserGrant'?(s.claimed?'请在网页确认':'等待浏览器连接'):s.code==='grant'?'请在登录窗口确认':s.count?'有 '+s.count+' 项冲突':s.status|| (s.code==='syncing'?'正在核对日记':s.updating?'正在更新同步设置':s.code==='queued'?'本机有改动，等待同步':s.enabled&&!isVerified(s)?'已开启自动同步 · 等待核对':s.enabled?'已开启自动同步':'仅连接自己的电脑');
    prompt.textContent=title;
    prompt.dataset.warn=String(!!(s.status||reviewPending(s)||s.enabled&&!isVerified(s)));
    const holds=Array.isArray(s.holds)?s.holds.filter(day=>!s.waitAttempts?.includes(day)&&!s.waitMinutes?.includes(day)&&!s.waitRetries?.includes(day)&&!s.waitPairs?.includes(day)):[];
    const legacyPair=Array.isArray(s.legacy)&&s.legacy.some(day=>s.waitPairs?.includes(day));
    const issues=[['invalid','请检查这些日期的记录'],['legacy','逐餐同步已暂停。请在私有日记核对以下日期的旧版整日合计，确认明细完整后再移除旧合计'],['holds','手动批次等待回执'],
      ['waitAttempts','私有日记暂不支持侧别或未完成次数，以下日期的训练暂停同步，升级后自动重试'],
      ['waitMinutes','私有日记暂不支持训练时长，以下日期的训练与提醒已暂停同步，升级后自动重试'],
      ['waitRetries','失败组需要核对，已保留两端记录。请在原日记核对重试或停练选择后再同步'],
      ['waitPairs',legacyPair?'跨日改餐待核对。两天的份量都已保留，请先核对旧合计再同步':'跨日改餐待核对。两天的份量都已保留，处理冲突或未完成的同步后再试'],
      ['checkMeals','餐食可能重复或同步条件已变化。请核对照片估算，未确认项不会自动重发']]
      .flatMap(([k,t])=>{const dates=k==='holds'?holds:s[k];return dates?.length?[t+'　'+dates.join('、')]:[]});
    error.textContent=issues.join('\n');
    const stamp=s.code==='browserGrant'?'browser'+s.claimed+s.device:s.enabled?JSON.stringify([s.device,s.account,s.first,s.scopes,s.policy,s.editableRange,s.code==='renew',s.conflicts?.map(x=>x.token),s.checkMeals,login,s.browser]):
      s.code==='grant'?'grant':'new';
    if(stamp!==signature){
      // Polling must not reset a focused date or an unsaved category selection.
      const existing=body.querySelector('#ad-policy');
      const retain=existing&&existing.dataset.base===JSON.stringify([s.device,s.account,s.first,s.scopes,!!s.editableRange])&&!s.policy;
      const parent=retain?existing.parentElement:null;
      const focus=document.activeElement;
      if(retain&&existing.contains(focus)&&!['browserGrant','grant'].includes(s.code))return;
      signature=stamp;
      const keys=new Set(s.conflicts?.map(p=>p.token));
      choices=Object.fromEntries(Object.entries(choices).filter(([k])=>keys.has(k)));
      if(s.code==='browserGrant')body.innerHTML=browserPrompt(s);
      else if(s.code==='grant')body.innerHTML='<p>请核对站点和授权范围。关闭登录窗口可取消。</p><div class="ad-actions">'+btn('cancel','取消连接')+btn('show','查看登录窗口',true)+'</div>'+
        (s.canBrowser?'<div class="ad-connect"><p>内置窗口验证失败？切换到已登录的浏览器。</p>'+btn('switch-browser','复制登录链接')+'</div>':'');
      else if(!s.enabled)body.innerHTML=configure(s);
      else body.innerHTML='<article class="ad-summary"><strong>'+esc(s.origin)+'</strong><span>账号 '+esc(s.account)+'　电脑 '+esc(s.device)+'</span>'+
        '<span class="ad-last"></span></article>'+connectedForm(s)+
        (s.canBrowser?'<div class="ad-connect">'+(login?
          '<p>在已登录的浏览器中重连，保留原有范围。</p><div class="ad-actions">'+btn('login-copy','复制登录链接',true)+btn('login-browser','用默认浏览器打开')+'</div>':
          '<p>'+(s.browser?'同步期间请保留浏览器标签页。':'当前使用内置窗口。')+'</p>'+
          '<button type="button" class="ad-text" data-ad="login-copy">复制登录链接，换浏览器连接</button>')+'</div>':'')+
        (s.count?'<div class="ad-picks"><p>只需处理有差异的记录。选中的内容将更新到两边。</p>'+s.conflicts.map(conflict).join('')+'</div>':'')+
        '<div class="ad-actions">'+(s.checkMeals?.length?'<button type="button" class="fx-btn" data-action="private-diary">核对餐食</button>':'')+btn('disable','停用自动同步')+
        (login?btn('login',s.canBrowser?'用内置窗口登录':'重新登录',!s.canBrowser):s.count?btn('resolve','应用所选版本',true):btn('sync','立即同步',true))+'</div>';
      const form=body.querySelector('#ad-policy');
      if(form){
        if(retain&&parent===body)form.replaceWith(existing);
        else form.dataset.base=JSON.stringify([s.device,s.account,s.first,s.scopes,!!s.editableRange]);
      }
      checkForm(body.querySelector('form'),s);
    }
    const remaining=body.querySelector('.ad-remaining');
    if(remaining)remaining.textContent=(s.claimed?'确认剩余 ':'链接有效期 ')+Math.floor(s.seconds/60)+' 分 '+s.seconds%60+' 秒';
    const summary=body.querySelector('.ad-last');
    if(summary)summary.textContent=(s.checked?'上次核对 ':'')+time(s.checked);
    updateResolve(body,s);
    const run=body.querySelector('[data-ad="sync"]');
    if(run)run.disabled=s.code==='syncing';
  }
  async function perform(action,data={}){
    if(!personal()||!dialog?.dialog.open||busy===dialog)return;
    const owner=dialog,ctx=current,turn=++request;
    const active=()=>owns(owner,ctx,turn);
    busy=owner;
    dialog.error('');
    try{
      const {loginUrl,launchError,...r}=await ask(action,{...data,detail:true});
      if(!active())return;
      if(action==='disable')current.toast('本机已停用。两端的记录都会保留。');
      if(action==='policy'){choices={};signature='';current.toast('已保存，连接后按新范围同步。')}
      if(action==='resolve'){choices={};signature='';current.toast('已提交选择，将核对最新版本。')}
      if(r.enabled&&!r.conflicts)return;
      if(r.enabled&&seen!=null&&seen!==r.generation)updates=true;
      state=r;updateButton(r);
      if(dialog.dialog.open){
        render(r);
        if(launchError)dialog.error(launchError);
        if(loginUrl&&r.code==='browserGrant'&&!r.claimed&&r.seconds>0){
          const until=performance.now()+1000*r.seconds;
          const canCopy=()=>active()&&!document.hidden&&performance.now()<until;
          if(!canCopy())return;
          dialog.body.querySelector('.ad-link')?.remove();
          const copied=await copyLink(loginUrl,canCopy);
          if(!canCopy())return;
          const note=dialog.body.querySelector('.ad-state');
          if(note)note.textContent=copied?'已复制，请在本机浏览器粘贴':'请手动复制下方链接';
          if(copied){
            const button=dialog.body.querySelector('[data-ad="copy"]');
            if(button)button.textContent='再次复制登录链接';
          }
        }
      }
    }catch(e){if(active())owner.error(e.message)}
    finally{if(busy===owner)busy=null}
  }
  async function open(parent=null){
    if(!personal()||!bridge()||dialog?.dialog.open)return;
    const turn=++request,ctx=current;
    signature='';choices={};
    dialog=window.ByTimeFeatures.layer('自动同步','私有日记',contents(),parent);
    const owner=dialog;
    owner.dialog.addEventListener('close',()=>{
      owner.body.querySelector('.ad-link')?.remove();
      if(busy===owner)busy=null;
    },{once:true});
    dialog.dialog.classList.add('ad-dialog');
    const panel=dialog.body.querySelector('.ad-proof');
    panel.addEventListener('toggle',()=>{
      if(panel.open&&!panel.hidden)void checkLocal(panel);
      else{
        const input=panel.querySelector('textarea');
        input.value='';input.hidden=true;
        panel.querySelector('[data-proof-note]').textContent='';
      }
    });
    panel.querySelector('[data-read-check]').onclick=()=>copyInspection(panel);
    panel.querySelector('[data-local-settings]').onclick=()=>{
      if(!personal()||!panel.open||panel.hidden||dialog.child)return;
      const parent=dialog;
      void window.ByTimeSchedule.open(current,'reminders',parent);
      parent.child?.dialog.addEventListener('close',()=>{
        if(panel.isConnected&&panel.open&&!panel.hidden&&personal())void checkLocal(panel);
      },{once:true});
    };
    dialog.body.addEventListener('input',e=>checkForm(e.target.closest('form'),state));
    dialog.body.addEventListener('change',e=>{
      checkForm(e.target.closest('form'),state);
      const el=e.target;
      if(el.dataset.key){
        choices[el.dataset.key]=el.value;
        updateResolve(dialog.body,state);
      }
    });
    dialog.body.addEventListener('submit',e=>{
      e.preventDefault();
      const data=new FormData(e.target),origin=String(data.get('origin')).trim().replace(/\/+$/,'');
      if(e.target.id==='ad-policy'){
        const [device,,first,scopes]=JSON.parse(e.target.dataset.base);
        void perform(state.editableRange?'policy':'renew',{confirm:true,device,previous:{first,scopes},
          first:data.get('first'),scopes:data.getAll('scope'),...(!state.editableRange?{target:state.canBrowser?'copy':'embedded'}:{})});
        return;
      }
      if(!/^https:\/\/[a-z0-9-]+(?:\.[a-z0-9-]+)*\.chatgpt\.site$/.test(origin))return dialog.error('请填写完整的私有日记地址。');
      const scopes=data.getAll('scope');
      if(!scopes.length)return dialog.error('请至少选一项记录。');
      selection={origin,scopes,first:data.get('first')};
      void perform('enable',{...selection,confirm:true,target:e.submitter?.value||(state?.canBrowser?'copy':'embedded')});
    });
    dialog.body.addEventListener('click',e=>{
      const days=e.target.closest('[data-days]');
      if(days){
        const field=days.form.elements.first;
        field.value=dateAgo(Number(days.dataset.days));
        checkForm(days.form,state);
        return;
      }
      const key=e.target.closest('[data-ad]')?.dataset.ad;
      if(!key)return;
      if(key==='renew'&&state.policy)return void perform('renew',{confirm:true,device:state.device,
        previous:{first:state.first,scopes:state.scopes},...state.policy,target:state.canBrowser?'copy':'embedded'});
      if(key==='login-copy'||key==='login-browser')return void perform('login',{target:key.slice(6)});
      if(key==='disable'&&!confirm('停止本机自动同步？未传出的改动会留在本机，两端已有记录都会保留。'))return;
      void perform(key,key==='resolve'?{choices}:key==='disable'?{confirm:true}:{});
    });
    if(!names){
      let loaded;
      try{
        const ref=await ctx.api('diary/status',{method:'POST',headers:{'X-ByTime':'diary'},body:'{}'});
        loaded={labels:ref.labels,foods:ref.foods};
      }catch{loaded={labels:{},foods:{}}}
      if(!owns(owner,ctx,turn))return;
      names=loaded;
    }
    await perform('open');
  }
  window.addEventListener('pywebviewready',syncMode);
  window.addEventListener('focus',poll);
  document.addEventListener('visibilitychange',poll);
  window.addEventListener('online',()=>{if(state?.enabled&&state.code==='offline')void ask('sync').catch(()=>{})});
  window.setInterval(poll,2500);
  async function sync(){
    if(!personal()||!bridge())throw Error('请在步时桌面版的个人档案中同步。');
    const value=await ask('sync',{detail:true});
    if(!value.enabled)throw Error('请先开启自动同步。');
    return value.status||'已请求同步，请保留登录页。';
  }
  window.ByTimeAutoDiary=Object.freeze({bind,open,sync,syncTraining});
})();
