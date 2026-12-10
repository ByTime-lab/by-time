(() => {
  "use strict";

  const esc = value => String(value ?? "").replace(/[&<>"']/g, character =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[character]);
  const format = value => Number(value).toLocaleString("zh-CN", {maximumFractionDigits: 1});
  const nutrientLabels = {kcal:"能量", protein:"蛋白质", carbs:"碳水", fat:"脂肪"};
  const sourceLabels = {
    weighed:"称重分量", label:"包装分量", photo:"照片估算", recipe:"整菜配方估算",
    estimate:"份量或比例估算", reference:"分量来源未标明"
  };
  const statuses = {
    completed:"这天已经记完。若还要补记，保存餐食后会重新计算。",
    target_missing:"这天没有完整的目标记录，暂时无法计算下一餐。可在档案中设置当前目标。",
    target_reached:"按已记入的数据，今天的能量或三大营养素已达到参考目标。你仍可以记录接下来实际吃的餐食。",
    no_match:"在目前的条件内没有合适的候选菜。可以调整时间、厨具或预算，也可以继续手动记录。"
  };

  const measure = (key, value) => value == null ? "暂无依据" :
    format(value) + (key === "kcal" ? " 千卡" : " 克");
  const split = value => value.split(/[，,、；;\n]/).map(label => label.trim()).filter(Boolean);
  const value = (form, name) => form.elements[name].value === "" ? null : Number(form.elements[name].value);

  function intakeMarkup(data) {
    const {targets, intake, remaining} = data;
    const rows = Object.entries(nutrientLabels).map(([key, label]) =>
      '<div class="nm-macro"><span>'+label+'</span><b>'+measure(key, remaining[key])+'</b><small>'+
      (intake.recorded ? "已记 "+measure(key, intake.totals[key]) : "暂无摄入记录")+
      " · 目标 "+measure(key, targets[key])+'</small></div>').join("");
    const sourceRows = Object.entries(intake.amountSources).map(([source, totals]) =>
      '<li><b>'+sourceLabels[source]+'</b><span>'+Object.keys(nutrientLabels)
        .map(key => nutrientLabels[key]+" "+measure(key, totals[key])).join(" · ")+'</span></li>').join("");
    return '<section class="nm-targets" aria-label="已知摄入与目标差额"><h3>今天尚余参考量</h3>'+
      '<div class="nm-macros">'+rows+'</div>'+
      (intake.pending ? '<p class="nm-alert">另有 '+format(intake.pending)+' 项餐食或菜品待补全；以下建议依据已记入的部分。</p>' : "")+
      (sourceRows ? '<details class="fx-details nm-breakdown"><summary>查看已记摄入的分量来源</summary>'+
        '<ul>'+sourceRows+'</ul><p class="fx-note">称重与包装说明的是分量，营养仍按选定的参考值计算。</p></details>' : "")+
      '</section>';
  }

  function prefsMarkup(data, expanded) {
    const prefs = data.preferences;
    const tools = Object.entries(data.equipmentOptions).map(([key, label]) =>
      '<label><input type="checkbox" name="equipment" value="'+key+'"'+(prefs.equipment.includes(key)?" checked":"")+
      '><span>'+esc(label)+'</span></label>').join("");
    return '<details class="fx-details nm-preferences"'+(expanded ? " open" : "")+'><summary>饮食偏好与备餐条件</summary>'+
      '<form data-nm-prefs novalidate><label class="fx-field"><span>不喜欢的食物</span><input name="dislikes" value="'+
      esc(prefs.dislikes.join("、"))+'" placeholder="例如 番茄、香菜"></label>'+
      '<label class="fx-field"><span>现有食材</span><input name="pantry" value="'+esc(prefs.pantry.join("、"))+
      '" placeholder="例如 鸡蛋、土豆"></label>'+
      '<div class="nm-pref-pair"><label class="fx-field"><span>每餐预算（元）</span><input type="number" name="budget" min="0" max="10000" step=".01" value="'+
      esc(prefs.budget)+'" placeholder="不限"></label>'+
      '<label class="fx-field"><span>备餐时间（分钟）</span><input type="number" name="maxMinutes" min="5" max="240" step="1" value="'+
      esc(prefs.maxMinutes)+'" placeholder="不限"></label></div>'+
      '<fieldset class="nm-equipment"><legend>可用厨具</legend>'+tools+'</fieldset>'+
      '<p class="fx-note">多个名称用逗号分隔。预算按你为菜品登记的价格估算，已有食材用于调整推荐顺序。</p>'+
      '<button type="submit" class="fx-btn fx-secondary" data-nm-save>保存偏好</button></form></details>';
  }

  function suggestionMarkup(row, budget) {
    const cooking = row.cookingMinutes ? format(row.cookingMinutes[0])+" 至 "+format(row.cookingMinutes[1])+" 分钟" : "";
    const price = row.price == null ? "价格待登记" :
      "按已登记价格约 "+format(row.price)+" 元"+(budget == null ? "" : "，在预算内");
    return '<article class="nm-option" data-nm-option="'+row.id+'"><header><div><h4>'+esc(row.name)+
      '</h4><p>'+format(row.grams)+' 克 · '+measure("kcal",row.nutrients.kcal)+'</p></div>'+
      '<button class="fx-btn fx-primary" type="button" data-nm-use="'+row.id+'">选这道菜</button></header>'+
      '<div class="nm-coverage" aria-label="预计补充量">'+["protein","carbs","fat"].map(key =>
        '<span>'+nutrientLabels[key]+' '+measure(key, row.nutrients[key])+'<small>可补差额 '+measure(key,row.covered[key])+
        '</small></span>').join("")+'</div>'+
      '<p class="fx-note nm-option-meta">'+[cooking&&"备餐约 "+cooking,row.equipment,price].filter(Boolean).map(esc).join(" · ")+'</p>'+
      (row.patternFocus?.length ? '<p class="fx-note">符合选菜特点：'+esc(row.patternFocus.join("、"))+'</p>' : "")+
      (row.pantryMatches.length ? '<p class="fx-note">匹配到现有食材：'+esc(row.pantryMatches.join("、"))+'</p>' : "")+
      window.ByTimeDietReference.allergenMarkup(row.allergen_info)+
      '<details class="nm-ingredients"><summary>查看参考食材和价格</summary><p>'+esc(row.ingredients.join("、"))+'</p>'+
      '<p>营养估算来源：'+esc(row.source)+'</p>'+
      '<form class="nm-price" data-nm-price="'+row.id+'" novalidate><label class="fx-field"><span>每百克价格（元）</span>'+
      '<input type="number" name="price" min="0" max="1000" step=".01" value="'+esc(row.pricePer100g)+'"></label>'+
      '<button type="submit" class="fx-btn fx-secondary">保存价格</button></form></details>'+
      '<button class="nm-exclude" type="button" data-nm-dislike="'+row.id+'" aria-label="不喜欢'+esc(row.name)+'">不喜欢这道菜</button></article>';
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
    const filter = data.selected_pattern?.recommendation_mode === 'meal_filter';
    return '<h3>推荐菜品</h3>'+(data.suggestions.length
      ? '<p class="fx-note">份量按参考配方估算，实际吃了多少可以在保存时调整。'+
        (data.preferences.budget !== null ? '价格待登记的菜品尚未核实预算。' : '')+'</p>'+
        data.suggestions.map(row => suggestionMarkup(row,data.preferences.budget)).join('')
      : '<p class="fx-note" data-nm-empty>'+esc(filter && data.status === 'no_match'
        ? '在当前饮食模式和备餐条件下暂无匹配菜品。你可以切换模式、调整条件或手动记录。'
        : statuses[data.status] || '目前没有可推荐的菜品。')+'</p>');
  }

  function open(ctx, initialPattern = '') {
    const selected = ctx.state.today;
    const layer = window.ByTimeFeatures.layer("下一餐","今日饮食",
      '<p class="fx-note" role="status">正在读取今天的饮食与目标…</p>');
    layer.dialog.classList.add("nm-dialog");
    const catalog = ctx.api('diet-patterns').then(data => data.patterns).catch(() => []);
    let working = false, filtering = false, version = 0;
    let patternId = initialPattern, activeData;

    function getRecommendations(id) {
      const query = new URLSearchParams({date:selected});
      if (id) query.set('diet_pattern',id);
      return ctx.api('next-meal?'+query.toString());
    }

    function displaySuggestions(data, patterns) {
      activeData = data;
      layer.body.querySelector('#nm-pattern-status').textContent = patternStatus(data.selected_pattern,patterns);
      layer.body.querySelector('[data-nm-suggestions]').innerHTML = suggestionsMarkup(data);
    }

    async function render(message = "", expanded = false) {
      try {
        const [data,patterns] = await Promise.all([getRecommendations(patternId),catalog]);
        if (!layer.dialog.isConnected) return;
        layer.body.innerHTML = intakeMarkup(data)+patternPicker(patterns)+prefsMarkup(data,expanded)+
          (message ? '<p class="nm-notice" role="status">'+esc(message)+'</p>' : "")+
          '<section class="nm-suggestions" data-nm-suggestions></section>'+
          '<footer class="nm-footer"><button type="button" class="fx-btn fx-secondary" data-nm-manual>手动记录饮食</button></footer>';
        const form = layer.body.querySelector("[data-nm-prefs]");
        const select = layer.body.querySelector('[data-nm-pattern]');
        select.value = patterns.some(pattern => pattern.id === patternId) ? patternId : '';
        displaySuggestions(data,patterns);
        select.onchange = async () => {
          const requested = select.value, request = ++version;
          const saveButton = form.querySelector('[data-nm-save]');
          filtering = true;
          saveButton.disabled = true;
          layer.error('');
          layer.body.querySelector('#nm-pattern-status').textContent = '正在按所选模式更新菜品…';
          layer.body.querySelector('[data-nm-suggestions]').replaceChildren();
          try {
            const results = await getRecommendations(requested);
            if (request !== version || !layer.dialog.isConnected) return;
            patternId = requested;
            displaySuggestions(results,patterns);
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
        };
        form.onsubmit = event => {
          event.preventDefault();
          save({
            dislikes: split(form.elements.dislikes.value), pantry: split(form.elements.pantry.value),
            budget: value(form,"budget"), maxMinutes: value(form,"maxMinutes"),
            equipment: new FormData(form).getAll("equipment"),
          },"偏好已保存。",true);
        };
        layer.body.onsubmit = event => {
          const priceForm = event.target.closest('[data-nm-price]');
          if (!priceForm) return;
          event.preventDefault();
          save({priceUpdate:{id:Number(priceForm.dataset.nmPrice),value:value(priceForm,'price')}},
            priceForm.elements.price.value === '' ? '已清除这道菜的价格。' : '价格已保存。');
        };
        layer.body.onclick = event => {
          const button = event.target.closest("button");
          if (!button || working) return;
          const dishId = button.dataset.nmUse || button.dataset.nmDislike;
          const row = activeData.suggestions.find(option => String(option.id) === dishId);
          if (row && button.hasAttribute("data-nm-use")) {
            const current = {...ctx,entryDate:selected};
            window.ByTimeFeatures.open("suggested-meal",current,{...row,mealName:activeData.mealName});
          } else if (row && button.hasAttribute("data-nm-dislike")) {
            save({addDislike:row.name}, "已记住你不喜欢「"+row.name+"」。");
          } else if (button.hasAttribute("data-nm-manual")) {
            window.ByTimeFeatures.open("meal",{...ctx,entryDate:selected});
          } else if (button.hasAttribute('data-nm-reference')) {
            window.ByTimeDietReference.open(ctx,{label:'返回下一餐',action:() => open(ctx,patternId)});
          }
        };
      } catch (error) {
        if (layer.dialog.isConnected) layer.error(error.message);
      }
    }

    async function save(settings, message, expanded) {
      if (working || filtering) return;
      working = true;
      layer.error("");
      const buttons = [...layer.body.querySelectorAll('button, [data-nm-pattern]:enabled')];
      buttons.forEach(button => button.disabled = true);
      try {
        await ctx.api("next-meal/preferences",{method:"PUT",body:JSON.stringify(settings)});
        if (layer.dialog.isConnected) await render(message,expanded);
      } catch (error) {
        if (layer.dialog.isConnected) layer.error(error.message);
      } finally {
        buttons.forEach(button => button.disabled = false);
        working = false;
      }
    }

    render();
  }

  window.ByTimeNextMeal = Object.freeze({open});
})();
