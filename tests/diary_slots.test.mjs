// Synthetic single-day fixtures. A desktop clock and an adopted plan are
// independent records in the shared diary. No tools outside this stub run.
import test from 'node:test';
import assert from 'node:assert/strict';
import {createDiary} from '../integrations/chatgpt/diary-client.mjs';
import {createTraining} from '../integrations/chatgpt/diary-training.mjs';

const date='2025-03-25',slot='午餐',time='15:00';
const move={name:'平板卧推',sets:2,reps:5,kg:30};
const meal={slot,items:[{name:'米饭',grams:100,foodId:1}]};
const nutrients={kcal:116,protein:2.6,carbs:25.9,fat:.3};
const mealClock={id:'slot_lunch',slotKey:'lunch',slotStatus:'planned',type:'用餐',status:'待办',start:time};
const gymClock={...mealClock,id:'slot_training',slotKey:'training',type:'训练'};
const plannedMeal={id:'menu_lunch',type:'用餐',status:'待办',meal};
const plannedGym={id:'desk_'+date,type:'训练',status:'待办',movements:[move]};
const tool=name=>'bytime_'+name;
function fixture(tasks){
  const access={tools:['connect','estimate_meal','nutrition','history','next_plan','diet_plan','log_day','schedule'].map(tool),
    generation:1,write:new Set([tool('log_day'),tool('schedule')])};
  const day={date,version:7,tasks:structuredClone(tasks)};
  const f={writes:[],calls:[],day};
  const host={getAccess:()=>access,invoke:async(name,args)=>{
    f.calls.push(name);
    if(name===tool('connect'))return {today:date,diaryConnected:true,timezone:'Asia/Shanghai'};
    if(name===tool('history'))return {from:date,to:date,truncated:false,daily:[day],daysWithRecords:1};
    if(name===tool('nutrition'))return {date,version:day.version,meals:day.meals??[]};
    if(name===tool('estimate_meal'))return {totals:nutrients,items:meal.items};
    if(name===tool('next_plan'))return {date,asOf:date,kind:'只读草案',
      profile:{date,asOf:date,version:day.version},readiness:{pain:false},
      training:{date,available:{maxMinutes:45,windows:['14:00–18:00']},movements:[move]}};
    if(name===tool('diet_plan'))return {date,version:day.version,info:{remaining:{kcal:600}},status:'ready',
      plans:[{slot,nutrients,items:[{...meal.items[0],nutrients,possibleAllergens:[]}],
        task:{type:'用餐',title:'午餐 · 米饭',meal}}]};
    assert.ok(access.write.has(name));
    f.writes.push({name,args});
    const id='sample-'+f.writes.length;
    if(name===tool('schedule')){
      assert.equal(args.version,day.version);
      day.tasks.push({...args.tasks[0],id,status:'待办'});
    }else if(args.meals){
      day.meals=[{...args.meals[0],id,totals:nutrients}];
      day.nutrition={completed:false,meals:1,totals:nutrients};
    }else{
      day.workouts=[{...args.workouts[0],id,volumeKg:300}];
      day.training={completedSets:2,workSets:2,volumeKg:300,durationMinutes:0,distanceM:0};
    }
    return {date,version:++day.version,duplicate:false,ids:[id]};
  }};
  f.diary=createDiary(host);
  f.training=createTraining(host);
  f.log=async training=>{
    if(!training)return f.diary.said('记午餐米饭100克');
    const draft=await f.training.prepare({action:'log',workouts:[move]});
    return draft.status==='preview'?f.training.confirm(draft,{confirm:true}):draft;
  };
  f.adopt=async (training,schedule={start:time,end:'15:40'})=>{
    const plan=training?await f.training.nextPlan({}):await f.training.dietPlan({slots:[slot]});
    assert.equal(plan.status,'preview');
    const draft=await f.training.prepare({action:'adopt',plan,...(!training?{slot}:{}),...schedule});
    return draft.status==='preview'?f.training.confirm(draft,{confirm:true}):draft;
  };
  return f;
}

for(const [label,training,clock,plan] of [['餐食',false,mealClock,plannedMeal],['训练',true,gymClock,plannedGym]]){
  test(label+'只有时钟时允许登记，不代用户完成提醒、不要求更多权限',async()=>{
    for(const variation of [{},{start:undefined,slotStatus:undefined},{slotStatus:'active'}]){
      if(!training&&variation.slotStatus==='active')continue;
      const t={...clock,...variation},f=fixture([t]);
      assert.equal((await f.log(training)).status,'saved');
      assert.deepEqual(f.day.tasks,[t]);
      assert.equal(f.writes.length,1);
      assert.equal(f.writes[0].name,tool('log_day'));
      assert.equal('taskId' in f.writes[0].args,false);
      assert.equal(JSON.stringify(f.writes).includes(clock.id),false);
    }
  });

  test(label+'真实待办计划仍走原任务，不能被空时钟掩盖或重复采纳',async()=>{
    for(const order of [[clock,plan],[plan,clock]]){
      const f=fixture(order);
      assert.notEqual((await f.log(training)).status,'saved');
      assert.notEqual((await f.adopt(training,{})).status,'saved');
      assert.equal(f.writes.length,0);
    }
    const f=fixture([clock,{...plan,status:'跳过'}]);
    assert.equal((await f.log(training)).status,'saved');
  });

  test(label+'同类型的单个时间点可放置正式计划，保留时钟和各自编号',async()=>{
    const f=fixture([clock]);
    assert.equal((await f.adopt(training)).status,'saved');
    assert.equal(f.day.tasks.length,2);
    assert.deepEqual(f.day.tasks[0],clock);
    assert.equal(f.writes.length,1);
    assert.equal(f.writes[0].name,tool('schedule'));
    assert.equal(f.writes[0].args.version,7);
    assert.equal(JSON.stringify(f.writes).includes(clock.id),false);
  });

  test(label+'其他时段、忙碌、明确起止的日程不能当作空时钟',async()=>{
    for(const task of [training?mealClock:gymClock,{...clock,end:'15:30'},
      {...clock,start:'15:12'},
      {id:'block',type:'忙碌',status:'待办',start:'14:59',end:'15:01'},
      {id:'rest',type:'休息',status:'待办',start:'14:20',end:'15:03'}]){
      const f=fixture([task]);
      assert.equal((await f.adopt(training)).status,'conflict');
      assert.equal(f.writes.length,0);
    }
  });
}

test('时段标识与明细互相矛盾或不合法时暂停，不用标题猜测任务类型',async()=>{
  for(const [task,training] of [
    [{...plannedMeal,slotKey:'dinner',meal:{...meal,slot:'早餐'}},false],
    [{...mealClock,title:'午餐',slotKey:'training'},false],
    [{...gymClock,title:'训练',slotKey:'lunch'},true],
    [{...plannedGym,slotKey:'lunch',movements:[{...move,name:'杠铃深蹲'}]},true],
    [{...mealClock,slotStatus:'invalid'},false]
  ]){
    const f=fixture([task]);
    assert.notEqual((await f.log(training)).status,'saved');
    assert.equal(f.writes.length,0);
  }
});

test('明确又吃了一份不能绕过已有同餐次计划的核对',async()=>{
  const f=fixture([mealClock,plannedMeal]);
  const event=f.diary.extra();
  await f.diary.said('记午餐米饭100克',{extra:event});
  assert.equal(f.writes.length,0);
});

test('计划所属日期、嵌套的餐品或动作来源不符时，不按另一个时段继续读写',async()=>{
  for(const [task,training] of [
    [{...gymClock,date:'2025-03-24'},true],
    [{...mealClock,date:'2025-03-24'},false],
    [{...plannedMeal,meal:{...meal,slot:'晚餐',authorized:false}},false],
    [{...plannedMeal,meal:{...meal,slot:'晚餐',date:'2025-03-24'}},false],
    [{...plannedMeal,meal:{slot:'晚餐',items:[{...meal.items[0],truncated:true}]}},false],
    [{...plannedGym,movements:[{...move,name:'杠铃深蹲',authorized:false}]},true],
    [{...plannedGym,movements:[{...move,name:'杠铃深蹲',date:'2025-03-24'}]},true]
  ]){
    const f=fixture([task]);
    const result=await f.log(training);
    assert.ok(['authorization','conflict'].includes(result.status));
    assert.equal(f.writes.length,0);
    assert.deepEqual(f.calls,[tool('connect'),tool('history')]);
  }
});

test('不同餐次和不同动作的真实计划不应妨碍本次实绩登记',async()=>{
  for(const [task,training] of [[{...plannedMeal,meal:{...meal,slot:'晚餐'}},false],
    [{...plannedGym,movements:[{...move,name:'杠铃深蹲'}]},true]]){
    const f=fixture([task]);
    assert.equal((await f.log(training)).status,'saved');
    assert.equal(f.writes.length,1);
    assert.deepEqual(f.day.tasks,[task]);
  }
});
