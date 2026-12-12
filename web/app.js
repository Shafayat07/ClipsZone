const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const api = async (path, opts = {}) => {
  const r = await fetch(path, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || r.statusText);
  return body;
};
const post = (path, data) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
const fmtDur = s => {
  s = Math.round(s || 0);
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(x).padStart(2, '0');
};
const fmtNum = n => n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? (n / 1e3).toFixed(0) + 'K' : (n || 0);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

let STYLES = [], style = 'auto', selected = new Set(), openJob = null, videos = [];

// ---------- tabs
$$('.tab').forEach(t => t.onclick = () => {
  $$('.tab').forEach(x => x.classList.toggle('active', x === t));
  $$('.panel').forEach(p => p.classList.toggle('active', p.id === 'f-' + t.dataset.tab));
});

const tri = v => v === '' ? null : v === 'true';
const opts = () => ({style, n_clips: +$('#n-clips').value || 5, judge: $('#judge').value,
                     language: $('#lang').value.trim() || null,
                     jump_cuts: tri($('#o-jump').value), emoji: tri($('#o-emoji').value),
                     censor: tri($('#o-censor').value), hook_first: tri($('#o-hookfirst').value), story: tri($('#o-story').value),
                     voiceover: $('#o-vo').value || null, fps: +$('#o-fps').value || null,
                     music: $('#o-music').value === 'none' ? '' : ($('#o-music').value || null),
                     profile: $('#profile').value || null});

// ---------- status + styles
async function init() {
  STYLES = await api('/api/styles');
  try {
    const profs = await api('/api/profiles');
    $('#profile').innerHTML = '<option value="">none</option>' + profs.map(p =>
      `<option value="${esc(p.key)}" title="${esc(p.description)}">${esc(p.name)}</option>`).join('');
  } catch (e) { /* profiles are optional */ }
  $('#styles').innerHTML = STYLES.map(s => `<div class="style ${s.key === style ? 'sel' : ''}" data-k="${s.key}">
      <h4>${esc(s.name)}</h4><p>${esc(s.description)}</p></div>`).join('');
  $$('.style').forEach(el => el.onclick = () => {
    style = el.dataset.k;
    $$('.style').forEach(x => x.classList.toggle('sel', x === el));
  });
  const st = await api('/api/status');
  const music = Object.entries(st.music).map(([k, v]) => `${k}:${v}`).join(' ');
  $('#status').innerHTML = `<span class="pill on" title="built-in free judge">Free judge on</span>
    <span class="pill ${st.ollama ? 'on' : ''}" title="${esc(st.ollama_model)}">Local AI ${st.ollama ? 'ready' : 'not running'}</span>
    <span class="pill ${st.llm ? 'on' : ''}" title="${esc(st.claude_model)}">Claude ${st.llm ? 'signed in' : 'off'}</span>
    <span class="pill ${st.whisper !== 'off' ? 'on' : ''}">Whisper ${esc(st.whisper)}</span>
    <span class="pill ${Object.values(st.tts || {}).includes('ready') ? 'on' : ''}" title="${esc(Object.entries(st.tts || {}).map(([k, v]) => k + ': ' + v).join('\n'))}">Voiceover ${Object.entries(st.tts || {}).filter(([, v]) => v === 'ready').map(([k]) => k).join('+') || 'not installed'}</span>
    <span class="pill" title="tracks per mood folder">music ${esc(music) || 'none'}</span>`;
  refreshJobs();
  setInterval(refreshJobs, 2500);
}

// ---------- channel
$('#f-channel').onsubmit = async e => {
  e.preventDefault();
  const btn = $('button', e.target);
  btn.disabled = true; btn.textContent = 'Scanning channel…';
  try {
    const r = await post('/api/channel', {url: $('#channel-url').value, limit: 30});
    videos = r.videos; selected.clear();
    $('#channel-name').textContent = (videos[0]?.channel || 'Channel') + ' — ranked by clip potential';
    renderVideos();
    $('#channel-results').classList.remove('hidden');
  } catch (err) { alert(err.message); }
  btn.disabled = false; btn.textContent = 'Find videos';
};

function renderVideos() {
  $('#videos').innerHTML = videos.map(v => `<div class="vid ${selected.has(v.url) ? 'sel' : ''}" data-u="${esc(v.url)}">
      ${v.is_stream ? '<span class="badge">STREAM</span>' : ''}<span class="check"></span>
      <img src="${esc(v.thumbnail)}" loading="lazy" alt="">
      <div class="t">${esc(v.title)}</div>
      <div class="m">${fmtNum(v.views)} views · ${fmtDur(v.duration)}</div></div>`).join('');
  $$('.vid').forEach(el => el.onclick = () => {
    const u = el.dataset.u;
    if (selected.has(u)) selected.delete(u); else selected.add(u);
    renderVideos();
  });
  $('#clip-selected').disabled = !selected.size;
  $('#clip-selected').textContent = `Clip selected (${selected.size})`;
}
$('#pick-top').onclick = () => { selected = new Set(videos.slice(0, 3).map(v => v.url)); renderVideos(); };
$('#clip-selected').onclick = async () => {
  const o = opts();
  await post('/api/jobs/batch', {urls: [...selected], ...o});
  selected.clear(); renderVideos(); refreshJobs();
};

// ---------- single video / upload
$('#f-video').onsubmit = async e => {
  e.preventDefault();
  try {
    await post('/api/jobs', {url: $('#video-url').value, ...opts()});
    $('#video-url').value = '';
    refreshJobs();
  } catch (err) { alert(err.message); }
};
$('#f-upload').onsubmit = async e => {
  e.preventDefault();
  const fd = new FormData(), o = opts();
  fd.append('file', $('#file').files[0]);
  for (const [k, v] of Object.entries(o)) fd.append(k, v === null || v === undefined ? '' : v);
  if (o.music === '') fd.set('music', 'none');
  const btn = $('button', e.target);
  btn.disabled = true; btn.textContent = 'Uploading…';
  try { await api('/api/upload', {method: 'POST', body: fd}); refreshJobs(); } catch (err) { alert(err.message); }
  btn.disabled = false; btn.textContent = 'Upload & clip';
};

// ---------- jobs
async function refreshJobs() {
  const jobs = await api('/api/jobs').catch(() => []);
  if (!jobs.length) { $('#jobs').innerHTML = '<p class="muted">No jobs yet.</p>'; return; }
  $('#jobs').innerHTML = jobs.map(j => `<div class="job" data-id="${j.id}">
      <div><div class="name">${esc(j.video?.title || j.id)}</div><div class="msg">${esc(j.error || j.message)}</div></div>
      <div class="bar"><i style="width:${Math.round((j.status === 'done' ? 1 : j.progress) * 100)}%"></i></div>
      <div class="st ${j.status}">${j.status === 'done' ? j.n + ' clips' : j.status}</div>
      <button class="x" title="Delete">✕</button></div>`).join('');
  $$('.job').forEach(el => {
    el.onclick = e => { if (!e.target.classList.contains('x')) showJob(el.dataset.id); };
    $('.x', el).onclick = async () => {
      if (!confirm('Delete this job and its clips?')) return;
      await api('/api/jobs/' + el.dataset.id, {method: 'DELETE'});
      if (openJob === el.dataset.id) closeJob();
      refreshJobs();
    };
  });
  if (openJob) {
    const j = jobs.find(x => x.id === openJob);
    if (j && (j.status === 'running' || j.status === 'queued' || lastStatus !== j.status)) showJob(openJob, true);
  }
}

let lastRendered = '', lastStatus = '';
async function showJob(id, quiet) {
  const j = await api('/api/jobs/' + id);
  openJob = id; lastStatus = j.status;
  const sig = id + j.status + j.clips.length + j.clips.map(c => c.version || 1).join();
  $('#job-view').classList.remove('hidden');
  $('#jv-title').textContent = j.video?.title || id;
  $('#jv-meta').innerHTML = `${esc(j.video?.channel || '')} · ${fmtDur(j.video?.duration)} · style <b>${esc(j.style_used || j.options.style)}</b>
     · judge <b>${esc(j.judge || '-')}</b>
     · signals: ${(j.signals || []).map(esc).join(', ') || '—'} · ${esc(j.error || j.message)}`
     + (j.status === 'error' ? ` <button class="primary small" id="jv-resume" title="Reuses downloads, analysis and finished clips">Resume</button>` : '')
     + ((j.warnings || []).length ? `<div class="warn">${j.warnings.map(esc).join('<br>')}</div>` : '');
  const rb = $('#jv-resume');
  if (rb) rb.onclick = async () => {
    rb.disabled = true;
    try { await api(`/api/jobs/${id}/resume`, {method: 'POST'}); refreshJobs(); showJob(id, true); }
    catch (err) { alert(err.message); rb.disabled = false; }
  };
  drawCurve(j);
  if (quiet && sig === lastRendered) return;
  lastRendered = sig;
  const tpl = $('#clip-tpl');
  $('#clips').innerHTML = '';
  for (const c of j.clips) $('#clips').append(clipCard(tpl, id, c));
  if (!quiet) $('#job-view').scrollIntoView({behavior: 'smooth'});
}

function clipCard(tpl, id, c) {
  const el = tpl.content.firstElementChild.cloneNode(true);
  const v = '?v=' + (c.version || 1);
  $('video', el).src = `/media/${id}/${c.file}${v}`;
  $('video', el).poster = `/media/${id}/${c.thumb}${v}`;
  $('.num', el).textContent = Math.round(c.score);
  $('.cat', el).textContent = c.category || '';
  $('.hook', el).value = c.hook || '';
  $('.title', el).value = c.title || '';
  $('.tags', el).innerHTML = (c.hashtags || []).map(h => `<span>${esc(h)}</span>`).join('');
  $('.reasons', el).innerHTML = Object.entries(c.reasons || {}).map(([k, x]) => `<span>${esc(k)} ${Math.round(x * 100)}%</span>`).join('')
    + (c.ai_score != null ? `<span>judge ${Math.round(c.ai_score)}</span>` : '') + `<span>${esc(c.layout)}</span>`
    + (c.jump_cuts ? `<span>${c.jump_cuts} jump cuts</span>` : '');
  $('.times', el).textContent = `${fmtDur(c.start)} → ${fmtDur(c.end)} · ${Math.round(c.out_length || c.length)}s Short`;
  $('.dl', el).href = `/media/${id}/${c.file}?download=1`;
  $('.srt', el).href = `/media/${id}/${c.srt}?download=1`;
  $('.txt', el).href = `/media/${id}/${c.txt}?download=1`;
  $('.copy', el).onclick = () => navigator.clipboard.writeText(c.caption ? c.caption.replace(c.title, $('.title', el).value) : `${$('.title', el).value} ${(c.hashtags || []).join(' ')}`);
  $('.restyle', el).innerHTML = STYLES.map(s => `<option value="${s.key}" ${s.key === c.style ? 'selected' : ''}>${esc(s.name)}</option>`).join('');
  $('.rerender', el).onclick = async e => {
    e.target.disabled = true; e.target.textContent = 'Rendering…';
    try {
      await post(`/api/jobs/${id}/clips/${c.index}`, {hook: $('.hook', el).value, title: $('.title', el).value, style: $('.restyle', el).value});
      lastRendered = ''; showJob(id, true);
    } catch (err) { alert(err.message); e.target.disabled = false; e.target.textContent = 'Re-render'; }
  };
  return el;
}

function closeJob() { openJob = null; $('#job-view').classList.add('hidden'); }
$('#jv-close').onclick = closeJob;

function drawCurve(j) {
  const cv = $('#curve'), ctx = cv.getContext('2d');
  cv.width = cv.clientWidth * devicePixelRatio; cv.height = 70 * devicePixelRatio;
  const W = cv.width, H = cv.height, c = j.curve || [], dur = j.video?.duration || 1;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = '#ff2d5533';
  for (const cl of j.clips) ctx.fillRect(cl.start / dur * W, 0, (cl.end - cl.start) / dur * W, H);
  if (!c.length) return;
  ctx.beginPath(); ctx.moveTo(0, H);
  c.forEach((y, i) => ctx.lineTo(i / Math.max(c.length - 1, 1) * W, H - y * (H - 6)));
  ctx.lineTo(W, H); ctx.closePath();
  const g = ctx.createLinearGradient(0, 0, 0, H);
  g.addColorStop(0, '#ffe600'); g.addColorStop(1, '#ff2d5522');
  ctx.fillStyle = g; ctx.fill();
}

init();
