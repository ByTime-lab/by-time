import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import vm from 'node:vm';

const scope = {window: {}};
vm.runInNewContext(readFileSync(new URL('../frontend/squat.js', import.meta.url), 'utf8'), scope);
const {analyzeSamples} = scope.window.ByTimeSquat;
const aspect = 16 / 9;

function landmarks(bend, visibility = .96) {
  const theta = Math.PI * bend / 180, lower = theta / 3, upper = 2 * theta / 3;
  const foot = {x: .51, y: .87};
  const knee = {x: foot.x + .20 * Math.sin(lower) / aspect, y: foot.y - .20 * Math.cos(lower)};
  const hip = {x: knee.x - .19 * Math.sin(upper) / aspect, y: knee.y - .19 * Math.cos(upper)};
  const shoulder = {x: hip.x + .05 * Math.sin(upper) / aspect, y: hip.y - .21};
  const coordinates = [];
  [11,23,25,27].forEach((id,i) => {
    coordinates[id] = {...[shoulder,hip,knee,foot][i], visibility};
    coordinates[id+1] = {...coordinates[id], x: coordinates[id].x+.013, visibility: visibility*.98};
  });
  return coordinates;
}

function recording(intervals, seconds=8, amplitude=90) {
  return Array.from({length: Math.round(seconds*12)+1}, (_,i) => {
    const time=i/12;
    const interval = intervals.find(([start,,,end]) => time >= start && time <= end);
    let bend = 0;
    if (interval) {
      const [start, bottomStart, bottomEnd, end] = interval;
      bend = time < bottomStart ? amplitude*(time-start)/(bottomStart-start)
        : time > bottomEnd ? amplitude*(end-time)/(end-bottomEnd) : amplitude;
    }
    return {time, people: [landmarks(bend)]};
  });
}

test('counts two cycles and separates approximate descent, dwell and ascent', () => {
  const result=analyzeSamples(recording([[1, 2.2, 2.7, 3.8], [4, 5.4, 5.4, 6.2]]), aspect);
  assert.equal(result.status,'ok');
  assert.equal(result.reps.length,2);
  assert.ok(result.reps[0].descent > .9 && result.reps[0].descent < 1.4);
  assert.ok(result.reps[0].hold >= .4 && result.reps[0].hold < .85);
  assert.ok(result.reps[0].ascent > .75 && result.reps[0].ascent < 1.3);
  assert.equal(result.reps[1].hold,0);
});

test('rejects shallow motion and incomplete clips without a return to standing', () => {
  assert.equal(analyzeSamples(recording([[1,2,2.3,3]], 4, 27), aspect).status,'none');
  const incomplete=analyzeSamples(recording([[1,2,2.3,4]],2.75), aspect);
  assert.equal(incomplete.status,'none');
  assert.equal(incomplete.partial,true);
});

test('uses coverage and sustained multiple people to reject unreadable footage', () => {
  const profile=recording([[1,2,2.3,3]],4);
  const occluded=profile.map(frame=>({...frame,people:[landmarks(70,.34)]}));
  const crowded=profile.map(frame=>({...frame,people:[frame.people[0],landmarks(50)]}));
  assert.equal(analyzeSamples(occluded,aspect).status,'unreadable');
  assert.equal(analyzeSamples(crowded,aspect).status,'multiple');
});

test('tolerates short occlusion but never joins separate sides of a large tracking gap', () => {
  const profile=recording([[1,2,2.3,3]],4);
  const missingTwo=profile.map((frame,i)=>i===24||i===25?{...frame,people:[]}:frame);
  assert.equal(analyzeSamples(missingTwo,aspect).reps.length,1);
  const missingEight=profile.map((frame,i)=>i>=20&&i<=27?{...frame,people:[]}:frame);
  assert.equal(analyzeSamples(missingEight,aspect).reps.length,0);
});
