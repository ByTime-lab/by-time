import assert from 'node:assert/strict';
import {test} from 'node:test';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const scope={window:{}};
for (const file of ['squat','bench','lift-analysis','lift-capture','lift-report']){
  vm.runInNewContext(readFileSync(new URL('../frontend/'+file+'.js',import.meta.url),'utf8'),scope);
}
const A=scope.window.ByTimeLiftAnalysis;
const C=scope.window.ByTimeLiftCapture;
const R=scope.window.ByTimeLiftReport;
const point=(x,y)=>({x,y,visibility:.96});
const radians=x=>x*Math.PI/180;

function sample(kind,n){
  const t=Math.max(0,Math.min(1,(n-7)/12,(37-n)/12));
  const p=[];
  if(kind==='press'||kind==='curl'){
    const press=kind==='press';
    const angle=radians(press?72+92*t:170-122*t);
    p[11]=point(.45,press?.56:.32);
    p[13]=point(.45,press?.4:.5);
    p[15]=point(.45+.15*Math.sin(angle),p[13].y+(press?1:-1)*.15*Math.cos(angle));
    p[23]=point(.46,press?.74:.63);
  }else if(kind==='bench'){
    const reach=.4-.25*t;
    p[11]=point(.37,.7);p[23]=point(.77,.71);
    p[13]=point(.37+Math.sqrt(Math.max(0,.04-reach**2/4)),.7-reach/2);
    p[15]=point(.37,.7-reach);
  }else{
    const leg=radians((kind==='squat'?94:16)*t);
    p[27]=point(.48,.88);
    p[25]=point(.48+.2*Math.sin(leg/3),.88-.2*Math.cos(leg/3));
    p[23]=point(p[25].x-.19*Math.sin(2*leg/3),p[25].y-.19*Math.cos(2*leg/3));
    const torso=radians((kind==='romanian'?63:15)*t);
    p[11]=point(p[23].x+.21*Math.sin(torso),p[23].y-.21*Math.cos(torso));
  }
  return {time:n/12,people:[p]};
}
const cycle=kind=>Array.from({length:47},(_,i)=>sample(kind,i));
for(const kind of ['squat','bench','press','curl','romanian']){
  test('分段和量测以动作模板为准 · '+A.templates[kind].name,()=>{
    const samples=cycle(kind);
    const r=A.analyze(samples,1,kind);
    assert.equal(r.reps.length,1,kind);
    const one=A.report(r,r.reps[0],45);
    assert.equal(one.kind,kind);
    assert.equal(one.stages.length,4);
    assert.equal(one.stages[2].label,A.templates[kind].phases[2]);
    assert.ok(one.times.every((time,i)=>!i||one.times[i-1]<time));
    assert.ok(one.duration>0&&one.duration<1.6);
    assert.equal(one.speed,null);
    assert.equal(one.track,null);
    assert.equal(one.diameter,null);
    assert.ok(R.rate(one).value>1);
    if(kind==='bench'||kind==='squat')assert.ok(one.duration<one.times[3]-one.times[1]);
    const empty=samples.map(s=>({...s,people:[]}));
    assert.equal(A.analyze(empty,1,kind).reps.length,0);
    const staticRow=samples.map(s=>({...s,people:samples[0].people}));
    assert.equal(A.analyze(staticRow,1,kind).reps.length,0);
  });
}

test('其他动作保留手动标注与不确定项，不对空白图片生成姿势数字',()=>{
  const x=A.analyze(cycle('curl').map(s=>({...s,people:[]})),1,'other');
  assert.equal(x.reps.length,0);
  const r=A.report(x,A.revise(x,-1,[.1,.3,.8,1.1]));
  assert.equal(r.source,'manual');assert.equal(r.manual,true);
  assert.equal(r.stages[3].label,'结束');
  assert.equal(r.trunkRate,null);
  assert.equal(R.speed(r),null);
  assert.match(R.localStage(r.stages[2],r.kind),/没有足够/);
  assert.match(R.table(r),/未测/);
  assert.doesNotMatch(R.table(r),/NaN|undefined|0°/);
  assert.throws(()=>A.analyze([],1,'toString'));
  assert.throws(()=>A.analyze([{time:1},{time:1}],1,'deadlift'));
  assert.throws(()=>A.analyze([],0,'other'));
  assert.throws(()=>A.revise(x,-1,[0,.5,.5,1]));
});

test('多视图关节复核拒绝孤立误识别，髋点受挡不用关节角弧线',()=>{
  const p=sample('squat',19).people[0],q=structuredClone(p);
  q[11].x+=.32;
  assert.equal(C.consensus([p],0,1,'squat'),null);
  assert.equal(C.consensus([p,q],0,1,'squat'),null);
  const result=C.consensus([p,p,q],0,1,'squat');
  assert.ok(result);
  const m=A.joints(result,0,1);
  assert.equal(C.raysFor(m,'hip').length,3);
  assert.equal(C.raysFor(m,'elbow'),null);
  const blocked=A.joints(result,0,1,{...p[23],r:.07});
  assert.equal(blocked.hip,null);assert.equal(blocked.estimatedTrunk,true);
  assert.equal(C.raysFor(blocked,'hip'),null);
  assert.equal(C.raysFor(blocked,'trunk'),null);
  assert.match(R.angleText({m:blocked},'trunk'),/^约/);
});

test('相对速率和已标定数值分离，跟踪不稳定时两者均不展示',()=>{
  const track={travel:.24,duration:1.2,diameter:.16,peak:.3};
  const r={track,peak:null,speed:null};
  assert.equal(R.speed(r).unit,'片径/秒');
  assert.ok(Math.abs(R.speed(r).value-1.25)<1e-5);
  assert.ok(Math.abs(R.speed(r,true).value-1.875)<1e-5);
  assert.equal(R.speed({...r,speed:.48}).unit,'米/秒');
  assert.equal(R.speed({...r,track:{...track,uncertain:true},speed:.48}),null);
});

test('四帧预设包含拍摄方向、高度、距离、遮挡影响和重新拍摄，不把文字变成网页命令',()=>{
  const src=A.analyze(cycle('press'),1,'press');
  const report=A.report(src,src.reps[0]);
  const images=Array(4).fill('data:image/jpeg;base64,AQ==');
  const ai={summary:'可见手臂向上。',tempo:'本次用时较短。',priority:'先观察手腕。',
    frames:report.stages.map((s,i)=>({stage:i+1,observation:'观察手腕。',limit:'可能出框。',cue:'保持可见。'})),
    camera:{relative:'接近侧面。',height:'肩高。',distance:'距离无法确认。',position:'正侧方。',level:'镜头保持水平。',
      spacing:'后退。',framing:'保留头顶。',check:'试拍顶点。',problems:[
        {stage:4,part:'手腕',issue:'前景器械遮挡。',impact:'无法确认手腕。',fix:'绕开器械。'}]}};
  const items=[{index:0,report,images,ai},{index:1,report,images}];
  for(const text of [R.documentHtml(items,false),R.reportText(items,false)]){
    for(const word of ['第 1 次','第 2 次','头顶伸展','接近侧面','肩高','无法确认','前景器械','绕开器械','试拍顶点','本次拍摄问题','下次怎么拍'])
      assert.ok(text.includes(word),word);
    assert.doesNotMatch(text,/NaN|undefined/);
  }
  ai.camera.problems[0].part='<script>alert(1)</script>';
  const html=R.documentHtml(items,false);
  assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>/);
  assert.equal((html.match(/class="lv-coach"/g)||[]).length,1);
  assert.equal((html.match(/<img /g)||[]).length,8);
  assert.match(html,/Content-Security-Policy/);
  assert.throws(()=>R.documentHtml([{report,images:['https://sample.invalid/']}],false));
});
