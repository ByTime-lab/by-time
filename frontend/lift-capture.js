// Selected files stay in this view. Only approved, rendered stills can reach the
// separate desktop image-review bridge, never a File, source URL or audio.
(() => {
  'use strict';
  const {min,max,round,abs,hypot}=Math;
  const check=s=>{if(s.aborted)throw new DOMException('已停止','AbortError')};
  const canvas=(w,h)=>Object.assign(document.createElement('canvas'),{width:round(w),height:round(h)});
  const median=a=>a.sort((x,y)=>x-y)[Math.floor(a.length/2)];
  const decoder=()=>window.pywebview?.api?.lift_video;
  function encode(bytes){
    const parts=[];
    for(let i=0;i<bytes.length;i+=16384)parts.push(String.fromCharCode(...bytes.subarray(i,i+16384)));
    return btoa(parts.join(''));
  }
  async function convert(file,signal,progress){
    const bridge=decoder(),key=crypto.randomUUID();
    if(!bridge)throw Error('没有解出视频画面。可用步时桌面版打开手机视频，或换用常用视频编码。');
    const call=async(action,data=null)=>{
      check(signal);
      const response=await bridge(action,key,data);
      check(signal);
      if(!response||response.error)throw Error(response?.error||'未能完成本机视频转换。');
      return response;
    };
    const cancel=()=>{bridge('cancel',key,null).catch(()=>{})};
    let done=false;
    try{
      signal.addEventListener('abort',cancel,{once:true});
      await call('start',file.size);
      const length=512*1024;
      for(let i=0;i<file.size;i+=length){
        const bytes=new Uint8Array(await file.slice(i,i+length).arrayBuffer());
        await call('push',encode(bytes));
        progress('正在本机读取手机视频',.18*(i+bytes.length)/file.size);
      }
      progress('正在本机解码，去除音轨和文件信息',.2);
      const {bytes}=await call('encode');
      if(!Number.isInteger(bytes)||bytes<=0||bytes>64*1024*1024)throw Error('本机解码结果不完整。');
      const pieces=[];
      let read=0;
      while(read<bytes){
        const part=atob((await call('read')).chunk);
        if(!part.length||read+part.length>bytes)throw Error('读取失败，请重新打开视频。');
        const out=new Uint8Array(part.length);
        for(let i=0;i<part.length;i++)out[i]=part.charCodeAt(i);
        pieces.push(out);read+=part.length;
        progress('正在准备无声预览',.5+.5*read/bytes);
      }
      done=true;
      return new Blob(pieces,{type:'video/mp4'});
    }finally{
      signal.removeEventListener('abort',cancel);
      if(!done)cancel();
    }
  }

  function load(video,src,signal){
    check(signal);
    return new Promise((res,rej)=>{
      const finish=e=>{
        clearTimeout(timer);
        video.onloadeddata=video.onerror=null;
        signal.removeEventListener('abort',abort);
        if(e)rej(e);else res();
      };
      const fail=()=>finish(Error('无法读取视频画面，请改用常见格式。'));
      const abort=()=>finish(new DOMException('已停止','AbortError'));
      const timer=setTimeout(fail,13000);
      video.muted=true;video.preload='auto';video.playsInline=true;
      video.onloadeddata=()=>video.videoWidth&&video.videoHeight?finish():fail();
      video.onerror=fail;
      signal.addEventListener('abort',abort,{once:true});
      video.src=src;video.load();
    });
  }
  async function phoneFormat(file){
    // HEVC frame seeking differs between Windows decoder installations. Use
    // the same local 30 Hz preview for analysis and for the visible player.
    const count=512*1024;
    for(const start of file.size<=count?[0]:[0,file.size-count]){
      const data=new TextDecoder('latin1').decode(await file.slice(start,start+count).arrayBuffer());
      if(/(?:hvc1|hev1)/.test(data)&&data.includes('hvcC'))return true;
    }
    return false;
  }
  async function open(file,video,signal,progress){
    if(!file||file.size<=0||file.size>200*1024**2)throw Error('请使用不超过二百兆字节的视频。');
    let src=URL.createObjectURL(file),converted=false;
    const clear=()=>{video.pause();video.removeAttribute('src');video.load();URL.revokeObjectURL(src)};
    try{
      const canConvert=!!decoder()&&(/\.(mp4|mov|m4v)$/i.test(file.name)||['video/mp4','video/quicktime'].includes(file.type));
      const phone=canConvert&&await phoneFormat(file);
      async function preview(){
        const local=await convert(file,signal,progress);
        check(signal);
        clear();
        src=URL.createObjectURL(local);
        await load(video,src,signal);converted=true;
      }
      try{
        if(phone)await preview();
        else await load(video,src,signal);
      }catch(error){
        check(signal);
        if(phone){
          clear();src=URL.createObjectURL(file);
          await load(video,src,signal);
        }else if(canConvert)await preview();
        else throw error;
      }
      if(video.duration===Infinity){
        await window.ByTimeSquat.seek(video,61,signal);
        await window.ByTimeSquat.seek(video,0,signal);
      }
      check(signal);
      if(!Number.isFinite(video.duration)||video.duration<1||video.duration>60.01)
        throw Error('请截取一至六十秒的原速片段，保留动作前后各一小段。');
      return {src,converted,duration:video.duration,aspect:video.videoWidth/video.videoHeight,clear};
    }catch(e){clear();throw e}
  }

  function region(aspect,bar){
    if(!bar||bar.score<.76||bar.r<.037||bar.r>.16||bar.y<.33||bar.x<.13||bar.x>.87)return null;
    const w=min(1,bar.r*5.15/aspect),h=min(1,bar.r*8.65);
    return {x:min(1-w,max(0,bar.x-w*.5)),y:min(1-h,max(0,bar.y-4.95*bar.r)),w,h};
  }
  function project(points,roi){
    return points.map(p=>({...p,x:roi.x+p.x*roi.w,y:roi.y+p.y*roi.h}));
  }
  function crop(source,box,target,limit=540){
    const w=source.videoWidth||source.width,h=source.videoHeight||source.height;
    const W=w*box.w,H=h*box.h,k=min(1,limit/max(W,H));
    if(target.width!==round(W*k))target.width=max(1,round(W*k));
    if(target.height!==round(H*k))target.height=max(1,round(H*k));
    target.getContext('2d',{alpha:false}).drawImage(source,box.x*w,box.y*h,W,H,0,0,target.width,target.height);
    return target;
  }
  const full={x:0,y:0,w:1,h:1};
  async function inspect(clip,kind,start,end,signal,progress){
    const {seek,createDetector,sampleRate}=window.ByTimeSquat;
    if(!(start>=0&&end<=clip.duration+.02&&end-start>=.8))throw Error('请检查分析起止时间，至少保留一秒。');
    const video=document.createElement('video'),work=canvas(2,2),body=canvas(2,2);
    const track=kind==='deadlift'?window.ByTimeLiftTrack.create():null;
    let detector;
    try{
      await load(video,clip.src,signal);
      check(signal);
      progress('正在加载本机姿态模型',0);
      detector=await createDetector({crop:!!track,singleFrame:!!track});
      const frames=[],total=Math.max(1,Math.floor((end-start)*sampleRate));
      for(let n=0;n<total;n++){
        const time=start+n/sampleRate;
        await seek(video,time,signal);
        check(signal);
        crop(video,full,work,640);
        const extra=track?track(work):{};
        const roi=region(clip.aspect,extra.bar);
        const image=roi?crop(video,roi,body):work;
        const landmarks=track?detector.detect(image).landmarks:detector.detectForVideo(image,round(time*1000)).landmarks;
        frames.push({time,...extra,people:roi?landmarks.map(p=>project(p,roi)):landmarks});
        if(n%3===0||n===total-1){
          progress('正在定位动作和关键帧',(n+1)/total);
          await new Promise(resolve=>setTimeout(resolve,0));
        }
      }
      check(signal);
      return frames;
    }finally{
      detector?.close();
      video.removeAttribute('src');video.load();
      work.width=body.width=1;
    }
  }

  function framing(stages,aspect){
    const bars=stages.map(s=>s.bar).filter(Boolean);
    if(bars.length>=3){
      const r=median(bars.map(b=>b.r));
      const h=min(1,r*8.4),w=min(1,r*4.1/aspect);
      if(h>.33&&w>.22)return {
        x:max(0,min(1-w,median(bars.map(b=>b.x))-w*.53)),
        y:max(0,min(1-h,max(...bars.map(b=>b.y))-r*6.78)),w,h
      };
    }
    const pts=stages.flatMap(s=>(s.person||[]).filter(window.ByTimeLiftAnalysis.visible));
    if(pts.length<8)return full;
    const margin=.085;
    const x=max(0,min(...pts.map(p=>p.x))-margin/aspect),y=max(0,min(...pts.map(p=>p.y))-margin);
    const w=min(1,max(...pts.map(p=>p.x))+margin/aspect)-x,h=min(1,max(...pts.map(p=>p.y))+margin)-y;
    return w>.14&&h>.14?{x,y,w,h}:full;
  }
  const local=(p,box,target)=>[(p.x-box.x)/box.w*target.width,(p.y-box.y)/box.h*target.height];

  // Re-read the exact frame in different views. A reflected image swaps left
  // and right limb indexes. Reject disagreements, never carry joints from a
  // different frame or invent an ankle behind a plate.
  function consensus(candidates,side,aspect,kind,bar){
    const A=window.ByTimeLiftAnalysis;
    const good=candidates.filter(p=>{
      const a=p?.[11+side],b=p?.[23+side];
      if(!A.visible(a)||!A.visible(b))return false;
      const size=hypot((a.x-b.x)*aspect,a.y-b.y);
      if(size<.065)return false;
      if(kind==='deadlift'&&bar){
        if(size<bar.r*.86||size>bar.r*3.12||b.y-a.y<.008||
          a.y>bar.y-bar.r*.65||abs(b.x-bar.x)*aspect>bar.r*2.75)return false;
      }
      return true;
    });
    if(good.length<2)return null;
    const center=id=>{
      const pts=good.map(p=>p[id]).filter(A.visible);
      if(pts.length<2)return null;
      const x=median(pts.map(p=>p.x)),y=median(pts.map(p=>p.y));
      const kept=pts.filter(p=>hypot((p.x-x)*aspect,p.y-y)<(id<11?.048:.033));
      if(kept.length<max(2,Math.ceil(good.length*.42)))return null;
      return {x:median(kept.map(p=>p.x)),y:median(kept.map(p=>p.y)),visibility:median(kept.map(p=>p.visibility))};
    };
    const person=Array.from({length:33},(_,i)=>center(i));
    if(!person[11+side]||!person[23+side])return null;
    return person;
  }
  async function refine(video,result,rows,signal,progress=()=>{}){
    const A=window.ByTimeLiftAnalysis;
    const {side,aspect,kind}=result;
    const detector=await window.ByTimeSquat.createDetector({singleFrame:true,singlePerson:true,precise:true});
    const target=canvas(2,2);
    const g=target.getContext('2d',{alpha:false});
    try{
      for(let index=0;index<rows.length;index++){
        const row=rows[index],report=A.report(result,row);
        const region=framing(report.stages,aspect),people=[],refined=[];
        for(const [i,frame] of report.stages.entries()){
          check(signal);await window.ByTimeSquat.seek(video,frame.time,signal);check(signal);
          const candidates=[];
          const wide=min(1,region.w*1.48);
          const box={...region,x:max(0,min(1-wide,region.x+(region.w-wide)/2)),w:wide};
          for(const [roi,mirror] of [[full,false],[full,true],[box,true],[region,true],[region,false]]){
            const W=video.videoWidth,H=video.videoHeight;
            const scale=min(1,900/max(W*roi.w,H*roi.h));
            target.width=round(W*roi.w*scale);target.height=round(H*roi.h*scale);
            g.setTransform(mirror?-1:1,0,0,1,mirror?target.width:0,0);
            g.drawImage(video,roi.x*W,roi.y*H,roi.w*W,roi.h*H,0,0,target.width,target.height);
            const p=detector.detect(target).landmarks[0];
            if(p)candidates.push(project(p.map((pt,j)=>{
              if(!mirror)return pt;
              const reflected=j>=11?p[j%2?j+1:j-1]:pt;
              return {...reflected,x:1-reflected.x};
            }),roi));
            if(candidates.length>=3&&kind!=='deadlift')break;
          }
          const person=consensus(candidates,side,aspect,kind,frame.bar);
          const fallback=kind!=='deadlift'&&!frame.multiple?frame.person:null;
          people.push(person||fallback);
          refined.push(A.joints(person||fallback,side,aspect,frame.bar));
          progress('正在复核关键帧',(index*4+i+1)/(rows.length*4));
          await new Promise(resolve=>setTimeout(resolve,0));
        }
        check(signal);
        row.refined=refined;
        row.people=people;
      }
    }finally{
      detector.close();target.width=1;
    }
  }

  function redact(c,frame,box){
    const p=frame.person,head=p?.slice(0,11).filter(window.ByTimeLiftAnalysis.visible);
    const masks=[];
    if(head?.length){
      const pts=head.map(pt=>local(pt,box,c)),xs=pts.map(t=>t[0]),ys=pts.map(t=>t[1]);
      const pad=max(9,c.height*.069);
      masks.push([min(...xs)-pad,min(...ys)-pad,max(...xs)+pad,max(...ys)+pad]);
    }else if(frame.bar){
      // Missing head landmarks need a conservative mask plus a human check.
      const start=frame.bar.y-frame.bar.r*2.12;
      masks.push([0,0,c.width,max(c.height*.28,(start-box.y)/box.h*c.height)]);
    }
    return masks;
  }
  function raysFor(m,key){
    const {shoulder:s,hip:h,knee:k,ankle:a,elbow:e,wrist:w}=m.pts;
    if(!Number.isFinite(m[key]))return null;
    const triple={hip:[s,h,k],knee:[h,k,a],elbow:[s,e,w],arm:[h,s,e],
      trunk:[s,h,h&&{x:h.x,y:s?.y}],shin:[k,a,a&&{x:a.x,y:k?.y}]}[key];
    if(!triple?.every(Boolean)||key==='trunk'&&s.y>=h.y||key==='shin'&&k.y>=a.y)return null;
    return triple;
  }
  function drawAngle(c,stage,key,pos){
    const g=c.getContext('2d'),rays=raysFor(stage.m,key);
    if(!rays)return;
    const [[ax,ay],[x,y],[bx,by]]=rays.map(pos);
    const start=Math.atan2(ay-y,ax-x),end=Math.atan2(by-y,bx-x);
    const arc=Math.atan2(Math.sin(end-start),Math.cos(end-start));
    const radius=min(34,hypot(ax-x,ay-y)*.42,hypot(bx-x,by-y)*.42);
    if(radius<4)return;
    g.save();
    g.lineWidth=2.5;
    g.strokeStyle='#71efff';
    if(key==='trunk'||key==='shin'){
      g.setLineDash([4,3]);
      g.beginPath();g.moveTo(x,y);g.lineTo(bx,by);g.stroke();g.setLineDash([]);
    }
    g.beginPath();g.arc(x,y,radius,start,start+arc,arc<0);g.stroke();
    g.shadowBlur=0;
    const text=window.ByTimeLiftAnalysis.names[key]+' '+round(stage.m[key])+'°';
    const font=max(10,min(17,round(c.width/15),round(c.height/14)));
    g.font='600 '+font+'px "Microsoft YaHei", sans-serif';
    g.fillStyle='rgba(8,21,20,.86)';
    g.fillRect(6,c.height-font-18,min(c.width-12,g.measureText(text).width+16),font+12);
    g.fillStyle='#a2f7ff';g.textBaseline='middle';
    g.fillText(text,13,c.height-font/2-11,c.width-26);
    g.restore();
  }
  function render(still,stage,overlay=false,key=null){
    const {base,box,masks}=still,c=canvas(base.width,base.height),g=c.getContext('2d',{alpha:false});
    g.drawImage(base,0,0);
    g.fillStyle='#242825';
    for(const [x,y,x2,y2] of masks)g.fillRect(x,y,x2-x,y2-y);
    if(overlay){
      const pos=p=>local(p,box,c),pts=stage.m.pts;
      const stroke=(a,b)=>{
        if(!a||!b)return;
        g.beginPath();g.moveTo(...pos(a));g.lineTo(...pos(b));g.stroke();
      };
      g.lineWidth=max(2,c.height/160);g.lineCap='round';g.strokeStyle='#beff56';
      g.shadowBlur=3;g.shadowColor='#000';
      for(const [i,j] of [['shoulder','hip'],['hip','knee'],['knee','ankle'],['shoulder','elbow'],['elbow','wrist']])stroke(pts[i],pts[j]);
      for(const point of Object.values(pts)){
        if(!point)continue;
        g.fillStyle='white';g.beginPath();g.arc(...pos(point),g.lineWidth*1.33,0,2*Math.PI);g.fill();g.stroke();
      }
      if(stage.bar){
        const at=pos(stage.bar);
        g.strokeStyle='#ffba45';g.lineWidth=2;
        g.beginPath();g.arc(...at,stage.bar.r*c.height/box.h,0,2*Math.PI);g.stroke();
        g.fillStyle='#ffba45';g.beginPath();g.arc(...at,4,0,2*Math.PI);g.fill();
      }
      if(key)drawAngle(c,stage,key,pos);
    }
    return c;
  }
  async function capture(video,report,signal){
    const box=framing(report.stages,report.aspect),stills=[];
    video.pause();
    for(const frame of report.stages){
      await window.ByTimeSquat.seek(video,frame.time,signal);check(signal);
      const base=crop(video,box,canvas(2,2),520);
      if(base.width*base.height>250000)crop(video,box,base,500);
      stills.push({base,box,masks:redact(base,frame,box)});
    }
    return stills;
  }
  const rgb=(c,maxArea=null)=>{
    // Resize the already masked view, never the source video. The desktop
    // rebuilds the precise RGB preview and the user confirms those pixels.
    if(Number.isFinite(maxArea)&&maxArea>0&&c.width*c.height>maxArea){
      const k=Math.sqrt(maxArea/(c.width*c.height));
      const scaled=canvas(Math.floor(c.width*k),Math.floor(c.height*k));
      scaled.getContext('2d',{alpha:false}).drawImage(c,0,0,scaled.width,scaled.height);
      c=scaled;
    }
    if(c.width<16||c.height<16)throw Error('画面过窄，请换一段比例合适的视频。');
    const pixels=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
    const bytes=new Uint8Array(c.width*c.height*3);
    for(let i=0,j=0;i<pixels.length;i+=4){bytes[j++]=pixels[i];bytes[j++]=pixels[i+1];bytes[j++]=pixels[i+2]}
    return {width:c.width,height:c.height,rgb:encode(bytes)};
  };
  window.ByTimeLiftCapture=Object.freeze({open,inspect,refine,capture,render,rgb,region,project,framing,consensus,raysFor});
})();
