(() => {
  'use strict';
  const DAY=86400000;
  const ordinal=d=>Date.parse(d+'T00:00:00Z')/DAY;
  const iso=n=>new Date(n*DAY).toISOString().slice(0,10);
  const number=n=>n.toLocaleString('zh-CN',{maximumFractionDigits:2});
  const date=(d,year=false)=>d.replace(/^(\d{4})-(\d\d)-(\d\d)$/,(_,y,m,t)=>
    (year?y+'年':'')+Number(m)+'月'+Number(t)+'日');
  const label=r=>date(r.date,true)+' · '+number(r.weight)+' 公斤';

  // Day positions include missing days. Never interpolate between isolated observations.
  function plot(metrics,until,period){
    const end=ordinal(until),start=end-period+1;
    const byDay=new Map();
    for(const r of metrics){
      if(!(Number.isFinite(r.weight)&&r.weight>0&&Number.isSafeInteger(r.id)))continue;
      const day=ordinal(r.date);
      if(day>=start&&day<=end&&iso(day)===r.date&&(!byDay.has(day)||byDay.get(day).id<r.id))byDay.set(day,r);
    }
    const records=[...byDay].sort((a,b)=>a[0]-b[0]);
    if(!records.length)return '<div class="chart-empty">近'+period+'天没有体重记录（公斤）。</div>';
    const last=records.at(-1)[1],first=records[0][1],vals=records.map(([,r])=>r.weight);
    const min=Math.min(...vals),max=Math.max(...vals),spread=Math.max(.4,max-min);
    const paths=[],buttons=[];
    for(const [i,[day,row]] of records.entries()){
      const x=+(2+96*(day-start)/(period-1)).toFixed(3);
      const y=+(50-74*(row.weight-(min+max)/2)/spread).toFixed(3);
      if(!i||records[i-1][0]!==day-1)paths.push([]);
      paths.at(-1).push([x,y]);
      const active=i===records.length-1;
      buttons.push(`<button type="button" data-weigh="${row.id}" aria-label="${label(row)}，编辑当天记录"
        style="left:${x}%;top:${y}%" title="${label(row)}" tabindex="${active?0:-1}"></button>`);
    }
    const gradient='weight-wash';
    const chart=paths.filter(p=>p.length>1).map(p=>{
      const line='M'+p.map(([x,y])=>x+' '+y).join(' L');
      return `<path d="${line} V100 H${p[0][0]} Z" fill="url(#${gradient})"/><path class="chart-line" d="${line}"/>`;
    }).join('');
    const delta=Math.round((last.weight-first.weight)*100)/100;
    const change=records.length<2?'':`<span class="wt-delta" title="${date(first.date,true)}至${date(last.date,true)}">首末 ${delta>0?'+':''}${number(delta)} 公斤</span>`;
    const axis=[0,1,2,3].map(i=>'<span>'+date(iso(start+Math.round(i*(period-1)/3)))+'</span>').join('');
    return `<div class="wt-plot" role="group" aria-label="近${period}天体重，${records.length}天有记录，缺测断开。方向键选日期，回车编辑">
      <div class="trend-meta"><div class="trend-value">${number(last.weight)}<small>公斤</small></div>${change}
      <span class="wt-days">${records.length} / ${period} 天</span></div>
      <div class="chart-wrap">
        <div class="wt-canvas">
          <svg class="trend-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <defs><linearGradient id="${gradient}" x2="0" y2="1"><stop offset="0" stop-color="var(--lime)" stop-opacity=".17"/><stop offset="1" stop-color="var(--lime)" stop-opacity="0"/></linearGradient></defs>
            <path class="grid-line" vector-effect="non-scaling-stroke" d="M0 13H100 M0 50H100 M0 87H100"/>${chart}
          </svg>${buttons.join('')}
        </div>
        <div class="chart-axis">${axis}</div>
      </div>
      <button type="button" data-weigh-open aria-live="polite">${label(last)}　›</button>
    </div>`;
  }
  function bind(root,ctx){
    for(const chart of root.querySelectorAll('.wt-plot')){
      const dots=[...chart.querySelectorAll('[data-weigh]')];
      const open=chart.querySelector('[data-weigh-open]');
      let selected=dots.at(-1);
      const select=b=>{
        if(!b||selected===b)return;
        selected.tabIndex=-1;
        selected=b;selected.tabIndex=0;
        open.textContent=b.title+'　›';
      };
      const edit=()=>{
        if(!ctx.isCurrent?.()||!chart.isConnected)return;
        window.ByTimeFeatures.open('edit-metric',ctx,Number(selected.dataset.weigh));
      };
      open.onclick=edit;
      for(const [i,b] of dots.entries()){
        b.onclick=()=>{select(b);edit()};
        b.onfocus=()=>select(b);
        b.onpointerenter=e=>{if(e.pointerType==='mouse'&&!chart.contains(document.activeElement))select(b)};
        b.onkeydown=e=>{
          const target=({Home:0,End:dots.length-1,ArrowLeft:i-1,ArrowRight:i+1})[e.key];
          if(!Number.isInteger(target))return;
          e.preventDefault();dots[target]?.focus({preventScroll:true});
        };
      }
    }
  }
  window.ByTimeWeight=Object.freeze({plot,bind});
})();
