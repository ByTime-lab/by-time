(() => {
  'use strict';

  const FORMATS = ['image/jpeg', 'image/png', 'image/webp', 'image/avif', 'image/heic', 'image/heif'];
  const JPEG_LIMIT = 5 * 1024 * 1024;
  const collageLimit = 48;
  const labelDate = value => {
    const [year, month, day] = value.split('-').map(Number);
    return year + '年' + month + '月' + day + '日';
  };
  const jpeg = (canvas, quality) => new Promise((resolve, reject) => {
    canvas.toBlob(blob => {
      if (blob?.type === 'image/jpeg') resolve(blob);
      else reject(Error('无法生成图片，请重试。'));
    }, 'image/jpeg', quality);
  });

  async function prepare(file) {
    if (!FORMATS.includes(file.type) && !/\.(jpe?g|png|webp|avif|heic|heif)$/i.test(file.name)) {
      throw Error('请选择常见格式的照片。');
    }
    if (file.size > 32 * 1024 * 1024) throw Error('单张原图请控制在三十二兆字节以内。');
    let bitmap;
    try {
      bitmap = await createImageBitmap(file, {imageOrientation: 'from-image'});
    } catch {
      throw Error('浏览器无法打开这张照片，可先将其转换为常见图片格式。');
    }
    try {
      const scale = Math.min(1, 1920 / Math.max(bitmap.width, bitmap.height));
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.round(bitmap.width * scale));
      canvas.height = Math.max(1, Math.round(bitmap.height * scale));
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const image = await jpeg(canvas, .88);
      if (image.size > JPEG_LIMIT) throw Error('处理后的照片仍然过大，请先缩小照片。');
      return image;
    } finally {
      bitmap.close();
    }
  }

  function align(bitmap, ctx, x, y, width, height) {
    const scale = Math.min(width / bitmap.width, height / bitmap.height);
    const w = bitmap.width * scale, h = bitmap.height * scale;
    ctx.drawImage(bitmap, x + (width - w) / 2, y + (height - h) / 2, w, h);
  }

  async function collage(photos, {title, urlFor, signal}) {
    if (!photos.length || photos.length > collageLimit) throw Error('请选一至四十八张照片所在的日期范围。');
    const columns = Math.min(photos.length, photos.length <= 6 ? 3 : 4);
    const width = 352, imageHeight = 280, tileHeight = imageHeight + 36, gap = 14, pad = 22, header = 98;
    const canvas = document.createElement('canvas');
    canvas.width = columns * width + (columns - 1) * gap + 2 * pad;
    canvas.height = header + Math.ceil(photos.length / columns) * (tileHeight + gap) + pad - gap;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#151b16';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = '#b1ef6b';
    ctx.fillRect(pad, 20, 52, 4);
    ctx.font = '700 29px "Microsoft YaHei UI", sans-serif';
    ctx.fillStyle = '#f3f6ee';
    ctx.fillText(title, pad, 58);
    ctx.font = '500 15px "Microsoft YaHei UI", sans-serif';
    ctx.fillStyle = '#adbaad';
    const first = photos[0].date, last = photos.at(-1).date;
    ctx.fillText(labelDate(first) + (last === first ? '' : ' 至 ' + labelDate(last)) + ' · ' + photos.length + ' 张', pad, 82);

    for (const [index, photo] of photos.entries()) {
      const url = new URL(urlFor(photo), location.origin);
      if (url.origin !== location.origin) throw Error('照片只能从当前本机相册读取。');
      const response = await fetch(url, {mode: 'same-origin', redirect: 'error', signal});
      if (!response.ok) throw Error('有照片暂时无法读取，请刷新相册后重试。');
      const bitmap = await createImageBitmap(await response.blob());
      try {
        const x = pad + index % columns * (width + gap);
        const y = header + Math.floor(index / columns) * (tileHeight + gap);
        ctx.fillStyle = '#0c110e';
        ctx.fillRect(x, y, width, tileHeight);
        align(bitmap, ctx, x, y, width, imageHeight);
        ctx.fillStyle = '#212b22';
        ctx.fillRect(x, y + imageHeight, width, 36);
        ctx.font = '600 18px "Microsoft YaHei UI", sans-serif';
        ctx.fillStyle = '#eef3e8';
        ctx.fillText(labelDate(photo.date), x + 11, y + imageHeight + 24);
      } finally {
        bitmap.close();
      }
    }
    return jpeg(canvas, .92);
  }

  window.ByTimeLocalPhotoMedia = Object.freeze({prepare, collage, collageLimit, labelDate});
})();
