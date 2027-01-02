import assert from 'node:assert/strict';
import {test} from 'node:test';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const scope={window:{}};
for(const name of ['lift-analysis','lift-report','lift-set']){
  vm.runInNewContext(readFileSync(new URL('../frontend/'+name+'.js',import.meta.url),'utf8'),scope);
}
const S=scope.window.ByTimeLiftSet,A=scope.window.ByTimeLiftAnalysis;
const pack=(speeds=[1,1.2,1.2,1,.9])=>speeds.map((speed,index)=>{
  const times=[.1,.4,1,1.4].map(t=>t+index*2);
  const stages=times.map((time,n)=>({time,label:A.templates.deadlift.phases[n],m:{
    hidden:[],trunk:n===3?null:35-2*index+n,elbow:null,arm:null,knee:120,shin:null,hip:null
  }}));
  const track=speed==null?null:{travel:speed*.2,diameter:.2,duration:1,peak:.33,
    path:times.map((time,i)=>({time,y:.7-[0,.01,.6,1][i]*speed*.2}))};
  return {index,report:{kind:'deadlift',manual:false,source:'plate',issues:[],times,duration:1,
      diameter:null,speed:null,peak:null,track,stages,trunkRate:30},
    stills:stages.map(()=>({box:{w:1,h:1},masks:[]})),
    images:stages.map(()=>'data:image/jpeg;base64,AAAA')};
});
const synthetic=()=>({
  focus:[{kind:'adjust',a:{rep:3,stage:1},b:{rep:3,stage:2},title:'起拉顺序',
    observation:'起拉离地时肩髋升幅不同。',cue:'先拉紧杠。',verify:'看肩髋能否一起上升。'}],
  fatigue:{early:1,late:5,stage:2,state:'mixed',visible:'后程姿势有变化。',tempo:'平均速度有所变化。'},
  reps:[1,2,3,4,5].map(rep=>({rep,stage:2,posture:'离地时检查躯干。'})),
  camera:{view:'侧面。',issue:'膝部遮挡。',impact:'小腿角度难测。',fix:'补斜侧方。'}
});

test('组内对比区分并列最快、首次与末次，不用耗时冒充杠速',()=>{
  const data=pack(),d=S.describe(data);
  assert.deepEqual([...d.bestNums],[2,3]);
  assert.ok(Math.abs(d.loss+25)<.001&&Math.abs(d.delta+10)<.001);
  assert.match(d.trend,/2、3 次并列最快.*低 25.0%.*低 10.0%/);
  assert.equal(d.rows[0].progress,60);
  assert.equal(d.unit,'片径/秒');
  data[1].report.issues.push('机位移动');
  data[2].report.track.uncertain=true;
  assert.deepEqual([...S.describe(data).bestNums],[1,4]);
  data[4].report.track.uncertain=true;
  assert.equal(S.describe(data).loss,null);
  assert.match(S.text(data,null),/用时不能替代杠速/);
  const noSpeed=pack([null,null,null]);
  assert.match(S.text(noSpeed,null),/本机对比.*躯干角速度/s);
  assert.doesNotMatch(S.text(noSpeed,null),/最快|掉速|持续变形|米\/秒|NaN|undefined/);
  assert.equal(S.describe(pack([0,0])).delta,null);
});

test('无标定时用片径，标定后只比较同单位的速度，机位变动排除在外',()=>{
  const data=pack();
  data[1].report.speed=.54;
  assert.equal(S.describe(data).loss,null);
  for(const row of data)row.report.speed=row.report.track.travel*2;
  assert.equal(S.describe(data).unit,'米/秒');
  data[0].report.issues=['机位移动'];
  assert.equal(S.describe(data).delta,null);
  assert.doesNotMatch(S.text(data,null),/比首次/);
  data[4].report.track.path[2].time+=.15;
  assert.equal(S.midProgress(data[4].report),null);
});

test('先给关键动作和画面，再呈现后程、表格、二十帧与机位。导出无脚本和文件来源',()=>{
  const data=pack(),ai=synthetic();
  const markup=S.body(data,ai);
  assert.match(markup,/ls-action.*起拉顺序.*自检.*后程有没有变形.*逐次对比.*查看全部 20 帧.*机位与遮挡/s);
  assert.match(markup,/data-index="8".*data-index="9"/s);
  assert.match(markup,/躯干倾角 31° → 32°/);
  assert.equal((markup.match(/class="ls-comment"/g)||[]).length,5);
  const txt=S.text(data,ai);
  assert.match(txt,/第 3 次 · 预拉.*第 3 次 · 起拉离地.*先拉紧杠。/s);
  assert.doesNotMatch(txt,/data:|undefined|NaN/);
  ai.focus[0].title='<script>';
  const html=S.documentHtml(data,ai);
  assert.ok(html.includes('&lt;script&gt;'));
  assert.doesNotMatch(html,/<script|https?:|file:|NaN|undefined/);
  assert.equal((html.match(/<img /g)||[]).length,24);
  assert.match(html,/Content-Security-Policy/);
  data[1].images[3]='file:bad';
  assert.throws(()=>S.documentHtml(data,ai));
});

test('只有确切的四帧、连续的次数和可对照的引用才能渲染整组解读',()=>{
  for(const change of [
    a=>a.focus.pop(),a=>a.reps.pop(),a=>a.reps.reverse(),a=>a.reps[2].stage=7,
    a=>a.focus[0].b.rep=5,a=>a.focus[0].b.stage=1,a=>a.fatigue.early=5,
    a=>a.fatigue.state='confirmed',a=>a.camera.issue='',
  ]){
    const ai=synthetic();change(ai);
    assert.throws(()=>S.body(pack(),ai));
  }
  assert.throws(()=>S.describe(pack([.5])));
  assert.throws(()=>S.describe(pack(Array(41).fill(1))));
  const data=pack();data[1].report.kind='squat';
  assert.throws(()=>S.describe(data));
  data[1].report.kind='deadlift';data[1].report.stages.pop();
  assert.throws(()=>S.describe(data));
});

test('仅待发画面进入一个总量有界的请求，缺失任何一帧都不发送',()=>{
  let calls=0;
  scope.window.ByTimeLiftCapture={
    render(still){assert.ok(still.box);return 'masked'},
    rgb(c,limit){assert.equal(c,'masked');assert.ok(20*limit<=3750000);calls++;return {rgb:'pixels'}}
  };
  const data=pack();
  const request=S.offer(data,false);
  assert.equal(request.scope,'set');
  assert.equal(request.confirm,true);
  assert.equal(calls,20);
  assert.equal(request.reps.length,5);
  assert.ok(request.reps.every(r=>r.frames.length===4&&!('confirm' in r)&&r.midProgress===60));
  assert.doesNotMatch(JSON.stringify(request),/images|filename|base64|video|diary/);
  data[0].stills.pop();
  assert.throws(()=>S.offer(data,false));
});
