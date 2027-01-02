import assert from 'node:assert/strict';
import {test} from 'node:test';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const scope={window:{}};
for (const name of ['squat','bench','lift-track','lift-analysis']) {
  vm.runInNewContext(readFileSync(new URL('../frontend/'+name+'.js',import.meta.url),'utf8'),scope);
}
const track=scope.window.ByTimeLiftTrack;
const analysis=scope.window.ByTimeLiftAnalysis;

function syntheticCircle(x,y,r,noise=0){
  return Uint8Array.from({length:180*320},(_,i)=>{
    const d=Math.hypot(i%180-x,Math.floor(i/180)-y);
    return (d<r-3?112:d<=r?220:25)+Math.floor(Math.sin(i*57.4)*noise);
  });
}
test('本机检测可见的圆形片边，不把空画面和直线报成杠铃',()=>{
  for(const [x,y,r] of [[90,204,24],[70,164,31],[110,178,17]]){
    const hits=track.circles(syntheticCircle(x,y,r,7),180,320);
    assert.ok(hits.some(p=>Math.hypot(p.x-x,p.y-y)<3 && Math.abs(p.r-r)<3));
  }
  assert.equal(track.circles(new Uint8Array(180*320),180,320).length,0);
  assert.equal(track.circles(Uint8Array.from({length:180*320},(_,i)=>i%180>70?200:50),180,320).length,0);
});

const point=(x,y,v=1)=>({x,y,visibility:v,presence:1});
function pose(t){
  const p=[];
  for(const side of [0,1]){
    const d=side*.01;
    p[11+side]=point(.575+d-.105*t,.47-.20*t);
    p[13+side]=point(.56+d-.06*t,.56-.2*t);
    p[15+side]=point(.54+d-.05*t,.645-.20*t);
    p[23+side]=point(.38+d+.09*t,.56-.11*t);
    p[25+side]=point(.532+d-.058*t,.58+.004*t);
    p[27+side]=point(.47+d,.72);
  }
  return p;
}
function rep(offset=0){
  return Array.from({length:41},(_,i)=>{
    const rise=Math.max(0,Math.min(1,(i-12)/12,(40-i)/8));
    return {time:offset+i/12,people:[pose(rise)],bar:{x:.5,y:.65-rise*.2,r:.075,score:.95},camera:{x:0,y:0,ok:true}};
  });
}
test('关节内角按宽高比计算，遮挡不填零，近直立躯干接近零度',()=>{
  const p=pose(1);
  p[11]=point(.75,.4);p[23]=point(.5,.525);p[25]=point(.5,.66);p[27]=point(.5,.81);
  const m=analysis.joints(p,0,.5);
  assert.ok(Math.abs(m.trunk-45)<.1);
  assert.ok(Math.abs(m.hip-135)<.1);
  assert.equal(m.knee,180);
  p[27].visibility=.19;
  assert.equal(analysis.joints(p,0,.5).knee,null);
  assert.ok(analysis.joints(pose(1),0,.5).trunk<1);
});
test('离地过膝锁定有序，尺度未确认时不输出绝对速度',()=>{
  const result=analysis.analyze(rep(),1,'deadlift');
  assert.equal(result.reps.length,1);
  const report=analysis.report(result,result.reps[0]);
  assert.equal(report.times.length,4);
  assert.ok(report.times.every((t,i,a)=>!i||a[i-1]<t));
  assert.ok(Math.abs(report.duration-1)<.22);
  assert.equal(report.speed,null);
  const calibrated=analysis.report(result,result.reps[0],45);
  assert.ok(Math.abs(calibrated.speed-.6)<.12);
  assert.ok(calibrated.peak>=calibrated.speed);
  assert.ok(calibrated.trunkRate>20);
  assert.equal(analysis.report(result,result.reps[0],500).speed,null);
});
test('不把准备弯腰、背景人物、长时间遮挡、半程和静止算成完整硬拉',()=>{
  const original=rep();
  for(const list of [
    original.map(p=>({...p,people:[]})),
    original.map(p=>({...p,bar:{...p.bar,y:.65}})),
    original.map(p=>({...p,people:[p.people[0],p.people[0]]})),
    original.map((p,i)=>i>11&&i<25?{time:p.time,people:[]}:p),
    original.slice(0,18),
    original.map(p=>({...p,people:[pose(0)]})),
  ])assert.equal(analysis.analyze(list,1,'deadlift').reps.length,0);
});
test('识别多次，手动修订按当前一次重算，错误时序不能覆盖',()=>{
  const r=analysis.analyze([...rep(),...rep(3.5)],1,'deadlift');
  assert.equal(r.reps.length,2);
  const orig=r.reps[0].times.slice();
  assert.throws(()=>analysis.revise(r,0,[2,1,3,4]));
  assert.throws(()=>analysis.revise(r,0,[0,1,2,6]));
  const changed=analysis.revise(r,0,[.5,1,1.4,2.1]);
  assert.equal(changed.manual,true);
  assert.deepEqual(r.reps[0].times,orig);
});

test('定期重查圆片不会被远处另一个圆片带走，失去边缘时不继续补画',()=>{
  const detect=track.tracker(180,320);
  const draw=(x,y)=>syntheticCircle(x,y,23,1);
  for(let i=0;i<25;i++){
    const y=226-Math.max(0,Math.min(64,(i-5)*5));
    const fg=draw(83,y),bg=draw(137,113);
    const frame=i<4?fg:fg.map((n,j)=>Math.max(n,bg[j]));
    const {bar}=detect(frame);
    assert.ok(bar&&Math.hypot(bar.x*180-83,bar.y*320-y)<3,'圆片偏移 '+i);
  }
  assert.equal(detect(new Uint8Array(180*320)).bar,null);
});

test('把中段和已核对的过膝分开，手动补次仍须满足完整轨迹才可标定',()=>{
  const r=analysis.analyze(rep(),1,'deadlift');
  const times=r.reps[0].times;
  r.reps=[];
  const mid=analysis.revise(r,-1,times,false);
  const crossed=analysis.revise(r,-1,times,true);
  assert.equal(analysis.report(r,mid).stages[2].label,'提拉中段');
  assert.equal(analysis.report(r,crossed).stages[2].label,'过膝附近');
  assert.ok(analysis.report(r,mid,45).speed>0);
  r.frames.forEach(f=>{f.camera.ok=false});
  assert.equal(analysis.report(r,mid,45).speed,null);
  assert.equal(analysis.report(r,mid,45).peak,null);
});

test('无圆片使用腕部计时，不以手腕估算物理速度，强烈跟拍不计次',()=>{
  const bare=rep().map(({bar,...f})=>f);
  const result=analysis.analyze(bare,1,'deadlift');
  assert.equal(result.reps.length,1);
  assert.equal(result.reps[0].source,'wrist');
  assert.equal(analysis.report(result,result.reps[0],45).speed,null);
  const pan=rep().map(f=>({...f,camera:{x:0,y:.017,ok:true}}));
  assert.equal(analysis.analyze(pan,1,'deadlift').reps.length,0);
});
