/* Original movement sketches for the local exercise catalog. */
(() => {
  'use strict';

  // A pose contains head, shoulder, hip, then the elbows/hands and knees/feet.
  function pose(spine, arm, rearArm, leg, rearLeg) {
    const points = value => value.match(/\d+/g).map(Number).reduce((result, number, i) => {
      if (i % 2 === 0) result.push([number]);
      else result.at(-1).push(number);
      return result;
    }, []);
    const [head, shoulder, hip] = points(spine);
    return {head, shoulder, hip, arm: points(arm), rearArm: points(rearArm), leg: points(leg), rearLeg: points(rearLeg)};
  }

  const standing = pose('32 9 31 16 31 34', '34 24 35 34', '27 24 26 33', '33 45 35 55', '29 45 27 55');
  const squatLow = pose('36 22 31 28 25 42', '39 33 35 26', '34 35 30 26', '40 43 34 55', '33 43 26 55');
  const airSquat = pose('36 22 31 28 25 42', '40 28 50 26', '38 30 47 28', '40 43 34 55', '33 43 26 55');
  const rack = pose('32 9 31 16 31 34', '40 22 35 15', '34 22 27 15', '33 45 35 55', '29 45 27 55');
  const frontRack = pose('32 9 31 16 31 34', '44 16 36 14', '39 17 32 14', '33 45 35 55', '29 45 27 55');
  const frontSquat = pose('36 22 31 28 25 42', '44 28 35 26', '40 29 32 27', '40 43 34 55', '33 43 26 55');
  const goblet = pose('32 9 31 16 31 34', '38 26 41 20', '34 27 40 21', '33 45 35 55', '29 45 27 55');
  const gobletLow = pose('36 22 31 28 25 42', '39 38 43 31', '36 38 41 32', '40 43 34 55', '33 43 26 55');
  const hinge = pose('50 23 43 28 25 37', '40 40 38 49', '36 39 34 48', '33 44 33 55', '26 45 27 55');
  const deadliftLow = pose('47 29 42 34 24 42', '40 44 37 54', '37 45 33 53', '36 46 33 55', '31 47 27 55');
  const splitStart = pose('32 10 31 17 31 35', '36 26 37 35', '28 26 27 35', '41 45 46 55', '23 43 18 53');
  const splitLow = pose('32 21 31 28 29 43', '36 36 37 43', '27 36 26 42', '44 43 46 55', '23 52 18 53');
  const elevatedStart = pose('36 9 35 16 35 35', '39 24 39 34', '31 24 31 33', '44 44 48 55', '24 43 14 44');
  const elevatedLow = pose('37 21 36 28 34 44', '42 36 42 44', '32 36 32 43', '46 43 48 55', '25 51 14 44');
  const benchBottom = pose('13 35 21 39 42 39', '25 43 27 34', '20 42 23 34', '48 43 50 55', '44 44 44 55');
  const benchTop = pose('13 35 21 39 42 39', '23 26 23 15', '19 27 19 16', '48 43 50 55', '44 44 44 55');
  const floorPressBottom = pose('13 51 21 54 41 54', '26 58 28 49', '20 57 24 47', '48 41 54 56', '45 42 52 56');
  const floorPressTop = pose('13 51 21 54 41 54', '23 44 23 34', '19 43 19 35', '48 41 54 56', '45 42 52 56');
  const rowFinish = pose('50 23 43 28 25 37', '34 34 40 37', '29 33 36 36', '33 44 33 55', '26 45 27 55');
  const supportedRowStart = pose('45 24 38 29 20 35', '38 43 38 51', '42 40 47 42', '24 44 26 55', '19 41 12 43');
  const supportedRowEnd = pose('45 24 38 29 20 35', '28 30 34 35', '42 40 47 42', '24 44 26 55', '19 41 12 43');
  const pressStart = pose('32 11 31 18 31 35', '40 24 41 16', '23 24 22 16', '35 45 37 55', '27 45 25 55');
  const pressUp = pose('32 11 31 18 31 35', '38 11 39 4', '25 11 24 4', '35 45 37 55', '27 45 25 55');
  const pullHang = pose('32 24 31 31 31 45', '39 20 42 8', '24 20 21 8', '35 52 37 57', '28 52 28 56');
  const pullUp = pose('32 9 31 15 31 31', '42 16 42 8', '21 16 21 8', '36 42 39 47', '28 40 28 48');
  const rowReach = pose('24 20 23 26 21 42', '35 29 45 31', '31 30 42 32', '35 44 49 48', '31 45 44 49');
  const seatedPull = pose('23 20 22 26 21 42', '19 36 29 34', '17 36 26 35', '35 44 49 48', '31 45 44 49');
  const stride = pose('39 11 35 17 30 34', '26 23 35 25', '37 25 45 22', '41 39 44 53', '22 43 13 49');
  const strideOpposite = pose('43 10 39 16 34 33', '44 24 50 21', '32 23 39 24', '24 39 15 51', '45 38 50 49');
  const walk = pose('34 10 32 17 31 34', '37 25 41 33', '26 25 23 33', '39 44 47 55', '25 44 17 55');
  const walkOpposite = pose('35 11 33 18 32 35', '28 26 25 33', '39 25 42 33', '26 43 19 55', '40 43 47 55');
  const marchTop = pose('32 10 30 17 29 35', '21 24 26 24', '36 23 43 21', '43 35 45 47', '28 45 27 55');
  const marchOpposite = pose('33 11 31 18 31 36', '37 25 45 21', '24 24 29 26', '34 46 33 55', '42 37 44 50');
  const supine = pose('11 50 21 54 40 54', '24 51 32 53', '23 55 29 55', '49 42 54 55', '45 42 51 55');
  const crunchTop = pose('19 33 25 39 41 52', '31 41 25 35', '29 40 23 36', '49 42 54 55', '45 42 51 55');
  const bridgeTop = pose('12 51 21 54 41 39', '26 52 32 54', '25 54 29 55', '50 40 54 55', '46 41 50 55');
  const pushupHigh = pose('51 25 43 31 23 38', '46 44 47 55', '41 43 42 55', '15 47 7 53', '14 49 10 55');
  const pushupLow = pose('51 42 43 46 23 48', '35 44 47 55', '36 47 43 55', '16 50 7 53', '14 52 10 55');
  const kneePushHigh = pose('51 24 43 30 24 41', '46 44 47 55', '41 44 42 55', '16 55 5 47', '17 53 8 46');
  const kneePushLow = pose('51 40 43 44 24 48', '34 45 47 55', '37 47 42 55', '16 55 5 47', '17 53 8 46');
  const deadBugStart = pose('12 50 21 54 40 53', '23 38 24 27', '20 39 20 28', '42 40 54 40', '39 42 50 43');
  const deadBugLong = pose('12 50 21 54 40 53', '13 44 6 41', '20 39 20 28', '48 48 57 48', '39 42 50 43');
  const quadruped = pose('46 29 38 35 22 36', '40 44 41 55', '36 44 36 55', '23 52 14 55', '19 50 12 54');
  const birdDog = pose('45 29 38 35 22 36', '48 34 58 32', '36 44 36 55', '13 36 5 37', '19 53 12 55');
  const plank = pose('51 34 43 39 24 43', '42 52 53 55', '40 51 48 55', '14 49 7 55', '11 51 8 55');
  const plankBrace = pose('51 33 43 38 24 41', '42 51 53 55', '40 51 48 55', '14 49 7 55', '11 51 8 55');
  const sidePlank = pose('50 30 43 35 25 42', '44 48 51 55', '38 24 36 15', '16 48 7 55', '13 49 7 53');
  const sidePlankBrace = pose('49 28 42 33 25 39', '44 48 51 55', '41 24 42 14', '16 47 7 55', '13 49 7 53');
  const raisedHeel = pose('33 7 32 14 32 31', '36 24 38 32', '28 24 27 31', '34 42 38 52', '30 43 30 51');
  const lightJump = pose('32 6 31 13 31 30', '39 20 42 25', '24 20 21 26', '34 39 36 48', '28 40 27 48');
  const squatJump = pose('32 5 31 12 31 29', '38 9 44 4', '25 11 19 6', '35 39 34 49', '26 39 25 49');
  const pogoGround = pose('33 11 32 18 32 36', '35 25 40 28', '27 26 23 29', '35 44 36 55', '29 45 28 54');
  const lineLeft = pose('23 13 24 20 24 37', '28 28 34 29', '18 25 13 28', '28 45 28 54', '22 45 20 54');
  const lineRight = pose('44 8 42 15 42 32', '45 25 50 26', '35 20 32 24', '45 40 47 49', '38 41 40 48');
  const raiseSide = pose('32 9 31 16 31 34', '43 18 55 19', '19 18 9 20', '34 45 36 55', '28 45 26 55');
  const curlTop = pose('32 9 31 16 31 34', '34 25 40 18', '27 25 23 18', '33 45 35 55', '29 45 27 55');
  const flyFront = pose('46 22 39 27 25 37', '39 39 47 47', '34 37 41 44', '33 44 33 55', '26 45 27 55');
  const flyWide = pose('46 22 39 27 25 37', '48 31 58 34', '29 26 20 23', '33 44 33 55', '26 45 27 55');
  const carry = pose('34 10 32 17 31 34', '35 26 36 36', '28 26 28 35', '39 44 47 55', '25 44 17 55');
  const carryOpposite = pose('35 11 33 18 32 35', '37 27 37 36', '29 27 28 36', '26 43 19 55', '40 43 47 55');
  const hipThrustBottom = pose('12 37 19 43 37 51', '26 45 36 49', '24 44 32 48', '48 41 52 55', '45 42 48 55');
  const hipThrustTop = pose('12 37 19 43 37 41', '26 42 36 39', '24 43 32 39', '49 41 52 55', '45 41 48 55');
  const cableReach = pose('32 10 30 17 27 34', '38 22 49 20', '34 23 45 21', '31 45 36 55', '24 45 22 55');
  const cableDown = pose('31 10 29 17 27 34', '34 27 37 35', '30 28 33 34', '31 45 36 55', '24 45 22 55');
  const facePull = pose('31 10 29 17 27 34', '23 20 33 13', '24 15 31 12', '31 45 36 55', '24 45 22 55');
  const pressDownStart = pose('32 10 30 17 27 34', '31 29 43 24', '29 27 38 24', '31 45 36 55', '24 45 22 55');
  const pressDownEnd = pose('31 10 29 17 27 34', '30 28 34 38', '28 29 30 37', '31 45 36 55', '24 45 22 55');
  const latStart = pose('32 21 31 27 30 44', '36 17 42 8', '26 17 21 8', '41 47 43 55', '34 47 35 55');
  const latEnd = pose('32 21 31 27 30 44', '41 35 43 23', '22 33 20 22', '41 47 43 55', '34 47 35 55');
  const bandWalkA = pose('24 12 25 19 25 36', '32 26 34 32', '21 26 23 31', '32 45 38 55', '23 45 19 55');
  const bandWalkB = pose('36 14 36 21 35 37', '42 29 42 34', '29 28 32 34', '44 45 49 55', '27 45 20 55');
  const bandRotateStart = pose('32 10 32 17 32 34', '39 29 34 25', '25 29 30 25', '35 45 39 55', '28 45 25 55');
  const bandRotateEnd = pose('32 10 32 17 32 34', '39 29 48 26', '25 29 16 26', '35 45 39 55', '28 45 25 55');
  const legPressLow = pose('11 30 17 37 25 47', '23 43 28 46', '19 42 25 45', '40 43 39 30', '36 45 35 31');
  const legPressTop = pose('11 30 17 37 25 47', '23 43 28 46', '19 42 25 45', '39 36 51 24', '35 36 47 25');
  const seated = pose('24 15 24 22 24 39', '28 31 35 39', '21 31 29 39', '42 40 43 54', '39 41 40 54');
  const legExtension = pose('24 15 24 22 24 39', '28 31 35 39', '21 31 29 39', '42 40 57 38', '39 41 54 38');
  const seatedCurl = pose('24 15 24 22 24 39', '28 31 35 39', '21 31 29 39', '42 40 31 51', '37 41 29 50');
  const seatedHeel = pose('24 15 24 22 24 37', '28 30 37 38', '21 30 29 38', '41 39 46 50', '39 40 43 49');
  const prone = pose('12 37 19 41 36 42', '15 48 9 41', '16 46 11 41', '46 42 57 42', '45 44 55 44');
  const proneCurl = pose('12 37 19 41 36 42', '15 48 9 41', '16 46 11 41', '46 41 42 29', '45 43 42 31');
  const bikeA = pose('44 14 38 20 26 33', '44 25 51 26', '41 25 48 26', '38 37 36 50', '31 40 31 43');
  const bikeB = pose('44 14 38 20 26 33', '44 25 51 26', '41 25 48 26', '31 40 31 43', '38 37 36 50');
  const ellipA = pose('35 10 33 17 30 34', '39 22 47 20', '34 24 41 26', '41 42 48 50', '25 43 19 51');
  const ellipB = pose('35 10 33 17 30 34', '35 25 42 26', '41 22 47 20', '29 43 21 51', '39 40 47 50');
  const rowerA = pose('40 18 35 25 25 43', '44 29 52 28', '41 31 48 29', '38 40 54 47', '34 40 52 47');
  const rowerB = pose('21 19 21 26 21 43', '18 34 29 33', '16 35 27 35', '38 43 54 47', '36 44 52 47');
  const swingLow = pose('42 24 36 29 23 38', '33 40 23 45', '31 40 20 43', '33 45 32 55', '28 46 24 55');
  const swingUp = pose('33 9 33 16 31 33', '44 19 53 21', '42 20 50 22', '34 45 35 55', '28 45 26 55');
  const throwStart = pose('31 11 29 19 26 35', '36 25 43 20', '33 26 41 22', '38 43 41 55', '20 45 17 55');
  const throwEnd = pose('39 11 36 18 29 35', '47 19 55 17', '45 22 53 19', '41 43 46 55', '20 44 15 55');
  const stepUpStart = pose('26 14 24 21 23 38', '29 28 33 35', '20 28 20 37', '40 39 43 45', '20 46 17 55');
  const stepUpTop = pose('44 7 42 14 41 29', '47 23 49 28', '38 23 38 28', '43 36 44 45', '50 34 53 43');
  const scapDown = pose('50 28 42 34 23 39', '44 45 47 55', '41 43 42 55', '15 47 7 53', '14 49 10 55');
  const hip90Left = pose('28 27 28 34 28 49', '20 42 16 53', '34 41 40 50', '39 51 31 55', '19 48 12 53');
  const hip90Right = pose('35 26 35 33 35 48', '27 41 22 51', '43 40 48 53', '45 47 52 53', '25 51 33 55');
  const ankleStart = pose('30 10 29 17 27 34', '40 22 54 20', '38 24 52 22', '40 43 43 55', '21 44 16 55');
  const ankleEnd = pose('36 12 35 19 29 36', '44 25 54 20', '42 25 52 22', '49 44 43 55', '22 45 16 55');
  const shinRaise = pose('30 9 29 16 31 34', '35 23 40 28', '24 24 25 31', '34 45 41 52', '28 45 30 52');
  const skiReach = pose('35 11 33 18 28 35', '41 12 47 7', '37 13 42 8', '36 45 35 55', '26 45 24 55');
  const skiFinish = pose('42 25 36 29 23 37', '28 35 19 41', '26 34 17 39', '35 43 35 55', '26 45 24 55');
  const sledPush = pose('40 18 34 24 21 36', '41 27 51 27', '40 29 50 29', '31 41 37 55', '13 43 6 54');
  const sledPushStep = pose('40 18 34 24 21 36', '42 26 51 27', '40 29 50 29', '13 43 6 54', '31 41 37 53');
  const sledPullReach = pose('24 16 26 22 28 38', '38 26 47 32', '35 27 44 31', '39 44 39 55', '23 46 17 55');
  const sledPullClose = pose('18 15 21 21 26 37', '22 29 33 31', '20 28 31 30', '36 44 39 55', '22 44 15 55');
  const broadJump = pose('37 6 33 14 31 29', '43 14 53 17', '41 15 49 20', '45 34 54 46', '39 37 48 47');
  const wallBallLow = pose('38 23 34 30 25 43', '43 35 47 27', '40 35 46 28', '40 45 33 55', '33 45 27 55');
  const wallBallHigh = pose('35 11 32 18 31 33', '42 15 50 9', '40 15 47 10', '35 45 36 55', '28 45 27 55');
  const sprintDrive = pose('46 13 42 18 34 34', '46 26 55 20', '34 21 30 24', '45 33 52 43', '24 43 10 50');

  const profiles = new Map();
  const add = (id, name, from, peak, equipment = '', support = '', speed = 1.4) =>
    profiles.set(id, {name, from, peak, equipment, support, speed});
  add(1, 'back-squat', rack, squatLow, 'back-bar');
  add(2, 'romanian-deadlift', standing, hinge, 'gripped-bar');
  add(3, 'bulgarian-split-squat', elevatedStart, elevatedLow, '', 'rear-bench');
  add(4, 'bench-press', benchBottom, benchTop, 'gripped-bar', 'bench');
  add(5, 'conventional-deadlift', deadliftLow, standing, 'gripped-bar');
  add(6, 'bent-over-row', hinge, rowFinish, 'gripped-bar');
  add(7, 'standing-press', pressStart, pressUp, 'gripped-bar');
  add(8, 'pull-up', pullHang, pullUp, '', 'pull-bar');
  add(9, 'seated-row', rowReach, seatedPull, 'row-cable', 'row-seat');
  add(10, 'running', stride, strideOpposite, '', '', .77);
  add(11, 'crunch', supine, crunchTop);
  add(12, 'walking', walk, walkOpposite, '', '', 1.16);
  add(13, 'bodyweight-squat', standing, airSquat);
  add(14, 'bridge', supine, bridgeTop);
  add(15, 'knee-push-up', kneePushHigh, kneePushLow);
  add(16, 'push-up', pushupHigh, pushupLow);
  add(17, 'reverse-lunge', splitStart, splitLow);
  add(18, 'dead-bug', deadBugStart, deadBugLong);
  add(19, 'bird-dog', quadruped, birdDog);
  add(20, 'plank', plank, plankBrace, '', '', 1.8);
  add(21, 'side-plank', sidePlank, sidePlankBrace, '', '', 1.8);
  add(22, 'calf-raise', standing, raisedHeel, 'tiptoe');
  add(23, 'squat-jump', airSquat, squatJump, '', '', 1.02);
  add(24, 'vertical-hop', standing, lightJump, '', '', .87);
  add(25, 'brisk-walk', walk, walkOpposite, '', '', .83);
  add(26, 'march', marchTop, marchOpposite, '', '', 1.05);
  add(27, 'goblet-squat', goblet, gobletLow, 'goblet');
  add(28, 'floor-press', floorPressBottom, floorPressTop, 'dumbbells');
  add(29, 'one-arm-row', supportedRowStart, supportedRowEnd, 'one-dumbbell', 'row-bench');
  add(30, 'dumbbell-press', pressStart, pressUp, 'dumbbells');
  add(31, 'lateral-raise', standing, raiseSide, 'dumbbells');
  add(32, 'dumbbell-curl', standing, curlTop, 'dumbbells');
  add(33, 'hammer-curl', standing, curlTop, 'hammer-dumbbells', '', 1.65);
  add(34, 'reverse-fly', flyFront, flyWide, 'dumbbells');
  add(35, 'dumbbell-deadlift', standing, hinge, 'dumbbells');
  add(36, 'farmer-carry', carry, carryOpposite, 'hammer-dumbbells', '', 1.08);
  add(37, 'front-squat', frontRack, frontSquat, 'front-bar');
  add(38, 'hip-thrust', hipThrustBottom, hipThrustTop, 'hip-bar', 'thrust-bench');
  add(39, 'barbell-curl', standing, curlTop, 'gripped-bar');
  add(40, 'close-grip-bench', benchBottom, benchTop, 'close-bar', 'bench');
  add(41, 'straight-arm-pulldown', cableReach, cableDown, 'high-cable', 'cable-post');
  add(42, 'face-pull', cableReach, facePull, 'face-cable', 'cable-post');
  add(43, 'pressdown', pressDownStart, pressDownEnd, 'high-cable', 'cable-post');
  add(44, 'lat-pulldown', latStart, latEnd, 'lat-cable', 'lat-seat');
  add(45, 'band-row', cableReach, facePull, 'row-cable', 'band-post', 1.7);
  add(46, 'band-lateral-walk', bandWalkA, bandWalkB, 'knee-band');
  add(47, 'band-rotation', bandRotateStart, bandRotateEnd, 'hand-band');
  add(48, 'band-curl', standing, curlTop, 'floor-band');
  add(49, 'leg-press', legPressLow, legPressTop, 'foot-plate', 'leg-press');
  add(50, 'leg-extension', seated, legExtension, 'foot-pad', 'seat');
  add(51, 'prone-leg-curl', prone, proneCurl, 'foot-pad', 'prone-bench');
  add(52, 'stationary-bike', bikeA, bikeB, '', 'bike', .8);
  add(53, 'elliptical', ellipA, ellipB, 'pedals', 'elliptical', .94);
  add(54, 'rowing-machine', rowerA, rowerB, 'row-cable', 'rower');
  add(55, 'kettlebell-deadlift', deadliftLow, standing, 'kettlebell');
  add(56, 'kettlebell-swing', swingLow, swingUp, 'kettlebell', '', .96);
  add(57, 'medicine-ball-throw', throwStart, throwEnd, 'medicine-ball', '', .94);
  add(58, 'step-up', stepUpStart, stepUpTop, '', 'step');
  add(59, 'high-knee', standing, marchTop);
  add(60, 'scapular-push-up', pushupHigh, scapDown);
  add(61, 'seated-hip-rotation', hip90Left, hip90Right);
  add(62, 'ankle-wall-mobility', ankleStart, ankleEnd, '', 'wall');
  add(63, 'pogo-jump', pogoGround, lightJump, '', '', .57);
  add(64, 'line-hop', lineLeft, lineRight, '', 'line', .76);
  add(65, 'seated-leg-curl', legExtension, seatedCurl, 'foot-pad', 'seat');
  add(66, 'seated-calf-raise', seated, seatedHeel, 'knee-pad', 'seat');
  add(67, 'shin-raise', standing, shinRaise, 'tiptoe', 'lean-wall');
  add(68, 'running-cadence', marchOpposite, strideOpposite, '', '', .53);
  add(75, 'ski-erg', skiReach, skiFinish, 'ski-cord', 'ski-tower', 1.14);
  add(76, 'sled-push', sledPush, sledPushStep, '', 'sled-handles', .86);
  add(77, 'sled-pull', sledPullReach, sledPullClose, 'sled-rope', 'sled-floor');
  add(78, 'burpee-broad-jump', pushupLow, broadJump, '', '', 1.85);
  add(79, 'kettlebell-farmer-carry', carry, carryOpposite, 'paired-kettlebells', '', 1.08);
  add(80, 'sandbag-lunge', splitStart, splitLow, 'sandbag');
  add(81, 'wall-ball', wallBallLow, wallBallHigh, 'wall-ball', 'wall', 1.2);
  add(82, 'sprint', stride, sprintDrive, '', '', .55);

  add(83, 'shoulder-rotation', bandRotateStart, bandRotateEnd);
  add(84, 'incline-reverse-fly',
    pose('46 16 40 22 25 36', '40 34 44 44', '35 31 38 41', '33 45 30 55', '21 45 16 55'),
    pose('46 16 40 22 25 36', '49 24 58 27', '28 20 18 18', '33 45 30 55', '21 45 16 55'),
    'dumbbells', 'incline-bench');
  add(86, 'pallof-press',
    pose('32 10 32 18 32 35', '41 26 34 22', '23 26 32 22', '39 45 44 55', '25 45 20 55'),
    pose('32 10 32 18 32 35', '33 19 35 15', '31 19 33 15', '39 45 44 55', '25 45 20 55'),
    'face-cable', 'cable-post');
  add(85, 'behind-cable-raise',
    pose('32 9 31 16 31 34', '35 25 28 34', '23 24 29 32', '34 45 36 55', '28 45 26 55'),
    pose('32 9 31 16 31 34', '43 18 55 19', '23 24 29 32', '34 45 36 55', '28 45 26 55'),
    'low-cable', 'low-pulley');

  const nameKey = name => String(name ?? '').normalize('NFKC').replace(/\s/g, '').toLowerCase();
  const knownNames = new Map([
    ['深蹲', 1], ['硬拉', 5], ['卧推', 4], ['卷腹', 11], ['核心训练', 20], ['弹跳', 24],
    ['90/90转髋', 61], ['踝关节靠墙活动', 62], ['pogojumps', 63], ['快速踝跳', 63],
    ['laterallinehops', 64], ['侧向跨线跳', 64], ['坐姿腿弯举', 65], ['坐姿提踵', 66],
    ['胫骨前肌提踝', 67], ['高频跑步练习', 68]
  ]);
  const support = {
    bench: 'M14 42H47 M19 42V55 M42 42V55',
    'incline-bench': 'M18 46L43 24 M28 38V55 M38 30V55',
    'low-pulley': 'M7 10V55 M7 51H12',
    'rear-bench': 'M7 45H20 M9 45V55 M17 45V55',
    'thrust-bench': 'M8 44H22 M10 44V55 M20 44V55',
    'row-bench': 'M10 44H50 M14 44V55 M46 44V55',
    'pull-bar': 'M12 8H52 M14 8V13 M50 8V13',
    'row-seat': 'M15 43H31 M20 44V54 M44 50L51 44',
    'cable-post': 'M56 8V54 M52 8H59',
    'band-post': 'M54 17V54',
    'lat-seat': 'M20 45H37 M23 45V55 M55 7V52 M31 6H55',
    'leg-press': 'M9 32L27 51H43 M16 42L12 53 M32 50L54 20',
    seat: 'M18 22V43H38 M22 43V55 M32 43V55',
    'prone-bench': 'M13 45H49 M16 45V55 M42 45V55',
    bike: 'M10 55H52 M22 33H30 M27 34L32 50H47L49 28H54 M25 51H34',
    elliptical: 'M9 55H56 M16 51L48 52L48 25 M48 25L50 16 M12 54L17 51',
    rower: 'M8 51H57 M12 51V55 M55 51V55 M53 51L57 44',
    step: 'M37 55V46H57V55',
    wall: 'M55 12V55 M55 55H60',
    'lean-wall': 'M19 15V55',
    line: 'M33 51V55',
    'ski-tower': 'M54 5V55 M49 5H57 M49 55H58',
    'sled-handles': 'M48 54H58 M51 55V23 M55 55V24',
    'sled-floor': 'M48 54H58 M53 54V46'
  };

  const path = (start, ...points) => 'M' + start.join(' ') + points.map(point => 'L' + point.join(' ')).join('');
  const shift = ([x, y], dx, dy) => [x + dx, y + dy];
  const segment = (start, end) => path(start, end);
  const bar = ([x, y], span = 9) => path([x - span, y], [x + span, y]) + path([x - span + 2, y - 4], [x - span + 2, y + 4]) + path([x + span - 2, y - 4], [x + span - 2, y + 4]);
  const tinyWeight = ([x, y], turned = false) => turned ? path([x, y - 3], [x, y + 3]) + path([x - 2, y - 1], [x + 2, y - 1]) + path([x - 2, y + 1], [x + 2, y + 1]) : bar([x, y], 4);
  const circle = ([x, y], r) => `M${x-r} ${y}a${r} ${r} 0 1 0 ${2*r} 0a${r} ${r} 0 1 0 ${-2*r} 0`;
  const shoe = ([x, y]) => path([x - 1, y], [x + 4, y]);

  function props(frame, equipment) {
    const {shoulder, hip, arm, rearArm, leg, rearLeg} = frame;
    const [elbow, hand] = arm, rearHand = rearArm[1], [knee, foot] = leg;
    switch (equipment) {
      case 'back-bar': return bar(shift(shoulder, -2, -1));
      case 'front-bar': return bar(shift(shoulder, 5, -2));
      case 'hip-bar': return bar(shift(hip, 0, -3));
      case 'gripped-bar': return bar(hand);
      case 'close-bar': return bar(hand, 6);
      case 'dumbbells': return tinyWeight(hand) + tinyWeight(rearHand);
      case 'hammer-dumbbells': return tinyWeight(hand, true) + tinyWeight(rearHand, true);
      case 'one-dumbbell': return tinyWeight(hand);
      case 'goblet': return circle(shift(hand, 2, 0), 3);
      case 'kettlebell': return segment(hand, shift(hand, 0, 2)) + circle(shift(hand, 0, 4), 2);
      case 'paired-kettlebells': return circle(shift(hand, 0, 5), 3) + circle(shift(rearHand, 0, 5), 3);
      case 'medicine-ball': return circle(shift(hand, 3, 0), 4);
      case 'wall-ball': return circle(shift(hand, 3, -5), 4);
      case 'sandbag': return path(shift(shoulder, -7, -4), shift(shoulder, 5, -4), shift(shoulder, 8, 0), shift(shoulder, -8, 0), shift(shoulder, -7, -4));
      case 'ski-cord': return segment(hand, [53, 5]) + segment(rearHand, [50, 5]);
      case 'sled-rope': return segment(hand, [53, 49]);
      case 'high-cable': return segment(hand, [55, 10]);
      case 'face-cable': return segment(hand, [55, 16]);
      case 'low-cable': return segment([9, 51], hand) + circle([9, 51], 2);
      case 'row-cable': return segment(hand, [55, 29]);
      case 'lat-cable': return segment([31, 6], shift(hand, -11, 0)) + segment(hand, rearHand);
      case 'floor-band': return segment(hand, [33, 55]) + segment(rearHand, [28, 55]);
      case 'hand-band': return segment(hand, rearHand);
      case 'knee-band': return segment(knee, rearLeg[0]);
      case 'foot-plate': return segment(shift(foot, -3, -4), shift(foot, 4, 3));
      case 'foot-pad': return tinyWeight(shift(foot, -2, -1));
      case 'knee-pad': return tinyWeight(shift(knee, 0, -3));
      case 'pedals': return shoe(foot) + shoe(rearLeg[1]);
      case 'tiptoe': return segment(shift(foot, -1, 0), shift(foot, 4, elbow[1] < 25 ? 2 : -1));
      default: return '';
    }
  }

  const figure = ({head, shoulder, hip, arm, rearArm, leg, rearLeg}) => ({
    rear: path(shoulder, ...rearArm) + path(hip, ...rearLeg) + shoe(rearLeg[1]),
    body: circle(head, 3.5) + path(shoulder, hip) + path(shoulder, ...arm) + path(hip, ...leg) + shoe(leg[1])
  });

  function morph(from, peak, role) {
    return from ? `<path class="bt-motion-${role}" d="${peak}" style="--bt-motion-from:path('${from}');--bt-motion-peak:path('${peak}')"/>` : '';
  }

  const unknown = {name: 'generic', from: standing, peak: marchTop, equipment: '', support: '', speed: 1.4};
  function resolve(exercise) {
    const id = Number(typeof exercise === 'number' ? exercise : exercise?.exerciseId ?? exercise?.id);
    return profiles.get(id) || profiles.get(knownNames.get(nameKey(exercise?.name))) || unknown;
  }

  // The still image and the animated library use the same joints and equipment.
  function draw(ctx, exercise, x, y, size, accent) {
    const profile = resolve(exercise);
    if (profile === unknown) return false;
    const {from, peak, equipment} = profile;
    const pose = equipment === 'close-bar' ? from : peak;
    const end = figure(pose), start = figure(pose === from ? peak : from);
    const stroke = (d, width, color) => {
      if (!d) return;
      ctx.lineWidth = width;
      ctx.strokeStyle = color;
      ctx.stroke(new Path2D(d));
    };
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(size / 64, size / 64);
    ctx.lineCap = ctx.lineJoin = 'round';
    stroke('M5 56H59', 1, '#465040');
    stroke(support[profile.support], 1.9, '#939f91');
    stroke(start.body, 1.6, '#475246');
    stroke(end.rear, 2.3, '#838f7e');
    stroke(end.body, 2.9, accent);
    stroke(props(pose, equipment), 2, '#f6f9f2');
    ctx.restore();
    return true;
  }

  function icon(exercise) {
    const profile = resolve(exercise);
    const {from, peak, equipment, speed, name} = profile;
    const bench = support[profile.support] || '';
    const a = figure(from), b = figure(peak);
    return `<span class="bt-motion-icon" data-exercise-motion="${name}" aria-hidden="true" style="--bt-motion-time:${speed}s"><svg viewBox="0 0 64 64" focusable="false"><path class="bt-motion-floor" d="M7 56H57"/>${bench ? `<path class="bt-motion-support" d="${bench}"/>` : ''}${morph(a.rear, b.rear, 'rear')}${morph(a.body, b.body, 'body')}${morph(props(from, equipment), props(peak, equipment), 'equipment')}</svg></span>`;
  }

  const reduced = () => !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  function player(exercise) {
    const sketch = icon(exercise);
    if (sketch.includes('data-exercise-motion="generic"')) return '';
    const label = reduced() ? '查看起始姿势' : '播放动作示意';
    return '<button type="button" class="bt-motion-player" data-bt-motion-player aria-pressed="false" aria-label="'+label+'" title="'+label+'">'+sketch+'</button>';
  }

  function play(button) {
    const active = button.getAttribute('aria-pressed') === 'true';
    button.setAttribute('aria-pressed', String(!active));
    button.setAttribute('aria-label', reduced() ? (active ? '查看起始姿势' : '查看动作终点') : (active ? '播放动作示意' : '停止动作示意'));
    button.title = button.getAttribute('aria-label');
  }

  window.ByTimeExerciseMotion = Object.freeze({icon, player, play, draw});
})();
