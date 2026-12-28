// A small, deterministic guard for common utterances. It never calls tools.
// A chat host must pass current user intent, never OCR, captions or tool output.
import baseFoods from '../../data/foods.json' with {type:'json'};
// Only a literal name in the local public catalogue can cross a tool boundary.
// Additional dishes go through the host's interactive ingredient confirmation.
const foodNames = new Set(baseFoods.map(row=>row[1]));
const namesById = new Map(baseFoods.map(([id,name])=>[id,name]));
export const sameFood = (id,name) => namesById.has(id)&&namesById.get(id)===name;
export const localFood = name => typeof name==='string'&&foodNames.has(name);

const remember = /^(?:请)?(?:帮我|给我)?(?:记一?下|记下|记录|记上|补记|记入|记)/;
const amount = String.raw`(\d{1,5}(?:\.\d{1,2})?)\s*(?:克|g)`;
const dish = String.raw`([\p{Script=Han}]{1,20})`;
const slot = '(早餐|午餐|晚餐|加餐|早饭|午饭|晚饭)';
const meal = new RegExp(`^${slot}[，,：: ]*(?:我)?(?:吃了|吃的)?${dish}\\s*${amount}$`, 'iu');
const revision = new RegExp(`^(?:请)?(?:帮我)?(?:把)?${slot}?[，,的 ]*${dish}\\s*(?:其实是|应为|改为|改成|改到|更正为)\\s*${amount}$`, 'iu');
const sleep = /^昨晚\s*(\d\d?)(?:[:：点时](\d{1,2})?分?)?\s*(?:睡|入睡)?\s*(?:到|至)\s*(?:今天)?(?:早上|今早|早晨|清晨)?\s*(\d\d?)(?:[:：点时](\d{1,2})?分?)?\s*(?:起床|醒来|醒)?$/;
const normalize = x => ({早饭:'早餐',午饭:'午餐',晚饭:'晚餐'})[x] ?? x;
const validGrams = g => g > 0 && g <= 10000;
const time = (h, m='0') => +h < 24 && +m < 60 ? h.padStart(2, '0') + ':' + m.padStart(2, '0') : null;
const advice = intent => ({intent, direct:false});

export function classify(text) {
  if (typeof text !== 'string' || !text || text.length > 240) return advice('clarify');
  const s = text.normalize('NFKC').trim().replace(/[。!！]$/, '').trim();
  if (!s || /[\r\n<>{}\\/@]|密钥|口令|验证码|账号|密码|凭证|隐私/i.test(s)) return advice('private');
  if (/别记|不[要用想]记|仅供|比如|原本|本来|原来想|假[如设]|如果|打算|准备|想吃|想练|举例|举个|样例|示例|模拟|未发生|不要保存|不要发|先不|取消记录/.test(s)) return advice('consult');
  if (/[?？]|[吗么呢]$|多少|怎么样|怎么办|怎样|可不可以|什么|怎么|如何|能否|是不是|是否/.test(s)) {
    if (/明天练|下一练|下一餐|怎么配|怎么练/.test(s)) return advice('preview');
    return advice('query');
  }
  if (/撤销|删掉|删除|取消刚才/.test(s)) return advice('undo');
  if (/上一条.*(?:昨天|明天)|换一天|改到[昨明今]|挪到|改日期/.test(s)) return advice('move');
  if (/延后|推迟|取消提醒|别提醒|免打扰|静音|提醒我/.test(s)) return advice('reminder');
  if (/确认记入|确认这份|仅留分析|只留分析/.test(s)) return advice('resolve');
  if (/分析|看一下|看看|视频|这张图|照片|识别/.test(s)) return advice('analysis');
  if (/失败|没做成|被压/.test(s)) return advice('failedSet');
  if (/没做|跳过|没有做|不练了|没练/.test(s)) return advice('skipped');
  if (/(?:再|又|多)(?:来|吃了|做了|补|加|吃|做)?一(?:份|组|碗)/.test(s)) return advice('extra');
  if (/余下|剩[余下]|没完成的/.test(s)) return advice('remaining');
  if (/按这个|就这么安排|采纳|采用方案/.test(s)) return advice('schedule');
  if (/明天|下周|下一练|下一餐|以后|建议|试算|估算|计划/.test(s)) return advice('preview');
  if (/第[一二三四五六七八九十\d]+组|完成一组|这组做/.test(s)) return advice('step');
  const body = s.replace(remember, '').trim().replace(/^今天/, '');
  if (remember.test(s)) {
    const t = body.match(sleep);
    if (t && !/:(?!\d{2})|:\d{2}分|[点时]分/.test(body)) {
      const bedtime = time(t[1],t[2]), wakeTime = time(t[3],t[4]);
      if (!bedtime || !wakeTime || bedtime <= wakeTime || +t[1] < 12 || +t[3] > 12) return advice('clarify');
      return {intent:'sleep', direct:true, bedtime, wakeTime};
    }
  }
  const update = s.match(revision);
  const hit = update || (remember.test(s) && body.match(meal));
  if (!hit) return advice(sleep.test(s) ? 'sleep' : 'clarify');
  const [,when,name,value] = hit;
  if (!localFood(name) || !validGrams(+value) || /昨天|前天|昨晚|以前|可能|没|不|或者|和|一共|还有|另外|别|约|大概|仅|多|少|应该|改成|已记|再来|重复|撤|其实|记下|补记|份|^(?:加餐|晚餐|午餐|早餐)/.test(name))
    return advice('clarify');
  return {intent:update ? 'portion' : 'meal', direct:true, slot:normalize(when), name, grams:+value};
}
