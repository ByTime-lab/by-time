import test from "node:test"
import assert from "node:assert/strict"
import contract from "./profile.json" with {type:"json"}
import {profilePatch,profileClient} from "./profile.mjs"

const date = "2025-05-14"
const baseline = {date,version:0,measurements:{heightCm:{date:"2025-05-10",value:168}}}

test("个人信息可只读，写入必须指定日期和版本",()=>{
  const [read,write] = contract.tools
  assert.equal(read.name,"bytime_profile")
  assert.equal(read.annotations.readOnlyHint,true)
  assert.equal(write.name,"bytime_update_profile")
  assert.equal(write.annotations.readOnlyHint,false)
  assert.equal(write.annotations.destructiveHint,true)
  assert.deepEqual(write.inputSchema.required,["date","version"])
  for (const t of contract.tools) assert.equal(t.inputSchema.additionalProperties,false)
})

test("使用虚构数据验证读取、预览和更新的调用边界",async()=>{
  const calls = []
  const client = profileClient(async request=>{
    calls.push(request)
    return {structuredContent:baseline}
  })
  const view = await client.read(date)
  await client.preview(date)
  assert.deepEqual(calls,[{name:"bytime_profile",arguments:{date}},{name:"bytime_next_plan",arguments:{date}}])
  const changes = {measurements:{weightKg:64.5},goals:{trainingDays:3,nutritionMode:"自动"},maxima:{"bench-max":42.5}}
  await client.update(view,changes)
  assert.deepEqual(calls[2],{name:"bytime_update_profile",arguments:{date,version:0,...changes}})
  assert.equal(view.measurements.heightCm.value,168)
})

test("不传旧测量值、空字段、账号、附件或越界数据",()=>{
  const change = {measurements:{bodyFatPct:20}}
  assert.deepEqual(profilePatch(baseline,change),{date,version:0,...change})
  for (const patch of [{},null,{date},{version:1},{owner:"another"},{measurements:{}},
    {measurements:{weightKg:null}},{measurements:{photo:"x"}},{measurements:{heightCm:NaN}},
    {goals:{goal:" "}},{goals:{trainingDays:3.5}},{goals:{nutritionMode:"其他"}},
    {maxima:{"squat-max":20.005}},{maxima:{"bench-max":-1}}])
    assert.throws(()=>profilePatch(baseline,patch),TypeError)
  for (const snapshot of [{date},{date,version:-1},{date:"2025-02-29",version:0}])
    assert.throws(()=>profilePatch(snapshot,change),TypeError)
})

test("冲突时等待重新读取，不以新版本自动覆盖",async()=>{
  let writes = 0
  const client = profileClient(async()=>{writes++;return {isError:true}})
  await assert.rejects(client.update(baseline,{goals:{goal:"running"}}),/重新读取/)
  assert.equal(writes,1)
})
