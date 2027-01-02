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
    assert.equal((await read()).savedText,changed.text);
    await fill('[data-tc-engine]','local');
    await fill(input,'给我可复制版');
    await click(submit);
    await ready('.tc-inline[open]');
    assert.equal(pending.length,4);
    assert.equal((await read()).savedText,changed.text);
    console.log('本机文字服务、预览脱敏、双击、停止、乱序、确认、关窗、非法响应和本机降级通过');
  });
} finally {
  peer.closeAllConnections();
  peer.close();
}
