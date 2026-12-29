// One explicitly approved crop per request. The local preview endpoint only sees numbers and names.
(() => {
  'use strict';
  const nutrients = {kcal:'热量', protein:'蛋白质', carbs:'碳水', fat:'脂肪'};
  const keys = Object.keys(nutrients);
  const localHints = {
    disabled:'仅记本机。需要同步时，可在「我的」开启自动同步。',
    policy:'同步范围待确认，这餐仅记本机。',
    date:'早于同步起始日，这餐仅记本机。',
    scope:'未授权同步餐食，这餐仅记本机。',
    menuCapability:'当前日记版本不能同时完成计划。可仅记本机，或在对话里完成这餐。',
    menuPending:'请先同步这份计划，再重新计算。现在可仅记本机。',
    capability:'还没核对到单餐同步。请保留连接标签页，完成同步后点「重新计算」。',
    pending:'当天有同步记录待核对，这餐仅记本机。'
  };
  const amount = n => n.toLocaleString('zh-CN',{maximumFractionDigits:2});
  const number = field => field.value === '' || !field.validity.valid ? null : field.valueAsNumber;
  const bridge = () => typeof window.pywebview?.api?.estimate_meal_photo === 'function';
  const notice = (message, fallback) => typeof message === 'string' &&
    /^[\u3400-\u9fff0-9 ，。；、（）「」：.～]{1,110}$/u.test(message) ? message : fallback;

  // Read only the opaque pixels shown on the confirmation screen. No file metadata or alpha channel.
  function pixels(canvas) {
    const {width,height} = canvas;
    const {data} = canvas.getContext('2d').getImageData(0,0,width,height);
    const rgb = new Uint8Array(width * height * 3);
    for (let i=0,j=0; i<data.length; i+=4) {
      rgb[j++] = data[i];
      rgb[j++] = data[i+1];
      rgb[j++] = data[i+2];
    }
    const parts = [];
    for (let i=0; i<rgb.length; i+=16384)
      parts.push(String.fromCharCode(...rgb.subarray(i,i+16384)));
    return {width,height,rgb:btoa(parts.join(''))};
  }

  function attach(host,ctx,m,{getCrop,canStart,change,editMeal}) {
    const form = host.closest('form');
    const date = form.elements.namedItem('date'), slot = form.elements.namedItem('name');
    const q = key => host.querySelector('[data-plate-'+key+']');
    const current = () => host.isConnected && m.dialog.open && ctx.mode === 'personal' && ctx.isCurrent?.() !== false;
    const scope = () => date.value + '/' + slot.value;
    host.classList.add('plate-assist');
    host.innerHTML = '<p data-plate-unavailable hidden>直接发图需要桌面版。这里可用本机识别、手动填写或复制分析指令。</p>'+
      '<div data-plate-panel hidden>'+
        '<div class="plate-head">'+
          '<label>整餐实吃净重（克）<input data-plate-net type="number" inputmode="decimal" min="0.1" max="10000" step="0.01" placeholder="未称可留空" autocomplete="off"></label>'+
          '<button type="button" class="fx-btn fx-primary" data-plate-start>用 GPT 分析</button>'+
          '<button type="button" class="fx-btn fx-secondary" data-plate-discard hidden>改为手填</button>'+
        '</div>'+
        '<p data-plate-hint>只算吃下的食物，扣除餐具。发送前可预览。</p>'+
        '<details data-plate-handoff hidden><summary>交给对话分析</summary>'+
          '<p data-plate-context></p>'+
          '<p>只复制文字。请在对话中选择步时，粘贴后自行附上不含人像或隐私的餐图。</p>'+
          '<button class="fx-btn fx-secondary" type="button" data-plate-copy>复制分析指令</button>'+
          '<p role="status" data-plate-copied></p>'+
          '<textarea hidden data-plate-text readonly aria-label="餐图分析指令" rows="4"></textarea>'+
        '</details>'+
        '<section data-plate-prompt hidden>'+
          '<div data-plate-crop></div>'+
          '<strong>发给 ChatGPT（通过本机 Codex）</strong>'+
          '<p data-plate-explain></p>'+
          '<p>会消耗账号额度。画面中有人像或私人信息时，请取消并重新框选。</p>'+
          '<div class="plate-actions">'+
            '<button type="button" class="fx-btn fx-secondary" data-plate-cancel>取消</button>'+
            '<button type="button" class="fx-btn fx-primary" data-plate-confirm>仅发送这一次</button>'+
          '</div>'+
        '</section>'+
        '<p role="status" data-plate-status></p>'+
        '<section data-plate-review hidden>'+
          '<div data-plate-summary hidden aria-live="polite"></div>'+
          '<div data-plate-rows></div>'+
          '<div class="plate-extra" data-plate-extra hidden>'+
            '<label>查找菜品或食物<input data-plate-search type="search" maxlength="60" autocomplete="off" placeholder="例如 红烧牛肉"></label>'+
            '<label>本机资料库 · 每百克<select data-plate-food></select></label>'+
            '<label>固定分量（克）<input data-plate-extra-grams type="number" min="0.1" max="10000" step="0.01" inputmode="decimal" autocomplete="off"></label>'+
            '<div class="plate-actions">'+
              '<button type="button" class="fx-btn fx-secondary" data-plate-abandon>取消</button>'+
              '<button type="button" class="fx-btn fx-primary" data-plate-append>加入</button>'+
            '</div>'+
            '<p role="status" data-plate-feedback></p>'+
          '</div>'+
          '<div class="plate-actions plate-tools">'+
            '<button type="button" class="fx-btn fx-secondary" data-plate-add aria-expanded="false">＋ 补一道菜</button>'+
            '<span data-plate-mode></span>'+
            '<button type="button" class="fx-btn fx-secondary" data-plate-recalc>重新计算</button>'+
          '</div>'+
          '<section class="plate-actions" data-plate-record hidden>'+
            '<strong data-plate-intent></strong><button type="button" data-plate-note class="fx-btn fx-secondary">仅保存分析</button>'+
            '<div data-plate-existing></div>'+
            '<label class="plate-choice" data-plate-more hidden><input type="checkbox" data-plate-second autocomplete="off">这是另外吃的一份</label>'+
          '</section>'+
          '<label class="plate-choice" data-plate-permission hidden><input type="checkbox" data-plate-sync autocomplete="off">仅本次同步到步时私有日记，发送日期、餐次、菜品、分量和营养估值，不含照片<span data-plate-also></span></label>'+
          '<p data-plate-local></p>'+
        '</section>'+
      '</div>';
    const net = q('net'), status = q('status'), sync = q('sync');
    const extra = q('extra'), search = q('search'), food = q('food'), portion = q('extra-grams');
    let phase = 'idle', selection = '', approvedNet, crop, rows = [], checked = null;
    let ticket = 0, timer = null, controller = null, handoffId = 0, transfer = null;
    const noteId = crypto.randomUUID();
    let savingNote = false;
    const busy = () => phase === 'sending' || timer !== null || controller !== null;
    const active = () => phase === 'review';
    const pending = () => phase !== 'idle';
    function valid(id) {
      if (ticket !== id) return false;
      if (current() && selection === scope()) return true;
      reset();
      return false;
    }
    const netWeight = () => {
      if (!net.validity.valid) throw Error('整餐净重可留空，或填 0.1 至 10000 克，最多两位小数。');
      return number(net);
    };
    function checkDay() {
      if (!current() || !['早餐','午餐','晚餐','加餐','早午餐'].includes(slot.value) ||
          !/^\d{4}-\d{2}-\d{2}$/.test(date.value) || date.value < '1900-01-01' ||
          !Number.isFinite(Date.parse(date.value)) || new Date(date.value).toISOString().slice(0,10) !== date.value ||
          date.value > ctx.state.today) throw Error('请先核对记录日期和餐次。');
    }
    const handoff = q('handoff'), field = q('text');
    function updateHandoff() {
      handoffId++;
      field.value = '';
      field.hidden = true;
      q('copied').textContent = '';
      q('context').textContent = '';
      if (!handoff.open || handoff.hidden) return;
      try {
        checkDay();
        const grams = netWeight();
        const text = slot.value+(grams === null ? '，未称重' :
          '，整餐可食净重 '+grams+' 克，各菜分量相加应等于此重量');
        q('context').textContent = date.value+' · '+text;
        q('copy').disabled = false;
        return grams === null ? text+'，不要将估计的总重当作实称净重填写' :
          text+'。请在保存结构化分析时将实称净重填入 analysis.netGrams，数值为 '+grams;
      } catch (e) {
        q('context').textContent = e.message;
        q('copy').disabled = true;
      }
    }
    handoff.ontoggle = updateHandoff;
    q('copy').onclick = async () => {
      const context = updateHandoff();
      if (!context) return;
      const id = handoffId;
      const prompt = window.ByTimeReviewAssistant.instruction('餐食照片',date.value,context);
      try {
        await navigator.clipboard.writeText(prompt);
        if (id === handoffId) q('copied').textContent = '已复制文字，照片仍在本机。';
      } catch {
        if (id !== handoffId) return;
        field.value = prompt;
        field.hidden = false;
        field.select();
        q('copied').textContent = '请手动复制下方文字。';
      }
    };
    function available() {
      q('unavailable').hidden = bridge() || ctx.mode !== 'personal';
      q('panel').hidden = ctx.mode !== 'personal';
      q('start').hidden = pending() || !bridge();
      q('hint').hidden = !bridge() || (pending() && !active());
      handoff.hidden = pending() || !window.ByTimeReviewAssistant?.instruction;
      if (handoff.hidden) handoff.open = false;
      updateHandoff();
    }
    function render(message='',error=false) {
      status.textContent = message;
      status.classList.toggle('plate-error',error);
      net.disabled = phase === 'sending';
      q('panel').toggleAttribute('data-plate-sending',phase === 'sending');
      available();
      q('hint').textContent = active() ? '改克数可固定，其余按比例分配。用油和配料需核对，照片不能排除过敏原。' :
        '只算吃下的食物，扣除餐具。发送前可预览。';
      q('prompt').hidden = phase !== 'confirm';
      q('review').hidden = !active();
      q('discard').hidden = !active() && phase !== 'sending';
      q('discard').textContent = active() ? '改为手填' : '忽略结果';
      q('recalc').disabled = busy() || !extra.hidden;
      q('add').hidden = !extra.hidden;
      q('add').disabled = busy() || rows.length >= 12;
      q('add').textContent = rows.length >= 12 ? '已满 12 道菜' : '＋ 补一道菜';
      change();
    }
    function forgetCrop() {
      if (crop) {
        crop.width = crop.height = 0;
        crop.remove();
        crop = null;
      }
    }
    function invalidate() {
      ticket++;
      clearTimeout(timer);
      timer = null;
      controller?.abort();
      controller = null;
      checked = null;
      sync.checked = false;
      sync.disabled = true;
      q('permission').hidden = true;
      q('record').hidden = true;
      q('existing').replaceChildren();
      q('second').checked = false;
      q('local').textContent = '';
      q('mode').textContent = '';
      // Preserve the position of the dish currently being edited, but never show obsolete totals.
      const box = q('summary');
      if (!box.hidden) {
        box.querySelector('strong').textContent = '整餐估算';
        box.querySelectorAll('b').forEach(item => {item.textContent = '—'});
        const day = box.querySelector('p');
        if (day) day.textContent = '全天小计待核算';
        box.querySelector('[data-plate-budget]')?.remove();
      }
    }
    function reset(keepNet=false,message='',error=false) {
      if (transfer) {
        const key = transfer;
        transfer = null;
        try { Promise.resolve(window.pywebview?.api?.cancel_meal_photo?.(key)).catch(()=>{}); }
        catch { /* Ignore any late answer even if the native window has already closed. */ }
      }
      invalidate();
      forgetCrop();
      phase = 'idle';
      selection = '';
      approvedNet = null;
      rows = [];
      q('rows').replaceChildren();
      closeExtra();
      q('explain').textContent = '';
      q('summary').hidden = true;
      q('summary').replaceChildren();
      handoff.open = false;
      if (!keepNet) net.value = '';
      render(message,error);
    }
    function guard() {
      if (!current() || !bridge()) throw Error('请在当前个人档案的桌面版重新打开。');
      checkDay();
      const blocked = canStart();
      if (blocked) throw Error(blocked);
      return netWeight();
    }
    function start() {
      if (pending()) return;
      try {
        approvedNet = guard();
        selection = scope();
        crop = getCrop();
        if (!crop?.width || !crop.height || Math.max(crop.width,crop.height) > 760)
          throw Error('请先选一张餐图，等照片显示后再试。');
        if (Math.min(crop.width,crop.height) < 16) throw Error('框选区域太小，请扩大范围或换一张餐图。');
        const drawing = crop.getContext('2d');
        drawing.save();
        drawing.resetTransform();
        drawing.globalCompositeOperation = 'destination-over';
        drawing.fillStyle = '#fff';
        drawing.fillRect(0,0,crop.width,crop.height);
        drawing.restore();
        crop.setAttribute('aria-label','本次将发送的实际画面');
        q('crop').replaceChildren(crop);
        q('explain').textContent = '只发送这张已移除元数据的餐图'+
          (approvedNet === null ? '' : '和净重 '+amount(approvedNet)+' 克')+'，用于估算菜品、分量、热量和三大营养素。';
        phase = 'confirm';
        render();
        q('cancel').focus({preventScroll:true});
      } catch (e) {
        reset(true,notice(e.message,'请先检查餐图和净重。'),true);
      }
    }
    async function send() {
      if (phase !== 'confirm') return;
      try {
        if (!crop || selection !== scope() || guard() !== approvedNet)
          throw Error('餐次或净重有变化，请重新确认。');
      } catch (e) {
        return reset(true,notice(e.message,'请重新确认这张餐图。'),true);
      }
      const id = ++ticket;
      phase = 'sending';
      const failed = '这次没能完成分析。请检查桌面端登录和网络，或改用手动记录。';
      try {
        render('正在分析餐图，尚未记入。');
        if (!valid(id)) return;
        const key = crypto.randomUUID();
        transfer = key;
        const result = window.pywebview.api.estimate_meal_photo({confirm:true,...pixels(crop),netGrams:approvedNet},key);
        forgetCrop();
        const data = await result;
        if (transfer === key) transfer = null;
        if (!valid(id)) return;
        if (data?.error) return reset(true,notice(data.error,failed),true);
        if (!Array.isArray(data?.dishes) || !data.dishes.length || data.dishes.length > 12)
          return reset(true,'没有识别出菜品，请重新框选或手动填写。',true);
        rows = data.dishes.map(createRow);
        q('rows').replaceChildren(...rows.map(row => row.root));
        phase = 'review';
        recalculate(true);
      } catch {
        if (valid(id)) reset(true,failed,true);
      }
    }

    function createRow(data) {
      const root = document.createElement('section');
      root.dataset.plateRow = '';
      root.innerHTML = '<div class="plate-dish">'+
        '<input type="text" data-plate-name aria-label="菜名" maxlength="60" autocomplete="off">'+
        '<label class="plate-weight"><input type="number" data-plate-grams aria-label="食用克数" min="0.1" max="10000" step="0.01" inputmode="decimal" autocomplete="off">克</label>'+
        '<label class="plate-choice"><input type="checkbox" data-plate-lock autocomplete="off">固定</label>'+
        '<button type="button" data-plate-remove>移除</button></div>'+
        '<div class="plate-actions"><span data-plate-source></span>'+
        '<select data-plate-basis aria-label="分量依据"><option value="image">看图估计</option>'+
        '<option value="user">自己估计</option><option value="weighed">实吃称重</option>'+
        '<option value="portion">只吃部分</option></select>'+
        '<button type="button" data-plate-expand aria-expanded="false">每百克 ▾</button></div>'+
        '<div data-plate-portion hidden>'+
          '<label>盛出（克）<input type="number" data-plate-served step="0.01" min="0.1" max="10000" inputmode="decimal"></label>'+
          '<label>吃了（%）<input type="number" data-plate-percent step="0.01" min="0.01" max="100" inputmode="decimal"></label>'+
        '</div>'+
        '<label data-plate-matches hidden>同名做法 · 每百克<select data-plate-reference></select></label>'+
        '<div class="plate-nutrients" data-plate-values hidden></div>'+
        '<label data-plate-verify class="plate-choice" hidden><input type="checkbox" autocomplete="off">菜名已改，已核对每百克营养值</label>';
      const el = key => root.querySelector('[data-plate-'+key+']');
      const name = el('name'), grams = el('grams'), fixed = el('lock'), expand = el('expand');
      const verify = el('verify').querySelector('input');
      const reference = el('reference');
      const method = el('basis'), served = el('served'), percent = el('percent');
      method.value = data.portionBasis || (data.locked?'user':'image');
      let modelChoice = null;
      const density = {};
      // A rounded intermediate preview must not become the next ratio. Otherwise
      // typing a multi-digit weight slowly changes the split of the same meal.
      let referenceId = null, confirmedName = data.name, edited = false, basis = data.grams;
      function toggle(open) {
        el('values').hidden = !open;
        expand.setAttribute('aria-expanded',String(open));
        expand.textContent = open ? '收起 ▴' : '每百克 ▾';
      }
      for (const key of keys) {
        const label = document.createElement('label');
        label.textContent = nutrients[key]+(key === 'kcal'?'（千卡）':'（克）');
        const input = document.createElement('input');
        Object.assign(input,{type:'number',min:'0',max:key === 'kcal'?'900':'100',step:'0.01',inputMode:'decimal',autocomplete:'off'});
        input.dataset.plateDensity = key;
        label.append(input);
        el('values').append(label);
        density[key] = input;
      }
      function apply(row) {
        const library = row.source === 'library';
        referenceId = library ? row.referenceId : null;
        if (row.matches?.length > 1) {
          modelChoice = {name:row.name,per100:row.per100,edited,confirmedName};
          reference.replaceChildren(new Option('保留照片估算 · '+amount(row.per100.kcal)+' 千卡',''),
            ...row.matches.map(option => new Option((option.recipe?'标准配方':option.category)+' · '+
              amount(option.kcal)+' 千卡',String(option.id))));
        }
        el('matches').hidden = !modelChoice;
        if (modelChoice) reference.value = referenceId===null?'':String(referenceId);
        if (name.value !== row.name) name.value = row.name;
        if (number(grams) !== row.grams) grams.value = row.grams;
        fixed.checked = row.locked === true;
        for (const key of keys) {
          if (number(density[key]) !== row.per100[key]) density[key].value = row.per100[key];
          density[key].readOnly = library;
        }
        if (library) confirmedName = row.name;
        el('verify').hidden = name.value === confirmedName;
        if (!el('verify').hidden && !verify.checked) toggle(true);
        if (library) edited = false;
        el('source').textContent = row.totals ? (library ? '资料库' : edited ? '手动调整' : '照片估算 · 可改')+' · '+amount(row.totals.kcal)+' 千卡' : '待核算';
      }
      function draft() {
        if (!name.value.trim()) throw Error('请补全菜名，或移除这道菜。');
        if (number(grams) === null) throw Error('每道菜请填 0.1 至 10000 克，最多两位小数。');
        const per100 = {};
        for (const key of keys) {
          per100[key] = number(density[key]);
          if (per100[key] === null) {
            toggle(true);
            throw Error('请核对每百克的热量和三大营养素，最多保留两位小数。');
          }
        }
        const common = {name:name.value.trim(),per100,locked:fixed.checked,referenceId};
        if (method.value === 'portion') {
          if (!number(served)||!number(percent)) throw Error('请核对盛出量和实际吃下的比例。');
          return {...common,grams:number(served),eatenPercent:number(percent),portionBasis:'user'};
        }
        return {...common,grams:fixed.checked?number(grams):basis,portionBasis:method.value};
      }
      function endFraction() {
        el('portion').hidden = true;
        served.disabled = percent.disabled = false;
        served.value = percent.value = '';
        basis = number(grams);
      }
      root.addEventListener('input',event => {
        if (event.target === verify) return;
        if (event.target === reference && modelChoice) {
          name.value = modelChoice.name;
          referenceId = reference.value ? Number(reference.value) : null;
          confirmedName = modelChoice.confirmedName;
          edited = modelChoice.edited;
          for (const key of keys) density[key].value = modelChoice.per100[key];
          verify.checked = false;
        }
        if (event.target === grams) {
          fixed.checked = true;
          if (method.value!=='weighed') method.value='user';
          endFraction();
        }
        if (event.target === method) {
          const partial = method.value === 'portion';
          fixed.checked = method.value === 'weighed';
          if (partial) {
            served.value = grams.value;
            percent.value = 50;
            el('portion').hidden = false;
          } else {
            endFraction();
          }
        }
        if (event.target === fixed) {
          if (method.value==='weighed'||method.value==='portion') method.value='user';
          endFraction();
        }
        if (event.target === fixed && !fixed.checked) rows.forEach(row=>row.remember());
        if (event.target.hasAttribute('data-plate-density')) edited = true;
        if (event.target === name) {
          modelChoice = null;
          el('matches').hidden = true;
          reference.replaceChildren();
          referenceId = null;
          for (const input of Object.values(density)) input.readOnly = false;
          verify.checked = false;
        }
        recalculate();
      });
      verify.onchange = () => change();
      expand.onclick = () => toggle(el('values').hidden);
      el('remove').onclick = () => {
        rows = rows.filter(row => row.root !== root);
        root.remove();
        if (rows.length) recalculate(true);
        else reset();
      };
      apply(data);
      return {root,apply,draft,verified:()=>el('verify').hidden || verify.checked,
        matches:id=>referenceId===id,locked:()=>fixed.checked,
        visibleGrams:()=>number(grams),remember:()=>{basis=number(grams)??basis},
        inspect:()=>{ if (!referenceId) toggle(true) },
        clear:()=>{el('source').textContent = '待核算'}};
    }
    function estimate() {
      return {dishes:rows.map(row => row.draft()),netGrams:netWeight()};
    }
    // The search term never leaves this editor. Only selected catalogue fields
    // participate in the usual estimate and its fresh, per-meal consent.
    function closeExtra() {
      extra.hidden = true;
      search.value = portion.value = q('feedback').textContent = '';
      food.replaceChildren();
      q('add').setAttribute('aria-expanded','false');
    }
    const catalog = () => [...(ctx.state.dishReferences||[]),...(ctx.state.foods||[])];
    function findFood() {
      const fold = label => label.normalize('NFKC').toLowerCase().replace(/\s+/g,'');
      const query = fold(search.value);
      const found = query ? catalog().filter(item=>
        [item.name,...(item.aliases||[]),...(item.photoAliases||[])].some(label=>fold(label).includes(query))) : [];
      const exact = found.filter(item=>fold(item.name)===query);
      food.replaceChildren(new Option(found.length?'选择对应条目':query?'没有找到，请换个名称':'输入菜名后选择',''),
        ...found.map(item=>new Option(item.name+' · '+amount(item.kcal)+' 千卡'+
          (item.source?.kind==='dish-recipe'?' · 标准配方':item.category?' · '+item.category:''),String(item.id))));
      if (found.length===1 || exact.length===1) food.value = String((exact[0]||found[0]).id);
      food.disabled = !found.length;
      q('feedback').textContent = '';
    }
    function appendFood() {
      if (!active() || extra.hidden || rows.length>=12 || !current()) return;
      const message = q('feedback'), grams = number(portion);
      const item = catalog().find(f=>f.id===Number(food.value));
      if (!item) return message.textContent = '请先选择资料库中的菜品或食物。';
      if (rows.some(row=>row.matches(item.id))) return message.textContent = '已有这道菜，请直接改原来的分量。';
      if (grams===null) return message.textContent = '请填 0.1 至 10000 克，最多两位小数。';
      const row = createRow({name:item.name,grams,locked:true,source:'library',referenceId:item.id,
        per100:Object.fromEntries(keys.map(k=>[k,item[k]]))});
      closeExtra();
      rows.push(row);
      q('rows').append(row.root);
      recalculate(true);
      row.root.querySelector('[data-plate-grams]').focus();
    }
    q('add').onclick = () => {
      if (!active() || busy() || rows.length>=12 || !extra.hidden) return;
      extra.hidden = false;
      q('add').setAttribute('aria-expanded','true');
      // Opening an unfinished addition cannot carry the old grant into save.
      if (checked) checked.sync = false;
      sync.checked = false;
      q('permission').hidden = true;
      q('record').hidden = true;
      if (number(net)!==null && rows.every(row=>row.locked() && row.visibleGrams()!==null)) {
        const remaining = Math.round(100*number(net))-rows.reduce((n,row)=>n+Math.round(100*row.visibleGrams()),0);
        if (remaining>=10) portion.value = remaining/100;
      }
      findFood();
      render(status.textContent,status.classList.contains('plate-error'));
      search.focus();
    };
    q('abandon').onclick = () => {
      closeExtra();
      recalculate(true);
    };
    search.oninput = findFood;
    food.onchange = portion.oninput = () => { q('feedback').textContent = '' };
    q('append').onclick = appendFood;
    const displayed = () => JSON.stringify([estimate(),rows.map(row=>row.visibleGrams())]);
    function summary(data) {
      const box = q('summary');
      const title = document.createElement('strong');
      title.textContent = '整餐估算 · '+amount(data.totalGrams)+' 克';
      const grid = document.createElement('div');
      grid.className = 'plate-nutrients';
      for (const key of keys) {
        const item = document.createElement('span'), value = document.createElement('b');
        item.textContent = nutrients[key];
        value.textContent = amount(data.totals[key])+(key === 'kcal'?' 千卡':' 克');
        item.append(value);
        grid.append(item);
      }
      box.replaceChildren(title,grid);
      const after = data.dayPreview?.after;
      if (Number.isFinite(after?.known?.kcal)) {
        const note = document.createElement('p');
        const headline = '记入后'+(after.completeByNutrient.kcal?'全天 ':'已知小计 ')+amount(after.known.kcal)+' 千卡';
        window.ByTimeMealEditor.previewLine(note,headline,data.dayPreview,'kcal');
        box.append(note);
        const detail = document.createElement('details'), heading = document.createElement('summary');
        detail.dataset.plateBudget = '';
        heading.textContent = '查看记入后三大营养素';
        detail.append(heading);
        for (const key of ['protein','carbs','fat']) {
          const line = document.createElement('p');
          const value = after.known[key] == null ? '待补' : amount(after.known[key])+' 克';
          window.ByTimeMealEditor.previewLine(line,nutrients[key]+' '+value,data.dayPreview,key);
          detail.append(line);
        }
        box.append(detail);
      }
      box.hidden = false;
      q('mode').textContent = data.mode === 'combined' ? '含估算项，按整餐合计记入' : '按菜品记入';
      sync.disabled = data.canSync !== true || data.collision !== false;
      q('permission').hidden = sync.disabled || !extra.hidden;
      q('record').hidden = !extra.hidden;
      q('intent').textContent = data.plan ? (data.plan.start?data.plan.start+' · ':'')+data.plan.name+'待办' :
        data.collision ? '核对已有餐食' : '保存到'+slot.value;
      q('also').textContent = data.plan ? '，同时完成该计划' : '';
      q('more').hidden = !data.collision;
      q('existing').replaceChildren(...(data.existing||[]).map((item,i,list)=>{
        const button=document.createElement('button');
        button.type='button';
        button.className='fx-btn fx-secondary';
        button.dataset.plateEdit=item.id;
        button.textContent='更正这餐'+(list.length>1?' · '+item.name+' '+(i+1):'');
        button.onclick=()=>{
          if(!current()||savingNote||!checked||selection!==scope())return;
          editMeal?.(item.id,date.value);
        };
        return button;
      }));
      q('local').textContent = data.collision ? '当天已有相同或未分类的餐次。请核对是否重复，新增只记本机。' :
        slot.value==='早午餐' ? '早午餐暂不支持单餐同步，仅记入本机。' :
        sync.disabled ? (localHints[data.localReason]||'仅记入本机。') : '之后的修改或删除需要另行同步。';
    }
    function recalculate(now=false) {
      if (!active()) return;
      invalidate();
      rows.forEach(row => row.clear());
      let photoEstimate;
      try { photoEstimate = estimate() }
      catch (e) { return render(e.message,true) }
      const id = ticket;
      const body = JSON.stringify({date:date.value,name:slot.value,photoEstimate});
      async function preview() {
        if (!valid(id)) return;
        timer = null;
        controller = new AbortController();
        render(q('summary').hidden ? '正在核算分量和营养。' : '');
        const failed = '暂时无法核算，请检查分量后重新计算。';
        try {
          const data = await ctx.api('meals/photo-estimate',{method:'POST',body,signal:controller.signal});
          if (!valid(id)) return;
          if (!Array.isArray(data.dishes) || data.dishes.length !== rows.length ||
              typeof data.previewId !== 'string' || !data.previewId) throw Error(failed);
          rows.forEach((row,i)=>row.apply(data.dishes[i]));
          summary(data);
          checked = {photoEstimate,shown:displayed(),previewId:data.previewId,dayPreview:data.dayPreview,
                     plan:data.plan,collision:data.collision,sync:false};
          controller = null;
          render();
        } catch (e) {
          if (!valid(id)) return;
          controller = null;
          if (/每百克|营养估值/.test(e.message)) rows.forEach(row => row.inspect());
          render(notice(e.message,failed),true);
        }
      }
      if (now) preview();
      else {
        timer = setTimeout(preview,250);
        render();
      }
    }
    function ready(note=false) {
      if (!pending()) return null;
      if (!current() || selection !== scope()) throw Error('餐次或日期已变，请重新分析。');
      if (!extra.hidden) throw Error('请先加入补充的菜品或取消补菜。');
      if (phase === 'confirm') throw Error('请先确认发送或取消。');
      if (busy()) throw Error('请等分析和核算完成。');
      if (!checked || checked.shown !== displayed())
        throw Error(status.textContent || '请先重新计算。');
      if (rows.some(row => !row.verified())) throw Error('请先核对改名菜品的每百克营养值。');
      if (savingNote) throw Error('正在保存分析。');
      if (note) return {photoEstimate:checked.photoEstimate,previewId:checked.previewId};
      if (checked.collision&&!q('second').checked) throw Error('请先更正已有记录，另吃一份请勾选确认。');
      // Reuse the exact input that produced this preview. Rounded portions are presentation only.
      return {photoEstimate:checked.photoEstimate,syncPhotoMeal:checked.sync && !sync.disabled && sync.checked,
        previewId:checked.previewId,...(checked.plan?{planToken:checked.plan.token}:{}),
        ...(checked.collision?{extraMeal:true}:{})};
    }
    function packet() {
      try { return ready() } catch { return null }
    }
    q('start').onclick = start;
    q('confirm').onclick = send;
    q('cancel').onclick = () => {reset(true);q('start').focus()};
    q('discard').onclick = () => reset(false,phase === 'sending'?'已停止等待，已发送的餐图无法撤回。':'');
    q('recalc').onclick = () => recalculate(true);
    q('second').onchange = () => change();
    q('note').onclick = async () => {
      if(savingNote||!current()||form.querySelector('[type=submit]').disabled)return;
      try {
        const value=ready(true);
        savingNote=true;
        q('note').disabled=true;
        const day=date.value;
        const result=await ctx.api('meals/photo-note',{method:'POST',body:JSON.stringify({
          ...value,confirm:true,journalVersion:ctx.state.journalVersion,requestId:noteId,date:day,name:slot.value})});
        if(!result.ok||result.state!=='仅分析')throw Error('请核对本机分析。');
        if(!current())return;
        m.finish();
        ctx.toast?.('仅保存在本机分析，未计入饮食。');
        if(ctx.isCurrent?.()!==false)await window.ByTimeReviews?.open(ctx,day,'meal');
      } catch(error) {
        if(current())m.error(error.message||'保存失败，请核对本机分析。');
      } finally {
        savingNote=false;
        q('note').disabled=false;
      }
    };
    sync.onchange = () => {
      if (checked) checked.sync = !sync.disabled && sync.checked;
      change();
    };
    net.oninput = () => {
      if (active()) recalculate();
      else if (pending()) reset(true,'净重已更改，请重新确认。');
      else render();
    };
    host.addEventListener('keydown',event => {
      if (event.key === 'Enter' && event.target.tagName === 'INPUT' && !event.isComposing) {
        event.preventDefault();
        if (extra.contains(event.target)) {
          if (event.target===portion) appendFood();
          else if (food.value) portion.focus();
          else if (!food.disabled) food.focus();
          return;
        }
        if (active() && event.target.type !== 'checkbox') recalculate(true);
      }
    });
    for (const input of [date,slot]) {
      const changed = () => {
        if (selection ? scope() !== selection : net.value) reset();
        else updateHandoff();
      };
      input.addEventListener('input',changed);
      input.addEventListener('change',changed);
    }
    available();
    window.addEventListener('pywebviewready',available,{once:true});
    m.dialog.addEventListener('close',()=>{
      window.removeEventListener('pywebviewready',available);
      reset();
    },{once:true});
    const saveLabel=()=>checked?.plan?'按实吃完成'+checked.plan.name:checked?.collision?'另记一份':'确认并记录';
    return {reset:(keepNet=false)=>reset(keepNet),busy,pending,active,ready,packet,saveLabel,dayPreview:()=>checked?.dayPreview};
  }
  window.ByTimePlateAssistant = Object.freeze({attach});
})();
