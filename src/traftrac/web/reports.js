const $ = id => document.getElementById(id);
const selected = new Set();
let all = [], compared = [], request = 0, timer;
function el(tag, text) { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; return node; }
async function api(url) { const r = await fetch(url), data = await r.json(); if (!r.ok) throw new Error(data.detail || 'Request failed.'); return data; }
function compareButton() { $('compare').disabled = !selected.size; $('compare').textContent = selected.size ? `Compare ${selected.size} counts` : 'Compare selected'; }
async function load() {
  const sequence = ++request;
  const query = new URLSearchParams({q:$('search').value,start:$('from').value,end:$('to').value,kind:$('kind').value,door:$('door').value});
  $('message').textContent = 'Loading…';
  try {
    const rows = await api(`/api/history?${query}`); if (sequence !== request) return;
    $('rows').replaceChildren();
    for (const row of rows) {
      const tr = el('tr'), cell = el('td'), checkbox = el('input'); checkbox.type = 'checkbox'; checkbox.checked = selected.has(row.key); checkbox.setAttribute('aria-label',`Compare ${row.name}`);
      checkbox.onchange = () => {
        if (checkbox.checked && selected.size >= 6) { checkbox.checked = false; $('message').textContent = 'Choose up to six counts.'; return; }
        checkbox.checked ? selected.add(row.key) : selected.delete(row.key); compareButton();
      };
      cell.append(checkbox); tr.append(cell);
      for (const value of [row.name,new Date(row.started_at).toLocaleString(),row.inflow,row.outflow,row.peak,row.status]) tr.append(el('td',value));
      const links = el('td'), report = el('a','Report'); report.href = row.report_url; report.target = '_blank'; report.rel = 'noopener'; links.append(report);
      if (row.replay_url) { const replay = el('a','Replay'); replay.href = row.replay_url; links.append(document.createTextNode(' · '),replay); }
      if (row.kind === 'site') { const csv = el('a','Download'); csv.href = `/api/site/sessions/${row.id}/bundle.zip`; links.append(document.createTextNode(' · '),csv); }
      tr.append(links); $('rows').append(tr);
    }
    $('message').textContent = rows.length ? `${rows.length} counts` : 'No counts match these filters.';
  } catch (error) { if (sequence === request) $('message').textContent = error.message; }
}
function draw() {
  const svg = $('comparisonChart'); svg.replaceChildren(); $('legend').replaceChildren(); $('doorComparison').replaceChildren();
  const measure = $('measure').value, occupancy = measure === 'inside', duration = Math.max(1,...compared.map(s=>s.duration));
  const series = compared.map(s=>occupancy ? s.timeline : s.intervals);
  const maximum = Math.max(1,...series.flat().map(r=>r[measure])), minimum = Math.min(0,...series.flat().map(r=>r[measure]));
  const x=t=>50+t/duration*910, y=v=>210-(v-minimum)/(maximum-minimum)*185, ns='http://www.w3.org/2000/svg';
  function add(tag,attrs,text) { const e=document.createElementNS(ns,tag); for(const [key,value] of Object.entries(attrs)) e.setAttribute(key,value); if(text!==undefined)e.textContent=text;svg.append(e);return e; }
  for(let i=0;i<5;i++) { const t=duration*i/4; add('text',{x:x(t),y:245,'text-anchor':'middle'},(t/60).toFixed(1)); const v=minimum+(maximum-minimum)*i/4; add('text',{x:35,y:y(v)+4,'text-anchor':'end'},Number.isInteger(v)?v:v.toFixed(1)); add('line',{x1:50,x2:960,y1:y(v),y2:y(v),stroke:'#17221b18'}); }
  const colors=['#176740','#9b3c2d','#35639b','#815190','#8a6418','#245e66'];
  compared.forEach((session,i)=>{
    const rows=series[i]; if(!rows.length)return;
    let path=`M${x(0)} ${y(rows[0][measure])}`;for(const r of rows)path+=`H${x(r.seconds)}V${y(r[measure])}`;path+=`H${x(session.duration)}`;
    const p=add('path',{d:path,fill:'none',stroke:colors[i],'stroke-width':2.5,'stroke-dasharray':i%2?'7 3':'none'}); const title=document.createElementNS(ns,'title');title.textContent=session.name;p.append(title);
    const label=el('span',`${session.name} · peak ${session.peak} · ${session.inflow} in · ${session.outflow} out`);label.style.borderLeft=`4px solid ${colors[i]}`;$('legend').append(label);
    if(session.doors.length) { const heading=el('h3',session.name),table=el('table'),head=el('tr'); for(const text of ['Door','In','Out'])head.append(el('th',text));table.append(head);for(const door of session.doors){const tr=el('tr');for(const v of [door.name,door.inflow,door.outflow])tr.append(el('td',v));table.append(tr);}$('doorComparison').append(heading,table); }
  });
}
$('compare').onclick=async()=>{try{compared=await api(`/api/reports/compare?ids=${encodeURIComponent([...selected].join(','))}`);$('comparison').hidden=false;draw();$('comparison').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});}catch(error){$('message').textContent=error.message;}};
$('measure').onchange=draw;
$('filters').onsubmit=e=>{e.preventDefault();load();};
$('filters').oninput=()=>{clearTimeout(timer);timer=setTimeout(load,250);};
$('filters').onreset=()=>{selected.clear();compareButton();setTimeout(load,0);};
$('message').textContent = 'Loading…';
try { all=await api('/api/history'); const doors=new Map(all.flatMap(r=>r.doors).map(d=>[d.id,d.name]));for(const [id,name] of doors){const option=el('option',name);option.value=id;$('door').append(option);}await load(); }catch(error){$('message').textContent=error.message;}
