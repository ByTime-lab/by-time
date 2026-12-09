import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runBrowser} from './browser.mjs';

const fixture = process.env.BYTIME_SQUAT_FIXTURE;
let payload;
if (fixture) payload = (await readFile(fixture)).toString('base64');

await runBrowser(async ({js,send,view,click,wait,shot,language,url}) => {
  await view(390,844);
  await send('Page.navigate',{url});
  await wait(()=>js('!!window.ByTimeSquat && !!document.querySelector(".quick-grid")'),'深蹲入口未加载');
  const intro = await js('document.querySelector("dialog[open] [data-close]") !== null');
  if (intro) await click('dialog[open] [data-close]');
  await click('[data-action=motion]');
  await wait(()=>js('!!document.querySelector("dialog [data-squat-file]")'),'深蹲弹窗未打开');
  await language('手机深蹲弹窗');
  const blank = !payload;
  if (blank) {
    payload = await js(`(async() => {
      const canvas=document.createElement('canvas');canvas.width=240;canvas.height=160;
      const g=canvas.getContext('2d');
      const recorder=new MediaRecorder(canvas.captureStream(15),{mimeType:'video/webm'});
      const chunks=[];
      const finished=new Promise(resolve=>recorder.onstop=resolve);
      recorder.ondataavailable=e=>chunks.push(e.data);
      recorder.start();
      const start=performance.now();
      while(performance.now()-start<2100){
        g.fillStyle='#181a17';g.fillRect(0,0,240,160);
        g.fillStyle='#adef45';g.fillRect((performance.now()-start)/10,20,16,10);
        await new Promise(resolve=>setTimeout(resolve,55));
      }
      recorder.stop();await finished;
      const recorded=new Blob(chunks,{type:'video/webm'});
      const reader=new FileReader();
      return new Promise(resolve=>{reader.onload=()=>resolve(reader.result.split(',')[1]);reader.readAsDataURL(recorded)});
    })()`);
  }
  await js(`(() => {
    const video=new File([Uint8Array.from(atob(${JSON.stringify(payload)}), c=>c.charCodeAt(0))], '测试样片.webm', {type:'video/webm'});
    const data=new DataTransfer();data.items.add(video);
    const input=document.querySelector('[data-squat-file]');
    input.files=data.files;input.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  await wait(()=>js('!document.querySelector(".squat-actions").hidden'),'样片未被读取');
  await click('[data-squat-analyze]');
  await wait(()=>js('document.querySelector("[data-squat-status]").textContent==="分析完成" || !document.querySelector("dialog .fx-error").hidden'),'分析未完成',90000);
  const result=await js(`({
    error:document.querySelector('dialog .fx-error').textContent,
    count:Number(document.querySelector('[data-squat-count]')?.textContent||0),
    text:document.querySelector('.squat-results').innerText
  })`);
  assert.equal(result.error,'');
  if (blank) {
    assert.equal(result.count,0);
    assert.match(result.text,/未能跟踪/);
  } else {
    const expected=Number(process.env.BYTIME_SQUAT_EXPECTED||1);
    assert.equal(result.count,expected,result.text);
    assert.match(result.text,/下蹲约 [0-9.]+ 秒.*起身约 [0-9.]+ 秒/s);
    await click('[data-squat-rep="0"]');
    const focused = await js('document.activeElement.matches("[data-squat-video]")');
    assert.equal(focused,true);
  }
  await language('手机深蹲分析结果');
  await shot(blank?'squat-no-pose':'squat-timing');
  console.log('通过 真实浏览器本地模型与深蹲分析结果', result.count);
});
