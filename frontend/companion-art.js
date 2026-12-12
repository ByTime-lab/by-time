/* 小步 · 运动员。桌面帧和工作台使用同一套人体关节与队服。 */
(() => {
  'use strict';
  let serial=0;
  const ink='#111a25', skin='#f5b07a', sun='#ffd59a', tan='#cf7651', shade='#93483b';
  const kits=[
    ['#cde4ea','#304859','#1c2c3c','#12212d'],
    ['#b5ff52','#34464c','#1f2f35','#132127'],
    ['#adf74b','#60884d','#284536','#112926'],
    ['#5cf8e7','#28bdaa','#147988','#103943'],
    ['#ffe479','#ffdf73','#f4ac3d','#b46621']
  ];
  const clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
  const star=(x,y,r,c)=>`<path transform="translate(${x} ${y}) scale(${r})" stroke="${ink}" stroke-width="2.4"
    fill="${c}" d="M0-13Q2-2 11 0Q2 2 0 13Q-2 2-11 0Q-2-2 0-13Z"/>`;
  const sides=draw=>draw(-1)+draw(1);
  const reflect=(s,part)=>`<g transform="translate(160 0) scale(${s} 1) translate(-160 0)">${part}</g>`;

  function pose(mood,phase,tap){
    const rest=mood==='rest', bright=mood==='bright', steady=mood==='steady';
    const a=phase*Math.PI*2, breath=Math.sin(a), rep=Math.sin(tap*Math.PI);
    return {
      rest, bright, steady, rep, breath,
      blink:rest||(!tap&&phase>.68&&phase<.76),
      smile:!!tap||bright,
      head:breath*1.5+rep*1.8+(rest?5:0),
      angle:(rest?10:bright?-5:-2)+Math.sin(a-.6)*1.2-rep*4,
      shoulders:(rest?7:0)+breath*1.5-rep*2.5,
      flex:rest?62+3*breath:(bright?-17:steady?-1:-9)+2*breath-rep*12,
      elbow:rest?104: -104-4*breath-rep*19,
      lower:rest?71:63+Math.sin(a-.3)*3,
      curl:rest?94:102+Math.sin(a+.8)*3+rep*57,
    };
  }

  function draw(look,{phase=0,tap=0,demo=false,sprite=false}={}){
    const {stage,build,height,softness,power,load=0,mood}=look;
    const p=pose(mood,phase,tap), hairUp=look.style==='ponytail';
    const id='step'+(++serial), [accent,jersey,fold,deep]=kits[stage];
    const paint=name=>'url(#'+id+'-'+name+')';
    const final=stage===4, trim=final?ink:accent, dark='#1b2b38';
    // Body data has already been mapped to bounded art parameters by the server.
    // Muscle contours are illustrative. Outfits change independently of strength.
    const mass=clamp((power? .24+power*.155+load*.72 : .14),.12,1);
    const spread=clamp(.94+mass*.18+build*.32-(hairUp ? .04 : 0),.83,1.22);
    const bulk=clamp(.82+mass*.42+build*.38+softness*.23,.77,1.34);
    const definition=clamp(.64+.35*mass-softness*1.48,.34,1);
    const waist=clamp(31+build*44+softness*36+(hairUp?-2:0),23,49);
    const thigh=clamp(.92+mass*.2+build*.46+softness*.23,.80,1.28);
    const shoulderX=160+49*spread, shoulderY=118+p.shoulders;
    const outer=160+44*spread, hip=160+waist, chest=160+42*spread+softness*11;
    const cols=(x,y)=>`translate(${x} ${y})`;
    const wrist=s=>`<g transform="translate(43 0)">
      <path fill="${stage>=2?dark:'#eff7ef'}" d="M-12-10L0-9V10L-12 11Z" stroke-width="3"/>
      <path stroke="${stage?accent:'#9cbbc0'}" d="M-7-8V9" stroke-width="4"/>
      ${s===-1&&power?dumbbell():''}
      <path fill="${skin}" stroke-width="3.5" d="M0-8Q3-14 11-13L18-9L22-2L19 8Q16 13 9 12L0 8Z"/>
      <path fill="${tan}" stroke="none" d="M3 5Q12 8 18 0L19-6L21 0L18 8Q16 12 8 10L2 7Z"/>
      <path d="M4-8Q7-5 8 1L13 2M16-7L18-4M17 6L14 6" fill="none" stroke="${shade}" stroke-width="2.3"/>
      <path d="M5-10L11-10" stroke="${sun}" stroke-width="2.5"/>
    </g>`;

    function dumbbell(){
      return `<g transform="translate(11 0) rotate(${-6+p.rep*3}) scale(${1+load*.83})" stroke-width="3.7">
        <rect x="-4" y="-24" width="8" height="48" rx="3" fill="#b0c2cb"/>
        ${sides(s=>`<g transform="scale(1 ${s})">
          <rect x="-8" y="20" width="16" height="13" rx="4" fill="#8295a3"/>
          <rect x="${-13-power*2}" y="15" width="${26+power*4}" height="11" rx="4" fill="#405360"/>
          <path d="M-7 20H7" stroke="${accent}" stroke-width="3"/>
          ${power>1?`<rect x="-12" y="25" width="24" height="7" rx="3" fill="${power===3?'#ffc554':dark}" stroke-width="2.7"/>`:''}
        </g>`)}
      </g>`;
    }
    function arm(s,front=false){
      const lifted=s===1, angle=lifted?p.flex:p.lower, fore=lifted?p.elbow:p.curl;
      const length=50+(mass-.5)*5, b=bulk+(lifted&&!p.rest?p.rep*.13:0);
      const segment=front?`
        <g transform="translate(${length} 0) rotate(${fore-angle})">
          <g transform="scale(1 ${.96+(bulk-1)*.8})">
            <path fill="${skin}" stroke-width="4" d="M-5-10Q6-18 21-13L35-8L36 8Q19 18 7 13Q-5 11-8 6"/>
            <path fill="${tan}" stroke="none" d="M-5 3Q3 8 15 5L34-3V7L20 12Q2 16-5 6Z"/>
            <path fill="${sun}" stroke="none" d="M0-10Q9-15 18-10L28-6Q16-6 9-2Z"/>
            <path d="M3 7Q13 8 24 1" fill="none" stroke="${shade}" stroke-width="2"/>
          </g>
          ${wrist(s)}
        </g>`:`
        <g transform="scale(${length/50} ${b})">
          <path stroke-width="4.3" fill="${skin}" d="M-10-10Q0-23 17-13Q30-24 44-12L53-9Q62 2 54 11Q47 15 42 13Q25 23 7 12L-10 11Z"/>
          <g opacity="${definition}" stroke="none">
            <path fill="${tan}" d="M-4-1Q3 8 14 7L22 7Q36 12 44 4L53 1L56 7Q51 14 41 11Q19 21-3 9Z"/>
            <path fill="${shade}" d="M3 6Q20 12 28 9L24 14Q16 16 3 11Z"/>
            <path fill="${sun}" d="M18-11Q29-20 40-12L43-7Q34-11 26-5L19-4Z"/>
            <path fill="${tan}" d="M12 0Q25 7 37 1Q27 11 13 6Z"/>
            <path stroke="${shade}" stroke-width="2.7" fill="none" d="M15 4Q26 9 36 3"/>
          </g>
        </g>`;
      return reflect(s,`<g transform="${cols(shoulderX,shoulderY)} rotate(${angle})">${segment}</g>`);
    }
    // Deltoids overlay both the arm and the outer edge of the jersey.
    const deltoid=s=>reflect(s,`<g transform="${cols(shoulderX-1,shoulderY)} scale(${bulk} ${bulk})">
      <path fill="${skin}" d="M-9-14Q5-23 15-13Q21-8 20 2Q19 10 10 14Q-3 18-12 9L-18-3Z" stroke="none"/>
      <path d="M-9-14Q6-23 17-12M-12 7Q-7 16 6 15" stroke="${ink}" stroke-width="3.8" fill="none"/>
      <g opacity="${definition}" stroke="none">
        <path fill="${tan}" d="M-9 1Q-3 7 5 5Q15 3 17-6Q19 11 7 13Q-3 16-9 8Z"/>
        <path fill="${sun}" d="M-6-11Q6-19 11-11Q1-13-5-3Z"/>
        <path d="M11-7Q19-2 14 5" fill="none" stroke="${shade}" stroke-width="2.4"/>
      </g>
    </g>`);
    function legs(s){
      // Ground the soles throughout the breathing and curl cycles.
      const x=160+24+(waist-31)*.41;
      return reflect(s,`<g transform="translate(${x} 230) scale(${thigh} 1)">
        <path d="M-21-18L18-20Q25-5 21 11L19 19Q27 32 18 52L16 60H-1Q0 41-8 32L-8 18Q-17 8-21-18Z" fill="${skin}"/>
        <path d="M-16-7L5-5Q-8 11 2 18L-6 24Q-13 11-16-7M-6 28Q12 42 19 23Q22 35 14 53H2Z" fill="${tan}" stroke="none"/>
        <g opacity="${definition}">
          <path d="M4-6Q1 7 9 12L16 1L15-9Z" fill="${sun}" stroke="none"/>
          <path d="M15-6Q20 3 12 12M-1 19Q2 24 10 21M16 25L13 33" fill="none" stroke="${shade}" stroke-width="2.5"/>
        </g>
        <path d="M-3 40Q9 44 20 38L18 56H1Z" fill="#f7faf4" stroke-width="3.3"/>
        <path d="M1 46L16 44" fill="none" stroke="${stage===0?dark:jersey}" stroke-width="3"/>
        <path d="M-1 54Q9 58 17 52L24 57L36 61Q42 64 40 72H-4Q-7 65-1 54Z" fill="${dark}"/>
        <path fill="#f3faf3" d="M-5 66L10 67L22 59L34 61Q40 62 40 71L38 74H-3Z" stroke-width="3.4"/>
        <path d="M-1 71H35" stroke="${stage?accent:'#819ca5'}" stroke-width="3"/>
        <path d="M14 57L10 60M20 58L16 62" stroke="#fff" stroke-width="2.6"/>
      </g>`);
    }

    function shorts(){
      return `<g transform="translate(160 187) scale(${1+(waist-31)*.016} 1) translate(-160 -187)">
        <path fill="${paint('shorts')}" d="M127 179H193Q203 193 205 221L171 230L160 211L149 230L115 221Q117 195 127 179Z"/>
        ${sides(s=>reflect(s,`<path d="M174 228L202 220L191 189" fill="none" stroke-width="5" stroke="${accent}"/>
          <path d="M166 197L180 203L169 202L180 217L164 206Z" fill="#425669" stroke="none"/>
          <path d="M176 192L186 199" stroke="${ink}" stroke-width="3.6"/>`))}
        <rect x="126" y="176" width="68" height="15" rx="6" fill="${stage>=2?'#151e2a':dark}" stroke-width="3.4"/>
        ${stage>=2?`<rect x="148" y="178" width="23" height="12" rx="2" fill="${accent}" stroke-width="3.2"/>
          <path d="M155 184H167" stroke-width="3"/>`:`<path d="M160 189L156 196M160 189L165 194" stroke-width="2.7" stroke="#c7d2d5"/>`}
      </g>`;
    }
    function torso(){
      const y=p.shoulders, inset=160+32*spread, armhole=160+36*spread;
      return `<path fill="${skin}" d="M142 ${83+p.head}L140 ${98+y}L${320-outer} ${105+y}L121 ${132+y}H199L${outer} ${105+y}L180 ${98+y}L178 ${83+p.head}Z"/>
        <path d="M141 ${90+p.head}Q155 ${109+y} 181 ${98+y}L173 ${111+y}L160 ${121+y}L138 ${103+y}Z" fill="${tan}" stroke="none"/>
        <path d="M142 ${97+y}L151 ${111+y}M178 ${97+y}L170 ${111+y}" stroke="${shade}" stroke-width="2.4"/>
        <path fill="${paint('jersey')}" d="M137 ${96+y}L${320-outer+4} ${102+y}Q${320-inset} ${121+y} ${320-chest} ${138+y}
          Q${320-hip-2} 160 ${320-hip} 180Q160 186 ${hip} 180Q${hip+2} 160 ${chest} ${138+y}
          Q${inset} ${121+y} ${outer-4} ${102+y}L183 ${96+y}Q160 ${134+y} 137 ${96+y}Z"/>
        ${sides(s=>reflect(s,`<path d="M${outer-5} ${105+y}Q${inset} ${125+y} ${chest-2} ${138+y}L${hip-4} 176L${hip-11} 177L${armhole-7} ${136+y}Z" fill="${stage===2?accent:deep}" stroke="none"/>
          <path d="M${outer-6} ${103+y}Q${inset-1} ${124+y} ${chest-3} ${138+y}" fill="none" stroke="${trim}" stroke-width="3.7"/>
          <path opacity="${definition}" fill="${deep}" stroke="none" d="M164 ${139+y}Q${chest-4} ${141+y} ${chest-6} ${126+y}Q${chest-1} ${151+y} 164 ${144+y}Z"/>
          <path d="M176 173L${hip-7} 158M175 160L${hip-8} 149" stroke="${deep}" stroke-width="3.6" opacity="${definition}" fill="none"/>`))}
        <path d="M138 ${100+y}Q160 ${136+y} 182 ${100+y}" stroke="${trim}" stroke-width="3.6" fill="none"/>
        <path class="step-mark" transform="translate(145 ${124+y}) scale(.66)" fill="${trim}" stroke="none"
          d="M12 5h22c4.7 0 6.2 4.3 3.4 8.3l-5.1 7.1 7.3-.1L25.3 39H13.7L26 22.6H15L3 39H0l12.2-18.6 12.3-.1 5.8-7.7H6.2zM40.3 5h7.4l-9.4 13h-7.4z"/>
        ${stage>=3?`<path d="M148 159H172L167 164H143ZM143 167H161L157 171H139Z" fill="${trim}" stroke="none" opacity=".74"/>`:''}`;
    }
    const eyes=s=>reflect(s,`<g transform="translate(176 65)">
      ${p.blink||p.rep>.48?`<path d="M-10 1Q-1 ${p.rest?7:-8} 10 0" fill="none" stroke-width="4.7"/>`:
        `<g transform="scale(1 ${p.steady ? .82 : 1})">
          <path d="M-9-2Q1-7 11-5L8 3Q1 9-7 4Z" fill="#fff9ed" stroke="none"/>
          <ellipse fill="${ink}" cx="-1.5" cy="-.3" rx="5.8" ry="7" stroke="none"/>
          <circle cx="-3" cy="-3" r="1.9" fill="white" stroke="none"/>
          <path d="M-10-2Q3-8 11-5" stroke-width="3.2" fill="none"/>
          ${hairUp?'<path d="M7-5L13-8L10-3Z" stroke-width="1.8"/>':''}
        </g>`}
      <path fill="${ink}" stroke-width="1.5" d="${p.rest?'M-10-14Q-2-11 8-12L7-9L-9-10Z':hairUp?'M-10-9Q-2-15 10-11L5-11L-9-6Z':'M-11-11L4-16L12-12L5-12L-8-6Z'}"/>
    </g>`);
    function hair(){
      if(hairUp)return `<path fill="${paint('hair')}" d="M123 59C110 31 128 9 153 13C176 3 207 28 196 62L191 74L186 51Q162 49 145 30Q143 43 132 50L129 70Z"/>
        <path fill="#536068" stroke="none" d="M123 39Q127 18 151 17L132 30L138 28L126 44ZM161 18Q182 17 191 40Q185 30 173 27L179 33Z"/>
        <path fill="none" stroke="${ink}" stroke-width="4" d="M147 29Q142 41 139 45M175 39Q185 43 191 68"/>`;
      return `<path fill="${paint('hair')}" d="M124 61L118 44L122 37L115 24L132 25L127 13L146 18L161 7L162 16L187 11L182 22L198 21L194 34Q203 47 193 62L189 69L184 42L177 37Q168 41 157 40L163 33L143 42L145 34L132 42L129 65Z"/>
        <path fill="#455461" stroke="none" d="M123 30L139 31L135 22L147 27L157 17L155 26L176 18L166 27L183 25L174 31L155 30L141 35L143 30L132 36Z"/>
        <path fill="none" d="M187 30L191 41M124 41L127 48" stroke-width="3.3" stroke="#4f6065"/>`;
    }
    function head(){
      const jaw=hairUp?'Q188 86 164 97Q158 100 152 96Q132 85 128 71':'L185 85L168 97Q160 100 151 96L135 86L128 71';
      return `<g class="step-head"><g transform="translate(160 ${p.head}) rotate(${p.angle} 0 87) scale(${1+softness*.3} 1) translate(-160 0)">
        ${hairUp?`<path d="M177 29Q197 7 218 27Q229 37 224 62Q219 87 230 90Q204 94 202 70L202 49Q197 34 177 36Z" fill="${paint('hair')}"/>
          <path d="M202 30Q220 32 216 61Q211 49 210 43Z" fill="#42535e" stroke="none"/>
          <path d="M189 24L197 35" stroke="${accent}" stroke-width="6"/>`:''}
        ${sides(s=>reflect(s,`<path d="M189 59Q202 52 201 65Q200 77 188 77Z" fill="${skin}" stroke-width="3.7"/>
          <path stroke="${shade}" d="M191 69L196 64" stroke-width="2.6"/>`))}
        <path fill="${skin}" d="M128 71L125 43Q131 19 160 18Q193 19 195 46L192 71${jaw}Z" stroke-width="4.3"/>
        <path fill="${tan}" stroke="none" d="M129 46L137 53L133 65L138 78L148 82L145 86Q164 99 182 81L174 79L185 72L187 48L192 51L189 71L183 83L166 95Q149 99 134 79L130 68Z"/>
        <path fill="${sun}" stroke="none" d="M134 46L150 39L172 43L186 50L147 48ZM153 71L161 62L161 74L154 76Z"/>
        ${hair()}
        ${stage?`<path d="M123 41Q160 32 197 40L196 52Q158 46 124 53Z" fill="${accent}" stroke-width="3.7"/>
          <path d="M139 40L132 50M147 39L140 49" stroke="${ink}" stroke-width="3.5"/>
          <path d="M165 41H182" stroke="#fff" stroke-width="2.8"/>`:''}
        <g class="step-eyes">${sides(eyes)}</g>
        <path d="M160 69L157 75L162 76" stroke="${shade}" stroke-width="2.5" fill="none"/>
        ${p.rest?`<path d="M153 85Q159 81 167 85" fill="none" stroke-width="2.9"/>`:
          p.smile?`<path d="M148 81Q162 84 173 79Q161 97 148 81Z" fill="#fff" stroke-width="2.8"/>`:
          `<path d="M152 83Q162 86 170 81" fill="none" stroke-width="3.3"/>`}
        ${p.steady||p.rest?`<path d="M190 67Q199 79 191 81Q183 82 190 67Z" fill="#94e5ee" stroke="#42676e" stroke-width="1.9"/>`:''}
      </g></g>`;
    }
    return `<svg class="step-art" xmlns="http://www.w3.org/2000/svg" viewBox="${sprite?'-10 -18 340 346':'0 -7 320 324'}" width="240" height="240" aria-hidden="true">
      <defs>
        <linearGradient id="${id}-jersey" x1="0" x2=".3" y1="0" y2="1">
          <stop stop-color="${jersey}"/><stop offset=".63" stop-color="${fold}"/><stop offset="1" stop-color="${deep}"/>
        </linearGradient>
        <linearGradient id="${id}-hair" x1="0" x2=".27" y1="0" y2="1">
          <stop stop-color="#273641"/><stop offset="1" stop-color="#0e1520"/>
        </linearGradient>
        <linearGradient id="${id}-shorts" x1="0" x2=".25" y1="0" y2="1">
          <stop stop-color="#344652"/><stop offset="1" stop-color="#141f2c"/>
        </linearGradient>
      </defs>
      <ellipse cx="160" cy="305" rx="79" ry="8" fill="#060e15" opacity=".35"/>
      <g stroke="${ink}" stroke-width="4.2" stroke-linejoin="round" stroke-linecap="round" transform="translate(160 305) scale(1 ${1+height*.67}) translate(-160 -305)">
        ${sides(legs)}
        ${shorts()}
        ${sides(arm)}
        ${sides(deltoid)}
        ${torso()}
        ${head()}
        ${sides(s=>arm(s,true))}
        ${p.rest?`<path d="M217 28Q194 39 209 56Q223 69 237 48Q216 50 217 28Z" fill="#b0ddff" stroke-width="3"/>`:''}
        ${!p.rest&&(final||tap)?star(208,30,1,accent)+star(223,23,.53,'#fff'):''}
        ${final||tap?star(66,57,.9,'#ffe17e')+star(84,41,.53,'#fff'):''}
      </g>
      ${demo?'<rect x="128" y="292" width="64" height="26" rx="13" fill="#162420"/><text x="160" y="311" font-family="Microsoft YaHei" font-size="18" text-anchor="middle" fill="#cbf991">演示</text>':''}
    </svg>`;
  }
  window.ByTimeCompanionArt=Object.freeze({draw});
})();
