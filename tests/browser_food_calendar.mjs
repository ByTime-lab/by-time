import assert from 'node:assert/strict';
import {runBrowser} from './browser.mjs';

await runBrowser(async ({js,send,view,wait,click,language,shot,url})=>{
  await view(1440,950);
  await send('Page.navigate',{url});
  await wait(()=>js('Boolean(window.ByTimeNutrition)'),'饮食日历未加载');
  const call=async (route,method='GET',value)=>{
    return js(`(async()=>{
      const response=await fetch(${JSON.stringify('/api/'+route+(route.includes('?')?'&':'?')+'mode=demo')},{
        method:${JSON.stringify(method)},headers:{'Content-Type':'application/json'},
        body:${value===undefined?'undefined':JSON.stringify(JSON.stringify(value))}
      });
      const result=await response.json();
      if(!response.ok)throw Error(result.error||response.status);
      return result;
    })()`);
  };
  const {today}=await call('state');
  const original=(await call('meals?date='+today)).items;
  for(const meal of original)await call('meals/'+meal.id,'DELETE');
  const dishes=['菌菇炖鸡杂粮饭','西红柿炒鸡蛋','香煎黑椒鸡腿排','清蒸冬菇鱼片'];
  await call('meals','POST',{date:today,name:'午餐',dishes:[
    {name:dishes[0],items:[{foodId:1,grams:125}]},{name:dishes[1],items:[{foodId:3,grams:100}]},
    {name:dishes[2]},{name:dishes[3],items:[{foodId:4,grams:100}]}
  ]});
  await call('nutrition-day','PUT',{date:today,completed:true});
  const energy=(await call('energy?date='+today+'&days=1')).items[0];
  assert.equal(energy.status,'unknown');
  assert.equal(energy.nutritionComplete,false);
  await send('Page.navigate',{url:url+'/?calendar-check=1#nutrition'});
  await wait(()=>js('document.querySelector(".nut-details .nut-meal")?.textContent.includes("菌菇炖鸡杂粮饭")'),'菜品卡未显示');
  await wait(()=>js('document.querySelector(".nut-details")?.textContent.includes("已知营养")'),'每日目标与营养状态尚未加载');
  const selected='.nut-calendar .nut-cell[aria-pressed=true]';
  const current=await js(`(()=>{
    const cell=document.querySelector(${JSON.stringify(selected)});
    return {dishes:[...cell.querySelectorAll('.nut-cell-info>span')].map(s=>s.textContent),count:cell.querySelector('.nut-cell-more')?.textContent,
      label:cell.getAttribute('aria-label'),title:cell.title,today:cell.getAttribute('aria-current')};
  })()`);
  const detailsText=await js('document.querySelector(".nut-details").innerText');
  assert.deepEqual(current.dishes,dishes.slice(0,2));
  assert.equal(current.count,'＋2');
  assert.equal(current.today,'date');
  assert.match(current.label,/今天.*营养待补/);
  for(const dish of dishes){
    assert.ok(current.label.includes(dish),dish+'没有显示在月历的无障碍名称');
    assert.ok(current.title.includes(dish),dish+'没有显示在月历悬停提示');
    assert.ok(detailsText.includes(dish),dish+'没有显示在当天详情');
  }
  assert.equal(await js('document.querySelectorAll(".nut-cell:not(.nut-cell-filled) .nut-cell-more").length'),0);
  assert.equal(await js('document.querySelectorAll(".nut-calendar-legend .nut-dot").length'),4);
  assert.ok(!detailsText.includes('复用'));
  assert.ok(!detailsText.includes('米饭 125'));
  assert.ok(detailsText.includes('已知营养'));
  await language('桌面菜品日历');
  await shot('dish-calendar');
  await view(650,914);
  await language('六百五十像素菜品日历');
  const intermediate=await js(`(()=>{
    const names=[...document.querySelectorAll(${JSON.stringify(selected+' .nut-cell-info>span')})];
    const heights=[...document.querySelectorAll('.nut-month-grid .nut-cell')].map(cell=>Math.round(cell.getBoundingClientRect().height));
    return {single:names.every(el=>getComputedStyle(el).whiteSpace==='nowrap'&&getComputedStyle(el).textOverflow==='ellipsis'),
      visible:names.every(el=>el.getBoundingClientRect().height>0),heights:[...new Set(heights)]};
  })()`);
  assert.equal(intermediate.single,true);
  assert.equal(intermediate.visible,true);
  assert.equal(intermediate.heights.length,1);
  assert.ok(intermediate.heights[0]>=50&&intermediate.heights[0]<=70);
  await shot('dish-calendar-650');
  await click('.nut-calendar .nut-cell[aria-pressed=true]');
  await wait(()=>js('document.activeElement.classList.contains("nut-details")'),'展开日期后未聚焦明细');
  await shot('dish-details');
  for(const width of [390,320]){
    await view(width,914);
    await js('window.scrollTo(0,0)');
    await wait(()=>js('Boolean(document.querySelector(".nut-week-day[aria-pressed=true]")?.getClientRects().length)'),'窄屏周菜品未显示');
    const mobile=await js(`(()=>{
      const menu=document.querySelector('.nut-week-day[aria-pressed=true]');
      return {dishNames:[...menu.querySelectorAll('.nut-week-dishes>span')].map(s=>s.textContent),
        count:menu.querySelector('.nut-week-dishes>small').textContent,label:menu.getAttribute('aria-label')};
    })()`);
    assert.deepEqual(mobile.dishNames,dishes.slice(0,3));
    assert.equal(mobile.count,'＋1 道');
    assert.ok(mobile.label.includes(dishes[3]));
    await language('手机菜品日历 '+width);
    if(width===390)await shot('dish-calendar-mobile');
  }
  await click('.nut-week-day[aria-pressed=true]');
  await wait(()=>js('document.activeElement.classList.contains("nut-details")'),'周视图未聚焦日期明细');
  const previous=new Date(Date.parse(today+'T00:00:00Z')-86400000).toISOString().slice(0,10);
  if(previous.slice(0,7)!==today.slice(0,7))await click('[data-n-shift="-1"]');
  await click('.nut-cell[data-n-day="'+previous+'"]');
  assert.equal(await js(`document.querySelector(${JSON.stringify(selected)}).getAttribute('aria-current')`),null);
  await click('.nut-details [data-journal-route=training]');
  await wait(()=>js('document.querySelector("[data-bt-day][aria-pressed=true]")?.dataset.btDay==='+JSON.stringify(previous)),'饮食到训练未保留日期');
  await click('[data-journal-route=nutrition]');
  await wait(()=>js('document.querySelector(".nut-cell[aria-pressed=true]")?.dataset.nDay==='+JSON.stringify(previous)),'从训练回饮食未保留日期');
});
