/** Shared, storage-free operations for the By Time MCP adapter. */
export type Price = { yuanPerUnit: number; unitGrams: number; riceGramsPerBowl?: number }
type Food = { name: string; foodId?: number }
type Dish = { yuan: number; parts?: (Food & { percent?: number })[] }
type Portion = Food & { grams: number }
export type Plate = { dishes: Dish[]; riceBowls?: number }
export class MealInputError extends Error {}

function requireInput(ok: unknown, message: string): asserts ok {
  if (!ok) throw new MealInputError(message)
}

function hundredths(value: number, max: number) {
  const scaled = Math.round(value * 100)
  requireInput(Number.isFinite(value) && scaled >= 1 && value <= max &&
    Math.abs(value * 100 - scaled) < 1e-7, "请核对单价、金额、比例和份量，均须为正数，最多两位小数。")
  return scaled
}

/** Distribute centigrams by largest remainder so every dish keeps its total weight. */
function divide(total: number, parts: NonNullable<Dish["parts"]>) {
  const ratios = parts.map(p => hundredths(p.percent ?? (parts.length === 1 ? 100 : 0), 100))
  requireInput(ratios.reduce((a,b) => a+b, 0) === 10000, "每道菜的食材占比应合计为100%，包含油和酱汁。")
  const result = ratios.map(n => Math.floor(n * total / 10000))
  const missing = total - result.reduce((a,b) => a+b, 0)
  const order = ratios.map((n,i) => ({ i, remainder: n * total % 10000 }))
    .sort((a,b) => b.remainder - a.remainder || a.i - b.i)
  for (const {i} of order.slice(0,missing)) result[i]++
  return parts.map(({name,foodId},i) => {
    requireInput(typeof name === "string" && name.trim() && result[i] > 0, "请核对食材名和分量。")
    return { name: name.trim(), ...(foodId === undefined ? {} : {foodId}), grams: result[i] / 100 }
  })
}

export function weighCanteen(price: Price, plate: Plate) {
  const unit = hundredths(price.unitGrams, 10000)
  const cost = hundredths(price.yuanPerUnit, 10000)
  requireInput(plate.dishes.length > 0 && plate.dishes.length <= 12, "请提供1至12项称重菜。")
  const splitRice = plate.riceBowls !== undefined
  const dishes = plate.dishes.map(({yuan,parts}) => {
    const cents = hundredths(yuan, 10000)
    const mass = Math.floor((cents * unit + Math.floor(cost / 2)) / cost)
    requireInput(mass > 0 && mass <= 1000000, "推算的菜重超出范围，请核对单价和计价单位。")
    requireInput(parts === undefined || (parts.length > 0 && parts.length <= 20), "一份菜可拆为1至20种食材。")
    const items = parts ? divide(mass,parts) : []
    return { yuan, grams: mass / 100, items }
  })
  const items: Portion[] = dishes.flatMap(d => d.items)
  let riceGrams = 0
  if (splitRice) {
    requireInput(price.riceGramsPerBowl !== undefined, "米饭另算时请提供每碗熟饭克数。")
    requireInput(!items.some(p => p.foodId === 1 || /米饭|白饭|米飯|白飯/.test(p.name.normalize("NFKC"))),
      "米饭已包含在菜品中，不能再加米饭碗数。")
    riceGrams = Math.round(hundredths(plate.riceBowls!,20) * hundredths(price.riceGramsPerBowl,2000) / 100) / 100
    requireInput(riceGrams >= 0.01 && riceGrams <= 10000, "请核对米饭份量。")
    items.push({ name:"米饭", foodId:1, grams:riceGrams })
  }
  requireInput(items.length <= 35, "请将同类食材合并到35项以内。")
  const dishGrams = dishes.reduce((n,d) => n + Math.round(d.grams * 100),0) / 100
  const complete = dishes.every(d => d.items.length > 0)
  return { dishes, dishGrams, riceGrams, totalGrams: Math.round((dishGrams + riceGrams)*100)/100,
    items: complete ? items : null }
}

type MealRef = { id:string; slot:string; description?:string; time?:string }
type Edit<M> = { id:string; meal:M }

/** Build the new list without mutating input. The caller must commit it with a version check. */
export function reviseMeals<T extends MealRef,M extends Omit<MealRef,"id">>(
  current: readonly T[], updates: readonly Edit<M>[], normalize: (meal:M,id:string) => T
): T[] {
  requireInput(updates.length >= 1 && updates.length <= 12, "一次只能更正同一天的1至12条餐食。")
  const byId = new Map(current.map((meal,index) => [meal.id,index]))
  const seen = new Set<string>()
  const result = [...current]
  for (const {id,meal} of updates) {
    requireInput(!seen.has(id), "同一条餐食不能重复更正。")
    seen.add(id)
    const index = byId.get(id)
    requireInput(index !== undefined, "请刷新当天餐食，核对记录编号。")
    const before = current[index]
    requireInput(meal.slot === before.slot, "餐别与原记录不符，请核对编号或单独更改餐别。")
    const next = normalize({...meal, time:meal.time ?? before.time, description:meal.description ?? before.description},id)
    requireInput(next.id === id && next.slot === before.slot, "更新未保留原记录，请核对餐别。")
    result[index] = next
  }
  return result
}
