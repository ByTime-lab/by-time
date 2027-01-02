/* Activity and recovery are aligned on local calendar days. */
(() => {
  'use strict';
  const esc = value => String(value ?? '').replace(/[&<>"']/g,
    c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const num = value => !Number.isFinite(value) ? '—' : value.toLocaleString('zh-CN',
    value!==0 && Math.abs(value)<.01 ? {maximumSignificantDigits:2} : {maximumFractionDigits:2});
  const unit = (value, suffix) => value == null ? '未记录' : num(value)+' '+suffix;
  const offset = (when, n) => new Date(Date.parse(when+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
  const dateText = (d, year=false) => (year ? d.slice(0,4)+'年' : '')+Number(d.slice(5,7))+'月'+Number(d.slice(8))+'日';
  const statuses = {done:'已完成', active:'进行中', planned:'待完成', skipped:'已跳过'};
  const symbols = {done:'完成',active:'进行',planned:'待练',skipped:'跳过'};
  const button = (op, label, extra='') => `<button type="button" data-at-op="${op}" ${extra}>${label}</button>`;
  const range = a => a.map(num).join(' 至 ');
  const selected = yes => yes ? 'true' : 'false';
  // Keep the date when an edit recreates the view, never diary data or account identifiers.
  let selection;

  function status(row) {
    const t = row.task;
    return t ? [t.clock, t.manual ? '手动标记' : '', statuses[t.status]].filter(Boolean).join(' · ') : '未设训练任务';
  }
  function volume(row) {
    if (row.unknownSets) return row.knownVolume == null ? '负重未知' : '已知 '+unit(row.knownVolume, '公斤');
    return row.volume == null ? '—' : unit(row.volume, '公斤');
  }
  function food(row) {
    const d=row.nutrition;
    if(!d)return '';
    const consumed=!d.mealCount?'未记餐':d.actual.kcal==null?'摄入待补':
      (d.completeByNutrient.kcal?'实吃 ':'已知 ')+unit(d.actual.kcal,'千卡')+
      (d.estimated?' · 估算':'')+(d.completed?'':' · 未记完');
    const amount=d.available.kcal;
    const balance=amount==null?'':(d.targetMode==='自动'?' · 估算':' · ')+
      (amount<0?'超出 ':d.planCount?'可安排 ':'剩余 ')+unit(Math.abs(amount),'千卡');
    return consumed+(d.planCount?' · 预留 '+unit(d.reserved.kcal,'千卡'):'')+balance;
  }
  function describe(row) {
    return [dateText(row.date,true), status(row),
      row.totalSets == null ? '无训练记录' : `完成 ${row.completedSets} 组，清单共 ${row.totalSets} 组，正式 ${row.formalSets} 组`,
      row.failedSets ? row.failedSets+' 组未成功' : '',
      row.volume != null || row.unknownSets ? '正式组量 '+volume(row) : '',
      row.unknownSets ? row.unknownSets+' 组缺少负重' : '',
      '睡眠 '+unit(row.sleep,'小时'), '体重 '+unit(row.weight,'公斤'),
      row.waist!=null?'腰围 '+unit(row.waist,'厘米'):'',food(row)].filter(Boolean).join('，');
  }
  function head(data, today) {
    const {start,end,days,summary:s} = data;
    const count = s.completedSets == null ? '暂无组次' : `累计 ${num(s.completedSets)} 组，正式 ${num(s.formalSets)} 组`;
    const sleep = s.sleepDays ? '平均睡眠 '+unit(s.averageSleep,'小时') : '未记录睡眠';
    const checks = s.taskDays ? `任务完成 ${s.doneTasks}/${s.taskDays} 天` : '未设训练任务';
    const previous = start==='1900-01-01';
    return `<header class="at-head">
      <div><h2>训练与恢复</h2><span class="fx-mode-badge">${data.mode === 'demo' ? '演示数据' : '个人档案'}</span></div>
      <div class="at-spans" role="group" aria-label="对照天数">${[1,7,28].map(n =>
        button('span', n===1?'单日':n+' 天', `data-at-span="${n}" aria-pressed="${selected(days===n)}"`)).join('')}</div>
    </header>
    <div class="at-toolbar">
      ${button('earlier','‹', 'aria-label="前一时段"'+(previous ? ' disabled' : ''))}
      ${button('calendar',`<b>${dateText(start,true)}${days===1?'':' 至 '+dateText(end,start.slice(0,4)!==end.slice(0,4))}</b>⌄`,
        'aria-label="选择截止日期" aria-expanded="false"')}
      ${button('later','›','aria-label="后一时段"'+(end===today ? ' disabled' : ''))}
      ${button('today','今天')}
    </div>
    <form class="at-calendar" hidden>
      <label>截止日期<input type="date" min="1900-01-01" max="${today}" value="${end}" required data-at-calendar></label>
      <button type="submit">查看</button>
    </form>
    <p class="at-summary">${s.recordedDays?`<span>训练 <b>${s.workDays}</b> 天</span>`:''}<span>${count}</span>
      <span>${checks}</span><span>${sleep}</span>
      ${s.intakeDays?`<span>饮食有效 ${s.validKcalDays} 天 · 日均 ${s.averageKcal==null?'—':unit(s.averageKcal,'千卡')}</span>`:''}</p>`;
  }

  // Each lane uses its own labelled scale. Only consecutive measured days are
  // joined, and a measured zero is drawn as a dot on the baseline.
  function lane(rows, key, title, unitName, counts) {
    const energy=key==='kcal';
    const values = rows.map(row => energy?row.nutrition?.actual.kcal:row[key]);
    const present = values.filter(v => v!=null);
    const planned = energy?rows.map(r=>r.nutrition?.reserved.kcal||0):[];
    let low=0, high=Math.max(1,...present,...planned);
    if ((key==='weight'||key==='waist') && present.length) {
      low = Math.floor(Math.min(...present)-0.5);
      high = Math.ceil(Math.max(...present)+0.5);
    }
    const x = i => (i+0.5)/rows.length*100;
    const y = v => (high-v)/(high-low)*100;
    const bars = key==='totalSets' || key==='volume';
    let marks = '';
    if(energy){
      marks=rows.map((row,i)=>{
        const d=row.nutrition;
        if(!d)return '';
        const v=values[i], held=planned[i];
        const actual=v==null?(d.mealCount?'<i class="at-missing">?</i>':''):
          `<i class="${v===0?'at-zero':'at-real'}" data-full="${d.completeByNutrient.kcal}" style="height:${100-y(v)}%"></i>`;
        const reservation=held?`<i class="at-scheduled" data-at-reserved style="height:${100-y(held)}%"></i>`:'';
        return `<i class="at-mark" style="left:${x(i)}%">${actual}${reservation}</i>`;
      }).join('');
    }else if (bars) {
      marks = rows.map((row,i) => {
        const v=values[i];
        if (v==null) return row.unknownSets && key==='volume'
          ? `<i class="at-missing" style="left:${x(i)}%">?</i>` : '';
        const actual=key==='totalSets' ? row.completedSets : v;
        const top=100-y(v), filled=100-y(actual);
        return `<i class="at-mark" style="left:${x(i)}%">
          ${v>actual ? `<i class="at-scheduled" style="height:${top}%"></i>` : ''}
          <i class="${actual===0 ? 'at-zero' : 'at-real'}" style="height:${filled}%"></i></i>`;
      }).join('');
    } else {
      let paths='', dots='';
      values.forEach((v,i) => {
        if (v==null) return;
        paths += (i && values[i-1]!=null ? ' L' : ' M')+x(i)+' '+y(v);
        dots += `<i class="at-point" style="left:${x(i)}%;top:${y(v)}%"></i>`;
      });
      marks = `<svg viewBox="0 0 100 100" preserveAspectRatio="none"><path d="${paths}"
        fill="none" stroke="currentColor" stroke-width="1.8" vector-effect="non-scaling-stroke"/></svg>${dots}`;
    }
    const scale = present.length||planned.some(Boolean) ? `<span>${num(high)}</span><span>${num(low)}</span>` : '';
    const muted = marks&&energy||present.length||key==='volume'&&rows.some(r=>r.unknownSets) ? '' : '<span class="at-absent">暂无记录</span>';
    return {
      label: `<div class="at-label at-${key}"><b>${title}</b><small>${unitName} · ${counts}天</small></div>`,
      line: `<div class="at-lane at-${key}" data-at-lane="${key}"><div class="at-plot">${marks}${muted}</div></div>`,
      scale: `<div class="at-scale">${scale}</div>`
    };
  }

  function chart({rows,days,summary:s}) {
    const lanes = [
      lane(rows,'totalSets','完成组数','组',s.recordedDays),
      lane(rows,'volume','正式组量','公斤',s.volumeDays),
      lane(rows,'sleep','睡眠','小时',s.sleepDays),
      lane(rows,'weight','体重','公斤',s.weightDays)
    ];
    if(s.waistDays)lanes.push(lane(rows,'waist','腰围','厘米',s.waistDays));
    if(rows.some(r=>r.nutrition))lanes.push(lane(rows,'kcal','能量','千卡',s.intakeDays));
    const dates = rows.map(r => {
      const text = Number(r.date.slice(8));
      const summary=esc(describe(r));
      const status=r.task?.status;
      const shortStatus={done:'✓',active:'◐',planned:'○',skipped:'–'}[status];
      return `<button type="button" data-at-day="${r.date}" role="radio" aria-label="${summary}"
        title="${summary}"><span class="at-state" data-at-status="${status||''}" aria-hidden="true">
        <span>${symbols[status]||'·'}</span><span>${shortStatus||'·'}</span></span>
        <span class="at-tick" aria-hidden="true">${text}</span></button>`;
    }).join('');
    return `<section class="at-graph" aria-label="按日对照">
      <div class="at-grid" style="--at-days:${days}">
        <div class="at-labels" aria-hidden="true">${lanes.map(l=>l.label).join('')}<small>训练任务</small><small>日期</small></div>
        <div class="at-scroll"><div class="at-track" data-at-count="${days}">
          <div aria-hidden="true">${lanes.map(l=>l.line).join('')}</div>
          <div class="at-picks" role="radiogroup" aria-label="按左右方向键查看各日记录">${dates}</div>
        </div></div>
        <div class="at-scales" aria-hidden="true">${lanes.map(l=>l.scale).join('')}</div>
      </div>
      <div class="at-key"><span>实际</span><span>${rows.some(r=>r.nutrition?.planCount)?'待完成或预留':'待完成'}</span><span>零值</span><span>空白未记录</span>${rows.some(r=>r.unknownSets)?'<span>？缺负重</span>':''}
      ${rows.some(r=>r.nutrition?.mealCount&&!r.nutrition.completeByNutrient.kcal)?'<span>浅色为已知小计，？待补能量</span>':''}
      ${days===28 ? '<span class="at-scroll-hint">左右滑动查看更多</span><span class="at-symbols">✓ 完成　◐ 进行　○ 待练　– 跳过</span>' : ''}</div>
    </section>`;
  }

  function prescription(row) {
    const labels = {weight:'公斤', reps:'次', durationSeconds:'秒', rest:'秒', effort:'级'};
    return Object.entries(row.targets || {}).filter(([key])=>Object.hasOwn(labels,key)).map(([key,v]) =>
      (key==='rest' ? '休息 ' : key==='effort' ? '强度 ' : '')+range(v)+' '+labels[key]).join(' · ');
  }
  function setInfo(row) {
    const phase = row.phase==='warmup' ? '热身' : row.phase==='mobility' ? '活动度' :
      row.setRole==='top' ? '顶单' : row.setRole==='backoff' ? '回退' : '正式';
    const dose = row.measure==='reps' ?
      (row.weight==null ? '负重未知' : unit(row.weight,'公斤'))+' × '+
        (row.perSide?'每侧 ':row.side==='left'?'左侧 ':row.side==='right'?'右侧 ':'')+unit(row.failed?0:row.reps,'次') :
      [row.durationSeconds!=null && unit(row.durationSeconds,'秒'),row.distanceMeters!=null && unit(row.distanceMeters,'米'),
       row.minutes!=null && unit(row.minutes,'分钟')].filter(Boolean).join(' · ') || '活动记录';
    const progress = row.failed ? '未成功' : row.sets>1 ? `${row.completedSets}/${row.sets} 组` :
      row.completedSets ? '已完成' : '待完成';
    return {phase,dose,progress:row.failedReps?(row.failed?'':progress+' · ')+'未完成 '+unit(row.failedReps,'次'):progress};
  }
  function timing(row,ctx) {
    // The local squat editor retains durations only. Do not derive absolute
    // timestamps, identify a video file or request an external analysis.
    if (!row.completedSets || !row.hasTiming) return '';
    const source=ctx.state.workouts.find(r=>r.id===row.id && r.date===selection.date &&
      r.completedSets===1 && r.reps===row.reps && !r.failed);
    const timing=source?.videoTiming;
    if (!timing?.segments?.length) return '';
    const phases=[['descent','下蹲'],['hold','停顿'],['ascent','起身']];
    return `<details class="at-timing"><summary>${timing.source==='video'?'视频节奏':'手动节奏'} · ${row.reps} 次</summary>
      <ol>${timing.segments.map(rep=>'<li>'+phases.map(([key,title])=>
        title+' '+(Number.isFinite(rep[key])?unit(rep[key],'秒'):'—')).join(' · ')+'</li>').join('')}</ol></details>`;
  }
  function comparison(row,ctx) {
    const ref=row.previous, target=prescription(row);
    const details = [
      row.effort!=null && '强度 '+range(row.effortMax==null ? [row.effort] : [row.effort,row.effortMax])+' 级',
      row.reserve!=null && '余 '+unit(row.reserve,'次'),
      row.rest!=null && '休息 '+unit(row.rest,'秒')
    ].filter(Boolean).join(' · ');
    const delta = !ref ? '' : !ref.delta ? '持平' : (ref.delta>0 ? '+' : '')+unit(ref.delta,'公斤');
    const message = ref
      ? button('compare', `上次同次数 · ${dateText(ref.date,true)}　${unit(ref.weight,'公斤')}　<b>${delta}</b> ›`)
      : row.measure==='reps' && row.phase==='work' && !row.failed && row.completedSets && row.weight!=null
        ? '<p>没有可比的同次数记录</p>' : '';
    return (target?'<p>目标　'+target+'</p>':'')+(details?'<p>'+details+'</p>':'')+message+timing(row,ctx);
  }
  function moveControls(item, move, record,ctx) {
    if (!move) return '<p class="at-empty">当天没有训练组次</p>';
    const choices = item.moves.map((m,i) =>
      `<option value="${i}" ${m===move?'selected':''}>${i+1}. ${esc(m.name)}</option>`).join('');
    const sets = move.rows.map(r => {
      const {phase,dose,progress}=setInfo(r);
      const key=r.index==null ? '' : r.index+' ';
      return `<button type="button" class="at-row" data-at-record="${r.id}" aria-pressed="${selected(r===record)}">
        <span>${key}${phase}</span><b>${dose}</b><span>${progress}</span></button>`;
    }).join('');
    const annotation=move.videoReps!=null ? '视频中 '+unit(move.videoReps,'次') : move.videos+' 段视频';
    const note=move.videos
      ? `<p class="at-video">${annotation} · 日记已完成 ${move.completedSets} 组${move.inferred?' · 同日匹配，组序待核对':''}</p>` : '';
    return `<div class="at-move">
        <select aria-label="切换训练动作" data-at-move>${choices}</select>
        ${button('workout','编辑动作')}</div>
      <div class="at-sets" role="group" aria-label="查看组次详情">${sets}</div>
      <div class="at-compare" aria-live="polite">${comparison(record,ctx)}</div>${note}`;
  }

  function detail(item, move, record, data,ctx) {
    const task = item.task ? status(item) : '';
    const total = item.totalSets == null ? '—' : `${item.completedSets} / ${item.totalSets} 组`;
    const facts = [['完成 / 安排',total],['正式组量',volume(item)],
      ['睡眠',item.sleep==null ? '—' : unit(item.sleep,'小时')],
      ['体重',item.weight==null ? '—' : unit(item.weight,'公斤')]];
    if(item.waist!=null)facts.push(['腰围',unit(item.waist,'厘米')]);
    const extra = [item.formalSets!=null && '正式 '+unit(item.formalSets,'组'),
      item.failedSets>0 && unit(item.failedSets,'组')+'未成功',
      item.unknownSets>0 && unit(item.unknownSets,'组')+'缺负重',
      item.sleepQuality!=null && '睡眠质量 '+unit(item.sleepQuality,'级'),
      item.fatigue!=null && '疲劳 '+unit(item.fatigue,'级'),
      item.completedWorkouts!=null && '运动记录 '+unit(item.completedWorkouts,'次')].filter(Boolean);
    const review = move?.videos ? '视频分析 '+move.videos : move?.reviewCount ? '动作分析 '+move.reviewCount : '当日分析 '+item.reviewCount;
    return `<div class="at-date">
      ${button('prev','‹','aria-label="前一天"'+(item.date===data.start?' disabled':''))}
      <h3>${dateText(item.date,true)}</h3>${button('next','›','aria-label="后一天"'+(item.date===data.end?' disabled':''))}
      <span>${task}</span></div>
      <div class="at-facts" aria-live="polite">${facts.map(([k,v])=>`<div><small>${k}</small><strong>${v}</strong></div>`).join('')}</div>
      ${item.nutrition?button('food',`<span>${food(item)}</span><b>查餐食 ›</b>`):''}
      ${extra.length ? `<p class="at-extra">${extra.join(' · ')}</p>` : ''}
      ${moveControls(item,move,record,ctx)}
      <div class="at-actions">
        ${button('metric',item.metricId ? '编辑身体记录' : '补身体记录')}
        ${button('diary','训练日记')}
        ${record?.completedSets&&!record.failed&&record.phase==='work'&&record.measure==='reps'&&record.weight!=null
          ? button('share','分享这一组') : ''}
        ${item.reviewCount>0 && data.mode==='personal' ? button('review', review, move?.inferred?'title="同日匹配，请在分析中核对关联"':'') : ''}
      </div>`;
  }

  function mount(root,ctx) {
    const anchor = root.querySelector('.fx-page .fx-head');
    if (!anchor || root.querySelector('.at-card')) return;
    const card = document.createElement('section');
    card.className='fx-card at-card';
    card.setAttribute('aria-label','训练与恢复');
    anchor.after(card);
    const today=ctx.state.today;
    if (selection?.mode!==ctx.mode || selection?.today!==today) {
      selection = {mode:ctx.mode, today, days:7, end:today, date:today, id:null};
    }
    const view=selection;
    const live=()=>card.isConnected && ctx.isCurrent?.()!==false && selection===view;
    let data, item, move, record, ticket=0;
    const find=selector=>card.querySelector(selector);
    function restoreVisibility() {
      if (!live() || !data) return;
      reveal(find('.at-scroll'),find('[data-at-day][aria-checked=true]'),true);
    }
    // The desktop view fits all 28 dates. Keep the chosen day visible when
    // shrinking into a scrollable mobile grid, without retaining detached cards.
    const watcher=new ResizeObserver(([entry])=>{
      if (!entry.target.isConnected) watcher.disconnect();
      else restoreVisibility();
    });
    watcher.observe(card);
    function reveal(container, node, horizontal=false) {
      if (!container || !node) return;
      const outer=container.getBoundingClientRect(), inner=node.getBoundingClientRect();
      if (horizontal) {
        if (inner.left<outer.left || inner.right>outer.right) container.scrollLeft += inner.left-(outer.left+outer.width/2)+inner.width/2;
      } else if (inner.top<outer.top || inner.bottom>outer.bottom) container.scrollTop += inner.top-outer.top;
    }
    function choose(date,id,focus) {
      item=data.rows.find(r=>r.date===date) || data.rows.at(-1);
      move=item.moves.find(m=>m.rows.some(r=>r.id===id)) || item.moves[0];
      const successful = r => !r.failed && r.completedSets && r.phase==='work';
      record=move?.rows.find(r=>r.id===id) || move?.rows.find(r=>successful(r) && r.previous)
        || move?.rows.find(successful) || move?.rows[0];
      view.date=item.date;
      view.id=record?.id ?? null;
      for (const b of card.querySelectorAll('[data-at-day]')) {
        const checked=b.dataset.atDay===item.date;
        b.setAttribute('aria-checked',selected(checked));
        b.tabIndex=checked?0:-1;
      }
      find('.at-detail').innerHTML=detail(item,move,record,data,ctx);
      const day=find('[data-at-day][aria-checked=true]');
      find('[data-at-op=today]').disabled=item.date===today;
      const active=find('[data-at-record][aria-pressed=true]');
      reveal(find('.at-scroll'),day,true);
      reveal(find('.at-sets'),active);
      if (focus) {
        const next=find(focus);
        (next && !next.disabled ? next : day).focus({preventScroll:true});
      }
    }
    function selectSet(id,focus) {
      record=move.rows.find(r=>r.id===id);
      view.id=id;
      for (const b of card.querySelectorAll('[data-at-record]')) {
        b.setAttribute('aria-pressed',selected(Number(b.dataset.atRecord)===id));
      }
      find('.at-compare').innerHTML=comparison(record,ctx);
      const current=find('[data-at-record][aria-pressed=true]');
      reveal(find('.at-sets'),current);
      if (focus) current.focus({preventScroll:true});
    }
    async function load(end,days,date=end,id=null,focus) {
      const turn=++ticket;
      card.setAttribute('aria-busy','true');
      if (!data) card.innerHTML='<p role="status">正在读取训练与恢复…</p>';
      try {
        const response=await ctx.api('activity-trends?days='+days+'&date='+encodeURIComponent(end));
        if (!live() || turn!==ticket) return;
        if (response.mode!==ctx.mode || response.end!==end || response.days!==days || response.rows.length!==days ||
            response.rows.some((r,i)=>r.date!==offset(end,i+1-days))) throw Error();
        data=response;
        Object.assign(view,{end,days});
        card.innerHTML=head(data,today)+`<div class="at-main">${chart(data)}
          <div class="at-detail" aria-label="所选日记录"></div></div>
          <details class="at-method"><summary>如何计算</summary>
          <p>安排取当天训练清单的总组数，包含直接记入的实绩，不代表最初计划。手动勾选任务不会增加完成组数，失败尝试不计入安排或完成。</p>
          <p>正式组量只计算已完成的正式计次组，按负重 × 次数 × 组数相加，按侧动作计双侧。缺负重时只列已知小计，不画总量。对比采用此前最近一天同动作、同次数、同组别、同侧别的最高已知负重。</p>
          <p>各行独立刻度，天数为有该项记录的天数。睡眠按有时长记录的天数求平均。体重、腰围按记录日期展示，未记录测量时段。空白表示缺少相应数据。</p>
          <p>能量按实吃记录显示。只有确认记完且能量完整的日期参与日均。预留另用斜纹显示，不计入摄入。</p></details>`;
        choose(date,id,focus);
      } catch {
        if (live() && turn===ticket) {
          data=null;
          card.innerHTML='<p role="alert">暂时无法读取训练与恢复。</p>'+button('retry','重新读取');
          find('button').onclick=()=>load(end,days,date,id,focus);
        }
      } finally {
        if (live() && turn===ticket) card.removeAttribute('aria-busy');
      }
    }
    const activeDate='[data-at-day][aria-checked=true]';
    const earliest=days=>offset('1900-01-01',days-1);
    card.addEventListener('submit',e=>{
      if (!e.target.matches('.at-calendar')) return;
      e.preventDefault();
      if (!data || !live() || !e.target.reportValidity()) return;
      const date=find('[data-at-calendar]').value;
      load(date<earliest(view.days)?earliest(view.days):date,view.days,date,null,activeDate);
    });
    card.addEventListener('change',e=>{
      if (data && live() && e.target.matches('[data-at-move]')) {
        const next=item.moves[Number(e.target.value)];
        const best=next.rows.find(r=>r.previous) || next.rows.find(r=>r.phase==='work' && r.completedSets);
        choose(item.date,(best||next.rows[0]).id,'[data-at-move]');
      }
    });
    card.addEventListener('keydown',e=>{
      if (!data || !live()) return;
      const set=e.target.matches('[data-at-record]');
      if (!set && !e.target.matches('[data-at-day]')) return;
      const rows=set ? move.rows : data.rows;
      const i=rows.indexOf(set?record:item);
      const index={ArrowLeft:i-1,ArrowRight:i+1,ArrowUp:i-1,ArrowDown:i+1,Home:0,End:rows.length-1}[e.key];
      if (typeof index!=='number') return;
      e.preventDefault();
      const entry=rows[index];
      if (entry) set ? selectSet(entry.id,true) : choose(entry.date,null,activeDate);
    });
    card.addEventListener('click',async e=>{
      const b=e.target.closest('button');
      if (!data || !live() || !b || b.disabled) return;
      const op=b.dataset.atOp;
      if (b.dataset.atDay) return choose(b.dataset.atDay,null,activeDate);
      if (b.dataset.atRecord) return selectSet(Number(b.dataset.atRecord),false);
      if (op==='share') {
        const ref=record.previous, entry=ctx.state.exercises.find(v=>v.id===move.exerciseId);
        // Explicitly project the selected numeric observation and a catalog
        // name. No task titles, user-entered names, notes, media or row IDs.
        return window.ByTimeShare.compare(ctx,{
          date:item.date,mode:data.mode,exerciseId:move.exerciseId,name:entry&&!entry.custom?entry.name:'自定义动作',
          weight:record.weight,reps:record.reps,perSide:record.perSide,
          previous:ref?{date:ref.date,weight:ref.weight,delta:ref.delta}:null
        });
      }
      if (op==='calendar') {
        const form=find('.at-calendar');
        form.hidden=!form.hidden;
        b.setAttribute('aria-expanded',selected(!form.hidden));
        if (!form.hidden) find('[data-at-calendar]').focus();
      }
      if (op==='prev' || op==='next') return choose(offset(item.date,op==='prev'?-1:1),null,'[data-at-op='+op+']');
      if (op==='span') {
        const days=Number(b.dataset.atSpan);
        // Keep the chosen day in the narrowed window, including older measurements.
        const fittingEnd=offset(item.date,days-1);
        const end=view.end<earliest(days)?earliest(days):view.end>fittingEnd?fittingEnd:view.end;
        return load(end,days,item.date,view.id,'[data-at-span="'+days+'"]');
      }
      if (op==='earlier' || op==='later' || op==='today') {
        const candidate=offset(view.end,op==='earlier' ? -view.days : view.days);
        const end=op==='today'||candidate>today ? today : candidate<earliest(view.days) ? earliest(view.days) : candidate;
        return load(end,view.days,end,null,'[data-at-op='+op+']');
      }
      if (op==='compare' && record.previous) {
        const ref=record.previous;
        if (ref.date>=data.start) return choose(ref.date,ref.id,activeDate);
        const end=ref.date<earliest(view.days) ? earliest(view.days) : ref.date;
        return load(end,view.days,ref.date,ref.id,activeDate);
      }
      if (op==='diary') {
        window.ByTimeTraining.selectDate(ctx,item.date);
        return ctx.navigate('training');
      }
      if(op==='food'){
        window.ByTimeNutrition.selectDate(ctx,item.date,'details',{days:view.days,end:view.end});
        return ctx.navigate('nutrition');
      }
      if (op==='review' && ctx.mode==='personal') {
        const ids=move?.reviewCount ? move.rows.map(r=>r.id).join(',') : '';
        window.ByTimeReviews.open(ctx,item.date,'work',ids);
        findReviewDialog()?.addEventListener('close',()=>{
          if (live()) load(view.end,view.days,view.date,view.id,'[data-at-op=review]');
        },{once:true});
      }
      if (op==='workout' || op==='metric') {
        const training=op==='workout', id=training?record.id:item.metricId;
        const list=training?ctx.state.workouts:ctx.state.metrics;
        const existing=list.find(r=>r.date===item.date && r.id===id && (!training || r.exerciseId===move.exerciseId));
        let stale=id!=null && !existing;
        if (!training) {
          // The shared metric editor uses the state snapshot from page load.
          // Avoid opening a stale copy after a same-day update in another window.
          const when=item.date, turn=ticket;
          b.disabled=true;
          try {
            const {items}=await ctx.api('metrics?date='+encodeURIComponent(when));
            if (!live() || !b.isConnected || ticket!==turn || item.date!==when) return;
            const old=list.find(r=>r.date===when);
            const same=(left,right)=>left==null || right==null ? left===right :
              [...new Set([...Object.keys(left),...Object.keys(right)])].every(key =>
                key==='metricVersion' || key==='metricIdentity' || left[key]===right[key]);
            stale ||= id==null && !!old || !same(items[0],old);
          } catch {
            if (live()) ctx.toast('无法核对当天记录，请重新打开分析页。');
            return;
          } finally {
            b.disabled=false;
          }
        }
        if (stale) {
          ctx.toast('当天记录已更新，请重新选择。');
          return ctx.refresh().catch(()=>ctx.toast('请重新打开分析页。'));
        }
        if (!training && id==null) return window.ByTimeFeatures.open('metrics',{...ctx,entryDate:item.date});
        window.ByTimeFeatures.open(training?'edit-workout':'edit-metric',ctx,id);
      }
    });
    const back=view.backToFood;
    delete view.backToFood;
    load(view.end,view.days,view.date,view.id,back?'[data-at-op=food]':null).then(()=>{
      if(back&&live())find('[data-at-op=food]')?.scrollIntoView({block:'center'});
    });
  }
  function focusNutrition(ctx,date,days,end){
    const id=selection?.mode===ctx.mode&&selection.date===date?selection.id:null;
    selection={mode:ctx.mode,today:ctx.state.today,date,id,end,days,backToFood:true};
    ctx.navigate('insights');
  }
  const findReviewDialog=()=>document.querySelector('dialog.rv-reading[open]');
  window.ByTimeActivityTrends=Object.freeze({mount,focusNutrition});
})();
