(() => {
  'use strict';

  const storageKey = 'bytime-training-intro-v1';
  let memory = {};
  let prompted = false;

  function preference() {
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey));
      return saved && typeof saved === 'object' ? saved : memory;
    } catch {
      return memory;
    }
  }

  function remember(values) {
    memory = {...preference(), ...values};
    try {
      localStorage.setItem(storageKey, JSON.stringify(memory));
    } catch {
      // The user can still complete the lesson if browser storage is unavailable.
    }
  }

  const lessons = [
    {
      tab: '训练基础',
      heading: '看懂组数、次数和负重',
      icon: 'barbell',
      sample: '<div class="intro-sets" aria-label="先做八次，休息后再做八次"><span><b>第 1 组</b><small>8 次</small></span><span class="intro-rest">组间休息</span><span><b>第 2 组</b><small>8 次</small></span></div>',
      points: [
        ['什么是组和次数', '一个完整动作算一次，连续完成的一串动作算一组。「2 组 × 8 次」指每组做 8 次。'],
        ['从可控的负重开始', '先热身，用轻负重或徒手熟悉动作。组间留出休息时间，动作熟练后再逐步增加训练量。'],
        ['训练后按实填写', '在「训练」记下实际做了几组、每组几次和使用的重量，方便和下次比较。']
      ],
      source: '<a class="intro-source" href="https://www.nhs.uk/live-well/exercise/how-to-improve-strength-flexibility/" target="_blank" rel="noopener noreferrer">阅读英国国民医疗服务体系的力量训练指南</a>'
    },
    {
      tab: '饮食记录',
      heading: '从记下一道菜开始',
      icon: 'nutrition',
      sample: '<div class="intro-flow"><span>填写菜名</span><i aria-hidden="true">→</i><span>核对分量</span><i aria-hidden="true">→</i><span>保存到当天</span></div>',
      points: [
        ['记菜名和餐次', '例如在午餐下填「番茄炒蛋」。知道食材分量时，可以再补上营养估算。'],
        ['照片可以帮助填写', '照片识别给出候选菜名和估算分量。看一眼草稿，按实际情况修改，确认后再保存。'],
        ['检查照片怎么使用', '是否保存在本机由你选择。使用外部服务识别时，发送照片前会显示接收方和用途，请你确认。']
      ],
      dietReference: true
    },
    {
      tab: '工作模式',
      heading: '先记录，再按目标计划',
      icon: 'calendar',
      sample: '<div class="intro-example-modes"><span>记录模式 <small>记下实际情况</small></span><span>目标模式 <small>查看建议计划</small></span></div>',
      points: [
        ['日常用记录模式', '用首页卡片的添加入口记训练和一餐，在日历里查看同一天的活动与饮食。'],
        ['需要安排时用目标模式', '设置首要目标、器材和每周训练天数，查看能量和动作建议。你可以按自己的情况选择是否采用。']
      ]
    },
    {
      tab: '训练回看',
      heading: '用视频看看深蹲节奏',
      icon: 'video',
      sample: '<div class="intro-tempo"><span>下蹲</span><span>起身</span></div>',
      points: [
        ['从侧面固定机位拍摄', '让髋、膝和脚始终入镜，从站直开始录，最后一次做完后再结束。'],
        ['回看同一组的节奏', '打开「深蹲分析」，查看次数，以及每次下蹲和起身用了多久。视频在本机分析。']
      ]
    }
  ];

  function modal(title, html) {
    const model = window.ByTimeFeatures.layer(title, '步时', html);
    model.dialog.classList.add('intro-dialog');
    return model;
  }

  function focusHeading(model) {
    const heading = model.dialog.querySelector('h2');
    heading.tabIndex = -1;
    heading.focus({preventScroll: true});
  }

  function showLesson(model, step) {
    const chapter = lessons[step];
    model.dialog.querySelector('h2').textContent = chapter.heading;
    model.dialog.querySelector('.fx-mini').textContent = '新手教程';
    model.body.innerHTML = `
      <div class="intro-progress" role="group" aria-label="教程章节">
        ${lessons.map((lesson, i) => `
          <button type="button" data-intro-step="${i}" ${step === i ? 'aria-current="step"' : ''}>
            <span>${i + 1}</span>${lesson.tab}
          </button>`).join('')}
      </div>
      <section class="intro-example" aria-label="示例">
        <div class="intro-example-icon" aria-hidden="true">${window.btIcon(chapter.icon, 23)}</div>
        ${chapter.sample}
      </section>
      <dl class="intro-points">
        ${chapter.points.map(([title, text]) => `<div><dt>${title}</dt><dd>${text}</dd></div>`).join('')}
      </dl>
      ${chapter.source || ''}
      ${chapter.dietReference ? '<button class="fx-btn fx-secondary diet-reference-action" type="button" data-intro-diet-reference>查看饮食模式资料库</button>' : ''}
      <div class="intro-controls">
        <small>第 ${step + 1} 章，共 ${lessons.length} 章</small>
        <button class="fx-btn fx-secondary" type="button" data-intro-back>${step ? '上一章' : '稍后再看'}</button>
        <button class="fx-btn fx-primary" type="button" data-intro-next>${step === lessons.length - 1 ? '完成教程' : '下一章'}</button>
      </div>`;
    for (const control of model.body.querySelectorAll('[data-intro-step]')) {
      control.onclick = () => showLesson(model, Number(control.dataset.introStep));
    }
    const dietReference = model.body.querySelector('[data-intro-diet-reference]');
    if (dietReference) dietReference.onclick = () => window.ByTimeDietReference.open(model.context, {
      label: '返回新手教程', action: () => open(model.context, step)
    });
    model.body.querySelector('[data-intro-back]').onclick = () => {
      if (step) showLesson(model, step - 1);
      else model.finish();
    };
    model.body.querySelector('[data-intro-next]').onclick = () => {
      if (step < lessons.length - 1) {
        showLesson(model, step + 1);
        return;
      }
      remember({seen: true, dismissed: true});
      model.finish();
      model.notify?.('教程已完成。可在「我的」再次查看。');
    };
    focusHeading(model);
  }

  function offerTutorial(model) {
    model.dialog.querySelector('h2').textContent = '要先看看新手教程吗？';
    model.body.innerHTML = `
      <p class="intro-description">四个简短章节，介绍怎么记录一餐、开始训练和回看动作。</p>
      <div class="intro-preview" aria-label="教程内容">${lessons.map(lesson => `<span>${window.btIcon(lesson.icon, 17)}${lesson.tab}</span>`).join('')}</div>
      <div class="intro-controls">
        <button type="button" class="fx-btn fx-secondary" data-intro-skip>先进入工作台</button>
        <button type="button" class="fx-btn fx-primary" data-intro-view>开始教程</button>
      </div>
      <small class="intro-hint">之后也可以在「我的」找到教程。</small>`;
    model.body.querySelector('[data-intro-view]').onclick = () => showLesson(model, 0);
    model.body.querySelector('[data-intro-skip]').onclick = model.finish;
    focusHeading(model);
  }

  function maybeStart(ctx) {
    const saved = preference();
    if (prompted || saved.dismissed || saved.experience === 'beginner' || saved.experience === 'experienced') return;
    prompted = true;
    const model = modal('你有训练经验吗？', `
      <div class="intro-choices">
        <button class="intro-choice" type="button" data-intro-experience="beginner">
          ${window.btIcon('spark', 22)}<span><b>刚开始训练</b><small>想先认识基本概念</small></span><span class="intro-choice-end" aria-hidden="true">›</span>
        </button>
        <button class="intro-choice" type="button" data-intro-experience="experienced">
          ${window.btIcon('barbell', 22)}<span><b>有训练经验</b><small>直接进入记录工作台</small></span><span class="intro-choice-end" aria-hidden="true">›</span>
        </button>
      </div>`);
    model.notify = ctx?.toast;
    model.context = ctx;
    model.dialog.addEventListener('close', () => remember({dismissed: true}), {once: true});
    for (const choice of model.body.querySelectorAll('[data-intro-experience]')) {
      choice.onclick = () => {
        const experience = choice.dataset.introExperience;
        remember({experience, dismissed: true});
        if (experience === 'beginner') offerTutorial(model);
        else model.finish();
      };
    }
    focusHeading(model);
  }

  function open(ctx, step = 0) {
    const model = modal(lessons[step].heading, '');
    model.notify = ctx?.toast;
    model.context = ctx;
    showLesson(model, step);
  }

  window.ByTimeTutorial = Object.freeze({maybeStart, open});
})();
