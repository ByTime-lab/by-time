/* Local-only meal drafting. Computed values always come from the meal writer's preview. */
(() => {
  'use strict';
  const fmt=(value,n=2)=>value==null?'—':Number(value).toLocaleString('zh-CN',{maximumFractionDigits:n});
  const el=(tag,text,className)=>{
    const node=document.createElement(tag);
    if(className)node.className=className;
    if(text!=null)node.textContent=text;
    return node;
  };
  const examples=['晚餐 红烧牛肉150克，半碗米饭，水煮蛋一个','番茄炒蛋：鸡蛋100克，西红柿200克，食用油10克；成品重250克，吃了125克'];

  function textEntry(root,ctx,add){
    const input=root.querySelector('[data-recipe-text]'), parse=root.querySelector('[data-recipe-read]');
    const result=root.querySelector('[data-recipe-result]'), accept=root.querySelector('[data-recipe-accept]');
    const note=root.querySelector('[data-recipe-note]');
    let draft=null, version=0;
    function reset(){
      draft=null;
      version++;
      result.replaceChildren();
      accept.hidden=true;
      parse.disabled=false;
      note.textContent='';
    }
    function display(){
      result.replaceChildren();
      const labels={recipe:'参考配方',multiple:'需选做法',unknown:'待补食材',food:'单项食物'};
      for(const dish of draft.dishes){
        const row=el('div',null,'recipe-read-row');
        row.append(el('strong',dish.name||'待填写菜名'));
        if(dish.match==='batch'){
          row.append(el('span',dish.items.length+' 项食材'+(dish.yieldGrams?' · 成品 '+fmt(dish.yieldGrams)+' 克':'')));
          result.append(row);
          dish.items.forEach((item,i)=>{
            const label=el('label',null,'recipe-item-review');
            label.append(el('span',item.name+' '+fmt(item.grams)+' 克'));
            const select=el('select');
            select.setAttribute('aria-label','核对第 '+(i+1)+' 项食材');
            select.dataset.recipeMatch=i;
            select.add(new Option('待手选参考',''));
            const foods=[...ctx.state.foods].sort((a,b)=>Number(b.name.includes(item.name))-Number(a.name.includes(item.name)));
            for(const food of foods)select.add(new Option(food.name+' · '+fmt(food.kcal)+' 千卡／百克',String(food.id)));
            select.value=item.foodId??'';
            select.onchange=()=>{item.foodId=select.value?Number(select.value):null;check()};
            label.append(select);
            result.append(label);
          });
        }else{
          row.append(el('span',(dish.portionGrams?fmt(dish.portionGrams)+' 克':'待填分量')+' · '+
            (dish.referenceName||labels[dish.match])+(dish.amountSource==='estimate'?'（约）':'')));
          result.append(row);
        }
      }
      accept.hidden=false;
      check();
    }
    function check(){
      const missing=draft.dishes.some(d=>d.items.some(i=>!i.foodId));
      accept.disabled=missing;
      const batch=draft.dishes.some(d=>d.match==='batch');
      note.textContent=missing?'请先选择未匹配食材的参考值。':batch?
        '核对生熟状态和用量。'+(draft.dishes[0].yieldGrams?'按成品重量分餐。':'未填成品总重，将按全部食材计算。'):
        '先加入草稿，核对后再保存。';
    }
    root.querySelectorAll('[data-recipe-example]').forEach(button=>button.onclick=()=>{
      reset(); input.value=examples[Number(button.dataset.recipeExample)]; input.focus();
    });
    input.oninput=reset;
    parse.onclick=async()=>{
      reset();
      const current=version;
      parse.disabled=true;
      try{
        const response=await ctx.api('recipes/parse',{method:'POST',body:JSON.stringify({text:input.value})});
        if(!root.isConnected||current!==version)return;
        draft=response;
        display();
      }catch(error){if(current===version)note.textContent=error.message}
      finally{if(current===version)parse.disabled=false}
    };
    accept.onclick=()=>{
      if(!draft||accept.disabled)return;
      try{
        add(draft);
        reset(); input.value=''; root.open=false;
      }catch(error){note.textContent=error.message}
    };
    return ()=>Boolean(input.value.trim());
  }

  // Request IDs and undo payloads live only in this dialog/session, never in web storage.
  let dismiss = null;
  function dismissReceipt(){ dismiss?.(); }

  function mealRequest(ctx){
    const requestId=crypto.randomUUID(),journalVersion=ctx.state.journalVersion;
    let uncertain=false, first=null;
    const send=async (path,method,body)=>{
      if(ctx.isCurrent?.()===false)throw Error('档案已切换，请重新打开。');
      // A changed or mixed draft is still a valid meal, but no longer proof of the quoted price.
      const basis=send.canteen;
      if(path==='meals'&&method==='POST'&&basis&&body.dishes?.length===basis.portions.length&&
        body.dishes.every((d,i)=>d.amountSource==='estimate'&&d.name===basis.portions[i].name&&
          d.portionGrams===basis.portions[i].portionGrams)){
        body={...body,shortcutHints:basis.hint};
      }
      const post=(url,data,verb='POST')=>ctx.api(url,{method:verb,body:JSON.stringify(data)});
      const check=async()=>{
        const r=await post('meals/receipt',{requestId,journalVersion});
        if(typeof r.ok!=='boolean')throw Error('暂时无法核对保存结果，请稍后重试。');
        return r;
      };
      if(uncertain){
        const last=await check();
        if(last.ok)return last;
        if(first!==JSON.stringify([path,method,body]))throw Error('未查到上次结果，当前内容已有变化。请关闭并核对当天记录。');
      }
      const payload={...body,requestId,journalVersion};
      first=JSON.stringify([path,method,body]);
      try{
        const result=await post(path,payload,method);
        if(result.ok!==true)throw Error('保存结果待核对。');
        return result;
      }catch(error){
        if(error.status>=400&&error.status<500&&!uncertain)throw error;
        uncertain=true;
        const last=await check().catch(()=>null);
        if(last?.ok)return last;
        throw Error(last?'尚未查到结果，请保持内容不变再试。':'保存结果待核对，请恢复连接后重试。');
      }
    };
    send.recover=async()=>{
      if(!uncertain)return null;
      const found=await ctx.api('meals/receipt',{method:'POST',body:JSON.stringify({requestId,journalVersion})});
      if(typeof found.ok!=='boolean')throw Error('保存结果待核对，请恢复连接后重试。');
      return found.ok ? found : null;
    };
    return send;
  }

  function receipt(ctx,saved,date,message){
    if(ctx.isCurrent?.()===false)return;
    dismissReceipt();
    window.ByTimeNextTraining?.dismissReceipt?.();
    const card=el('aside',null,'meal-receipt'), note=el('span');
    card.setAttribute('aria-label','餐食操作');
    note.setAttribute('role','status');card.append(note);
    let busy=false,timer;
    const close=()=>{clearTimeout(timer);card.remove();if(dismiss===close)dismiss=null;};
    dismiss=close;
    const control=(title,key,onClick)=>{
      const btn=el('button',title);btn.type='button';btn.dataset.receipt=key;btn.onclick=onClick;
      card.append(btn);return btn;
    };
    control('查看当天','view',()=>{
      if(ctx.isCurrent?.()===false)return close();
      window.ByTimeNutrition.selectDate(ctx,date);
      ctx.navigate('nutrition');
      requestAnimationFrame(()=>document.querySelector('.nut-details')?.scrollIntoView({block:'start'}));
    });
    const undo=saved.undo;
    if(undo){
      const send=mealRequest(ctx);
      const revert=control('撤销','undo',async()=>{
        if(busy||ctx.isCurrent?.()===false)return;
        busy=true;revert.disabled=true;
        try{
          const result=await send('meals/undo','POST',{confirm:true,undo});
          if(ctx.isCurrent?.()===false)return;
          const next=await ctx.refresh().catch(()=>null);
          if(!card.isConnected)return;
          revert.remove();
          date=undo.date||undo.meal.date;
          if(!next)note.textContent='已收到回执，请刷新核对。';
          else if(result.changed)note.textContent='已处理，记录又有更新，请核对。';
          else if(undo.planMeal){
            const plan=next.plannedMeals.find(m=>m.date===date&&m.key===undo.key);
            note.textContent=plan&&plan.token===result.planToken&&!next.meals.some(m=>m.id===undo.planMeal)?
              '已恢复'+plan.name+'计划。':'已撤销，请核对当天。';
          }else note.textContent='已撤销';
          clearTimeout(timer);timer=setTimeout(close,6000);
        }catch(error){note.textContent=error.message;revert.disabled=false;}
        finally{busy=false;}
      });
    }
    control('×','close',close).setAttribute('aria-label','关闭操作提示');
    document.body.append(card);
    note.textContent=saved.changed?'上次已处理，记录又有变化。':saved.replayed&&!undo?'已核对上次保存结果。':message;
    timer=setTimeout(close,undo?300000:8500);
  }

  function previewLine(node,prefix,day,key){
    const {after,released,reopened,planNames=[]}=day, energy=key==='kcal',unit=energy?' 千卡':' 克';
    const left=after.remaining[key],free=after.available?.[key],automatic=day.targetMode==='自动';
    const estimate=automatic||after.estimated;
    const gap=!after.mealCount?'未记餐':!after.completeByNutrient[key]?'待补':left==null?(automatic?'暂无估算':'无目标'):
      (left<0?(estimate?'预计超出 ':'超出 '):(estimate?'预计剩余 ':'余 '))+fmt(Math.abs(left))+unit;
    const parts=[prefix,gap];
    if(energy&&released)parts.push('释放'+released.name+'预留 '+fmt(released.totals.kcal)+unit);
    if(energy&&reopened)parts.push(reopened+'恢复待吃');
    if(planNames.length&&(energy||after.reserved[key]!==0)){
      const label=planNames.length===1?planNames[0]:'计划';
      parts.push(label+'预留 '+fmt(after.reserved[key])+unit);
      if(free!=null&&free!==left)parts.push((free<0?'计入计划后超出 ':'可安排 ')+fmt(Math.abs(free))+unit);
    }
    parts.forEach((part,index)=>{
      if(index)node.append(' · ');
      node.append(el('span',part,'meal-budget-amount'));
    });
  }

  function dayBalance(result,container){
    container.replaceChildren();
    const day=result.dayPreview;
    if(!day)return;
    const amount=v=>v==null?'—':fmt(v,2);
    const change=(before,after)=>before===after?amount(after):amount(before)+' → '+amount(after);
    const entries=day.previous?[day.previous,day]:[day];
    const row=el('summary');
    for(const entry of entries){
      const {before,after}=entry;
      if(row.childNodes.length)row.append(el('br'));
      if(day.previous)row.append(entry.date+' · ');
      previewLine(row,(after.mealCount&&!after.completeByNutrient.kcal?'已知小计 ':'全天 ')+
        change(before.known.kcal,after.known.kcal)+' 千卡',entry,'kcal');
    }
    container.append(row);
    for(const entry of entries){
      const {before,after}=entry;
      if(day.previous)container.append(el('b',entry.date));
      for(const [key,title] of [['protein','蛋白质'],['carbs','碳水'],['fat','脂肪']]){
        const macro=el('div');
        previewLine(macro,title+' '+change(before.known[key],after.known[key])+' 克',entry,key);
        container.append(macro);
      }
    }
  }

  function nutritionPreview(form, ctx, current, reflect){
    const summary=form.querySelector('[data-summary]'), macros=form.querySelector('[data-meal-macros]');
    const balance=form.querySelector('[data-label-preview]')||el('details',null,'meal-day-preview');
    macros?.after(balance);
    const plan=el('div',null,'meal-plan-match');
    if(macros)balance.before(plan);
    let timer,controller,version=0,shown,chosen=null,checking=false;
    function cancel(){
      clearTimeout(timer); version++;
      controller?.abort();
    }
    form.closest('dialog').addEventListener('close',cancel,{once:true});
    function offer(day){
      const match=day?.matchingPlan, refocus=plan.contains(document.activeElement);
      plan.replaceChildren();
      if(!match)return;
      const when=match.start?' · '+match.start:'';
      if(!match.token){
        plan.append(el('span',match.name+'计划仍预留 '+fmt(match.kcal)+' 千卡'));
        return;
      }
      const label=el('label'),box=el('input');
      box.type='checkbox';box.dataset.manualPlan='';
      box.checked=!!chosen;
      box.onchange=()=>calculate(box.checked?match.token:null);
      const names=match.foods.join('、'),info=el('span',names);
      info.title=names;
      label.append(box,el('b','同时完成'+match.name+'计划'),el('span',fmt(match.kcal)+' 千卡'+when),info);
      plan.append(label);
      if(refocus)box.focus({preventScroll:true});
    }
    function show(result,token=null){
      const day=result.dayPreview;
      if(token&&(token!==day?.matchingPlan?.token||day.released?.key!==day.matchingPlan.key)){
        throw Error('用餐计划有变化，请重新核对。');
      }
      dayBalance(result,balance);
      shown=day;
      chosen=token;
      checking=false;
      if(!summary)return;
      offer(day);
      macros.replaceChildren();
      summary.textContent=result.totals?
        (result.complete?'全餐约 ':'已匹配食材约 ')+fmt(result.totals.kcal,2)+' 千卡':'热量待估算';
      if(result.totals){
        for(const [key,label] of [['protein','蛋白质'],['carbs','碳水'],['fat','脂肪']]){
          const node=el('span',label+' ');
          node.append(el('b',fmt(result.totals[key],2)+' 克'));
          macros.append(node);
        }
      }
      reflect(result);
    }
    function calculate(token,fromChoice=true){
      cancel();
      const revision=version, data=current();
      chosen=null;
      checking=fromChoice;
      if(token)data.completeMealPlan=token;
      if(!fromChoice)plan.replaceChildren();
      balance.replaceChildren();
      macros?.replaceChildren();
      if(summary){
        summary.textContent='热量待估算';
        if(!data.dishes.some(d=>d.items?.length||d.ingredients?.length||d.referenceDishId||d.yieldGrams!=null))return;
        summary.textContent='正在计算…';
      }else if(data.labelValues?.kcal==null||!data.dishes[0].name.trim())return;
      timer=setTimeout(async()=>{
        if(revision!==version||!form.isConnected)return;
        controller=new AbortController();
        try{
          const result=await ctx.api('meals/preview',{method:'POST',body:JSON.stringify(data),signal:controller.signal});
          if(revision===version&&form.isConnected)show(result,token);
        }catch(error){
          if(revision===version&&form.isConnected){
            if(fromChoice&&error.status===409){
              refresh();
              plan.append(el('span','计划有变化，已取消勾选。'));
            }else if(summary)summary.textContent=error.message;
            else balance.append(el('summary',error.message));
          }
        }
      },fromChoice?0:100);
    }
    const refresh=()=>calculate(null,false);
    refresh.selection=()=>{
      if(checking)throw Error('请先核对计划和余量。');
      return chosen?{completeMealPlan:chosen}:{};
    };
    refresh.verify=result=>{
      const next=result.dayPreview;
      const skipped=!shown||shown.date!==next.date;
      if(skipped&&!next.previous)return;
      if(skipped||shown.revision!==next.revision||shown.budgetRevision!==next.budgetRevision||
        chosen&&(chosen!==next.matchingPlan?.token||shown.released?.key!==next.released?.key)){
        cancel();
        if(chosen)refresh();
        else show(result);
        throw Error(skipped?'请核对两天的变化后再保存。':'记录或目标已变化，请核对最新余量后再保存。');
      }
    };
    return refresh;
  }

  function canteenEntry(root,ctx,add,send=null){
    const price=ctx.state.profile.canteenPrice||{};
    const numberField=(label,key,value,max=10000)=>{
      const container=el('label',null,'fx-field');
      const input=el('input');
      input.type='number';input.min='.01';input.max=max;input.step='.01';input.inputMode='decimal';
      input.dataset.weigh=key;input.value=value??'';
      container.append(el('span',label),input);
      return container;
    };
    const button=(text,cls='fx-secondary')=>{
      const action=el('button',text,'fx-btn '+cls);action.type='button';return action;
    };
    const grid=el('div',null,'fx-fieldgrid');
    grid.append(numberField('计价金额（元）','cost',price.yuanPerUnit),numberField('计价重量（克）','unit',price.unitGrams??100));
    const amounts=el('div',null,'canteen-rows'),rice=el('div',null,'fx-fieldgrid');
    rice.append(numberField('另付米饭（碗）','rice',null,20),numberField('每碗（克）','bowl',price.riceGramsPerBowl,2000));
    const feedback=el('p','','fx-note'),controls=el('div',null,'recipe-controls');
    feedback.setAttribute('role','status');
    const more=button('加一道'),clear=button('清空'),accept=button('加入草稿','fx-primary');
    accept.dataset.weighAdd='';accept.disabled=true;
    controls.append(more,clear,accept);
    root.append(grid,el('p','只填称重菜金额，扣除餐盒费和另付的米饭。','fx-note'),amounts,rice);
    if(send){
      const protein=numberField('口述蛋白质（克，选填）','protein',null,2000);
      protein.querySelector('input').min='0';
      protein.append(el('small','仅在本机对照，营养仍按食材计算。','fx-note'));
      root.append(protein);
    }
    root.append(feedback,controls);
    let version=0,timer,draft,hint;
    const read=(key,from=root)=>from.querySelector('[data-weigh="'+key+'"]').value;
    const entries=()=>[...amounts.children].map(r=>({name:read('name',r).trim(),yuan:Number(read('yuan',r))}));
    function insert(){
      const row=el('div',null,'canteen-row'),field=el('label',null,'fx-field'),input=el('input');
      input.dataset.weigh='name';input.maxLength=60;input.placeholder='例如 豆腐';
      field.append(el('span','菜名'),input);
      row.append(field,numberField('实付（元）','yuan'));
      if(amounts.children.length){
        const remove=button('移除');remove.onclick=()=>{row.remove();more.disabled=false;change()};
        row.append(remove);
      }
      amounts.append(row);more.disabled=amounts.children.length>=12;
      return input;
    }
    function reset(){
      amounts.replaceChildren();insert();root.querySelector('[data-weigh="rice"]').value='';
      if(send)root.querySelector('[data-weigh="protein"]').value='';
      change();
    }
    function change(){
      const current=++version;
      clearTimeout(timer);draft=null;accept.disabled=true;
      const rows=entries(),bowls=read('rice');
      feedback.textContent='';
      if(!rows.some(r=>r.name||r.yuan)&&!bowls&&!(send&&read('protein')))return;
      if(!read('cost')||!read('unit')||rows.some(r=>!r.name||!r.yuan)){
        feedback.textContent='请补全计价、菜名和实付金额。';return;
      }
      const pricing={yuanPerUnit:Number(read('cost')),unitGrams:Number(read('unit'))};
      if(read('bowl'))pricing.riceGramsPerBowl=Number(read('bowl'));
      const body={pricing,dishes:rows.map(r=>({yuan:r.yuan,parts:[{name:r.name}]}))};
      if(bowls)body.riceBowls=Number(bowls);
      if(send&&read('protein')!=='')body.reportedProtein=Number(read('protein'));
      feedback.textContent='正在换算…';
      timer=setTimeout(async()=>{
        try{
          const result=await ctx.api('meals/weigh',{method:'POST',body:JSON.stringify(body)});
          if(!root.isConnected||version!==current)return;
          if(!result.items||result.items.some(i=>i.grams<.1))throw Error('每项至少需 0.1 克，请核对计价。');
          draft=result.items.map(i=>({name:i.name,portionGrams:i.grams,items:[],amountSource:'estimate'}));
          hint={pricing,amounts:rows.map(r=>r.yuan)};
          if(bowls)hint.riceBowls=body.riceBowls;
          if(result.reportedProtein!=null)hint.reportedProtein=result.reportedProtein;
          feedback.textContent=draft.map(d=>d.name+' '+fmt(d.portionGrams)+' 克').join(' · ');
          if(hint.reportedProtein!=null)feedback.textContent+=' · 口述蛋白质 '+fmt(hint.reportedProtein)+' 克';
          accept.disabled=false;
        }catch(e){if(version===current)feedback.textContent=e.message}
      },135);
    }
    insert();
    root.addEventListener('input',change);
    window.ByTimeShortcuts?.canteen(root,ctx,change);
    more.onclick=()=>{insert().focus();change()};
    clear.onclick=reset;
    accept.onclick=()=>{
      if(!draft)return;
      try{
        const portions=draft.map(({name,portionGrams})=>({name,portionGrams}));
        add(draft);
        if(send)send.canteen={hint,portions};
        reset();root.open=false;
      }catch(e){feedback.textContent=e.message}
    };
    return ()=>{
      const pending=entries().some(r=>r.name||r.yuan)||!!read('rice')||!!(send&&read('protein'));
      if(pending)root.open=true;
      return pending;
    };
  }

  window.ByTimeMealEditor=Object.freeze({textEntry,nutritionPreview,previewLine,canteenEntry,mealRequest,receipt,dismissReceipt});
})();
