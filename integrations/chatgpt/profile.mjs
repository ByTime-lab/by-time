// 适配已登录的 MCP 客户端。此模块没有网络地址、存储或后台同步。
import contract from "./profile.json" with {type:"json"}

const writeSchema = contract.tools.find(t => t.name === "bytime_update_profile").inputSchema
const object = value => !!value && typeof value === "object" && !Array.isArray(value)

function day(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value) ||
      !Number.isFinite(Date.parse(value)) || new Date(value).toISOString().slice(0, 10) !== value)
    throw new TypeError("请按实际日期填写年、月、日")
  return value
}

// 只发送明确提供的变化项。服务端仍负责最终校验和版本冲突检查。
export function profilePatch(snapshot, changes) {
  if (!object(snapshot) || !Number.isSafeInteger(snapshot.version) || snapshot.version < 0)
    throw new TypeError("请先读取同一天的个人信息和版本")
  const args = {date:day(snapshot.date),version:snapshot.version}
  if (!object(changes) || !Object.keys(changes).length) throw new TypeError("请填写更新项")
  for (const [section,fields] of Object.entries(changes)) {
    if (!["measurements","goals","maxima"].includes(section) || !object(fields) || !Object.keys(fields).length)
      throw new TypeError("只接受本次测量、目标和实测成绩")
    const schema = writeSchema.properties[section].properties
    const out = {}
    for (const [key,value] of Object.entries(fields)) {
      if (!Object.hasOwn(schema,key)) throw new TypeError("存在未声明的字段")
      const rule = schema[key]
      if (rule.enum ? !rule.enum.includes(value) : rule.type === "string" ?
          typeof value !== "string" || !value.trim() || value.length > rule.maxLength :
          !Number.isFinite(value) || value < rule.minimum || value > rule.maximum ||
          rule.type === "integer" && !Number.isInteger(value) ||
          rule.multipleOf && Math.abs(value/rule.multipleOf - Math.round(value/rule.multipleOf)) > 1e-8)
        throw new TypeError("请核对填写的范围和单位")
      out[key] = value
    }
    args[section] = out
  }
  return args
}

export function profileClient(callTool) {
  if (typeof callTool !== "function") throw new TypeError("请传入已登录的工具调用函数")
  async function call(name,args) {
    const result = await callTool({name,arguments:args})
    if (result?.isError || !object(result?.structuredContent))
      throw new Error("未确认结果，请重新读取当天记录，核对后再操作")
    return result.structuredContent
  }
  return {
    read(date) {return call("bytime_profile",date === undefined ? {} : {date:day(date)})},
    preview(date) {return call("bytime_next_plan",date === undefined ? {} : {date:day(date)})},
    update(snapshot,changes) {return call("bytime_update_profile",profilePatch(snapshot,changes))}
  }
}
