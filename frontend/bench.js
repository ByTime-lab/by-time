// Local bench review. Wrist height is a proxy for bar travel, never a contact detector.
(() => {
  'use strict';
  const round = n => Math.round(n * 100) / 100;
  const sec = n => round(n).toFixed(2);
  const median = list => [...list].sort((a,b) => a-b)[Math.floor(list.length/2)];
  const visible = p => p && Number.isFinite(p.x) && Number.isFinite(p.y) &&
    (p.visibility ?? 1) >= .5 && (p.presence ?? 1) >= .5 && p.x>=0 && p.x<=1 && p.y>=0 && p.y<=1;
  function arm(sample, aspect, side) {
    if (sample.people?.length !== 1) return null;
    const pose = sample.people[0];
    const [s,e,w,h] = [11,13,15,23].map(i => pose[i+side]);
    if (![s,e,w].every(visible)) return null;
    // A clearly upright torso belongs to a different movement.
    if (visible(h) && Math.abs(s.y-h.y) > Math.abs(s.x-h.x)*aspect*.78) return null;
    const distance=(a,b)=>Math.hypot((a.x-b.x)*aspect,a.y-b.y);
    const upper=distance(s,e), fore=distance(e,w), reach=distance(s,w);
    // From a diagonal view the upper arm can align with the lens at the bottom.
    // Retain the visible wrist through this interval. Never infer flexion from it.
    if (fore<.025 || w.y>e.y+.03 || upper+fore<.07) return null;
    const cos=(upper**2+fore**2-reach**2)/(2*upper*fore);
    return {time:sample.time, length:upper+fore, height:s.y-w.y,
      angle:upper<.025 ? null : Math.acos(Math.max(-1, Math.min(1, cos)))*180/Math.PI,
      quality:Math.min(...[s,e,w].map(p=>p.visibility??1)), torso:visible(h)};
  }
  function segment(points, reps) {
    if (points.length<8) return;
    const a=points.map((p,i)=>({...p, y:i && i<points.length-1 ?
      median([points[i-1].y,p.y,points[i+1].y]) : p.y}));
    const top=p=>p.y>=.73 && p.angle>=140;
    let start=-1, low=-1, finish=-1;
    function close() {
      if (finish<0 || low<=start || a[start].y-a[low].y<.26 || a[finish].y-a[low].y<.23 ||
          a[low].y>.68 || !a.slice(start,finish).some(p=>p.angle!=null&&p.angle<=132)) return;
      // Trim idle time at lockout. Preserve a distinct hold only when multiple frames agree.
      let i=start, j=finish, b=low, r=low;
      while(i+1<low && a[i+1].y>=a[start].y-.035)i++;
      while(j-1>low && a[j-1].y>=a[finish].y-.035)j--;
      while(b-1>i && a[b-1].y<=a[low].y+.018)b--;
      while(r+1<j && a[r+1].y<=a[low].y+.018)r++;
      const hold=a[r].time-a[b].time>=.23;
      if(!hold)b=r=low;
      if(a[b].time-a[i].time<.15 || a[j].time-a[r].time<.15 || a[j].time-a[i].time>18)return;
      const row={start:round(a[i].time),bottom:round(a[b].time),end:round(a[j].time)};
      if(hold)row.rise=round(a[r].time);
      if(!reps.length || reps.at(-1).end<=row.start)reps.push(row);
    }
    for(let i=0;i<a.length;i++){
      const p=a[i];
      if(start<0){if(top(p))start=i;continue}
      if(finish>=0){
        if(top(p) && p.y>=a[finish].y)finish=i;
        if(a[finish].y-p.y>.095){
          close();
          start=finish;low=i;finish=-1;
        }
        continue;
      }
      if(low<0){
        if(top(p)&&p.y>=a[start].y)start=i;
        else if(a[start].y-p.y>.095)low=i;
        continue;
      }
      if(p.y<a[low].y)low=i;
      if(top(p) && p.y>=a[start].y-.135 && p.y-a[low].y>=.23)finish=i;
      else if(top(p) && (p.y>=a[start].y-.03 || p.time-a[start].time>18)){start=i;low=-1}
    }
    close();
  }
  function analyzeSamples(samples, aspect=1) {
    const fail=reason=>({reps:[],reason});
    if(samples.some(s=>s.people?.length>1) && samples.filter(s=>s.people?.length>1).length>=samples.length*.12)return fail('multiple');
    const sides=[0,1].map(side=>samples.map(s=>arm(s,aspect,side)).filter(Boolean));
    // Never switch sides during a rep or interpolate across long occlusions.
    const score=a=>a.reduce((n,p)=>n+p.quality+(p.torso ? .15 : 0),0);
    const points=score(sides[0])>=score(sides[1])?sides[0]:sides[1];
    if(points.length<Math.max(8,samples.length*.55) || !points.some(p=>p.torso))return fail('unreadable');
    const lengths=points.filter(p=>p.angle>140).map(p=>p.length);
    if(lengths.length<2)return fail('partial');
    const scale=lengths.sort((a,b)=>a-b)[Math.floor(lengths.length*.75)], reps=[];
    let chunk=[];
    for(const p of points){
      if(p.length<scale*.31 || p.length>scale*1.55)continue;
      if(chunk.length && p.time-chunk.at(-1).time>.21){segment(chunk,reps);chunk=[]}
      chunk.push({...p,y:p.height/scale});
    }
    segment(chunk,reps);
    return reps.length ? {reps:reps.slice(0,40),partial:reps.length>40||points.length<samples.length*.85} : fail('partial');
  }
  function valid(row,duration,after=0){
    return [row.start,row.bottom,row.rise??row.bottom,row.end].every(Number.isFinite) &&
      after<=row.start && row.start<row.bottom && row.bottom<=(row.rise??row.bottom) &&
      (row.rise??row.bottom)<row.end && row.end<=duration+.0001;
  }
  function times(r){
    return [round(r.bottom-r.start),r.rise==null?null:round(r.rise-r.bottom),round(r.end-(r.rise??r.bottom))];
  }
  const phases=['下放','停顿','推起'];
  const stamps=[['start','开始下放'],['bottom','最低点'],['rise','推起（可空）'],['end','结束']];
  const points=(r,i,tools)=>stamps.filter(([k])=>r[k]!=null).map(([key,label])=>{
    const attr=tools?'data-br-at':'data-rv-at';
    const phase=key==='rise'?'推起':key==='start'?'下放':label;
    return '<button type="button" '+attr+'="'+r[key]+'" '+(tools&&key==='bottom'?'data-br-seek="'+i+'" ':'')+
      'aria-label="回看第 '+(i+1)+' 次'+phase+' '+sec(r[key])+' 秒"><span>'+phase+'</span><span>'+sec(r[key])+' 秒</span></button>';
  }).join('');
  // Compare exact bytes, including the last partial block. Keep memory bounded for
  // 200 MB videos. The per-review id prevents a reusable identifier across clips.
  async function fileProof(file,id,active=()=>true){
    const chunk=4*1024*1024;
    const header=new TextEncoder().encode('bytime-film/1:'+id+':'+file.size+':');
    const parts=new Uint8Array(header.length+Math.ceil(file.size/chunk)*32);
    parts.set(header);
    for(let start=0;start<file.size;start+=chunk){
      if(!active())throw Error('已切换视频。');
      const bytes=await file.slice(start,start+chunk).arrayBuffer();
      const block=await crypto.subtle.digest('SHA-256',bytes);
      parts.set(new Uint8Array(block),header.length+start/chunk*32);
    }
    const hash=await crypto.subtle.digest('SHA-256',parts);
    if(!active())throw Error('已切换视频。');
    return Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,'0')).join('');
  }
  function repCard(r,i,tools=true){
    const values=times(r);
    const segments=values[1]==null?
      '<div class="br-times br-unsplit"><span>下放 '+sec(values[0])+' 秒</span><span>最低点至结束 '+sec(values[2])+' 秒，可能含停留</span></div>':
      '<div class="br-times">'+values.map((v,k)=>'<span>'+phases[k]+' '+sec(v)+' 秒</span>').join('')+'</div>';
    return '<div class="br-rep"><div class="br-row"><b>第 '+(i+1)+' 次</b>'+
      (tools?'<button data-br-play="'+i+'" aria-label="半速回放第 '+(i+1)+' 次">半速回放</button>':'')+'</div>'+
      '<div class="br-points">'+points(r,i,tools)+'</div>'+
      '<div class="br-bar" aria-hidden="true">'+values.map((v,k)=>v?'<i style="flex:'+v+'" class="br-seg-'+k+'"></i>':'').join('')+'</div>'+
      segments+'</div>';
  }

  const escapeText = s => String(s).replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const teach = '<details class="br-teach"><summary>怎么看这组卧推</summary>'+
    '<p><b>下放</b>　看手腕从最高处开始下降。侧面拍摄时，让肩、肘、手腕和髋部都入镜。</p>'+
    '<p><b>最低点</b>　逐帧看手腕转向。杠铃是否触胸要看原画面。确实停住了，再标出推起起点。</p>'+
    '<p><b>画面范围</b>　看不到脚部时无法核对脚位。单段视频也不能确定负重、主观强度或当天总组数。</p>'+
    '<p><b>推起</b>　回放到手腕回到高位。对照第一和最后一次的用时，排除剪辑和遮挡的影响。</p></details>';
  const hints={multiple:'画面出现多人，请裁出单人片段，或手动标点。',unreadable:'手腕、肘或躯干不清楚。请换侧面机位，或手动标点。',partial:'没有看清完整的下放和推起。可以按原片手动标点。'};
  function open(ctx, date, saved=null, {revision,at}={}){
    const imported=!!saved;
    const dateValue = date && date<=ctx.state.today?date:ctx.state.today;
    const m=window.ByTimeFeatures.layer(imported?saved.name+'回放':'卧推逐次分析','动作视频',
      '<div class="br-layout"><div class="br-left"><div class="br-row"><label class="fx-file">选择本机视频<input type="file" accept="video/*" data-br-file aria-label="选择本机视频"></label>'+
      '<input type="date" data-br-day aria-label="训练日期" required max="'+ctx.state.today+'" value="'+dateValue+'" '+(imported?'readonly':'')+'></div>'+
      '<video controls muted playsinline preload="metadata" data-br-video hidden></video>'+
      '<div data-br-controls hidden><div class="br-row"><button data-br-skip="-0.04" aria-label="后退零点零四秒">−0.04 秒</button>'+
      '<output data-br-clock>0.00 秒</output><button data-br-skip="0.04" aria-label="前进零点零四秒">＋0.04 秒</button>'+
      '<button data-br-half aria-pressed="false">半速播放</button></div></div>'+
      '<p class="br-sub" role="status" data-br-status>'+(imported?'请选择同一段原片，核对片长和最低点。':'单人侧面原速视频，最长 60 秒。原片只在本机播放。')+'</p>'+
      '<button type="button" data-br-confirm hidden>已核对，这是对应原片</button>'+
      '<div data-br-analyze hidden><div class="br-row"><button class="fx-btn fx-primary" data-br-auto>自动拆解</button><button data-br-add>手动标点</button></div><progress max="1" value="0" hidden></progress></div>'+
      '<div data-br-edit hidden></div>'+(!imported||saved.name.includes('卧推')?teach:'')+
      (!imported?'<button class="br-link" data-br-squat>切换到深蹲分析</button>':'')+'</div>'+
      '<section class="br-right"><div class="br-row"><h3>逐次回看</h3><strong data-br-count>0 次</strong></div>'+
      '<div data-br-list></div><div data-br-savebox hidden>'+
      '<div class="br-row br-evidence"><label>画面<select data-br-angle><option value="limited">看不清或不确定</option>'+
      '<option value="side">侧面清晰</option><option value="diagonal">斜侧面清晰</option></select></label>'+
      '<label>重点回看<select data-br-focus></select></label></div>'+
      '<div class="br-row"><button data-br-targets>关联训练组</button><span class="br-sub" data-br-target-note role="status"></span></div>'+
      '<div data-br-picker hidden><select data-br-target aria-label="对应的卧推记录"></select><p class="br-sub" data-br-selected></p></div>'+
      '<p class="br-sub">时间点和原片核对信息仅存本机，不增加训练量。</p>'+
      '<button class="fx-btn fx-primary" data-br-save>确认保存到当天</button></div></section></div>');
    m.dialog.classList.add('br-dialog');
    const q=key=>m.body.querySelector('[data-br-'+key+']'), v=q('video'), progress=m.body.querySelector('progress');
    let abort, url, clipEnd, frame, loaded=false, verified=false, editing=-1, rows=saved?.reps?.map(x=>({...x}))||[];
    let token=crypto.randomUUID(), sample=saved?.sampleSeconds??.04;
    let original, method='manual', partial=false, choices, request=0;
    const active=()=>m.dialog.isConnected&&ctx.isCurrent?.()!==false;
    const updatePrompt=!imported&&ctx.mode==='personal'&&window.ByTimeReviewAssistant?.localPrompt(
      m.body.querySelector('.br-right'),'动作视频',()=>({
        date:q('day').value,
        text:loaded&&rows.length?'平板卧推，片长 '+sec(v.duration)+' 秒，'+
          (method==='manual'?'手动标点。':(method==='auto'?'手腕轨迹估算':'自动估算后手动调整')+'，取样间隔约 '+sec(sample)+' 秒。')+
          q('angle').selectedOptions[0].textContent+'，'+(partial?'部分画面未计入。':'')+
          rows.map((r,i)=>'第 '+(i+1)+' 次，下放 '+sec(r.start)+' 秒，最低点 '+sec(r.bottom)+' 秒'+
            (r.rise!=null?'，推起 '+sec(r.rise)+' 秒':'')+'，结束 '+sec(r.end)+' 秒').join('。'):'尚无已核对时间点'
      }));
    if(updatePrompt)q('day').addEventListener('change',updatePrompt);
    if(updatePrompt)q('angle').addEventListener('change',updatePrompt);
    const status=t=>q('status').textContent=t;
    const stop=()=>{clipEnd=null;cancelAnimationFrame(frame);v.pause()};
    function destroy(){
      abort?.abort();stop();loaded=false;verified=false;
      original=null;
      v.removeAttribute('src');v.load();
      if(url)URL.revokeObjectURL(url);
      url=null;
    }
    m.dialog.addEventListener('close',destroy,{once:true});
    function tick(){
      q('clock').textContent=sec(v.currentTime)+' 秒';
      if(clipEnd!=null && v.currentTime>=clipEnd){const at=clipEnd;stop();v.currentTime=at}
    }
    function follow(){tick();if(!v.paused)frame=requestAnimationFrame(follow)}
    v.ontimeupdate=tick;
    v.onplay=()=>{cancelAnimationFrame(frame);follow()};
    v.onpause=()=>{if(v.paused){cancelAnimationFrame(frame);clipEnd=null}};
    function jump(t){
      if(!loaded||abort)return;
      stop();v.currentTime=Math.max(0,Math.min(v.duration,t));tick();
    }
    function half(on){
      v.playbackRate=on ? .5 : 1;
      q('half').setAttribute('aria-pressed',String(on));
      q('half').textContent=on?'恢复原速':'半速播放';
    }
    function draw(){
      if(updatePrompt)updatePrompt();
      q('count').textContent=rows.length?rows.length+' 次':imported?'无完整次数':'待标点';
      q('list').innerHTML=rows.map((r,i)=>'<div class="br-block">'+repCard(r,i)+
        (!imported?'<div class="br-edit-links"><button data-br-modify="'+i+'">调整标点</button><button data-br-drop="'+i+'">删除</button></div>':'')+'</div>').join('')+
        (saved?.marks||[]).map(mark=>'<div class="br-mark"><button data-br-at="'+mark.at+'">'+sec(mark.at)+' 秒　'+escapeText(mark.label)+'</button><p>'+escapeText(mark.observation)+'</p>'+(mark.cue?'<p>'+escapeText(mark.cue)+'</p>':'')+'</div>').join('')+
        (!rows.length&&!saved?.marks?.length?'<p class="br-sub">'+(imported?'没有可回看的时间点。':'选择视频后可自动拆解，也能逐个标记时间点。')+'</p>':'');
      q('confirm').hidden=!imported||!loaded||verified;
      q('list').querySelectorAll('button').forEach(b=>b.disabled=!loaded||!!abort||(imported&&!verified));
      q('savebox').hidden=imported||!loaded||ctx.mode!=='personal'||!rows.length||!!abort||!q('edit').hidden;
      if(q('focus').options.length!==rows.length){
        q('focus').replaceChildren(...rows.map((_,i)=>new Option('第 '+(i+1)+' 次',String(i+1))));
        q('focus').value=String(rows.length);
      }
      q('add').disabled=!!abort||rows.length>=40;
      q('analyze').hidden=imported||!loaded||!q('edit').hidden;
      q('controls').hidden=!loaded||!!abort;
    }
    function closeEditor(){q('edit').hidden=true;q('edit').innerHTML='';draw()}
    function editor(index){
      stop();m.error('');editing=index;
      const r=rows[index]||{};
      const el=q('edit');el.hidden=false;
      el.innerHTML='<p>暂停画面后，点击「取当前」标记秒数。</p>'+stamps.map(([k,n])=>'<label class="br-row">'+n+
        '<input type="number" min="0" step="0.01" max="'+v.duration+'" value="'+(r[k]??'')+'" aria-label="'+n+'秒数" data-br-val="'+k+'">'+
        '<button data-br-stamp="'+k+'">取当前</button></label>').join('')+
        '<div class="br-row"><button data-br-abandon>取消</button><button class="fx-btn fx-primary" data-br-keep>确认这次</button></div>';
      draw();
    }
    function keep(){
      const r={};
      for(const [k] of stamps){
        const t=m.body.querySelector('[data-br-val="'+k+'"]').value;
        if(k==='rise'&&!t)continue;
        r[k]=t?round(Number(t)):NaN;
      }
      const next=rows.filter((_,i)=>i!==editing).concat(r).sort((a,b)=>a.start-b.start);
      if(!next.every((x,i)=>valid(x,v.duration,next[i-1]?.end)))return m.error('请核对先后顺序和片长，各次不能重叠。');
      if(method==='auto')method='adjusted';
      rows=next;token=crypto.randomUUID();closeEditor();q('focus').value=String(next.indexOf(r)+1);
      status('已标出 '+rows.length+' 次，保存前可逐次回放。');
    }
    q('file').onchange=()=>{
      const f=q('file').files[0];if(!f)return;
      q('file').value='';m.error('');
      if(!f.type.startsWith('video/')||!f.size||f.size>200*1024*1024)return m.error('请选择不超过 200 兆的视频文件。');
      destroy();original=f;
      if(!imported){
        rows=[];method='manual';sample=.04;partial=false;
        q('angle').value='limited';clearTargets();
      }
      token=crypto.randomUUID();closeEditor();v.hidden=false;status('读取本机视频…');
      const active=url=URL.createObjectURL(f);
      const checkDuration=()=>{
        if(url!==active||v.currentSrc!==active)return;
        const duration=v.duration;
        if(!Number.isFinite(duration)||duration<=0||!v.videoWidth||(!imported&&duration>60.01)||
           (imported&&(Math.abs(duration-saved.duration)>.5||rows.some(r=>r.end>duration+.01)||
             saved.marks.some(mark=>mark.at>duration+.01)))){
          destroy();v.hidden=true;draw();
          status(imported?'片长不符，请选择对应的原片。':'请选用 60 秒以内的原速片段。');return;
        }
        loaded=true;half(false);draw();
        status('片长 '+sec(duration)+' 秒。'+(imported?(saved.localMatch?'核对画面后，将在本机比对原片。':
          '没有原片核对信息，片长接近也可能是不同视频，请对照画面。'):'只分析手腕和手臂轨迹，最低点不代表触胸。'));
      };
      v.onloadedmetadata=()=>{
        if(v.duration!==Infinity){checkDuration();return}
        const finish=()=>{
          clearTimeout(timeout);v.removeEventListener('seeked',finish);
          if(url!==active)return;
          v.currentTime=0;checkDuration();
        };
        const timeout=setTimeout(finish,3500);
        v.addEventListener('seeked',finish,{once:true});
        v.currentTime=imported?saved.duration+1:61;
      };
      v.onerror=()=>{if(url===active&&v.error){destroy();v.hidden=true;draw();status('无法播放，请换用浏览器支持的视频。')}};
      v.src=url;
    };
    q('auto').onclick=async()=>{
      if(abort){abort.abort();return}
      if(!loaded)return;
      if(rows.length&&!window.confirm('重新分析将替换当前窗口里的标点。继续吗？'))return;
      stop();m.error('');const controller=abort=new AbortController();
      progress.hidden=false;progress.value=0;q('file').disabled=true;v.controls=false;
      q('auto').textContent='取消拆解';status('正在本机逐帧读取…');draw();
      try{
        const result=await window.ByTimeSquat.inspectVideo(v,n=>{progress.value=n},controller.signal,analyzeSamples);
        if(controller.signal.aborted)return;
        if(result.reason){status(hints[result.reason]);return}
        rows=result.reps;sample=1/window.ByTimeSquat.sampleRate;token=crypto.randomUUID();
        method='auto';partial=!!result.partial;q('focus').replaceChildren();
        status('手腕轨迹估算，每秒取样 '+window.ByTimeSquat.sampleRate+' 帧。'+(result.partial?'部分画面未计入。':'')+'请核对最低点。');
      }catch(err){status(controller.signal.aborted?'已取消拆解。':'未能完成本机识别，可按原片手动标点。')}
      finally{
        abort=null;progress.hidden=true;q('file').disabled=false;v.controls=true;q('auto').textContent='自动拆解';
        if(m.dialog.isConnected){draw();jump(rows[0]?.bottom??0)}
      }
    };

    function clearTargets(){
      request++;
      choices=null;
      q('target').replaceChildren();
      q('picker').hidden=true;
      q('targets').disabled=false;
      q('targets').textContent='关联训练组';
      q('target-note').textContent='';
      q('selected').textContent='';
    }
    q('day').oninput=clearTargets;
    q('target').onchange=()=>{
      const selected=choices?.rows.find(w=>String(w.id)===q('target').value);
      q('selected').textContent=selected?.label??'';
    };
    async function chooseTarget(){
      if(!active()||!loaded||imported||ctx.mode!=='personal'||!q('day').reportValidity())return;
      const day=q('day').value;
      clearTargets();
      const sequence=request, current=()=>active()&&request===sequence&&q('day').value===day;
      q('targets').disabled=true;q('target-note').textContent='读取当天卧推…';
      try{
        const data=await window.ByTimeReviews.post('reviews',{date:day});
        if(!current())return;
        if(data.date!==day)throw Error('训练日期有变化，请重新选择。');
        const rows=data.targets.work.filter(w=>w.name==='平板卧推');
        q('targets').textContent='重新读取';
        q('target-note').textContent=rows.length?'选中后与标点一起保存':'当天没有已记录的卧推';
        if(!rows.length)return;
        choices={date:day,revision:data.revision,rows};
        q('target').replaceChildren(new Option('暂不指定训练组',''),
          ...rows.map((v,i)=>new Option((i+1)+' · '+v.label,String(v.id))));
        q('picker').hidden=false;
      }catch(error){if(current()){clearTargets();m.error(error.message)}}
      finally{if(current())q('targets').disabled=false}
    }
    async function verifyOriginal(){
      if(!active()||!imported||!loaded||verified||!original||q('confirm').disabled)return;
      const file=original,current=()=>active()&&loaded&&original===file;
      q('confirm').disabled=true;
      status('正在本机核对原片和标点…');
      try{
        const data={source:saved.source,id:saved.id,revision};
        if(saved.localMatch)data.proof=await fileProof(file,saved.id,current);
        if(!current())return;
        const result=await window.ByTimeReviews.post('reviews',{date:dateValue,checkVideo:data});
        if(!current())return;
        if(result.matched!==!!saved.localMatch)throw Error('核对信息有变化，请重新打开分析。');
        verified=true;draw();
        if(Number.isFinite(at))jump(at);
        status((result.matched?'已核对原片。':'仅按手动确认启用。')+
          (Number.isFinite(at)?'已定位到 '+sec(at)+' 秒。':'点击时间点定位。'));
      }catch(err){
        if(!current())return;
        destroy();v.hidden=true;draw();
        status(err?.message||'核对失败，请重新选择原片。');
      }finally{q('confirm').disabled=false}
    }
    m.body.addEventListener('click',async e=>{
      const b=e.target.closest('button');
      if(!b||b.disabled||!active())return;
      const d=b.dataset;m.error('');
      if('brConfirm'in d)return verifyOriginal();
      if('brTargets'in d)return chooseTarget();
      if(imported&&!verified&&('brSeek'in d||'brAt'in d||'brPlay'in d))return;
      if('brSquat'in d){window.ByTimeSquat.open(ctx);return}
      if('brAdd'in d)editor(-1);
      if('brModify'in d)editor(Number(d.brModify));
      if('brDrop'in d){
        rows.splice(Number(d.brDrop),1);token=crypto.randomUUID();
        if(!rows.length){method='manual';sample=.04;partial=false}
        else if(method==='auto')method='adjusted';
        closeEditor();stop();
      }
      if('brKeep'in d)keep();
      if('brAbandon'in d)closeEditor();
      if('brStamp'in d){
        stop();m.body.querySelector('[data-br-val="'+d.brStamp+'"]').value=sec(v.currentTime);
      }
      if('brSkip'in d)jump(v.currentTime+Number(d.brSkip));
      if('brAt'in d)jump(Number(d.brAt));
      if('brHalf'in d)half(v.playbackRate!==.5);
      if('brPlay'in d){
        const r=rows[Number(d.brPlay)];
        jump(r.start);half(true);clipEnd=r.end;
        try{await v.play()}catch{m.error('请点击视频播放键回看。')}
      }
      if('brSave'in d){
        if(!q('day').reportValidity()||imported||!loaded||!original||!rows.length||
           ctx.mode!=='personal'||abort||!q('edit').hidden)return;
        const day=q('day').value,id=token;
        const current=()=>active()&&loaded&&token===id&&q('day').value===day;
        const selected=Number(q('target').value);
        if(selected&&(!choices||choices.date!==day||!choices.rows.some(w=>w.id===selected))){
          clearTargets();return m.error('训练日期有变化，请重新选择对应组。');
        }
        const linkage=selected?{rowId:selected,revision:choices.revision}:{};
        const evidence={angle:q('angle').value,method,partial,rep:Number(q('focus').value)};
        b.disabled=true;
        m.body.inert=true;
        try{
          status('正在本机核对原片并保存…');
          evidence.proof=await fileProof(original,id,current);
          if(!current())return;
          await window.ByTimeReviews.post('review-video',{date:day,id,evidence,...linkage,clip:{name:'平板卧推',
            duration:Math.ceil(v.duration*100)/100,sampleSeconds:sample,view:'本机视频',reps:rows,marks:[]}});
          if(!current())return;
          m.finish();ctx.toast?.('已保存时间点，训练组数未变。');
          window.ByTimeReviews.open(ctx,day,'work',null,id);
        }catch(error){if(current()){status('请核对后重试。');m.error(error.message)}}
        finally{m.body.inert=false;b.disabled=false}
      }
    });
    draw();
  }
  window.ByTimeBench=Object.freeze({analyzeSamples,valid,times,repCard,open,fileProof});
})();
