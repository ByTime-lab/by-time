(() => {
  'use strict';

  const $ = (root, selector) => root.querySelector(selector);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[character]));
  const fmt = value => Number(value).toLocaleString('zh-CN', {maximumFractionDigits: 2});
  const dayLabel = date => Number(date.slice(5, 7)) + '月' + Number(date.slice(8, 10)) + '日';
  const timeLabel = date => Number(date.slice(0, 4)) + '年' + dayLabel(date);
  const source = {manual: '手动实测', 'training-estimate': '训练估算', 'training-time': '训练计时'};
  const programs = {strength: '日常力量记录', hyrox: '混合体能赛', combine: '安德玛体测'};
  const sourceLinks = {
    hyrox: 'https://maintain.hyrox.com/rulebooks/HYROX_RulebookSingles_EN.pdf',
    combine: 'https://combine.underarmour.co.jp/'
  };
  const dimensionStatus = {
    empty:'待测量', baseline:'已建立基线', improving:'表现提升', declining:'表现回落', stable:'表现持平', mixed:'有升有降'
  };
  const metricStatus = {empty:'待测量', baseline:'已建立基线', improved:'提升', stable:'持平', declined:'回落'};
  const glyphs = {strength:'barbell', power:'spark', 'speed-agility':'trend', aerobic:'heart', 'loaded-endurance':'medal', 'reaction-coordination':'insights'};
  const divisionLabels = {men:'男子组',women:'女子组'};
  const referenceClasses = {men:83,women:63};
  let activeDimension;
  const selections = {};
  const boardSelections = {};

  function readClassPreference(key) {
    try {
      const saved = JSON.parse(localStorage.getItem(key));
      if (saved && Object.hasOwn(divisionLabels,saved.division) && Number.isFinite(saved.weightClassKg) &&
          typeof saved.weightClassOpen === 'boolean') return saved;
    } catch { /* Browser storage may be unavailable. */ }
    return null;
  }

  function weightClassLabel(board) {
    return board.weightClassOpen ? '超过 ' + fmt(board.weightClassKg) + ' 公斤' : fmt(board.weightClassKg) + ' 公斤级';
  }

  function liftingBoard(boards, suggestion) {
    const division = suggestion?.division || 'men';
    const inDivision = boards.filter(row => row.division === division).sort((a,b) =>
      a.weightClassKg - b.weightClassKg || Number(a.weightClassOpen) - Number(b.weightClassOpen));
    const weightClass = suggestion?.weightClassKg ?? referenceClasses[division];
    return inDivision.find(row => row.weightClassKg === weightClass && row.weightClassOpen === !!suggestion?.weightClassOpen) || inDivision[0] || boards[0];
  }

  function info(item) {
    const value = item.latest;
    if (!value) return '<span class="pf-unmeasured">还没有测量</span>';
    const comparison = value.ratio != null ? ' · 体重的 ' + fmt(value.ratio) + ' 倍'
      : item.loadLabel ? value.loadKg ? ' · ' + fmt(value.loadKg) + ' 公斤负重' : ' · 负重未填' : '';
    return '<div class="pf-value"><strong>' + fmt(value.value) + '</strong> <small>' + esc(item.unit) + '</small></div>' +
      '<span class="pf-meta">' + source[value.source] + comparison + '</span>';
  }

  function chart(item) {
    const history = item.trendHistory ?? item.history;
    if (!history.length) return '<p class="pf-blank">记录一次实测或符合距离、次数和负重条件的训练，即可查看趋势。</p>';
    const times = history.map(point => Date.parse(point.date + 'T00:00:00Z'));
    const values = history.map(point => point.value);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = Math.max(max - min, Math.max(max * .02, .1));
    const mid = (min + max) / 2;
    const positions = history.map((_, i) => [times[0] === times.at(-1) ? 280 : 12 + 536 * (times[i] - times[0]) / (times.at(-1) - times[0]),
      52 - 70 * (values[i] - mid) / span]);
    const description = item.title + '，共 ' + history.length + ' 个记录日，范围 ' + fmt(min) + ' 至 ' + fmt(max) + ' ' + item.unit;
    const comparison = item.trendDelta;
    const trend = comparison == null ? '' : '<span class="pf-meta">比上次 ' + (comparison > 0 ? '+' : '') + fmt(comparison) + ' ' + esc(item.unit) + '</span>';
    return '<div class="pf-chart-head"><strong>个人趋势</strong><div>' + trend +
      (item.trendBest ? '<span>同条件最佳 ' + fmt(item.trendBest.value) + ' ' + esc(item.unit) + '</span>' : '') + '</div></div>' +
      '<svg class="pf-chart" viewBox="0 0 560 105" role="img" aria-label="' + esc(description) + '">' +
      '<path d="M12 16h536m-536 36h536m-536 36h536" class="pf-chart-guide"/>' +
      (positions.length > 1 ? '<polyline points="' + positions.map(point => point.join(',')).join(' ') + '" class="pf-chart-line"/>' : '') +
      positions.map(([x,y], index) => '<circle cx="' + x + '" cy="' + y + '" r="4" class="pf-chart-point' +
        (history[index].source === 'manual' ? ' pf-chart-manual' : '') + '"><title>' +
        esc(timeLabel(history[index].date) + ' · ' + fmt(history[index].value) + ' ' + item.unit + ' · ' + source[history[index].source]) +
        '</title></circle>').join('') + '</svg>' +
      '<div class="pf-chart-axis"><span>' + dayLabel(history[0].date) + '</span><span>' +
      (history.length > 1 ? dayLabel(history.at(-1).date) : '') + '</span></div>' +
      '<p class="pf-note">空心点为手动实测，实心点为训练数据。</p>';
  }

  function dimensionTile(dimension) {
    const {id,title,status,measured,total} = dimension;
    const icon = window.btIcon?.(glyphs[id] || 'chart',18) || '';
    return '<button type="button" class="pf-ability" data-pf-dimension="' + esc(id) + '" aria-pressed="' + (id === activeDimension) + '">' +
      '<span class="pf-ability-name">' + icon + '<strong>' + esc(title) + '</strong></span>' +
      '<span class="pf-pill" data-pf-status="' + esc(status) + '">' + esc(dimensionStatus[status]) + '</span>' +
      '<span class="pf-coverage"><span aria-hidden="true"><i style="width:' + Math.round(measured / total * 100) + '%"></i></span>' +
      '<small>' + measured + '／' + total + ' 项有记录</small></span></button>';
  }

  function personalLift(item, board, context, override) {
    const automatic = context.automatic;
    const measured = context.measured[item.key];
    const weight = context.bodyWeight == null ? '' : fmt(context.bodyWeight) + ' 公斤（' + timeLabel(context.bodyWeightDate) + '）';
    const missing = [!context.division ? '档案性别' : '', !weight ? '体重记录' : ''].filter(Boolean).join('和');
    const classText = automatic ? (override?'已手动选择。按':'按') + '最近记录体重 ' + weight + ' 对应 ' +
      divisionLabels[automatic.division] + ' ' + weightClassLabel(automatic) + '。' :
      missing ? '缺少' + missing + '，可手动选择量级。' : '暂无对应量级公开参考，可手动切换。';
    const gap = measured?.boardId === board.id ? measured.gapKg : null;
    const gapText = gap === 0 ? '与本级榜首参考相同' : gap > 0 ? '距本级榜首参考 ' + fmt(gap) + ' 公斤' :
      gap < 0 ? '高于本级榜首参考 ' + fmt(-gap) + ' 公斤' : automatic ? '切回自己的量级可看差距' : '有自动匹配量级后可比较';
    return '<div class="pf-lift-context"><p class="pf-note">' + esc(classText) + '</p>' +
      (override?'<button type="button" class="pf-board-jump" data-pf-class-reset>恢复自动选级</button>':'') + '</div>' +
      '<section class="pf-my-lift" aria-label="我的单次实测"><div><strong>我的单次实测</strong>' +
      (measured?'<div><b>' + fmt(measured.value) + '</b> 公斤 <span class="pf-note">' + timeLabel(measured.date) + '</span></div>' :
        '<p class="pf-note">暂无实测成绩，可通过「记录这一项」添加。</p>') + '</div>' +
      (measured?'<p class="pf-lift-gap" data-pf-lift-gap>' + esc(gapText) + '</p>':'') +
      '<p class="pf-note pf-lift-rule">公开成绩仅作参考，参赛量级以正式称重为准。</p></section>';
  }

  function publicBoard(item, boards, context, override) {
    const heading = '<header class="pf-board-head"><h4>公开成绩榜</h4><span>' + (item.smaller?'用时越短越靠前':'成绩越高越靠前') + '</span></header>';
    if (!boards.length) return '<section class="pf-board" aria-label="公开成绩榜">' + heading +
      '<p class="pf-blank">该项目暂无可核验的同口径公开成绩。</p></section>';
    const hasClasses = boards.every(row => row.division && row.weightClassKg != null);
    const option = (value,label,selected) => '<option value="' + esc(value) + '"' + (value === selected ? ' selected' : '') + '>' + esc(label) + '</option>';
    let board, selector = '';
    if (hasClasses) {
      const divisions = [...new Set(boards.map(row => row.division))];
      board = liftingBoard(boards,override || context.automatic || {division:context.division});
      const classes = boards.filter(row => row.division === board.division).sort((a,b) =>
        a.weightClassKg - b.weightClassKg || Number(a.weightClassOpen) - Number(b.weightClassOpen));
      selector = '<div class="pf-board-filters"><label class="fx-field pf-board-select"><span>比赛组别</span><select data-pf-division="' + esc(item.key) + '">' +
        divisions.map(division => option(division,divisionLabels[division],board.division)).join('') +
        '</select></label><label class="fx-field pf-board-select"><span>体重量级</span><select data-pf-weight-class="' + esc(item.key) + '">' +
        classes.map(row => option(row.id,weightClassLabel(row),board.id)).join('') + '</select></label></div>';
    } else {
      board = boards.find(row => row.id === boardSelections[item.key]) || boards[0];
      boardSelections[item.key] = board.id;
      if (boards.length > 1) selector = '<label class="fx-field pf-board-select"><span>赛事与组别</span><select data-pf-board="' + esc(item.key) + '">' +
        boards.map(row => option(row.id,row.cohort,board.id)).join('') + '</select></label>';
    }
    const rows = board.entries.map(row => '<li><span class="pf-rank">第 ' + row.rank + ' 名</span><b>' + fmt(row.value) +
      ' <small>' + esc(board.unit) + '</small></b></li>').join('');
    return '<section class="pf-board" aria-label="公开成绩榜" tabindex="-1">' + heading + selector +
      '<div class="pf-board-intro"><div><strong>' + esc(board.title) + '</strong><p>' + esc(board.cohort) + ' · ' + esc(board.protocol) + '</p></div>' +
      '<div class="pf-board-best"><span>榜首成绩</span><b>' + fmt(board.topValue) + ' <small>' + esc(board.unit) + '</small></b></div></div>' +
      (hasClasses ? personalLift(item,board,context,override) : '') +
      '<ol class="pf-rank-list" aria-label="榜单成绩">' + rows + '</ol><p class="pf-note">' +
      esc(board.source.name) + ' · <a href="' + esc(board.source.url) + '" target="_blank" rel="noopener noreferrer">查看原始成绩名单</a> · ' +
      esc(timeLabel(board.source.date)) + '</p></section>';
  }

  function historyMarkup(records, all) {
    if (!records.length) return '<p class="pf-blank">还没有手动测量记录。</p>';
    return '<div class="pf-history">' + records.map(row => {
      const spec = all.find(item => item.key === row.metric);
      return '<article><div><strong>' + esc(spec.title) + '</strong>' +
        '<small>' + timeLabel(row.date) + (row.loadKg ? ' · ' + fmt(row.loadKg) + ' 公斤负重' : '') + '</small>' +
        (row.note ? '<p>' + esc(row.note) + '</p>' : '') + '</div><b>' + fmt(row.value) + ' ' + esc(spec.unit) + '</b>' +
        '<button type="button" class="fx-btn fx-secondary" data-pf-edit="' + row.id + '">编辑</button></article>';
    }).join('') + '</div>';
  }

  function mount(root, ctx) {
    const header = $(root, '.fx-page .fx-head');
    if (!header) return;
    const shell = document.createElement('section');
    shell.className = 'fx-card pf-shell';
    shell.setAttribute('aria-label','运动能力');
    header.after(shell);
    shell.innerHTML = '<p class="pf-blank" role="status">正在读取体能记录…</p>';
    const preferenceKey = 'bytime-lifting-class-' + ctx.mode;
    let override = readClassPreference(preferenceKey);
    let data, all, sequence = 0;

    function selectClass(board) {
      override = board ? {division:board.division,weightClassKg:board.weightClassKg,weightClassOpen:board.weightClassOpen} : null;
      try {
        if (override) localStorage.setItem(preferenceKey,JSON.stringify(override));
        else localStorage.removeItem(preferenceKey);
      } catch { /* Selection stays active in this view. */ }
    }

    function draw() {
      const dimensions = data.dimensions;
      const dimension = dimensions.find(row => row.id === activeDimension) || dimensions.find(row => row.measured) || dimensions[0];
      activeDimension = dimension.id;
      const group = dimension.metrics;
      const picked = group.find(item => item.key === selections[activeDimension]) || group.find(item => item.latest) || group[0];
      selections[activeDimension] = picked.key;
      const tracked = dimensions.filter(row => row.measured).length;
      const rule = sourceLinks[picked.benchmarkProgram];
      const comparisonSummary = dimension.comparable ? [[dimension.improved,'提升'],[dimension.stable,'持平'],[dimension.declined,'回落']]
        .filter(([count])=>count>0).map(([count,label])=>count+' 项'+label).join(' · ')
        : dimension.measured ? '同条件的下一次记录可用于比较' : '记录一次训练或实测以建立基线';
      const guidance = picked.guide || (picked.benchmarkProgram === 'strength'
        ? '已完成的一至十次负重组可估算单次最大重量。手动记录时填写实际完成的单次重量。'
        : '记录完整项目的成绩，使用相同的距离、次数和负重作比较。');
      const boards = data.leaderboards[picked.key] || [];
      shell.innerHTML = '<div class="pf-heading"><div><h2>运动能力</h2><p class="pf-note">' + tracked + '／' + dimensions.length + ' 个维度已有数据</p></div>' +
        '<button class="fx-btn fx-primary" type="button" data-pf-add>记体能指标</button></div>' +
        '<div class="pf-overview" role="group" aria-label="运动能力维度">' + dimensions.map(dimensionTile).join('') + '</div>' +
        '<section class="pf-workbench" aria-label="维度详情"><header class="pf-group-head"><div><h3>' + esc(dimension.title) + '</h3>' +
        '<p class="pf-note">' + esc(dimension.description) + '</p></div><span class="pf-group-count">' + esc(comparisonSummary) + '</span></header>' +
        '<div class="pf-workspace"><div class="pf-project-list" role="group" aria-label="' + esc(dimension.title) + '项目指标"><h4>项目指标</h4>' +
        group.map(item => '<button type="button" class="pf-project" data-pf-item="' + esc(item.key) + '" aria-pressed="' + (item.key === picked.key) + '">' +
          '<span><b>' + esc(item.title) + '</b><small>' + esc(programs[item.benchmarkProgram]) + '</small></span>' +
          '<span class="pf-project-result">' + (item.latest ? '<b>' + fmt(item.latest.value) + '</b><small>' + esc(item.unit) + ' · ' +
            esc(metricStatus[item.trendState]) + '</small>' : '<span class="pf-unmeasured">还没有测量</span>') + '</span></button>').join('') + '</div>' +
        '<div class="pf-project-view"><div class="pf-detail"><div><h4>' + esc(picked.title) + '</h4>' + info(picked) + '</div>' +
        '<div class="pf-detail-actions"><button type="button" class="fx-btn fx-secondary" data-pf-add>记录这一项</button>' +
        (boards.length ? '<button type="button" class="pf-board-jump" data-pf-board-jump>查看公开榜</button>' : '') + '</div><p>' + esc(guidance) + (rule ?
          ' <a href="' + rule + '" target="_blank" rel="noopener noreferrer">项目规则</a>' : '') + '</p></div>' +
        '<div class="pf-trend">' + chart(picked) + '</div>' + publicBoard(picked, boards, data.powerlifting, override) + '</div></div></section>' +
        '<details class="pf-records"><summary>手动测量记录</summary>' + historyMarkup(data.manual,all) + '</details>';
    }

    async function load() {
      const request = ++sequence;
      try {
        const next = await ctx.api('performance');
        if (!shell.isConnected || request !== sequence) return;
        data = next;
        all = data.dimensions.flatMap(dimension => dimension.metrics);
        draw();
      } catch (error) {
        if (!shell.isConnected || request !== sequence) return;
        shell.innerHTML = '<p class="pf-blank" role="status">' + esc(error.message) +
          '</p><button type="button" class="fx-btn fx-secondary" data-pf-retry>重新读取</button>';
      }
    }

    function formFor(record = null) {
      const initial = record?.metric || selections[activeDimension];
      const options = data.dimensions.map(dimension => '<optgroup label="' + esc(dimension.title) + '">' + dimension.metrics.map(item =>
        '<option value="' + esc(item.key) + '"' + (item.key === initial ? ' selected' : '') + '>' + esc(item.title) + '</option>').join('') + '</optgroup>').join('');
      const modal = window.ByTimeFeatures.layer(record ? '编辑体能记录' : '记录体能指标', '手动测量',
        '<form class="fx-form pf-form"><div class="fx-fieldgrid"><label class="fx-field"><span>测量项目</span><select name="metric">' +
        options + '</select></label><label class="fx-field"><span>测量日期</span><input name="date" required type="date" value="' +
        esc(record?.date || ctx.state.today) + '" max="' + esc(ctx.state.today) + '"></label></div>' +
        '<div class="fx-fieldgrid" data-pf-values></div><p class="pf-note" data-pf-guide></p><label class="fx-field"><span>备注</span>' +
        '<textarea name="note" rows="2" maxlength="240" placeholder="可记器材、场地或测试条件">' + esc(record?.note || '') + '</textarea></label>' +
        '<div class="fx-form-foot">' + (record ? '<button type="button" class="fx-btn fx-danger" data-pf-delete>删除记录</button>' : '') +
        '<button type="submit" class="fx-btn fx-primary">保存记录</button></div></form>');
      const form = $(modal.body, 'form');
      function quantities() {
        const spec = all.find(item => item.key === form.elements.metric.value);
        const previous = spec.key === record?.metric ? record : null;
        const weight = spec.loadOptions ? '<select name="loadKg" required><option value="">选择总重量</option>' + spec.loadOptions.map(load =>
          '<option value="' + load + '"' + (load === previous?.loadKg ? ' selected' : '') + '>' + load + ' 公斤</option>').join('') + '</select>' :
          '<input type="number" name="loadKg" min="0.1" max="1200" step="0.01" inputmode="decimal" placeholder="选填" value="' + esc(previous?.loadKg ?? '') + '">';
        $(form,'[data-pf-values]').innerHTML = '<label class="fx-field"><span>测量成绩（' + esc(spec.unit) + '）</span><input type="number" name="value" required inputmode="decimal" min="' +
          spec.min + '" max="' + spec.max + '" step="' + (spec.integer ? 1 : .01) + '" value="' + esc(previous?.value ?? '') + '"></label>' +
          (spec.loadLabel ? '<label class="fx-field"><span>' + esc(spec.loadLabel) + '</span>' + weight + '</label>' : '');
        $(form,'[data-pf-guide]').textContent = spec.guide || (spec.loadLabel ? '负重一致的项目可直接比较历史成绩。' : '');
      }
      form.elements.metric.addEventListener('change',quantities);
      quantities();
      form.addEventListener('submit', async event => {
        event.preventDefault();
        const submit = $(form,'button[type=submit]');
        if (submit.disabled) return;
        submit.disabled = true;
        modal.error('');
        const payload = Object.fromEntries(new FormData(form));
        try {
          await ctx.api('performance' + (record ? '/' + record.id : ''), {
            method: record ? 'PUT' : 'POST', body: JSON.stringify(payload)
          });
          activeDimension = all.find(item => item.key === payload.metric).dimensionId;
          selections[activeDimension] = payload.metric;
          modal.finish();
          await load();
          ctx.toast('已保存测量记录');
        } catch (error) {
          modal.error(error.message);
          submit.disabled = false;
        }
      });
      $(form,'[data-pf-delete]')?.addEventListener('click', async event => {
        const button = event.currentTarget;
        if (button.textContent !== '确认删除') { button.textContent = '确认删除'; return; }
        button.disabled = true;
        try {
          await ctx.api('performance/' + record.id,{method:'DELETE'});
          modal.finish();
          await load();
          ctx.toast('已删除测量记录');
        } catch (error) {
          modal.error(error.message);
          button.disabled = false;
        }
      });
    }

    shell.addEventListener('click',event => {
      const button = event.target.closest('button');
      if (!button) return;
      if (button.matches('[data-pf-retry]')) { load(); return; }
      if (button.matches('[data-pf-add]')) { formFor(); return; }
      if (button.matches('[data-pf-edit]')) { formFor(data.manual.find(row => row.id === Number(button.dataset.pfEdit))); return; }
      if (button.matches('[data-pf-class-reset]')) {
        selectClass(null);
        draw();
        $(shell,'[data-pf-weight-class]').focus({preventScroll:true});
        return;
      }
      if (button.matches('[data-pf-board-jump]')) {
        const board = $(shell,'.pf-board');
        board.focus({preventScroll:true});
        board.scrollIntoView({block:'start'});
        return;
      }
      if (button.dataset.pfDimension) {
        activeDimension = button.dataset.pfDimension;
        draw();
        $(shell,'[data-pf-dimension="' + activeDimension + '"]').focus({preventScroll:true});
      }
      if (button.dataset.pfItem) {
        selections[activeDimension] = button.dataset.pfItem;
        draw();
        $(shell,'[data-pf-item="' + selections[activeDimension] + '"]').focus({preventScroll:true});
      }
    });
    shell.addEventListener('change',event=>{
      const select = event.target;
      if (select.matches('[data-pf-division]')) {
        const automatic = data.powerlifting.automatic;
        selectClass(liftingBoard(data.leaderboards[select.dataset.pfDivision],automatic?.division === select.value ? automatic : {division:select.value}));
        draw();
        $(shell,'[data-pf-division]').focus({preventScroll:true});
        return;
      }
      if (select.dataset.pfWeightClass) {
        const board = data.leaderboards[select.dataset.pfWeightClass].find(row => row.id === select.value);
        if (!board) return;
        selectClass(board);
        draw();
        $(shell,'[data-pf-weight-class]').focus({preventScroll:true});
        return;
      }
      const key = event.target.dataset.pfBoard;
      if (!key) return;
      boardSelections[key] = event.target.value;
      draw();
      $(shell,'[data-pf-board="' + key + '"]').focus({preventScroll:true});
    });
    load();
  }

  window.ByTimePerformance = Object.freeze({mount});
})();
