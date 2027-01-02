// A self-contained report. Only the explicit download contains processed stills.
// Text, charts and tables always use the same selected, locally measured timing.
(() => {
  'use strict';
  const A=window.ByTimeLiftAnalysis;
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const num=(v,n=2)=>Number.isFinite(v)?v.toFixed(n):'—';
  const round=(v,n=2)=>Number.isFinite(v)?Number(v.toFixed(n)):null;
  const angle=x=>Number.isFinite(x)?Math.round(x)+'°':'未测';
  const metrics=kind=>A.templates[kind].body==='上肢'?['elbow','arm','trunk']:kind==='other'?
    ['trunk','hip','knee','shin','elbow','arm']:['trunk','hip','knee','shin'];
  const labels={plate:'片心轨迹',wrist:'手腕轨迹',pose:'人体关键点',manual:'手动分段'};
  function speed(r,peak=false){
    if(!r.track||r.track.uncertain)return null;
    const avg=r.track.travel/r.track.duration;
    const actual=peak?r.peak:r.speed,relative=peak?(Number.isFinite(r.track.peak)?Math.max(avg,r.track.peak):null):avg;
    if(Number.isFinite(actual))return {value:actual,unit:'米/秒'};
    return Number.isFinite(relative)?{value:relative/r.track.diameter,unit:'片径/秒'}:null;
  }
  function rate(r){
    const arm=A.templates[r.kind].body==='上肢';
    const value=arm?r.elbowRate:r.trunkRate;
    return {name:arm?'肘平均角速度':'躯干平均角速度',value,unit:'度/秒',estimated:value!=null&&!arm&&[1,3].some(i=>r.stages[i].m.estimatedTrunk)};
  }
  function stat(r){
    const avg=speed(r),peak=speed(r,true),angular=rate(r);
    const result=[['发力用时',num(r.duration),'秒']];
    if(avg){
      result.push(['竖直均速',num(avg.value),avg.unit],['竖直峰速',num(peak?.value),peak?.unit||'']);
    }else{
      result.push(['前段用时',num(r.times[2]-(r.times[3]-r.duration)),'秒'],['后段用时',num(r.times[3]-r.times[2]),'秒']);
    }
    result.push([angular.name+(angular.estimated?'约':''),num(angular.value,0),angular.unit]);
    return result;
  }
  function flags(r,stills,setup){
    const flags=[];
    if(r.stages.some(s=>s.m.hidden.length))flags.push('occlusion');
    if(r.track?.uncertain||r.issues.some(t=>t.includes('机位移动')))flags.push('camera');
    if(r.stages.some(s=>s.multiple)||r.issues.some(t=>t.includes('其他人')))flags.push('multiple');
    if(r.stages.some(s=>metrics(r.kind).some(k=>s.m[k]===null)))flags.push('missing');
    if(stills.some(s=>s.box.w<.999||s.box.h<.999))flags.push('cropped');
    if(stills.some(s=>s.masks.length))flags.push('masked');
    if(r.source==='wrist'||r.kind==='deadlift'&&r.stages[2].label!=='过膝附近')flags.push('uncertain');
    if(setup)flags.push('setup');
    return flags;
  }
  function offer(r,stills,setup,maxArea=null){
    const mean=speed(r),peak=speed(r,true);
    return {kind:r.kind,source:r.source,manual:r.manual,confirm:true,
      diameter:r.diameter,duration:round(r.duration,3),speed:round(r.speed,3),peak:round(r.peak,3),
      relative:mean?.unit==='片径/秒'&&peak?{mean:round(mean.value,3),peak:round(peak.value,3)}:null,
      flags:flags(r,stills,setup),crossing:r.stages[2].label==='过膝附近',
      frames:r.stages.map((s,i)=>({
        ...window.ByTimeLiftCapture.rgb(window.ByTimeLiftCapture.render(stills[i],s),maxArea),
        time:round(s.time,3),hidden:s.m.hidden,estimated:!!s.m.estimatedTrunk,
        angles:Object.fromEntries(Object.keys(A.names).map(k=>[k,round(s.m[k],1)]))
      }))};
  }
  const angleText=(s,k)=>(k==='trunk'&&s.m.estimatedTrunk?'约 ':'')+angle(s.m[k]);
  function table(r){
    return '<div class="lv-tablewrap"><table><caption>关键帧的平面角度</caption><thead><tr><th scope="col">角度</th>'+
      r.stages.map(s=>'<th scope="col">'+esc(s.label)+'</th>').join('')+'</tr></thead><tbody>'+
      metrics(r.kind).map(k=>'<tr><th scope="row">'+A.names[k]+'</th>'+r.stages.map(s=>'<td'+
        (s.m[k]==null?' class="lv-dim"':'')+'>'+angleText(s,k)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
  }
  function localStage(s,kind){
    const parts=metrics(kind).filter(k=>s.m[k]!=null).slice(0,3).map(k=>A.names[k]+angleText(s,k));
    const group=Array.from(new Set(s.m.hidden)).join('、');
    return (parts.length?parts.join('，')+'。':'当前帧没有足够清晰的关节角度。')+
      (group?'圆片可能挡住'+group+'，相关关节角未列出。':'')+
      (s.m.estimatedTrunk?'躯干方向使用了模型定位的髋点，只作参考。':'')+
      (kind==='deadlift'&&s.label==='过膝附近'&&s.m.hidden.includes('膝')?'这是按运动轨迹估计的时点，无法直接看清是否已经过膝。':'');
  }
  function observations(r){
    const start=r.stages[1],finish=r.stages[3],metric=rate(r);
    const out=[];
    if(r.kind==='deadlift'&&r.stages[2].label==='过膝附近'){
      out.push('从起拉到过膝附近约 '+num(r.times[2]-r.times[1])+' 秒，随后到顶部约 '+num(r.times[3]-r.times[2])+' 秒。两段距离不同，不能仅凭用时判断哪一段更难。');
    }else{
      out.push('从'+(r.kind==='deadlift'?'起拉':'发力开始')+'到'+finish.label+'约 '+num(r.duration)+' 秒。');
    }
    const k=A.templates[r.kind].body==='上肢'?'elbow':'trunk';
    if(metric.value!=null)out.push(A.names[k]+'由'+angleText(start,k)+'变为'+angleText(finish,k)+'。'+
      (metric.estimated?'顶部或起始的髋部定位受遮挡影响，请对照侧面画面。':'可在对应画面对照角度变化。'));
    if(r.track&&!r.track.uncertain)out.push('片心竖直位移约 '+num(r.track.travel/r.track.diameter)+' 个片径，横向最大偏移约 '+
      num(r.track.drift)+' 个片径。这里只比较画面内轨迹，实际位移还受透视和镜头移动影响。');
    return out;
  }
  function camera(r,setup){
    const upper=A.templates[r.kind].body==='上肢';
    const bench=r.kind==='bench';
    const blocked=r.stages.filter(s=>s.m.hidden.length).map(s=>s.label+'的'+s.m.hidden.join('、'));
    const problems=[];
    if(blocked.length)problems.push(blocked.join('，')+'可能和近侧杠铃片重叠，无法从这一机位直接量出被挡的关节。');
    if(setup)problems.push('片段开头未持续跟到主体或镜头还在调整。可从机位固定、人员就位后开始分析。');
    problems.push(...r.issues.filter(s=>!s.startsWith('杠铃片')));
    const tips=[
      '把相机放在训练者'+(bench?'靠近肩部一侧，避开架柱':'身体正侧方，对准动作所在平面')+'。固定横平，避免跟拍和转动。',
      '镜头约与'+(bench?'躺下时的肩肘':upper?'站立时的肩':'站立时的髋')+'同高。后退到'+
        (bench?'肩、肘、腕、杠铃和凳面':upper?'手离身体最远处和全身':'头顶、双脚、杠铃片和地面')+
        '全程入镜，四周留一点余量。避免超广角贴近拍。',
      blocked.length?'保持正侧面作为角度参照，再补拍稍偏前或偏后的斜侧视图，避开遮住关节的杠铃片。这两个机位的角度不直接比较。':
        '先用轻负荷试拍一次，在最低点和顶端按暂停，确认关键关节、人和器械没有被截掉。'
    ];
    return {problems,tips};
  }
  function cameraHtml(r,setup,ai){
    const local=camera(r,setup),c=ai?.camera;
    const list=items=>'<ul>'+items.map(t=>'<li>'+esc(t)+'</li>').join('')+'</ul>';
    const parts=[];
    if(c)parts.push('<p><b>机位与人</b>　'+esc(c.relative+' '+c.height+' '+c.distance)+'</p>');
    if(c?.problems.length)parts.push(c.problems.map((p,i)=>'<article class="lv-finding"><b>'+(i===0?'优先解决　':'')+
        esc((p.stage?r.stages[p.stage-1].label:'整段')+' · '+p.part)+'</b><p>'+esc(p.issue+' '+p.impact)+'</p><p><b>改拍方法</b>　'+esc(p.fix)+'</p></article>').join(''));
    if(local.problems.length)parts.push('<div class="lv-evidence"><div class="lv-dim">本机检测提示</div>'+list(local.problems)+'</div>');
    if(!local.problems.length&&!c?.problems.length)parts.push('<p>未检测到明显拍摄问题，仍请检查视角、画面边缘和遮挡。</p>');
    return '<section class="lv-camera"><h3>本次拍摄问题</h3>'+(c?'<p class="lv-dim">GPT 基于四张裁切画面和本机测量进行判断，遮挡与裁切也会影响解读。</p>':'')+parts.join('')+'<h3>下次怎么拍</h3>'+
      (c?list([c.position,c.level,c.spacing,c.framing,c.check]):list(local.tips))+'</section>';
  }
  function chart(r){
    const track=r.track;
    if(!track||track.uncertain)return '';
    const height=track.path.map(p=>(track.path[0].y-p.y)/track.diameter);
    const top=Math.max(...height,.1);
    const points=track.path.map((p,i)=>[round(12+356*(p.time-track.path[0].time)/track.duration,1),round(67-58*height[i]/top,1)].join(',')).join(' ');
    return '<figure class="lv-plot"><figcaption>杠铃片中心高度变化 <span>最高约 '+num(top)+' 个片径</span></figcaption>'+
      '<svg viewBox="0 0 380 78" role="img" aria-label="杠铃片中心相对起点的竖直位移，单位为片径"><path d="M12 9H368M12 38H368M12 67H368" stroke="currentColor" opacity=".14" fill="none"/>'+
      '<polyline points="'+points+'" stroke="currentColor" stroke-linejoin="round" stroke-width="2.4" fill="none"/></svg>'+
      '<div><span>起点 · 0 秒</span><span>终点 · '+num(track.duration)+' 秒</span></div></figure>';
  }
  const methods='角度来自单机位二维投影。髋角取肩、髋、膝，膝角取髋、膝、踝，肘角取肩、肘、腕，上臂夹角取髋、肩、肘。关节伸直接近 180°。躯干与小腿以竖直为 0°。平均角速度是两端角度差的绝对值除以发力时间。自动分段每秒采样 12 次，相邻样本约隔 0.08 秒。时间戳便于定位，实际精度受解码、模糊和遮挡影响。';
  const velocity='竖直均速按发力段片心高度差除以时间，峰速取短区间平均速度的最大值。一个片径指近侧圆片的外径，未标定时只给每秒上升多少个片径。标定后仍受透视、机位和变速影响，不能代替测速器。';
  const limit='遮挡、镜头移动和剪辑都会影响结果，未测不代表零。不据此推断腹压、伤病或是否符合比赛判定。报告不写入训练实绩。';
  function numbers(r){
    return '<div class="lv-stats">'+stat(r).map(([name,n,u])=>'<div><span>'+esc(name)+'</span><strong>'+esc(n)+
      '</strong><small>'+(n==='—'?'未测':esc(u))+'</small></div>').join('')+'</div>';
  }
  function stageNotes(r,ai){
    return r.stages.map((s,i)=>{
      const a=ai?.frames[i];
      return '<article class="lv-note"><b>'+esc(s.label)+' · '+num(s.time)+' 秒</b><p>'+esc(localStage(s,r.kind))+'</p>'+
        (a?'<p>'+esc(a.observation)+'</p><p class="lv-dim">'+esc(a.limit)+'</p><p><b>复核提示</b>　'+esc(a.cue)+'</p>':'')+'</article>';
    }).join('');
  }
  function coach(ai){
    if(!ai)return '';
    return '<div class="lv-coach"><strong>GPT 看图解读</strong><p>'+esc(ai.summary)+'</p><p>'+esc(ai.tempo)+
      '</p><p><b>优先复核</b>　'+esc(ai.priority)+'</p></div>';
  }
  function reportText(items,setup){
    const lines=[A.templates[items[0].report.kind].name+' · 动作报告'];
    for(const {report:r,index,ai} of items){
      const c=ai?.camera,local=camera(r,setup);
      lines.push('', '第 '+(index+1)+' 次 · '+(ai?'含 GPT 画面解读':'本机测量')+(r.manual?' · 手动校正':''),
        stat(r).map(([label,n,unit])=>label+' '+(n==='—'?'未测':n+' '+unit)).join('　'),...observations(r));
      if(ai)lines.push(ai.summary,ai.tempo,'优先复核　'+ai.priority);
      r.stages.forEach((s,i)=>{
        lines.push(s.label+' '+num(s.time)+' 秒　'+metrics(r.kind).map(k=>A.names[k]+angleText(s,k)).join('，'));
        if(s.m.hidden.length)lines.push('可能被杠铃片遮挡的部位为'+s.m.hidden.join('、')+'。');
        if(ai){const a=ai.frames[i];lines.push(a.observation+' '+a.limit+' '+a.cue)}
      });
      lines.push('本次拍摄问题',...local.problems);
      if(c)lines.push(c.relative+' '+c.height+' '+c.distance,...c.problems.map(p=>(p.stage?r.stages[p.stage-1].label:'整段')+' · '+p.part+' '+p.issue+' '+p.impact+' '+p.fix));
      if(!local.problems.length&&!c?.problems.length)lines.push('未检测到明显拍摄问题，仍请核对画面。');
      lines.push('下次怎么拍',...(c?[c.position,c.level,c.spacing,c.framing,c.check]:local.tips));
    }
    lines.push('',methods,velocity,limit);
    return lines.join('\n');
  }
  function summary(items){
    if(items.length<2)return '';
    const measured=items.some(({report:r})=>speed(r));
    return '<div class="lv-tablewrap"><table><caption>各次发力段对比</caption><thead><tr><th>次数</th><th>起止时间（秒）</th><th>用时（秒）</th><th>'+
      (measured?'竖直均速':'平均角速度')+'</th><th>画面解读</th></tr></thead><tbody>'+
      items.map(({report:r,index,ai})=>{
        const avg=measured?speed(r):rate(r);
        return '<tr><th><a href="#rep-'+(index+1)+'">第 '+(index+1)+' 次</a></th><td>'+num(r.times[3]-r.duration)+' – '+num(r.times[3])+
          '</td><td>'+num(r.duration)+'</td><td>'+(Number.isFinite(avg?.value)?(avg.estimated?'约 ':'')+num(avg.value,measured?2:0)+' '+avg.unit:'未测')+'</td><td>'+(ai?'GPT 已解读':'仅本机')+'</td></tr>';
      }).join('')+'</tbody></table></div>';
  }
  function overview(items){
    const valid=items.map(x=>x.report.duration).filter(Number.isFinite);
    const top=Math.max(...valid),bottom=Math.min(...valid);
    const ai=items.find(x=>x.ai);
    const timing=items.length<2?'':'<div class="lv-duration"><h3>发力用时 <small>　'+num(bottom)+' 至 '+num(top)+' 秒</small></h3>'+
      (items.length<=10?items.map(({index,report:r})=>'<div><span>第 '+(index+1)+' 次</span><i><em style="width:'+
        Math.round(r.duration/top*100)+'%"></em></i><b>'+num(r.duration)+' 秒</b></div>').join(''):'')+
      '<small>动作幅度和起止点都会影响用时，不能只凭时间判断发力质量。</small></div>';
    const first=ai?'<div class="lv-priority"><b>第 '+(ai.index+1)+' 次 · GPT 复核重点</b><p>'+esc(ai.ai.priority)+'</p>'+
      (ai.ai.camera.problems[0]?'<b>优先处理的拍摄问题</b><p>'+esc(ai.ai.camera.problems[0].issue+' '+ai.ai.camera.problems[0].impact)+'</p>':'')+'</div>':'';
    return timing+first;
  }
  const styles='*{box-sizing:border-box}body{font-family:"Microsoft YaHei",sans-serif;background:#f3f5ef;color:#1c2b22;line-height:1.65;margin:0}main{max-width:1050px;margin:0 auto;padding:30px 22px}header,section.report{padding:24px;background:white;border:1px solid #dbe3d5;border-radius:18px;margin-bottom:20px}small,.lv-dim,footer{color:#536258}h1,h2,h3,p{margin:0 0 .6em}h3{font-size:17px;margin-top:1em}h1{font-size:32px;letter-spacing:-.04em}.accent,.lv-coach strong{color:#477618;font-weight:700}.lv-coach,.lv-camera,.lv-note{padding:18px;margin:10px 0;background:#f4f7f0;border-radius:12px}.lv-coach{background:#eaf5d9}.lv-camera h3:first-child{margin-top:0}.photos,.lv-stats,.notes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:15px 0}.notes{grid-template-columns:repeat(2,minmax(0,1fr))}figure{margin:0}figure img{display:block;background:#161d1a;width:100%;height:300px;object-fit:contain;border-radius:8px}figure figcaption{font-size:13px;padding-top:6px}.lv-stats>div{border-top:2px solid #84b84b;padding:10px 0}.lv-stats span{display:block;font-size:13px}.lv-stats strong{font-size:25px;margin-right:6px}.lv-plot{max-width:560px;color:#477618;margin:20px auto}.lv-plot figcaption,.lv-plot div{display:flex;justify-content:space-between}svg{width:100%}table{width:100%;font-size:14px;border-collapse:collapse}td,th{padding:8px 5px;text-align:right;border-bottom:1px solid #dfe4d8}th:first-child,caption{text-align:left}caption{font-weight:bold}footer{font-size:13px}article,table,figure,.photos,.lv-coach{break-inside:avoid}.lv-tablewrap{overflow-x:auto}ul{padding-left:20px}@media(max-width:630px){.photos,.lv-stats{grid-template-columns:repeat(2,minmax(0,1fr))}main{padding:10px}header,section.report{padding:14px}figure img{height:220px}.notes{grid-template-columns:1fr}h1{font-size:26px}table{font-size:12px}}@media print{main{padding:0}header,section.report{border:none;padding:0}section.report+section.report{break-before:page}figure img{height:230px}body{background:white;font-size:11pt}}';
  const pages=`
    body{font-variant-numeric:tabular-nums}a{color:#426f15}header table{white-space:nowrap}
    header .accent,.report>.accent{font-size:14px;letter-spacing:.05em}header h1{margin-top:6px}
    .lv-finding{border-left:3px solid #87ae50;padding-left:12px;margin:14px 0}
    .lv-note p{font-size:14px}.lv-coach strong{font-size:17px}.lv-coach p{margin:6px 0}
    .lv-duration,.lv-priority{margin:18px 0}.lv-duration>div{display:grid;grid-template-columns:60px 1fr 78px;gap:12px;align-items:center;font-size:13px;margin:8px 0}
    .lv-duration i,.lv-duration em{display:block;height:8px;border-radius:8px;background:#edf2e7}.lv-duration em{background:#63952d}
    .lv-duration b{text-align:right}.lv-duration h3{margin-bottom:8px}.lv-duration small{font-weight:400}
    .lv-priority{padding:15px 20px;background:#eef6e4;border-radius:12px}.lv-priority p:last-child{margin:0}
    footer{border-top:1px solid #dbe3d5;padding-top:14px;margin-top:20px}footer p{margin:4px 0}
    .analysis-title,.lv-print-issues{display:none}
    @page{size:A4;margin:13mm 14mm 16mm;
      @bottom-left{content:"步时    /    训练影像";font-size:9pt;color:#536258}
      @bottom-right{content:counter(page) "    /    " counter(pages);font-size:9pt;color:#536258}}
    @media print{
      *{print-color-adjust:exact;-webkit-print-color-adjust:exact}
      body{font-size:13px;line-height:1.52}header,section.report{margin:0}
      .report{break-before:page}.report>.accent,header>.accent{border-top:3px solid #75a537;padding-top:11px}
      .report h2{font-size:23px;margin:3px 0 8px}.report h3{font-size:16px;margin:12px 0 5px}
      .lv-stats,.photos,.notes{margin:9px 0}.lv-stats strong{font-size:22px}.lv-stats>div{padding:6px 0}
      figure img{height:222px}figure figcaption,.lv-stats span{font-size:12px}
      table,th,td{font-size:12px}th,td{padding:5px 4px}.lv-tablewrap{overflow:visible}
      header :is(th,td){padding:8px 5px;font-size:13px}header h1{margin:8px 0 6px}
      .lv-plot{max-width:390px;margin:9px auto}.lv-plot svg{height:74px;display:block}
      .lv-plot figcaption,.lv-plot div{font-size:12px}
      .lv-review.model{break-before:page}.analysis-title{display:block;font-size:21px;color:#375b1c;margin-bottom:12px}
      .lv-review.offline>.notes{display:none}.lv-camera,.lv-coach,.lv-note{padding:12px;margin:8px 0}
      .lv-coach p,.lv-finding p,.lv-note p,.lv-camera p{margin:3px 0}
      .lv-coach,.lv-camera,.lv-note,.lv-finding,.lv-note p{font-size:12px}
      .lv-note{margin:0}.lv-camera h3:first-child{margin-top:0}.lv-camera ul{margin:3px 0}
      .lv-finding{margin:10px 0}.lv-finding,.lv-priority,.lv-duration{break-inside:avoid}
      footer{font-size:12px}h2,h3{break-after:avoid}
      .lv-pair:has(.lv-plot){display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);align-items:center;gap:20px;margin:12px 0}
      .lv-pair .lv-plot{width:100%;margin:auto}.lv-pair .lv-plot figcaption{display:block}
      .lv-pair .lv-plot span{display:block;font-size:11px}.lv-pair .lv-plot svg{height:auto}
      .lv-print-issues{display:block;padding:9px 13px;margin-top:14px;background:#f4f7f0;border-radius:10px;font-size:12px}
      .lv-print-issues ul{margin:5px 0}
      .lv-review.model .lv-camera .lv-evidence,.lv-review.model .lv-note p:first-of-type{display:none}
      .lv-review.offline .lv-camera{break-inside:avoid;display:grid;grid-template-columns:1fr 1fr;gap:4px 20px}
      .lv-review.offline .lv-camera h3{grid-row:1;margin:0;font-size:14px}
      .lv-review.offline .lv-camera .lv-evidence .lv-dim{display:none}
      .lv-review.offline .lv-camera ul{padding-left:14px}
      .lv-review.offline .lv-camera li{margin-bottom:3px}
    }
  `;
  function documentHtml(items,setup){
    const name=A.templates[items[0].report.kind].name;
    const title=name+'动作报告';
    const sections=items.map(({report:r,index,images,ai})=>{
      const issues=ai?camera(r,setup).problems:[];
      const photos=r.stages.map((s,i)=>{
        if(!/^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(images[i]))throw Error('关键帧缺失。');
        return '<figure><img src="'+images[i]+'" alt="'+esc(s.label)+'关键帧"><figcaption>'+esc(s.label)+' · '+num(s.time)+' 秒</figcaption></figure>';
      }).join('');
      return '<section class="report" id="rep-'+(index+1)+'"><div class="accent">'+esc(labels[r.source])+(r.manual?' · 已校正':'')+(ai?' · GPT 已解读这四帧':' · 仅本机测量')+
        '</div><h2>第 '+(index+1)+' 次</h2>'+numbers(r)+'<div class="photos">'+photos+'</div>'+
        '<p><small>绿色为可用身体关键点，橙圈为识别到的圆片，蓝色弧线标注可见夹角。空缺处不补画。'+
        (r.diameter?'本次标定外径 '+num(r.diameter,1)+' 厘米。':'')+'</small></p>'+
        '<div class="lv-pair">'+table(r)+chart(r)+'</div>'+observations(r).map(p=>'<p>'+esc(p)+'</p>').join('')+
        (issues.length?'<div class="lv-print-issues"><b>本机检测提示</b><ul>'+issues.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul></div>':'')+
        '<div class="lv-review '+(ai?'model':'offline')+'">'+
        (ai?'<b class="analysis-title">'+name+'　/　第 '+(index+1)+' 次 · 姿势与机位</b>':'')+coach(ai)+
        '<div class="notes">'+stageNotes(r,ai)+'</div>'+cameraHtml(r,setup,ai)+'</div></section>';
    }).join('');
    return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+
      '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; img-src data:; style-src &#39;unsafe-inline&#39;">'+
      '<title>'+title+'</title><style>'+styles+pages+'</style><main><header><div class="accent">步时　/　训练影像</div><h1>'+title+'</h1><p>共收录 '+items.length+' 次动作，'+
      items.filter(x=>x.ai).length+' 次含 GPT 看图解读。画面来自所选视频，未附原片或音轨。</p>'+summary(items)+
      '<p><small>时间为视频中的秒数，关节角为二维估计。阶段名称仅用于定位画面，不能据此判定动作合格。</small></p>'+overview(items)+
      '<footer><b>测量说明</b><p>'+methods+'</p>'+(items[0].report.kind==='deadlift'?'<p>'+velocity+'</p>':'')+'<p>'+limit+'</p></footer></header>'+
      sections+'</main></html>';
  }
  window.ByTimeLiftReport=Object.freeze({num,esc,angle,metrics,labels,angleText,speed,stat,rate,numbers,table,localStage,flags,offer,
    chart,cameraHtml,observations,stageNotes,coach,methods,velocity,limit,reportText,documentHtml});
})();
