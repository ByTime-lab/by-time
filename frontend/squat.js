(() => {
  'use strict';

  const ASSETS = '/vendor/pose';
  const SAMPLES_PER_SECOND = 12;
  const MIN_SECONDS = 1.5;
  const MAX_SECONDS = 60;
  const MAX_FILE_BYTES = 200 * 1024 * 1024;
  const FRAME_GAP = .42;
  const SIDES = [[11, 23, 25, 27], [12, 24, 26, 28]];
  const median = values => {
    const ordered = [...values].sort((a, b) => a - b);
    const i = Math.floor(ordered.length / 2);
    return ordered.length % 2 ? ordered[i] : (ordered[i - 1] + ordered[i]) / 2;
  };

  function measureSide(landmarks, side, aspect) {
    const joints = SIDES[side].map(i => landmarks[i]);
    if (joints.some(p => !p || !Number.isFinite(p.x) || !Number.isFinite(p.y)
      || p.x < .005 || p.x > .995 || p.y < .005 || p.y > .995
      || (p.visibility ?? 0) < .56 || (p.presence ?? 1) < .5)) return null;
    const [shoulder, hip, knee, ankle] = joints;
    if (ankle.y - shoulder.y < .18) return null;
    const thigh = [(hip.x - knee.x) * aspect, hip.y - knee.y];
    const shin = [(ankle.x - knee.x) * aspect, ankle.y - knee.y];
    const thighLength = Math.hypot(...thigh), shinLength = Math.hypot(...shin);
    const leg = thighLength + shinLength;
    if (thighLength < .028 || shinLength < .028 || Math.min(thighLength, shinLength) / leg < .24) return null;
    const cos = (thigh[0] * shin[0] + thigh[1] * shin[1]) / (thighLength * shinLength);
    const angle = Math.acos(Math.max(-1, Math.min(1, cos))) * 180 / Math.PI;
    return {
      angle,
      height: (ankle.y - hip.y) / leg,
      ankleY: ankle.y,
      leg,
      score: Math.min(...joints.map(p => p.visibility))
    };
  }

  function standing(p) {
    return p.angle >= 151 && p.height >= .76;
  }

  function movementTraces(frames) {
    const segments = [];
    let segment = [];
    for (const frame of frames) {
      if (!frame) continue;
      if (segment.length && frame.time - segment.at(-1).time > FRAME_GAP) {
        segments.push(segment);
        segment = [];
      }
      segment.push(frame);
    }
    if (segment.length) segments.push(segment);
    return segments.map(s => s.map((p, i) => {
      const adjacent = s.slice(Math.max(0, i - 1), i + 2);
      if (adjacent.length < 3) return p;
      return {...p, angle: median(adjacent.map(a => a.angle)), height: median(adjacent.map(a => a.height))};
    }));
  }

  function countCycles(segment) {
    const reps = [];
    let top = null;
    let origin = null;
    let moving = [];
    for (const pose of segment) {
      if (!top) {
        if (standing(pose)) top = origin = pose;
        continue;
      }
      if (!moving.length) {
        if (top.angle - pose.angle >= 9 && top.height - pose.height >= .025) {
          moving = [origin, pose];
        } else if (standing(pose)) {
          origin = pose;
          if (pose.angle > top.angle) top = pose;
        }
        continue;
      }
      moving.push(pose);
      if (pose.time - origin.time > 25) {
        top = standing(pose) ? pose : null;
        origin = top;
        moving = [];
        continue;
      }
      if (!standing(pose) || pose.angle < top.angle - 12 || pose.height < top.height - .07) continue;
      const deepest = moving.reduce((best, p) => p.angle < best.angle ? p : best);
      const minimumHeight = Math.min(...moving.map(p => p.height));
      const step = Math.max(...moving.map(p => p.ankleY)) - Math.min(...moving.map(p => p.ankleY));
      const deepEnough = top.angle - deepest.angle >= 30 && deepest.angle <= 132 && top.height - minimumHeight >= .13;
      if (deepEnough && step < .19 * top.leg) {
        const nearBottom = moving.filter(p => p.angle <= deepest.angle + 4 && p.height <= minimumHeight + .07);
        const dwell = nearBottom.length > 1 && nearBottom.at(-1).time - nearBottom[0].time >= .24;
        const bottomStart = dwell ? nearBottom[0].time : deepest.time;
        const bottomEnd = dwell ? nearBottom.at(-1).time : deepest.time;
        const descent = bottomStart - origin.time;
        const ascent = pose.time - bottomEnd;
        if (descent >= .19 && ascent >= .19 && pose.time - origin.time >= .60) {
          reps.push({start: origin.time, bottom: deepest.time, end: pose.time, descent, hold: bottomEnd - bottomStart, ascent});
        }
      }
      moving = [];
      origin = top = pose;
    }
    return {reps, partial: Boolean(moving.length)};
  }

  function analyzeSamples(samples, aspect) {
    const multi = samples.filter(s => s.people.length > 1).length;
    if (multi > samples.length * .15) return {status: 'multiple', reps: []};
    const candidates = SIDES.map((_, side) => samples.map(s => {
      if (s.people.length !== 1) return null;
      const measurement = measureSide(s.people[0], side, aspect);
      return measurement ? {...measurement, time: s.time} : null;
    }));
    const weight = frames => frames.reduce((sum, frame) => sum + (frame?.score ?? 0), 0);
    const selected = weight(candidates[0]) >= weight(candidates[1]) ? candidates[0] : candidates[1];
    const coverage = selected.filter(Boolean).length / Math.max(1, samples.length);
    if (coverage < .57) return {status: 'unreadable', reps: [], coverage};
    const cycles = movementTraces(selected).map(countCycles);
    const reps = cycles.flatMap(result => result.reps);
    const partial = cycles.some(result => result.partial);
    return {status: reps.length ? 'ok' : 'none', reps, coverage, partial};
  }

  let engineImport;
  async function createDetector(options={}) {
    engineImport ||= import(ASSETS + '/vision_bundle.mjs').catch(error => {
      engineImport = undefined;
      throw error;
    });
    const {FilesetResolver, PoseLandmarker} = await engineImport;
    const files = await FilesetResolver.forVisionTasks(ASSETS + '/wasm');
    return PoseLandmarker.createFromOptions(files, {
      baseOptions: {modelAssetPath: ASSETS + (options.precise?'/pose_review.task':'/pose_landmarker_lite.task'), delegate: 'CPU'},
      runningMode: options.singleFrame ? 'IMAGE' : 'VIDEO',
      numPoses: options.singlePerson ? 1 : 2,
      minPoseDetectionConfidence: options.precise ? .30 : options.crop ? .42 : .52,
      minPosePresenceConfidence: options.precise ? .33 : options.crop ? .48 : .55,
      minTrackingConfidence: .6
    });
  }

  function seek(video, time, signal) {
    if (signal.aborted) return Promise.reject(signal.reason);
    if (!video.seeking && video.readyState >= 2 && Math.abs(video.currentTime - time) < .0005) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(onError, 6000);
      function clean() {
        clearTimeout(timeout);
        video.removeEventListener('seeked', ready);
        video.removeEventListener('error', onError);
        signal.removeEventListener('abort', onAbort);
      }
      function ready() { clean(); resolve(); }
      function onError() { clean(); reject(new Error('浏览器无法读取这一段视频。可转为常见视频格式后再试。')); }
      function onAbort() { clean(); reject(signal.reason); }
      video.addEventListener('seeked', ready, {once: true});
      video.addEventListener('error', onError, {once: true});
      signal.addEventListener('abort', onAbort, {once: true});
      video.currentTime = time;
    });
  }

  async function inspectVideo(video, onProgress, signal, analyze = analyzeSamples) {
    let detector;
    try {
      detector = await createDetector();
    } catch (error) {
      console.info('本机姿态运行库初始化失败。', error);
      throw Error('本机识别模型暂时不可用，可以先回看视频。');
    }
    try {
      const samples = [];
      const count = Math.max(1, Math.floor(video.duration * SAMPLES_PER_SECOND));
      const canvas = document.createElement('canvas');
      const scale = Math.min(1, 640 / Math.max(video.videoWidth, video.videoHeight));
      canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
      canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
      const graphics = canvas.getContext('2d', {alpha: false});
      if (!graphics) throw Error('浏览器暂时无法处理这一视频。');
      for (let n = 0; n < count; n++) {
        const time = n / SAMPLES_PER_SECOND;
        await seek(video, time, signal);
        if (signal.aborted) throw signal.reason;
        graphics.drawImage(video, 0, 0, canvas.width, canvas.height);
        const result = detector.detectForVideo(canvas, Math.round(time * 1000));
        samples.push({time, people: result.landmarks});
        if (n % 4 === 0 || n === count - 1) {
          onProgress((n + 1) / count);
          await new Promise(resume => setTimeout(resume, 0));
        }
      }
      return analyze(samples, canvas.width / canvas.height);
    } finally {
      detector.close();
    }
  }

  function showResults(host, result, video) {
    const notes = {
      multiple: '画面持续出现多人。请裁出只含一人的片段，再分析一次。',
      unreadable: '髋、膝或脚踝在许多画面中未能跟踪。请用固定侧面机位，让头到脚留在画面内。',
      none: '这段视频里没有确认到完整的一次。可检查起始站立、下蹲和重新站起是否都在画面内。'
    };
    if (result.status !== 'ok') {
      host.innerHTML = '<p class="fx-copy">' + notes[result.status] + '</p>';
      return;
    }
    const seconds = time => time.toLocaleString('zh-CN', {minimumFractionDigits: 1, maximumFractionDigits: 1}) + ' 秒';
    const average = key => seconds(result.reps.reduce((sum, rep) => sum + rep[key], 0) / result.reps.length);
    const flags = result.coverage < .90 || result.partial;
    const rows = result.reps.map((rep, i) => {
      const total = rep.end - rep.start;
      const pause = rep.hold >= .24 ? ' · 底部约 ' + seconds(rep.hold) : '';
      return '<li><button type="button" data-squat-rep="' + i + '" aria-label="回看第 ' + (i + 1)
        + ' 次"><span class="squat-rep-caption"><strong>第 ' + (i + 1) + ' 次</strong><span>跳到 '+ seconds(rep.start)
        + '</span></span><span class="squat-bar" aria-hidden="true"><i style="width:' + rep.descent / total * 100
        + '%"></i><i style="width:' + rep.hold / total * 100 + '%"></i><i style="width:' + rep.ascent / total * 100
        + '%"></i></span><span class="squat-rep-note">下蹲约 ' + seconds(rep.descent) + pause
        + ' · 起身约 ' + seconds(rep.ascent) + '</span></button></li>';
    }).join('');
    host.innerHTML = '<div class="squat-stats"><div><strong data-squat-count>' + result.reps.length
      + '</strong><span>识别次数</span></div><div><strong>' + average('descent') + '</strong><span>平均下蹲</span></div>'
      + '<div><strong>' + average('ascent') + '</strong><span>平均起身</span></div></div>'
      + (flags ? '<p class="fx-note">部分片段的动作不完整或关键点不清楚，只统计了能确认的次数。</p>' : '')
      + '<h3>逐次节奏</h3><ol class="squat-reps">' + rows + '</ol>';
    host.onclick = event => {
      const row = event.target.closest('[data-squat-rep]');
      if (!row) return;
      video.pause();
      video.currentTime = result.reps[Number(row.dataset.squatRep)].start;
      video.focus({preventScroll: true});
      video.scrollIntoView({block: 'nearest'});
    };
  }

  function workoutEditor(host, ctx, dialog, result) {
    const phases = [['descent', '下蹲'], ['hold', '底部停顿'], ['ascent', '起身']];
    const exercises = ctx.state.exercises.filter(exercise => [1, 13, 27].includes(exercise.id));
    const readValue = (form, key) => form.elements[key].value === '' ? null : form.elements[key].valueAsNumber;
    const field = (label, name, options='') => '<label class="fx-field"><span>' + label
      + '</span><input type="number" name="' + name + '" ' + options + '></label>';
    const identified = result?.status === 'ok';
    const original = identified ? result.reps : [];
    const options = exercises.map(item => '<option value="' + item.id + '"' + (item.id === 13 ? ' selected' : '')
      + '>' + item.name + '</option>').join('');
    host.innerHTML = '<form class="fx-form squat-confirm" data-squat-confirmation><header><h3>核对这一组深蹲</h3><p class="fx-note">'
      + (identified ? '校正次数和逐次节奏后，可记入一次实际训练。' : '手动填写实际次数。节奏可以留空。')
      + '只保存已确认的训练数据，视频留在当前设备。</p></header><div class="fx-fieldgrid">'
      + '<label class="fx-field"><span>记录日期</span><input type="date" name="date" required max="' + ctx.state.today
      + '" value="' + (ctx.entryDate && ctx.entryDate <= ctx.state.today ? ctx.entryDate : ctx.state.today) + '"></label><label class="fx-field"><span>深蹲类型</span><select name="exerciseId">' + options + '</select></label>'
      + field('实际次数', 'reps', 'min="1" max="100" step="1" required value="' + Math.min(100, original.length || 1) + '"')
      + field('外加负重（公斤）', 'weight', 'min="0" max="1200" step="0.01" required value="0"')
      + field('主观强度（一级至十级）', 'effort', 'min="1" max="10" step="0.1"')
      + field('主观疲劳（一级至十级）', 'fatigue', 'min="1" max="10" step="1"')
      + '</div><details class="fx-details"' + (original.length ? ' open' : '') + '><summary>核对每次动作的节奏</summary>'
      + '<div class="squat-edit-segments"></div></details>'
      + '<div class="squat-check" data-squat-check hidden><strong role="status"></strong><span></span>'
      + '<button type="button" class="fx-btn fx-secondary" data-squat-diary>查看当日训练</button></div>'
      + '<div class="fx-form-foot"><button type="submit" class="fx-btn fx-primary"'
      + ' data-squat-save>确认并保存实际训练</button></div></form>';
    const form = host.querySelector('form');
    const count = form.elements.reps;
    const segments = form.querySelector('.squat-edit-segments');
    const save = form.querySelector('[data-squat-save]');
    const load = form.elements.weight;
    const key = crypto.randomUUID();
    let timings = original.map(rep => Object.fromEntries(phases.map(([phase]) => [phase, Math.round(rep[phase] * 100) / 100])));
    let previousExercise;
    let guard = ctx.workoutGuard;
    let history = ctx.state.workouts;
    let changed = false, blocked = false;
    const check = form.querySelector('[data-squat-check]');
    const goDiary = form.querySelector('[data-squat-diary]');
    function showCurrent() {
      const date = form.elements.date.value;
      const id = Number(form.elements.exerciseId.value);
      const matches = history.filter(row => row.date === date && row.exerciseId === id &&
        !row.failed && (row.phase || 'work') === 'work' && (row.measure || 'reps') === 'reps');
      const completed = matches.reduce((n,r) => n + r.completedSets,0);
      const pending = matches.reduce((n,r) => n + r.sets - r.completedSets,0);
      check.hidden = !changed && !matches.length;
      const last = matches.filter(row => row.completedSets).at(-1);
      check.querySelector('strong').textContent =
        (changed ? '计划有更新 · ' : '同动作 · ')+'已做 '+completed+' 组，待练 '+pending+' 组';
      const dose = last ? '已有 '+(last.weightUnknown ? '负重待补' : last.weight+' 公斤')+' × '+last.reps+' 次。' : '';
      check.querySelector('span').textContent = dose+(completed ? '保存会另记一组。已记过这组，请查看日记。' : '确认后会另外保存一组，原计划不变。');
      save.textContent = completed ? '确认另记一组' : changed ? '核对后保存这一组' : '确认并保存实际训练';
      goDiary.disabled = !date || !form.elements.date.validity.valid;
    }
    goDiary.onclick = async () => {
      const day = form.elements.date.value;
      if (!day || !form.elements.date.validity.valid || !ctx.isCurrent()) return;
      goDiary.disabled = true;
      try {
        await ctx.refresh();
        if (!form.isConnected || !ctx.isCurrent()) return;
        window.ByTimeTraining.selectDate(ctx,day);
        dialog.finish();
        ctx.navigate('training');
      } catch(error) {
        dialog.error(error.message);
      } finally { goDiary.disabled = false; }
    };
    form.elements.date.onchange = showCurrent;

    function updateWeight() {
      const exercise = Number(form.elements.exerciseId.value);
      const bodyweight = exercise === 13;
      if (bodyweight) load.value = '0';
      else if (previousExercise === 13) load.value = '';
      load.readOnly = bodyweight;
      previousExercise = exercise;
      showCurrent();
    }

    function updateRows() {
      if (!count.validity.valid) return;
      segments.innerHTML = Array.from({length:count.valueAsNumber}, (_, index) =>
        '<fieldset><legend>第 ' + (index + 1) + ' 次</legend><div class="squat-segment-grid">'
        + phases.map(([phase, text]) => field(text + '（秒）', phase + '-' + index,
          'min="0" max="60" step="0.01" value="' + (timings[index]?.[phase] ?? '') + '"')).join('')
        + '</div></fieldset>').join('');
    }

    function collect(count) {
      return Array.from({length:count}, (_, index) => Object.fromEntries(phases.map(([phase]) =>
        [phase, form.elements[phase + '-' + index] ? readValue(form, phase + '-' + index) : null])));
    }

    count.onchange = () => {
      if (!count.validity.valid) return;
      timings = collect(count.valueAsNumber);
      updateRows();
    };
    form.elements.exerciseId.onchange = updateWeight;
    updateWeight();
    updateRows();
    form.onsubmit = async event => {
      event.preventDefault();
      if (save.disabled || !form.reportValidity()) return;
      const reps = count.valueAsNumber;
      const payload = {confirm:true, ...guard, requestId:key, date:form.elements.date.value,
        exerciseId:Number(form.elements.exerciseId.value), weight:readValue(form, 'weight'), reps,
        effort:readValue(form, 'effort'), fatigue:readValue(form, 'fatigue'),
        videoTiming:{source:identified?'video':'manual', segments:collect(reps)}};
      save.disabled = true;
      dialog.error('');
      try {
        const result = await ctx.api('training-video/confirm', {method:'POST', body:JSON.stringify(payload)});
        dialog.finish();
        try {
          await ctx.refresh();
          ctx.toast?.(result.repeated ? '这组已记过，未重复添加。' : '已保存这一组深蹲。');
        } catch { ctx.toast?.('已保存，刷新后查看这一组。'); }
      } catch (error) {
        if (!form.isConnected) return;
        if (error.status !== 409) { dialog.error(error.message); return; }
        // Keep the unsubmitted timing edits. A new grant cannot inherit them.
        try {
          const fresh = await ctx.api('state');
          if (!form.isConnected) return;
          if (!fresh.workoutRevision || fresh.journalVersion !== guard.journalVersion || fresh.mode !== ctx.mode) {
            blocked = true;
            dialog.error('档案或日记授权已变化，请关闭后重新核对。');
            return;
          }
          if (guard.workoutRevision === fresh.workoutRevision) {
            blocked = true;
            dialog.error(error.message);
            return;
          }
          guard = {journalVersion:fresh.journalVersion, workoutRevision:fresh.workoutRevision};
          history = fresh.workouts;
          changed = true;
          showCurrent();
          requestAnimationFrame(() => save.scrollIntoView({block:'nearest'}));
        } catch { dialog.error('未能读取最新记录，请保留当前表单，稍后重试。'); }
      } finally {
        save.disabled = blocked;
      }
    };
    return form;
  }

  function open(ctx) {
    const dialog = window.ByTimeFeatures.layer('深蹲节奏分析', '本机视频',
      '<p class="fx-copy">用固定机位从侧面拍摄一人，头到脚完整入镜。片段开始和结束时各留一小段站立画面。</p>'
      + '<label class="fx-file">选择深蹲视频<input type="file" accept="video/*,.mov,.m4v" data-squat-file></label>'
      + '<button type="button" class="lv-entry" data-action="lift-video">硬拉、卧推等动作的关键帧分析 ›</button>'
      + '<p class="fx-note">每次可分析 ' + MIN_SECONDS + ' 至 ' + MAX_SECONDS + ' 秒，视频只在本机浏览器处理。</p>'
      + '<video class="fx-video squat-video" muted playsinline controls data-squat-video aria-label="深蹲视频回看" hidden></video>'
      + '<div class="squat-actions" hidden><button type="button" class="fx-btn fx-primary" data-squat-analyze>分析深蹲</button>'
      + '<button type="button" class="fx-btn fx-secondary" data-squat-cancel hidden>停止分析</button></div>'
      + '<progress data-squat-progress aria-label="视频分析进度" max="1" hidden></progress>'
      + '<p data-squat-status class="fx-note" role="status"></p><section class="squat-results" aria-label="深蹲节奏结果"></section>'
      + (ctx?.state ? '<button type="button" class="fx-btn fx-secondary" data-squat-manual>手动记一组</button><div data-squat-editor></div>' : ''));
    const query = s => dialog.body.querySelector(s);
    const input = query('[data-squat-file]');
    const video = query('[data-squat-video]');
    const controls = query('.squat-actions');
    const analyze = query('[data-squat-analyze]');
    const cancel = query('[data-squat-cancel]');
    const meter = query('[data-squat-progress]');
    const status = query('[data-squat-status]');
    const host = query('.squat-results');
    const manual = query('[data-squat-manual]');
    const editor = query('[data-squat-editor]');
    let currentUrl;
    let controller;
    let probingDuration = false;
    input.onchange = () => {
      const file = input.files?.[0];
      if (!file) return;
      dialog.error('');
      if (file.size > MAX_FILE_BYTES || !file.size) {
        dialog.error('请选择小于二百兆字节的视频。');
        input.value = '';
        return;
      }
      if (currentUrl) URL.revokeObjectURL(currentUrl);
      currentUrl = URL.createObjectURL(file);
      dialog.urls.push(currentUrl);
      probingDuration = false;
      video.src = currentUrl;
      video.hidden = false;
      controls.hidden = true;
      status.textContent = '正在读取视频…';
      host.replaceChildren();
      editor?.replaceChildren();
    };
    function showDuration() {
      if (video.readyState < 1 || probingDuration || controller) return;
      if (!video.videoWidth || !video.videoHeight) {
        controls.hidden = true;
        status.textContent = '';
        dialog.error('这个文件里没有可读取的画面，请选择训练视频。');
        return;
      }
      const supported = Number.isFinite(video.duration) && video.duration >= MIN_SECONDS && video.duration <= MAX_SECONDS;
      controls.hidden = !supported;
      status.textContent = supported ? '视频已就绪。' : '可手动回看。分析前请将视频裁成 ' + MIN_SECONDS + ' 至 ' + MAX_SECONDS + ' 秒。';
    }
    video.ondurationchange = showDuration;
    video.onloadedmetadata = () => {
      if (video.duration !== Infinity) {
        showDuration();
        return;
      }
      // Some browser recordings do not include the duration in WebM metadata.
      const source = currentUrl;
      probingDuration = true;
      const finish = () => {
        video.removeEventListener('seeked', finish);
        clearTimeout(probeTimeout);
        if (!dialog.dialog.isConnected || source !== currentUrl) return;
        probingDuration = false;
        video.currentTime = 0;
        showDuration();
      };
      const probeTimeout = setTimeout(finish, 3500);
      video.addEventListener('seeked', finish, {once: true});
      video.currentTime = MAX_SECONDS + 1;
    };
    video.onerror = () => {
      controls.hidden = true;
      status.textContent = '';
      dialog.error('浏览器无法播放这一视频。可转为常见视频格式后再试。');
    };
    video.onplay = () => {
      if (controller) video.pause();
    };
    dialog.dialog.addEventListener('close', () => {
      controller?.abort();
      video.pause();
      video.removeAttribute('src');
      video.load();
    }, {once: true});
    cancel.onclick = () => controller?.abort();
    if (manual) manual.onclick = () => {
      dialog.error('');
      workoutEditor(editor, ctx, dialog);
      editor.querySelector('[name="reps"]').focus({preventScroll:true});
    };
    analyze.onclick = async () => {
      if (controller || probingDuration || controls.hidden) return;
      controller = new AbortController();
      const {signal} = controller;
      video.pause();
      input.disabled = analyze.disabled = true;
      if (manual) manual.disabled = true;
      video.controls = false;
      meter.hidden = cancel.hidden = false;
      meter.value = 0;
      dialog.error('');
      status.textContent = '正在加载本机姿态模型…';
      host.replaceChildren();
      editor?.replaceChildren();
      try {
        const result = await inspectVideo(video, progress => {
          meter.value = progress;
          status.textContent = '正在分析深蹲片段 · ' + Math.floor(progress * 100) + '%';
        }, signal);
        if (signal.aborted || !dialog.dialog.isConnected) return;
        status.textContent = '分析完成';
        showResults(host, result, video);
        if (editor && result.status === 'ok') workoutEditor(editor, ctx, dialog, result);
        video.currentTime = result.reps[0]?.start ?? 0;
      } catch (error) {
        if (!dialog.dialog.isConnected) return;
        if (!signal.aborted) dialog.error(error.message || '暂时无法完成视频分析。');
        status.textContent = signal.aborted ? '已停止。可以重新开始分析。' : '';
      } finally {
        input.disabled = analyze.disabled = false;
        if (manual) manual.disabled = false;
        video.controls = true;
        meter.hidden = cancel.hidden = true;
        controller = null;
      }
    };
  }

  window.ByTimeSquat = Object.freeze({open, analyzeSamples, inspectVideo, createDetector, seek, sampleRate:SAMPLES_PER_SECOND});
})();
