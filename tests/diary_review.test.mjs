import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";
import test from "node:test";

// Minimal in-memory UI for the diary page. No real profile, network, clipboard or window.
function setup(){
  const make=()=>({children:[],append(...nodes){this.children.push(...nodes)},setAttribute(){},before(node){this.panel=node}});
  const fields=new Map();
  const getElementById=id=>{
    if(!fields.has(id))fields.set(id,make());
    return fields.get(id);
  };
  const opened=[],copied=[];
  const source=readFileSync(new URL("../frontend/diary.js",import.meta.url),"utf8");
  assert.ok(source.includes("period(7);run(refresh);"));
  const script=source.replace("period(7);run(refresh);","state={connection:binding};");
  const origin="https://example.chatgpt.site";
  const navigator={clipboard:{async writeText(s){copied.push(s)}}};
  runInNewContext(script,{binding:{origin},navigator,
    document:{getElementById,createElement:make,querySelectorAll:()=>[]},
    window:{addEventListener(){},open(...args){opened.push(args)}}});
  const [row,,actions,status]=getElementById("select").panel.children;
  return {open:row.children[1].onclick,actions:actions.children,status,origin,
    field:getElementById("origin"),opened,copied,navigator};
}
test("三类指令不包含个人档案或地址，剪贴板不可用时显示原文",async()=>{
  const s=setup();
  assert.equal(s.actions.length,3);
  for(const a of s.actions)await a.onclick();
  assert.equal(s.copied.length,3);
  assert.equal(s.opened.length,0);
  for(const text of s.copied){
    assert.match(text,/暂不新增/);
    assert.ok(!text.includes(s.origin));
  }
  delete s.navigator.clipboard;
  await s.actions[0].onclick();
  assert.equal(s.status.textContent,s.copied[0]);
});
test("分析窗口只访问绑定站点的固定页面，拒绝其他地址且不建立同步通道",()=>{
  const s=setup();
  for(const target of ["http://example.chatgpt.site","https://other.chatgpt.site",s.origin+"/other","https://example.chatgpt.site.invalid"]){
    s.field.value=target;
    s.open();
    assert.equal(s.opened.length,0);
  }
  s.field.value=s.origin+"/";
  s.open();
  assert.deepEqual(s.opened,[[s.origin+"/#review","_blank","noopener,noreferrer"]]);
  assert.equal(s.copied.length,0);
});
