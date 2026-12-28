/* Fixed portrait artwork. This canvas is both the preview and the file source. */
(() => {
  'use strict';
  const width=1080,height=1440,pad=54,right=width-pad,inner=width-2*pad;
  const lime='#b1f561', blue='#9fceff', white='#f3f6f0', muted='#b5bfb1', ink='#12170f';
  const fmt=n=>Number(n).toLocaleString('zh-CN',{maximumFractionDigits:4});
  const kg=n=>fmt(n)+' 公斤';
  const date=d=>d.replace(/^(\d{4})-(\d\d)-(\d\d)$/,(_,y,m,a)=>y+'年'+Number(m)+'月'+Number(a)+'日');
  const short=d=>Number(d.slice(5,7))+'月'+(d.length===7?'':Number(d.slice(8,10))+'日');
  const span=r=>r.start===r.end?date(r.start):date(r.start)+' — '+(r.start.slice(0,4)===r.end.slice(0,4)?short(r.end):date(r.end));
  const sign=n=>n>0?'+'+fmt(n):n<0?'−'+fmt(-n):'0';
  const font='Arial, "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", sans-serif';
  const logo='M12 5h22c4.7 0 6.2 4.3 3.4 8.3l-5.1 7.1 7.3-.1L25.3 39H13.7L26 22.6H15L3 39H0l12.2-18.6 12.3-.1 5.8-7.7H6.2z M40.3 5h7.4l-9.4 13h-7.4z';

  function pen(c){
    function type(text,x,y,size,color=white,weight=600,max=inner,align='left',min=22){
      let value=String(text);
      c.font=weight+' '+size+'px '+font;
      while(size>min&&c.measureText(value).width>max)c.font=weight+' '+(--size)+'px '+font;
      if(c.measureText(value).width>max){
        const chars=Array.from(value);
        while(chars.length&&c.measureText(chars.join('')+'…').width>max)chars.pop();
        value=chars.join('')+'…';
      }
      c.fillStyle=color;c.textAlign=align;c.textBaseline='middle';c.fillText(value,x,y);
    }
    function rect(x,y,w,h,color,r=0){
      c.fillStyle=color;c.beginPath();
      if(r)c.roundRect(x,y,w,h,r);else c.rect(x,y,w,h);
      c.fill();
    }
    return {type,rect};
  }

  function header(c,report,period,training,extra,project=false,focus=false){
    const {rect,type}=pen(c);
    const hasOther=extra.some(p=>p.key==='nutrition'||p.key==='weight'||p.key==='trend');
    const subject=training&&!hasOther?'训练':!training&&extra.length===1?extra[0].title:'记录';
    const title=focus?(report.start===report.end?'单组记录':'单组对照'):period==='day'?(subject==='训练'?'训练日志':subject==='记录'?'每日记录':subject):(period==='week'?'这一周':'这一年')+'的'+subject;
    const demo=report.mode==='demo';
    rect(0,0,width,height,'#111511');
    const wash=c.createLinearGradient(0,0,width,290);
    wash.addColorStop(0,'#252e20');wash.addColorStop(1,'#151c16');
    rect(0,0,width,training?288:156,wash);
    c.save();c.transform(1,0,-.45,1,0,0);
    for(let i=0;i<7;i++)rect(840+i*53,0,30,training?288:156,'#ffffff05');
    c.restore();
    rect(pad,0,135,9,lime);
    c.save();c.translate(pad,52);c.scale(1.15,1.15);c.fillStyle=lime;c.fill(new Path2D(logo));c.restore();
    type('步时',pad+72,79,36,lime,700);
    rect(229,59,2,40,'#64715e');
    type(title,255,79,44,white,750,365);
    type(span(report),right,78,29,muted,500,390,'right');
    rect(pad,1377,inner,2,'#313b30');
    type(demo?'BT 步时  /  演示数据':training||focus?'BT 步时  /  训练记录':'BT 步时  /  个人记录',pad,1409,24,muted,500,325);
    if(project)type('github.com/ByTime-lab/by-time',right-136,1409,24,muted,500,475,'right');
    type('01   /   01',right,1409,23,lime,700,230,'right');
    return ['步时'+(demo?' · 演示数据':''),title,span(report)];
  }

  function metrics(c,s,period){
    const {rect,type}=pen(c);
    const stats=[[s.workoutCount,'动作（项）'],[s.sets,'完成（组）'],[s.volume,s.unknownSets?'负重未填全（公斤）':'正式组量（公斤）']];
    const columns=[pad,330,623];
    stats.forEach(([value,label],i)=>{
      if(i)rect(columns[i]-47,157,2,91,'#394534');
      type(value==null?'—':fmt(value),columns[i],190,i===2?68:74,i===2?lime:white,750,i===2?402:235);
      type(label,columns[i],250,25,muted,500);
    });
    const sc=[period!=='day'?fmt(s.trainingDays)+' 个训练日':'',
      s.warmup?'热身 '+fmt(s.warmup)+' 组':'',s.work?'正式 '+fmt(s.work)+' 组':'',
      s.mobility?'活动度 '+fmt(s.mobility)+' 组':''].filter(Boolean).join('    ');
    type(sc,pad,331,26,muted,600,690);
    const shown='已选动作';
    type(shown,right,331,25,lime,650,265,'right');
    rect(pad,370,inner,2,'#394534');
    return ['训练内容',s.trainingDays+' 个训练日 · '+s.workoutCount+' 个动作 · '+s.sets+' 组 · 正式组量 '+(s.volume==null?'未确定':kg(s.volume)),sc,shown];
  }

  function intensity(m){
    if(m.peak)return [fmt(m.peak),'最高负重 · 公斤'];
    if(m.meters)return [fmt(m.meters),'累计 · 米'];
    if(m.seconds)return m.seconds>=120?[fmt(m.seconds/60),'累计 · 分钟']:[fmt(m.seconds),'累计 · 秒'];
    if(m.reps)return [fmt(m.reps),'累计 · 次'];
    return [fmt(m.sets),'完成 · 组'];
  }

  function prescription(m,period){
    const extra=m.unknownSets?' · 负重未填全':'';
    if(period!=='day')return m.count+' 天 · '+m.sets+' 组'+(m.volume?' · 训练量 '+kg(m.volume):'')+extra;
    if(m.runs.length===1){
      const r=m.runs[0],detail=r.detail.replace(/^[\d.]+ 公斤 · /,'');
      return (m.phase==='warmup'?'热身　':m.phase==='mobility'?'活动度　':'')+detail+extra;
    }
    const details=[];
    if(m.warmup)details.push('热身 '+m.warmup+' 组');
    if(m.mobility)details.push('活动度 '+m.mobility+' 组');
    const working=m.runs.filter(r=>!['warmup','mobility'].includes(r.phase));
    if(working.length<=2){
      for(const r of working){
        const role=r.phase==='top'?'顶单':r.phase==='backoff'?'回退':'正式';
        details.push(role+' '+r.detail.replace(' · 1 组 × ',' × ').replace(' · ',' '));
      }
    }else details.push('正式 '+m.work+' 组'+(m.reps?' · '+m.reps+' 次':''));
    return details.join('　')+extra;
  }

  function action(c,m,period,y,h,index,large){
    const {type,rect}=pen(c),center=y+h/2,accent=m.phase==='warmup'?blue:lime;
    const size=Math.min(large?198:142,h-14),left=pad+size+28;
    rect(pad,center-size/2,size,size,m.phase==='warmup'?'#1c2931':'#202a1d',Math.min(30,size/5));
    if(!window.ByTimeExerciseMotion.draw(c,m,pad,center-size/2,size,accent)){
      type(String(index+1).padStart(2,'0'),pad+size/2,center,48,accent,700,size,'center');
    }
    const [value,unit]=intensity(m),wide=right-left-222;
    const detail=prescription(m,period);
    const tall=h>=194;
    type(m.name,left,center-(tall?40:23),large?44:38,white,700,wide);
    type(detail,left,center+(tall?12:26),large?32:28,muted,500,wide,'left',22);
    type(value,right,center-(tall?34:19),large?62:52,accent,750,210,'right');
    type(unit,right,center+(tall?17:28),23,muted,500,211,'right');
    if(tall){
      const parts=[m.warmup,m.work,m.mobility],colors=[blue,lime,'#c1a3ff'];
      let xx=left;
      for(let i=0;i<parts.length;i++){
        if(!parts[i])continue;
        const length=(right-left)*parts[i]/m.sets;
        rect(xx,center+52,Math.max(2,length-4),7,colors[i],3);xx+=length;
      }
    }
    return m.name+' · '+detail+' · '+unit+' '+value;
  }

  function featured(c,m,period,y,h,index){
    const {type,rect}=pen(c);
    const solo=h>=720,size=solo?310:214;
    const cy=y+(solo?204:132),accent=m.phase==='warmup'?blue:lime;
    const x=pad+size+40,available=right-x;
    rect(pad,cy-size/2,size,size,'#222d20',38);
    if(!window.ByTimeExerciseMotion.draw(c,m,pad,cy-size/2,size,accent)){
      type(String(index+1).padStart(2,'0'),pad+size/2,cy,72,accent,700,size,'center');
    }
    const [number,unit]=intensity(m);
    type(m.name,x,cy-(solo?93:65),solo?60:46,white,700,available);
    type(number,x,cy+(solo?7:2),solo?92:68,accent,750,available*.6);
    type(unit,right,cy+(solo?18:6),28,muted,500,available*.38,'right');
    const detail=prescription(m,period);
    type(detail,x,cy+(solo?100:71),32,muted,500,available);
    const intro=y+(solo?426:277),bottom=y+h-36;
    const byWeight=m.runs.some(r=>r.weight>0);
    const field=byWeight?'weight':m.meters?'meters':m.seconds?'seconds':m.reps?'reps':null;
    const eachSide=field!=='weight'&&m.runs.some(r=>r.perSide);
    const title=byWeight?'每组负重（公斤）':'每组'+(m.meters?'距离（米）':m.seconds?'用时（秒）':m.reps?'次数':'完成情况')+(eachSide?' · 单侧计':'');
    const value=r=>field?r[field]:1;
    const points=[];
    for(const run of m.runs){
      for(let i=0;i<run.sets&&points.length<12;i++)points.push(run);
      if(points.length===12)break;
    }
    const max=Math.max(1,...points.map(p=>value(p)||0));
    const phases=[m.warmup?'热身 '+m.warmup+' 组':'',m.work?'正式 '+m.work+' 组':'',m.mobility?'活动度 '+m.mobility+' 组':''].filter(Boolean).join(' · ');
    const range=points.length<m.sets?'前 '+points.length+' 组':phases;
    rect(pad,intro,inner,2,'#394534');
    type(title,pad,intro+44,29,white,600,440);
    type(range,right,intro+44,26,muted,500,515,'right');
    const step=inner/Math.max(4,points.length);
    const shift=(inner-step*points.length)/2;
    const high=Math.max(14,Math.min(280,bottom-intro-150));
    points.forEach((p,i)=>{
      const n=value(p),x=pad+shift+step*(i+.5),barW=Math.min(128,step*.74);
      const color=p.phase==='warmup'?blue:p.phase==='mobility'?'#c1a3ff':lime;
      const bh=Math.max(6,(n||0)/max*high);
      const base=bottom-38;
      rect(x-barW/2,base-bh,barW,bh,n==null?'#566053':color,Math.min(9,bh/2));
      type(n==null?'—':byWeight||m.meters||m.seconds||m.reps?fmt(n):'完成',x,base-bh-22,28,color,650,step-6,'center',18);
      type('第 '+(i+1)+' 组',x,base+27,23,muted,500,step-6,'center',17);
    });
    return [m.name,detail,unit+' '+number,title,range,points.map(p=>value(p)??'—').join('、')].join(' · ');
  }

  function standalone(c,report,part,alt){
    const {rect,type}=pen(c);
    const {title,value,lines,key}=part;
    const center=width/2;
    alt.push(title,value);
    if(key==='trend'){
      type(title,pad,285,58,white,700);
      type('灰色为缺记 · 黄色为部分摄入',pad,405,32,muted,500);
      plot(c,report,565,640,alt);
      return;
    }
    if(key==='nutrition'){
      const s=report.summary;
      type('餐食汇总',pad,285,44,muted,650);
      type(s.energyDays?fmt(s.kcal):'—',pad,505,180,lime,800,758);
      type('千卡',right,569,53,white,600,165,'right');
      type(s.energyDays?'已记录能量'+(s.partialDays?' · 部分记录尚未记完':''):'能量未填',pad,699,37,muted,550);
      rect(pad,808,inner,2,'#394534');
      const captions=[['记录餐数',s.meals+' 餐'],['记录天数',s.mealDays+' 天'],['能量已记完',s.validDays+' 天']];
      for(const [i,[label,amount]] of captions.entries()){
        type(label,pad,920+i*146,39,muted,600,400);
        type(amount,right,920+i*146,55,white,700,516,'right');
        alt.push(label+' '+amount);
      }
      return;
    }
    if(key==='weight'){
      const w=report.weight,rows=report.days.map((day,i)=>({...day,i})).filter(d=>d.weight!=null);
      type('最近测量　'+date(w.lastDate),pad,280,39,muted,600);
      type(fmt(w.last),pad,440,187,lime,800,728);
      type('公斤',right,482,54,white,600,202,'right');
      rect(pad,596,inner,2,'#384736');
      if(rows.length===1){
        // One observation gives no trend. Use a scale symbol rather than making one up.
        c.save();c.translate(center,940);c.strokeStyle='#536549';c.lineWidth=6;
        c.beginPath();c.arc(0,0,238,0,Math.PI*2);c.stroke();
        for(let i=0;i<60;i++){
          c.rotate(Math.PI/30);
          rect(-2,-222,4,i%5?11:29,i%5?'#5c6956':lime,2);
        }
        c.restore();
        type('1 次',center,909,84,white,700,310,'center');
        type('本期测量',center,1000,37,muted,500,300,'center');
      }else{
        type('变化　'+sign(w.change)+' 公斤',pad,672,46,white,700,640);
        type(w.count+' 次测量',right,676,33,muted,500,300,'right');
        const weights=rows.map(row=>row.weight),min=Math.min(...weights),max=Math.max(...weights);
        const lower=min-.5,upper=max+.5;
        const left=pad+138,wide=inner-156;
        for(const [i,n] of [upper,(lower+upper)/2,lower].entries()){
          type(fmt(n),pad,825+170*i,27,muted,500,119);
          rect(left,825+170*i,wide,2,'#354032');
        }
        rows.forEach(row=>{
          const x=left+wide*(row.i-rows[0].i)/(rows.at(-1).i-rows[0].i);
          const y=825+340*(upper-row.weight)/(upper-lower);
          c.fillStyle=lime;c.beginPath();c.arc(x,y,rows.length>60?5:10,0,Math.PI*2);c.fill();
        });
        type(short(w.firstDate)+' · '+kg(w.first),left,1240,30,muted,500,380);
        type(short(w.lastDate)+' · '+kg(w.last),right,1240,30,muted,500,380,'right');
        alt.push('实测体重（公斤）',...rows.map(d=>short(d.date)+' '+d.weight));
      }
      return;
    }
    type(title,pad,253,36,muted,600);
    type(value,pad,369,84,lime,750);
    const rows=lines.slice(0,8),more=lines.length-rows.length;
    const step=Math.min(182,797/Math.max(rows.length,1));
    const start=463+Math.min(180,(816-step*rows.length)/2);
    rows.forEach((line,i)=>{
      const y=start+step*i;
      rect(pad,y,inner,2,'#354032');
      type(String(i+1).padStart(2,'0'),pad,y+step*.5,38,lime,700,80);
      type(line,pad+105,y+step*.5,rows.length<4?46:39,white,600,inner-110);
    });
    alt.push(...rows);
    if(more){
      type('另 '+more+' 项',right,1324,28,muted,500,240,'right');
      alt.push('另 '+more+' 项');
    }
  }
  function supplements(r,chosen,period,actions){
    // The picker also scopes records and trends when the training block is hidden.
    const included=row=>actions.some(m=>m.exerciseId===row.exerciseId);
    const records=r.improvements.filter(included),weights=r.loadChanges.filter(included);
    const parts=[],s=r.summary,w=r.weight;
    const add=(key,title,value,lines=[])=>{if(chosen.includes(key))parts.push({key,title,value,lines})};
    if(s.meals){
      add('nutrition','饮食',s.meals+' 餐 · '+(s.energyDays?fmt(s.kcal)+' 千卡'+(s.incompleteMeals?'（已知部分）':''):'未填能量'));
    }
    if(records.length){
      const changes=records.map(i=>i.name+' · '+kg(i.previous)+' → '+kg(i.weight)+'（+'+kg(i.delta)+'）');
      add('pr','个人纪录提升',records.length+' 项',changes);
    }
    if(weights.length){
      const loads=weights.map(i=>i.name+' · '+kg(i.first)+' → '+kg(i.last)+'（'+sign(i.delta)+' 公斤）');
      add('load','动作负重变化',weights.length+' 项',loads);
    }
    if(w.count)add('weight','体重变化',w.change==null?kg(w.last):kg(w.first)+' → '+kg(w.last)+'（'+sign(w.change)+' 公斤）');
    if(period!=='day'&&(s.energyDays||s.trainingDays))add('trend','饮食与训练趋势',period==='week'?'每日记录':'每月记录');
    return parts;
  }

  function plot(c,r,y,h,alt){
    const {type,rect}=pen(c),points=r.trend;
    const half=(inner-36)/2;
    for(const [i,key,label,color] of [[0,'kcal',points.length===12?'日均摄入（千卡）':'摄入（千卡）',lime],[1,'volume','训练量（公斤）',blue]]){
      const x=pad+i*(half+36),high=Math.max(0,...points.map(t=>t[key]||0)),step=half/points.length;
      const peak=points.some(t=>t[key]!=null)?'最高 '+fmt(high):'暂无记录';
      type(label,x,y+24,22,muted,500,half*.57);
      type(peak,x+half,y+24,22,color,600,half*.42,'right');
      const bottom=y+h-37;
      points.forEach((point,j)=>{
        const value=point[key],bh=value==null?3:Math.max(5,(h-80)*value/(high||1));
        const shade=value==null?'#4f5c50':key==='kcal'&&point.partial?'#bfaa67':color;
        rect(x+j*step+4,bottom-bh,step-8,bh,shade,2);
      });
      type(short(points[0].date),x,bottom+20,21,muted,500,120);
      type(short(points.at(-1).date),x+half,bottom+20,21,muted,500,120,'right');
      alt.push(label+'　'+peak+'　'+points.map(t=>short(t.date)+(t[key]==null?'无记录':fmt(t[key])+(key==='kcal'&&t.partial?'（部分）':''))).join('、'));
    }
  }

  function footer(c,r,extra,top,space,alt){
    const {type,rect}=pen(c),trend=extra.some(x=>x.key==='trend'),sections=extra.filter(x=>x.key!=='trend');
    const chart=trend?Math.min(space-sections.length*58,Math.max(164,Math.min(420,space*.4))):0;
    let room=space-chart;
    for(const [i,part] of sections.entries()){
      const h=room/(sections.length-i);
      const rows=Math.max(0,Math.min(part.lines.length,Math.floor((h-65)/45)));
      const expanded=h>=105&&rows>0;
      const label=part.title;
      const lines=part.lines.slice(0,expanded?rows:1);
      const remaining=part.lines.length-lines.length;
      const more=remaining?'　另 '+remaining+' 项':'';
      const headline=part.value+more;
      const value=expanded||!lines.length?headline:part.value+'　'+lines[0]+more;
      rect(pad,top,inner,2,'#394534');
      const center=top+(expanded?32:h/2);
      type(label,pad,center,h>100?32:26,lime,650,231);
      type(value,right,center,h>100?36:27,white,600,inner-243,'right');
      if(expanded)lines.forEach((line,j)=>type(line,pad,top+81+j*45,29,muted,500));
      alt.push(label,headline,...lines);
      top+=h;room-=h;
    }
    if(trend){
      const partial=r.trend.some(t=>t.partial);
      const chartNote='灰色为缺记'+(partial?' · 黄色为部分摄入':'');
      rect(pad,top,inner,2,'#394534');
      type('饮食与训练趋势',pad,top+25,25,white,650);
      type(chartNote,right,top+25,21,muted,500,530,'right');
      alt.push('饮食与训练趋势',chartNote);
      plot(c,r,top+43,chart-43,alt);
    }
  }

  // Aggregate only already-calculated actual loads. A hidden movement must
  // not contribute to the number of days, titles, totals, bars or text.
  function selectedReport(r,selected){
    const ids=new Set(selected.map(m=>m.exerciseId));
    const summary={...r.summary,workoutCount:ids.size,trainingDays:0};
    for(const k of ['sets','warmup','work','mobility'])summary[k]=selected.reduce((n,m)=>n+m[k],0);
    const groups=new Map(),all=[];
    for(const day of r.days){
      const rows=day.workouts.filter(w=>w.actualSets&&ids.has(w.exerciseId));
      if(rows.length)summary.trainingDays++;
      const key=r.trend[0]?.date.length===7?day.date.slice(0,7):day.date;
      if(!groups.has(key))groups.set(key,[]);
      for(const row of rows){
        if((row.phase||'work')!=='work'||(row.measure||'reps')!=='reps')continue;
        groups.get(key).push(row);all.push(row);
      }
    }
    const volume=rows=>!rows.length||rows.some(w=>!Number.isFinite(w.volume))?null:
      Math.round(rows.reduce((n,w)=>n+w.volume,0)*100)/100;
    summary.volume=volume(all);
    summary.unknownSets=all.some(w=>!Number.isFinite(w.volume));
    return {...r,summary,trend:r.trend.map(t=>({...t,volume:volume(groups.get(t.date)||[])}))};
  }
  function make(original,selection,period,ids,project=false){
    const selected=original.movements.filter(m=>ids.has(m.exerciseId)).slice(0,6);
    const report=selectedReport(original,selected),s=report.summary;
    const actions=selection.includes('training')?selected:[];
    const extra=supplements(report,selection,period,selected);
    if(!actions.length&&!extra.length)return null;
    const canvas=document.createElement('canvas');
    canvas.width=width;canvas.height=height;
    canvas.setAttribute('aria-hidden','true');
    const c=canvas.getContext('2d',{alpha:false}),{rect}=pen(c);
    const alt=header(c,report,period,actions.length,extra,project);
    const top=actions.length?372:188,area=1354-top;
    const minExtra=extra.reduce((sum,p)=>sum+(p.key==='trend'?164:58),0);
    if(!actions.length&&extra.length===1){
      standalone(c,report,extra[0],alt);
    }else{
      const preferred=extra.reduce((sum,p)=>sum+(p.key==='trend'?264:Math.min(365,85+50*p.lines.length)),0);
      const space=extra.length?Math.max(minExtra,Math.min(preferred,area-actions.length*174)):0;
      if(actions.length){
        alt.push(...metrics(c,s,period));
        const rowHeight=(area-space)/actions.length;
        actions.forEach((m,i)=>{
          const y=top+rowHeight*i;
          if(i)rect(pad,y,inner,2,'#313b30');
          alt.push(rowHeight>=463?featured(c,m,period,y,rowHeight,i):action(c,m,period,y,rowHeight,i,actions.length<=4));
        });
      }
      if(extra.length)footer(c,report,extra,1354-(actions.length?space:area),actions.length?space:area,alt);
    }
    const description=document.createElement('span');
    description.className='sr-only';
    description.textContent=alt.join('\n');
    const lines=[...alt.slice(0,3),...actions.map(m=>m.name+' · '+prescription(m,period)+' · '+intensity(m).join(' '))];
    if(actions.length)lines.push(s.sets+' 组'+(s.volume==null?'':' · 正式组量 '+kg(s.volume)));
    for(const e of extra)lines.push(e.title+' · '+e.value+(e.lines[0]?' · '+e.lines[0]:''));
    return {canvas,description,text:lines.join('\n')};
  }
  function comparison(data,selection,project=false){
    const {name,exerciseId,reps,perSide,weight,previous}=data;
    const showChange=previous&&selection.includes('comparison');
    const canvas=document.createElement('canvas');
    canvas.width=width;canvas.height=height;canvas.setAttribute('aria-hidden','true');
    const c=canvas.getContext('2d',{alpha:false}),{type,rect}=pen(c);
    const alt=header(c,{mode:data.mode,start:showChange?previous.date:data.date,end:data.date},'day',0,[],project,true);
    const dose='正式组  /  '+fmt(reps)+' 次'+(perSide?'（每侧）':'');
    const title=selection.includes('movement')?name:'力量训练';
    const diff=showChange?previous.delta:null;
    const change=showChange?(diff===0?'与上次持平':sign(diff)+' 公斤'):'本次实测';
    const showIcon=selection.includes('movement')&&selection.includes('icon');
    const area=showIcon?644:inner;
    type(title,pad,286,80,white,750,area);
    type(dose,pad,393,40,muted,550,area);
    if(showIcon){
      rect(right-278,186,278,278,'#212d1c',42);
      window.ByTimeExerciseMotion.draw(c,{exerciseId,name},right-269,195,260,lime);
    }
    type(fmt(weight),pad,654,229,lime,800,735);
    const unitX=Math.min(right-140,pad+c.measureText(fmt(weight)).width+36);
    type('公斤',unitX,695,57,white,700,136);
    rect(pad,821,inner,2,'#394534');
    type(change,pad,915,61,white,700,563);
    type(showChange?'上次同次数 · 已知最高':'本组负重',right,921,32,muted,550,366,'right');
    const high=Math.max(weight,showChange?previous.weight:0,1);
    function bar(label,value,y,color){
      type(label,pad,y,35,muted,550,139);
      const left=pad+141,w=inner-395;
      rect(left,y-13,w,26,'#354331',13);
      if(value>0)rect(left,y-13,Math.max(4,w*value/high),26,color,13);
      type(kg(value),right,y,39,color,650,232,'right');
    }
    if(showChange)bar('上次',previous.weight,1083,blue);
    bar('本次',weight,showChange?1230:1138,lime);
    alt.push(title,dose,showChange?'上次 '+kg(previous.weight)+' → 本次 '+kg(weight)+' · '+change:'本次 '+kg(weight));
    const description=document.createElement('span');
    description.className='sr-only';
    description.textContent=alt.join('\n');
    return {canvas,description,text:alt.join('\n')};
  }
  window.ByTimeShareCard=Object.freeze({make,comparison});
})();
