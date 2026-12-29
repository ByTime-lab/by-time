// The last saved set is a fact. The available window is a constraint,
// never an observed duration or authorization to delete the remainder.
import {recordId} from './diary-training.mjs';
import {check,integer,only,equal} from './diary-day-check.mjs';
import {validDate} from './diary-client.mjs';

export function fitRemaining(current,minutes){
  const {movement,upcoming,last}=current;
  // Match the desktop's in-session focus strategy. There is no live
  // timer here, so the last recorded rest must be counted in full.
  const rest=m=>m.restSeconds??(m.phase==='活动度'?60:90);
  const warm=m=>m.phase==='热身'||m.phase==='活动度';
  const work=upcoming.map(m=>{
    const sides=m.perSide?2:1;
    return m.seconds?Math.ceil(m.seconds*sides):m.reps?Math.max(30,5*m.reps)*sides:0;
  });
  const main=upcoming.findIndex(m=>!warm(m));
  const counts=upcoming.map((m,i)=>i<main?m.sets:Number(i===main));
  function account(blocks){
    let prior=last??movement,initial=last?.restSeconds??last?.planRestSeconds??
        rest(prior.name===movement.name?movement:prior),used=0;
    for(const [i,m] of upcoming.entries()){
      const sets=counts[i];
      if(!sets)continue;
      if(!work[i])return null;
      const workSeconds=work[i]*sets,restSeconds=initial+(sets-1)*rest(m),changeSeconds=prior.name===m.name?0:60;
      used+=workSeconds+restSeconds+changeSeconds;
      blocks?.push({...m,sets,workSeconds,restSeconds,changeSeconds});
      prior=m;initial=rest(m);
    }
    return used;
  }
  function expand(i){
    const m=upcoming[i];
    if(!work[i]||warm(m)||counts[i]===m.sets)return;
    const lead=[];
    let adjacent=true;
    for(let j=i-1;j>=0;j--){
      const row=upcoming[j];
      if(!warm(row))adjacent=false;
      if((adjacent||row.name===m.name)&&counts[j]<row.sets){
        if(!warm(row)||!work[j])return;
        lead.push(j);
      }
    }
    for(const j of lead)counts[j]=upcoming[j].sets;
    let lo=counts[i],hi=m.sets;
    while(lo<hi){
      counts[i]=Math.ceil((lo+hi)/2);
      const seconds=account();
      if(seconds!==null&&seconds<=minutes*60)lo=counts[i];
      else hi=counts[i]-1;
    }
    counts[i]=lo;
    if(!lo)for(const j of lead)counts[j]=0;
  }
  const minimumSeconds=main<0?null:account();
  if(minimumSeconds===null||minimumSeconds>minutes*60)counts.fill(0);
  else for(const priority of [true,false])upcoming.forEach((m,i)=>{
    if((m.name===upcoming[main].name)===priority)expand(i);
  });
  const blocks=[],removed=[];
  const timeSeconds=account(blocks);
  for(const [i,m] of upcoming.entries())if(counts[i]<m.sets)
    removed.push({...m,firstSetNumber:m.firstSetNumber+counts[i],sets:m.sets-counts[i]});
  const notice=main<0?'余下只有热身或活动度，先核对后续正式组。':
    work.includes(0)?'有动作缺少时长，请核对未纳入的组。':
    removed.length&&blocks.length?'请先核对缩短方案，原计划未改动。':null;
  const sum=k=>blocks.reduce((n,b)=>n+b[k],0);
  return {minutes,scope:upcoming.length===1?'当前动作':'本场余组',keptSets:sum('sets'),
    omittedSets:removed.reduce((n,b)=>n+b.sets,0),workSeconds:sum('workSeconds'),
    restSeconds:sum('restSeconds'),changeSeconds:sum('changeSeconds'),timeSeconds,
    estimate:true,applied:false,minimumSeconds,blocks,removed,...(notice?{notice}:{}),
    choices:blocks.length?[removed.length?'核对缩短方案':'按原休息继续','到此结束']:['到此结束']};
}

export function trimInput(q){
  check(only(q,['intent','mode','date','taskId','minutes'])&&q.intent==='trim'&&
    ['preview','simulate'].includes(q.mode)&&(!Object.hasOwn(q,'date')||validDate(q.date))&&
    recordId(q.taskId)&&integer(q.minutes,1,360),'clarify');
  return {taskId:q.taskId,minutes:q.minutes};
}

export function checkedTrim(p,d,c,state){
  check(p.kind==='缩短余组'&&p.date===d.date&&p.version===d.version&&
    equal(c,p.trimRemaining)&&p.validSeconds===120);
  const base={kind:'trim',date:d.date,version:d.version,taskId:c.taskId,writable:false};
  if(!state){
    check(!p.token);
    return {...base,question:'请先核对这场训练的原计划、已完成组和失败尝试。'};
  }
  const window=fitRemaining(state,c.minutes),done=state.done.reduce((n,v)=>n+v,0);
  const kept=window.keptSets,reduced=window.omittedSets;
  const before={sets:done+kept+reduced,remaining:kept+reduced};
  const data={...base,window,done,before};
  if(!kept||!reduced){
    check(!p.token&&(window.minimumSeconds===null?p.requiredSeconds===undefined:window.minimumSeconds===p.requiredSeconds));
    return {...data,reason:!kept?'余时不足或没有可核对的正式组，保留原计划。':'原计划可以做完，无需缩短。'};
  }
  const counts=state.done.slice();
  for(const m of window.blocks)counts[m.movementNumber-1]+=m.sets;
  const t=d.tasks.find(t=>t.id===c.taskId);
  const {last,movement}=state;
  const prior=last.name===movement.name?movement:last;
  const rest=last.restSeconds??last.planRestSeconds??prior.restSeconds??(prior.phase==='活动度'?60:90);
  check(typeof p.token==='string'&&/^\d{10}_[a-f0-9]{64}$/.test(p.token)&&t?.status==='待办'&&
    p.done===done&&p.lastId===last.id&&p.restSeconds===rest&&equal(counts,p.counts)&&p.keptSets===kept&&
    p.removedSets===reduced&&p.seconds===window.timeSeconds&&p.requiredSeconds===window.minimumSeconds);
  return {...data,after:{sets:done+kept,remaining:kept},counts,reminders:[],
    keptSets:done+kept,removedSets:reduced,changed:[t.id],
    notice:'只缩短余组，保留所有实绩。开练时间、结束时间与晚餐不变。'};
}
