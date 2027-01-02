import assert from 'node:assert/strict';
import {once} from 'node:events';
import {createServer} from 'node:http';
import {runBrowser} from './browser.mjs';

// Real app and local HTTP transport. Synthetic peer releases each completion on demand.
const pending=[];
const peer=createServer(async(req,res)=>{
  let text='';for await(const chunk of req)text+=chunk;
  pending.push({request:JSON.parse(text),answer:completion=>{
    res.setHeader('Content-Type','application/json');
    res.end(JSON.stringify({choices:[{message:{content:JSON.stringify(completion)}}]}));
  }});
});
peer.listen(0,'127.0.0.1');await once(peer,'listening');
const baseUrl='http://127.0.0.1:'+peer.address().port+'/v1';
const answer={intent:'edit',answer:'第二组留足休息时间，其他组照旧。',choices:[],
  edits:[{row:1,slot:2,field:'rest',value:160}]};
try {
  await runBrowser(async({js,view,send,wait,click,fill,shot,url,sleep})=>{
    await view(1420,925);
    await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal')"});
    await send('Page.navigate',{url});
    const q=sel=>`document.querySelector(${JSON.stringify(sel)})`;
    const text=sel=>js(`${q(sel)}?.textContent||''`);
    const visible=sel=>js(`!!${q(sel)}?.getClientRects().length`);
    const ready=sel=>wait(()=>visible(sel),'未找到 '+sel);
    const api=(route,method='GET',data)=>js(`(async()=>{
      const r=await fetch('/api/${route}?mode=personal',{method:'${method}',headers:{'Content-Type':'application/json','X-ByTime':'training-chat'},
        body:${data?JSON.stringify(JSON.stringify(data)):'undefined'}});
      const out=await r.json();if(!r.ok)throw Error(out.error);return out;
    })()`);
    const read=()=>api('training-chat');
    const input='[data-tc-input]', submit='[data-tc=send]', stop='[data-tc-cancel]', preview='[data-tc-outbound] pre';
    await ready('[data-action=training-chat]');
    const {today}=await api('state');
    await api('workouts','POST',{exerciseId:4,sets:3,reps:5,rest:105,weight:64,date:today,notes:'不发送的内容'});
    await api('model','PUT',{baseUrl,model:'模拟文字建议'});
    const start=async()=>{
      await click('[data-action=training-chat]');
      await ready('[data-tc-engine]');
      assert.match(await text('[data-tc-scope]'),/127\.0\.0\.1/);
    };
    await start();
    const before=await read();
    const request=async(message,count)=>{
      await fill(input,message);
      await wait(async()=> (await text(preview)).includes(message),'摘要未更新');
      assert.doesNotMatch(await text(preview),/不发送的内容/);
      assert.equal(pending.length,count-1);
      await js(`${q(submit)}.click();${q(submit)}.click()`);
      await ready(stop);
      await wait(()=>pending.length===count,'模拟服务没有收到请求');
      assert.equal(JSON.parse(pending.at(-1).request.messages[1].content).问题,message);
    };
    await request('请把卧推第二组间歇放宽一些',1);
    await click(stop);
    await wait(async()=>/已停止/.test(await text('[data-tc-state]')),'停止后没有收到回执');
    await request('卧推只改第二组，歇久一点',2);
    pending[1].answer(answer);
    await ready('.tc-tools [data-tc=apply]');
    pending[0].answer({...answer,edits:[{row:1,slot:1,field:'weight',value:70}]});
    await sleep(220);
    const changed=await read();
    assert.equal(changed.savedText,before.savedText);
    assert.equal(changed.messages.length,1);
    assert.deepEqual(changed.rows.map(w=>w.rest),[105,160,105]);
    assert.ok(!await visible(stop));
    await shot('training-chat-controlled');
    await fill(input,'就按这版，给我纯文字。');
    await wait(async()=>await text(submit)==='本机处理','采用必须是本机操作');
    await click(submit);
    await ready('[data-tc=start]');
    assert.equal((await read()).savedText,changed.text);
    assert.equal(pending.length,2);
    await request('第三组的休息也延长一些',3);
    await click('.tc-dialog [data-close]');
    await sleep(220);
    pending[2].answer({...answer,edits:[{row:3,slot:0,field:'rest',value:205}]});
    await sleep(220);
    const latest=await read();
    assert.equal(latest.draft,false);
    assert.equal(latest.messages.length,2);
    assert.equal(latest.savedText,changed.text);
    await start();
    await request('只讨论一下卧推为什么要停顿？',4);
    pending[3].answer({message:'无效结构'});
    await ready('.tc-dialog .fx-error:not([hidden])');
    await ready('[data-tc-failure]:not([hidden])');
    await wait(async()=>await js(`${q(submit)}.disabled===false`),'下一次预览未就绪');
    assert.match(await text('[data-tc-failure]'),/无法核对/);
    assert.equal(await js(`${q(input)}.value`),'只讨论一下卧推为什么要停顿？');
    assert.equal((await read()).savedText,changed.text);
    await fill('[data-tc-engine]','local');
    await fill(input,'给我可复制版');
    await click(submit);
    await ready('.tc-inline[open]');
    assert.equal(pending.length,4);
    assert.equal((await read()).savedText,changed.text);
    await fill('[data-tc-engine]','text');
    await click('.tc-dialog [data-close]');
    // One historical reply from before the list parser existed. Only this
    // read is augmented; reparse, apply, undo and export use the real server.
    await view(525,782);
    await js(`(()=>{
      const original=window.fetch;
      window.fetch=async(...args)=>{
        const response=await original(...args);
        if(!String(args[0]).includes('/api/training-chat?')||!response.ok)return response;
        window.fetch=original;
        const data=await response.json();
        data.messages.push({engine:'模型',user:'停顿卧推\\n20×8 → 42.5×5\\n62.5kg 4×5，\\n高位下拉 30kg 3×8',
          reply:'没有明确指定要改的动作，保留当前计划。'});
        return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
      };
    })()`);
    await start();
    const recover='[data-tc^=retry-plan-]';
    await ready(recover);
    await fill(input,'编辑中的内容');
    await click(recover);
    assert.equal(await js(`${q(input)}.value`),'编辑中的内容');
    await fill(input,'');
    await click(recover);
    await ready('.tc-log [data-tc=apply]');
    assert.equal(await text('.tc-log [data-tc=apply]'),'应用修改');
    const recovered=await read();
    assert.equal(recovered.savedText,changed.text);
    assert.equal(recovered.total,9);
    assert.ok(recovered.draft);
    assert.equal(recovered.messages.at(-1).engine,'本机');
    await shot('training-chat-list-narrow');
    await click('.tc-log [data-tc=apply]');
    await wait(async()=>(await read()).savedText===recovered.text,'窄屏聊天没有应用清单');
    await click('[data-tc=toggle]');
    await click('.tc-tools [data-tc=undo]');
    await wait(async()=>(await read()).savedText===changed.text,'没有还原原来的训练单');
    assert.equal(pending.length,4);
    console.log('旧版失败消息可本机重做，窄窗口可在聊天中直接应用全部动作和撤销。');
    console.log('本机文字服务、预览脱敏、双击、停止、乱序、确认、关窗、非法响应和本机降级通过');
  });
  pending.length=0;
  // Start from a different empty profile. The peer sees only what the
  // consent panel shows for that turn, and cannot save a workout itself.
  await runBrowser(async({js,view,send,wait,click,fill,shot,url})=>{
    await view(1430,936);
    await send('Page.addScriptToEvaluateOnNewDocument',{source:"localStorage.setItem('bytime-mode','personal')"});
    await send('Page.navigate',{url});
    const api=(path,method='GET',data)=>js(`(async()=>{
      const r=await fetch('/api/${path}?mode=personal',{method:'${method}',headers:{'Content-Type':'application/json','X-ByTime':'training-chat'},
        body:${data?JSON.stringify(JSON.stringify(data)):'undefined'}});
      const v=await r.json();if(!r.ok)throw Error(v.error);return v;
    })()`);
    const read=()=>api('training-chat');
    const q=sel=>`document.querySelector(${JSON.stringify(sel)})`;
    const ready=sel=>wait(()=>js(`!!${q(sel)}?.getClientRects().length`),'没有看到 '+sel);
    const input='[data-tc-input]', submit='[data-tc=send]', preview='[data-tc-outbound] pre';
    await ready('[data-action=training-chat]');
    const {today}=await api('state');
    const yesterday=new Date(today+'T12:00:00Z');
    yesterday.setUTCDate(yesterday.getUTCDate()-1);
    await api('profile','PUT',{profileRevision:(await api('state')).profileRevision,equipment:'健身房',goals:['提升力量']});
    for(const [exerciseId,weight] of [[5,92.5],[6,48],[44,40]])
      await api('workouts','POST',{date:yesterday.toISOString().slice(0,10),exerciseId,sets:4,reps:6,
        weight,effort:7.5,done:true,notes:'这是私密备注'});
    await api('model','PUT',{baseUrl,model:'模拟文字建议'});
    await click('[data-action=training-chat]');
    await ready('[data-tc-engine]');
    const turn=async(message,reply)=>{
      const n=pending.length;
      await fill(input,message);
      await wait(()=>js(`${q(preview)}?.textContent.includes(${JSON.stringify(message)})`),'缺少本轮摘要');
      assert.equal(pending.length,n);
      const before=JSON.parse(await js(`${q(preview)}.textContent`));
      assert.doesNotMatch(JSON.stringify(before),/私密备注/);
      await click(submit);
      await wait(()=>pending.length===n+1,'本机接收器没有收到这一轮');
      const packet=pending.at(-1);
      assert.deepEqual(JSON.parse(packet.request.messages[1].content),before);
      packet.answer(reply);
      await wait(async()=>(await read()).messages.length===n+1,'未收到草稿 '+message);
      await ready(submit+':enabled');
      const result=await read();
      assert.equal(result.savedText,'');
      assert.equal(result.draft,true);
      assert.equal(result.messages.at(-1).engine,'模型');
      assert.doesNotMatch(result.text,/划船/);
      return [before,result];
    };
    const [a,first]=await turn('今天有70分钟，练硬拉和背，参考上次，不想做划船',{
      intent:'draft',answer:'先做硬拉，背部练下拉。',edits:[],choices:[
        {candidate:5,sets:1,reps:5,weight:45,rest:90,effort:5,phase:'warmup'},
        {candidate:5,sets:4,reps:6,weight:92.5,rest:180,effort:7,phase:'work'},
        {candidate:44,sets:4,reps:8,weight:40,rest:90,effort:7,phase:'work'}]});
    assert.equal(a.可用分钟,70);
    assert.match(a.上次实做.join(' '),/92.5kg.+RPE 7.5/);
    assert.match(a.上次实做.join(' '),/高位下拉/);
    assert.doesNotMatch(Object.values(a.候选动作).join(' '),/划船/);
    const [b,second]=await turn('只有45分钟了，主项不动',{
      intent:'edit',answer:'只压缩辅助。',edits:[{row:3,slot:0,field:'sets',value:3}],choices:[]});
    assert.equal(b.可用分钟,45);
    assert.equal(b.未采用,true);
    assert.match(b.已排除.join(' '),/划船/);
    assert.equal(b.训练单.length,first.rows.length);
    assert.equal(b.讨论摘要[0].时长,70);
    assert.ok(second.total<first.total);
    assert.deepEqual(second.rows.slice(0,2),first.rows.slice(0,2));
    const [c,third]=await turn('用大剪刀下拉',{
      intent:'edit',answer:'改用大剪刀下拉。',edits:[{row:3,slot:0,field:'replace',value:44}],choices:[]});
    assert.equal(c.可用分钟,45);
    assert.equal(c.保留主项,'传统硬拉');
    assert.match(third.text,/悍马机大剪刀下拉/);
    await shot('training-chat-model-generations');
    await fill(input,'按第二版');
    await wait(()=>js(`${q(submit)}.textContent==='本机处理'`),'确认不应发送给模型');
    await click(submit);
    await ready('[data-tc=start]');
    assert.equal((await read()).savedText,second.text);
    assert.equal((await read()).completed,0);
    assert.equal(pending.length,3);
    await fill(input,'调整硬拉 40×4→70×1');
    await wait(()=>js(`${q(submit)}.textContent==='本机处理'`),'逐档输入应在本机核对');
    await click(submit);
    await wait(async()=>/档数与当前训练单不符/.test(await js(`${q('.tc-log')}.textContent`)),'缺少歧义说明');
    assert.equal(pending.length,3);
    assert.equal((await read()).savedText,second.text);
    console.log('模拟文字服务三轮生成与调整、逐轮脱敏摘要、历史实做、时长和排除项、按版采用通过');
  });
} finally {
  peer.closeAllConnections();
  peer.close();
}
