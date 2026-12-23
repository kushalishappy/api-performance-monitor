'use strict';
const $ = id => document.getElementById(id);
let state = {targets: [], history: []};
function node(tag, text, className) {const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(className)el.className=className;return el;}
async function refresh(){
  const response=await fetch('/api/metrics'); if(!response.ok)throw new Error('Could not load metrics');
  state=await response.json();render();$('message').textContent='View updated. No target checks were triggered.';
}
function render(){
  $('cards').replaceChildren();
  for(const t of state.targets){
    const card=node('article',undefined,'card');card.append(node('h2',t.name),node('p',t.url,'url'));
    const stats=node('div',undefined,'stats');
    for(const [value,label] of [[t.count,'checks'],[t.error_rate+'%','errors'],[t.avg_ms===null?'—':t.avg_ms,'avg ms']]){const item=node('div');item.append(node('strong',value),node('span',label));stats.append(item);}
    card.append(stats,node('p',t.insight));const btn=node('button','Check this target');btn.onclick=()=>runCheck(t.id);card.append(btn);$('cards').append(card);
  }
  const selected=$('target').value;$('target').replaceChildren();
  for(const t of state.targets){const option=node('option',t.name);option.value=t.id;$('target').append(option);}
  if(state.targets.some(t=>t.id===selected))$('target').value=selected;
  $('history').replaceChildren();
  for(const row of state.history){const tr=node('tr');for(const value of [row.checked_at,row.target_id,row.status_code===null?'No response':row.status_code,row.response_ms])tr.append(node('td',value));tr.append(node('td',row.ok?'PASS':'FAIL',row.ok?'pass':'fail'),node('td',row.error||'Expected status received'));$('history').append(tr);}
  if(!state.history.length){const tr=node('tr');const td=node('td','No checks recorded yet. Click Check all targets.');td.colSpan=6;tr.append(td);$('history').append(tr);}
  draw();
}
function draw(){
  const c=$('chart'),ctx=c.getContext('2d');const rows=state.history.filter(r=>r.target_id===$('target').value).reverse();
  const W=c.width,H=c.height,L=65,R=25,T=25,B=45;ctx.clearRect(0,0,W,H);ctx.font='14px system-ui';
  const max=Math.max(100,state.slow_threshold_ms,...rows.map(r=>r.response_ms))*1.15;
  const x=i=>L+(rows.length<2?(W-L-R)/2:i*(W-L-R)/(rows.length-1));const y=v=>H-B-v/max*(H-T-B);
  for(let i=0;i<=4;i++){let v=max*i/4;ctx.strokeStyle='#dce4ed';ctx.beginPath();ctx.moveTo(L,y(v));ctx.lineTo(W-R,y(v));ctx.stroke();ctx.fillStyle='#506477';ctx.fillText(Math.round(v)+'',4,y(v)+5);}
  ctx.fillText('ms',8,15);ctx.fillText('Checks in time order →',L,H-12);
  const threshold=state.slow_threshold_ms;ctx.setLineDash([7,5]);ctx.strokeStyle='#b57608';ctx.beginPath();ctx.moveTo(L,y(threshold));ctx.lineTo(W-R,y(threshold));ctx.stroke();ctx.setLineDash([]);
  if(rows.length){ctx.strokeStyle='#187981';ctx.lineWidth=2;ctx.beginPath();rows.forEach((r,i)=>i?ctx.lineTo(x(i),y(r.response_ms)):ctx.moveTo(x(i),y(r.response_ms)));ctx.stroke();rows.forEach((r,i)=>{ctx.fillStyle=r.ok?'#187981':'#b62c3d';ctx.beginPath();ctx.arc(x(i),y(r.response_ms),4,0,Math.PI*2);ctx.fill();});}
  $('chart-caption').textContent=rows.length?rows.length+' samples. Dashed line: slow threshold '+threshold+' ms. First: '+rows[0].checked_at+'. Last: '+rows[rows.length-1].checked_at+'.':'No samples for this target yet.';
}
async function runCheck(targetId){
  document.querySelectorAll('button').forEach(b=>b.disabled=true);$('message').textContent='Checking… please wait for configured timeouts.';
  try{const response=await fetch('/api/check',{method:'POST',headers:{'Content-Type':'application/json','X-Monitor-Token':document.querySelector('meta[name="monitor-token"]').content},body:JSON.stringify(targetId?{target_id:targetId}:{})});const result=await response.json();if(!response.ok)throw new Error(result.error||'Check failed');await refresh();$('message').textContent='Checks completed and saved.';}
  catch(error){$('message').textContent=error.message;}
  finally{document.querySelectorAll('button').forEach(b=>b.disabled=false);}
}
$('check-all').onclick=()=>runCheck();$('refresh').onclick=()=>refresh().catch(e=>$('message').textContent=e.message);$('target').onchange=draw;
refresh().catch(e=>$('message').textContent=e.message);
