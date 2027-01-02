(() => {
  'use strict';
  const labels={heightCm:'身高（厘米）',age:'年龄（岁）',sex:'性别',nutrition:'配餐方式',weightKg:'体重（公斤）',waistCm:'腰围（厘米）',bodyFatPct:'体脂率（%）',sleepHours:'睡眠（小时）',bedtime:'入睡',wakeTime:'起床',
    sleepQuality:'睡眠质量',fatigue:'疲劳',soreness:'酸痛',motivation:'训练意愿',pulse:'静息心率（次/分）',respiratoryRate:'呼吸（次/分）',
    hrvMs:'心率变异性（毫秒）',steps:'步数',activeKcal:'活动能量（千卡）',activeMinutes:'活动分钟',completedWorkouts:'已完成运动',
    kcal:'能量（千卡）',carbs:'碳水（克）',fat:'脂肪（克）',protein:'蛋白质（克）',goal:'主目标',split:'分化',method:'训练方法',
    trainingDays:'每周训练天数',equipment:'器材',emphasis:'专项',allergens:'过敏原',avoid:'不喜欢的食物',targetWeightKg:'目标体重（公斤）',
    priorities:'目标顺序',pantry:'现有食材',cookMinutes:'备餐时间（分钟）',budget:'每餐预算（元）',kitchen:'厨具',prices:'每百克价格',experienced:'已有训练经验',customDays:'自定义部位',breakfast:'早餐',lunch:'午餐',dinner:'晚餐',training:'训练',bed:'就寝',recovery:'晨间恢复',measure:'身体测量'};
  function prescription(targets={}){
    const units={weight:['负重','公斤'],reps:['次数','次'],effort:['强度','级'],rest:['休息','秒'],durationSeconds:['计时','秒']};
    return Object.entries(targets??{}).filter(([k])=>units[k]).map(([k,r])=>
      '原定'+units[k][0]+' '+r.join(' 至 ')+' '+units[k][1]).join('、');
  }
  function dish(d,state){
    const source={photo:'照片估算',estimate:'估算',weighed:'实测',recipe:'菜品参考',label:'标签'}[d.amountSource];
    const parts=[d.name+(d.portionGrams?' '+d.portionGrams+' 克':''),source,d.yieldGrams?'整锅 '+d.yieldGrams+' 克':''];
    if(d.ingredients?.length)parts.push(d.ingredients.map(i=>i.name+(i.ratio!=null?' '+i.ratio+'%':'')).join('、'));
    if(d.items?.length)parts.push(d.items.map(i=>(state.foods?.[i.foodId]||'食材')+' '+i.grams+' 克').join('、'));
    return parts.filter(Boolean).join(' · ');
  }
  function describe(p,v,state={}){
    if(v==null)return '无记录';
    if(p.kind==='work')return [v.name,v.phase,({top:'顶单',backoff:'回退'})[v.setRole],(v.failed?'失败尝试':v.completedSets?'完成 '+v.completedSets+'/'+v.sets+' 组':'计划 '+v.sets+' 组'),
      v.kg?v.kg+' 公斤':'',v.reps?v.reps+' 次':'',v.seconds?v.seconds+' 秒':'',v.distanceM?v.distanceM+' 米':'',v.minutes!=null?v.minutes+' 分钟':'',prescription(v.targets),
      v.rpe?'强度 '+v.rpe+(v.rpeMax?' 至 '+v.rpeMax:'')+' 级':'',v.restSeconds!=null?'休息 '+v.restSeconds+' 秒':'',v.rir!=null?'剩余 '+v.rir+' 次':'',v.fatigue?'疲劳 '+v.fatigue+' 级':'',v.perSide?'每侧':'',v.failed?'未完成':'',v.timing?'含 '+v.timing.segments.length+' 次节奏':''].filter(Boolean).join(' · ');
    if(p.kind==='menu')return [labels[p.id]||({snack:'加餐',other:'其他'})[p.id],[v.start,v.end].filter(Boolean).join(' 至 '),
      ({planned:'待用餐',done:'已用餐',skipped:'已跳过'})[v.status],v.items.map(i=>(state.foods?.[i.foodId]||'食材')+' '+i.grams+' 克').join('、')].filter(Boolean).join(' · ');
    if(p.kind==='meal'){
      const n=v.nutrients;
      const totals=n?[n.kcal+' 千卡',...Object.entries({protein:'蛋白质',carbs:'碳水',fat:'脂肪',fiber:'膳食纤维'})
        .filter(([k])=>n[k]!=null).map(([k,label])=>label+' '+n[k]+' 克')].join('、'):'';
      return [v.slot,v.mealName,v.dishes.map(d=>dish(d,state)).join('，'),v.source,totals].filter(Boolean).join(' · ');
    }
    if(p.kind==='complete')return '饮食已记完';
    if(p.kind==='busy')return v.start+' 至 '+v.end;
    const key=labels[p.id]||p.label;
    if(p.kind==='slot'){
      const training=p.id==='training';
      return [key,v.clock||(training?'未设开始时间':''),training?(v.minutes?v.minutes+' 分钟':'未单独设置时长'):'',
        ({planned:'待办',done:'完成',active:'进行中',skipped:'跳过'})[v.status]].filter(Boolean).join(' · ');
    }
    if(p.kind==='test')return (state.labels?.[v.metric]||v.metric)+' · '+v.value+(v.loadKg?' · '+v.loadKg+' 公斤':'');
    if(p.kind==="setting"&&p.id==="canteen")return "食堂计价 · "+v.yuanPerUnit+" 元／"+v.unitGrams+" 克"+(v.riceGramsPerBowl?" · 每碗米饭 "+v.riceGramsPerBowl+" 克":"");
    if(p.kind==="setting"&&["minutes","bedtime","wakeTime","sleepHours","targetWaistCm","diet"].includes(p.id))
      return ({minutes:"单次训练（分钟）",bedtime:"目标入睡",wakeTime:"目标起床",sleepHours:"睡眠目标（小时）",targetWaistCm:"目标腰围（厘米）",diet:"饮食模式"})[p.id]+" · "+(state.labels?.[v]||v);
    if(p.id==="prices")return key+" · "+v.map(i=>state.foods?.[i.foodId]+" "+i.value+" 元").join("、");
    const display=x=>Array.isArray(x)?(x.length?x.map(display).join('、'):'无'):typeof x==='boolean'?x?'是':'否':state.labels?.[x]??x;
    return key+' · '+display(v);
  }
  window.ByTimeDiaryDescription=describe;
})();
