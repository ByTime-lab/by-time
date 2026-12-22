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

  function nutritionPreview(form, ctx, current, reflect){
    const summary=form.querySelector('[data-summary]'), macros=form.querySelector('[data-meal-macros]');
    let timer,controller,version=0;
    function cancel(){
      clearTimeout(timer); version++;
      controller?.abort();
    }
    form.closest('dialog').addEventListener('close',cancel,{once:true});
    function show(result){
      macros.replaceChildren();
      summary.textContent=result.totals?
        (result.complete?'全餐约 ':'已匹配食材约 ')+fmt(result.totals.kcal)+' 千卡':'热量待估算';
      if(result.totals){
        for(const [key,label] of [['protein','蛋白质'],['carbs','碳水'],['fat','脂肪']]){
          const node=el('span',label+' ');
          node.append(el('b',fmt(result.totals[key],1)+' 克'));
          macros.append(node);
        }
      }
      reflect(result);
    }
    return ()=>{
      cancel();
      const revision=version, data=current();
      macros.replaceChildren();
      summary.textContent='热量待估算';
      if(!data.dishes.some(d=>d.items?.length||d.ingredients?.length||d.referenceDishId||d.yieldGrams!=null))return;
      summary.textContent='正在计算…';
      timer=setTimeout(async()=>{
        if(revision!==version||!form.isConnected)return;
        controller=new AbortController();
        try{
          const result=await ctx.api('meals/preview',{method:'POST',body:JSON.stringify(data),signal:controller.signal});
          if(revision===version&&form.isConnected)show(result);
        }catch(error){
          if(revision===version&&form.isConnected)summary.textContent=error.message;
        }
      },100);
    };
  }

  function canteenEntry(root,ctx,add){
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
    root.append(grid,el('p','只填称重菜金额，扣除餐盒费和另付的米饭。','fx-note'),amounts,rice,feedback,controls);
    let version=0,timer,draft;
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
      change();
    }
    function change(){
      const current=++version;
      clearTimeout(timer);draft=null;accept.disabled=true;
      const rows=entries(),bowls=read('rice');
      feedback.textContent='';
      if(!rows.some(r=>r.name||r.yuan)&&!bowls)return;
      if(!read('cost')||!read('unit')||rows.some(r=>!r.name||!r.yuan)){
        feedback.textContent='请补全计价、菜名和实付金额。';return;
      }
      const pricing={yuanPerUnit:Number(read('cost')),unitGrams:Number(read('unit'))};
      if(read('bowl'))pricing.riceGramsPerBowl=Number(read('bowl'));
      const body={pricing,dishes:rows.map(r=>({yuan:r.yuan,parts:[{name:r.name}]}))};
      if(bowls)body.riceBowls=Number(bowls);
      feedback.textContent='正在换算…';
      timer=setTimeout(async()=>{
        try{
          const result=await ctx.api('meals/weigh',{method:'POST',body:JSON.stringify(body)});
          if(!root.isConnected||version!==current)return;
          if(!result.items||result.items.some(i=>i.grams<.1))throw Error('每项至少需 0.1 克，请核对计价。');
          draft=result.items.map(i=>({name:i.name,portionGrams:i.grams,items:[],amountSource:'estimate'}));
          feedback.textContent=draft.map(d=>d.name+' '+fmt(d.portionGrams)+' 克').join(' · ');
          accept.disabled=false;
        }catch(e){if(version===current)feedback.textContent=e.message}
      },135);
    }
    insert();
    root.addEventListener('input',change);
    more.onclick=()=>{insert().focus();change()};
    clear.onclick=reset;
    accept.onclick=()=>{
      if(!draft)return;
      try{add(draft);reset();root.open=false}catch(e){feedback.textContent=e.message}
    };
    return ()=>{
      const pending=entries().some(r=>r.name||r.yuan)||!!read('rice');
      if(pending)root.open=true;
      return pending;
    };
  }

  window.ByTimeMealEditor=Object.freeze({textEntry,nutritionPreview,canteenEntry});
})();
