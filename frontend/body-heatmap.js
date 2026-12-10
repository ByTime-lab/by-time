(() => {
  'use strict';

  const $ = (node, selector) => node.querySelector(selector);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, character =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[character]);
  const format = value => Number(value).toLocaleString('zh-CN', {maximumFractionDigits:2});
  const shortDate = value => value ? Number(value.slice(5,7)) + '月' + Number(value.slice(8,10)) + '日' : '—';

  const silhouette = 'M52 37c1 7-2 10-7 12l-11 4c-8 3-12 12-13 22l-4 21-3 12-5 22-3 9c-1 6 1 13 5 13 2 0 3-3 4-6l3-6 6-19 4-13 5-25c2 9 4 15 4 23s-2 17-3 28c-2 13-1 27 0 40l2 15c0 10-1 20 1 29l2 14-3 7c-1 2 1 4 4 4h10c4 0 5-3 5-6l-2-9c1-11 3-22 3-32l-1-14 4-23 3-13 3 13 4 23-1 14c0 10 2 21 3 32l-2 9c0 3 1 6 5 6h10c3 0 5-2 4-4l-3-7 2-14c2-9 1-19 1-29l2-15c1-13 2-27 0-40-1-11-3-20-3-28s2-14 4-23l5 25 4 13 6 19 3 6c1 3 2 6 4 6 4 0 6-7 5-13l-3-9-5-22-3-12-4-21c-1-10-5-19-13-22l-11-4c-5-2-8-5-7-12Z';
  const head = 'M46 21c0-11 5-17 14-17s14 6 14 17c0 13-6 22-14 22s-14-9-14-22Z';

  // The left half of each illustrated region is mirrored to select both sides together.
  const front = {
    shoulders: 'M34 56c4-2 8-4 13-5l-5 7c-4 2-8 8-11 14l-6 1c1-7 4-14 9-17Z',
    chest: 'M43 59c4-3 10-5 15-4v22c-6 3-12 2-17-1l-4-5c1-5 3-9 6-12Z',
    biceps: 'M30 75c2 4 1 10 0 14l-4 12-6-3 4-20c1-2 3-3 6-3Z',
    forearms: 'M20 101l5 3-3 12-5 15-5-1 3-15c1-6 3-10 5-14Z',
    core: 'M40 80c6 3 12 4 18 1v38l-5 6-12-8 1-9c0-13-2-20-2-28Z',
    quadriceps: 'M42 125c6 2 10 5 14 10l-4 22-3 16-5 8-6-6-2-18c-1-12 1-24 6-32Z',
    calves: 'M40 187l7-3 3 13-3 24-6 7-3-16Z',
  };
  const back = {
    shoulders: front.shoulders,
    back: 'M49 51l9-5v71l-8 4-10-6 2-14-5-17-3-10c3-8 9-16 15-23Z',
    triceps: 'M29 75c2 3 2 8 1 13l-5 14-5-4 4-20c1-2 3-3 5-3Z',
    forearms: front.forearms,
    glutes: 'M41 121c5-1 11 1 17 4v13c-5 6-16 7-22 1 0-6 2-14 5-18Z',
    hamstrings: 'M36 144c5 4 12 4 17 1l1 10-4 19-6 7-6-6Z',
    calves: 'M39 186l5-3 6 6 1 11-4 18-4 8h-3l-2-15Z',
  };

  const frontMuscles = {
    'anterior-deltoid': 'M34 57l10-5-3 8-6 12-5 2 2-10Z',
    'lateral-deltoid': 'M33 58l-2 6-2 11-6 3 2-10 4-7Z',
    'pectoralis-major': 'M44 59c4-3 9-5 14-4v21c-6 3-12 3-17 0l-4-4c1-5 4-10 7-13Z',
    'biceps-brachii': front.biceps,
    'brachioradialis': 'M19 101l4 3-4 10-5 15-2-1 3-16Z',
    'forearm-flexors': 'M23 105l4-1-3 12-5 13-4 2 4-13Z',
    'serratus-anterior': 'M37 74l7 5 1 11-5 4-3-9-2-5Z',
    'rectus-abdominis': 'M47 80l11 1v38l-5 6-6-6 2-12-2-16Z',
    'obliques': 'M41 96l5-3 2 11-2 14-5 2 1-12Z',
    'hip-flexors': 'M42 121l5-2 9 8v7l-7-4-8-4Z',
    'adductors': 'M50 138l6 1-2 13-4 15-3 5 1-16Z',
    'quadriceps': 'M42 127l7 5 2 7-4 18-2 15-3 9-5-6-2-18c-1-12 1-24 7-30Z',
    'tibialis-anterior': 'M40 187l6-3 3 13-3 20-4 9-3-15Z',
  };

  const backMuscles = {
    'lateral-deltoid': 'M33 58l-2 6-2 11-6 3 2-10 4-7Z',
    'posterior-deltoid': 'M34 57l10-5-3 8-5 10-6 5 2-10Z',
    'trapezius': 'M53 46l5-2v44l-7-12-4-12-7-9Z',
    'rhomboids': 'M46 63l5 15 5 10-3 4-10-12 1-9Z',
    'infraspinatus': 'M42 62l3 3-2 11-2 4-5-7Z',
    'latissimus-dorsi': 'M35 77l7 4 9 12-1 13-3 10-7-4 2-13-3-10Z',
    'erector-spinae': 'M53 91l5-2v30l-7 3-3-5 4-12Z',
    'triceps-brachii': back.triceps,
    'brachioradialis': front.brachioradialis,
    'gluteus-medius': 'M41 117l7 3 9 4-8 4-12 3 2-10Z',
    'gluteus-maximus': 'M37 132l13-3 8-4v13c-5 6-16 7-22 1Z',
    'hamstrings': back.hamstrings,
    'gastrocnemius': 'M39 186l5-3 6 6 1 9-5 11-4 1-4-6Z',
    'soleus': 'M38 206l4 5 4-1-2 12-3 7-2-7Z',
  };

  const loadMessages = {
    estimated: '已结合记录的训练强度', partial: '部分训练有强度记录',
    'volume-only': '按日期和组数估计', none: '近期未记录该肌群训练', unknown: '近期暂无可估记录',
  };
  const loadDate = recent => recent ? shortDate(recent.start) + '至' + shortDate(recent.end) : '近七天';

  function figure(outline, side, metric, muscles) {
    const hotspots = Object.entries(outline).filter(([key]) => muscles[key]).map(([key, path]) => {
      const muscle = muscles[key];
      const value = metric === 'volume' ? format(muscle.equivalentSets) + ' 加权组'
        : muscle.loadScore == null ? '暂无估计' : '负担指数 ' + format(muscle.loadScore);
      const label = escape(muscle.label + '，' + value);
      const level = metric === 'volume' ? muscle.volumeLevel : muscle.loadLevel;
      const status = metric === 'load' && muscle.loadStatus === 'unknown' ? ' data-bh-unknown' : '';
      return '<g class="bh-hotspot" role="button" tabindex="-1" aria-pressed="false" aria-label="' + label +
        '" data-bh-region="' + key + '" data-bh-level="' + (level ?? 0) + '"' + status + '><title>' + label +
        '</title><path d="' + path + '"/><path d="' + path + '" transform="translate(120 0) scale(-1 1)"/></g>';
    }).join('');
    return '<figure class="bh-figure"><svg viewBox="0 0 120 246" role="group" aria-label="' + side + '肌群">' +
      '<path class="bh-body-outline" d="' + silhouette + '"/><path class="bh-body-outline" d="' + head + '"/>' +
      '<path class="bh-body-seam" d="M60 47v80 M22 108l5 2m66 0 5-2 M36 182l10 4m28 0 10-4"/>' +
      hotspots + '</svg><figcaption>' + side + '</figcaption></figure>';
  }

  function mapMarkup(metric, data, muscles) {
    const volume = metric === 'volume';
    const title = volume ? '训练量' : '近期肌肉负担（估计）';
    const scale = volume ? '本期加权组，颜色为图内相对高低' : '近七天负担指数，颜色为图内相对高低';
    const dates = volume ? shortDate(data.start) + '至' + shortDate(data.end) : loadDate(data.recent);
    const face = data.detailed ? frontMuscles : front;
    const rear = data.detailed ? backMuscles : back;
    return '<section class="bh-map" data-bh-metric="' + metric + '" aria-label="' + title + '">' +
      '<header><h3>' + title + '</h3><span>' + dates + '</span></header><div class="bh-figures">' +
      figure(face, '正面', metric, muscles) + figure(rear, '背面', metric, muscles) + '</div>' +
      '<div class="bh-legend" aria-label="' + scale + '"><span>' + (volume ? '加权组' : '负担指数') + '</span>' +
      '<i aria-hidden="true" data-bh-level="0"></i><i aria-hidden="true" data-bh-level="1"></i><i aria-hidden="true" data-bh-level="2"></i>' +
      '<i aria-hidden="true" data-bh-level="3"></i><i aria-hidden="true" data-bh-level="4"></i><span>图内相对高低</span></div></section>';
  }

  function drawing(data) {
    const muscles = Object.fromEntries(data.muscles.map(muscle => [muscle.id, muscle]));
    const groups = new Map();
    for (const muscle of data.muscles) {
      if (!groups.has(muscle.group)) groups.set(muscle.group, []);
      groups.get(muscle.group).push(muscle);
    }
    const options = [...groups].map(([group, rows]) => '<optgroup label="' + escape(group) + '">' +
      rows.map(row => '<option value="' + escape(row.id) + '">' + escape(row.label) + '</option>').join('') + '</optgroup>').join('');
    return '<label class="bh-select">查看肌群<select data-bh-select>' + options + '</select></label>' +
      '<div class="bh-layout">' + mapMarkup('volume', data, muscles) + mapMarkup('load', data, muscles) + '</div>' +
      '<div class="bh-current" data-bh-current role="status"></div><div class="bh-sources" data-bh-sources></div>';
  }

  function forDisplay(result) {
    if (Array.isArray(result.muscles)) return {...result, detailed:true};
    return {...result, detailed:false, muscleMappedSets:result.mappedSets, muscles:result.regions.map(region => ({
      ...region, equivalentSets:region.sets, volumeLevel:region.level, loadStatus:'unknown', exercises:[],
    }))};
  }

  function detail(muscle, data) {
    const title = '<h3>' + escape(muscle.label) + '</h3>';
    const volume = data.muscleMappedSets ? format(muscle.equivalentSets) + ' ' + (data.detailed ? '加权组' : '组') : '暂无肌群记录';
    const last = muscle.latest ? '最近训练 ' + shortDate(muscle.latest) : '本期未记录该肌群训练';
    const summary = data.muscleMappedSets && data.detailed
      ? '<small>主要 ' + format(muscle.primarySets) + ' 组 · 辅助 ' + format(muscle.secondarySets) + ' 组</small>' : '';
    const load = muscle.loadScore == null ? '暂无估计' : format(muscle.loadScore);
    const coverage = muscle.recentSets ? ' · ' + format(muscle.recentRatedSets) + '／' + format(muscle.recentSets) + ' 组有强度记录' : '';
    const loadNote = muscle.loadStatus === 'unknown' && data.recent?.completedSets ? '近期暂无可归入肌群的训练' : loadMessages[muscle.loadStatus];
    return '<div class="bh-muscle">' + title + '<small>' + last + '</small></div>' +
      '<dl><div><dt>训练量</dt><dd>' + volume + '</dd>' + summary + '</div>' +
      '<div><dt>近期负担指数</dt><dd>' + load + '</dd><small>' + loadNote + coverage + '</small></div></dl>';
  }

  function sources(muscle) {
    if (!muscle.exercises?.length) return '';
    const actions = muscle.exercises.map(exercise => {
      const roles = [exercise.primarySets && '主要 ' + format(exercise.primarySets) + ' 组',
        exercise.secondarySets && '辅助 ' + format(exercise.secondarySets) + ' 组'].filter(Boolean).join(' · ');
      return '<li><span>' + escape(exercise.name) + '<small>' + roles + '</small></span><strong>' +
        format(exercise.equivalentSets) + ' 加权组</strong></li>';
    }).join('');
    return '<h4>本期贡献动作</h4><ul>' + actions + '</ul>';
  }

  function mount(root,ctx,anchor = $(root,'.pf-shell') || $(root,'.fx-head')) {
    if (!anchor || $(root,'.bh-card')) return;
    const card = document.createElement('section');
    card.className = 'fx-card bh-card';
    card.tabIndex = -1;
    card.setAttribute('aria-label','全身训练热图');
    card.innerHTML = '<header class="bh-header"><h2>全身训练热图</h2>' +
      '<div class="bh-periods" role="group" aria-label="训练量统计时段"><button type="button" data-bh-period="7" aria-pressed="true">近七天</button>' +
      '<button type="button" data-bh-period="28" aria-pressed="false">近二十八天</button></div></header>' +
      '<p class="bh-summary" data-bh-summary role="status"></p><div class="bh-main" data-bh-main></div>' +
      '<p class="bh-caption">主要肌肉按整组计，辅助肌肉按半组计。负担由过去七天的训练组数、日期和已记录的强度估计。肌肉损伤和恢复状态需要另外评估。</p>';
    anchor.after(card);
    const output = $(card,'[data-bh-main]');
    const summary = $(card,'[data-bh-summary]');
    let period = 7, active, data, revision = 0;

    function select(key) {
      const muscle = data?.muscles.find(item => item.id === key);
      if (!muscle) return;
      active = key;
      for (const control of card.querySelectorAll('[data-bh-region]')) {
        control.setAttribute('aria-pressed', String(control.dataset.bhRegion === key));
      }
      $(card,'[data-bh-select]').value = key;
      $(card,'[data-bh-current]').innerHTML = detail(muscle, data);
      $(card,'[data-bh-sources]').innerHTML = sources(muscle);
    }

    async function load() {
      const request = ++revision;
      summary.textContent = '正在读取训练记录…';
      output.innerHTML = '';
      try {
        const result = await ctx.api('body-heatmap?days=' + period);
        if (request !== revision || !card.isConnected) return;
        data = forDisplay(result);
        const range = shortDate(data.start) + '至' + shortDate(data.end) + ' · ';
        summary.textContent = range + (data.muscleMappedSets
          ? format(data.trainingDays) + ' 天有正式训练 · ' + format(data.muscleMappedSets) + ' 组可归入肌群'
          : data.completedSets ? '有正式训练，本期暂无可归入肌群的组数' : '本期暂无已完成的正式训练');
        output.innerHTML = drawing(data);
        const highest = data.muscles.reduce((first, muscle) => !first || muscle.equivalentSets > first.equivalentSets ? muscle : first, null);
        const available = data.muscles.some(muscle => muscle.id === active);
        if (highest) select(available ? active : highest.id);
      } catch (error) {
        if (request !== revision || !card.isConnected) return;
        summary.textContent = error.message;
        output.innerHTML = '<button class="fx-btn fx-secondary" type="button" data-bh-retry>重新读取</button>';
      }
    }

    card.addEventListener('click', event => {
      const periodButton = event.target.closest('[data-bh-period]');
      const region = event.target.closest('[data-bh-region]');
      if (periodButton && Number(periodButton.dataset.bhPeriod) !== period) {
        period = Number(periodButton.dataset.bhPeriod);
        for (const btn of card.querySelectorAll('[data-bh-period]')) btn.setAttribute('aria-pressed', String(btn === periodButton));
        load();
      }
      if (event.target.closest('[data-bh-retry]')) load();
      if (region) select(region.dataset.bhRegion);
    });
    card.addEventListener('change', event => {
      if (event.target.matches('[data-bh-select]')) select(event.target.value);
    });
    card.addEventListener('keydown',event => {
      const hotspot = event.target.closest('.bh-hotspot');
      if (!hotspot || !['Enter',' '].includes(event.key)) return;
      event.preventDefault();
      select(hotspot.dataset.bhRegion);
    });
    load();
  }

  window.ByTimeBodyHeatmap = Object.freeze({mount});
})();
