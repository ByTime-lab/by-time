// Run with Node 24. Compare the desktop calculation with the shared ChatGPT module.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {weighCanteen} from '../integrations/chatgpt/meals.ts';

let seed = 5277;
function pick(min, max) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  return min + seed % (max - min + 1);
}
const cases = Array.from({length: 512}, (_, n) => {
  const pricing = {
    yuanPerUnit: pick(150, 1550) / 100,
    unitGrams: pick(6000, 30000) / 100,
    riceGramsPerBowl: pick(9000, 20000) / 100,
  };
  const dishes = Array.from({length: 1 + n % 5}, (_, i) => {
    const a = pick(500, 7000), b = pick(500, 9000 - a);
    const yuan = pick(100, 3200) / 100;
    switch ((i + n) % 4) {
      case 0: return {yuan};
      case 1: return {yuan, parts: [{name: '土豆'}]};
      case 2: return {yuan, parts: [{name: '鱼肉', percent: 50}, {name: '青椒', percent: 50}]};
      default: return {yuan, parts: [
        {name: ' 鸡蛋 ', percent: a / 100},
        {name: '番茄', percent: b / 100},
        {name: '油', percent: (10000 - a - b) / 100},
      ]};
    }
  });
  return {pricing, dishes, ...(n % 2 ? {riceBowls: pick(1, 345) / 100} : {})};
});
const py = spawnSync(process.env.BYTIME_PYTHON || 'python', [
  '-B', '-X', 'utf8', '-c',
  'import sys,json\nfrom backend.canteen import weigh\nprint(json.dumps([weigh(d) for d in json.load(sys.stdin)]))',
], {
  cwd: fileURLToPath(new URL('../', import.meta.url)),
  encoding: 'utf8', input: JSON.stringify(cases), maxBuffer: 8 * 1024 * 1024,
});
assert.equal(py.status, 0, py.error?.message || py.stderr);
const actual = JSON.parse(py.stdout);
assert.equal(actual.length, cases.length);
for (const [i, sample] of cases.entries()) {
  assert.deepEqual(actual[i], weighCanteen(sample.pricing, sample), '两端称重换算不一致，样例 ' + i);
}
console.log('通过 ' + cases.length + ' 组跨端称重、比例取整及米饭换算样例。');
