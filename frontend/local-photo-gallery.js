(() => {
  'use strict';

  const media = window.ByTimeLocalPhotoMedia;
  const imageExt = {'image/png': 'png', 'image/webp': 'webp'};
  const pick = (root, selector) => root.querySelector(selector);
  const textDate = media.labelDate;
  const byDate = (a, b) => a.date.localeCompare(b.date) || a.id - b.id;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => (
    {'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[ch]
  ));
  const loopback = () => location.protocol === 'http:' &&
    ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname);
  const fields = (label, name, value, today) =>
    '<label class="fx-field"><span>' + label + '</span><input type="date" name="' + name + '" value="' +
      esc(value) + '" max="' + esc(today) + '" required></label>';
  const button = (label, attribute, primary = false) =>
    '<button type="button" class="fx-btn fx-' + (primary ? 'primary' : 'secondary') + '" ' + attribute + '>' + label + '</button>';

  function open(ctx, kind, range = {}) {
    const mode = ctx.mode === 'personal' ? 'personal' : 'demo';
    const fitness = kind === 'fitness';
    const writable = fitness && mode === 'personal' && loopback();
    const route = fitness ? 'fitness-photos' : 'meal-photos';
    const title = fitness ? '健身照片' : '饮食照片';
    const today = ctx.state.today;
    const endpoint = (part = '', query = {}) => '/api/' + route + part + '?' + new URLSearchParams({mode, ...query});
    const photoUrl = photo => endpoint('/' + Number(photo.id));
    const ui = window.ByTimeFeatures.layer(title, fitness ? '健身变化记录' : '饮食相册',
      '<section class="lp-view" data-lp-browser><p class="fx-note">' +
      (fitness ? '照片仅保存在这台设备。拼图、播放和压缩包均在本机生成。' : '可选日期范围，把已保存在饮食日记里的照片排成拼图或下载压缩包。') +
      '</p>' + (writable ? '<form class="lp-add" data-lp-add>' + fields('拍摄日期', 'photo-date', today, today) +
        '<label class="fx-field"><span>选择照片</span><input type="file" name="fitness-photo" accept="image/jpeg,image/png,image/webp,image/avif,image/heic,image/heif,.heic,.heif" multiple required></label>' +
        '<button type="submit" class="fx-btn fx-primary">保存到本机</button></form>'
        : fitness && mode === 'demo' ? '<p class="lp-notice" role="status">演示档案没有健身照片。请在「我的」切换到个人档案后记录。</p>' : '') +
      '<div class="lp-range"><div class="fx-fieldgrid">' + fields('开始日期', 'photos-from', range.from || today, today) +
      fields('结束日期', 'photos-to', range.to && range.to < today ? range.to : today, today) +
      '</div>' + button('查看全部日期', 'data-lp-all') + '</div>' +
      '<p class="fx-note lp-status" data-lp-status role="status"></p>' +
      '<div class="lp-actions">' + (fitness ? button('播放健身变化', 'data-lp-play', true) : '') +
      button('生成照片拼图', 'data-lp-collage') + button('按日期打包', 'data-lp-archive') + '</div>' +
      '<section class="lp-removal" data-lp-removal hidden><p>从这台设备删除所选照片？后续拼图和压缩包也会移除它。</p>' +
      '<div class="lp-actions">' + button('保留照片', 'data-lp-keep') +
      '<button type="button" class="fx-btn fx-danger" data-lp-confirm>删除照片</button></div></section>' +
      '<div class="lp-groups" data-lp-photos></div></section>' +
      (fitness ? '<section class="lp-slides" data-lp-slides aria-label="健身变化快放" hidden>' +
        button('返回照片', 'data-lp-return') + '<img data-lp-slide alt="">' +
        '<p data-lp-caption role="status"></p><div class="lp-actions">' + button('上一张', 'data-lp-prev') +
        button('暂停', 'data-lp-pause', true) + button('下一张', 'data-lp-next') + '</div></section>' : ''));
    ui.dialog.classList.add('lp-dialog');
    const from = pick(ui.body, '[name=photos-from]'), to = pick(ui.body, '[name=photos-to]');
    const gallery = pick(ui.body, '[data-lp-photos]'), status = pick(ui.body, '[data-lp-status]');
    const collage = pick(ui.body, '[data-lp-collage]'), archive = pick(ui.body, '[data-lp-archive]');
    const play = pick(ui.body, '[data-lp-play]'), removePanel = pick(ui.body, '[data-lp-removal]');
    const add = pick(ui.body, '[data-lp-add]');
    let items = [], reading = null, generation = null;
    let saving = false, pendingRemove = null;
    let stopPlayback = () => {};

    function updateActions() {
      const busy = Boolean(reading || saving || generation);
      collage.disabled = busy || !items.length || items.length > media.collageLimit;
      archive.disabled = busy || !items.length;
      if (play) play.disabled = busy || items.length < 2;
    }

    function showGroups() {
      const groups = new Map();
      for (const photo of items) {
        if (!groups.has(photo.date)) groups.set(photo.date, []);
        groups.get(photo.date).push(photo);
      }
      gallery.innerHTML = [...groups].reverse().map(([date, photos]) =>
        '<section class="lp-day"><h3>' + esc(textDate(date)) + '<span>' + photos.length + ' 张</span></h3><div class="lp-grid">' +
        photos.map((photo, index) => {
          const label = textDate(date) + '第 ' + (index + 1) + ' 张';
          const url = esc(photoUrl(photo));
          return '<figure class="lp-photo"><a href="' + url + '" download="' + title + '-' + esc(photo.date) + '-' + Number(photo.id) +
            '.' + (imageExt[photo.mime] || 'jpg') + '" aria-label="下载' + esc(label) + '照片">' +
            '<img src="' + url + '" loading="lazy" alt="' + esc(label) + '"></a>' +
            (writable ? '<figcaption><button type="button" class="photo-text" data-lp-remove="' + Number(photo.id) +
              '" aria-label="删除' + esc(label) + '照片">删除</button></figcaption>' : '') + '</figure>';
        }).join('') + '</div></section>').join('');
    }

    function render(itemsForRange) {
      items = [...itemsForRange].sort(byDate);
      if (!items.length) {
        status.textContent = '这段日期内没有已保存的照片。';
      } else {
        const days = new Set(items.map(photo => photo.date)).size;
        const limits = [
          items.length > media.collageLimit ? '拼图最多选四十八张，请缩短日期范围。' : '',
          fitness && items.length === 1 ? '有两张照片后可以播放变化。' : ''
        ].filter(Boolean).join(' ');
        status.textContent = days + ' 天 · ' + items.length + ' 张照片' + (limits ? '。' + limits : '');
      }
      showGroups();
      updateActions();
    }

    const applyRange = photos => photos.filter(photo => photo.date >= from.value && photo.date <= to.value);
    async function refresh(all = false) {
      reading?.abort();
      generation?.abort();
      const request = new AbortController();
      reading = request;
      pendingRemove = null;
      removePanel.hidden = true;
      updateActions();
      gallery.replaceChildren();
      if (!all && (!from.checkValidity() || !to.checkValidity() || from.value > to.value)) {
        reading = null;
        items = [];
        status.textContent = '请选择有效的开始和结束日期。';
        updateActions();
        return;
      }
      status.textContent = '正在读取本机照片…';
      try {
        let photos, dates;
        if (fitness) {
          const query = all ? {} : {from: from.value, to: to.value};
          const result = await ctx.api('fitness-photos?' + new URLSearchParams(query), {signal: request.signal});
          ({items: photos, dates} = result);
        } else {
          photos = ctx.state.mealPhotos ?? [];
          dates = photos;
        }
        if (!ui.dialog.isConnected || reading !== request) return;
        if (all) {
          const chronological = dates.map(row => row.date).sort();
          from.value = chronological[0] || today;
          to.value = chronological.at(-1) || today;
        }
        render(applyRange(photos));
      } catch (error) {
        if (!ui.dialog.isConnected || reading !== request) return;
        items = [];
        status.textContent = error.message || '暂时无法读取本机相册。';
      } finally {
        if (reading === request) {
          reading = null;
          updateActions();
        }
      }
    }

    function download(url, name) {
      const link = document.createElement('a');
      link.href = url;
      link.download = name;
      document.body.append(link);
      link.click();
      link.remove();
    }

    from.onchange = to.onchange = () => refresh();
    pick(ui.body, '[data-lp-all]').onclick = () => refresh(true);
    archive.onclick = () => {
      if (!loopback() || archive.disabled) return;
      const suffix = from.value + (from.value === to.value ? '' : '至' + to.value);
      download(endpoint('/archive', {from: from.value, to: to.value}), '步时-' + title + '-' + suffix + '.zip');
    };
    collage.onclick = async () => {
      if (!loopback() || collage.disabled) return;
      ui.error('');
      const controller = new AbortController(), oldLabel = collage.textContent;
      const suffix = from.value + (from.value === to.value ? '' : '至' + to.value);
      generation = controller;
      collage.textContent = '正在拼图…';
      updateActions();
      try {
        const blob = await media.collage(items, {title: '步时 · ' + title, urlFor: photoUrl, signal: controller.signal});
        if (!ui.dialog.isConnected || controller.signal.aborted) return;
        const url = URL.createObjectURL(blob);
        download(url, '步时-' + title + '拼图-' + suffix + '.jpg');
        setTimeout(() => URL.revokeObjectURL(url), 1500);
      } catch (error) {
        if (error.name !== 'AbortError' && ui.dialog.isConnected) ui.error(error.message || '拼图生成失败。');
      } finally {
        generation = null;
        collage.textContent = oldLabel;
        updateActions();
      }
    };
    if (writable) {
      add.onsubmit = async event => {
        event.preventDefault();
        if (saving || !add.reportValidity()) return;
        const date = add.elements['photo-date'].value;
        const input = add.elements['fitness-photo'], files = [...input.files];
        if (!files.length || files.length > 8) {
          ui.error('每次请选择一至八张照片。');
          return;
        }
        ui.error('');
        saving = true;
        const controls = [...add.elements];
        controls.forEach(control => control.disabled = true);
        updateActions();
        status.textContent = '正在准备照片…';
        let saved = 0;
        let uploadError = '';
        try {
          const prepared = [];
          for (const file of files) {
            if (!ui.dialog.isConnected) return;
            prepared.push(await media.prepare(file));
          }
          for (const blob of prepared) {
            if (!ui.dialog.isConnected) return;
            const response = await fetch(endpoint('', {date}), {
              method: 'POST', headers: {'Content-Type': blob.type}, body: blob, mode: 'same-origin', redirect: 'error'
            });
            if (!response.ok) {
              const problem = await response.json().catch(() => ({}));
              throw Error(problem.error || '保存失败，请重试。');
            }
            saved++;
          }
          input.value = '';
          ctx.toast?.('照片已归档到 ' + textDate(date));
        } catch (error) {
          uploadError = (saved ? '前 ' + saved + ' 张已保存。' : '') + (error.message || '暂时无法保存照片。');
        } finally {
          saving = false;
          controls.forEach(control => control.disabled = false);
          if (ui.dialog.isConnected) {
            if (saved && (date < from.value || date > to.value)) from.value = to.value = date;
            await refresh();
            if (uploadError) ui.error(uploadError);
          }
        }
      };
      gallery.onclick = event => {
        const trigger = event.target.closest('[data-lp-remove]');
        if (!trigger) return;
        pendingRemove = Number(trigger.dataset.lpRemove);
        removePanel.hidden = false;
        pick(removePanel, '[data-lp-keep]').focus({preventScroll: true});
        removePanel.scrollIntoView({block: 'nearest'});
      };
      pick(removePanel, '[data-lp-keep]').onclick = () => {
        const trigger = pick(gallery, '[data-lp-remove="' + pendingRemove + '"]');
        pendingRemove = null;
        removePanel.hidden = true;
        trigger?.focus({preventScroll: true});
      };
      const confirm = pick(removePanel, '[data-lp-confirm]');
      confirm.onclick = async () => {
        if (!pendingRemove) return;
        confirm.disabled = true;
        try {
          await ctx.api('fitness-photos/' + pendingRemove, {method: 'DELETE'});
          await refresh();
          ctx.toast?.('照片已删除');
          from.focus({preventScroll: true});
        } catch (error) {
          ui.error(error.message);
        } finally {
          confirm.disabled = false;
        }
      };
    }

    if (play) {
      const browser = pick(ui.body, '[data-lp-browser]');
      const player = pick(ui.body, '[data-lp-slides]');
      const frame = pick(player, '[data-lp-slide]'), caption = pick(player, '[data-lp-caption]');
      const pause = pick(player, '[data-lp-pause]'), back = pick(player, '[data-lp-return]');
      let position = 0, timer = null, film = [];
      stopPlayback = () => {
        clearInterval(timer);
        timer = null;
        pause.textContent = '继续播放';
      };
      function step(offset) {
        if (player.hidden || !ui.dialog.isConnected || !film.length) return;
        position = (position + offset + film.length) % film.length;
        const photo = film[position];
        frame.src = photoUrl(photo);
        frame.alt = textDate(photo.date) + '的健身照片';
        caption.textContent = textDate(photo.date) + ' · ' + (position + 1) + ' / ' + film.length;
      }
      function startPlayback() {
        pause.textContent = '暂停';
        timer = setInterval(() => {
          if (position === film.length - 1) stopPlayback();
          else step(1);
        }, 1500);
      }
      play.onclick = () => {
        if (play.disabled || !loopback()) return;
        stopPlayback();
        ui.error('');
        film = items;
        position = 0;
        browser.hidden = true;
        player.hidden = false;
        step(0);
        startPlayback();
        pause.focus({preventScroll: true});
      };
      back.onclick = () => {
        stopPlayback();
        frame.removeAttribute('src');
        player.hidden = true;
        browser.hidden = false;
        play.focus({preventScroll: true});
      };
      pause.onclick = () => {
        if (timer) stopPlayback();
        else {
          if (position === film.length - 1) step(1);
          startPlayback();
        }
      };
      pick(player, '[data-lp-prev]').onclick = () => { stopPlayback(); step(-1); };
      pick(player, '[data-lp-next]').onclick = () => { stopPlayback(); step(1); };
      frame.onerror = () => {
        if (!player.hidden) {
          stopPlayback();
          ui.error('无法读取这张照片。可以切换下一张。');
        }
      };
    }
    ui.dialog.addEventListener('close', () => {
      reading?.abort();
      generation?.abort();
      stopPlayback();
    }, {once: true});
    if (loopback()) refresh(!range.from);
    else {
      status.textContent = '请从步时本机窗口使用照片功能。';
      updateActions();
    }
  }

  window.ByTimePhotoGallery = Object.freeze({open});
})();
