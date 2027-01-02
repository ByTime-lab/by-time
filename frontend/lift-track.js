// Local plate detector. Coordinates use the camera plane, never inferred depth or mass.
(() => {
  'use strict';
  const {abs, min, max, hypot, round, sqrt, floor} = Math;
  const rays = Array.from({length:48},(_,i)=>[Math.cos(i*Math.PI/24),Math.sin(i*Math.PI/24)]);
  const median = xs => xs.length ? [...xs].sort((a,b)=>a-b)[floor(xs.length/2)] : null;

  // Accumulate edge normals first. Verify candidates against a complete rim,
  // not just a high contrast edge, spoke, or a long straight bar.
  function circles(gray,w,h){
    const low=max(7,round(min(w,h)*.05)), high=min(round(max(w,h)*.155),round(min(w,h)*.26));
    const votes=new Uint16Array(w*h), gx=new Int16Array(w*h),gy=new Int16Array(w*h);
    for(let y=2;y<h-2;y++){
      for(let x=2,i=y*w+x;x<w-2;x++,i++){
        const u=gray[i+1+w]-gray[i-1-w],v=gray[i+1-w]-gray[i-1+w];
        const a=gx[i]=2*(gray[i+1]-gray[i-1])+u+v;
        const b=gy[i]=2*(gray[i+w]-gray[i-w])+u-v;
        if(a*a+b*b<6000)continue;
        const norm=sqrt(a*a+b*b);
        const dx=a/norm,dy=b/norm;
        for(let d=low;d<=high;d++){
          const sx=round(dx*d),sy=round(dy*d);
          if(x+sx>d*.7&&x+sx<w-d*.7&&y+sy>d*.7&&y+sy<h-d*.7)votes[i+sx+w*sy]++;
          if(x-sx>d*.7&&x-sx<w-d*.7&&y-sy>d*.7&&y-sy<h-d*.7)votes[i-sx-w*sy]++;
        }
      }
    }
    const peaks=[],dense=new Uint16Array(w*h);
    for(let i=w+1;i<w*(h-1)-1;i++){
      if(votes[i]<4)continue;
      const n=dense[i]=votes[i]*2+votes[i-1]+votes[i+1]+votes[i+w]+votes[i-w]+
        votes[i-w-1]+votes[i-w+1]+votes[i+w-1]+votes[i+w+1];
      if(n>=75)peaks.push(i);
    }
    peaks.sort((a,b)=>dense[b]-dense[a]);
    const checked=[],out=[];
    for(const i of peaks){
      const x=i%w,y=floor(i/w);
      if(checked.some(p=>abs(p.x-x)<5&&abs(p.y-y)<5))continue;
      checked.push({x,y});
      if(checked.length>34)break;
      const maxR=min(high,x-2,w-x-3,y-2,h-y-3);
      let best=null;
      const radial=new Float32Array(high+2);
      for(let r=low-1;r<=maxR+1;r++){
        for(const [dx,dy] of rays){
          const k=i+round(dx*r)+w*round(dy*r),a=gx[k],b=gy[k];
          const grad=abs(a*dx+b*dy);
          if(grad>=45&&grad*grad>.69*(a*a+b*b))radial[r]+=min(1,grad/94)/rays.length;
        }
      }
      for(let r=low;r<=maxR;r++){
        const score=radial[r]+.48*(radial[r-1]+radial[r+1]);
        if(!best||score>best.score)best={x,y,r,score};
      }
      if(!best||best.score<.54)continue;
      let hits=0;
      const sectors=Array(8).fill(0);
      for(let j=0;j<rays.length;j++){
        const [dx,dy]=rays[j];
        for(let r=best.r-1;r<=best.r+1;r++){
          const k=i+round(dx*r)+w*round(dy*r),a=gx[k],b=gy[k],g=abs(a*dx+b*dy);
          if(g>=45&&g*g>.70*(a*a+b*b)){sectors[floor(j/6)]++;hits++;break}
        }
      }
      if(hits<27||sectors.filter(n=>n>=2).length<6)continue;
      best.score=.52*min(1,best.score/1.18)+.48*hits/48;
      out.push(best);
    }
    return out.sort((a,b)=>b.score-a.score).slice(0,8);
  }

  // Median background displacement on either side of the athlete. Inconsistent
  // sides, low texture or a camera cut disallow calibrated speed across that span.
  function shift(prev,next,w,h){
    if(!prev)return {x:0,y:0,ok:true};
    const offsets=[];
    for(const side of [.12,.88]){
      for(const row of [.30,.55,.8]){
        const center=round(row*h)*w+round(side*w), points=[];
        for(let y=-15;y<=15;y+=3)for(let x=-9;x<=9;x+=3){
          const i=center+y*w+x;
          if(abs(prev[i+1]-prev[i-1])+abs(prev[i+w]-prev[i-w])>17)points.push(i);
        }
        if(points.length<9)continue;
        let best=1e6,bx=0,by=0;
        for(let y=-8;y<=8;y++)for(let x=-6;x<=6;x++){
          const delta=y*w+x;
          let error=abs(x)+abs(y);
          for(const i of points)error+=min(58,abs(next[i+delta]-prev[i]));
          if(error<best){best=error;bx=x;by=y}
        }
        if(best/points.length<23&&abs(by)<8&&abs(bx)<6)offsets.push({x:bx,y:by});
      }
    }
    const x=median(offsets.map(p=>p.x))||0,y=median(offsets.map(p=>p.y))||0;
    const agree=offsets.filter(p=>abs(p.x-x)<=1&&abs(p.y-y)<=1);
    return {x:x/w,y:y/h,ok:agree.length>=2};
  }

  // Between full searches use a small annulus at the previous scale. Never
  // extrapolate the center when the rim is missing.
  function follow(gray,w,h,last){
    const radius=round(last.r);
    const offsets=[];
    for(let r=radius-1;r<=radius+1;r++){
      const pairs=[];
      for(let k=0;k<48;k+=2){
        const [x,y]=rays[k];
        pairs.push(round(x*(r-2))+w*round(y*(r-2)),round(x*(r+2))+w*round(y*(r+2)));
      }
      offsets.push(pairs);
    }
    let best=null,quality=-1;
    function rate(x,y,index){
      const r=radius+index-1;
      if(x<r+2||x>=w-r-2||y<r+2||y>=h-r-2)return;
      const i=y*w+x,v=offsets[index];
      let count=0,energy=0;
      for(let k=0;k<v.length;k+=2){
        const diff=abs(gray[i+v[k]]-gray[i+v[k+1]]);
        if(diff>=16)count++;
        energy+=min(1,diff/42);
      }
      const score=(count*.6+energy*.4)/24;
      const value=score-.032*abs(r-last.r)-(.009*abs(y-last.y)+.048*abs(x-last.x))/radius;
      if(value>quality){best={x,y,r,score};quality=value}
    }
    const reach=max(4,round(radius*.66)),dx=max(2,round(radius*.27));
    for(let y=last.y-reach;y<=last.y+reach;y+=2)
      for(let x=last.x-dx;x<=last.x+dx;x+=2)rate(x,y,1);
    if(!best)return null;
    const {x,y}=best;
    for(let i=x-1;i<=x+1;i++)for(let j=y-1;j<=y+1;j++)for(let k=0;k<3;k++)rate(i,j,k);
    return quality>=.78 ? best : null;
  }
  function tracker(w,h){
    let prev=null,last=null,age=0;
    return gray=>{
      const camera=shift(prev,gray,w,h);
      prev=gray;
      // A full search is also a check on drift. A stronger, unrelated rim in
      // the background must not steal an intact track during the ascent.
      const nearby=last?follow(gray,w,h,last):null;
      let rim=nearby;
      if(nearby&&age<6)age++;
      else {
        const list=circles(gray,w,h).filter(p=>p.y>h*.19&&p.r>min(w,h)*.068&&p.score>=.74);
        const cost=p=>p.score+.19*min(1,p.r/(min(w,h)*.15))-.15*abs(p.x/w-.5)+.11*p.y/h;
        list.sort((a,b)=>cost(b)-cost(a));
        const ref=nearby||last;
        const match=ref&&list.find(p=>abs(p.r-ref.r)<ref.r*.18&&abs(p.x-ref.x)<ref.r*.55&&
          abs(p.y-ref.y)<ref.r*(nearby?.45:1.12));
        // After a drop, a texture in the rack may look circular. A stronger,
        // clearly lower rim is a new candidate, separated by a track break.
        if(list[0]?.score>.93&&ref&&list[0].y-ref.y>1.7*ref.r&&
           cost(list[0])>cost(match||ref)+.06){rim=list[0];age=0}
        else if(match){rim=match;age=0}
        else if(nearby&&age<11)age++;
        else {rim=last?null:list[0];age=0}
      }
      last=rim?.score>=.8?rim:null;
      const bar=rim?{x:rim.x/w,y:rim.y/h,r:rim.r/h,score:rim.score}:null;
      return {bar,camera};
    };
  }
  function create(){
    const canvas=document.createElement('canvas');
    const ctx=canvas.getContext('2d',{willReadFrequently:true,alpha:false});
    let sample;
    return source=>{
      if(!sample){
        const scale=320/max(source.width,source.height);
        canvas.width=round(source.width*scale);canvas.height=round(source.height*scale);
        sample=tracker(canvas.width,canvas.height);
      }
      const w=canvas.width,h=canvas.height;
      if(min(w,h)<100)return {};
      ctx.drawImage(source,0,0,w,h);
      const rgba=ctx.getImageData(0,0,w,h).data;
      const gray=new Uint8Array(w*h);
      for(let i=0;i<gray.length;i++)gray[i]=(rgba[i*4]*77+rgba[i*4+1]*150+rgba[i*4+2]*29)>>8;
      return sample(gray);
    };
  }
  window.ByTimeLiftTrack=Object.freeze({circles,shift,create,tracker});
})();
