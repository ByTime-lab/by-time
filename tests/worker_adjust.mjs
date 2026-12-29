// One isolated authenticated account in a local service build, one temporary
// Windows database and a frozen morning. No generated triggers or messages.
import assert from 'node:assert/strict';
import {diarySession} from '../integrations/chatgpt/diary-client.mjs';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';
import {createAnalysis,preparePhotoPortions} from '../integrations/chatgpt/diary-analysis.mjs';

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
  const check=async(label,time,goal,op='sync',extra={})=>{
    stage(label+' · 本机回读');
    const {view}=await pc.open({op,clock:time,...extra});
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
    const b=createAnalysis(host);
    const sample=preparePhotoPortions({date,slot:'午餐',observed:true,photoScope:'served',netGrams:250.23,
      items:[{name:'米饭',foodId:1,grams:440,portionBasis:'image',eatenPercent:50},
        {name:'鸡蛋',foodId:3,grams:50,portionBasis:'weighed'}]});
    const preview=expect(await b.prepare(sample.input),'preview','按已称鸡蛋锁重分配');
    const saved=expect(await b.confirm(preview,yes),'saved','仅保存分析');
    same('原计划可完成',saved.item.booking.linksAnalysis,true);
    same('已吃重量与锁重',saved.item.portions,[200.23,50]);
    same('分析不会记餐',(await s.day(date)).meals.length,0);
    const r=expect(await b.resolve(saved.item,{...yes,action:'确认记入'}),'saved','完成原餐');
    const proposal=expect(await b.prepareRelease(r.item),'preview','单独核对本餐接收端');
    same('临时设备',proposal.devices,1);
    const grant=expect(await b.release(proposal,{...yes,devices:1}),'saved','授权本餐');
    same('不能把授权当成实收',grant.desktop,'unverified');
    const lunch=await check('午餐回读','12:15',{...adjusted,meals:1,kcal:303.77});
    same('午餐原任务完成',lunch.tasks.find(t=>t.id===lunchId)?.status,'完成');
    same('晚餐仍然预留',lunch.nutrition.budget.reserved.kcal,700);
    const change={intent:'portion',mode:'apply',slot:'午餐',grams:150,foodId:1,basis:'熟重'};
    const corrected=expect(await agent.execute(change,yes),'saved','原餐更正克重');
    same('更正前后只有一餐',corrected.id,lunch.meals[0].id);
    same('可安排',corrected.chart.available.kcal,1194.5);
    const newer=(await b.list({id:r.item.id})).items[0];
    const again=expect(await b.prepareRelease(newer),'preview','更正后重新授权');
    same('明确本餐变更',again.revised,true);
    same('新实吃熟重',again.items[0].grams,150);
    loseReply('resolve_analysis');
    expect(await b.release(again,{...yes,devices:1}),'recovered','找回更新授权回执');
    const revised={...adjusted,meals:1,kcal:245.5};
    await check('原餐更正','12:20',revised);
    await check('更正后重启','12:21',revised,'restart');
    await check('晚间改期只提醒一次','19:15',{...revised,reminder:null},'claim');
    const step=(movementNumber,setNumber,kg,successes,extra={})=>
      agent.execute({intent:'set',mode:'apply',taskId,movementNumber,setNumber,kg,successes,...extra},yes);
    for(let n=1;n<=3;n++)expect(await step(1,n,55,5),'saved','热身第'+n+'组');
    const working={...revised,reminder:null};
    await check('热身单列','19:37',{...working,completed:3},'silent');
    expect(await step(2,1,95,5),'saved','正式第一组');
    loseReply('step');
    const partial=expect(await step(2,2,95,4,{failedReps:1,remainingMinutes:12}),'recovered','正式第二组断网恢复');
    same('下一组',partial.nextSetNumber,3);
    same('正式第二组训练量',partial.chart.totalVolumeKg,855);
    same('时间选项未自动采纳',partial.window.applied,false);
    same('不挤占休息',partial.window.timeSeconds<=720&&partial.window.restSeconds>=240,true);
    await check('做成四次未起一次','19:53',{...working,completed:5,volume:855},'restart');
    const resumed=expect(await createAgent(host).resume({taskId}),'read','换对话续练');
    same('接正式组',[resumed.movementNumber,resumed.nextSetNumber,resumed.last.failedReps],[2,3,1]);
    same('只取计划时间，不捏造组间实休',[resumed.restSeconds,resumed.restBasis,resumed.last.restSeconds],
      [240,'上组计划',undefined]);
    const short={...working,sets:7};
    const trimFrame={intent:'trim',mode:'preview',taskId,minutes:12};
    const other=createAgent(host);
    const previewTrim=expect(await other.prepare(trimFrame),'preview','在对话中核对余组');
    same('同一组的剩余时间一致',previewTrim.window.timeSeconds,partial.window.timeSeconds);
    same('同时核对完整休息、正式组与换项',
      [previewTrim.window.timeSeconds,previewTrim.window.restSeconds,previewTrim.window.keptSets],[620,480,2]);
    same('只动余组',[previewTrim.before.sets,previewTrim.after.sets,previewTrim.done],[9,7,5]);
    const previewOnly=expect(await other.prepare({...trimFrame,mode:'simulate'}),'preview','只试算');
    same('纯试算不授权',previewOnly.writable,false);
    await check('对话预览未改组次','19:53',{...working,completed:5,volume:855});
    loseReply('schedule');
    const uncertain=expect(await other.confirm(previewTrim,yes),'pending','缩短后回执丢失');
    const shorter=expect(await other.retry(uncertain,yes),'recovered','核对缩短状态');
    same('没有改动提醒',shorter.reminders,[]);
    same('已完成组位置不变',shorter.done,5);
    const readback=await check('对话确认缩短','19:53',{...short,completed:5,volume:855},'restart');
    const afterTrim=expect(await createAgent(host).resume({taskId}),'read','缩短后切换新对话');
    same('保留失败尝试与组号',[afterTrim.nextSetNumber,afterTrim.last.failedReps],[3,1]);
    expect(await other.undo(shorter,yes),'saved','撤销对话缩短');
    const reverted=await check('恢复原余组','19:53',{...working,completed:5,volume:855});
    same('实绩完全未改',reverted.workouts,readback.workouts);
    const stale=expect(await other.prepare(trimFrame),'preview','保留旧预览供实测');
    await check('电脑确认缩短','19:53',{...short,completed:5,volume:855},'shorten',
      {seconds:partial.window.timeSeconds});
    const doneBench=await check('电脑续练卧推','19:58',{...short,completed:6,volume:1330},'complete-bench');
    const submitted=writes.length;
    expect(await other.confirm(stale,yes),'conflict','另一端已做完下一组');
    same('旧选择不产生新提交',writes.length,submitted);
    same('失败尝试仍保留',doneBench.workouts.filter(w=>w.failedReps===1).length,1);
    const completedHere=doneBench.workouts.find(w=>w.stepKey===taskId+'-2-3');
    same('电脑完成未报告实际休息',completedHere?.restSeconds,undefined);
    const after=expect(await createAgent(host).resume({taskId}),'read','电脑完成后换回对话');
    same('改练划船',[after.movementNumber,after.nextSetNumber],[3,1]);
    const last=expect(await step(3,1,40,10),'saved','划船收尾');
    same('已完成',last.finished,true);
    const finished={...short,completed:7,volume:1730,status:'done'};
    await check('收尾不催促','20:04',finished,'silent');
    const close=await check('重启仍已完成','20:05',finished,'restart');
    same('训练原任务完成',close.tasks.find(t=>t.id===taskId)?.status,'完成');
    return checks;
  }finally{await pc.close()}
}
