(() => {
  'use strict';

  const escape = value => String(value ?? '').replace(/[&<>"']/g, char =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[char]);
  const format = value => Number(value).toLocaleString('zh-CN', {maximumFractionDigits:2});
  const dayLabel = value => value.replace(/^(\d{4})-(\d{2})-(\d{2})$/, (_, year, month, day) =>
    year + '年' + Number(month) + '月' + Number(day) + '日');
  const dayShort = value => dayLabel(value).replace(/^\d{4}年/, '');
  const unit = (value, label) => value == null ? null : format(value) + ' ' + label;
  const line = values => values.filter(Boolean).join(' · ');
  const button = (text, selector, variant='secondary') =>
    '<button type="button" class="fx-btn fx-' + variant + '" ' + selector + '>' + text + '</button>';

  function prescription(row) {
    return line([unit(row.sets, '组'), unit(row.distanceMeters, '米／组'),
      row.durationSeconds!=null?unit(row.durationSeconds, '秒／组'):row.measure==='activity'?'':unit(row.reps, '次／组'),
      row.durationSeconds == null && row.weight>0 ? unit(row.weight, '公斤') : null,
      row.sets>1&&row.rest?'休 '+unit(row.rest,'秒'):null]);
  }

  function metrics(items) {
    return '<dl class="nt-metrics">' + items.map(([name, value, measure]) =>
      '<div><dt>' + name + '</dt><dd>' + unit(value, measure) + '</dd></div>').join('') + '</dl>';
  }

  function evidence(readiness, context) {
    const labels = {soreness:'肌肉酸痛', motivation:'训练意愿', fatigue:'当天疲劳'};
    const {sessions, sleep, signals} = readiness.evidence;
    const byDay = new Map();
    const exercisesByDate = new Map(context.recentSessions.map(row => [row.date, row.exercises]));
    const add = (date, items) => {
      const recorded = items.filter(([, value]) => value != null);
      if (recorded.length) byDay.set(date, [...(byDay.get(date) || []), ...recorded]);
    };
    for (const row of sessions) {
      add(row.date, [['完成组数', row.completedSets, '组'], ['训练强度', row.effort, '级'], ['训练疲劳', row.fatigue, '级']]);
    }
    for (const row of sleep) {
      add(row.date, [['睡眠', row.hours, '小时'], ['睡眠质量', row.quality, '级']]);
    }
    for (const row of signals) {
      if (Object.hasOwn(labels, row.kind)) add(row.date, [[labels[row.kind], row.value, '级']]);
    }
    const dates = [...byDay.keys()].sort().reverse();
    const warnings = readiness.status==='cautious'?'':readiness.reasons.map(reason => '<li>' + escape(reason) + '</li>').join('');
    const headline = readiness.status === 'cautious' ? '近期恢复需留意' :
      readiness.status === 'unknown' ? '恢复记录不足' : '按现有记录安排';
    const summary = [
      ['最近一次完成', sessions[0]?.completedSets, '组'],
      ['平均睡眠', readiness.avgSleepHours, '小时'],
      ['平均训练强度', readiness.avgEffort, '级'],
      ['当天疲劳', readiness.latestBodyFatigue, '级'],
      ['肌肉酸痛', readiness.latestSoreness, '级'],
      ['训练意愿', readiness.latestMotivation, '级'],
      ['平均睡眠质量', readiness.avgSleepQuality, '级'],
      ['平均训练疲劳', readiness.avgWorkoutFatigue, '级']
    ].filter(([, value]) => value != null).slice(0, 3);
    const history = dates.map(date => {
      const exercises = exercisesByDate.get(date);
      return '<li><time datetime="' + escape(date) + '" title="' + escape(dayLabel(date)) + '">'
        + escape(dayShort(date)) + '</time><div>' + metrics(byDay.get(date))
        + (exercises?.length ? '<p class="nt-exercises">' + escape(exercises.join('、')) + '</p>' : '') + '</div></li>';
    }).join('');
    const goal = context.goal ? line([context.goal.name, context.goal.specialtyExerciseName]) : '尚未设置';
    return '<section class="nt-evidence" data-next-training-evidence><div class="nt-section-head"><h3>近期训练与目标</h3>'
      + '<span class="nt-readiness" data-status="' + escape(readiness.status) + '">' + headline + '</span></div>'
      + '<p class="nt-goal">训练目标 <strong>' + escape(goal) + '</strong></p>'
      + (summary.length ? '<div class="nt-overview">' + metrics(summary) + '</div>' : '<p class="fx-note">暂无近期训练或恢复记录</p>')
      + (warnings ? '<ul class="nt-reasons">' + warnings + '</ul>' : '')
      + (history ? '<details class="nt-history-detail"><summary>查看 ' + format(dates.length) + ' 天的训练与恢复记录</summary>'
        + '<ul class="nt-history">' + history + '</ul></details>' : '') + '</section>';
  }

  function option(row) {
    const facts = [];
    if (row.planned) facts.push(['原定', line([prescription(row.planned), window.ByTimeTrainingImport.targetLabel(row)])]);
    const stage=row.planned&&(row.setRole||row.planned.phase==='warmup')?
      window.ByTimeTrainingImport.phaseLabel({...row.planned,setRole:row.setRole}):'';
    if (row.actual) facts.push(['上次', dayShort(row.actual.date) + ' · ' + prescription(row.actual)]);
    const choices = row.canApply ? '<label class="nt-choice"><input type="checkbox" value="' + escape(row.key)
      + '" aria-label="选用' + escape(row.name) + '建议" data-next-training-choose> 选用</label>' : '<span class="nt-unchanged">沿用已安排</span>';
    return '<li data-next-training-item><div class="nt-item-head">'+window.ByTimeExerciseMotion.icon(row)+'<div class="nt-option-main"><h4>' + escape(line([row.name,stage]))
      + '</h4><p class="nt-prescription">' + escape(prescription({...row.proposal,rest:null})+' · 休 '+unit(row.restSeconds,'秒')) + '</p></div>' + choices + '</div>'
      + (facts.length || row.reasons.length ? '<details class="nt-option-detail"><summary>依据与上次记录</summary>'
        + (facts.length ? '<dl class="nt-comparison">' + facts.map(([title, value]) => '<div><dt>' + title + '</dt><dd>'
          + escape(value) + '</dd></div>').join('') + '</dl>' : '')
        + (row.reasons.length ? '<p class="fx-note">' + escape(row.reasons.join(' ')) + '</p>' : '') + '</details>' : '') + '</li>';
  }

  // Preserve each group as one movement in the read-only calendar preview.
  // Adjustable proposals keep individual checkboxes and server-issued identifiers.
  function calendarGroup(group) {
    const first=group[0], entries=[];
    for(const row of group){
      const item={...row.proposal,setRole:row.setRole,targets:row.targets};
      const key=JSON.stringify(item);
      if(entries.at(-1)?.key===key)entries.at(-1).item.sets+=item.sets;
      else entries.push({key,item});
    }
    const phases=['warmup','work','mobility'].map(phase=>{
      const count=group.reduce((sum,r)=>sum+((r.proposal.phase||'work')===phase?r.proposal.sets:0),0);
      return count?window.ByTimeTrainingImport.phaseLabel({phase})+' '+count+' 组':'';
    });
    const details=entries.map(({item})=>'<p class="nt-prescription">'+escape(line([
      window.ByTimeTrainingImport.phaseLabel(item),window.ByTimeTrainingImport.rowDescription(item,'plan')]))+'</p>').join('');
    const past=first.actual||group.find(row=>row.actual)?.actual;
    return '<li data-next-training-item><div class="nt-item-head">'+window.ByTimeExerciseMotion.icon(first)
      +'<div class="nt-option-main"><h4>'+escape(first.name)+'</h4><p class="nt-prescription">'+escape(line(phases))+'</p></div>'
      +'<span class="nt-unchanged">沿用已安排</span></div><details class="nt-option-detail"><summary>查看组次和目标</summary>'
      +details+(past?'<p class="fx-note">上次 · '+escape(dayShort(past.date)+' · '+prescription(past))+'</p>':'')
      +'<p class="fx-note">'+escape([...new Set(group.flatMap(r=>r.reasons))].join(' '))+'</p></details></li>';
  }

  function optionList(items) {
    const groups=[];
    for(const item of items){
      const previous=groups.at(-1)?.at(-1);
      if(item.setGroup!=null&&previous?.setGroup===item.setGroup&&previous.exerciseId===item.exerciseId&&
         !item.canApply&&!previous.canApply)groups.at(-1).push(item);
      else groups.push([item]);
    }
    return groups.map(group=>group.length>1?calendarGroup(group):option(group[0])).join('');
  }

  function conditions(options) {
    const parts = options.map(({id, name}) => '<label><input type="checkbox" name="part" value="' + escape(id)
      + '"><span>' + escape(name) + '</span></label>').join('');
    return '<section class="nt-today"><div class="nt-section-head"><h3>训练条件</h3><span>选填</span></div>'
      + '<form class="nt-form" data-next-training-form novalidate>'
      + '<div class="fx-tabs nt-mode" role="group" aria-label="输入方式">'
      + '<button type="button" class="is-selected" aria-pressed="true" data-next-training-mode="form">快捷填写</button>'
      + '<button type="button" aria-pressed="false" data-next-training-mode="text">文字描述</button></div>'
      + '<div class="nt-inputs" data-nt-inputs="form"><fieldset class="nt-parts"><legend>目标部位</legend>'
      + '<div>' + parts + '</div></fieldset>'
      + '<div class="nt-numbers"><label class="fx-field"><span>疲劳程度（1 至 10）</span>'
      + '<input type="number" name="fatigue" inputmode="numeric" min="1" max="10" step="1" placeholder="按近期记录"></label>'
      + '<label class="fx-field"><span>可用时间（分钟）</span>'
      + '<input type="number" name="minutes" inputmode="numeric" min="5" max="180" step="1" placeholder="不限"></label></div>'
      + '<div class="nt-shortcuts">'+[['minutes',[30,45,60],'分钟'],['fatigue',[3,5,8],'级']].map(([k,values,unit])=>'<div>'+values.map(v=>button(v+unit,`data-set-condition="${k}" value="${v}"`)).join('')+'</div>').join('')+'</div></div>'
      + '<div class="nt-inputs" data-nt-inputs="text" hidden><label class="fx-field"><span>训练要求</span>'
      + '<textarea name="description" rows="3" maxlength="300" placeholder="例如：今天练胸和背，疲劳 4 分，有 40 分钟"></textarea></label></div>'
      + '<p class="nt-form-note fx-note" data-next-training-message role="status" tabindex="-1"></p><div class="nt-actions">'
      + '<button type="button" class="fx-btn fx-secondary" data-next-training-parse hidden>识别并填入</button>'
      + '<button type="submit" class="fx-btn fx-primary" data-next-training-generate>生成训练计划</button></div></form></section>';
  }

  function resultMarkup(draft, available) {
    const parts = [...new Set(draft.items.map(row=>row.parts?.[0]).filter(Boolean))].join(' · ');
    const estimate = draft.estimatedMinutes == null ? '' : '约 '+unit(draft.estimatedMinutes,'分钟');
    const risk = draft.readiness.status==='cautious' ? '<p class="nt-warning">'+escape(draft.readiness.reasons.join(' '))+'</p>' : '';
    const reasons = [draft.scheduleNote,...draft.sessionReasons].filter(Boolean).join(' ').replace(/\d{4}-\d{2}-\d{2}/g,dayShort);
    const custom = draft.preferences.parts.length || draft.preferences.minutes || draft.preferences.fatigue;
    const start = draft.canStart ? button((draft.inProgress?'继续训练':'开始训练')+(custom||available?' · 已保存计划':''),'data-nt-start','primary') : '';
    return `<section class="nt-result"><header class="nt-session"><div><h3 class="nt-session-title">${escape(parts||'训练安排')}</h3>
      <p class="fx-note nt-session-meta">${escape(line([dayShort(draft.date),estimate,available?'待选草案':'日历计划']))}</p></div>
      ${button(window.btIcon('adjust',16)+'调整','data-nt-adjust')}</header>${risk}
      ${draft.items.length?'<ul class="nt-options">'+optionList(draft.items)+'</ul>':'<p class="fx-note">当前条件下没有可安排的动作。</p>'+button('检查训练设置','data-action="training-planner"')}
      <footer class="nt-actions">${available?button('保存所选计划','data-next-training-apply disabled',start?'secondary':'primary'):''}${start}</footer>
      <details class="nt-more"><summary data-nt-info>${window.btIcon('info',16)} 推荐依据与恢复记录</summary>
      <p class="fx-note">${escape(reasons)}</p>${window.ByTimeTrainingPlanner.methodCard(draft.method||draft.methodReference)}${evidence(draft.readiness,draft.context)}</details></section>`;
  }

  async function open(ctx) {
    const modal = window.ByTimeFeatures.layer('下一练', '训练计划', '<div data-next-training-host><p class="fx-note" role="status">正在读取近期记录…</p></div>');
    modal.dialog.classList.add('nt-dialog');
    const host = modal.body.querySelector('[data-next-training-host]');
    const post = (path, body) => ctx.api('next-training/' + path, {method:'POST', body:JSON.stringify(body)});

    function display(data) {
      host.innerHTML = '<div data-next-training-ready><div data-next-training-result></div>'
        + '<details class="nt-settings"><summary>时长、疲劳与部位</summary>'+conditions(data.partOptions)+'</details></div>';
      const form = host.querySelector('[data-next-training-form]');
      const result = host.querySelector('[data-next-training-result]');
      const notice = form.querySelector('[data-next-training-message]');
      const parse = form.querySelector('[data-next-training-parse]');
      const generate = form.querySelector('[data-next-training-generate]');
      const parts = [...form.querySelectorAll('[name="part"]')];
      const {fatigue, minutes, description} = form.elements;
      const tabs = [...form.querySelectorAll('[data-next-training-mode]')];
      if(data.preferences.minutes)minutes.value=data.preferences.minutes;
      let inputMode = 'form';
      let busy = false;

      function switchMode(mode) {
        inputMode = mode;
        for (const tab of tabs) {
          const active = tab.dataset.nextTrainingMode === mode;
          tab.classList.toggle('is-selected', active);
          tab.setAttribute('aria-pressed', String(active));
        }
        for (const panel of form.querySelectorAll('[data-nt-inputs]')) panel.hidden = panel.dataset.ntInputs !== mode;
        parse.hidden = mode !== 'text';
        generate.hidden = mode !== 'form';
        notice.textContent = '';
      }

      function setBusy(value) {
        busy = value;
        for (const control of form.elements) control.disabled = value;
      }

      function showDraft(draft) {
        result.innerHTML = resultMarkup(draft, draft.items.some(row => row.canApply));
        const start=result.querySelector('[data-nt-start]');
        if(start)start.onclick=()=>{if(!busy)window.ByTimeFocus.open(ctx)};
        const settings=host.querySelector('.nt-settings');
        settings.open=false;
        result.querySelector('[data-nt-adjust]').onclick=()=>{settings.open=true;settings.querySelector('summary').focus();settings.scrollIntoView({block:'start'})};
        const apply = result.querySelector('[data-next-training-apply]');
        if (!apply) return;
        const choices = [...result.querySelectorAll('[data-next-training-choose]')];
        const requestId = crypto.randomUUID();
        const selected = () => choices.filter(input => input.checked).map(input => input.value);
        result.onchange = () => { apply.disabled = busy || !selected().length; };
        apply.onclick = async () => {
          const items = selected();
          if (busy || !items.length) return;
          setBusy(true);
          for (const control of [...choices, apply]) control.disabled = true;
          modal.error('');
          try {
            await post('apply', {confirm:true, token:draft.token, preferences:draft.preferences, items, requestId});
            modal.finish();
            await ctx.refresh();
            ctx.toast?.('已保存 ' + format(items.length) + ' 项训练安排。');
          } catch (error) {
            if (host.isConnected) {
              modal.error(error.message);
              for (const control of [...choices, apply]) control.disabled = false;
            }
          } finally {
            setBusy(false);
          }
        };
      }

      for (const tab of tabs) tab.onclick = () => switchMode(tab.dataset.nextTrainingMode);
      for(const shortcut of form.querySelectorAll('[data-set-condition]'))shortcut.onclick=()=>{
        const field=form.elements[shortcut.dataset.setCondition];field.value=shortcut.value;
        field.dispatchEvent(new Event('input',{bubbles:true}));field.focus();
      };
      form.oninput = () => {
        result.replaceChildren();
        notice.textContent = '';
      };
      parse.onclick = async () => {
        const text = description.value.trim();
        if (busy) return;
        if (!text) {
          notice.textContent = '请先填写今天的训练想法。';
          description.focus();
          return;
        }
        setBusy(true);
        modal.error('');
        try {
          const {preferences, unparsed} = await post('parse', {text});
          if (!host.isConnected) return;
          if (!preferences.parts.length && preferences.fatigue == null && preferences.minutes == null) {
            notice.textContent = '没找到可用的训练条件，可以修改文字或切换为快捷填写。';
            return;
          }
          for (const part of parts) part.checked = preferences.parts.includes(part.value);
          fatigue.value = preferences.fatigue ?? '';
          minutes.value = preferences.minutes ?? '';
          result.replaceChildren();
          switchMode('form');
          notice.textContent = unparsed ? '已填入识别到的条件，仍有部分文字未识别。请核对。' : '已填入，可修改后生成计划。';
        } catch (error) {
          if (host.isConnected) notice.textContent = error.message;
        } finally {
          setBusy(false);
          if (host.isConnected && inputMode === 'form') notice.focus();
        }
      };
      form.onsubmit = async event => {
        event.preventDefault();
        if (busy || inputMode !== 'form') return;
        modal.error('');
        const invalid = !fatigue.validity.valid ? fatigue : !minutes.validity.valid ? minutes : null;
        if (invalid) {
          notice.textContent = invalid === fatigue ? '疲劳程度请填 1 至 10 的整数。' : '可用时间请填 5 至 180 分钟的整数。';
          invalid.focus();
          return;
        }
        const preferences = {parts:parts.filter(part => part.checked).map(part => part.value),
          fatigue:fatigue.value === '' ? null : fatigue.valueAsNumber, minutes:minutes.value === '' ? null : minutes.valueAsNumber};
        result.replaceChildren();
        notice.textContent = '正在生成训练草案…';
        setBusy(true);
        try {
          const draft = await post('preview', {preferences});
          if (host.isConnected) {
            showDraft(draft);
            notice.textContent = '';
            const heading = result.querySelector('h3');
            heading.tabIndex = -1;
            heading.focus();
          }
        } catch (error) {
          if (host.isConnected) notice.textContent = error.message;
        } finally {
          setBusy(false);
        }
      };
      showDraft(data);
    }

    async function load() {
      modal.error('');
      host.textContent = '正在读取近期记录…';
      try {
        const schedule=ctx.state.schedule;
        const data = schedule?.defaultDuration||schedule?.customDuration&&ctx.state.agenda.exercise
          ?await post('preview',{preferences:{minutes:schedule.minutes}}):await ctx.api('next-training');
        if (host.isConnected) display(data);
      } catch (error) {
        if (host.isConnected) {
          host.innerHTML = button('重新读取', 'data-next-training-reload');
          host.querySelector('button').onclick = load;
          modal.error(error.message);
        }
      }
    }

    await load();
  }

  window.ByTimeNextTraining = Object.freeze({open});
})();
