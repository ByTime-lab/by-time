import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {runBrowser} from './browser.mjs';

const calls=[];
const provider=createServer(async (request,response)=>{
  const data=[];
  for await(const part of request)data.push(part);
  calls.push({path:request.url,body:JSON.parse(Buffer.concat(data).toString('utf8'))});
  const content=JSON.stringify({dishes:[
    {name:'鸡肉盖饭',grams:280,minGrams:200,maxGrams:350,ingredients:[
      {name:'米饭',ratio:65},{name:'鸡胸肉',ratio:35}
    ]},
    {name:'宫保鸡丁',grams:null,minGrams:null,maxGrams:null}
  ]});
  response.setHeader('content-type','application/json');
  response.end(JSON.stringify({choices:[{message:{content}}]}));
});
provider.listen(0,'127.0.0.1');
await once(provider,'listening');
try {
  await runBrowser(async ({js,send,view,click,wait,fill,submit,shot,url})=>{
    await view(390,844);
    await send('Page.navigate',{url});
    await wait(()=>js('!!document.querySelector(".quick-grid")'),'首页未打开');
    const current=()=>js('fetch("/api/state").then(r=>r.json())');
    const initial=await current();
    const config={baseUrl:'http://127.0.0.1:'+provider.address().port+'/v1',model:'',visionModel:'样例图像模型'};
    await click('#mobile-nav a[href="#profile"]');
    await click('[data-fx=service-settings]');
    await fill('dialog [name=baseUrl]',config.baseUrl);
    await fill('dialog [name=visionModel]',config.visionModel);
    await click('dialog button[type=submit]');
    await wait(()=>js('!!document.querySelector("dialog [data-test-config]")?.textContent.includes("已配置图像模型")'),'仅设置图像模型时未保存');
    assert.equal(calls.length,0);
    await click('dialog [data-close]');
    await click('#mobile-nav a[href="#home"]');
    await click('[data-action=photo]');
    await js(`(async()=>{
      const canvas=document.createElement('canvas');
      canvas.width=16;canvas.height=16;
      const ctx=canvas.getContext('2d');
      ctx.fillStyle='#d09a43';ctx.fillRect(0,0,16,16);
      const blob=await new Promise(done=>canvas.toBlob(done,'image/png'));
      const list=new DataTransfer();
      list.items.add(new File([blob],'识别测试.png',{type:'image/png'}));
      const input=document.querySelector('dialog [data-photo]');
      input.files=list.files;
      input.dispatchEvent(new Event('change',{bubbles:true}));
    })()`);
    await click('dialog [data-photo-preview-only]');
    await wait(async()=> (await current()).mealPhotoConsent===false,'仅预览选项尚未保存');
    await click('dialog [data-vision-start]');
    await wait(()=>js('!!document.querySelector("[data-vision-confirm]")'),'识别前未请求发送确认');
    assert.equal(calls.length,0);
    await click('dialog [data-vision-cancel]');
    assert.equal(calls.length,0);
    await click('dialog [data-vision-start]');
    await click('dialog [data-vision-confirm]');
    const dishName='[data-dish-name="0"]', quantity='[data-dish-portion="0"]', secondQuantity='[data-dish-portion="1"]';
    const fieldValue=selector=>js('document.querySelector('+JSON.stringify(selector)+')?.value');
    await wait(async()=>(await fieldValue(dishName))==='鸡肉盖饭','识别结果未进入草稿');
    assert.equal(calls.length,1);
    assert.equal(calls[0].path,'/v1/chat/completions');
    assert.equal(calls[0].body.model,config.visionModel);
    assert.ok(calls[0].body.messages.at(-1).content[1].image_url.url.startsWith('data:image/jpeg;base64,'));
    assert.equal((await current()).meals.length,initial.meals.length);
    assert.equal(await fieldValue(quantity),'280');
    assert.equal(await fieldValue(secondQuantity),'');
    assert.ok(await js('document.body.innerText.includes("200 至 350 克")'));
    assert.ok(await js('document.querySelector("[data-ingredient-reference]")?.textContent.includes("130 千卡")'));
    assert.ok(await js('document.querySelector("[data-ingredient-source] a")?.href.endsWith("/168878/nutrients")'));
    assert.ok(await js('document.querySelector("[data-dish-allergens]")?.textContent.includes("照片无法核实过敏原")'));
    const originalWarning = () => js('document.querySelector(\'[data-dish-allergens="1"]\')?.textContent');
    assert.match(await originalWarning(),/可能含有.*花生.*原照片识别草稿/);
    await fill('dialog [data-dish-name="1"]','自行修改的菜名');
    assert.match(await originalWarning(),/花生.*原照片识别草稿/);
    assert.equal(await fieldValue('[data-ingredient="1"] [data-part-food]'),'','含糊的鸡胸肉状态应留待手选');
    await fill('dialog [data-ingredient="1"] [data-part-search]','烤鸡胸肉');
    await fill('dialog [data-ingredient="1"] [data-part-food]','1171477');
    const selectedReference=JSON.stringify('[data-ingredient="1"] [data-ingredient-reference]');
    assert.ok(await js('document.querySelector('+selectedReference+')?.textContent.includes("165 千卡")'));
    await wait(()=>js('document.querySelector("[data-dish-energy-status]")?.textContent.includes("按照片分量约")'),'没有根据照片分量范围计算热量');
    await fill('dialog '+dishName,'红烧牛肉');
    await click('dialog [data-use-recipe]');
    assert.equal(await js('document.querySelectorAll("dialog [data-ingredient]").length'),0);
    await click('dialog [data-restore-parts]');
    assert.equal(await fieldValue('[data-ingredient="1"] [data-part-food]'),'1171477');
    await fill('dialog '+dishName,'鸡肉盖饭');
    await shot('food-vision-draft');
    await fill('dialog '+dishName,'小碗鸡肉盖饭');
    await fill('dialog '+quantity,'230');
    await fill('dialog [data-ingredient="0"] [data-part-ratio]','70');
    await fill('dialog [data-ingredient="1"] [data-part-ratio]','30');
    await wait(()=>js('!!document.querySelector("[data-summary]")?.textContent.includes("323.15")'),'草稿未按比例预览本机热量');
    assert.equal(await js('document.querySelector("[data-dish-energy-status]").textContent.includes("按照片分量约")'),false);
    await submit();
    await wait(async()=> (await current()).meals.some(m=>m.dishNames.includes('小碗鸡肉盖饭')),'已确认菜品未保存');
    const saved=await current();
    const meal=saved.meals.find(m=>m.dishNames.includes('小碗鸡肉盖饭'));
    assert.equal(meal.date,saved.today);
    assert.equal(meal.dishes[0].portionGrams,230);
    assert.deepEqual(meal.dishes[0].ingredients.map(i=>i.grams),[161,69]);
    assert.deepEqual(meal.dishes[0].ingredients.map(i=>i.foodId),[1168878,1171477]);
    assert.equal(meal.totals.kcal,323.15);
    assert.equal(saved.summary.kcal,Math.round((initial.summary.kcal+323.15)*100)/100);
    assert.equal(meal.totalsKnown,false);
    assert.equal(saved.mealPhotos.length,0);
    await wait(()=>js('Number(document.querySelector(".meter-number")?.textContent.replaceAll(",",""))>'+initial.summary.kcal),'确认餐食后首页摄入未更新');
    await click('.energy-card [data-action=meal]');
    await fill('dialog '+dishName,'米饭');
    await fill('dialog '+quantity,'100');
    await click('dialog [data-match-food]');
    await submit();
    await wait(async()=> (await current()).summary.kcal===Math.round((saved.summary.kcal+116)*100)/100,'快速食材匹配未计入首页');
    await click('#mobile-nav a[href="#nutrition"]');
    await wait(()=>js('document.querySelector(".nut-details")?.innerText.includes("小碗鸡肉盖饭")&&document.querySelector(".nut-details")?.innerText.includes("230 克")'),'保存后的菜品和克数未显示');
    console.log('通过 图像权限、资料库优先匹配、未知食材手选、比例计算与首页同步');
  });
} finally{
  provider.close();
  provider.closeAllConnections();
  await once(provider,'close');
}
