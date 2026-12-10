(() => {
  'use strict';

  const esc = value => String(value ?? '').replace(/[&<>"']/g, character =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[character]);
  const lines = value => Array.isArray(value) ? value.join('、') : value;
  const modeLabel = mode => mode === 'meal_filter' ? '可用于下一餐选菜' : '仅供学习';

  function allergenMarkup(info, unknownNote, {collapsible=false}={}) {
    if (!info && !unknownNote) return '';
    const flags = [];
    if (info?.contains?.length) flags.push(`<b>已列食材含有</b> ${esc(lines(info.contains))}`);
    if (info?.possible?.length) flags.push(`<b>可能含有</b> ${esc(lines(info.possible))}`);
    if (info?.unknown || !flags.length) flags.push('<b>过敏原信息待确认</b>');
    const note = info?.note || unknownNote || '请核对实际配料、包装标示及共用器具。';
    if (collapsible) return '<details class="diet-allergens" data-diet-allergens><summary>'
      + flags.map(flag => '<span>'+flag+'</span>').join('')+'</summary><p>'+esc(note)+'</p></details>';
    return `<div class="diet-allergens" data-diet-allergens>${flags.map(flag => '<p>'+flag+'</p>').join('')}<p>${esc(note)}</p></div>`;
  }

  function sourceMarkup({source_label: label, source_url: url}) {
    return typeof url === 'string' && /^https?:\/\//i.test(url)
      ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label || '查看证据来源')}</a>`
      : esc(label);
  }

  function patternMarkup(pattern) {
    const evidence = (pattern.evidence || []).map(result => `<li>
      <div class="diet-evidence-title"><strong>${esc(result.outcome)}</strong><span>证据等级：${esc(result.level)}</span></div>
      <p>${esc(result.finding)}</p><div class="diet-evidence-source">${sourceMarkup(result)}</div>
    </li>`).join('');
    return `<details class="fx-details diet-pattern">
      <summary><strong>${esc(pattern.title)}</strong><span class="diet-mode">${modeLabel(pattern.recommendation_mode)}</span></summary>
      <p>${esc(pattern.summary)}</p>
      <dl class="diet-pattern-facts">
        <div><dt>食物重点</dt><dd>${esc(lines(pattern.food_focus))}</dd></div>
        <div><dt>适用边界</dt><dd>${esc(lines(pattern.limits))}</dd></div>
      </dl>
      ${evidence ? `<h3>研究结局与证据</h3><ul class="diet-evidence">${evidence}</ul>` : ''}
    </details>`;
  }

  const evidenceLegend = `<details class="fx-details diet-evidence-legend">
    <summary>如何看证据等级</summary>
    <dl class="diet-pattern-facts">
      <div><dt>较强</dt><dd>该结局有多项结论一致、方法可靠的随机对照研究，或有权威指南、共识支持。</dd></div>
      <div><dt>中等</dt><dd>已有研究支持，适用人群、随访时间、间接结局或研究确定性仍有限。</dd></div>
      <div><dt>有限</dt><dd>研究样本较小、证据来自间接研究，或缺少充分的直接比较。</dd></div>
    </dl><p class="fx-note">分级是步时按各个结局做的归纳。可查阅原始来源了解研究方法和适用范围。</p>
  </details>`;

  function open(ctx, returnTo) {
    const layer = window.ByTimeFeatures.layer('饮食模式资料库', '营养学习',
      '<p class="fx-note" role="status">正在读取饮食模式和资料来源…</p>');
    layer.dialog.classList.add('diet-reference-dialog');
    const back = returnTo ? `<button type="button" class="fx-btn fx-secondary diet-reference-action" data-diet-return>${esc(returnTo.label)}</button>` : '';

    async function load() {
      try {
        const {patterns, disclaimer} = await ctx.api('diet-patterns');
        if (!layer.dialog.isConnected) return;
        layer.body.innerHTML = `<p class="fx-copy">${esc(disclaimer)}</p>${evidenceLegend}
          ${patterns.length ? `<div class="diet-patterns">${patterns.map(patternMarkup).join('')}</div>`
            : '<p class="fx-note">目前没有可查看的饮食模式。</p>'}${back}`;
      } catch {
        if (!layer.dialog.isConnected) return;
        layer.body.innerHTML = '<p class="fx-note" role="status">暂时无法读取饮食模式资料。</p>'+
          '<button type="button" class="fx-btn fx-secondary diet-reference-action" data-diet-retry>重新读取</button>'+back;
        layer.body.querySelector('[data-diet-retry]').onclick = () => {
          layer.body.querySelector('[data-diet-retry]').disabled = true;
          load();
        };
      }
      const control = layer.body.querySelector('[data-diet-return]');
      if (control) control.onclick = returnTo.action;
    }

    load();
  }

  window.ByTimeDietReference = Object.freeze({open, modeLabel, allergenMarkup});
})();
