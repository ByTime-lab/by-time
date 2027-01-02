// A set is one cohort of ordered, locally measured repetitions. The model
// supplies the coaching and evidence references, never the numbers.
(() => {
  'use strict';
  const A=window.ByTimeLiftAnalysis,R=window.ByTimeLiftReport;
  const {num,esc}=R;
  const names={adjust:'优先纠正',keep:'值得保持',check:'重点复核'};
  const verdicts={
    possible:'后程变化可能与疲劳有关',stable:'未见持续的动作变形',
    mixed:'后程有变化，原因尚不明确',unclear:'暂时看不清是否变形'
  };
  const invalid=()=>{throw Error('整组画面或次数不完整，请重新核对。')};
  const validCount=items=>Array.isArray(items)&&items.length>=2&&items.length<=40;
  const round3=n=>Number.isFinite(n)?Number(n.toFixed(3)):null;
  const difference=(n,base)=>Math.abs(n)<.05?'与'+base+'持平':'比'+base+(n>0?'高 ':'低 ')+num(Math.abs(n),1)+'%';
  const relative=(from,to)=>from>0&&to>0?100*(to/from-1):null;
  const cameraMoved=r=>r.issues?.some(x=>x.includes('机位移动'));
  const indexed=(items,ref)=>{
    const {rep,stage}=ref||{};
    if(!Number.isInteger(rep)||!Number.isInteger(stage)||rep<1||rep>items.length||stage<1||stage>4)invalid();
    return {entry:items[rep-1],shot:items[rep-1].report.stages[stage-1],rep,stage};
  };
  const refName=(items,ref,stamp=false)=>{
    const {rep,shot}=indexed(items,ref);
    return '第 '+rep+' 次 · '+shot.label+(stamp?' '+num(shot.time)+' 秒':'');
  };
  const refs=f=>[{rep:f.early,stage:f.stage},{rep:f.late,stage:f.stage}];
  function anglePair(items,points){
    const [a,b]=points.map(ref=>indexed(items,ref).shot);
    const main=A.templates[items[0].report.kind].body==='上肢'?'elbow':'trunk';
    const measures=[...new Set([main,...R.metrics(items[0].report.kind)])];
    const key=measures.find(k=>[a,b].every(s=>Number.isFinite(s.m[k])&&!(k==='trunk'&&s.m.estimatedTrunk)));
    if(!key)return '';
    return A.names[key]+' '+R.angleText(a,key)+' → '+R.angleText(b,key);
  }

  function midProgress(r){
    const track=r.track;
    if(!track||track.uncertain||!track.path?.length||!(track.travel>0))return null;
    const point=A.closest(track.path,r.times[2]);
    if(!point||Math.abs(point.time-r.times[2])>.09)return null;
    const fraction=(track.path[0].y-point.y)/track.travel;
    return fraction>=0&&fraction<=1?Math.round(fraction*100):null;
  }
  function offer(items,setup){
    if(!validCount(items))invalid();
    const area=Math.floor(3750000/(4*items.length));
    const reps=items.map(({report,stills})=>{
      if(!report||!stills||stills.length!==4)invalid();
      const row=R.offer(report,stills,setup,area);
      delete row.confirm;
      row.midProgress=midProgress(report);
      return row;
    });
    return {scope:'set',confirm:true,reps};
  }

  function describe(items){
    if(!validCount(items))invalid();
    const kind=items[0]?.report?.kind;
    if(!Object.hasOwn(A.templates,kind))invalid();
    const main=A.templates[kind].body==='上肢'?'elbow':'trunk';
    const rows=items.map(({report:r},i)=>{
      if(r?.kind!==kind||r.stages?.length!==4||!(r.duration>0))invalid();
      const speed=R.speed(r),angular=R.rate(r);
      return {n:i+1,report:r,angles:r.stages.map(s=>R.angleText(s,main)),
        sec:num(round3(r.duration)),speed:round3(speed?.value),unit:speed?.unit,
        angular:Number.isFinite(angular.value)?(angular.estimated?'约 ':'')+num(angular.value,0):'未测',
        progress:midProgress(r),uncertain:cameraMoved(r)||!!r.track?.uncertain};
    });
    const first=rows[0],last=rows.at(-1);
    const valid=rows.filter(x=>x.speed>0&&!x.uncertain),units=new Set(valid.map(x=>x.unit));
    const comparable=units.size===1&&valid.includes(last)&&valid.length>=2;
    const best=comparable?Math.max(...valid.map(x=>x.speed)):null;
    const bestNums=comparable?valid.filter(x=>x.speed===best).map(x=>x.n):[];
    const delta=comparable&&valid.includes(first)?relative(first.speed,last.speed):null;
    const loss=comparable?relative(best,last.speed):null;
    const desc=[];
    if(comparable){
      desc.push('第 '+bestNums.join('、')+' 次'+(bestNums.length>1?'并列':'')+'最快');
      desc.push('末次均速'+difference(loss,'最快'));
      if(delta!=null&&!(bestNums.length===1&&bestNums[0]===1))desc.push(difference(delta,'首次'));
    }else{
      desc.push('首次发力 '+first.sec+' 秒，末次 '+last.sec+' 秒');
      desc.push('用时不能替代杠速');
    }
    const hasSpeed=rows.some(x=>x.speed!=null);
    const unit=hasSpeed&&new Set(rows.filter(x=>x.speed!=null).map(x=>x.unit)).size===1?
      rows.find(x=>x.speed!=null).unit:null;
    const hint=main==='elbow'?'肘角用上臂与前臂的内角':'躯干倾角以竖直为零';
    const notes=[hint+'，均为二维估计。“约”表示受遮挡影响，未测不计作零。'];
    if(unit==='片径/秒')notes.push('未标定片径，速度仅供组内比较。');
    else if(unit==='米/秒')notes.push('均速由所填片径换算，受透视影响。');
    if(valid.length<rows.length&&hasSpeed)notes.push('跟踪不稳或缺失的均速不参加对比。');
    const ratios=rows.map(x=>x.progress).filter(Number.isFinite);
    if(ratios.length>1)notes.push('第三帧约在各次提拉行程的 '+Math.min(...ratios)+'% 至 '+Math.max(...ratios)+'%，不能据此确认过膝。');
    return {rows,kind,main,unit,hasSpeed,bestNums,delta,loss,trend:desc.join('，')+'。',notes:notes.join('')};
  }
  function verify(items,ai){
    if(!ai)return;
    if(!Array.isArray(ai.reps)||ai.reps.length!==items.length||!Array.isArray(ai.focus)||
       ai.focus.length<1||ai.focus.length>2||!ai.camera||!ai.fatigue||!Object.hasOwn(verdicts,ai.fatigue.state))invalid();
    for(const [i,p] of ai.reps.entries()){
      if(p?.rep!==i+1||!p.posture)invalid();
      indexed(items,p);
    }
    for(const f of ai.focus){
      if(!Object.hasOwn(names,f.kind)||!f.title||!f.cue||!f.observation||!f.verify)invalid();
      indexed(items,f.a);indexed(items,f.b);
      if((f.a.rep===f.b.rep)===(f.a.stage===f.b.stage))invalid();
    }
    if(ai.fatigue.early>=ai.fatigue.late||!ai.fatigue.visible||!ai.fatigue.tempo)invalid();
    refs(ai.fatigue).forEach(ref=>indexed(items,ref));
    if(['view','issue','impact','fix'].some(k=>!ai.camera[k]))invalid();
  }
  function cameraFallback(data){
    const hidden=new Set(data.rows.flatMap(row=>row.report.stages.flatMap(s=>s.m.hidden||[])));
    const problem=hidden.size?'圆片可能遮住'+[...hidden].join('、')+'，相关角度可能未测。':'请核对关节是否出框，有没有遮挡或机位移动。';
    const bench=data.kind==='bench',upper=A.templates[data.kind].body==='上肢';
    return problem+(bench?'从凳侧避开架柱，拍全肩肘、手腕和杠铃。':
      '从身体正侧面固定拍摄，镜头约与'+(upper?'肩':'髋')+'同高，头、脚和器械全程留在画面里。')+
      (hidden.size?'必要时补拍斜侧面。':'');
  }
  function metric(row,stats){
    if(!stats.hasSpeed)return row.angular;
    if(!Number.isFinite(row.speed)||row.uncertain)return '未测';
    return num(row.speed,3)+(stats.unit?'':' '+row.unit);
  }
  function speedTitle(d){
    if(d.hasSpeed)return '竖直均速'+(d.unit?'（'+d.unit+'）':'');
    return (d.main==='trunk'?'躯干':'肘')+'角速度（度/秒）';
  }
  function text(items,ai){
    const d=describe(items);verify(items,ai);
    const out=[A.templates[d.kind].name+' · 整组 '+items.length+' 次 · '+(ai?'GPT 看图复盘':'本机对比，未进行 GPT 解读')];
    if(ai){
      for(const f of ai.focus)out.push('',names[f.kind]+'　'+f.title,
        refName(items,f.a,true)+' ↔ '+refName(items,f.b,true),anglePair(items,[f.a,f.b]),f.observation,'下次这样做　'+f.cue,'自检　'+f.verify);
      const ft=ai.fatigue;
      out.push('','后程判断　'+verdicts[ft.state],refs(ft).map(x=>refName(items,x)).join(' ↔ '),ft.visible);
      if(d.bestNums.length<=1)out.push(ft.tempo);
    }
    out.push(d.trend,'仅凭用时或速度变化无法确认疲劳。','',
      '逐次对比 · '+A.names[d.main]+'按四帧顺序排列 · '+speedTitle(d));
    for(const [i,r] of d.rows.entries()){
      const msg=ai?.reps[i];
      out.push('第 '+r.n+' 次　'+r.sec+' 秒　'+metric(r,d)+'　'+r.angles.join(' → ')+
        (msg?'　'+r.report.stages[msg.stage-1].label+' · '+msg.posture:''));
    }
    const c=ai?.camera;
    out.push('','机位与遮挡',c?[c.view,c.issue,c.impact,c.fix].join(' '):cameraFallback(d),d.notes);
    return out.join('\n');
  }
  function frame(items,ref,print,small=false){
    const {entry,rep,stage,shot}=indexed(items,ref);
    const code=(rep-1)*4+stage-1;
    const label=refName(items,ref);
    const tag=print?'figure':'button';
    const attrs=print?'':' type="button" data-lv="set-frame" data-index="'+code+'" aria-label="放大'+esc(label)+'"';
    const time=num(shot.time)+' 秒';
    const image=print?'<img alt="'+esc(label)+'" src="'+entry.images[stage-1]+'">':'<span class="ls-surface"></span>';
    return '<'+tag+' class="ls-frame"'+attrs+'>'+image+'<span class="ls-cap">'+
      esc(small?shot.label:label)+'</span><small>'+time+'</small></'+tag+'>';
  }
  function pair(items,points,print){
    return '<div class="ls-pair">'+points.map(f=>frame(items,f,print)).join('')+'</div>';
  }
  function guidance(items,ai,print){
    return ai.focus.map((f,i)=>`<section class="ls-action">
      ${pair(items,[f.a,f.b],print)}
      <div class="ls-guidance"><div class="ls-label">${names[f.kind]} · ${i+1}</div>
      <h3>${esc(f.title)}</h3><p class="ls-angle-pair">${esc(anglePair(items,[f.a,f.b]))}</p><p>${esc(f.observation)}</p>
      <p class="ls-cue"><b>下次这样做</b>${esc(f.cue)}</p>
      <p class="ls-check"><b>自检</b>${esc(f.verify)}</p></div></section>`).join('');
  }
  function fatigue(items,data,ai,print){
    const f=ai?.fatigue;
    if(!f)return `<section class="ls-late"><div><h3>本机对比</h3><p>${esc(data.trend)}</p>
      <p class="ls-small">尚未请 GPT 看图。仅凭速度或用时无法确认疲劳或动作变形。</p></div></section>`;
    return `<section class="ls-late">
      <div><div class="ls-label">后程有没有变形</div><h3>${verdicts[f.state]}</h3>
      <p>${esc(f.visible)}</p><p><b>${esc(data.trend)}</b>${data.bestNums.length>1?'':esc(f.tempo)}</p>
      <p class="ls-small">仅凭这段画面和速度，无法确认疲劳是原因。</p></div>
      ${pair(items,refs(f),print)}</section>`;
  }
  function comparison(d,ai,print){
    const labels=d.rows[0].report.stages.map((s,i)=>{
      const varied=d.rows.some(x=>x.report.stages[i].label!==s.label);
      return varied?'中段':s.label;
    });
    const headers=labels.map(esc).join(' → ');
    const rows=d.rows.map((row,i)=>{
      const p=ai?.reps[i],index=i*4+(p?p.stage-1:1);
      const button=print?'第 '+row.n+' 次':'<button type="button" class="ls-row-link" data-lv="set-frame" data-index="'+index+'" aria-label="查看第 '+row.n+' 次">第 '+row.n+' 次</button>';
      const observation=p?'<span class="ls-stage">'+esc(row.report.stages[p.stage-1].label)+'</span>'+esc(p.posture):'';
      const m=metric(row,d);
      const bar=d.bestNums.length&&row.speed>0&&!row.uncertain?
        '<i class="ls-line" aria-hidden="true" style="width:'+Math.round(100*row.speed/d.rows[d.bestNums[0]-1].speed)+'%"></i>':'';
      return `<tr><th scope="row">${button}</th><td>${row.sec}</td><td><span class="ls-mean">${m}${bar}</span></td>
        <td class="ls-angles-cell">${row.angles.map(s=>esc(s.replace('未测','—'))).join(' → ')}</td>
        ${ai?'<td class="ls-comment">'+observation+'</td>':''}</tr>`;
    }).join('');
    return `<section class="ls-comparison"><h3>逐次对比</h3>
      <p class="ls-small">${esc(A.names[d.main])}按 ${headers} 的顺序显示。横线表示未测。</p>
      <div class="ls-scroll"><table><thead><tr><th scope="col">次数</th><th scope="col">发力<br>秒</th>
      <th scope="col">${esc(speedTitle(d)).replace('（','<br>（')}</th><th scope="col">${A.names[d.main]}</th>${ai?'<th scope="col">这一帧看什么</th>':''}</tr></thead>
      <tbody>${rows}</tbody></table></div></section>`;
  }
  function camera(d,ai){
    const c=ai?.camera;
    return `<section class="ls-camera"><h3>机位与遮挡</h3>${c?
       '<p>'+esc(c.view)+' '+esc(c.issue)+' '+esc(c.impact)+'</p><p><b>下次拍摄</b>'+esc(c.fix)+'</p>':
       '<p>'+esc(cameraFallback(d))+'</p>'}</section>`;
  }
  function gallery(items,d,print){
    const rows=items.map(({report:r},i)=>`<article><h3>第 ${i+1} 次 <small>发力 ${d.rows[i].sec} 秒</small></h3>
      <div class="ls-gallery-row">${[1,2,3,4].map(stage=>frame(items,{rep:i+1,stage},print,true)).join('')}</div>
      ${R.table(r)}${d.rows[i].progress!=null?'<p class="ls-small">中段约在本次提拉行程的 '+d.rows[i].progress+'%。</p>':''}</article>`).join('');
    return '<details class="ls-gallery"><summary>查看全部 '+items.length*4+' 帧和角度明细</summary>'+rows+'</details>';
  }
  function body(items,ai,print=false){
    const d=describe(items);verify(items,ai);
    return '<div class="ls-body">'+(ai?guidance(items,ai,print):'')+fatigue(items,d,ai,print)+
      comparison(d,ai,print)+gallery(items,d,print)+camera(d,ai)+
      '<p class="ls-foot">'+esc(d.notes)+'</p></div>';
  }
  function displayFrames(container,items){
    container.querySelectorAll('.ls-frame').forEach(el=>{
      const n=+el.dataset.index,i=Math.floor(n/4),j=n%4;
      const entry=items[i],stage=entry.report.stages[j];
      const key=R.metrics(entry.report.kind).find(k=>window.ByTimeLiftCapture.raysFor(stage.m,k));
      const c=window.ByTimeLiftCapture.render(entry.stills[j],stage,true,key);
      const surface=el.querySelector('.ls-surface');
      surface.replaceChildren(c);
    });
  }
  const page=`
    *{box-sizing:border-box}body{margin:0;background:#eff2ed;color:#1b2d22;font:15px/1.6 "Microsoft YaHei","PingFang SC",sans-serif}
    main{max-width:1000px;margin:26px auto;padding:32px 40px;background:white;border-top:5px solid #467912}
    h1,h3,figure,p{margin:0}header{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;padding-bottom:14px}
    h1{font-size:26px}header span,.ls-label{font-size:13px;font-weight:700;color:#476e1d}
    .ls-action,.ls-late{display:grid;align-items:center;gap:24px;padding:19px 0;border-top:1px solid #c9d6c2}
    .ls-action{grid-template-columns:minmax(0,38fr) minmax(0,62fr)}
    .ls-late{grid-template-columns:minmax(0,69fr) minmax(0,31fr)}
    .ls-late>div:only-child{grid-column:1/-1}
    .ls-pair,.ls-gallery-row{display:grid;gap:8px;grid-template-columns:repeat(2,minmax(0,1fr))}
    .ls-frame{text-align:center;min-width:0;font-size:12px;font-weight:600}
    .ls-frame img{display:block;width:100%;height:242px;object-fit:contain;background:#151b16;border-radius:6px;margin-bottom:4px}
    .ls-late img{height:164px}.ls-frame small{display:block;font-size:11px;font-weight:400;color:#485e4c}
    h3{font-size:18px;line-height:1.4;margin-bottom:4px}.ls-guidance h3{font-size:23px}
    .ls-angle-pair{color:#446c1b;font-weight:650}
    .ls-cue{font-weight:600;color:#244600;background:#edf5de;padding:10px 12px;border-radius:6px;margin:11px 0 7px}
    b{margin-right:8px}.ls-check{font-size:.94em}.ls-small,.ls-foot{font-size:13px;color:#4e6351;line-height:1.55}
    .ls-comparison,.ls-camera{border-top:1px solid #c9d6c2;padding:14px 0}
    table{width:100%;font-size:14px;text-align:left;border-collapse:collapse;font-variant-numeric:tabular-nums}
    td,th{border-bottom:1px solid #dfe6da;padding:8px 6px;line-height:1.4}
    th{white-space:nowrap}thead{color:#446039}thead th{font-size:.91em;font-weight:600}
    .ls-angles-cell{white-space:nowrap}.ls-stage{font-size:.9em;color:#416925;margin-right:7px}
    .ls-mean{display:inline-block;min-width:50px}.ls-line{display:block;height:3px;background:#80a748;border-radius:3px;margin-top:2px}
    .ls-gallery{margin:2px 0 16px;background:#f2f6ef;padding:12px 18px;border-radius:8px}
    summary{cursor:pointer;font-weight:600;color:#345c13}.ls-gallery-row{grid-template-columns:repeat(4,minmax(0,1fr))}
    article{margin:19px 0}caption{text-align:left;padding:8px 0;font-weight:700}article th{min-width:60px}
    .ls-scroll,.lv-tablewrap{overflow:auto}.ls-camera b{color:#395f16}.ls-camera h3{font-size:15px}
    .ls-foot{padding-top:8px;border-top:1px solid #dfe6da}
    @media screen and (max-width:720px){
      main{padding:16px;margin:0}h1{font-size:21px}.ls-action,.ls-late{display:flex;flex-direction:column;align-items:stretch;gap:12px}
      .ls-guidance{order:-1}.ls-gallery-row{grid-template-columns:repeat(2,minmax(0,1fr))}
      .ls-comment{min-width:170px}.ls-frame img{height:185px}.ls-scroll table{min-width:490px}
    }
    @page{size:A4 portrait;margin:11mm 13mm}
    @media print{
      *{print-color-adjust:exact;-webkit-print-color-adjust:exact}body{background:white;font-size:10.2pt;line-height:1.46}
      main{margin:0;max-width:none;padding:0;border-width:3px}header{padding:8px 0}h1{font-size:20px}
      header span,.ls-label{font-size:11px}.ls-action,.ls-late{padding:10px 0;gap:16px;break-inside:avoid}
      .ls-action{grid-template-columns:212px 1fr}.ls-late{grid-template-columns:1fr 177px}
      .ls-guidance h3{font-size:17px}.ls-cue{padding:5px 7px;margin:6px 0}.ls-frame img{height:159px}
      .ls-late img{height:116px}.ls-frame,.ls-frame small{font-size:9.5px;line-height:1.28}
      .ls-comparison,.ls-camera{padding:9px 0}.ls-gallery{display:none}
      .ls-small,.ls-foot{font-size:10.8px;line-height:1.45}h3{font-size:14px}
      .ls-scroll{overflow:visible}table{font-size:11.5px}tr,.ls-camera{break-inside:avoid}
      th,td{padding:4px 4px}.ls-mean{min-width:38px}.ls-camera h3{font-size:13px}
      .ls-camera{font-size:12px}.ls-foot{padding-top:5px}
      .pair-count-1 .ls-action{grid-template-columns:263px 1fr;padding:14px 0}
      .pair-count-1 .ls-action img{height:208px}
      .pair-count-1 .ls-late{grid-template-columns:1fr 208px;padding:12px 0}
      .pair-count-1 .ls-late img{height:151px}
      .pair-count-1 table{font-size:12px}.pair-count-1 td,.pair-count-1 th{padding:6px 4px}
      .pair-count-1 .ls-small,.pair-count-1 .ls-foot{font-size:11.5px}
      .pair-count-1 .ls-camera{font-size:13px}
      .pair-count-2 .ls-action img{height:122px}.pair-count-2 .ls-action{padding:7px 0}
      .pair-count-2 .ls-action,.pair-count-2 .ls-late{font-size:12px}
    }`;
  function documentHtml(items,ai){
    if(!validCount(items)||items.some(x=>!Array.isArray(x.images)||x.images.length!==4||
      x.images.some(url=>typeof url!=='string'||!/^data:image\/jpeg;base64,[A-Za-z0-9+/]+=*$/.test(url))))invalid();
    const report=body(items,ai,true);
    const title=esc(A.templates[items[0].report.kind].name)+' · 整组 '+items.length+' 次';
    return `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
      <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
      <title>步时 · ${title}</title><style>${page}</style><main class="pair-count-${ai?.focus.length||0}">
      <header><h1>${title}</h1><span>步时　/　${ai?'GPT 动作复盘':'本机量测，未用 GPT'}　·　${items.length*4} 帧</span></header>
      ${report}</main></html>`;
  }
  window.ByTimeLiftSet=Object.freeze({offer,describe,verify,body,displayFrames,text,documentHtml,midProgress});
})();
