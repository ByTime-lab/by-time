import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {runBrowser} from './browser.mjs';

let message;
let called=0;
const model=createServer((request,response)=>{
  const chunks=[];
  request.on('data',chunk=>chunks.push(chunk));
  request.on('end',()=>{
    called++;
    message=JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1).content;
    response.writeHead(200,{'Content-Type':'application/json'}).end(JSON.stringify({choices:[{message:{content:JSON.stringify({
      goalId:'max-strength',goalReason:'优先当前训练基础',choices:[{candidate:1,sets:1,reason:'先完成较轻的组数'}],
    })}}]}));
  });
});
model.listen(0,'127.0.0.1');
await once(model,'listening');
try{
  await runBrowser(async ({js,send,url,click,wait,fill,language,view,shot})=>{
    const api=(path,method='GET',body)=>js(`fetch(${JSON.stringify('/api/'+path+'?mode=personal')},${JSON.stringify({
      method,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})
    })}).then(async response=>{const result=await response.json();if(!response.ok)throw Error(result.error);return result})`);
    await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal')"});
    await view(390,844);
    await send('Page.navigate',{url:url+'/#profile'});
    await wait(()=>js('!!document.querySelector(".tp-goal-catalog [data-planner-goal=movement-specialty]")'),'未找到专项目标');
    await api('model','PUT',{baseUrl:`http://127.0.0.1:${model.address().port}/v1`,model:'planner-fixture'});
    await api('profile','PUT',{profileRevision:(await api('state')).profileRevision,trainingDays:3});
    assert.equal(await js('document.querySelectorAll(".tp-goal-catalog [data-planner-goal]").length'),24);
    await click('[data-planner-goal=movement-specialty]');
    await fill('dialog [data-tp-setting=specialtyExerciseId]','27');
    await fill('dialog [data-tp-setting=split]','push-pull-legs');
    const preset=name=>js(`[...document.querySelectorAll('dialog [data-tp=preset]')].find(button=>button.textContent.includes(${JSON.stringify(name)}))?.dataset.tpIndex`);
    const template=await preset('胸／肩／背');
    assert.ok(template!=null,'三分化应提供胸肩背模板');
    const pending='dialog [data-tp-preview=ready]';
    const previews=()=>js(`Array.from(document.querySelectorAll('${pending} .tp-day h4'),heading=>heading.innerText)`);
    await wait(()=>js(`!!document.querySelector('${pending}')`),'选择分化后未生成未保存预览');
    const savedBefore=await api('training-planner');
    await js(`(()=>{
      const fetch=window.fetch.bind(window);
      window.fetch=async(input,options)=>{
        if(new URL(input,location.href).pathname!=='/api/training-planner/preview')return fetch(input,options);
        window.fetch=fetch;
        window.previousPreviewSignal=options.signal;
        const response=fetch(input,{...options,signal:undefined});
        await new Promise(resolve=>{window.completePreviousPreview=resolve});
        window.previousPreviewReleased=true;
        return response;
      };
    })()`);
    await click('dialog [data-tp=preset][data-tp-index="'+await preset('胸／背／腿')+'"]');
    await wait(()=>js('!!window.completePreviousPreview'),'未发出模板预览请求');
    assert.equal((await previews()).length,0,'预览读取期间应清除上一份草案');
    await click('dialog [data-tp=preset][data-tp-index="'+template+'"]');
    await wait(async()=> (await previews()).some(row=>row.includes('肩部')),'胸肩背模板未在保存前更新草案');
    const latestPreview=await previews();
    await js('window.completePreviousPreview()');
    await wait(()=>js('window.previousPreviewReleased'),'旧模板的预览响应未返回');
    assert.equal(await js('window.previousPreviewSignal.aborted'),true,'旧模板的请求应被取消');
    assert.deepEqual(await previews(),latestPreview,'慢返回的旧模板不能覆盖当前建议');
    assert.equal(await js('!!document.querySelector("dialog [data-tp=apply],dialog [data-tp=model-preview]")'),false);
    assert.deepEqual((await api('training-planner')).settings,savedBefore.settings,'预览不能保存设置');
    assert.equal((await api('state')).workouts.length,0,'预览不能创建训练记录');
    assert.equal(called,0,'预览不能访问模型');
    await language('编辑中的训练分化预览');
    assert.deepEqual(await js('[...document.querySelectorAll("dialog [data-tp-primary]")].map(select=>select.value)'),['chest','shoulders','back']);
    const optionDisabled=(day,part)=>js(`document.querySelector('dialog [data-tp-primary="${day}"] option[value="${part}"]').disabled`);
    assert.equal(await optionDisabled(2,'chest'),true);
    assert.equal(await optionDisabled(2,'shoulders'),true);
    assert.equal(await optionDisabled(2,'back'),false);
    await fill('dialog [data-tp-primary="2"]','chest');
    assert.equal(await js('document.querySelector(\'dialog [data-tp-primary="2"]\').value'),'back');
    await fill('dialog [data-tp-primary="2"]','glutes');
    assert.equal(await optionDisabled(0,'back'),false);
    assert.equal(await optionDisabled(0,'glutes'),true);
    await click('dialog .tp-sequence li:nth-child(3) summary');
    await click('dialog [data-tp-secondary=chest][data-tp-day="2"]');
    await wait(async()=> (await previews()).some(row=>row.includes('臀部')&&row.includes('胸部')),'更改主项和辅助部位未更新预览');
    assert.equal(await js('document.querySelector("dialog .tp-sequence li:nth-child(3) details").open'),true,'预览刷新不应关闭正在修改的辅助部位');
    await click('dialog [data-tp=save]');
    await wait(async()=>{
      const plan=await api('training-planner');
      return plan.settings.splitDays?.['push-pull-legs']?.[2]?.[0]==='glutes';
    },'预设分化的部位修改未保存');
    await wait(()=>js('!document.querySelector("dialog [data-tp=save]").disabled'),'等待分化保存完成');
    await fill('dialog [data-tp-setting=split]','custom');
    await click('dialog [data-tp-part=quadriceps]');
    await click('dialog [data-tp=add-day]');
    await click('dialog [data-tp-part=core][data-tp-day="1"]');
    await click('dialog [data-tp=save]');
    await wait(async()=>{
      const plan=await api('training-planner');
      return plan.settings.split==='custom'&&await js('!!document.querySelector("[data-tp-workout]")&&!document.querySelector("dialog [data-tp=save]").disabled');
    },'未生成自定义分化草案');
    const local=await api('training-planner');
    assert.deepEqual(local.settings.customDays,[['quadriceps'],['core']]);
    assert.deepEqual(local.settings.splitDays['push-pull-legs'][2],['glutes','biceps','forearms','chest']);
    assert.equal(local.settings.specialtyExerciseId,27);
    assert.equal(local.draft.days.length,2);
    assert.equal((await api('state')).workouts.length,0);
    await language('个性化训练草案手机布局');
    await shot('training-personalization');
    await click('dialog [data-tp=diary-preview]');
    await wait(()=>js('document.querySelector(".tp-consent")?.textContent.includes("本机日记模型")'),'本机日记对照没有显示单次确认');
    assert.equal(called,0,'日记对照预览不能向文字模型发送数据');
    assert.match(await js('document.querySelector(".tp-consent pre").textContent'),/接口版本 2/);
    await click('dialog [data-tp=model-preview]');
    await wait(()=>js('!!document.querySelector("[data-tp=model-generate]")&&!document.querySelector(".tp-consent").textContent.includes("本机日记模型")'),'缺少调用模型的确认');
    assert.equal(called,0,'查看摘要不得给模型发请求');
    const disclosed=await js('document.querySelector(".tp-consent pre").textContent');
    await click('[data-tp=model-generate]');
    await wait(()=>js('document.querySelector(".tp-draft h3")?.textContent==="模型建议草案"'),'未生成模型草案');
    assert.equal(called,1);
    assert.equal(message,disclosed);
    assert.equal((await api('state')).workouts.length,0,'模型建议不得自动采纳');
    await click('[data-tp-workout="0"]');
    await click('[data-tp=apply]');
    await wait(()=>js('location.hash==="#training"&&!document.querySelector("dialog[open]")'),'采纳后未回到训练');
    const {workouts}=await api('state');
    assert.equal(workouts.length,1);
    assert.equal(workouts[0].sets,1);
    assert.equal(workouts[0].completedSets,0);
    console.log('通过 24 项训练目标、分化实时预览与旧请求取消、分化保存、模型授权与单项采纳');
  });
} finally {model.close()}
