// Optional end-to-end test driver for a locally built private Site. No listeners.
import {registerHooks} from 'node:module';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync,readdirSync} from 'node:fs';
import {createInterface} from 'node:readline';
import {extname,resolve,sep} from 'node:path';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';

const ORIGIN="https://synthetic.example.chatgpt.site";
const db=new DatabaseSync(':memory:');
for(const name of readdirSync('drizzle').filter(x=>x.endsWith('.sql')).sort()){
  db.exec(readFileSync('drizzle/'+name,'utf8'));
}
globalThis.__fixture={DB:{prepare(sql){
  const s=db.prepare(sql);
  return {bind(...args){return {
    first:async()=>s.get(...args)??null,all:async()=>({success:true,results:s.all(...args)}),
    run:async()=>({success:true,meta:s.run(...args)})
  }}};
}}};
registerHooks({resolve(id,ctx,next){
  if(id==='cloudflare:workers'){
    return {shortCircuit:true,url:'data:text/javascript,export const env=globalThis.__fixture'};
  }
  return next(id,ctx);
}});
const worker=(await import(pathToFileURL(resolve('dist/server/index.js')))).default;
const root=resolve('dist/client');
const mime={'.js':'text/javascript','.css':'text/css','.svg':'image/svg+xml','.woff2':'font/woff2'};
async function serve(msg){
  const u=new URL(msg.url);
  assert.equal(u.origin,ORIGIN);
  if(u.pathname.startsWith('/_next/')||u.pathname==='/favicon.svg'){
    const path=resolve(root,u.pathname.slice(1));
    assert.ok(path.startsWith(root+sep));
    const mimeType=mime[extname(path)];
    assert.ok(mimeType);
    return {status:200,type:mimeType,data:readFileSync(path).toString('base64')};
  }
  assert.ok(['/sync/desktop','/sync/browser','/api/sync/auto','/mcp'].includes(u.pathname));
  const request=new Request(u,{method:msg.method,headers:{...msg.headers,'oai-authenticated-user-id':'simulated-windows-only'},
    body:msg.body||undefined});
  const r=await worker.fetch(request,globalThis.__fixture,{props:{},waitUntil(){}});
  return {status:r.status,type:r.headers.get('content-type'),data:Buffer.from(await r.arrayBuffer()).toString('base64')};
}
for await(const line of createInterface({input:process.stdin})){
  try{
    const msg=JSON.parse(line);
    if(msg.name){
      const r=await serve({method:'POST',url:ORIGIN+'/mcp',headers:{'content-type':'application/json',origin:ORIGIN,accept:'*/*'},
        body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/call',params:{name:'bytime_'+msg.name,arguments:msg.args}})});
      const result=JSON.parse(Buffer.from(r.data,'base64').toString()).result;
      assert.equal(result.isError,false);
      console.log(JSON.stringify(result.structuredContent));
    }else console.log(JSON.stringify(await serve(msg)));
  }catch(err){
    console.log(JSON.stringify({error:String(err).slice(0,180)}));
  }
}
db.close();
