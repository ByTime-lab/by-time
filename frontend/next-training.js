(() => {
  'use strict';

  const escape = value => String(value ?? '').replace(/[&<>"']/g, char =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[char]);
  const format = value => Number(value).toLocaleString('zh-CN', {maximumFractionDigits:2});
  const dayLabel = value => value.replace(/^(\d{4})-(\d{2})-(\d{2})$/, (_, year, month, day) =>
    year + '年' + Number(month) + '月' + Number(day) + '日');
  const unit = (value, label) => value == null ? null : format(value) + ' ' + label;
  const line = values => values.filter(Boolean).join(' · ');
  const button = (text, selector, variant='secondary') =>
    '<button type="button" class="fx-btn fx-' + variant + '" ' + selector + '>' + text + '</button>';

  function prescription(row) {
    return line([unit(row.sets, '组'), row.durationSeconds == null ? unit(row.reps, '次／组') : unit(row.durationSeconds, '秒／组'),
      row.durationSeconds == null ? unit(row.weight, '公斤') : null]);
  }

  function evidence(readiness, available) {
    const labels = {soreness:'肌肉酸痛', motivation:'训练意愿', fatigue:'当天疲劳'};
    const reasons = readiness.reasons.map(reason => '<li>' + escape(reason) + '</li>').join('');
    const details = [
      ...readiness.evidence.sessions.map(row => [row.date, '实际完成 ' + unit(row.completedSets, '组'),
        row.effort == null ? null : '主观强度 ' + unit(row.effort, '级'),
        row.fatigue == null ? null : '主观疲劳 ' + unit(row.fatigue, '级')]),
      ...readiness.evidence.sleep.map(row => [row.date, row.hours == null ? null : '睡眠 ' + unit(row.hours, '小时'),
        row.quality == null ? null : '睡眠质量 ' + unit(row.quality, '级')]),
      ...readiness.evidence.signals.map(row => [row.date, labels[row.kind] + ' ' + unit(row.value, '级')])
    ].sort((left, right) => right[0].localeCompare(left[0]));
    const rows = details.map(([date, ...names]) => '<li><b>' + dayLabel(date) + '</b><span>' + escape(line(names)) + '</span></li>').join('');
    const headline = reasons ? available ? '这次建议减量' : '近期恢复记录' : readiness.status === 'unknown' ? '还缺训练感受或睡眠数据' : '按现有记录安排';
    return '<section class="nt-evidence" data-next-training-evidence><h3>' + headline + '</h3>'
      + (reasons ? '<ul class="nt-reasons">' + reasons + '</ul>' : '')
      + (rows ? '<details class="fx-details"' + (reasons ? ' open' : '') + '><summary>查看对应的训练与恢复记录</summary>'
        + '<ul class="nt-history">' + rows + '</ul></details>'
        : '<p class="fx-note">实际记录会用于之后的草案。</p>') + '</section>';
  }

  function option(row) {
    const facts = [['原定计划', row.planned ? prescription(row.planned) : '尚未安排'],
      ['上次实际', row.actual ? dayLabel(row.actual.date) + ' · ' + prescription(row.actual) : '近期没有这个动作的完成记录'],
      ['这次建议', prescription(row.proposal)]];
    const choices = row.canApply ? '<label class="nt-choice"><input type="checkbox" value="' + escape(row.key)
      + '" aria-label="选用' + escape(row.name) + '建议" data-next-training-choose> 选用这项建议</label>' : '<span class="nt-unchanged">沿用已安排</span>';
    return '<li data-next-training-item><div class="nt-item-head"><h4>' + escape(row.name) + '</h4>' + choices + '</div>'
      + '<dl class="nt-comparison">' + facts.map(([title, value]) => '<div><dt>' + title + '</dt><dd>' + escape(value) + '</dd></div>').join('')
      + '</dl><p class="fx-note">' + escape(row.reasons.join(' ')) + '</p></li>';
  }

  async function open(ctx) {
    const modal = window.ByTimeFeatures.layer('下一练', '训练与恢复', '<div data-next-training-host aria-live="polite"><p class="fx-note">正在读取训练草案…</p></div>');
    modal.dialog.classList.add('nt-dialog');
    const host = modal.body.querySelector('[data-next-training-host]');
    let sending = false;

    async function load() {
      modal.error('');
      host.textContent = '正在读取训练草案…';
      try {
        const draft = await ctx.api('next-training');
        if (!host.isConnected) return;
        const available = draft.items.some(row => row.canApply);
        host.innerHTML = '<div data-next-training-ready><h3 class="nt-session-title">' + dayLabel(draft.date) + '的训练</h3>'
          + (draft.scheduleNote ? '<p class="fx-note">' + escape(draft.scheduleNote.replace(/\d{4}-\d{2}-\d{2}/g, dayLabel)) + '</p>' : '')
          + evidence(draft.readiness, available)
          + (draft.items.length ? '<h3 class="nt-session-title">本次安排</h3><ul class="nt-options">' + draft.items.map(option).join('') + '</ul>'
            : '<p class="fx-note">还没有可用的训练草案。可以先选择目标、每周训练天数和可用器材。</p>'
              + button('检查训练设置', 'data-action="training-planner"'))
          + '<footer class="nt-actions">' + button('重新读取', 'data-next-training-reload')
          + (available ? button('保存选中的训练安排', 'data-next-training-apply disabled', 'primary') : '') + '</footer></div>';
        host.querySelector('[data-next-training-reload]').onclick = load;
        const apply = host.querySelector('[data-next-training-apply]');
        if (!apply) return;
        const all = [...host.querySelectorAll('[data-next-training-choose]')];
        const requestId = crypto.randomUUID();
        const selected = () => all.filter(input => input.checked).map(input => input.value);
        host.onchange = () => { apply.disabled = sending || !selected().length; };
        apply.onclick = async () => {
          if (sending || !selected().length) return;
          sending = true;
          const items = selected();
          host.querySelectorAll('button,input').forEach(control => { control.disabled = true; });
          modal.error('');
          try {
            await ctx.api('next-training/apply', {method:'POST', body:JSON.stringify({confirm:true, token:draft.token, items, requestId})});
            modal.finish();
            await ctx.refresh();
            ctx.toast?.('已保存 ' + format(items.length) + ' 项训练安排。');
          } catch (error) {
            if (!host.isConnected) return;
            modal.error(error.message);
            host.querySelectorAll('button,input').forEach(control => { control.disabled = false; });
          } finally {
            sending = false;
          }
        };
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
