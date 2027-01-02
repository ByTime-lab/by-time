// Narrow, read-only projections for the existing diary host. Recalculate
// every displayed dose from its source rows. Free-form explanations, notes
// and user-defined identifiers outside the diary ID format never propagate.
export function strengthChecks({require,id,dateOK,integer,within,rounded,object,equal,exact,canonical,exerciseIds}){
  const check=ok=>require(ok,'conflict');
  const sum=(rows,key)=>rows.reduce((n,x)=>n+x[key],0);
  const sideOK=s=>[undefined,'left','right'].includes(s.side)&&
    (s.perSide===undefined||typeof s.perSide==='boolean')&&!(s.side&&s.perSide);
  const roleOK=s=>[undefined,'top','backoff'].includes(s.setRole);
  const sameSide=(a,b)=>a.side===b.side&&!!a.perSide===!!b.perSide;
  const weight=n=>within(n,0,1200)&&rounded(n)===n;
  const nullable=(x,test)=>x===null||test(x);
  const effort=n=>within(n,1,10);
  const groupFields=s=>({perSide:!!s.perSide,...(s.side?{side:s.side}:{}),...(s.setRole?{setRole:s.setRole}:{})});
  function validateMatch(s,request){
    require(exact(request,['kind','kg','sets','reps','perSide','side','setRole'])&&
      ['last','closest','complete'].includes(request.kind)&&sideOK(request)&&roleOK(request));
    const {kg,sets,reps}=request;
    const dose=['kg','sets','reps'].filter(k=>k in request).length;
    require(dose===3&&weight(kg)&&integer(sets,1,100)&&integer(reps,1,500)||!dose&&request.kind==='last');
    const shape=s.access.inputSchemas?.bytime_history?.properties?.match?.properties;
    require(object(shape)&&Object.keys(request).every(k=>Object.hasOwn(shape,k)&&object(shape[k])&&
      (!['kind','side','setRole'].includes(k)||Array.isArray(shape[k].enum)&&shape[k].enum.includes(request[k]))),
      'unsupported');
  }
  function session(src,scope,from,to){
    if(src===null)return null;
    check(object(src)&&dateOK(src.date)&&src.date>=from&&src.date<=to&&
      Number.isSafeInteger(src.version)&&src.version>0&&Array.isArray(src.blocks)&&
      integer(src.blocks.length,1,5000)&&(src.taskId===undefined||id(src.taskId)));
    let position=0,previous=null;
    const blocks=src.blocks.map(b=>{
      check(object(b)&&id(b.id)&&b.name===scope.name&&b.exerciseId===exerciseIds.get(scope.name)&&
        b.phase==='正式'&&b.unit==='kg'&&nullable(b.kg,weight)&&sideOK(b)&&sameSide(b,scope)&&roleOK(b)&&
        (!scope.setRole||scope.setRole===b.setRole)&&integer(b.plannedSets,1,100)&&
        typeof b.failed==='boolean'&&integer(b.sets,0,b.plannedSets)&&(b.failed?b.sets===0:b.sets>0)&&
        (b.reps===null?b.failed:integer(b.reps,1,500))&&b.successReps===(b.reps??0)*b.sets&&
        nullable(b.failedReps,n=>integer(n,1,500)&&b.plannedSets===1&&b.reps!==null)&&
        (b.restSeconds===undefined||integer(b.restSeconds,0,3600))&&
        b.failedAttempts===Number(b.failed||!!b.failedReps)&&nullable(b.rpe,effort)&&
        nullable(b.rpeMax,n=>effort(n)&&b.rpe!==null&&n>=b.rpe)&&nullable(b.rir,n=>integer(n,0,10)));
      const volumeKg=b.kg===null&&b.sets?null:rounded((b.kg??0)*b.successReps*(b.perSide?2:1));
      check(b.volumeKg===volumeKg);
      if(src.taskId){
        check(b.plannedSets===1&&integer(b.movementNumber,1,40)&&integer(b.setNumber,1,100));
        const next=b.movementNumber*100+b.setNumber;
        check(b.priorAttempt===undefined||b.priorAttempt===true&&b.failed);
        if(previous?.priorAttempt){
          check(next===position&&previous.id===b.retryOf&&previous.setRole===b.setRole);
        }else check(next>position&&b.retryOf===undefined);
        position=next;previous=b;
      }else check(b.movementNumber===undefined&&b.setNumber===undefined&&
        b.retryOf===undefined&&b.priorAttempt===undefined);
      return {id:b.id,kg:b.kg,sets:b.sets,reps:b.reps,plannedSets:b.plannedSets,successReps:b.successReps,
        failed:b.failed,failedAttempts:b.failedAttempts,failedReps:b.failedReps,rpe:b.rpe,rpeMax:b.rpeMax,
        ...(b.restSeconds!==undefined?{restSeconds:b.restSeconds}:{}),
        rir:b.rir,volumeKg,...groupFields(b),...(src.taskId?{movementNumber:b.movementNumber,setNumber:b.setNumber}:{}),
        ...(b.retryOf?{retryOf:b.retryOf}:{}),...(b.priorAttempt?{priorAttempt:true}:{})};
    });
    check(!previous?.priorAttempt);
    const recordIds=blocks.map(b=>b.id);
    const sets=sum(blocks,'sets'),failedAttempts=sum(blocks,'failedAttempts');
    const known=blocks.filter(b=>b.volumeKg!==null&&b.sets);
    const knownVolumeKg=known.length?rounded(sum(known,'volumeKg')):null;
    const unknownLoadSets=sum(blocks.filter(b=>b.volumeKg===null),'sets');
    const volumeKg=unknownLoadSets?null:knownVolumeKg;
    check(equal(recordIds,src.recordIds)&&new Set(recordIds).size===recordIds.length&&
      src.sets===sets&&src.failedAttempts===failedAttempts&&src.unknownLoadSets===unknownLoadSets&&
      src.knownVolumeKg===knownVolumeKg&&src.volumeKg===volumeKg);
    return {date:src.date,version:src.version,recordIds,sets,blocks,failedAttempts,
      knownVolumeKg,unknownLoadSets,volumeKg,...(src.taskId?{taskId:src.taskId}:{})};
  }
  function dose(src,actual,plan){
    if(src===null)return null;
    check(object(src)&&actual&&actual.date===src.date&&src.version===actual.version&&
      actual.taskId===src.taskId&&src.unit==='kg'&&Array.isArray(src.recordIds)&&src.recordIds.length>0);
    const selected=new Set(src.recordIds),rows=actual.blocks.filter(b=>selected.has(b.id)),first=rows[0];
    check(first&&equal(rows.map(b=>b.id),src.recordIds)&&(rows.length===1||actual.taskId)&&
      rows.every(row=>row.sets>0&&row.kg===first.kg&&row.reps===first.reps&&row.setRole===first.setRole&&
        (!plan||!row.failedAttempts))&&first.kg===src.kg&&first.reps===src.reps&&
      first.setRole===src.setRole&&sameSide(first,src)&&sideOK(src));
    const loads=rows.flatMap(b=>b.rpe!==null?[b.rpeMax??b.rpe]:[]);
    const reserves=rows.flatMap(b=>b.rir!==null?[b.rir]:[]);
    const maxRpe=loads.length?Math.max(...loads):null,minRir=reserves.length?Math.min(...reserves):null;
    const sets=sum(rows,'sets'),failedReps=rows.reduce((n,b)=>n+(b.failedReps??0),0);
    check(src.sets===sets&&src.maxRpe===maxRpe&&src.minRir===minRir&&src.failedReps===failedReps);
    return {date:actual.date,version:actual.version,recordIds:[...src.recordIds],maxRpe,minRir,
      sets,kg:first.kg,reps:first.reps,failedReps,...groupFields(first)};
  }
  function matchPart(data,name,request,from,to,daily){
    const target={...request,perSide:!!request.perSide};
    delete target.kind;
    check(object(data)&&data.from===from&&data.to===to&&data.kind===request.kind&&data.exercise===name&&
      data.exerciseId===exerciseIds.get(name)&&equal(data.target,target));
    const actual=session(data.session,{...target,name},from,to);
    const alternative=session(data.nearest,{...target,name},from,to);
    check(!alternative||!actual&&request.kind==='complete');
    const match=actual??alternative;
    if(!match)return null;
    const source=daily.find(d=>d.date===match.date);
    check(source?.version===match.version);
    if(source.workouts){
      const stored=new Map(source.workouts.map(w=>[w.id,w]));
      for(const b of match.blocks){
        const w=stored.get(b.id);
        check(w&&w.name===name&&(w.phase??'正式')==='正式'&&(w.kg??null)===b.kg&&
          (w.reps??null)===b.reps&&w.sets===b.plannedSets&&w.completedSets===b.sets&&sameSide(b,w)&&
          w.setRole===b.setRole&&!!w.failed===b.failed&&(w.failedReps??null)===b.failedReps&&
          w.retryOf===b.retryOf&&w.priorAttempt===b.priorAttempt&&
          (b.restSeconds===undefined||w.restSeconds===b.restSeconds)&&
          (w.rpe??null)===b.rpe&&(w.rpeMax??null)===b.rpeMax&&(w.rir??null)===b.rir&&
          (!match.taskId||w.taskId===match.taskId&&w.movementNumber===b.movementNumber&&w.setNumber===b.setNumber));
      }
    }
    const candidate=(data.session??data.nearest).comparison;
    const ref=dose(candidate,match,false);
    check(ref?target.kg!==undefined&&ref.kg!==null:request.kind==='last'&&
      (target.kg===undefined||!match.blocks.some(b=>b.sets&&b.kg!==null)));
    if(!ref)return {...match,comparison:null};
    const kgDelta=rounded(ref.kg-target.kg),setsDelta=ref.sets-target.sets,repsDelta=ref.reps-target.reps;
    const complete=kgDelta===0&&repsDelta===0&&setsDelta>=0;
    const score=Number((Math.abs(kgDelta)/Math.max(target.kg,1)+Math.abs(repsDelta)/target.reps+
      Math.max(0,-setsDelta)/target.sets).toFixed(10));
    check(candidate.kgDelta===kgDelta&&candidate.repsDelta===repsDelta&&candidate.setsDelta===setsDelta&&
      candidate.complete===complete&&candidate.score===score&&(request.kind!=='complete'||!!actual===complete));
    return {...match,comparison:{...ref,kgDelta,setsDelta,repsDelta,complete,score}};
  }
  function combine(matches,name,request,from,to){
    // Pages arrive oldest first. Equal distances resolve to the newest day.
    const choices=matches.filter(Boolean).reverse();
    if(request.kind!=='last')choices.sort((a,b)=>a.comparison.score-b.comparison.score);
    const best=choices[0]??null;
    const nearest=request.kind==='complete'&&!best?.comparison.complete?best:null;
    return {kind:request.kind,exercise:name,from,to,session:nearest?null:best,nearest,
      target:{...groupFields(request),...(request.kg!==undefined?{kg:request.kg,reps:request.reps,sets:request.sets}:{})}};
  }
  function evidence(entries,rows,from,to){
    if(entries===undefined)return [];
    const used=new Set();
    check(Array.isArray(entries)&&entries.length<=rows.length);
    return entries.map(item=>{
      check(object(item)&&integer(item.index,1,rows.length)&&!used.has(item.index));
      used.add(item.index);
      const row=rows[item.index-1];
      check(canonical(item.name)===row.name&&row.reps&&(row.phase??'正式')==='正式'&&roleOK(item));
      const scope={...row,setRole:item.setRole};
      const actual=session(item.actual,scope,from,to),newerAttempt=session(item.newerAttempt,scope,from,to);
      const reference=dose(item.reference,actual,true);
      check(!newerAttempt||reference&&newerAttempt.date>=actual.date);
      if(reference)check(reference.reps>=row.reps);
      return {index:item.index,name:row.name,actual,reference,newerAttempt,
        recheck:'复核同动作、同侧别的组次和主观强度，再判断是否调整负重。'};
    });
  }
  function execution(entries,rows){
    if(entries===undefined)return [];
    const used=new Set();
    check(Array.isArray(entries)&&entries.length<=rows.length);
    const guides=entries.map(e=>{
      check(object(e)&&integer(e.index,1,rows.length)&&!used.has(e.index));
      used.add(e.index);
      const row=rows[e.index-1];
      if(e.type==='circuit'){
        check(row.reps&&e.setsPerTurn===1);
        return {index:e.index,type:'circuit',setsPerTurn:1};
      }
      check(e.type==='interval'&&row.seconds&&row.sets===1&&integer(e.repeats,1,100)&&
        [e.startSeconds,e.workSeconds,e.easySeconds,e.endSeconds].every(n=>integer(n,1,86400))&&
        e.startSeconds+e.endSeconds+e.repeats*(e.workSeconds+e.easySeconds)===row.seconds);
      return {index:e.index,type:'interval',startSeconds:e.startSeconds,repeats:e.repeats,
        workSeconds:e.workSeconds,easySeconds:e.easySeconds,endSeconds:e.endSeconds};
    });
    check(guides.filter(e=>e.type==='circuit').length!==1);
    return guides;
  }
  return {evidence,execution,validateMatch,matchPart,combine};
}
