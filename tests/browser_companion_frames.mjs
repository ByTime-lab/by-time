// Verify the same PNG tiles sent to WPF, using a disposable, in-memory bridge.
import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,url,wait,view,shot})=>{
  await view(1040,462);
  await send('Page.addScriptToEvaluateOnNewDocument',{source:`
    window.sheets=[];
    const interval=window.setInterval.bind(window);
    window.setInterval=(handler,delay,...args)=>{
      if(delay===60000&&handler.name==='checkLocalAppearance')window.checkPet=handler;
      return interval(handler,delay,...args);
    };
    window.pywebview={api:{
      async pet_sync(...args){
        window.sheets.push(args);
        if(window.hold)await new Promise(resolve=>window.release=resolve);
        return {ready:true,visible:true};
      },
      async pet_status(){return true},
    }};
  `});
  await send('Page.navigate',{url});
  const painted=n=>wait(()=>js('window.sheets?.length>='+n),'未绘制桌面动画 '+n);
  await painted(1);
  await js(`(async()=>{
    window.sample=await fetch('/api/state?mode=demo').then(r=>r.json());
    window.redraw=(stage,mood,extra={})=>ByTimeCompanion.bind({mode:'personal',companion:{current:{appearance:{
      stage,mood,height:0,build:0,softness:0,power:stage?1:0,load:0,...extra
    }}}});
    window.hold=true;
    redraw(0,'idle');
  })()`);
  await painted(2);
  await js('ByTimeCompanion.bind(sample);window.hold=false;release();true');
  await painted(3);
  assert.equal(await js('sheets[2][0]===sheets[0][0]&&sheets[1][0]!==sheets[0][0]'),true);
  await js("redraw(1,'steady')");
  await painted(4);
  await js("redraw(2,'bright',{power:2,load:.13})");
  await painted(5);
  await js("redraw(3,'rest',{height:-.09,softness:-.22,build:-.23,load:-.31})");
  await painted(6);
  await js("redraw(4,'bright',{height:.09,softness:.22,build:.23,power:3,load:.31})");
  await painted(7);
  await send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
  await painted(8);
  assert.ok(await js('sheets.at(-1)[1]'));
  const visual=await js(`(async()=>{
    const appearance=await fetch('/api/companion?mode=personal').then(r=>r.json());
    if(appearance.appearance.stage!==0)throw Error('空档案不应使用演示阶段');
    await checkPet();
    const written=await fetch('/api/metrics?mode=personal',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({weight:63,bodyFat:22,fatigue:9})});
    if(!written.ok)throw Error('临时测试记录失败');
    return await fetch('/api/companion?mode=personal').then(r=>r.json());
  })()`);
  assert.deepEqual(Object.keys(visual),['appearance']);
  assert.equal(visual.appearance.mood,'rest');
  assert.equal(visual.appearance.stage,0);
  assert.ok(!['weight','bodyFat','fatigue','heightCm','photos'].some(key=>key in visual.appearance));
  await painted(9);
  await js('checkPet()');
  await painted(10);
  assert.equal(await js('sheets[8][0]===sheets[9][0]'),false);
  await js("redraw(4,'bright',{power:3,load:.29,softness:-.08})");
  await painted(11);
  await js(`(async()=>{
    const state=await fetch('/api/state?mode=personal').then(r=>r.json());
    ByTimeCompanion.open({state,mode:state.mode});
    document.querySelector('[data-step-style=ponytail]').click();
    document.querySelector('.step-dialog [data-close]').click();
  })()`);
  await painted(12);
  await js("redraw(0,'idle')");
  await painted(13);
  await js("redraw(1,'bright',{softness:-.13})");
  await painted(14);
  await js("redraw(2,'steady',{power:2,load:.18})");
  await painted(15);
  await js("redraw(3,'rest',{height:.06,softness:.06,build:.07,load:.03})");
  await painted(16);
  await js("redraw(4,'bright',{height:.09,softness:-.1,build:.06,power:3,load:.29})");
  await painted(17);
  assert.equal(await js('sheets[1][0]===sheets[12][0]'),false);
  const report=await js(`(async()=>{
    const c=document.createElement('canvas');
    c.width=c.height=1120;
    const ctx=c.getContext('2d',{willReadFrequently:true});
    // Detect detached limbs in the raster output, independent of SVG paths.
    // Small disconnected shapes such as a star or crescent are intentional.
    const detached=(bytes,pixels)=>{
      const marked=new Uint8Array(224*224);
      const stack=[];
      let largest=0;
      function add(i){
        if(i<0||i>=marked.length||marked[i]||bytes[i*4+3]<15)return;
        stack.push(i);marked[i]=1;
      }
      for(let i=0;i<marked.length;i++){
        if(marked[i]||bytes[i*4+3]<15)continue;
        add(i);
        let n=0;
        while(stack.length){
          const at=stack.pop();
          n++;
          add(at-224);add(at+224);
          if(at%224)add(at-1);
          if(at%224!==223)add(at+1);
        }
        largest=Math.max(largest,n);
      }
      return pixels-largest;
    };
    const strip=document.createElement('canvas');
    strip.width=1040;strip.height=462;
    const out=strip.getContext('2d');
    out.fillStyle='#101612';out.fillRect(0,0,1040,462);
    const bad=[],counts=[];
    let position=0;
    for(const index of [0,1,3,4,5,6,10,12,13,14,15,16]){
      const sheet=sheets[index];
      if(sheet.length!==2||typeof sheet[1]!=='boolean')throw Error('桌面只应收到图像与减少动画开关');
      const img=new Image();img.src='data:image/png;base64,'+sheet[0];await img.decode();
      if(img.width!==1120||img.height!==1120)throw Error('画布规格错误');
      ctx.clearRect(0,0,c.width,c.height);
      ctx.drawImage(img,0,0);
      const frames=new Set();
      for(let k=0;k<25;k++){
        const x=(k%5)*224,y=Math.floor(k/5)*224;
        const bytes=ctx.getImageData(x,y,224,224).data;
        let edge=false,pixels=0,hash=0;
        for(let i=3;i<bytes.length;i+=4){
          if(bytes[i]<15)continue;
          pixels++;
          const xx=(i>>2)%224,yy=Math.floor((i>>2)/224);
          if(!xx||!yy||xx===223||yy===223)edge=true;
          hash=(Math.imul(hash,31)+i+bytes[i])|0;
        }
        const loose=detached(bytes,pixels);
        if(edge||pixels<5200||loose>610)bad.push({index,k,edge,pixels,loose});
        frames.add(hash);
      }
      counts.push(frames.size);
      if(index===0||index===6)continue;
      const frame=index===10?20:0, column=position%5;
      out.drawImage(img,frame%5*224,Math.floor(frame/5)*224,224,224,column*208+4,8+Math.floor(position/5)*201,200,200);
      out.textAlign='center';out.font='bold 17px Microsoft YaHei';out.fillStyle='#dfe9e5';
      const stage=sample.companion.stages[column];
      if(position<5)out.fillText(stage.name+' · '+stage.days+' 天',column*208+104,436);
      position++;
    }
    document.body.replaceChildren(strip);
    strip.style.display='block';
    document.documentElement.style.overflow='hidden';
    document.body.style.cssText='margin:0;padding:0;display:block;min-height:0;overflow:hidden';
    return {bad,counts};
  })()`);
  await shot('step-frames');
  assert.deepEqual(report.bad,[]);
  assert.ok(report.counts.every(c=>c>=20),JSON.stringify(report.counts));
  console.log('通过 透明动画帧、体型极值、跨档案同步和减少动态效果');
});
