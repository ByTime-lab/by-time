(() => {
  "use strict";

  const esc = value => String(value ?? "").replace(/[&<>"']/g, character =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[character]);
  const format = value => Number(value).toLocaleString("zh-CN", {maximumFractionDigits: 1});
  const nutrientLabels = {kcal:"能量", protein:"蛋白质", carbs:"碳水", fat:"脂肪"};
  const macros = ["protein", "carbs", "fat"];
  const slots = {breakfast:'早餐',lunch:'午餐',dinner:'晚餐',snack:'加餐',other:'其他'};
  const slotKey = name => Object.keys(slots).find(key => slots[key]===name);
  const sourceLabels = {
    weighed:"称重分量", label:"包装分量", photo:"照片估算", recipe:"整菜配方估算",
    estimate:"份量或比例估算", reference:"分量来源未标明"
  };
  const statuses = {
    completed:"这天已经记完。若还要补记，保存餐食后会重新计算。",
    intake_missing:"先补全缺失的餐食或营养值，再按余量推荐。",
    target_missing:"这天没有完整的目标记录，暂时无法计算下一餐。可在档案中设置当前目标。",
    target_reached:"按已记入的数据，今天的能量或三大营养素已达到参考目标。仍可补记餐食。",
    reserved:"今日余量已预留给其他餐。可切换餐次查看或替换计划。",
    no_match:"在目前的条件内没有合适的候选菜。可以调整时间、厨具或预算，也可以继续手动记录。"
  };

  const measure = (key, value) => value == null ? "暂无依据" :
    key === "kcal" ? value.toLocaleString("zh-CN",{maximumFractionDigits:2})+" 千卡" : format(value)+" 克";
  const share = value => format(value) + "%";
  const split = value => value.split(/[，,、；;\n]/).map(label => label.trim()).filter(Boolean);
  const value = (form, name) => form.elements[name].value === "" ? null : Number(form.elements[name].value);

  function intakeMarkup(data) {
    const {intake, budget, mealName} = data;
    const slotButtons=Object.entries(slots).map(([key,name])=>{
      const planned=budget.plans.some(p=>p.key===key)||budget.released?.key===key;
      if(key==='other'&&!planned&&mealName!==name)return '';
      return '<button type="button" data-nm-slot="'+key+'" aria-pressed="'+(name===mealName)+'" '+
        'aria-label="'+name+(planned?'，已有计划':'')+'">'+name+(planned?'<i class="nut-hatch"></i>':'')+'</button>';
    }).join('');
    const sourceRows = Object.entries(intake.amountSources).map(([source, totals]) =>
      '<li><b>'+sourceLabels[source]+'</b><span>'+Object.keys(nutrientLabels)
        .map(key => nutrientLabels[key]+" "+(totals[key]==null?'待补':totals[key].toLocaleString("zh-CN",{maximumFractionDigits:2})+
          (key==="kcal"?' 千卡':' 克'))).join(" · ")+'</span></li>').join("");
    const profileShares = data.targetShares;
    const proportions = profileShares ? '<p class="nm-target-shares">档案目标供能占比 <span>'+macros.map(key =>
      nutrientLabels[key]+' '+share(profileShares[key])).join(' · ')+'</span></p>' : '';
    return `<div class="nm-slots" role="group" aria-label="选择餐次">${slotButtons}</div>
      ${window.ByTimeNutrition.budgetMarkup(budget,mealName,data.displayTimes)}
      ${data.targetMode==="自动"?'<p class="fx-note">自动估算 · '+esc(data.targetReason)+'</p>':''}
      ${intake.pending&&(!data.provisional||budget.plans.some(p=>p.name===mealName))?`<p class="nm-alert">${intake.pending} 项营养数据待补全，未计入缺失部分。</p>`:''}
      <details class="nm-breakdown"><summary>目标与摄入来源</summary>${proportions}<ul>${sourceRows||'<li>暂无已知摄入</li>'}</ul>
      <p class="fx-note">称重和包装标示的是份量，营养按参考值估算。</p></details>`;
  }

  function prefsMarkup(data, expanded) {
    const prefs = data.preferences;
    const exclusions = data.allergenOptions.map(label=>`<label><input type="checkbox" name="allergens" value="${esc(label)}" ${prefs.allergens.includes(label)?'checked':''}>${esc(label)}</label>`).join('');
    const tools = Object.entries(data.equipmentOptions).map(([key, label]) =>
      '<label><input type="checkbox" name="equipment" value="'+key+'"'+(prefs.equipment.includes(key)?" checked":"")+
      '><span>'+esc(label)+'</span></label>').join("");
    return '<details class="fx-details nm-preferences"'+(expanded ? " open" : "")+'><summary>饮食偏好与备餐条件</summary>'+
      '<form data-nm-prefs novalidate><fieldset class="nm-equipment"><legend>排除含有或可能含有的过敏原</legend>'+exclusions+'</fieldset>'+
      '<p class="fx-note">只排除已识别的过敏原，配料与交叉接触仍需核对。</p><label class="fx-field"><span>不喜欢的食物</span><input name="dislikes" value="'+
      esc(prefs.dislikes.join("、"))+'" placeholder="例如 番茄、香菜"></label>'+
      '<label class="fx-field"><span>现有食材</span><input name="pantry" value="'+esc(prefs.pantry.join("、"))+
      '" placeholder="例如 鸡蛋、土豆"></label>'+
      '<div class="nm-pref-pair"><label class="fx-field"><span>每餐预算（元）</span><input type="number" name="budget" min="0" max="10000" step=".01" value="'+
      esc(prefs.budget)+'" placeholder="不限"></label>'+
      '<label class="fx-field"><span>备餐时间（分钟）</span><input type="number" name="maxMinutes" min="5" max="240" step="1" value="'+
      esc(prefs.maxMinutes)+'" placeholder="不限"></label></div>'+
      '<fieldset class="nm-equipment"><legend>可用厨具</legend>'+tools+'</fieldset>'+
      '<p class="fx-note">多个名称用逗号分隔。预算按登记价格估算，已有食材用于调整推荐顺序。</p>'+
      '<div class="nm-pref-actions"><button type="reset" class="nm-exclude" hidden>放弃修改</button>'+
      '<button type="submit" class="fx-btn fx-secondary" data-nm-save>保存偏好</button></div></form></details>';
  }

  function macroMarkup(row) {
    const shares = row.macroShares;
    const chart = shares ? '<div class="nm-macro-bar" aria-hidden="true">'+macros.map(key =>
      '<span class="nm-'+key+'" style="flex-grow:'+Math.max(0, Math.min(100, shares[key]))+'"></span>').join('')+'</div>' : '';
    const amounts = '<dl class="nm-coverage" aria-label="建议份量的三大营养素及供能占比">'+macros.map(key =>
      '<div class="nm-'+key+'"><dt>'+nutrientLabels[key]+'</dt><dd><strong>'+measure(key,row.nutrients[key])+'</strong>'+
      (shares ? '<small>'+share(shares[key])+'</small>' : '')+'</dd></div>').join('')+'</dl>';
    const over = macros.filter(key => row.afterPortion?.[key]<0).map(key =>
      nutrientLabels[key]+'超出 '+Math.abs(row.afterPortion[key]).toLocaleString('zh-CN',{maximumFractionDigits:2})+' 克');
    return '<div class="nm-portion-macros">'+chart+amounts+'</div>'+
      (over.length ? '<p class="nm-balance"><b>含预留和本份</b> '+over.join(' · ')+'</p>' : '');
  }

  function microAmount(row) {
    const amount = row.amount > 0 && row.amount < .001 ? '少于 0.001' : row.amount.toLocaleString('zh-CN',{maximumFractionDigits:3});
    return esc(row.label)+' '+amount+' '+esc(row.unit);
  }

  function micronutrientsMarkup(info) {
    const foods = (info?.sources || []).map(food => ({...food,
      nutrients:food.nutrients.filter(row => Number.isFinite(row.amount))})).filter(food => food.nutrients.length);
    if (!foods.length) return '';
    const first = foods[0];
    const details = foods.map(food => '<div><b>'+esc(food.name)+'</b><ul>'+food.nutrients.map(row => '<li>'+
      (/^https?:\/\//i.test(row.sourceUrl || '') ? '<a href="'+esc(row.sourceUrl)+'" target="_blank" rel="noopener noreferrer">'+microAmount(row)+'</a>'
        : microAmount(row))+'</li>').join('')+'</ul></div>').join('');
    return '<details class="nm-micros"><summary>食材营养参考<span class="nm-micro-peek"><b>'+esc(first.name)+'</b> · '+
      '营养贡献</span></summary>'+
      '<p>按建议份量估算已匹配食材的营养贡献。</p><div class="nm-micro-sources">'+details+'</div></details>';
  }

  function suggestionMarkup(row, budget, index, count, replacing, completed) {
    const cooking = row.cookingMinutes ? "备餐约 "+format(row.cookingMinutes[0])+" 至 "+format(row.cookingMinutes[1])+" 分钟" : "";
    const price = row.price != null ? "约 "+row.price.toLocaleString('zh-CN',{maximumFractionDigits:2})+" 元" :
      budget != null ? "未登记价格，需核对预算" : "";
    const facts = [cooking, row.equipment, price,
      row.patternFocus?.length && '符合选菜特点 · '+row.patternFocus.join('、'),
      row.pantryMatches.length && '已有食材 · '+row.pantryMatches.join('、')].filter(Boolean);
    return `<article class="nm-option" data-nm-option="${row.id}" ${index?'hidden':''}><header><div><h4>${esc(row.name)}</h4>
      <p>${format(row.grams)} 克 · 约 ${measure('kcal',row.nutrients.kcal)}</p></div>
      ${count>1?`<button type="button" class="fx-btn fx-secondary" data-nm-swap>${window.btIcon('swap',16)}换一份</button>`:''}</header>`+
      macroMarkup(row)+
      (facts.length ? '<ul class="nm-option-meta">'+facts.map(fact=>'<li>'+esc(fact)+'</li>').join('')+'</ul>' : '')+
      window.ByTimeDietReference.allergenMarkup(row.allergen_info,undefined,{collapsible:true})+
      (replacing?`<button type="button" class="fx-btn fx-primary" data-nm-plan="${row.id}">确认替换${replacing.name}计划</button>`:
        `<div class="nm-main-actions"><button type="button" class="fx-btn fx-secondary" data-nm-adjust="${row.id}">调整份量</button>
        <button type="button" class="fx-btn fx-primary" data-nm-use="${row.id}">核对并记录</button></div>`)+
      micronutrientsMarkup(row.micronutrients)+
      '<div class="nm-option-tools"><details class="nm-ingredients"><summary>参考食材与价格</summary><p>'+esc(row.ingredients.join("、"))+'</p>'+
      (Number.isFinite(row.fiber)&&row.fiber>0 ? '<p>建议份量膳食纤维 · '+format(row.fiber)+' 克</p>' : '')+
      '<p>配方来源 · '+esc(row.source)+'</p>'+
      '<form class="nm-price" data-nm-price="'+row.id+'" novalidate><label class="fx-field"><span>每百克价格（元）</span>'+
      '<input type="number" name="price" min="0" max="1000" step=".01" value="'+esc(row.pricePer100g)+'"></label>'+
      '<button type="submit" class="fx-btn fx-secondary">保存价格</button></form></details>'+
      (replacing||completed?'':'<button type="button" class="nm-exclude" data-nm-plan="'+row.id+'">放入用餐计划</button>')+
      '<button class="nm-exclude" type="button" data-nm-dislike="'+row.id+'" aria-label="不喜欢'+esc(row.name)+'">不喜欢</button></div></article>';
  }

  function patternPicker(patterns) {
    return '<section class="nm-pattern" aria-label="下一餐选菜模式"><div class="nm-pattern-controls">'+
      '<label class="fx-field"><span>饮食模式</span><select data-nm-pattern aria-describedby="nm-pattern-status"'+
      (patterns.length ? "" : " disabled")+'><option value="">按当前目标和偏好选菜</option>'+
      patterns.map(pattern => '<option value="'+esc(pattern.id)+'">'+esc(pattern.title)+
        (pattern.recommendation_mode === 'education' ? '（仅供学习）' : '')+'</option>').join("")+
      '</select></label><button type="button" class="fx-btn fx-secondary" data-nm-reference>饮食模式资料库</button></div>'+
      '<p class="fx-note" id="nm-pattern-status" role="status"></p></section>';
  }

  function patternStatus(pattern, patterns) {
    if (pattern?.recommendation_mode === 'education') {
      return '「'+pattern.title+'」仅供学习。下方菜品仍按当天剩余参考量和现有偏好推荐。';
    }
    if (pattern?.recommendation_mode === 'meal_filter') {
      const limit = pattern.id === 'dash' ? '目前依据配方食材和做法，无法判断钠摄入是否达标。' : '';
      return '本次按「'+pattern.title+'」的食材特点选菜。每日目标与饮食偏好继续生效。'+limit;
    }
    return patterns.length ? '饮食模式只用于本次查看。' : '暂时无法读取饮食模式，可继续按当前目标选菜。';
  }

  function suggestionsMarkup(data) {
    const {plans,released}=data.budget, held=plans.find(p=>p.name===data.mealName);
    const clock=held&&(data.displayTimes?.[held.key]||held.start);
    const exclusions=window.ByTimeNutrition.planAlert(data);
    if(held&&data.status!=='completed')return exclusions+`<div class="nm-held">
      <span>${clock?esc(clock)+' ':''}${held.name}已安排</span>
      <button type="button" class="fx-btn fx-secondary" data-nm-replace="${held.key}">换一餐</button>
      <button type="button" class="fx-btn fx-primary" data-n-plan-source="${held.key}">核对实吃</button></div>`;
    const replacing=released?`<div class="nm-held" role="status">
      <span>替换预览 · 原${released.name} ${measure('kcal',released.totals.kcal)} 暂不预留</span>
      <button type="button" class="fx-btn fx-secondary" data-nm-cancel>保留原计划</button></div>`:'';
    const filter = data.selected_pattern?.recommendation_mode === 'meal_filter';
    const warning=data.provisional?'<p class="nm-alert">'+data.intake.pending+' 项营养数据待补全，仅按已知小计选菜。</p>':'';
    const focus=data.incompleteIds?.length
      ?'<button class="fx-btn fx-secondary" type="button" data-nm-complete>'+(data.incompleteIds.length===1?'补全这餐':'核对当天餐食')+'</button>':'';
    const completed=data.slotCompleted&&data.suggestions.length?'<p class="fx-note">'+esc(data.mealName)+'计划已完成。可补记实吃，另排请选择其他餐次。</p>':'';
    return exclusions+replacing+completed+warning+focus+(data.suggestions.length
      ? data.suggestions.map((row,i)=>suggestionMarkup(row,data.preferences.budget,i,data.suggestions.length,released,data.slotCompleted)).join('')
      : '<p class="fx-note" data-nm-empty>'+esc(filter && data.status === 'no_match'
        ? '在当前饮食模式和备餐条件下暂无匹配菜品。可调整条件或手动记录。'
        : statuses[data.status] || '目前没有可推荐的菜品。')+'</p>');
  }

  function open(ctx, initialPattern = '') {
    const attempts = new Map();
    const selected = ctx.state.today;
    const journalVersion = ctx.state.journalVersion;
    const layer = window.ByTimeFeatures.layer("下一餐","今日饮食",
      '<p class="fx-note" role="status">正在读取今天的饮食与目标…</p>');
    layer.dialog.classList.add("nm-dialog");
    const catalog = ctx.api('diet-patterns').then(data => data.patterns).catch(() => []);
    let working = false, filtering = false, version = 0;
    let patternId = initialPattern || ctx.state.profile?.dietPattern || '', activeData;
    let mealSlot=ctx.mealSlot, replace=ctx.replaceMeal;

    function getRecommendations(id, slot=mealSlot, release=replace) {
      const query = new URLSearchParams({date:selected});
      if (slot) query.set('slot',slot);
      if (release) query.set('replace',release);
      if (id || ctx.state.profile?.dietPattern) query.set('diet_pattern',id||'none');
      return ctx.api('next-meal?'+query.toString());
    }

    function displaySuggestions(data, patterns) {
      activeData = data;
      mealSlot=data.mealName;
      replace=data.budget.released?.key;
      const targets=layer.body.querySelector('.nm-targets');
      const expanded=targets.querySelector('.nut-budget details')?.open;
      targets.innerHTML=intakeMarkup(data);
      if(expanded)targets.querySelector('.nut-budget details').open=true;
      layer.body.querySelector('#nm-pattern-status').textContent = patternStatus(data.selected_pattern,patterns);
      layer.body.querySelector('[data-nm-suggestions]').innerHTML = suggestionsMarkup(data);
    }

    // A suggestion and its preference form must come from the same read.
    // Keep a conflicting draft visible, but never attach a new version to it.
    function askToReload(message){
      if(!layer.dialog.isConnected)return;
      const area=layer.body.querySelector('[data-nm-suggestions]');
      if(!area){layer.error(message);return}
      const note=document.createElement('p');
      note.className='nm-alert';
      note.dataset.nmConflict='';
      note.setAttribute('role','alert');
      note.textContent=message;
      const reload=document.createElement('button');
      reload.type='button';
      reload.className='fx-btn fx-secondary';
      reload.dataset.nmReload='';
      reload.textContent='读取最新偏好和余量';
      reload.onclick=async()=>{
        if(working)return;
        working=true;
        reload.disabled=true;
        replace=null;
        layer.error('');
        try{await render('已读取最新设置，请核对排除项。',true)}
        finally{working=false;reload.disabled=false}
      };
      area.replaceChildren(note,reload);
      area.hidden=false;
      layer.error('');
      reload.focus();
      area.scrollIntoView({block:'center'});
    }

    async function render(message = "", expanded = false) {
      try {
        const [data,patterns] = await Promise.all([getRecommendations(patternId),catalog]);
        if (!layer.dialog.isConnected) return;
        layer.body.innerHTML = (message ? '<p class="nm-notice" role="status">'+esc(message)+'</p>' : '')+
          '<section class="nm-targets" aria-label="当日营养进度"></section>'+
          '<section class="nm-suggestions" data-nm-suggestions aria-live="polite"></section>'+
          '<footer class="nm-footer"><button type="button" class="fx-btn fx-secondary" data-nm-photo>拍照记录</button><button type="button" class="fx-btn fx-secondary" data-nm-manual>手动记录</button></footer>'+
          prefsMarkup(data,expanded)+'<details class="nm-pattern-details" '+(patternId?'open':'')+'><summary>饮食模式与依据</summary>'+patternPicker(patterns)+'</details>';
        const form = layer.body.querySelector("[data-nm-prefs]");
        const select = layer.body.querySelector('[data-nm-pattern]');
        select.value = patterns.some(pattern => pattern.id === patternId) ? patternId : '';
        displaySuggestions(data,patterns);
        const discard=form.querySelector('[type=reset]');
        const area=layer.body.querySelector('[data-nm-suggestions]');
        const hasEdits=()=>!discard.hidden;
        const reviewEdits=()=>{
          if(!hasEdits())return false;
          layer.error('偏好还未保存，请先保存或放弃修改。');
          form.closest('details').open=true;
          form.querySelector('[data-nm-save]').focus();
          return true;
        };
        form.oninput=()=>{
          discard.hidden=false;
          if(!area.querySelector('[data-nm-reload]'))area.hidden=true;
        };
        form.onreset=()=>{
          discard.hidden=true;
          layer.error('');
          area.hidden=false;
        };
        async function preview(requested,slot=mealSlot,release=replace,refocus=false) {
          if(working||reviewEdits()){select.value=patternId;return}
          const request = ++version;
          const saveButton = form.querySelector('[data-nm-save]');
          filtering = true;
          saveButton.disabled = true;
          layer.error('');
          layer.body.querySelector('#nm-pattern-status').textContent = '正在更新菜品…';
          layer.body.querySelector('[data-nm-suggestions]').replaceChildren();
          try {
            const results = await getRecommendations(requested,slot,release);
            if (request !== version || !layer.dialog.isConnected) return;
            if(data.preferenceVersion!==results.preferenceVersion){
              select.value=patternId;
              askToReload('饮食偏好已变化，原建议已停用。');
              return;
            }
            patternId = requested;
            displaySuggestions(results,patterns);
            if(refocus)layer.body.querySelector('[data-nm-slot][aria-pressed=true]')?.focus({preventScroll:true});
          } catch (error) {
            if (request !== version || !layer.dialog.isConnected) return;
            select.value = patternId;
            displaySuggestions(activeData,patterns);
            layer.error(error.message);
          } finally {
            if (request === version) {
              filtering = false;
              saveButton.disabled = false;
            }
          }
        }
        select.onchange = () => preview(select.value);
        form.onsubmit = event => {
          event.preventDefault();
          if(!form.reportValidity())return;
          save({
            dislikes: split(form.elements.dislikes.value), pantry: split(form.elements.pantry.value),
            budget: value(form,"budget"), maxMinutes: value(form,"maxMinutes"),
            allergens: new FormData(form).getAll("allergens"),
            equipment: new FormData(form).getAll("equipment"),
          },"偏好已保存。",true);
        };
        layer.body.onsubmit = event => {
          const priceForm = event.target.closest('[data-nm-price]');
          if (!priceForm) return;
          event.preventDefault();
          if(reviewEdits()||!priceForm.reportValidity())return;
          save({priceUpdate:{id:Number(priceForm.dataset.nmPrice),value:value(priceForm,'price')}},
            priceForm.elements.price.value === '' ? '已清除这道菜的价格。' : '价格已保存。');
        };
        layer.body.onclick = async event => {
          const button = event.target.closest("button");
          if (!button || working) return;
          if(button.hasAttribute('data-nm-reload')||form.contains(button))return;
          if(reviewEdits())return;
          if(button.dataset.nmSlot)return preview(patternId,slots[button.dataset.nmSlot],null,true);
          if(button.dataset.nmReplace)return preview(patternId,mealSlot,button.dataset.nmReplace,true);
          if(button.hasAttribute('data-nm-cancel'))return preview(patternId,mealSlot,null,true);
          if(button.dataset.nPlanSource){
            layer.finish();
            window.ByTimeNutrition.selectDate(ctx,selected,button.dataset.nPlanSource);
            ctx.navigate('nutrition');
            return;
          }
          if(button.hasAttribute('data-nm-complete')){
            const ids=activeData.incompleteIds;
            const item=ids.length===1&&ctx.state.meals.find(m=>m.id===ids[0]&&m.date===selected&&!m.totalsKnown);
            layer.finish();
            if(item)window.ByTimeFeatures.open("edit-meal",ctx,item.id);
            else{window.ByTimeNutrition.selectDate(ctx,selected);ctx.navigate("nutrition");await ctx.refresh().catch(()=>ctx.toast?.("请重新读取饮食记录。"));}
            return;
          }
          if(button.hasAttribute('data-nm-swap')){
            const cards=[...layer.body.querySelectorAll('[data-nm-option]')];
            const active=cards.findIndex(card=>!card.hidden), next=cards[(active+1)%cards.length];
            cards[active].hidden=true;next.hidden=false;
            next.querySelector('[data-nm-swap]').focus({preventScroll:true});return;
          }
          const dishId = button.dataset.nmUse || button.dataset.nmAdjust || button.dataset.nmDislike || button.dataset.nmPlan;
          const row = activeData.suggestions.find(option => String(option.id) === dishId);
          if (row && button.dataset.nmPlan) {
            const key=slotKey(mealSlot),action=replace?'replace':'add';
            const subject='「'+row.name+'」'+row.grams+' 克';
            if(!confirm((replace?'用'+subject+'替换今天的'+mealSlot+'计划？':'把'+subject+'放入今天的'+mealSlot+'计划？')+
              '确认吃过后才计入摄入。'))return;
            working=true;button.disabled=true;
            try{
              const guard=replace?{token:activeData.replacementToken}:{budgetVersion:activeData.budgetVersion};
              const intent=[selected,key,action,guard.token||guard.budgetVersion,row.id,row.grams].join('/');
              if(!attempts.has(intent))attempts.set(intent,crypto.randomUUID());
              const saved=await ctx.api("meal-plans",{method:"POST",body:JSON.stringify({date:selected,key,action,...guard,confirm:true,
                requestId:attempts.get(intent),journalVersion,items:[{foodId:row.id,grams:row.grams}]})});
              layer.finish();
              const next=await ctx.refresh().catch(()=>null);
              if(!ctx.isCurrent())return;
              if(!next||!saved.planToken&&!saved.changed){
                ctx.toast?.('已收到回执，请刷新后核对计划。');
                return;
              }
              const plan=next.plannedMeals.find(p=>p.date===selected&&p.key===key);
              const verified=!saved.changed&&next.journalVersion===journalVersion&&plan&&
                plan.token===saved.planToken&&plan.items.length===1&&plan.items[0].foodId===row.id&&plan.items[0].grams===row.grams;
              ctx.toast?.(!verified?'这份计划已变动，请到饮食页核对。':replace?'已替换'+mealSlot+'计划。':'已放入用餐计划，可在饮食页核对。');
            }catch(e){
              if(e.status===409||e.status===400)askToReload(e.message);
              else layer.error(e.message||'计划未保存，请重试。');
            }
            finally{working=false;button.disabled=false}
          } else if (row && button.matches("[data-nm-use],[data-nm-adjust]")) {
            working=true;
            button.disabled=true;
            try{
              const checked=await getRecommendations(patternId);
              if(!layer.dialog.isConnected||reviewEdits())return;
              if(checked.budgetVersion!==activeData.budgetVersion ||
                 !checked.suggestions.some(item=>item.id===row.id&&item.grams===row.grams)){
                askToReload('偏好、目标或记录已变化，请重新选菜。');
                return;
              }
            }catch(e){layer.error(e.message);return}
            finally{working=false;button.disabled=false}
            const current = {...ctx,entryDate:selected,mealSlot};
            window.ByTimeFeatures.open("suggested-meal",current,{...row,mealName:activeData.mealName});
            if(button.dataset.nmAdjust)requestAnimationFrame(()=>document.querySelector('dialog[open] [data-dish-portion]')?.select());
          } else if (button.hasAttribute('data-nm-photo')) {
            window.ByTimeFeatures.open('photo',{...ctx,entryDate:selected,mealSlot});
          } else if (row && button.hasAttribute("data-nm-dislike")) {
            save({addDislike:row.name}, "已排除「"+row.name+"」。");
          } else if (button.hasAttribute("data-nm-manual")) {
            window.ByTimeFeatures.open("meal",{...ctx,entryDate:selected,mealSlot});
          } else if (button.hasAttribute('data-nm-reference')) {
            window.ByTimeDietReference.open(ctx,{label:'返回下一餐',action:() => open({...ctx,mealSlot,replaceMeal:replace},patternId)});
          }
        };
      } catch (error) {
        if (layer.dialog.isConnected) askToReload(error.message);
      }
    }

    async function save(settings, message, expanded) {
      if (working || filtering) return;
      working = true;
      layer.error("");
      const buttons = [...layer.body.querySelectorAll('button:enabled, input:enabled, [data-nm-pattern]:enabled')];
      buttons.forEach(button => button.disabled = true);
      try {
        await ctx.api("next-meal/preferences",{method:"PUT",body:JSON.stringify({...settings,
          preferenceVersion:activeData.preferenceVersion})});
        if(settings.allergens)await ctx.refresh().catch(()=>ctx.toast?.('偏好已保存，请刷新查看原计划。'));
        if (layer.dialog.isConnected) await render(message,expanded);
      } catch (error) {
        if (error.status===409)askToReload(error.message);
        else if (layer.dialog.isConnected) layer.error(error.message);
      } finally {
        buttons.forEach(button => button.disabled = false);
        working = false;
      }
    }

    render();
  }

  window.ByTimeNextMeal = Object.freeze({open});
})();
