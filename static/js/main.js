const dropZone = document.getElementById('dropZone');
const fileInput = document.getElementById('fileInput');
const pickFileBtn = document.getElementById('pickFile');
const progressBar = document.getElementById('progressBar');
const progressEl = document.getElementById('progress');
const resultsContainer = document.getElementById('resultsContainer');
const historyList = document.getElementById('historyList');
const statsEl = document.getElementById('stats');
const refreshHistoryBtn = document.getElementById('refreshHistory');
// Sleep elements
const sleepStart = document.getElementById('sleepStart');
const sleepEnd = document.getElementById('sleepEnd');
const sleepQuality = document.getElementById('sleepQuality');
const sleepNotes = document.getElementById('sleepNotes');
const sleepSubmit = document.getElementById('sleepSubmit');
const sleepHistory = document.getElementById('sleepHistory');
const sleepStats = document.getElementById('sleepStats');
const sleepSpark = document.getElementById('sleepSpark');
const sleepCoachBtn = document.getElementById('sleepCoachBtn');
const sleepCoach = document.getElementById('sleepCoach');
const sleepChatLog = document.getElementById('sleepChatLog');
const sleepChatInput = document.getElementById('sleepChatInput');
const sleepChatSend = document.getElementById('sleepChatSend');
let sleepChatHistory = [];

function humanDate(iso) {
  const d = new Date(iso);
  return d.toLocaleString();
}

function badgeClass(status) {
  switch ((status || '').toLowerCase()) {
    case 'normal': return 'ok';
    case 'low': return 'warn';
    case 'high': return 'bad';
    default: return '';
  }
}

function renderResults(session) {
  resultsContainer.innerHTML = '';
  const headerStats = `Session #${session.id} • ${humanDate(session.upload_date)} • ${session.file_name || ''}`;
  document.querySelector('#results h2').textContent = `Latest Analysis — ${headerStats}`;
  (session.results || []).forEach(r => {
    const card = document.createElement('div');
    card.className = 'result-card';
    const statusClass = badgeClass(r.status);
    card.innerHTML = `
      <div class="title">${r.test_name}</div>
      <div class="value">${r.value} ${r.unit || ''} <span class="badge ${statusClass}">${r.status}</span></div>
      <div class="range">Range: ${r.reference_range_min ?? ''} – ${r.reference_range_max ?? ''} ${r.unit || ''}</div>
    `;
    card.addEventListener('click', () => showTrend(r.test_name));
    resultsContainer.appendChild(card);
  });
}

async function showTrend(testName) {
  try {
    const res = await fetch(`/trends/${encodeURIComponent(testName)}`);
    if (!res.ok) return;
    const data = await res.json();
    if (!data.points || !data.points.length) {
      alert(`No trend data for ${testName}`);
      return;
    }
    const values = data.points.map(p => p.value);
    const last = values[values.length - 1];
    const first = values[0];
    const diff = (last - first).toFixed(2);
    alert(`${testName} trend: ${values.length} points. Change: ${diff} ${data.unit || ''}`);
  } catch (e) {
    console.error(e);
  }
}

async function loadHistory() {
  try {
    const res = await fetch('/history?limit=10&include_results=true');
    if (!res.ok) return;
    const sessions = await res.json();
    historyList.innerHTML = '';
    sessions.forEach(s => {
      const item = document.createElement('div');
      item.className = 'history-item';
      item.innerHTML = `
        <div class="meta">#${s.id} • ${humanDate(s.upload_date)} • ${s.file_name || ''}</div>
        <div class="pills" id="pills-${s.id}"></div>
      `;
      historyList.appendChild(item);
      const container = document.getElementById(`pills-${s.id}`);
      (s.results || []).slice(0, 6).forEach(r => {
        const pill = document.createElement('span');
        pill.className = 'pill';
        pill.textContent = `${r.test_name}: ${r.value}${r.unit ? ' ' + r.unit : ''}`;
        container.appendChild(pill);
      });
    });
  } catch (e) {
    console.error(e);
  }
}

async function loadStats() {
  try {
    const res = await fetch('/stats');
    if (!res.ok) return;
    const s = await res.json();
    statsEl.textContent = `Sessions: ${s.sessions_count} • Results: ${s.results_count} • Normal: ${s.normal_count} • High: ${s.high_count} • Low: ${s.low_count}`;
  } catch (e) {
    console.error(e);
  }
}

function uploadFile(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    alert('Only PDF files are allowed');
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    alert('File size exceeds 10MB limit');
    return;
  }
  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/analyze');
  const form = new FormData();
  form.append('file', file);
  progressBar.hidden = false;
  progressEl.style.width = '0%';
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable) return;
    const percent = Math.round((e.loaded / e.total) * 100);
    progressEl.style.width = `${percent}%`;
  };
  xhr.onload = () => {
    progressEl.style.width = '100%';
    setTimeout(() => { progressBar.hidden = true; progressEl.style.width = '0%'; }, 400);
    if (xhr.status >= 200 && xhr.status < 300) {
      try {
        const data = JSON.parse(xhr.responseText);
        if (data && data.session) {
          renderResults(data.session);
          loadHistory();
          loadStats();
        }
      } catch (e) { console.error(e); }
    } else {
      alert(`Upload failed: ${xhr.responseText || xhr.status}`);
    }
  };
  xhr.onerror = () => {
    progressBar.hidden = true;
    alert('Network error while uploading');
  };
  xhr.send(form);
}

// Drag and drop handlers
['dragenter', 'dragover'].forEach(evt => {
  dropZone.addEventListener(evt, e => { e.preventDefault(); e.stopPropagation(); dropZone.classList.add('dragover'); });
});
['dragleave', 'drop'].forEach(evt => {
  dropZone.addEventListener(evt, e => { e.preventDefault(); e.stopPropagation(); dropZone.classList.remove('dragover'); });
});
dropZone.addEventListener('drop', e => {
  const file = e.dataTransfer.files && e.dataTransfer.files[0];
  uploadFile(file);
});

pickFileBtn.addEventListener('click', () => fileInput.click());
fileInput.addEventListener('change', (e) => uploadFile(e.target.files[0]));
refreshHistoryBtn.addEventListener('click', () => loadHistory());

// Initial loads
loadStats();
loadHistory();

// ---- Sleep tracking ----

function toUtcISOStringFromLocal(inputValue) {
  // input type=datetime-local => 'YYYY-MM-DDTHH:mm' (interpreted in local time)
  // Date(...).toISOString() already converts that local time to UTC.
  if (!inputValue) return null;
  return new Date(inputValue).toISOString();
}

function durationMinutesLocal(startLocalStr, endLocalStr) {
  // Compute diff in minutes using local times; if end <= start, assume next day.
  if (!startLocalStr || !endLocalStr) return null;
  const s = new Date(startLocalStr);
  let e = new Date(endLocalStr);
  if (e <= s) e = new Date(e.getTime() + 24 * 60 * 60 * 1000);
  return Math.round((e - s) / 60000);
}

function minsToHHMM(mins) {
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return `${h.toString().padStart(2, '0')}:${m.toString().padStart(2, '0')}`;
}

function roundToNearestFive(mins) {
  return Math.round(mins / 5) * 5;
}

async function sleepCreate() {
  const startIso = toUtcISOStringFromLocal(sleepStart.value);
  const endIso = toUtcISOStringFromLocal(sleepEnd.value);
  const quality = sleepQuality.value ? Number(sleepQuality.value) : undefined;
  const notes = sleepNotes.value || undefined;
  const tzOffset = -new Date().getTimezoneOffset(); // minutes east of UTC
  if (!startIso || !endIso) {
    alert('Please select bedtime and wake time');
    return;
  }
  // Client-side preview validation to reduce confusion
  const minsLocal = durationMinutesLocal(sleepStart.value, sleepEnd.value);
  if (minsLocal != null && minsLocal > 16 * 60) {
    const h = Math.floor(minsLocal / 60);
    const m = minsLocal % 60;
    if (!confirm(`That looks like ${h}h ${m}m (>16h). Did you mean AM/PM differently?\nContinue anyway?`)) {
      return;
    }
  }
  const body = { start_time: startIso, end_time: endIso, tz_offset_minutes: tzOffset };
  if (quality) body.quality = quality;
  if (notes) body.notes = notes;
  try {
    const res = await fetch('/api/sleep', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const data = await res.json();
    if (!res.ok) {
      alert(data?.detail || 'Failed to create sleep entry');
      return;
    }
    await sleepLoadHistory();
    await sleepLoadStats();
    sleepNotes.value = '';
  } catch (e) {
    console.error(e);
  }
}

async function sleepLoadHistory() {
  try {
    // last 14 days by default
    const res = await fetch('/api/sleep');
    if (!res.ok) return;
    const items = await res.json();
    sleepHistory.innerHTML = '';
    // Sparkline values (minutes)
    const values = [];
    items.slice(0, 14).reverse().forEach(s => values.push(s.duration_minutes));
    drawSparkline(values);
    items.slice(0, 14).forEach(s => {
      const div = document.createElement('div');
      div.className = 'sleep-item';
      const localStart = new Date(s.start_time);
      const localEnd = new Date(s.end_time);
      const rounded = roundToNearestFive(s.duration_minutes);
      div.innerHTML = `
        <div>${localStart.toLocaleDateString()} — ${minsToHHMM(rounded)}</div>
        <div class="meta">Q: ${s.quality || '-'} ${s.notes ? ' • ' + s.notes : ''}</div>
      `;
      sleepHistory.appendChild(div);
    });
  } catch (e) { console.error(e); }
}

async function sleepLoadStats() {
  try {
    const res = await fetch('/api/sleep/stats?days=30');
    if (!res.ok) return;
    const s = await res.json();
    const avg = minsToHHMM(Math.round(s.avg_duration_minutes));
    const med = minsToHHMM(Math.round(s.median_duration_minutes));
    sleepStats.textContent = `Avg: ${avg} • Median: ${med} • Nights: ${s.nights} • Streak: ${s.streak_current} (best ${s.streak_best})`;
  } catch (e) { console.error(e); }
}

function drawSparkline(values) {
  if (!sleepSpark) return;
  const ctx = sleepSpark.getContext('2d');
  const w = sleepSpark.width;
  const h = sleepSpark.height;
  ctx.clearRect(0, 0, w, h);
  if (!values || !values.length) return;
  const max = Math.max(...values, 60); // at least 1h scale
  const min = 0;
  const pad = 4;
  const step = (w - pad * 2) / (values.length - 1 || 1);
  ctx.strokeStyle = '#dc2626';
  ctx.lineWidth = 2;
  ctx.beginPath();
  values.forEach((v, i) => {
    const x = pad + i * step;
    const y = h - pad - ((v - min) / (max - min)) * (h - pad * 2);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

sleepSubmit?.addEventListener('click', sleepCreate);
sleepCoachBtn?.addEventListener('click', async () => {
  try {
    sleepCoach.textContent = 'Thinking...';
    const res = await fetch('/api/sleep/coach?days=14');
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || 'Failed');
    sleepCoach.textContent = data.note || '';
  } catch (e) {
    sleepCoach.textContent = 'Could not generate a note right now.';
  }
});
sleepLoadHistory();
sleepLoadStats();

function renderChat() {
  sleepChatLog.innerHTML = '';
  sleepChatHistory.forEach(m => {
    const div = document.createElement('div');
    div.className = `bubble ${m.role}`;
    div.textContent = m.content;
    if (m.provider) {
      const chip = document.createElement('span');
      chip.className = 'chip';
      chip.textContent = ` via ${m.provider}`;
      div.appendChild(chip);
    }
    sleepChatLog.appendChild(div);
  });
  sleepChatLog.scrollTop = sleepChatLog.scrollHeight;
}

async function sendChat() {
  const msg = (sleepChatInput.value || '').trim();
  if (!msg) return;
  sleepChatInput.value = '';
  sleepChatHistory.push({ role: 'user', content: msg });
  renderChat();
  try {
    const res = await fetch('/api/sleep/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: msg, days: 14, history: sleepChatHistory.filter(m => m.role !== 'system') })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || 'Chat failed');
    const reply = data.reply || '';
    const provider = data.provider || '';
    sleepChatHistory.push({ role: 'assistant', content: reply, provider });
    renderChat();
  } catch (e) {
    sleepChatHistory.push({ role: 'assistant', content: 'Sorry, I could not reply just now.' });
    renderChat();
  }
}

sleepChatSend?.addEventListener('click', sendChat);
sleepChatInput?.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    sendChat();
  }
});
