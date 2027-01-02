(() => {
  'use strict';

  const phaseNames = {work: '正式', warmup: '热身', mobility: '活动度'};
  const measureNames = {reps: '次数', seconds: '计时', activity: '活动'};
  const numbers = {
    weight: ['负重（公斤）', 0, 1200, .01], reps: ['次数', 1, 500, 1],
    failedReps: ['未完成次数（另计）', 1, 500, 1],
    durationSeconds: ['时长（秒）', .01, 86400, .01], distanceMeters: ['距离（米）', .01, 200000, .01],
    rest: ['组间休息（秒）', 0, 3600, 1], minutes: ['训练时长（分钟）', 0, 1440, .01],
    effort: ['主观强度（一级至十级）', 1, 10, .1], effortMax: ['强度上限（选填）', 1, 10, .1], reserve: ['剩余次数', 0, 10, 1], fatigue: ['疲劳程度（一级至十级）', 1, 10, 1],
  };
  const maxSets = 100;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[c]);
  const icon = (name, size = 16) => window.btIcon?.(name, size) ?? '';
  const shortDate = value => value?.replace(/^\d{4}-(\d\d)-(\d\d)$/, (_, m, d) => Number(m) + '月' + Number(d) + '日');
  const option = (value, label, selected) => `<option value="${escape(value)}"${value === selected ? ' selected' : ''}>${escape(label)}</option>`;
  const choices = (values, selected) => Object.entries(values).map(([value, label]) => option(value, label, selected)).join('');
  const toggle = (field, checked, label, disabled = false) =>
    `<input type="checkbox" name="${field}" data-set-field="${field}" aria-label="${escape(label)}"${checked ? ' checked' : ''}${disabled ? ' disabled' : ''}>`;

  function numeric(key, row, ordinal, required = false, disabled = false) {
    const [label, min, max, step] = numbers[key];
    return `<input type="number" name="${key}" data-set-field="${key}" aria-label="第 ${ordinal} 组${label}" ` +
      `value="${escape(row[key])}" min="${min}" max="${max}" step="${step}" inputmode="${step === 1 ? 'numeric' : 'decimal'}"` +
      (key==='weight' ? ' placeholder="未填"' : '') + (required ? ' required' : '') + (disabled ? ' disabled' : '') + '>';
  }

  function rowMarkup(row, index, details, allowRemove, isPlan, mixed) {
    const ordinal = index + 1;
    const measure = row.measure ?? 'reps';
    const quantity = measure === 'activity' ? '<span class="workout-set-blank" aria-hidden="true">—</span>' :
      numeric(measure === 'seconds' ? 'durationSeconds' : 'reps', row, ordinal, true) +
        (mixed ? `<small aria-hidden="true">${measure === 'seconds' ? '秒' : '次'}</small>` : '');
    const phase = phaseNames[row.phase] ? row.phase : 'work';
    const label = text => '第 ' + ordinal + ' 组' + text;
    const field = (title, markup, wide = false) => `<label class="fx-field${wide ? ' fx-wide' : ''}"><span>${title}</span>${markup}</label>`;
    const optional = ['distanceMeters', ...(measure === 'seconds' ? [] : ['durationSeconds']), 'rest', 'minutes', 'effort', 'effortMax', 'reserve', 'fatigue'];
    return `<article class="workout-set-row" data-workout-set="${index}">
      <div class="workout-set-grid workout-set-line">
        <span class="workout-set-number" aria-label="第 ${ordinal} 组">${ordinal}</span>
        <span class="workout-set-phase-control"><select class="workout-set-phase" data-set-field="phaseOverride" data-set-phase="${phase}" name="phaseOverride" aria-label="${label('训练阶段')}">
          ${option('', phaseNames[phase] + ' · 自动', row.phaseOverride ?? '')}${choices(phaseNames, row.phaseOverride)}
        </select></span>
        ${numeric('weight', row, ordinal)}
        <div class="workout-set-quantity">${quantity}</div>
        <label class="workout-set-check" title="${row.failed ? '尝试未完成' : '完成此组'}">${toggle('done', row.done, label('已完成'), isPlan || row.failed)}</label>
        <button type="button" class="fx-iconbtn" data-set-more aria-expanded="${details}" aria-label="${label('更多设置')}" title="更多设置">${icon('chevron', 14)}</button>
        <button type="button" class="fx-iconbtn" data-set-remove aria-label="${label('删除')}" title="删除此组"${allowRemove ? '' : ' disabled'}><span aria-hidden="true">×</span></button>
      </div>
      ${row.targets||row.setRole?`<p class="fx-note" data-set-target>${escape([row.setRole?window.ByTimeTrainingImport.phaseLabel(row):'原定',window.ByTimeTrainingImport.targetLabel(row)].filter(Boolean).join(' · '))}</p>`:''}
      <div class="workout-set-extra" data-set-extra${details ? '' : ' hidden'}>
        <div class="fx-fieldgrid">
          ${field('计量方式', `<select name="measure" data-set-field="measure" aria-label="${label('计量方式')}">${choices(measureNames, measure)}</select>`)}
          ${optional.map(key => field(numbers[key][0], numeric(key, row, ordinal))).join('')}
          ${measure==='reps'?field('单侧动作',`<select name="side" data-set-field="side" aria-label="${label('单侧动作')}">${choices({'':'不分左右',left:'仅左侧',right:'仅右侧'},row.side)}</select>`):''}
          ${!isPlan&&measure==='reps'?field(numbers.failedReps[0],numeric('failedReps',row,ordinal)):''}
          ${field('疼痛或不适', `<input name="pain" data-set-field="pain" type="text" aria-label="${label('疼痛或不适')}" maxlength="240" value="${escape(row.pain)}">`)}
          ${field('备注', `<textarea name="notes" data-set-field="notes" aria-label="${label('备注')}" rows="2" maxlength="500">${escape(row.notes)}</textarea>`, true)}
        </div>
        <div class="workout-set-flags">
          <label>${toggle('perSide', row.perSide, label('每侧分别完成'))} 每侧分别完成</label>
          ${isPlan ? '' : `<label>${toggle('failed', row.failed, label('本次尝试未完成'))} 本次尝试未完成</label>`}
        </div>
      </div>
    </article>`;
  }

  function open(ctx, exercise, kind = 'record', old = null) {
    const plan = kind === 'plan';
    const observed = !plan && !old && Number.isInteger(ctx.observedReps) && Boolean(ctx.videoSource);
    let exerciseId = exercise.id;
    const date = old?.date || ctx.entryDate || ctx.state.today;
    const title = old ? '编辑训练' : plan ? '添加训练计划' : '记录训练';
    const picture = action => window.ByTimeExerciseMotion?.player(action) || '';
    const exerciseLabel = old ? '<select class="workout-sets-exercise" name="exerciseId" aria-label="训练动作">' +
      ctx.state.exercises.map(action => option(action.id, action.name, exerciseId)).join('') + '</select>' : `<b>${escape(exercise.name)}</b>`;
    const ui = window.ByTimeFeatures.layer(title, '', `<form class="workout-sets-form" novalidate>
      <div class="workout-sets-context">
        <div class="workout-sets-action"><span data-set-motion>${picture(exercise)}</span><div>${exerciseLabel}<span data-set-source role="status"></span></div></div>
        <label class="fx-field workout-sets-date"><span>日期</span><input type="date" name="date" required value="${escape(date)}"></label>
      </div>
      <div class="workout-sets-sheet" data-set-sheet hidden>
        <div class="workout-set-grid workout-set-heading" aria-hidden="true"><span>组</span><span>阶段</span><span>公斤</span><span data-set-unit>次数</span><span>完成</span></div>
        <div data-set-list></div>
      </div>
      ${observed?'<label class="br-next"><input type="checkbox" data-confirm-observed required>已核对这一组。没填的重量保留为未知。</label>':''}
      <button type="button" class="fx-btn fx-secondary workout-set-add" data-set-add hidden>${icon('plus')} 添加一组</button>
      <div class="workout-sets-footer">
        <span data-set-tally aria-live="polite"></span>
        <button type="button" class="fx-btn fx-secondary" data-set-retry hidden>重新读取</button>
        <button type="submit" class="fx-btn fx-primary" data-set-save data-bt-save disabled>${icon('check')} ${old ? '保存修改' : plan ? '保存计划' : '保存训练'}</button>
      </div>
    </form>`);
    ui.dialog.dataset.workoutSets = '';
    ui.dialog.classList.add('workout-sets-dialog');
    const form = ui.body.querySelector('form');
    const dateInput = form.elements.date;
    const list = form.querySelector('[data-set-list]');
    const sheet = form.querySelector('[data-set-sheet]');
    const add = form.querySelector('[data-set-add]');
    const save = form.querySelector('[data-set-save]');
    const retry = form.querySelector('[data-set-retry]');
    const sourceText = form.querySelector('[data-set-source]');
    const tally = form.querySelector('[data-set-tally]');
    const expanded = new Set();
    let rows = [], revision = '', editVersion = '', queryVersion = 0, phaseVersion = 0, phaseTimer, saving = false;
    let retryBody, retryId;

    function updateTally() {
      const finished = rows.filter(row => row.done && !row.failed).length;
      tally.textContent = rows.length ? `${rows.length} 组${plan ? '' : ` · 完成 ${finished}`}` : '';
      add.disabled = observed || rows.length >= maxSets;
    }

    function render(focusIndex = undefined, focusField = undefined) {
      const units = new Set(rows.map(row => row.measure));
      form.querySelector('[data-set-unit]').textContent = units.size === 1 && units.has('seconds') ? '秒' :
        units.size === 1 && units.has('reps') ? '次数' : '数量';
      list.innerHTML = rows.map((row, index) => rowMarkup(row, index, expanded.has(row), rows.length > 1, plan, units.size > 1)).join('');
      updateTally();
      if (focusIndex !== undefined) {
        const controls = list.children[focusIndex];
        (controls?.querySelector(focusField) ?? add).focus({preventScroll: true});
      }
    }

    function classify() {
      const version = ++phaseVersion;
      clearTimeout(phaseTimer);
      const valid = rows.length && rows.every(row => Number.isFinite(Number(row.weight)));
      if (!valid) return;
      phaseTimer = setTimeout(async () => {
        const payload = rows.map(({phaseOverride, measure, weight, failed}) => ({phaseOverride, measure, weight: Number(weight ?? 0), weightUnknown:weight==='' && measure==='reps', failed: Boolean(failed)}));
        try {
          const result = await ctx.api('workout-sets/classify', {method: 'POST', body: JSON.stringify({rows: payload})});
          if (!ui.dialog.isConnected || version !== phaseVersion || result.phases.length !== rows.length) return;
          for (const [index, phase] of result.phases.entries()) {
            rows[index].phase = phase;
            const select = list.children[index].querySelector('[data-set-phase]');
            select.options[0].textContent = phaseNames[phase] + ' · 自动';
            select.dataset.setPhase = phase;
          }
        } catch { /* Saving runs the same local classification. */ }
      }, 140);
    }

    async function load(keepRows = false) {
      const version = ++queryVersion;
      ++phaseVersion;
      clearTimeout(phaseTimer);
      revision = '';
      save.disabled = true;
      retry.hidden = true;
      const preserve = keepRows && rows.length;
      sheet.hidden = add.hidden = !preserve;
      if(observed){dateInput.readOnly=true;form.querySelector('[data-confirm-observed]').checked=false;}
      ui.error('');
      if (!dateInput.reportValidity()) return;
      sourceText.textContent = '读取记录中';
      const query = new URLSearchParams({exerciseId, date: dateInput.value, kind});
      if (old?.id != null) query.set('editId', old.id);
      try {
        const data = await ctx.api('workout-sets?' + query);
        if (!ui.dialog.isConnected || version !== queryVersion) return;
        if (old && editVersion && data.editVersion !== editVersion) {
          sourceText.textContent = '记录已更新';
          ui.error('原记录已变化，请关闭窗口并重新核对。');
          return;
        }
        if (old) editVersion = data.editVersion;
        if (!preserve) {
          expanded.clear();
          rows = data.rows.map(row => ({...row, weight:row.weightUnknown?'':row.weight, measure: row.measure || 'reps', phaseOverride: row.phaseOverride ?? null}));
        }
        revision = data.revision;
        sourceText.textContent = {plan: '当天计划', history: `上次记录${data.sourceDate ? ' · ' + shortDate(data.sourceDate) : ''}`, record: '已有记录'}[data.source] || '';
        if (Number.isInteger(ctx.observedReps) && !plan && !old && dateInput.value === date &&
            ctx.observedReps > 0 && ctx.observedReps <= 40 && !preserve) {
          if (data.hasSameDay || data.source === 'plan' || data.source === 'record') {
            // A plan could have appeared since opening the video. Never check it off.
            sourceText.textContent = '视频可见 ' + ctx.observedReps + ' 次';
            ui.error('当天已有同一动作，请返回训练页核对对应组。');
            return;
          } else {
            rows=[{weight:'',reps:ctx.observedReps,measure:'reps',phase:'work',phaseOverride:'work',done:true,failed:false}];
            sourceText.textContent='视频可见次数 · 未知负重可留空，徒手填零';
          }
        }
        sheet.hidden = false;add.hidden=observed;
        render();
        if (preserve) classify();
        save.disabled = false;
      } catch (error) {
        if (!ui.dialog.isConnected || version !== queryVersion) return;
        sourceText.textContent = '';
        ui.error(error.message);
        retry.hidden = false;
      }
    }

    dateInput.addEventListener('change', () => load(Boolean(old)));
    form.elements.exerciseId?.addEventListener('change', event => {
      exerciseId = Number(event.target.value);
      if (exerciseId !== old?.exerciseId) {
        for (const row of rows) {
          delete row.targets;
          delete row.setRole;
        }
      }
      form.querySelector('[data-set-motion]').innerHTML = picture(ctx.state.exercises.find(action => action.id === exerciseId));
      load(true);
    });
    retry.addEventListener('click', () => load(Boolean(old)));
    add.addEventListener('click', () => {
      if (!revision || rows.length >= maxSets) return;
      const previous = rows.at(-1) || {};
      const {measure = 'reps', weight = 0, reps = 8, durationSeconds, distanceMeters, rest, perSide} = previous;
      rows.push({measure, weight, reps, durationSeconds, distanceMeters, rest, perSide, side:previous.side, phase: previous.phase || 'work', phaseOverride: null, done: !plan, failed: false});
      render(rows.length - 1, '[data-set-field=weight]');
      classify();
    });

    form.addEventListener('click', event => {
      const player = event.target.closest('[data-bt-motion-player]');
      if (player) window.ByTimeExerciseMotion?.play(player);
      const control = event.target.closest('[data-set-more], [data-set-remove]');
      if (!control || saving) return;
      const card = control.closest('[data-workout-set]');
      const index = Number(card.dataset.workoutSet);
      const row = rows[index];
      if (control.hasAttribute('data-set-remove')) {
        if (rows.length < 2) return;
        expanded.delete(row);
        rows.splice(index, 1);
        render(Math.min(index, rows.length - 1), '[data-set-remove]:not(:disabled)');
        classify();
      } else {
        if (!expanded.delete(row)) expanded.add(row);
        const open = expanded.has(row);
        control.setAttribute('aria-expanded', String(open));
        card.querySelector('[data-set-extra]').hidden = !open;
      }
    });

    form.addEventListener('input', event => {
      const field = event.target;
      const key = field.dataset.setField;
      if (!key || saving) return;
      if(observed)form.querySelector('[data-confirm-observed]').checked=false;
      const index = Number(field.closest('[data-workout-set]').dataset.workoutSet);
      const row = rows[index];
      row[key] = field.type === 'checkbox' ? field.checked : (key === 'phaseOverride' ? field.value || null : field.value);
      if (key === 'failed' && row.failed) row.done = false;
      if(key==='measure'&&row.measure!=='reps'){row.failedReps=null;row.side=null}
      if(key==='side'&&row.side){row.perSide=false;field.closest('[data-workout-set]').querySelector('[data-set-field=perSide]').checked=false}
      if(key==='perSide'&&row.perSide){
        row.side=null;
        const side=field.closest('[data-workout-set]').querySelector('[data-set-field=side]');
        if(side)side.value='';
      }
      if (key === 'measure' || key === 'failed') render(index, `[data-set-field=${key}]`);
      else if (key === 'done') updateTally();
      if (['weight', 'phaseOverride', 'measure', 'failed'].includes(key)) classify();
    });

    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (saving || !revision || !rows.length) return;
      const invalid = [...form.elements].find(control => control.willValidate && !control.validity.valid);
      if (invalid) {
        const card = invalid.closest('[data-workout-set]');
        if (card?.querySelector('[data-set-extra]').contains(invalid)) {
          expanded.add(rows[Number(card.dataset.workoutSet)]);
          card.querySelector('[data-set-more]').setAttribute('aria-expanded', 'true');
          card.querySelector('[data-set-extra]').hidden = false;
        }
        invalid.reportValidity();
        return;
      }
      ui.error('');
      const payload = {date: dateInput.value, exerciseId, kind, revision, rows: rows.map(row => {
        const {id, phaseOverride, measure, perSide, done, failed, pain, notes} = row;
        const details = {id, phaseOverride, measure, perSide: Boolean(perSide), done: !plan && Boolean(done), failed: !plan && Boolean(failed), pain: pain || '', notes: notes || ''};
        for (const key of Object.keys(numbers)) details[key] = row[key] == null || row[key] === '' ? null : Number(row[key]);
        details.side=measure==='reps'&&row.side||null;
        if(plan||measure!=='reps')details.failedReps=null;
        details.reps = measure === 'reps' ? details.reps ?? 1 : 1;
        // A blank is not a measurement. Re-entering 0 explicitly records no load.
        if (measure==='reps' && details.weight===null) details.weightUnknown=true;
        details.weight ??= 0;
        if (!old || old.exerciseId === exerciseId) {
          if (row.targets) details.targets = row.targets;
          if (row.setRole && (!phaseOverride || phaseOverride === 'work')) details.setRole = row.setRole;
        }
        return details;
      })};
      if (old?.id != null) payload.editId = old.id;
      if(observed)payload.videoSource={...ctx.videoSource,confirm:true};
      const signature = JSON.stringify(payload);
      if (signature !== retryBody) {
        retryBody = signature;
        retryId = crypto.randomUUID();
      }
      payload.requestId = retryId;
      saving = save.disabled = add.disabled = dateInput.disabled = true;
      if (form.elements.exerciseId) form.elements.exerciseId.disabled = true;
      const controls = [...list.querySelectorAll('button, input, select, textarea')].filter(control => !control.disabled);
      controls.forEach(control => { control.disabled = true; });
      try {
        await ctx.api('workout-sets', {method: 'POST', body: JSON.stringify(payload)});
        ui.finish();
        try { await ctx.refresh(); ctx.toast?.(plan ? '训练计划已保存' : '训练已保存'); }
        catch { ctx.toast?.('已保存，请刷新查看。'); }
      } catch (error) {
        if (ui.dialog.isConnected) ui.error(error.message);
      } finally {
        controls.forEach(control => { control.disabled = false; });
        if (form.elements.exerciseId) form.elements.exerciseId.disabled = false;
        saving = save.disabled = dateInput.disabled = false;
        updateTally();
      }
    });

    ui.dialog.addEventListener('close', () => clearTimeout(phaseTimer));
    load();
  }

  window.ByTimeWorkoutSets = Object.freeze({open});
})();
