(() => {
  'use strict';

  const $ = (node, selector) => node.querySelector(selector);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, character =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[character]);
  const format = value => Number(value).toLocaleString('zh-CN');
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

  function figure(outline, title, regions) {
    const hotspots = Object.entries(outline).map(([key, path]) => {
      const label = escape(regions[key].label);
      return '<g class="bh-hotspot" role="button" tabindex="0" aria-pressed="false" aria-label="' + label +
        '" data-bh-region="' + key + '"><path d="' + path + '"/><path d="' + path +
        '" transform="translate(120 0) scale(-1 1)"/></g>';
    }).join('');
    return '<figure class="bh-figure"><svg viewBox="0 0 120 246" role="group" aria-label="全身' + title + '训练部位">' +
      '<path class="bh-body-outline" d="' + silhouette + '"/><path class="bh-body-outline" d="' + head + '"/>' +
      '<path class="bh-body-seam" d="M60 47v80 M22 108l5 2m66 0 5-2 M36 182l10 4m28 0 10-4"/>' +
      hotspots + '</svg><figcaption>' + title + '</figcaption></figure>';
  }

  function drawing(data) {
    const regions = Object.fromEntries(data.regions.map(region => [region.id,region]));
    const quantity = value => data.mappedSets ? format(value) + ' 组' : '—';
    const list = data.regions.map(region => '<button type="button" class="bh-region-row" data-bh-region="' +
      escape(region.id) + '" aria-pressed="false"><span class="bh-dot" aria-hidden="true"></span><span>' +
      escape(region.label) + '<small>' + escape(region.group) + '</small></span><strong>' + quantity(region.sets) + '</strong></button>').join('');
    return '<div class="bh-layout"><div class="bh-map"><div class="bh-figures">' + figure(front, '正面', regions) +
      figure(back, '背面', regions) + '</div><div class="bh-legend" aria-label="图例，颜色按本期组数相对深浅显示">' +
      '<span>本期组数</span><i data-bh-level="0"></i><i data-bh-level="1"></i><i data-bh-level="2"></i>' +
      '<i data-bh-level="3"></i><i data-bh-level="4"></i><span>由少到多</span></div></div>' +
      '<div class="bh-data"><div class="bh-current" data-bh-current role="status"></div><div class="bh-region-list" role="group" aria-label="选择身体部位">' +
      list + '</div></div></div>';
  }

  function mount(root,ctx,anchor = $(root,'.pf-shell') || $(root,'.fx-head')) {
    if (!anchor || $(root,'.bh-card')) return;
    const card = document.createElement('section');
    card.className = 'fx-card bh-card';
    card.tabIndex = -1;
    card.setAttribute('aria-label','全身训练热图');
    card.innerHTML = '<header class="bh-header"><div><h2>全身训练热图</h2><p>按完成的正式训练组数查看部位覆盖</p></div>' +
      '<div class="bh-periods" role="group" aria-label="热图统计时段"><button type="button" data-bh-period="7" aria-pressed="true">近七天</button>' +
      '<button type="button" data-bh-period="28" aria-pressed="false">近二十八天</button></div></header>' +
      '<p class="bh-summary" data-bh-summary role="status"></p><div data-bh-main></div>' +
      '<p class="bh-caption">同一组可计入多个主要部位。色深反映本期记录组数，用于查看训练覆盖。</p>';
    anchor.after(card);
    const output = $(card,'[data-bh-main]');
    const summary = $(card,'[data-bh-summary]');
    let period = 7, active, data, revision = 0;

    function select(key) {
      const region = data?.regions.find(item => item.id === key);
      if (!region) return;
      active = key;
      for (const control of card.querySelectorAll('[data-bh-region]')) {
        control.setAttribute('aria-pressed', String(control.dataset.bhRegion === key));
      }
      const label = '<strong>' + escape(region.label) + '</strong>';
      $(card,'[data-bh-current]').innerHTML = label + (data.mappedSets
        ? '<span>' + format(region.sets) + ' 组 · ' + format(region.days) + ' 天</span><small>' +
          (region.latest ? '最近训练 ' + shortDate(region.latest) : '该部位本期未练') + '</small>'
        : '<span>暂无部位记录</span>');
    }

    async function load() {
      const request = ++revision;
      summary.textContent = '正在读取训练记录…';
      output.innerHTML = '';
      try {
        const result = await ctx.api('body-heatmap?days=' + period);
        if (request !== revision || !card.isConnected) return;
        data = result;
        const range = shortDate(data.start) + '至' + shortDate(data.end) + ' · ';
        summary.textContent = range + (data.mappedSets
          ? format(data.trainingDays) + ' 天有正式训练 · ' + format(data.mappedSets) + ' 组可归入部位'
          : data.completedSets ? '有正式训练，本期暂无可归入部位的组数' : '本期暂无已完成的正式训练');
        output.innerHTML = drawing(data);
        const levels = Object.fromEntries(data.regions.map(region => [region.id,region.level]));
        for (const control of card.querySelectorAll('[data-bh-region]')) control.dataset.bhLevel = levels[control.dataset.bhRegion];
        const highest = data.regions.reduce((first,region) => region.sets > first.sets ? region : first);
        select(active || highest.id);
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
