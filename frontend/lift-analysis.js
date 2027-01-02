// All distances are in image-height units, times are presentation seconds.
// Neither the image nor these measurements are a source of completed sets.
(() => {
  'use strict';
  const {min,max,abs,hypot,atan2,acos,round,PI} = Math;
  const NUM=Number.isFinite, degrees=180/PI;
  const median=xs=>{const a=xs.filter(NUM).sort((x,y)=>x-y);return a.length?a[Math.floor(a.length/2)]:null};
  const templates={
    deadlift:{name:'硬拉',phases:['预拉','起拉离地','过膝附近','顶部锁定'],up:1,bar:true,body:'下肢'},
    romanian:{name:'罗马尼亚硬拉',phases:['站立准备','下放末端','回拉中段','回到站立'],up:1,body:'下肢'},
    squat:{name:'深蹲',phases:['下蹲前','最低点','起身中段','回到站立'],up:1,body:'下肢'},
    bench:{name:'卧推',phases:['准备下放','最低点','推起中段','推起结束'],up:1,body:'上肢'},
    press:{name:'站姿推举',phases:['架位准备','开始推举','推举中段','头顶伸展'],up:1,body:'上肢'},
    curl:{name:'弯举',phases:['手臂伸展','开始弯举','弯举中段','屈肘末端'],up:1,body:'上肢'},
    other:{name:'其他动作',phases:['准备','开始发力','动作中段','结束'],up:1,body:'全身'}
  };
  const names={trunk:'躯干倾角',hip:'髋角',knee:'膝角',shin:'小腿倾角',arm:'上臂夹角',elbow:'肘角'};
  const ids={shoulder:11,elbow:13,wrist:15,hip:23,knee:25,ankle:27};
  function visible(p){
    return p&&NUM(p.x)&&NUM(p.y)&&p.x>.003&&p.x<.997&&p.y>.003&&p.y<.997&&
      (p.visibility??0)>=.55&&(p.presence??1)>=.5;
  }
  const distance=(a,b,aspect)=>hypot((a.x-b.x)*aspect,a.y-b.y);
  function angle(a,b,c,aspect){
    if(!a||!b||!c)return null;
    const u=distance(a,b,aspect),v=distance(b,c,aspect);
    if(min(u,v)<.025||min(u,v)<.17*max(u,v))return null;
    const cos=((a.x-b.x)*(c.x-b.x)*aspect**2+(a.y-b.y)*(c.y-b.y))/(u*v);
    return acos(max(-1,min(1,cos)))*degrees;
  }
  const tilt=(p,q,aspect)=>!p||!q||distance(p,q,aspect)<.04?null:
    atan2(abs((p.x-q.x)*aspect),abs(q.y-p.y))*degrees;

  function joints(person,side,aspect,bar=null){
    const pts={},hidden=[],labels={shoulder:'肩',elbow:'肘',wrist:'腕',hip:'髋',knee:'膝',ankle:'踝'};
    for(const [name,id] of Object.entries(ids)){
      const p=person?.[id+side];
      const blocked=p&&bar&&(distance(p,bar,aspect)<bar.r*1.02||
        name==='ankle'&&p.y<bar.y+bar.r*.12);
      if(blocked)hidden.push(labels[name]);
      pts[name]=visible(p)&&!blocked?p:null;
    }
    const {shoulder:s,hip:h,knee:k,ankle:a,elbow:e,wrist:w}=pts;
    const validLeg=!a||!k||a.y>k.y+.018&&(!h||distance(k,a,aspect)>.42*distance(h,k,aspect));
    if(!validLeg)pts.ankle=null;
    // A partly covered hip can still support an approximate torso direction
    // from the pose model. Never convert it to an unseen joint angle.
    const estimatedHip=hidden.includes('髋')&&visible(person?.[23+side])?person[23+side]:null;
    const refHip=h||estimatedHip;
    const trunk=s&&refHip&&distance(s,refHip,aspect)>.062&&s.y<refHip.y+.04?tilt(s,refHip,aspect):null;
    return {trunk,estimatedTrunk:!!estimatedHip&&trunk!=null,hip:angle(s,h,k,aspect),knee:validLeg?angle(h,k,a,aspect):null,
      shin:validLeg?tilt(k,a,aspect):null,arm:angle(h,s,e,aspect),elbow:angle(s,e,w,aspect),pts,hidden};
  }
  function primary(sample,aspect){
    const people=(sample.people||[]).map(p=>{
      const size=max(...[0,1].map(i=>visible(p[11+i])&&visible(p[23+i])?distance(p[11+i],p[23+i],aspect):0));
      return {p,size};
    }).sort((a,b)=>b.size-a.size);
    if(!people.length||people[0].size<.059||people[1]?.size>=people[0].size*.72)return null;
    return people[0].p;
  }
  function closest(list,t,check=()=>true){
    let best=null;
    for(const item of list)if(check(item)&&(!best||abs(item.time-t)<abs(best.time-t)))best=item;
    return best;
  }
  function split(list,gap=.27,compatible=()=>true){
    const segments=[];
    let group;
    for(const p of list){
      if(!group||p.time-group.at(-1).time>gap||!compatible(group.at(-1),p)){
        group=[];segments.push(group);
      }
      group.push(p);
    }
    return segments;
  }
  function framesFor(samples,aspect,kind,chosen){
    const people=samples.map(s=>primary(s,aspect));
    const upper=templates[kind].body==='上肢';
    const score=side=>people.reduce((n,p)=>n+(upper?[11,13,15]:[11,23,25,27]).reduce((s,j)=>s+(p?.[j+side]?.visibility||0),0),0);
    const side=[0,1].includes(chosen)?chosen:(score(1)>score(0)?1:0);
    let dx=0,dy=0;
    const frames=samples.map((s,i)=>{
      const person=people[i],cam=s.camera,bar=templates[kind].bar&&s.bar?.score>=.72?s.bar:null;
      if(cam?.ok){dx+=cam.x;dy+=cam.y}
      const raw=joints(person,side,aspect);
      const torso=raw.pts.hip&&raw.pts.shoulder?distance(raw.pts.hip,raw.pts.shoulder,aspect):null;
      return {time:s.time,person,bar,camera:cam,dx,dy,raw,torso,
        m:bar?joints(person,side,aspect,bar):raw,multiple:s.people?.length>1};
    });
    return {side,frames};
  }
  function barSegments(frames,aspect){
    const points=frames.filter(p=>p.bar).map(p=>({...p,x:(p.bar.x-p.dx)*aspect,y:p.bar.y-p.dy,r:p.bar.r}));
    return split(points,.26,(a,b)=>{
      const radius=max(a.r,b.r), step=max(1,(b.time-a.time)*12);
      return min(a.r,b.r)>.79*radius && abs(b.x-a.x)<radius*.76*step && abs(b.y-a.y)<radius*1.15*step;
    });
  }
  function smooth(group){
    return group.map((p,i)=>i&&i+1<group.length?{...p,
      y:median([group[i-1].y,p.y,group[i+1].y]),x:median([group[i-1].x,p.x,group[i+1].x])}:p);
  }
  function picked(frames,target,limit,from,to,prefer='trunk'){
    const poses=frames.filter(p=>p.time>=from&&p.time<=to&&abs(p.time-target)<=limit&&NUM(p.raw[prefer]));
    return closest(poses,target)?.time??target;
  }
  function rising(group,frames,scaled,aspect){
    const reps=[],p=smooth(group);
    if(p.length<7)return reps;
    const scale=median(group.map(q=>q.r));
    if(!(scale>0))return reps;
    const window=(a,b)=>frames.filter(q=>q.time>=a&&q.time<=b);
    for(let i=3;i<p.length;i++){
      // Use the local onset of motion. A global lowest point can be seconds
      // earlier if the camera drifts while the lifter resets the grip.
      if(p[i-3].y-p[i].y<scale*.25||p[i-1].y<p[i].y)continue;
      let low=i-3;
      for(let j=i-4;j>=0&&p[i].time-p[j].time<=.54;j--)if(p[j].y>p[low].y)low=j;
      let high=i,k=i;
      for(;k<p.length;k++){
        if(p[k].y<p[high].y)high=k;
        if(p[k].y-p[high].y>.32*scale||p[k].time-p[high].time>.5||p[k].time-p[low].time>10)break;
      }
      const bottom=p[low],top=p[high],travel=bottom.y-top.y;
      const startLevel=bottom.y-.065*scale;
      let start=low,end=high;
      while(start+1<high&&p[start+1].y>=startLevel)start++;
      while(end>start+1&&p[end-1].y<=top.y+.095*scale)end--;
      const a=p[start],b=p[end],dt=b.time-a.time;
      const before=window(a.time-.65,a.time+.24),after=window(b.time-.09,b.time+.36);
      const startPos=before.filter(q=>q.raw.trunk!=null&&q.raw.trunk>=23&&q.raw.pts.shoulder.y<q.raw.pts.hip.y+.04&&
        (!scaled||q.raw.pts.shoulder.y<a.bar.y-scale*.7&&q.raw.pts.hip.y<a.bar.y+scale*.2&&
          abs(q.raw.pts.hip.x-a.bar.x)*aspect<scale*2.9));
      const finishPos=after.filter(q=>q.raw.trunk!=null&&q.raw.trunk<23&&q.raw.pts.hip.y>q.raw.pts.shoulder.y);
      const aligned=q=>!scaled || (abs(q.raw.pts.hip.x-b.bar.x)*aspect<2.6*scale&&abs(q.raw.pts.hip.y-b.bar.y)<1.55*scale);
      const stableTop=after.filter(q=>!scaled||q.bar&&abs(q.bar.y-q.dy-b.y)<.3*scale).length>=2;
      const movingCamera=window(a.time,b.time).filter(q=>q.camera?.ok&&hypot(q.camera.x*aspect,q.camera.y)>.012);
      if(movingCamera.length<=max(1,dt*3)&&dt>=.31&&dt<=9&&travel>max(.045,scale*1.12)&&travel<5.5*scale&&
          abs(a.x-b.x)<1.9*scale&&startPos.length>=1&&finishPos.some(aligned)&&stableTop){
        // A visible upright posture validates the lift. Time the end by the
        // plateau itself, not by the next frame where a hip is detected.
        const lock=scaled?b:closest(finishPos.filter(aligned),b.time);
        const mid=p.slice(start+1,end).filter(q=>q.y<bottom.y-travel*.22&&q.y>top.y+travel*.12);
        // Compare the same part of the upward travel across repetitions.
        // A knee inferred behind a plate is not evidence of knee passage.
        const target=a.y+.60*(b.y-a.y);
        const midPt=scaled&&mid.length
          ?mid.reduce((best,q)=>abs(q.y-target)<abs(best.y-target)?q:best)
          :closest(mid,a.time+dt*.55)||p[round((start+end)/2)];
        const knee=midPt.m.pts.knee;
        const crossing=scaled&&!!knee&&abs(knee.y-(midPt.y+midPt.dy))<.026;
        const pre=picked(startPos,a.time-.33,.27,max(0,a.time-.65),a.time-.06);
        if(max(frames[0].time,pre)<a.time&&midPt.time>a.time&&midPt.time<lock.time){
          const times=[max(frames[0].time,pre),a.time,midPt.time,lock.time];
          reps.push({times,source:scaled?'plate':'wrist',crossing,manual:false});
        }
      }
      if(travel>scale*.85)i=max(i,k-1);
    }
    return reps;
  }

  function detectDeadlifts(frames,aspect){
    const groups=barSegments(frames,aspect);
    const viaBar=groups.flatMap(g=>rising(g,frames,true,aspect));
    if(viaBar.length||frames.filter(f=>f.bar).length>frames.length*.55)return viaBar;
    // Wrist trajectory is a timing proxy only, never a calibrated measurement.
    const raw=frames.filter(f=>f.raw.pts.wrist&&f.torso>.07);
    const scale=median(raw.map(f=>f.torso))*.48;
    const points=raw.map(f=>({...f,r:scale,x:(f.raw.pts.wrist.x-f.dx)*aspect,y:f.raw.pts.wrist.y-f.dy}));
    return split(points,.22).flatMap(g=>rising(g,frames,false,aspect));
  }

  function otherCycles(frames,kind){
    const rows=[];
    const hinge=kind==='romanian';
    for(const group of split(frames.filter(f=>NUM(f.raw[hinge?'trunk':'elbow'])&&(hinge||f.raw.pts.wrist)),.22)){
      const level=f=>hinge?f.raw.trunk:kind==='curl'?180-f.raw.elbow:f.raw.elbow;
      const init=hinge?20:kind==='curl'?38:116;
      const final=hinge?44:kind==='curl'?92:146;
      let first=null,extreme=null,done=false;
      for(const f of group){
        const value=level(f);
        if(done){if(value<=init){first=f;done=false;extreme=null}continue}
        if(!first){if(value<=init)first=f;continue}
        if(!extreme||value>level(extreme))extreme=f;
        if(level(extreme)-level(first)<10&&value<=init)first=f;
        if(f.time-first.time>12){first=extreme=null;continue}
        if(level(extreme)<final||level(extreme)-level(first)<35)continue;
        if(hinge){
          if(value>max(init,level(first)+8))continue;
          if(f.time-extreme.time>.25&&extreme.time-first.time>.25)
            rows.push({times:[first.time,extreme.time,(extreme.time+f.time)/2,f.time],source:'pose'});
          first=f;extreme=null;
        }else{
          if(value>level(extreme)-9&&f!==group.at(-1))continue;
          const a=first.time,b=extreme.time;
          if(b-a>=.3&&first.raw.pts.wrist.y-extreme.raw.pts.wrist.y>.05)
            rows.push({times:[max(group[0].time,a-.25),a,(a+b)/2,b],source:'pose'});
          done=true;
        }
      }
    }
    return rows.filter(r=>r.times[1]>r.times[0]);
  }
  function analyze(samples,aspect,kind='deadlift',chosen=null){
    if(!Object.hasOwn(templates,kind)||!NUM(aspect)||aspect<=0||samples.length>1500||
       samples.some((s,i)=>!NUM(s.time)||s.time<0||i&&s.time<=samples[i-1].time))throw Error('采样时间或画面比例无效。');
    const {frames,side}=framesFor(samples,aspect,kind,chosen);
    let reps=[];
    if(kind==='deadlift')reps=detectDeadlifts(frames,aspect);
    else if(kind==='squat'||kind==='bench'){
      const analyzer=kind==='squat'?window.ByTimeSquat:window.ByTimeBench;
      const result=analyzer.analyzeSamples(frames.map(f=>({time:f.time,people:f.person?[f.person]:[]})),aspect);
      reps=result.reps.map(r=>{
        const start=r.rise??(kind==='squat'?r.end-r.ascent:r.bottom);
        return {times:[r.start,r.bottom,(start+r.end)/2,r.end],rise:start,source:'pose'};
      });
    }else if(kind!=='other')reps=otherCycles(frames,kind);
    const kept=[];
    for(const r of reps){
      if(kept.length&&r.times[1]<=kept.at(-1).times[3])continue;
      if(r.times.every((t,i)=>NUM(t)&&(!i||t>r.times[i-1])))kept.push(r);
    }
    return {frames,side,aspect,kind,reps:kept.slice(0,40),overflow:kept.length>40,
      coverage:frames.filter(f=>f.person).length/max(1,frames.length)};
  }
  function revise(result,index,times,crossing=null){
    const {frames,reps}=result;
    if(!frames.length||!Array.isArray(times)||times.length!==4||times.some((t,i)=>!NUM(t)||t<frames[0].time-.001||
         t>frames.at(-1).time+.09||i&&t-times[i-1]<.029)||
         reps.some((r,j)=>j!==index&&times[1]<r.times[3]&&times[3]>r.times[1]))
      throw Error('四个时点需按顺序落在分析范围内，且不能与其他次的发力区间重叠。');
    const original=reps[index];
    const row={times:[...times],source:original?.source||'manual',
      crossing:result.kind==='deadlift'&&!!(crossing??original?.crossing),manual:true};
    if(result.kind==='deadlift'){
      const path=trace(result,row);
      if(path&&!path.uncertain)row.source='plate';
      else if(!path&&row.source==='plate')row.source='manual';
    }
    return row;
  }
  function trace(result,row){
    const [a,b]=[row.times[1],row.times[3]];
    const edges=barSegments(result.frames,result.aspect).find(g=>g[0].time<=a+.09&&g.at(-1).time>=b-.09);
    if(!edges)return null;
    const path=smooth(edges).filter(q=>q.time>=a-.0417&&q.time<=b+.0417);
    if(path.length<4||abs(path[0].time-a)>.09||abs(path.at(-1).time-b)>.09)return null;
    const radius=median(path.map(q=>q.r)),start=path[0],end=path.at(-1);
    const travel=start.y-end.y;
    const duration=end.time-start.time;
    if(travel<radius*.65||duration<.15)return null;
    const camera=result.frames.filter(f=>f.time>=a&&f.time<=b);
    const uncertain=camera.some(f=>!f.camera)||camera.filter(f=>f.camera?.ok).length<camera.length*.8||
      path.some(q=>abs(q.r-radius)>radius*.15)||
      path.some((q,i)=>i&&q.time-path[i-1].time>.18)||
      hypot(end.dx-start.dx,end.dy-start.dy)>radius*.7;
    const speeds=[];
    for(let i=1;i<path.length-1;i++){
      const left=path[i-1],right=path[i+1];
      if(right.time-left.time<=.27)speeds.push((left.y-right.y)/(right.time-left.time));
    }
    return {path,diameter:2*radius,travel,uncertain,duration,peak:speeds.length?max(...speeds):null,
      drift:max(...path.map(v=>abs(v.x-start.x)))/(2*radius)};
  }
  function report(result,row,diameter=null){
    const {kind,frames,aspect,side}=result,template=templates[kind];
    const times=row.times,labels=[...template.phases];
    if(kind==='deadlift'&&!row.crossing)labels[2]='提拉中段';
    const stages=times.map((t,i)=>{
      const f=closest(frames,t);
      const m=row.refined?.[i]||f.m;
      return {time:t,label:labels[i],m,bar:f.bar,person:row.people?row.people[i]:f.person,multiple:f.multiple};
    });
    const duration=times[3]-(row.rise??times[1]);
    const track=kind==='deadlift'&&row.source==='plate'?trace(result,row):null;
    const calibrated=track&&!track.uncertain&&NUM(diameter)&&diameter>=10&&diameter<=65;
    const factor=calibrated?diameter/100/track.diameter:null;
    const speed=calibrated?track.travel*factor/track.duration:null;
    const peak=calibrated&&track.peak!=null?max(speed,track.peak*factor):null;
    function rate(key){
      const a=stages[1].m[key],b=stages[3].m[key];
      return NUM(a)&&NUM(b)&&duration>.12 ? abs(b-a)/duration : null;
    }
    const issues=[];
    const evidence=frames.filter(f=>f.time>=times[0]&&f.time<=times[3]);
    if(stages.some(s=>s.m.hidden.length))issues.push('杠铃片可能挡住部分关节，受影响的夹角未列出。');
    if(evidence.some(f=>f.multiple))issues.push('背景有其他人入镜，需核对识别对象。');
    if(evidence.filter(f=>!f.person).length>evidence.length*.2)issues.push('部分画面没有连续跟到同一人，请核对时点。');
    if(evidence.some(f=>f.camera?.ok&&hypot(f.camera.x*aspect,f.camera.y)>.006)||track?.uncertain)
      issues.push('机位移动或片心跟踪不稳定，速度和路径受影响。');
    if(kind==='deadlift'&&!row.crossing)issues.push('没有可靠的过膝时刻，第三帧仅代表提拉中段。');
    if(row.source==='wrist')issues.push('用腕部高度估计起拉时间，不能当作杠铃离地的实测时刻。');
    if(stages.some(s=>s.m[template.body==='上肢'?'elbow':'hip']==null))issues.push('有关键点不清晰，缺失值不参与角速度计算。');
    return {kind,side,aspect,times,stages,duration,track,speed,peak,diameter:calibrated?diameter:null,
      trunkRate:rate('trunk'),elbowRate:rate('elbow'),hipRate:rate('hip'),issues,source:row.source,manual:!!row.manual};
  }
  window.ByTimeLiftAnalysis=Object.freeze({analyze,revise,report,joints,templates,names,closest,angle,visible});
})();
