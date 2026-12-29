// Integration-only: use the actual schemas from a compiled offline worker.
// The caller supplies an isolated process with an in-memory database.
import assert from 'node:assert/strict';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';
import {createAnalysis,preparePhotoPortions} from '../integrations/chatgpt/diary-analysis.mjs';
import {diarySession} from '../integrations/chatgpt/diary-client.mjs';
import {createTraining} from '../integrations/chatgpt/diary-training.mjs';

const yes={confirm:true};
const rice={foodId:1,name:'米饭',grams:200};
const fish={foodId:15,name:'清蒸鱼',grams:560};
const menu=(slot,part,start)=>({title:slot,type:'用餐',start,meal:{slot,items:[part]}});

export async function v3Contract({send,schemas},adapter,stage){
  stage('工具声明');
  const fields=await schemas();
  const {host,writes,loseReply}=adapter(send);
  const grant=host.getAccess();
  grant.inputSchemas=fields;
  for(const name of grant.tools)assert.ok(fields[name]);
  assert.equal(fields.bytime_log_day.properties.version.type,'integer');
  assert.equal(fields.bytime_resolve_analysis.properties.taskId.type,'string');
  const s=diarySession(host),date=await s.connect();
  const yesterday=new Date(Date.parse(date)-86400000).toISOString().slice(0,10);
  const a=createAgent(host),b=createAnalysis(host);
  const expect=(obj,expected,label)=>{
    stage(label+' · '+obj.status);
    assert.equal(obj.status,expected);
    return obj;
  };
  stage('建立日目标、餐次与训练计划');
  await send('set_targets',{date:yesterday,targets:{kcal:2200,protein:140,carbs:240,fat:80}});
  const meal={intent:'meal',mode:'apply',date:yesterday,slot:'午餐',
    items:[{foodId:1,grams:200,basis:'熟重'},{foodId:2,grams:120}]};
  const first=expect(await a.execute(meal,yes),'saved','两项食材同餐');
  assert.equal(first.chart.actual.kcal,430);
  expect(await a.execute(meal,yes),'same','重复一餐');
  const more=expect(await a.execute({intent:'repeat',date:yesterday,mode:'apply'},yes,first),'saved','明确再吃一份');
  assert.equal(more.chart.actual.kcal,860);
  const back=expect(await a.undo(more,yes),'saved','撤销多吃的一份');
  assert.equal(back.chart.actual.kcal,430);
  const base=await s.day(date);
  const schedule=await send('schedule',{date,version:base.version,
    tasks:[menu('午餐',rice,'12:00'),menu('晚餐',fish,'20:30'),
      {type:'训练',title:'上肢力量',start:'19:30',end:'20:05',movements:[
        {name:'平板卧推',sets:4,reps:5,kg:95,restSeconds:180}]}]});
  const [lunch,,taskId]=schedule.ids;
  const view=expect(await a.execute({intent:'balance',mode:'read'}),'read','餐食计划预留');
  assert.equal(view.chart.reserved.kcal,932);
  const sample=preparePhotoPortions({date,slot:'午餐',observed:true,photoScope:'served',netGrams:250.23,
    items:[{...rice,grams:440,portionBasis:'image',eatenPercent:50},
      {name:'鸡蛋',foodId:3,grams:50,portionBasis:'weighed'}]});
  const preview=expect(await b.prepare(sample.input),'preview','按已称鸡蛋锁重分配');
  const saved=expect(await b.confirm(preview,yes),'saved','仅保存分析');
  assert.equal(saved.item.booking.linksAnalysis,true);
  assert.deepEqual(saved.item.portions,[200.23,50]);
  assert.equal((await s.day(date)).meals.length,0);
  loseReply('resolve_analysis');
  const lunchResult=expect(await b.resolve(saved.item,{...yes,action:'确认记入'}),'recovered','餐图完成原任务及丢失回执');
  assert.equal(lunchResult.analysisLinked,true);
  assert.equal(lunchResult.taskCompleted,true);
  const d=await s.day(date);
  assert.equal(d.meals.length,1);assert.equal(d.tasks.find(t=>t.id===lunch).status,'完成');
  assert.equal(d.nutrition.budget.reserved.kcal,700);
  assert.equal(d.meals[0].totals.kcal,303.77);
  const current=writes.length;
  const change={intent:'portion',mode:'apply',slot:'午餐',grams:150,foodId:1,basis:'熟重'};
  const test=expect(await a.execute({...change,mode:'simulate'},yes),'preview','原餐试算');
  assert.equal(test.writable,false);assert.equal(test.forecast.actual.kcal,245.5);
  assert.equal(test.forecast.remaining.kcal,1954.5);assert.equal(test.forecast.available.kcal,1254.5);
  assert.equal((await s.day(date)).version,d.version);assert.equal(writes.length,current);
  const corrected=expect(await a.execute(change,yes),'saved','同一餐正式更正');
  assert.equal(corrected.id,d.meals[0].id);assert.equal(corrected.chart.available.kcal,1254.5);
  assert.equal(writes.length,current+1);
  const two=expect(await a.execute({intent:'retarget',date:yesterday,mode:'preview'},yes,corrected),'preview','跨日双预览');
  assert.equal(two.writable,true);assert.equal(two.days.length,2);assert.equal(writes.length,current+1);
  assert.deepEqual(two.days.map(d=>[d.before.totals.kcal,d.after.totals.kcal]),[[245.5,303.77],[430,372]]);
  loseReply('update_meals');
  const check=expect(await a.confirm(two,yes),'pending','两日更正丢失回执');
  const both=expect(await a.retry(check,yes),'recovered','核对原请求与两天版本');
  assert.deepEqual(both.days.map(d=>[d.id,d.chart.actual.kcal]),[[corrected.id,303.77],[first.id,372]]);
  assert.equal((await s.day(date)).tasks.find(t=>t.id===lunch).status,'完成');
  assert.equal(both.days[0].chart.reserved.kcal,700);
  const restored=expect(await a.undo(both,yes),'saved','两日一起撤销');
  assert.deepEqual(restored.days.map(d=>[d.id,d.chart.actual.kcal]),[[corrected.id,245.5],[first.id,430]]);
  assert.equal((await a.undo(corrected,yes)).status,'conflict');
  const step={intent:'set',mode:'apply',name:'平板卧推',kg:95,successes:5};
  const one=expect(await a.execute({...step,setNumber:1},yes),'saved','卧推第一组');
  assert.equal(one.chart.totalVolumeKg,475);
  loseReply('step');
  const second=expect(await a.execute({...step,setNumber:2,successes:4,failedReps:1,remainingMinutes:12},yes),
    'recovered','卧推第二组及回执丢失');
  assert.equal(second.chart.totalVolumeKg,855);assert.equal(second.nextSetNumber,3);
  assert.equal(second.window.timeSeconds,420);
  const continued=expect(await createAgent(host).resume({taskId}),'read','更换对话后续练');
  assert.equal(continued.nextSetNumber,3);assert.equal(continued.last.failedReps,1);
  const three=expect(await a.execute({...step,setNumber:3},yes),'saved','卧推第三组');
  assert.equal(three.chart.totalVolumeKg,1330);
  const four=expect(await a.execute({...step,setNumber:4,successes:0,failedReps:1},yes),'saved','第四组未完成');
  assert.equal(four.chart.totalVolumeKg,1330);
  const review=await createTraining(host).resume({taskId});
  assert.equal(review.reviewRequired,true);assert.equal(review.finished,false);
  assert.equal(review.failedSets.length,1);
  assert.equal((await s.day(date)).meals.length,1);
  return Object.keys(fields).length;
}
