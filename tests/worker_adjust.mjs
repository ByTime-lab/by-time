// One isolated authenticated account in a local service build, one temporary
// Windows database and a frozen morning. No generated triggers or messages.
import assert from 'node:assert/strict';
import {diarySession} from '../integrations/chatgpt/diary-client.mjs';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';

const plan=[
  {name:'平板卧推',sets:3,reps:5,kg:55,restSeconds:90,phase:'热身'},
  {name:'平板卧推',sets:6,reps:5,kg:95,restSeconds:240},
  {name:'坐姿划船',sets:5,reps:10,kg:40,restSeconds:150},
  {name:'哑铃肩推',sets:4,reps:10,kg:15,restSeconds:150}
];
const yes={confirm:true};
const choose={...yes,choice:'balance',recordSleep:true,lockDinner:true};
const frame={intent:'adjust',mode:'preview',keep:'卧推',clock:'19:30',minutes:35,sleep:5.5,meeting:{end:'19:15'}};

export async function adjustContract({send,automatic,schemas},adapter,desktop,stage){
  stage('整日演示启动');
  const {host,writes,loseReply}=adapter(send);
  host.getAccess().inputSchemas=await schemas();
  const s=diarySession(host),date=await s.connect(),agent=createAgent(host);
  const yesterday=new Date(Date.parse(date)-86400000).toISOString().slice(0,10);
  const pc=desktop(automatic);
  const expect=(v,status,label)=>{
    stage(label+' · '+v.status);
    assert.equal(v.status,status);
    return v;
  };
  const same=(name,x,y)=>{
    stage(name);assert.deepEqual(x,y);
  };
  let checks=0;
  const check=async(label,time,goal,op='sync')=>{
    stage(label+' · 本机回读');
    const {view}=await pc.open({op,clock:time});
    const d=await s.day(date);
    same(label+' · 版本',view.version,d.version);
    same(label+' · 任务',view.start,d.tasks.find(t=>t.type==='训练')?.start);
    for(const [k,v] of Object.entries(goal))same(label+' · '+k,view[k],v);
    same(label+' · 训练实绩',view.completed,d.training?.completedSets??0);
    same(label+' · 正式训练量',view.volume??0,d.training?.volumeKg??0);
    same(label+' · 餐数',view.meals,d.meals.length);
    same(label+' · 预留',view.reserved,d.nutrition.budget.reserved);
    same(label+' · 可安排',view.available,d.nutrition.budget.available);
    same(label+' · 恢复',view.sleep,d.recovery.sleepHours??null);
    checks++;
    console.log([label,view.version,view.start,view.minutes,view.sleep??'—',view.completed+'/'+view.sets,
      view.volume??'—',view.meals,view.kcal??'—',view.reminder??'—'].join(' | '));
    return d;
  };
  try{
    await pc.open({day:date,adjust:true});
    stage('新增合成目标与昨日完成记录');
    await send('set_targets',{date:yesterday,targets:{kcal:2140,protein:119,carbs:250,fat:66,
      goal:'提升最大力量',equipment:['杠铃','哑铃','拉力器']}});
    await send('log_day',{date:yesterday,recovery:{sleepHours:7},workouts:[{name:'平板卧推',kg:95,sets:3,reps:5,rpe:8}]});
    const menu=(slot,start,item)=>({type:'用餐',title:slot,start,meal:{slot,items:[item]}});
    stage('写入合成日程');
    const initial=await send('schedule',{date,version:0,tasks:[
      {title:'上肢',type:'训练',start:'18:00',end:'19:30',movements:plan},
      menu('午餐','12:00',{name:'米饭',foodId:1,grams:200}),
      menu('晚餐','20:30',{name:'清蒸鱼',foodId:15,grams:560}),
      {title:'就寝',type:'就寝',start:'23:00'}]});
    const [taskId,lunchId]=initial.ids;
    const before={start:'18:00',minutes:90,sets:18,completed:0,sleep:null,reminder:'17:45'};
    const adjusted={start:'19:30',minutes:35,sets:9,completed:0,sleep:5.5,reminder:'19:15'};
    console.log('步骤 | 版本 | 训练 | 分钟 | 睡眠 | 组数 | 公斤 | 餐 | 实吃 | 提醒');
    await check('原日程','09:10',before);
    const q=expect(await agent.prepare({...frame,meeting:{}}),'clarify','缺会议结束时间');
    same('只追问会议结束时间',q.question,'会议几点结束？');
    const trial=expect(await agent.prepare(frame),'preview','试排');
    same('近一次同重量',trial.prior[0].sets,3);
    same('最近睡眠',trial.sleep[0].hours,7);
    same('两种选择',trial.options.map(o=>o.counts),[[3,6,0,0],[3,3,2,1]]);
    same('固定晚餐',trial.options[1].after.dinner,'20:30');
    same('主项和热身及休息',trial.options[1].seconds,2100);
    same('只读不产生写入',writes.length,0);
    await check('方案预览','09:11',before);
    const result=expect(await agent.confirm(trial,choose),'saved','同次采纳并记睡眠');
    await check('兼顾辅助','09:12',adjusted);
    expect(await agent.undo(result,yes),'saved','撤销当次调整');
    await check('撤回改动','09:13',before);
    const p=expect(await agent.prepare(frame),'preview','重新采纳试排');
    loseReply('schedule');
    const lost=expect(await agent.confirm(p,choose),'pending','确认后回执丢失');
    const restored=expect(await agent.retry(lost,yes),'recovered','恢复原请求');
    same('确认回执只写一次',restored.version,4);
    const d=await check('重试并重启','09:14',adjusted,'restart');
    same('原任务编号',d.tasks[0].id,taskId);
    same('原餐食任务未改动',d.tasks[1].id,lunchId);
    return checks;
  }finally{await pc.close()}
}
