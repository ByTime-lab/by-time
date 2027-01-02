// A lift review is transient. It has no diary writer, album access, or background inference.
(() => {
  'use strict';
  const A=window.ByTimeLiftAnalysis,C=window.ByTimeLiftCapture,R=window.ByTimeLiftReport,S=window.ByTimeLiftSet;
  const {esc,num}=R;
  const api=()=>window.pywebview?.api;
  const btn=(id,label,primary=false,attr='')=>`<button type="button" data-lv="${id}" class="lv-btn${primary?' lv-primary':''}" ${attr}>${label}</button>`;
  const path='<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"><rect x="2" y="5" width="14" height="14" rx="3"/><path d="m16 10 6-3v10l-6-3zm-9 1 3 2-3 2z"/></svg>';
  const options=Object.entries(A.templates).map(([value,t])=>'<option value="'+value+'">'+t.name+'</option>').join('');
  const form=`<div class="lv-work">
    <aside class="lv-left">
      <div class="lv-toolbar"><label>动作 <select data-lv-kind>${options}</select></label>
        ${btn('replace','换视频',false,'hidden')}</div>
      <input type="file" accept="video/*,.mov,.mp4,.m4v" data-lv-file aria-label="选择一段训练视频" hidden>
      <div class="lv-monitor">
        <button type="button" data-lv="choose" class="lv-drop">
          <span class="lv-drop-icon">${path}</span><strong>选择本机视频</strong>
          <span>也可以把一段视频拖到这里</span>
          <small>原速 1 至 60 秒 · 最大 200 兆字节</small>
        </button>
        <div class="lv-film" hidden><video playsinline muted controls disablepictureinpicture controlslist="nodownload noremoteplayback" aria-label="原片预览"></video></div>
        <div class="lv-photo" hidden></div>
        <div class="lv-overlay" hidden><span></span><small></small></div>
      </div>
      <div class="lv-caption"></div>
      <div class="lv-angles" role="group" aria-label="在图上标注角度" hidden></div>
      <div class="lv-preview-tools" hidden>
        <div>${btn('view','查看原片')}${btn('overlay','关节点',false,'aria-pressed="true"')}${btn('mask','加遮挡',false,'aria-pressed="false"')}${btn('undo','撤销遮挡')}</div>
        <div class="lv-mask-tools" hidden>${btn('head','重画自动遮挡',false,'aria-pressed="false"')}</div>
        <small>检查脸部与路人。遮挡只用于报告和待发送的关键帧。</small>
      </div>
      <div class="lv-steps" hidden>${btn('back','向前微调')}<output>0.00 秒</output>${btn('forward','向后微调')}</div>
      <div class="lv-subtitle">视频在本机读取。关闭后清除分析结果，不会改写训练记录。</div>
    </aside>
    <article class="lv-right" tabindex="0" aria-label="分析设置与动作报告"></article>
  </div>
  <div class="lv-floor">
    <div class="lv-status" role="status" aria-live="polite"></div>
    <progress max="1" hidden aria-label="本机分析进度"></progress>
    ${btn('stop','停止',false,'hidden')}
    <div class="lv-exports" hidden>
      <select aria-label="导出范围" data-lv-scope><option value="one">本次动作</option><option value="brief" disabled>整组简报</option><option value="all">全部次数</option></select>
      ${btn('copy','复制文字')}${btn('save','保存图文报告',true)}
    </div>
  </div>`;

  function outline(kind,ready,native){
    const t=A.templates[kind],upper=t.body==='上肢';
    const focus=kind==='deadlift'?'观察起拉时肩和髋如何上升，杠铃如何经过膝部，以及顶部的躯干方向。':
      kind==='other'?'自行标记四个时点，再复核看得清的关节和画面。':
      upper?'观察手腕、肘和上臂的相对位置，比较发力前后的肘角。':'观察躯干方向、髋膝夹角和起身节奏。';
    const details=kind==='bench'?'从凳子侧面拍，避免架柱挡住肩肘。让杠铃、凳面和双手始终入镜。':
      upper?'从侧面固定拍摄。镜头接近肩高，注意伸手到最远的位置时仍在画面内。':
      '固定镜头，站在训练者正侧方，镜头约与髋同高。让头、双脚、器械和地面全程入镜，避开路人。';
    return `<div class="lv-kicker">${ready?'本机预览已就绪':'训练视频'} · ${t.name}</div>
      <h3 class="lv-title">${ready?'选取分析片段':'每次看四帧，整组看变化'}</h3>
      <p class="lv-dim">${focus}</p>
      <ol class="lv-phases">${t.phases.map((v,i)=>`<li><span>0${i+1}</span>${v}</li>`).join('')}</ol>
      <div class="lv-settings" hidden></div>
      <div class="lv-guide">
        <article><b>机位与遮挡</b><p>${details} 拍摄前在起点和终点各停一次。</p></article>
        <article><b>姿势、角度和速率</b><p>显示各阶段用时、可见关节的平面角度和角度变化速度。${kind==='deadlift'?'连续跟到杠铃片时可查看轨迹，确认片径后换算速度。':''}遮挡处可能无法测量。</p></article>
        <article><b>${native?'GPT 看图解读':'画面解读'}</b><p>${native?'选好一整组训练后，核对全部画面，确认一次即可请 GPT 比较各次姿势、速度与角度，指出优先改进的动作和下次拍法。也可只解读一次。':'可在本机逐次对比和手动选帧。桌面版个人空间还支持确认后请对话模型复盘整组动作。'}</p></article>
      </div>`;
  }
  const introIssue=result=>{
    const first=result.frames.slice(0,Math.min(36,Math.floor(result.frames.length/3)));
    return first.length>=8&&(first.filter(f=>!f.person).length>first.length*.72||
      first.some(f=>f.camera?.ok&&Math.hypot(f.camera.x*result.aspect,f.camera.y)>.013));
  };
  function open(ctx){
    const modal=window.ByTimeFeatures.layer('动作分析','训练视频',form);
    modal.dialog.classList.add('lv-dialog');
    const root=modal.body,$=s=>root.querySelector(s),each=s=>Array.from(root.querySelectorAll(s));
    const control=name=>$('[data-lv="'+name+'"]');
    const file=$('[data-lv-file]'),kind=$('[data-lv-kind]'),right=$('.lv-right');
    const film=$('.lv-film'),photo=$('.lv-photo'),caption=$('.lv-caption'),overlay=$('.lv-overlay');
    const status=$('.lv-status'),progress=$('progress'),tools=$('.lv-preview-tools'),steps=$('.lv-steps');
    const exports=$('.lv-exports'),scope=$('[data-lv-scope]');
    const native=()=>ctx.mode==='personal'&&!!api()?.review_lift;
    const live=()=>modal.dialog.open&&ctx.isCurrent();
    let clip=null,video=$('video'),result=null,idx=0,phase=0,setup=false,diameter=null;
    let busy=null,requestId=null,editing=false,showVideo=false,points=true,mask=false,drag=null,angleKey=null;
    let groupAI=null,groupView=false;
    const saved=new Map();
    const row=()=>result?.reps[idx];
    const current=(target=row())=>A.report(result,target,diameter);
    const canGroup=()=>result?.reps.length>=2&&!result.overflow;
    const groupItems=()=>result.reps.map((target,index)=>({report:current(target),index,...saved.get(target)}));
    const invalidateGroup=()=>{
      groupAI=null;groupView=false;
      if(scope.value==='brief')scope.value='one';
    };
    const onVideo=()=>{if(clip&&live())$('output').textContent=num(video.currentTime)+' 秒'};
    const notice=(s='',bad=false)=>{
      status.textContent=s;status.classList.toggle('lv-error',bad);
    };
    function update(label,pct){
      if(!live()||!busy||busy.signal.aborted)return;
      progress.hidden=!Number.isFinite(pct);
      if(!progress.hidden)progress.value=Math.max(0,Math.min(1,pct));
      notice(label+(progress.hidden?'':' · '+Math.round(progress.value*100)+'%'));
    }
    function stop(){
      busy?.abort();
      if(requestId)api()?.cancel_lift_review?.(requestId)?.catch(()=>{});
      requestId=null;
    }
    modal.dialog.addEventListener('close',()=>{
      stop();
      clip?.clear();
      invalidateGroup();saved.clear();result=null;clip=null;drag=null;
    },{once:true});
    function lock(){
      const active=!!busy;
      root.classList.toggle('lv-working',active);
      $('.lv-work').inert=active;
      control('stop').hidden=!active;
      if(!active)progress.hidden=true;
      exports.hidden=active||!row()||editing;
      if(row())scope.querySelector('[value="all"]').textContent='全部 '+result.reps.length+' 次';
      scope.querySelector('[value="brief"]').disabled=!canGroup();
      if(result?.reps.length<2)scope.value='one';
    }
    function guard(signal){
      if(!live()||signal.aborted)throw new DOMException('已停止','AbortError');
    }
    async function run(label,work){
      if(busy||!live())return;
      busy=new AbortController();
      const signal=busy.signal;
      video.pause();
      lock();update(label);
      try{
        const message=await work(signal);
        guard(signal);notice(message||'');
      }catch(e){
        if(!live())return;
        const cancelled=signal.aborted||e?.name==='AbortError';
        const reason=e?.message||'';
        notice(cancelled?'已停止，已发送的画面无法撤回。':
          (/^[\u3400-\u9fff]/.test(reason)&&reason.length<140?reason:'本次处理未完成，请核对视频或改用手动选帧。'),!cancelled);
      }finally{
        busy=null;
        if(live())lock();
      }
    }
    function reset(){
      invalidateGroup();
      idx=phase=0;result=null;diameter=null;setup=false;editing=false;showVideo=false;drag=null;mask=false;angleKey=null;
      scope.value='one';saved.clear();photo.replaceChildren();
      kind.disabled=false;notice();lock();
    }
    function idle(){
      right.innerHTML=outline(kind.value,!!clip,native());
      const start=$('.lv-settings');
      if(clip){
        start.hidden=false;
        start.innerHTML=`<div class="lv-range">
          <label>开始时间（秒）<input data-lv-from type="number" min="0" step="0.01" value="0"></label>
          <label>结束时间（秒）<input data-lv-to type="number" min="0" step="0.01" value="${num(clip.duration)}"></label>
          ${btn('full','整段')}</div>
          <div class="lv-toolbar">${kind.value==='other'?'':btn('analyze','开始本机分析',true)}${btn('manual','手动选取四帧',kind.value==='other')}</div>
          <small>按原片秒数填写。建议从机位稳定时开始，保留动作前后各一秒。</small>`;
      }
      right.scrollTop=0;
      view();lock();
    }
    async function choose(picked){
      if(!picked||busy||!live())return;
      if(row()&&!window.confirm('换视频后会清除当前动作报告，是否继续？'))return;
      const next=video.cloneNode(false);
      next.removeAttribute('src');
      next.muted=true;
      await run('正在打开本机视频',async signal=>{
        const loaded=await C.open(picked,next,signal,update);
        if(!live()||signal.aborted){loaded.clear();guard(signal)}
        clip?.clear();
        video.replaceWith(next);video=next;
        video.addEventListener('timeupdate',onVideo);
        clip=loaded;
        reset();idle();
        return clip.converted?'已在本机转换为无声预览。':'已打开本机视频。';
      });
    }
    function range(){
      const start=$('[data-lv-from]').valueAsNumber,end=$('[data-lv-to]').valueAsNumber;
      if(!(start>=0&&end<=clip.duration+.01&&end-start>=.99))throw Error('请选择视频范围内至少一秒的片段。');
      return [start,Math.min(clip.duration,end)];
    }
    async function analyze(manual){
      await run('正在准备分析',async signal=>{
        const [from,to]=range();
        const frames=manual?Array.from({length:Math.ceil((to-from)*12)},(_,i)=>({time:from+i/12,people:[]})):
          await C.inspect(clip,kind.value,from,to,signal,update);
        guard(signal);
        const next=A.analyze(frames,clip.aspect,kind.value);
        next.range=[from,to];next.manualOnly=manual;
        const record=next.reps[0];
        if(record)await prepare(next,record,signal);
        guard(signal);
        invalidateGroup();result=next;idx=phase=0;setup=!manual&&introIssue(next);
        kind.disabled=true;
        if(!record){
          edit(true);
          return manual?'在原片中逐个标出四个时点。':'未识别出完整动作，可以手动选帧或调整片段。';
        }
        display();
        return '本机找到 '+result.reps.length+' 次动作'+(result.overflow?'，只保留前四十次。':'，请核对时点。');
      });
    }
    async function prepare(res,target,signal){
      if(saved.has(target))return;
      let limited=false;
      if(!target.refined){
        try{await C.refine(video,res,[target],signal,update)}
        catch(e){
          guard(signal);
          if(!res.manualOnly)throw e;
          limited=true;
        }
      }
      guard(signal);update('正在提取四张画面');
      const stills=await C.capture(video,A.report(res,target),signal);
      guard(signal);
      for(const s of stills){s.defaults=s.masks.length;s.history=[]}
      saved.set(target,{stills,limited,ai:null});
    }
    function view(){
      const r=row()&&!editing?current():null;
      const state=r?saved.get(row()):null;
      const picture=!!r&&!showVideo;
      control('choose').hidden=!!clip;
      control('replace').hidden=!clip;
      film.hidden=!clip||picture;photo.hidden=!picture;
      overlay.hidden=!picture;
      $('.lv-angles').hidden=true;
      $('.lv-mask-tools').hidden=true;
      tools.hidden=!r;
      steps.hidden=!clip||picture;
      for(const id of ['overlay','mask','undo'])control(id).hidden=!picture;
      control('view').textContent=picture?'查看原片':'回到关键帧';
      control('overlay').setAttribute('aria-pressed',String(points));
      control('mask').setAttribute('aria-pressed',String(!!mask));
      control('mask').textContent=mask?'结束遮挡':'加遮挡';
      if(!clip){
        caption.textContent='选好视频后，可指定分析的起止时间。';
        return;
      }
      video.pause();
      if(!picture){
        onVideo();
        caption.textContent=(clip.converted?'本机无声预览':'原片预览')+' · '+num(clip.duration)+' 秒'+(editing?' · 暂停后可标记时点':'');
        return;
      }
      const frame=r.stages[phase],still=state.stills[phase];
      const keys=R.metrics(r.kind).filter(k=>C.raysFor(frame.m,k));
      const active=keys.includes(angleKey)?angleKey:keys[0];
      const angles=$('.lv-angles');
      angles.hidden=!points||mask||!keys.length;
      angles.innerHTML=keys.map(k=>btn('angle',A.names[k]+' '+R.angle(frame.m[k]),false,
        'data-key="'+k+'" aria-pressed="'+(k===active)+'"')).join('');
      const canvas=C.render(still,frame,points&&!mask,active);
      $('.lv-mask-tools').hidden=!mask||!still.defaults;
      control('head').setAttribute('aria-pressed',String(mask==='head'));
      control('undo').disabled=!still.history.length;
      control('overlay').disabled=!!mask;
      photo.replaceChildren(canvas);
      photo.classList.toggle('lv-draw',!!mask);
      canvas.setAttribute('role','img');
      canvas.setAttribute('aria-label',frame.label+' · '+num(frame.time)+' 秒，裁切后的关键帧');
      overlay.firstElementChild.textContent=(groupView?'第 '+(idx+1)+' 次 · ':'')+frame.label;
      overlay.lastElementChild.textContent=num(frame.time)+' 秒';
      caption.textContent=mask==='head'?'请拖出能完整遮脸的新矩形。松开后替换原自动遮挡。':
        mask?'在图上拖出矩形，遮住人脸或其他隐私。':
        (points?(keys.length?'选择下方角度查看蓝色弧线。绿色为关节连线。':'本帧没有可直接标注的角度。'):'待发送画面不含关节标线。');
      each('[data-lv="frame"]').forEach((b,i)=>b.setAttribute('aria-pressed',String(phase===i)));
      each('[data-lv="set-frame"]').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.index===idx*4+phase)));
    }
    function drawer(r){
      return `<div class="lv-strip" role="group" aria-label="选择关键帧">${r.stages.map((s,i)=>`
        <button type="button" data-lv="frame" data-index="${i}" aria-pressed="${phase===i}">
          <span></span><b>${esc(s.label)}</b><small>${num(s.time)} 秒</small>
        </button>`).join('')}</div>`;
    }
    function measure(r){
      if(!r.track||r.track.uncertain)return '';
      return `<details class="lv-calibration"><summary>${diameter?'已标定片径 '+esc(diameter)+' 厘米':'标定杠铃片直径，换算米/秒'}</summary>
        <p>输入这段视频中近侧杠铃片的实际外径，应用到整段。仅适用于固定机位、原速播放且圆片近似正对镜头的画面。修改后将清除原有模型解读。</p>
        <div class="lv-toolbar"><label>外径（厘米） <input type="number" data-lv-diameter min="10" max="65" step="0.1" value="${diameter??''}"></label>
          ${btn('calibrate','应用',true)}${diameter?btn('clear-scale','取消标定'):''}</div></details>`;
    }
    function review(r,state){
      if(!native())return `<div class="lv-local"><b>本机测量</b><p>切换到桌面版个人空间，可在核对四帧后请对话模型解读姿势与机位。</p></div>`;
      return `<section class="lv-ai">
        <div class="lv-row"><b>${state.ai?'已解读这四帧':'逐帧看姿势与机位'}</b>${btn('ai',state.ai?'重新请 GPT 解读':'请 GPT 解读这一次',!canGroup())}</div>
        <p>通过本机 Codex 连接 OpenAI ChatGPT。先预览，确认后只发送上面四张裁切图和测量摘要，使用账号额度。不发原片、文件名、声音或日记。</p>
        <p>请逐帧检查脸部和路人，必要时加遮挡。标线不会随图发送。</p>
      </section>`;
    }
    function groupPrivacy(){
      return native()?'预览后确认一次，通过本机 Codex 向 OpenAI ChatGPT 发送整组 '+result.reps.length*4+
        ' 张裁切图和测量摘要，用于比较姿势和后程变化，可能使用账号额度。不发原片、声音、文件名或日记。请检查脸部和路人。':
        '先在本机对比各次角度和速率。桌面版个人空间可请对话模型复盘整组动作。';
    }
    function offerGroup(){
      if(result.overflow)return '<p class="lv-caution">次数超过四十，当前只保留部分动作。请缩短片段后再分析整组。</p>';
      if(!canGroup())return '';
      const main=groupAI?btn('set','查看整组指导',true):
        (native()?btn('set-ai','请 GPT 分析整组',true):'')+btn('set','整组对比',!native());
      return `<section class="ls-offer"><div class="lv-row"><b>共 ${result.reps.length} 次 · 每次 4 帧</b>
        <div class="lv-toolbar">${main}</div></div>
        <p>${groupAI?'已有整组复盘，可直接查看或导出。':groupPrivacy()}</p></section>`;
    }
    async function prepareGroup(signal){
      if(!canGroup())throw Error('需要同一组中至少两次完整动作。');
      // Load the landmark detector just once for the remaining repetitions.
      const pending=result.reps.filter(t=>!saved.has(t)&&!t.refined);
      if(pending.length&&!result.manualOnly){
        await C.refine(video,result,pending,signal,update);
        guard(signal);
      }
      for(const [n,target] of result.reps.entries()){
        guard(signal);
        if(saved.has(target))continue;
        update('正在准备第 '+(n+1)+' 次的画面',n/result.reps.length);
        await prepare(result,target,signal);
      }
      guard(signal);
      return groupItems();
    }
    function displayGroup(items){
      groupView=true;showVideo=false;mask=false;drag=null;editing=false;
      scope.value='brief';
      const title=A.templates[result.kind].name+' · 整组 '+items.length+' 次';
      const action=native()?btn('set-ai',groupAI?'重新分析整组':'请 GPT 分析整组',!groupAI):'';
      right.innerHTML=`<section class="ls-head"><div class="lv-row"><b>${title}</b>
        <div class="lv-toolbar">${action}${btn('single','查看单次')}</div></div>
        <p>${groupAI?'GPT 看图复盘。点图片或次数放大，选「查看单次」可校正时点和遮挡。':groupPrivacy()}</p>
        </section>${S.body(items,groupAI)}`;
      S.displayFrames(right,items);
      right.scrollTop=0;
      view();lock();
    }
    function openGroup(ask){
      if(ask&&!native())return notice('请从桌面版个人空间打开。',true);
      run('正在核对整组动作',async signal=>{
        const items=await prepareGroup(signal);
        displayGroup(items);
        if(!ask)return groupAI?'已读取本次整组复盘。':'已生成本机对比，未发送画面。';
        update('请在确认窗口核对整组 '+items.length*4+' 帧，确认后等待 GPT 解读');
        const payload=S.offer(items,setup);
        guard(signal);
        const id=crypto.randomUUID();
        requestId=id;
        try{
          const answer=await api().review_lift(payload,id);
          guard(signal);
          if(!answer?.setReport)throw Error(answer?.error||'未取得完整的整组报告，已保留本机对比。');
          S.verify(items,answer.setReport);
          groupAI=answer.setReport;
          const first=groupAI.focus[0].a;
          idx=first.rep-1;phase=first.stage-1;points=true;angleKey=null;
          displayGroup(items);
          return '整组 '+items.length+' 次已复盘，可复制或保存整组简报。';
        }finally{if(requestId===id)requestId=null}
      });
    }
    function display(){
      if(groupView&&scope.value==='brief')scope.value='one';
      groupView=false;
      editing=false;mask=false;showVideo=false;drag=null;
      const r=current(),state=saved.get(row());
      right.innerHTML=`<div class="lv-row lv-heading"><div><div class="lv-kicker">${A.templates[r.kind].name} · 动作报告</div>
        <h3>第 ${idx+1} 次 <small>/ 共 ${result.reps.length} 次</small></h3></div>
        <div class="lv-toolbar">${btn('prev','上一次',false,idx?'':'disabled')}${btn('next','下一次',false,idx+1<result.reps.length?'':'disabled')}</div></div>
        <div class="lv-picks">${result.reps.map((p,i)=>`<button type="button" data-lv="rep" data-index="${i}" aria-pressed="${idx===i}">${i+1} · ${num(p.times[3]-(p.rise??p.times[1]))} 秒${saved.get(p)?.ai?' ✓':''}</button>`).join('')}</div>
        ${offerGroup()}
        ${R.coach(state.ai)}
        ${R.numbers(r)}${drawer(r)}
        <div class="lv-row lv-extra"><small>${R.labels[r.source]}${r.manual?' · 手动校正':''}</small>
          <div class="lv-toolbar">${btn('edit','校正时点')}${btn('add','补选一次')}${btn('again','重新分析')}</div>
        </div>
        ${btn('camera','拍摄问题与改拍建议 ↓',false,'aria-label="跳到本次拍摄问题和下次怎么拍"')}
        ${state.limited?'<p class="lv-caution">未载入姿态模型。仅保留手动时间和所选画面。</p>':''}
        ${review(r,state)}
        ${measure(r)}
        ${R.table(r)}
        <p class="lv-dim lv-table-note">躯干和小腿以竖直为 0°。未测表示画面证据不足。带「约」的方向依赖受挡髋点的估计。</p>
        ${R.chart(r)}
        <div class="lv-observe">${R.observations(r).map(p=>'<p>'+esc(p)+'</p>').join('')}</div>
        <h3>逐帧复盘</h3><div class="lv-notes">${R.stageNotes(r,state.ai)}</div>
        ${R.cameraHtml(r,setup,state.ai)}
        <details class="lv-methods"><summary>测量口径与限制</summary><p>${R.methods}</p><p>${R.velocity}</p><p>${R.limit}</p></details>`;
      each('[data-lv="frame"] span').forEach((e,i)=>e.append(C.render(state.stills[i],r.stages[i],true)));
      right.scrollTop=0;
      const active=$('.lv-picks [aria-pressed="true"]');
      if(active)active.parentElement.scrollLeft=Math.max(0,active.offsetLeft-active.parentElement.offsetLeft-15);
      view();lock();
    }
    async function select(i){
      const target=result?.reps[i];
      if(!target||i===idx)return;
      await run('正在准备关键帧',async signal=>{
        await prepare(result,target,signal);
        guard(signal);idx=i;phase=0;display();
      });
    }
    function edit(add){
      const range=result.range;
      if(add&&result.reps.length>=40)return notice('一次最多保留四十次动作，可缩短分析片段。',true);
      editing=add?'add':'edit';showVideo=true;mask=false;
      const times=add?[]:row().times;
      const labels=[...A.templates[result.kind].phases];
      if(result.kind==='deadlift')labels[2]='提拉中段';
      const compact=add&&!row();
      right.innerHTML=`<div class="lv-kicker">${A.templates[result.kind].name} · ${num(range[0])} 至 ${num(range[1])} 秒</div>
        <h3 class="lv-title">${add?'选取四个时点':'校正第 '+(idx+1)+' 次'}</h3>
        <p class="lv-dim">播放或拖动原片，暂停后按顺序标记。也可以直接填写原片秒数。${add?'':'保存后会重取这四张图，清除本次额外遮挡与模型解读。'}</p>
        <div class="lv-editor">${labels.map((s,i)=>`<div><label>${i+1}　${s} <input data-lv-time="${i}" type="number" min="0" step="0.001" value="${times[i]===undefined?'':num(times[i],3)}" placeholder="秒"></label>
          ${btn('capture-time','用当前位置',false,'data-index="'+i+'"')}${btn('seek','查看',false,'data-index="'+i+'"')}</div>`).join('')}</div>
        ${result.kind==='deadlift'?'<label class="lv-cross"><input type="checkbox" data-lv-cross '+(!add&&row().crossing?'checked':'')+'> 已核对第三帧在过膝附近，看不清时可保留「提拉中段」。</label>':''}
        <div class="lv-toolbar">${btn('apply','生成这次报告',true)}${btn('cancel-edit',compact?'返回选片':'取消')}${!add?btn('remove','移除这一次'):''}</div>
        <p class="lv-dim">只修改本次视频分析，训练记录保持不变。</p>`;
      video.pause();
      video.currentTime=times[0]??(row()?Math.min(row().times[3]+.4,range[1]):range[0]);
      right.scrollTop=0;
      view();lock();
    }
    function apply(){
      run('正在核对时点',async signal=>{
        const added=editing==='add';
        const times=each('[data-lv-time]').map(el=>el.valueAsNumber);
        if(times.some(t=>t<result.range[0]-.001||t>result.range[1]+.001||t>=clip.duration))
          throw Error('时点必须在选取的片段内，最后一帧需早于原片结束。');
        const replacement=A.revise(result,added?-1:idx,times,$('[data-lv-cross]')?.checked);
        if(groupAI&&!window.confirm('修改时点或次数后需要重新解读整组。是否继续？'))return '已保留整组解读。';
        await prepare(result,replacement,signal);
        guard(signal);
        invalidateGroup();
        if(!added){saved.delete(row());result.reps.splice(idx,1)}
        result.reps.push(replacement);
        result.reps.sort((a,b)=>a.times[1]-b.times[1]);
        idx=result.reps.indexOf(replacement);phase=0;display();
        return '已按新时点生成报告，请检查四张画面。';
      });
    }
    function remove(){
      if(!window.confirm('移除这次动作及其解读'+(groupAI?'，并清除整组解读':'')+'？原片与训练记录保留。'))return;
      run('正在更新动作次数',async signal=>{
        const next=result.reps[idx+1]||result.reps[idx-1];
        if(next)await prepare(result,next,signal);
        guard(signal);
        invalidateGroup();
        saved.delete(row());result.reps.splice(idx,1);
        idx=Math.max(0,Math.min(idx,result.reps.length-1));phase=0;
        if(row())display();else edit(true);
        return '已移除此段。';
      });
    }
    function calibrate(clear){
      const next=clear?null:$('[data-lv-diameter]').valueAsNumber;
      if(!clear&&!(next>=10&&next<=65))return notice('请填写 10 到 65 厘米之间的实际外径。',true);
      if(next===diameter)return;
      if((groupAI||[...saved.values()].some(v=>v.ai))&&!window.confirm('更改片径会清除本段视频已有的模型解读。是否继续？'))return;
      invalidateGroup();
      diameter=next;
      for(const state of saved.values())state.ai=null;
      display();notice(clear?'已恢复相对速度。':'已按片径重新计算速度。');
    }
    function ask(){
      if(!native())return notice('请从桌面版个人空间打开。',true);
      const state=saved.get(row());
      run('请在确认窗口核对四帧，确认后等待 GPT 解读',async signal=>{
        const request=R.offer(current(),state.stills,setup);
        guard(signal);
        const id=crypto.randomUUID();
        requestId=id;
        try{
          const answer=await api().review_lift(request,id);
          guard(signal);
          if(!answer?.report)throw Error(answer?.error||'未能取得完整报告，已保留本机测量。');
          state.ai=answer.report;
          display();
          $('.lv-coach')?.scrollIntoView({block:'nearest'});
          return '已增加本次 GPT 姿势和机位复盘。';
        }finally{if(requestId===id)requestId=null}
      });
    }
    function point(e,c){
      const b=c.getBoundingClientRect();
      return [Math.max(0,Math.min(c.width,(e.clientX-b.x)*c.width/b.width)),Math.max(0,Math.min(c.height,(e.clientY-b.y)*c.height/b.height))];
    }
    function redrawMask(rect=null){
      const state=saved.get(row()),still=state.stills[phase];
      if((state.ai||groupAI)&&!window.confirm('改变画面会清除这一次及整组的模型解读。是否继续？')){view();return}
      if(!rect){
        if(!still.history.length)return;
        still.masks=still.history.pop();
      }else{
        if(still.history.length>=40){view();notice('每帧最多调整四十次，请先撤销部分操作。',true);return}
        still.history.push(still.masks.slice());
        if(mask==='head'&&still.defaults){still.masks[0]=rect;mask=true}
        else still.masks.push(rect);
      }
      state.ai=null;invalidateGroup();
      const keep=mask,top=right.scrollTop;
      display();mask=keep;view();right.scrollTop=top;
      notice('已更新第 '+(phase+1)+' 张画面的遮挡。');
    }
    photo.onpointerdown=e=>{
      if(!mask||busy||e.target.tagName!=='CANVAS'||e.button!==0||!e.isPrimary)return;
      const canvas=e.target;
      canvas.setPointerCapture(e.pointerId);
      drag={id:e.pointerId,canvas,start:point(e,canvas),copy:canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height)};
    };
    photo.onpointermove=e=>{
      if(!drag||drag.id!==e.pointerId)return;
      const {canvas,start,copy}=drag,g=canvas.getContext('2d'),end=point(e,canvas);
      g.putImageData(copy,0,0);g.fillStyle='#242825cc';g.fillRect(...start,end[0]-start[0],end[1]-start[1]);
    };
    photo.onpointercancel=()=>{drag=null;view()};
    photo.onpointerup=e=>{
      if(!drag||drag.id!==e.pointerId)return;
      const {canvas,start}=drag,end=point(e,canvas);
      drag=null;
      if(Math.abs(end[0]-start[0])<3||Math.abs(end[1]-start[1])<3){view();return}
      redrawMask([Math.min(start[0],end[0]),Math.min(start[1],end[1]),Math.max(start[0],end[0]),Math.max(start[1],end[1])]);
    };
    function output(withImages){
      const brief=scope.value==='brief',all=scope.value==='all'||brief;
      run('正在整理本机报告',async signal=>{
        if(brief)await prepareGroup(signal);
        const chosen=all?result.reps:[row()],items=[];
        for(const [n,target] of chosen.entries()){
          update('正在整理第 '+(n+1)+' 次',n/chosen.length);
          await prepare(result,target,signal);guard(signal);
          const {stills,ai}=saved.get(target),report=current(target);
          const images=withImages?stills.map((s,i)=>{
            const stage=report.stages[i],key=R.metrics(report.kind).find(k=>C.raysFor(stage.m,k));
            return C.render(s,stage,true,key).toDataURL('image/jpeg',.93);
          }):null;
          items.push({report,index:result.reps.indexOf(target),images,ai});
        }
        guard(signal);
        if(withImages){
          if(all&&items.length>1&&!window.confirm('此报告将保存 '+(items.length*4)+' 张裁切图，自动遮挡可能遗漏路人。请在分享前核查所有图片。继续保存到本机？'))
            return '已取消保存。';
          const content=brief?S.documentHtml(items,groupAI):R.documentHtml(items,setup);
          const url=URL.createObjectURL(new Blob([content],{type:'text/html;charset=utf-8'}));
          const link=document.createElement('a');
          link.href=url;
          link.download='步时-'+A.templates[result.kind].name+(brief?'整组简报-':'动作报告-')+(all?'共'+items.length+'次':'第'+(idx+1)+'次')+'.html';
          root.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),45000);
          return '已请求保存图文报告，请核对文件位置。';
        }
        const text=brief?S.text(items,groupAI):R.reportText(items,setup);
        try{await navigator.clipboard.writeText(text);return '已复制 '+items.length+' 次动作的文字报告。'}
        catch{
          guard(signal);
          const child=window.ByTimeFeatures.layer('复制报告','选中文字后复制',
            '<label class="fx-field">动作报告<textarea rows="14" readonly></textarea></label>',modal);
          const field=child.body.querySelector('textarea');
          field.value=text;field.select();
        }
      });
    }
    function dispatch(id,i){
      if(!live())return;
      if(id==='stop'){stop();notice('正在停止…');return}
      if(busy)return;
      notice();
      switch(id){
        case 'choose':case 'replace':file.click();break;
        case 'full':$('[data-lv-from]').value='0';$('[data-lv-to]').value=num(clip.duration);break;
        case 'analyze':case 'manual':analyze(id==='manual');break;
        case 'set':case 'set-ai':openGroup(id==='set-ai');break;
        case 'single':display();break;
        case 'set-frame':
          if(!groupView||!Number.isInteger(i)||i<0||i>=result.reps.length*4)break;
          idx=Math.floor(i/4);phase=i%4;mask=false;angleKey=null;showVideo=false;
          view();
          if(window.matchMedia('(max-width:765px)').matches)$('.lv-monitor').scrollIntoView({block:'nearest'});
          break;
        case 'rep':select(i);break;
        case 'prev':case 'next':select(idx+(id==='prev'?-1:1));break;
        case 'frame':phase=i;mask=false;showVideo=false;view();break;
        case 'view':
          showVideo=!showVideo;mask=false;
          if(showVideo)video.currentTime=row().times[phase];
          view();break;
        case 'overlay':points=!points;view();break;
        case 'mask':mask=!mask;view();break;
        case 'head':mask=mask==='head'?true:'head';view();break;
        case 'undo':redrawMask();break;
        case 'camera':$('.lv-camera').scrollIntoView({block:'start'});break;
        case 'again':
          if(!window.confirm('重新分析会清除这段视频的校正和解读，是否继续？'))break;
          reset();idle();break;
        case 'edit':case 'add':edit(id==='add');break;
        case 'cancel-edit':if(row())display();else{reset();idle()}break;
        case 'apply':apply();break;
        case 'remove':remove();break;
        case 'capture-time':
          video.pause();
          $('[data-lv-time="'+i+'"]').value=num(video.currentTime,3);break;
        case 'seek':{
          const time=$('[data-lv-time="'+i+'"]').valueAsNumber;
          if(!(time>=0&&time<clip.duration)){notice('先填入视频范围内的秒数。',true);break}
          video.pause();video.currentTime=time;break;
        }
        case 'back':case 'forward':
          video.pause();video.currentTime=Math.max(0,Math.min(clip.duration-.001,video.currentTime+(id==='back'?-1:1)/30));break;
        case 'calibrate':case 'clear-scale':calibrate(id==='clear-scale');break;
        case 'ai':ask();break;
        case 'save':case 'copy':output(id==='save');break;
      }
    }
    root.addEventListener('click',e=>{
      const button=e.target.closest('button[data-lv]');
      if(button?.dataset.lv==='angle'&&!busy){angleKey=button.dataset.key;view();return}
      if(button&&!button.disabled&&!button.hidden)dispatch(button.dataset.lv,Number(button.dataset.index));
    });
    kind.onchange=idle;
    file.onchange=()=>{const picked=file.files[0];file.value='';choose(picked)};
    for(const type of ['dragover','dragleave','drop'])modal.dialog.addEventListener(type,e=>{
      e.preventDefault();
      if(busy)return;
      $('.lv-monitor').classList.toggle('lv-over',type==='dragover');
      if(type==='drop'){
        if(e.dataTransfer.files.length!==1)return notice('请一次只拖入一段训练视频。',true);
        choose(e.dataTransfer.files[0]);
      }
    });
    idle();
  }
  window.ByTimeLiftVideo=Object.freeze({open});
})();
