/* This device and this profile only. Suggestions are read-only until explicitly accepted. */
(()=>{
  'use strict';
  const el=(tag,text,cls)=>{
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(text!=null)node.textContent=text;
    return node;
  };
  const fmt=value=>Number(value).toLocaleString('zh-CN',{maximumFractionDigits:2});
  const button=(label,action,click,primary=false)=>{
    const b=el('button',label,'fx-btn '+(primary?'fx-primary':'fx-secondary'));
    b.type='button';b.dataset.shortcutUse=action;b.onclick=click;return b;
  };
  const current=(node,ctx)=>node.isConnected&&ctx.isCurrent?.()!==false;
  const display=(key,value,choices)=>key==='canteen'
    ?fmt(value.yuanPerUnit)+' 元／'+fmt(value.unitGrams)+' 克'
    :key==='portion'?value.name+' '+fmt(value.grams)+' 克'
    :key==='rice'?fmt(value)+' 克／碗':choices[key][value];
  const options=(select,items,value)=>{
    for(const [key,title] of Object.entries(items))select.append(new Option(title,key));
    select.value=value;
  };
  const actions=()=>el('div',null,'shortcut-actions');
  const nameDates=item=>item.suggestion.dates.map(d=>d.slice(5).replace('-','月')+'日').reverse().join('、');

  function session(slot,ctx,render){
    const note=el('p','','fx-note shortcut-message');
    note.setAttribute('role','status');
    slot.after(note);
    let snapshot,busy=false;
    async function save(key,action,value){
      if(busy||!snapshot||!current(slot,ctx))return;
      busy=true;
      note.textContent='正在保存…';
      slot.setAttribute('aria-busy','true');
      try{
        const next=await ctx.api('shortcuts',{method:'POST',body:JSON.stringify({
          key,action,value,confirm:true,revision:snapshot.revision
        })});
        if(!current(slot,ctx))return;
        snapshot=next;
        render(next,save,key);
        note.textContent=action==='reset'?'已恢复默认。':'已保存到本机。';
      }catch(e){
        if(!current(slot,ctx))return;
        note.replaceChildren(el('span',e.message||'未能保存。'),button('重新读取','refresh',load));
      }finally{
        busy=false;
        slot.removeAttribute('aria-busy');
      }
    }
    async function load(){
      if(busy)return;
      busy=true;
      try{
        const result=await ctx.api('shortcuts');
        if(!current(slot,ctx))return;
        snapshot=result;
        render(result,save);
        note.textContent='';
      }catch{
        if(current(slot,ctx))note.replaceChildren(el('span','本机快捷项暂不可用。'),button('重试','refresh',load));
      }finally{busy=false}
    }
    load();
  }

  function formEditor(item,choices,save,cancel){
    const editor=el('form',null,'shortcut-editor');
    const {key,saved}=item;
    const number=(label,field,value,max)=>{
      const wrap=el('label',null,'fx-field'), control=el('input');
      control.type='number';control.inputMode='decimal';control.min='.01';control.max=max;
      control.step='.01';control.required=true;control.value=value;control.dataset.shortcutEdit=field;
      wrap.append(el('span',label),control);editor.append(wrap);
      return ()=>Number(control.value);
    };
    let value;
    if(key==='canteen'){
      const cost=number('计价金额（元）','yuanPerUnit',saved.value.yuanPerUnit,10000);
      const base=number('计价重量（克）','unitGrams',saved.value.unitGrams,10000);
      value=()=>({yuanPerUnit:cost(),unitGrams:base()});
    }else if(key==='rice'){
      value=number('每碗米饭（克）','rice',saved.value,2000);
    }else if(key==='portion'){
      const grams=number(saved.value.name+'（克）','grams',saved.value.grams,10000);
      value=()=>({...saved.value,grams:grams()});
    }else{
      const label=el('label',null,'fx-field'),control=el('select');
      options(control,choices[key],saved.value);
      control.dataset.shortcutEdit=key;
      label.append(el('span',item.name),control);editor.append(label);
      value=()=>control.value;
    }
    const controls=actions();
    const apply=button('保存','save',null,true);
    apply.type='submit';
    controls.append(button('取消','cancel',cancel),apply);
    editor.append(controls);
    editor.onsubmit=event=>{event.preventDefault();save(key,'edit',value())};
    return editor;
  }

  function profile(root,ctx){
    const page=root.querySelector('.fx-page');
    if(!page||page.querySelector('[data-shortcuts]'))return;
    const card=el('details',null,'fx-card shortcut-wrap'),heading=el('summary');
    const count=el('span','本机使用'),slot=el('div',null,'shortcut-list');
    heading.append(el('b','记录快捷项'),count);
    card.dataset.shortcuts='';
    card.append(heading,el('p','只在本机当前档案生效。两天都有相同记录，才提示保存。','fx-note'),slot);
    const columns=page.querySelector('.fx-columns');
    if(columns)columns.after(card);else page.append(card);
    session(slot,ctx,({items,choices},save)=>{
      const confirmed=items.filter(x=>x.saved).length, pending=items.filter(x=>x.suggestion).length;
      count.textContent=(confirmed?'已保存 '+confirmed+' 项':'暂无默认项')+(pending?' · 可选 '+pending+' 项':'');
      slot.replaceChildren();
      if(!confirmed&&!pending){
        slot.append(el('p','可管理食堂单价、常用分量、训练单位、组次和器械。','fx-note'));return;
      }
      for(const item of items){
        const {key,name,scope,saved,suggestion}=item;
        if(!saved&&!suggestion)continue;
        const row=el('div',null,'shortcut-row'),label=el('div'),tools=actions();
        row.dataset.shortcut=key;
        label.append(el('b',name+' · '+display(key,(saved||suggestion).value,choices)));
        label.append(el('small',saved
          ?scope+' · '+saved.source+' · '+saved.updated
          :scope+' · '+suggestion.source+' · '+nameDates(item)));
        if(saved){
          const change=button('修改','edit',()=>{
            const editor=formEditor(item,choices,save,()=>{
              editor.remove();tools.hidden=false;change.focus();
            });
            tools.hidden=true;
            row.append(editor);
            editor.querySelector('select,input').focus();
          });
          tools.append(change,button('恢复默认','reset',()=>save(key,'reset')));
        }
        if(suggestion){
          if(saved)label.append(el('small',nameDates(item)+' 用过 '+display(key,suggestion.value,choices)));
          tools.append(button(saved?'改用最近记录':'以后默认','accept',()=>save(key,'accept'),true));
        }
        row.append(label,tools);slot.append(row);
      }
    });
  }

  // Only explicit "仅本次" or "以后默认" can change a field the user has already touched.
  function suggest(slot,ctx,keys,set,untouched,ready){
    const used=new Set();
    session(slot,ctx,({items,choices},save,changed)=>{
      slot.replaceChildren();
      for(const item of items.filter(i=>keys.includes(i.key))){
        const {key,name,saved,suggestion}=item;
        if(saved&&(changed===key||!changed&&untouched(key)))set(key,saved.value,!!changed);
        if(!suggestion||used.has(key))continue;
        const row=el('div',null,'shortcut-option'),info=el('span'),tools=actions();
        row.dataset.shortcut=key;
        info.append(el('b',name+' · '+display(key,suggestion.value,choices)),el('small',nameDates(item)+' 用过'));
        tools.append(button('仅本次','once',()=>{
          if(!current(slot,ctx))return;
          used.add(key);set(key,suggestion.value,true);row.remove();
        }),button('以后默认','accept',()=>save(key,'accept'),true));
        row.append(info,tools);
        slot.append(row);
      }
      ready?.(items,changed);
    });
  }

  function canteen(root,ctx,change){
    const grid=root.querySelector('.fx-fieldgrid'),slot=el('div',null,'shortcut-offers');
    grid.before(slot);
    const input=key=>root.querySelector('[data-weigh="'+key+'"]');
    const quote=el('div',null,'shortcut-quote');
    quote.dataset.shortcutQuote='';
    quote.setAttribute('role','status');
    root.querySelector('.canteen-rows').after(quote);
    let touched=false,usual=null,lookup=0,delay;
    const keyFor=name=>name.normalize('NFKC').replace(/\s/g,'').toLowerCase();
    function estimate(){
      clearTimeout(delay);
      const id=++lookup;
      quote.replaceChildren();
      if(!usual||input('yuan').value||root.querySelectorAll('[data-weigh=name]').length!==1||
        keyFor(input('name').value)!==keyFor(usual.name))return;
      const title=usual.name+' 常用 '+fmt(usual.grams)+' 克';
      quote.append(el('span',title));
      const pricing={yuanPerUnit:Number(input('cost').value),unitGrams:Number(input('unit').value)};
      if(!pricing.yuanPerUnit||!pricing.unitGrams)return;
      delay=setTimeout(async()=>{
        try{
          const result=await ctx.api('meals/weigh',{method:'POST',body:JSON.stringify({pricing,usualGrams:usual.grams})});
          const valid=()=>id===lookup&&current(root,ctx)&&!input('yuan').value&&
            root.querySelectorAll('[data-weigh=name]').length===1&&
            keyFor(input('name').value)===keyFor(usual.name)&&pricing.yuanPerUnit===Number(input('cost').value)&&
            pricing.unitGrams===Number(input('unit').value);
          if(!valid()||!(result.estimatedYuan>0))return;
          quote.replaceChildren(el('span',title+'，约 '+fmt(result.estimatedYuan)+' 元'),
            button('实付相同','same',()=>{
              if(!valid()){estimate();return}
              input('yuan').value=result.estimatedYuan;
              input('yuan').dispatchEvent(new Event('input',{bubbles:true}));
            }));
        }catch{
          if(id===lookup&&current(root,ctx))quote.append(el('span','请填写本次实付。'));
        }
      },120);
    }
    root.addEventListener('input',()=>{touched=true;estimate()});
    root.addEventListener('click',event=>{
      if(event.target.closest('.recipe-controls,.canteen-row button'))estimate();
    });
    suggest(slot,ctx,['canteen','rice','portion'],(key,value,explicit)=>{
      if(key==='canteen'){
        input('cost').value=value.yuanPerUnit;
        input('unit').value=value.unitGrams;
      }else if(key==='portion'){
        usual=value;
        if(explicit&&!input('name').value&&!input('yuan').value&&root.querySelectorAll('[data-weigh=name]').length===1){
          input('name').value=usual.name;
        }
      }else input('bowl').value=value;
      change();estimate();
    },key=>!touched||key==='portion',()=>{grid.dataset.shortcutReady=''});
  }

  async function comparison(root,ctx,existing){
    let row;
    try{row=(await ctx.api('shortcuts?meal='+encodeURIComponent(existing.id))).comparison}catch{return}
    if(!row||!current(root,ctx)||row.date!==existing.date||row.revision!==existing.revision)return;
    const panel=el('div',null,'shortcut-basis');
    panel.dataset.shortcutComparison='';
    const rice=row.riceGrams?' · 米饭 '+fmt(row.riceGrams)+' 克':'';
    panel.append(el('b','原计价 · '+fmt(row.paid)+' 元 ÷ '+fmt(row.yuanPerUnit)+' 元 × '+fmt(row.unitGrams)+' 克 = '+fmt(row.dishGrams)+' 克'+rice));
    if(row.reportedProtein!=null)panel.append(el('small','口述蛋白质 '+fmt(row.reportedProtein)+' 克，仅供对照。'));
    root.querySelector('.meal-input-options')?.after(panel);
  }

  function equipment(root,ctx,paint){
    const field=root.querySelector('[data-filter=equipment]'),slot=el('div',null,'shortcut-offers');
    if(!field)return;
    root.querySelector('.bt-filters').after(slot);
    let touched=false;
    for(const event of ['input','change'])root.addEventListener(event,()=>{touched=true});
    suggest(slot,ctx,['equipment'],(_,value)=>{
      if([...field.options].some(o=>o.value===value)){field.value=value;paint()}
    },()=>!touched);
  }

  function training(root,ctx,invalidate,entry){
    const fields=el('details',null,'fx-details shortcut-import'),intro=el('summary','斜杠速记');
    const slot=el('div',null,'shortcut-offers'),grid=el('div',null,'fx-fieldgrid');
    const enabled=el('input'),check=el('label',null,'shortcut-toggle'),example=el('p',null,'fx-note');
    enabled.type='checkbox';enabled.dataset.shortcutActive='';
    check.append(enabled,'使用速记');
    function field(name,title,items,defaultValue){
      const box=el('label',null,'fx-field'),select=el('select');
      options(select,items,defaultValue);
      select.dataset[name]='';
      box.append(el('span',title),select);grid.append(box);return select;
    }
    const unit=field('shortcutUnit','负重单位',{kg:'公斤',lb:'磅'},'kg');
    const notation=field('shortcutNotation','组次顺序',{sets:'组数在前',reps:'次数在前'},'sets');
    fields.append(intro,check,grid,example);root.append(fields,slot);
    let touched=false;
    entry.addEventListener('input',()=>{touched=true});
    function describe(){
      const kind=unit.value==='lb'?'磅':'公斤',order=notation.value==='sets'?'组数在前':'次数在前';
      intro.textContent='斜杠速记'+(enabled.checked?' · '+kind+' · '+order:'');
      example.textContent='例如「卧推 60 / 3 / 5」，即 60 '+kind+(notation.value==='sets'?'，3 组，每组 5 次。':'，5 组，每组 3 次。');
    }
    describe();
    fields.onchange=event=>{
      touched=true;
      if(event.target!==enabled)enabled.checked=true;
      describe();invalidate();
    };
    suggest(slot,ctx,['unit','notation'],(key,value,explicit)=>{
      (key==='unit'?unit:notation).value=value;
      enabled.checked=true;
      describe();
      if(explicit){touched=true;invalidate()}
    },()=>!touched);
    return ()=>enabled.checked?{unit:unit.value,notation:notation.value}:undefined;
  }

  window.ByTimeShortcuts=Object.freeze({profile,canteen,equipment,training,comparison});
})();
