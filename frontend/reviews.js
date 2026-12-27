(() => {
  'use strict';
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const work=r=>r.kind!=='餐食照片';
  const display=n=>n==null?'待核对':String(Math.round(n*100)/100);
  async function post(action,value){
    const res=await fetch('/api/diary/'+action+'?mode=personal',{method:'POST',cache:'no-store',
      headers:{'Content-Type':'application/json','X-ByTime':'diary'},body:JSON.stringify(value)});
    const body=await res.json();
    if(!res.ok)throw Error(body.error||'读取本机分析失败。');
    return body;
  }
  function tools(ctx,day,kind){
    const training=kind==='work',personal=ctx.mode==='personal';
    const icon=n=>window.btIcon?.(n,17)||'';
    return '<div class="rv-tools"><button data-action="'+(training?'bench-video':'photo-review')+'" data-rv-date="'+day+'">'+
      icon(training?'video':'camera')+'<span>'+(training?'卧推视频分析':'照片分析')+'</span></button>'+
      (training?'<button data-action="motion" data-rv-date="'+day+'">深蹲分析</button>':'')+
      (personal?'<button data-action="day-reviews" data-rv-date="'+day+'" data-rv-kind="'+kind+'">'+
        '<span>'+Number(day.slice(5,7))+' 月 '+Number(day.slice(8))+' 日分析</span><b data-rv-badge></b> ›</button>':'')+'</div>';
  }
  // Badge queries contain only the selected date. Reading does not authorize or contact the Site.
  async function badge(root){
    const b=root.querySelector('[data-rv-kind]');
    if(!b)return;
    try{
      const day=await post('reviews',{date:b.dataset.rvDate});
      if(!b.isConnected)return;
      const n=day.items.filter(r=>work(r)===(b.dataset.rvKind==='work')).length;
      b.querySelector('[data-rv-badge]').textContent=n||'';
      const training=b.dataset.rvKind==='work';
      for(const row of root.querySelectorAll('[data-rv-row]')){
        row.querySelector('[data-rv-inline]')?.remove();
        const ids=row.dataset.rvRow.split(',').map(Number);
        const linked=day.items.filter(v=>work(v)===training&&v.linked.some(id=>ids.includes(id)));
        const slot=row.querySelector(training?':scope > .bt-record-actions':':scope > footer');
        if(!linked.length||!slot)continue;
        const jump=document.createElement('button');
        jump.type='button';jump.textContent='分析 '+linked.length;jump.className='rv-inline';
        Object.assign(jump.dataset,{action:'day-reviews',rvInline:ids.join(','),rvDate:day.date,rvSection:b.dataset.rvKind});
        slot.prepend(jump);
      }
    }catch{/* The button still exposes the local error on demand. */}
  }
  function nutrients(r){
    const labels=[['kcal','热量','千卡'],['protein','蛋白质','克'],['carbs','碳水','克'],['fat','脂肪','克']];
    return '<div class="rv-macros">'+labels.map(([k,n,u])=>'<div><span>'+n+'</span><b>'+
      (r?.[k]==null?'未知':display(r[k])+' '+u)+'</b></div>').join('')+'</div>';
  }
  function describe(r){
    if(r.kind==='餐食照片'){
      return '<h4>'+esc(r.slot)+(r.description?' · '+esc(r.description):'')+'</h4>'+nutrients(r.totals)+
        '<div class="rv-chips">'+r.items.map(i=>'<span>'+esc(i.name)+' '+display(i.grams)+' 克</span>').join('')+'</div>'+
        (r.cookedGrams?'<p>出锅 '+display(r.cookedGrams)+' 克，实际吃了 '+display(r.portionGrams)+' 克</p>':'')+
        '<p><b>重量依据</b>　'+r.basis.map(esc).join(' · ')+'</p>';
    }
    if(r.kind==='训练内容'){
      return '<div class="rv-moves">'+r.moves.map(w=>{
        const details=[w.phase,w.kg!=null?w.kg+' 公斤':'',
          (w.completedSets!=null&&w.completedSets!==w.sets?w.completedSets+'/':'')+w.sets+' 组',
          w.reps?w.reps+' 次'+(w.perSide?'每侧':''):'',w.seconds?w.seconds+' 秒':'',
          w.distanceM?w.distanceM+' 米':'',w.rpe?'强度 '+w.rpe+(w.rpeMax?' 至 '+w.rpeMax:'')+' 级':'',
          w.rir!=null?'余 '+w.rir+' 次':'',w.restSeconds?'休息 '+w.restSeconds+' 秒':'',w.failed?'未完成':''];
        return '<div><b>'+esc(w.name)+'</b><span>'+details.filter(Boolean).map(esc).join(' · ')+'</span></div>';
      }).join('')+'</div>';
    }
    return '<div class="br-row"><strong>'+esc(r.name)+' · '+r.reps.length+' 次</strong><button data-rv-replay>选择原片回放</button></div>'+
      '<details class="rv-clip"><summary>逐次时间和讲解</summary>'+r.reps.map((v,i)=>window.ByTimeBench.repCard(v,i,false)).join('')+
      r.marks.map(m=>'<p>'+display(m.at)+' 秒　<b>'+esc(m.label)+'</b>　'+esc(m.observation)+(m.cue?' · '+esc(m.cue):'')+'</p>').join('')+
      '<p>'+esc(r.view)+' · 片长 '+display(r.duration)+' 秒</p></details>';
  }
  function panel(data,r,i){
    const kind=work(r)?'work':'meal', list=data.targets[kind], links=list.filter(t=>r.linked.includes(t.id));
    const labels=links.length<=2?links.map(v=>v.label).join('、'):
      [...new Set(links.map(v=>v.name))].join('、')+' · '+links.length+' 条记录';
    const link=links.length?(r.via==='同日匹配'?'同日匹配':'已关联')+' · '+labels:
      (r.recordIds.length?(work(r)?'日记已记入，等待对应记录同步':'日记已记入。请在「同步日记」中核对照片估算餐食。'):'仅供复盘，未增加'+(work(r)?'训练量':'摄入'));
    const pick=r.via!=='编号'&&list.length?'<details class="rv-picker"><summary>'+(r.via?'调整关联':'关联当天记录')+'</summary>'+
      '<div class="br-row"><select aria-label="选择当天记录"><option value="">按日期匹配</option>'+list.map((v,j)=>
        '<option value="'+v.id+'" '+(v.id===r.linked[0]&&r.via==='手动'?'selected':'')+'>'+ (j+1)+' · '+esc(v.label)+'</option>').join('')+
      '</select><button data-rv-link>确定</button></div></details>':'';
    return '<article data-rv-index="'+i+'"><div class="br-row"><strong>'+esc(r.kind)+'</strong><small>'+
      (r.source==='local'?'本机':'私有日记')+(r.status?' · '+esc(r.status):'')+' · '+esc(r.state)+'</small></div>'+
      '<p>'+esc(r.summary)+'</p>'+describe(r)+(r.tip?'<p>'+esc(r.tip)+'</p>':'')+
      '<p class="br-sub">'+esc(r.limits)+'</p><div class="rv-links"><p>'+esc(link)+'</p>'+pick+'</div>'+
      (r.source==='local'?'<button data-rv-delete>删除本机分析</button>':'')+'</article>';
  }
  async function open(ctx,day,kind,focus){
    if(ctx.mode!=='personal')return;
    const m=window.ByTimeFeatures.layer(kind==='work'?'训练分析':'餐食分析','当日复盘',
      '<div class="rv-day"><div class="br-row"><input type="date" aria-label="复盘日期" max="'+ctx.state.today+'" value="'+(day>ctx.state.today?ctx.state.today:day)+'">'+
      '<button data-rv-load>刷新</button><button data-rv-settings>同步设置</button></div>'+
      '<section aria-live="polite"></section><p class="br-sub"></p></div>');
    const input=m.body.querySelector('input'),list=m.body.querySelector('section');
    let data, request=0;
    async function load(action='reviews',params={}){
      const seq=++request;
      m.error('');list.textContent='正在读取本机记录…';
      try{
        const v=await post(action,{date:input.value,...params});
        if(!m.dialog.isConnected||seq!==request)return;
        data=v;
        const ids=focus&&day===input.value?focus.split(',').map(Number):[];
        const ordered=v.items.map((r,i)=>({r,i,priority:r.linked.some(id=>ids.includes(id))}));
        ordered.sort((x,y)=>Number(y.priority)-Number(x.priority));
        list.innerHTML=ordered.map(({r,i})=>work(r)===(kind==='work')?panel(v,r,i):'').join('')||
          '<div class="rv-none">这一天还没有'+(kind==='work'?'训练':'餐食')+'分析。</div>';
        m.body.querySelector('.rv-day > p').textContent=v.auto?'已开启分析同步 · 仅下载结构化结果。':
          '在自动同步中授权「已保存分析」，或在同步日记中按日期下载。';
        badge(document);
      }catch(e){if(seq===request){list.textContent='';m.error(e.message)}}
    }
    input.onchange=()=>{if(input.value&&input.reportValidity())load()};
    m.body.onclick=e=>{
      const b=e.target.closest('button');if(!b)return;
      const box=b.closest('[data-rv-index]'),r=box&&data.items[Number(box.dataset.rvIndex)];
      if(b.hasAttribute('data-rv-load'))load();
      if(b.hasAttribute('data-rv-settings')){
        m.finish();
        if(window.pywebview?.api?.auto_diary)window.ByTimeAutoDiary.open();
        else window.open('/diary.html','_blank','noopener,noreferrer');
      }
      if(!r)return;
      if(b.hasAttribute('data-rv-replay'))window.ByTimeBench.open(ctx,data.date,r);
      if(b.hasAttribute('data-rv-link'))load('review-link',{source:r.source,id:r.id,rowId:Number(box.querySelector('select').value)||null});
      if(b.hasAttribute('data-rv-delete')&&window.confirm('删除这份标点？训练记录和原片都会保留。'))load('review-delete',{source:r.source,id:r.id});
    };
    await load();
  }
  window.ByTimeReviews=Object.freeze({tools,badge,nutrients,post,open});
})();
