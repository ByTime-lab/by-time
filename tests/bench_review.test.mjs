import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
const window={};
runInNewContext(readFileSync(new URL('../frontend/bench.js',import.meta.url),'utf8'),{window,crypto:globalThis.crypto,TextEncoder});
const {analyzeSamples,valid,times}=window.ByTimeBench;
function pose(height,side=0,standing=false){
  const arm=[];
  function pt(i,x,y){arm[i+side]={x,y,visibility:.99}}
  pt(11,.37,.7);
  pt(13,.37+Math.sqrt(Math.max(0,.04-height**2/4)),.7-height/2);
  pt(15,.37,.7-height);pt(23,standing?.4:.77,standing?.96:.71);
  return arm;
}
const rep=[.4,.4,.395,.365,.345,.31,.28,.24,.21,.18,.16,.15,.15,.15,.15,.15,.16,.19,.23,.29,.33,.36,.39,.4,.4];
const frames=(heights,side=0,standing=false)=>heights.map((h,i)=>({time:i/12,people:[pose(h,side,standing)]}));
test('完整卧推逐次分段，计时排除顶端静止，保留底部停顿',()=>{
  for(const side of [0,1]){
    const out=analyzeSamples(frames([...rep,...Array(25).fill(.4),...rep],side));
    assert.equal(out.reps.length,2);
    const [r,s]=out.reps;
    assert.ok(Math.abs(r.bottom-11/12)<.11);
    assert.ok(r.end<s.start && s.start>4);
    assert.ok(valid(r,5)&&valid(s,7,r.end));
    const [down,hold,up]=times(r);
    assert.ok(down>.5&&hold>=.25&&up>.3);
  }
});
test('遮挡、多人、站姿、半次、水平抖动都不拼成完整卧推',()=>{
  const missing=frames(rep);for(let i=9;i<16;i++)missing[i].people=[];
  const duplicate=frames(rep);duplicate.forEach(p=>p.people.push(p.people[0]));
  for(const f of [missing,duplicate,frames(rep,0,true),frames(rep.slice(6)),frames(rep.slice(0,18)),frames(rep.map(x=>.35+x/10))]){
    assert.equal(analyzeSamples(f).reps.length,0);
  }
});
test('斜侧拍摄肘肩重叠时仍能使用手腕轨迹，不把两端的半次计入',()=>{
  const h=[...rep.slice(12),...rep,...rep.slice(0,12)];
  const samples=frames(h);
  samples.forEach(({people},i)=>{
    const arm=people[0];
    if(h[i]<.17)arm[13]={...arm[11]};
  });
  const out=analyzeSamples(samples);
  assert.equal(out.reps.length,1);
  const [r]=out.reps;
  assert.ok(r.start>=1&&r.bottom>1.8&&r.bottom<2.3&&r.end<=3.2);
  const blocked=structuredClone(samples);
  blocked.forEach(({people},i)=>{if(h[i]<.17)people[0][15].visibility=0});
  assert.equal(analyzeSamples(blocked).reps.length,0);
});
test('不把未标注的停顿假定为零，秒数和时间顺序校验',()=>{
  const r={start:1,bottom:2,end:4};
  assert.deepEqual([...times(r)],[1,null,2]);
  assert.deepEqual([...times({...r,rise:2.35})],[1,.35,1.65]);
  for(const patch of [{start:NaN},{bottom:1},{end:6},{rise:1},{rise:4}])assert.equal(valid({...r,...patch},5),false);
  assert.equal(valid(r,5,1.01),false);
});
test('未标明推起起点时，分段显示整段时间并说明不能区分停顿',()=>{
  const rep={start:2,bottom:3.35,end:4.4};
  const card=window.ByTimeBench.repCard(rep,0,false);
  assert.match(card,/最低点至结束 1.05 秒，可能含停留/);
  assert.doesNotMatch(card,/推起 1.05|停顿 0/);
  const known=window.ByTimeBench.repCard({...rep,rise:3.6},0,false);
  assert.match(known,/推起 0.8(?:0)? 秒/);
  assert.match(known,/停顿 0.25 秒/);
});
test('原片核对按本机分析编号独立计算，改名可回看，同片长不同画面不通过',async()=>{
  const bytes=new Uint8Array(4*1024*1024+13);
  bytes[2]=64;
  const make=name=>new File([bytes],name,{type:'video/webm'});
  const proof=window.ByTimeBench.fileProof;
  const initial=await proof(make('合成片段.webm'),'one');
  assert.match(initial,/^[a-f0-9]{64}$/);
  assert.equal(await proof(make('已改名.webm'),'one'),initial);
  assert.notEqual(await proof(make('合成片段.webm'),'two'),initial);
  bytes[bytes.length-1]=1;
  assert.notEqual(await proof(make('合成片段.webm'),'one'),initial);
  await assert.rejects(proof(make('合成片段.webm'),'one',()=>false));
});
test('复盘可按各个已标出的时间点定位，不补造没有标出的推起时间',()=>{
  const row={start:.2,bottom:1,end:1.8};
  const card=window.ByTimeBench.repCard(row,0,false);
  for(const point of [.2,1,1.8])assert.ok(card.includes('data-rv-at="'+point+'"'));
  assert.equal((card.match(/data-rv-at/g)||[]).length,3);
  assert.ok(window.ByTimeBench.repCard({...row,rise:1.2},0,false).includes('data-rv-at="1.2"'));
});
