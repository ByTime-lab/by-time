// Isolated two-day diary. No production data, browser credentials or network.
import assert from 'node:assert/strict';
import {createAgent} from '../integrations/chatgpt/diary-agent.mjs';
import {diarySession} from '../integrations/chatgpt/diary-client.mjs';

export async function pairContract({send,automatic,schemas},adapter,desktop,stage){
  stage('跨日临时档案');
  const {host,loseReply}=adapter(send);
  host.getAccess().inputSchemas=await schemas();
  const session=diarySession(host),today=await session.connect();
  const yesterday=new Date(Date.parse(today)-86400000).toISOString().slice(0,10);
  const pc=desktop(automatic),agent=createAgent(host),yes={confirm:true};
  let rows=null,count=0;
  async function verify(label,expected,op='sync'){
    stage(label+' · 本机');
    const {days}=await pc.open({clock:'16:10',op});
    const ids=days.map(d=>d.row);
    if(!rows)rows=ids;
    assert.deepEqual(ids,rows);
    assert.equal(new Set(ids).size,2);
    for(const [i,d] of days.entries()){
      stage(label+' · 日期与版本');
      assert.equal(d.date,i===0?today:yesterday);
      const r=await agent.execute({intent:'balance',mode:'read',date:d.date});
      assert.equal(r.status,'read');assert.equal(d.version,r.version);
      assert.equal(r.chart.mealIds.length,1);
      assert.equal(d.actual.kcal,expected[i]);
      for(const field of ['actual','reserved','remaining','available'])for(const k of ['kcal','protein','carbs','fat']){
        stage(label+' · '+field+' · '+k);
        assert.equal(d[field][k],r.chart[field][k]);
      }
    }
    count++;
  }
  try{
    await send('set_targets',{date:yesterday,targets:{kcal:2200,protein:140,carbs:240,fat:80}});
    assert.deepEqual(await pc.open({day:today,pair:true}),{ready:true});
    for(const [date,grams] of [[yesterday,200],[today,180]]){
      const recorded=await agent.execute({intent:'meal',mode:'apply',date,slot:'午餐',
        items:[{foodId:1,grams},{foodId:2,grams:120}]},yes);
      assert.equal(recorded.status,'saved');
    }
    await verify('两餐初始',[406.8,430]);
    const corrected=await agent.execute({intent:'portion',mode:'apply',slot:'午餐',foodId:1,grams:150},yes);
    assert.equal(corrected.status,'saved');
    await verify('原餐更正',[372,430]);
    const preview=await agent.prepare({intent:'retarget',mode:'preview',date:yesterday},corrected);
    assert.equal(preview.writable,true);
    await verify('只读预览',[372,430]);
    loseReply('update_meals');
    const pending=await agent.confirm(preview,yes);
    assert.equal(pending.status,'pending');
    const saved=await agent.retry(pending,yes);
    assert.equal(saved.status,'recovered');
    await verify('两日同时更正',[406.8,372],'restart');
    await verify('重启后再取',[406.8,372],'restart');
    const back=await agent.undo(saved,yes);
    assert.equal(back.status,'saved');
    await verify('两日撤销',[372,430]);
    for(const choice of ['accept','keep']){
      stage('一次新的改量');
      const grams=choice==='accept'?130:105;
      const changed=await agent.execute({intent:'portion',mode:'apply',slot:'午餐',foodId:1,grams},yes);
      assert.equal(changed.status,'saved');
      const next=await agent.prepare({intent:'retarget',mode:'preview',date:yesterday},changed);
      assert.equal(next.writable,true);
      const kcal=choice==='accept'?348.8:319.8;
      await verify('同步后断开',[kcal,choice==='accept'?430:348.8]);
      const offline=await pc.open({clock:'16:10',op:'offline'});
      assert.deepEqual(offline.days.map(d=>d.actual.kcal),[kcal,325.6]);
      stage('私有日记和本机均编辑');
      assert.equal((await agent.confirm(next,yes)).status,'saved');
      stage('两日都保留待裁决');
      const comparison=await pc.open({clock:'16:12',op:'compare'});
      assert.deepEqual(comparison.days,offline.days);
      await verify('选择后两日回读',[372,choice==='accept'?348.8:325.6],choice);
      await verify('选后重启无重复',[372,choice==='accept'?348.8:325.6],'restart');
    }
    return count;
  }finally{await pc.close()}
}
