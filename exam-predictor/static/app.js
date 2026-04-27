const main = document.getElementById('main');
const runStamp = document.getElementById('runStamp');
let cache = {};

async function get(path){ const r = await fetch(path); return r.json(); }
function setStamp(ts){ runStamp.textContent = `Last run: ${ts || '-'}`; }

function topicCard(t){
  const score10 = Math.min(10, Math.round((t.final_score || 0) * 10) || 1);
  return `<div class="card"><h3>${t.name} <small>Likelihood ${score10}/10</small></h3>
    <div class="bar"><div style="width:${Math.min(100,score10*10)}%"></div></div>
    <p>Mentions: ${t.transcript_mentions || 0}</p>
    <div class="chips">${(t.top_terms||[]).map(x=>`<span>${x}</span>`).join('')}</div>
    <ul>${(t.study_bullets||[]).map(b=>`<li>${b}</li>`).join('')}</ul>
    ${(t.verbatim_phrases||[]).map(q=>`<div class='quote'>${q}</div>`).join('')}
  </div>`;
}

async function renderTopics(){
  const d = await get('/api/topics'); setStamp(d.last_run); cache.topics=d.topics;
  main.innerHTML = `<h2>Topics</h2>${d.topics.map(topicCard).join('')}<canvas id='donut'></canvas>`;
  new Chart(document.getElementById('donut'), {type:'doughnut', data:{labels:d.topics.map(t=>t.name), datasets:[{data:d.topics.map(t=>t.final_score||0)}]}});
}

async function renderTerms(){
  const d = await get('/api/terms'); setStamp(d.last_run);
  const scores = d.terms.map(x=>x.final_score);
  const q80 = scores[Math.floor(scores.length*0.2)] || 0;
  const q40 = scores[Math.floor(scores.length*0.6)] || 0;
  main.innerHTML = `<h2>All Terms</h2><table><tr><th>Term</th><th>Overlap</th><th>TF</th><th>TF-IDF</th><th>Emphasis</th><th>Recency</th></tr>${d.terms.map(r=>{
    const cls = r.final_score>=q80?'row-top':(r.final_score>=q40?'row-mid':'');
    return `<tr class='${cls}'><td>${r.term}</td><td>${r.overlap_score}</td><td>${r.transcript_freq}</td><td>${r.slide_tfidf}</td><td>${r.emphasis_boost}</td><td>${r.recency_weight}</td></tr>`;
  }).join('')}</table><button id='csv'>Export CSV</button><canvas id='bars'></canvas>`;
  document.getElementById('csv').onclick = () => {
    const lines = ['term,overlap_score,transcript_freq,slide_tfidf,emphasis_boost,recency_weight'];
    d.terms.forEach(r=>lines.push([r.term,r.overlap_score,r.transcript_freq,r.slide_tfidf,r.emphasis_boost,r.recency_weight].join(',')));
    const blob = new Blob([lines.join('\n')], {type:'text/csv'});
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'terms.csv'; a.click();
  };
  const top = d.terms.slice(0,15);
  new Chart(document.getElementById('bars'), {type:'bar', data:{labels:top.map(t=>t.term), datasets:[{label:'Overlap', data:top.map(t=>t.final_score)}]}, options:{indexAxis:'y'}});
}

async function renderGaps(){
  const d = await get('/api/gaps'); setStamp(d.last_run);
  const l = d.slide_heavy_topics || [], r = d.transcript_heavy_topics || [];
  main.innerHTML = `<h2>Gaps</h2><div class='layout2'><div><h3>Slide-heavy</h3>${l.slice(0,20).map(x=>`<div class='card'>⚠️ ${x.term}</div>`).join('')}</div><div><h3>Transcript-heavy</h3>${r.slice(0,20).map(x=>`<div class='card'>${x.term}</div>`).join('')}</div></div><canvas id='gapChart'></canvas>`;
  new Chart(document.getElementById('gapChart'), {type:'bar', data:{labels:l.slice(0,10).map(x=>x.term), datasets:[{label:'Slide TF-IDF', data:l.slice(0,10).map(x=>x.slide_tfidf)},{label:'Transcript Freq', data:l.slice(0,10).map(x=>x.transcript_freq)}]}});
}

async function renderQuickhits(){
  const d = await get('/api/quickhits'); setStamp(d.last_run);
  main.innerHTML = `<h2>Quick Hits</h2><div id='qh'>${d.quickhits.map((x,i)=>`<div class='card'><input type='checkbox' class='study' data-i='${i}'/> ${x.term} <b>${x.score_effort}</b></div>`).join('')}</div><div class='bar'><div id='progress' style='width:0%'></div></div>`;
  const update = ()=>{ const total=document.querySelectorAll('.study').length; const done=document.querySelectorAll('.study:checked').length; document.getElementById('progress').style.width = `${total?done/total*100:0}%`; };
  document.querySelectorAll('.study').forEach(x=>x.onchange=update);
}

async function renderFiles(){
  const d = await get('/api/meta'); setStamp(d.last_run);
  const roots = (d.search_roots || []).map(r => `<li><code>${r}</code></li>`).join('');
  main.innerHTML = `<h2>Files</h2><p>Total files: ${d.total_files} | Total pages/slides: ${d.total_slide_pages}</p>
  <div class='card'>
    <h3>Upload Slides (.pptx or .pdf)</h3>
    <input id='uploadFiles' type='file' multiple accept='.pptx,.pdf' />
    <button id='uploadBtn'>Upload + Re-run</button>
    <div id='uploadMsg'></div>
  </div>
  <p><b>Scanned directories</b></p><ul>${roots || '<li><i>None</i></li>'}</ul>
  <table><tr><th>Filename</th><th>Week</th><th>Count</th><th>Status</th></tr>${(d.files||[]).map(f=>`<tr><td>${f.filename}</td><td>${f.inferred_week}</td><td>${f.slide_count}</td><td style='color:${f.parse_status==='parsed'?'green':'red'}'>${f.parse_status}</td></tr>`).join('')}</table>`;

  const btn = document.getElementById('uploadBtn');
  btn.onclick = async () => {
    const el = document.getElementById('uploadFiles');
    if (!el.files.length) return;
    const fd = new FormData();
    [...el.files].forEach(f => fd.append('files', f));
    const res = await fetch('/api/upload', { method: 'POST', body: fd });
    const out = await res.json();
    document.getElementById('uploadMsg').textContent = `Saved ${out.saved_count} files.`;
    renderFiles();
  };
}

async function renderSettings(){
  main.innerHTML = `<h2>Settings</h2><div class='settings card'>
  <label>Recency multiplier <input id='rec' type='range' min='1' max='3' step='0.1' value='1.5'></label>
  <label>Emphasis boost <input id='emp' type='range' min='1' max='5' step='0.1' value='2'></label>
  <label>Top N topics <input id='topn' type='number' min='3' max='30' value='10'></label>
  <button id='rerun'>Re-run Analysis</button></div>`;
  document.getElementById('rerun').onclick = async ()=>{
    await fetch('/api/rerun',{method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({recency_multiplier:+rec.value, emphasis_boost:+emp.value, top_n:+topn.value})});
    renderTopics();
  };
}

const routes = {topics:renderTopics, terms:renderTerms, gaps:renderGaps, quickhits:renderQuickhits, files:renderFiles, settings:renderSettings};
document.querySelectorAll('aside button').forEach(btn=>btn.onclick=()=>routes[btn.dataset.view]());
renderTopics();
