#!/usr/bin/env node
const http = require('http');
const fs = require('fs');

const PORT = 8081;
const LOG_FILE = '/home/admin01/kanasta-email-ai/email_ai.log';
const PENDING_FILE = '/home/admin01/kanasta-email-ai/pending_feedback.json';
const OLLAMA_URL = 'http://localhost:11434/api/chat';

function parseLog() {
  let raw = '';
  try { raw = fs.readFileSync(LOG_FILE, 'utf8'); } catch { return { runs: [], summary: {} }; }

  const lines = raw.split('\n');
  const runs = [];
  let current = null;

  for (const line of lines) {
    const runMatch = line.match(/^--- RUN (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ---/);
    if (runMatch) {
      if (current) runs.push(current);
      current = { timestamp: runMatch[1], lines: [], emails: [], drafts: 0, skipped: 0, errors: 0, noEmail: false };
      continue;
    }
    if (!current) continue;
    current.lines.push(line);

    if (line.includes('No unread emails found')) current.noEmail = true;
    if (line.match(/^\[(\d+)\/(\d+)\] From:/)) {
      const m = line.match(/From: (.+)/);
      current.emails.push({ from: m ? m[1].trim() : '?', subject: '', status: 'processing', availability: false });
    }
    if (line.includes('  Subject:') && current.emails.length) {
      current.emails[current.emails.length - 1].subject = line.replace(/\s*Subject:\s*/, '').trim();
    }
    if (line.includes('Draft saved')) {
      current.drafts++;
      if (current.emails.length) current.emails[current.emails.length - 1].status = 'draft';
    }
    if (line.includes('Skipped —')) {
      current.skipped++;
      const reason = line.replace(/.*Skipped —\s*/, '').trim();
      if (current.emails.length) { current.emails[current.emails.length - 1].status = 'skipped'; current.emails[current.emails.length - 1].skipReason = reason; }
    }
    if (line.includes('Checking availability:')) {
      if (current.emails.length) current.emails[current.emails.length - 1].availability = true;
    }
    if (line.includes('Found') && line.includes('available room')) {
      const m = line.match(/Found (\d+)/);
      if (m && current.emails.length) current.emails[current.emails.length - 1].rooms = parseInt(m[1]);
    }
    if (line.includes('socket.timeout') || (line.includes('Error:') && !line.includes('Availability'))) {
      current.errors++;
      if (current.emails.length) current.emails[current.emails.length - 1].status = 'error';
    }
  }
  if (current) runs.push(current);

  const today = new Date().toISOString().split('T')[0];
  const todayRuns = runs.filter(r => r.timestamp && r.timestamp.startsWith(today));
  const allRuns = runs.filter(r => r.timestamp);
  const last = allRuns.length ? allRuns[allRuns.length - 1] : null;

  let pendingFeedback = 0;
  try { pendingFeedback = JSON.parse(fs.readFileSync(PENDING_FILE, 'utf8')).length; } catch {}

  return {
    runs: allRuns.reverse(),
    rawLog: raw.split('\n').slice(-200).join('\n'),
    summary: {
      todayRuns: todayRuns.length,
      todayDrafts: todayRuns.reduce((s, r) => s + r.drafts, 0),
      todaySkipped: todayRuns.reduce((s, r) => s + r.skipped, 0),
      todayErrors: todayRuns.reduce((s, r) => s + r.errors, 0),
      lastRun: last ? last.timestamp : null,
      lastStatus: last ? (last.errors > 0 ? 'error' : last.noEmail && !last.emails.length ? 'idle' : 'ok') : 'unknown',
      pendingFeedback,
    }
  };
}

const HTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI Email — Kanasta</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f0f4f8;color:#2d3748;display:flex;flex-direction:column;height:100vh;overflow:hidden}
header{background:#1a365d;color:white;padding:.8rem 1.2rem;display:flex;align-items:center;justify-content:space-between;flex-shrink:0}
header h1{font-size:1rem;font-weight:600}
header small{font-size:.7rem;opacity:.65}
.tabs{display:flex;background:#2d4a7a;flex-shrink:0}
.tab{padding:.6rem 1.2rem;font-size:.82rem;color:rgba(255,255,255,.6);cursor:pointer;border-bottom:2px solid transparent;font-weight:500}
.tab.active{color:white;border-bottom-color:#63b3ed}
.tab-content{display:none;flex:1;overflow:hidden}
.tab-content.active{display:flex;flex-direction:column}
/* Overview tab */
.overview{display:flex;flex-direction:column;overflow-y:auto;padding:1rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:.75rem;margin-bottom:1rem}
.card{background:white;border-radius:8px;padding:.9rem .9rem .75rem;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.card .lbl{font-size:.65rem;text-transform:uppercase;letter-spacing:.05em;color:#718096;margin-bottom:.25rem}
.card .val{font-size:1.6rem;font-weight:700}
.val.ok{color:#38a169}.val.err{color:#e53e3e}.val.warn{color:#d69e2e}
.pill{display:inline-block;padding:.15rem .6rem;border-radius:999px;font-size:.72rem;font-weight:600}
.pill.ok{background:#c6f6d5;color:#276749}.pill.err{background:#fed7d7;color:#9b2c2c}.pill.idle{background:#e2e8f0;color:#4a5568}
.sec-title{font-size:.75rem;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:#718096;margin-bottom:.5rem}
/* Run list */
.run-list{display:flex;flex-direction:column;gap:.4rem;margin-bottom:1rem}
.run{background:white;border-radius:7px;box-shadow:0 1px 3px rgba(0,0,0,.07);overflow:hidden}
.run-hdr{display:flex;align-items:center;gap:.6rem;padding:.6rem .9rem;cursor:pointer}
.run-hdr:hover{background:#f7fafc}
.run-time{font-size:.75rem;color:#718096;min-width:125px;flex-shrink:0}
.run-info{flex:1;font-size:.8rem;color:#4a5568}
.badges{display:flex;gap:.3rem;flex-wrap:wrap}
.b{font-size:.65rem;padding:.1rem .45rem;border-radius:999px;font-weight:600}
.b.draft{background:#bee3f8;color:#2b6cb0}
.b.skip{background:#e2e8f0;color:#718096}
.b.err{background:#fed7d7;color:#9b2c2c}
.b.avail{background:#c6f6d5;color:#276749}
.chev{font-size:.65rem;color:#a0aec0;transition:transform .15s;flex-shrink:0}
.chev.open{transform:rotate(90deg)}
.run-emails{display:none;border-top:1px solid #f0f4f8}
.run-emails.open{display:block}
.erow{display:flex;align-items:center;gap:.6rem;padding:.45rem .9rem;border-bottom:1px solid #f7fafc;font-size:.78rem}
.erow:last-child{border:none}
.eicon{width:14px;text-align:center;flex-shrink:0}
.efrom{color:#718096;width:180px;flex-shrink:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.esubj{color:#2d3748;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.etag{font-size:.62rem;padding:.1rem .35rem;border-radius:3px;flex-shrink:0}
.etag.avail{background:#c6f6d5;color:#276749}
/* Log tab */
.log-wrap{flex:1;overflow-y:auto;padding:1rem}
.rawlog{background:#1a202c;color:#a0aec0;font-family:monospace;font-size:.72rem;padding:.75rem;border-radius:7px;white-space:pre-wrap;word-break:break-all;line-height:1.5}
.rawlog .lerr{color:#fc8181}.rawlog .lok{color:#68d391}.rawlog .lskip{color:#f6e05e}.rawlog .lrun{color:#76e4f7;font-weight:bold}
/* Chat tab */
.chat-wrap{display:flex;flex-direction:column;flex:1;overflow:hidden;padding:1rem;gap:.75rem}
.chat-context{background:#ebf8ff;border:1px solid #bee3f8;border-radius:7px;padding:.6rem .9rem;font-size:.75rem;color:#2c5282}
.messages{flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:.6rem;padding-right:.25rem}
.msg{max-width:80%;padding:.6rem .85rem;border-radius:10px;font-size:.82rem;line-height:1.5}
.msg.user{background:#3182ce;color:white;align-self:flex-end;border-radius:10px 10px 2px 10px}
.msg.assistant{background:white;color:#2d3748;align-self:flex-start;border-radius:10px 10px 10px 2px;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.msg.thinking{background:#e2e8f0;color:#718096;align-self:flex-start;font-style:italic;font-size:.75rem}
.chat-input-row{display:flex;gap:.5rem;flex-shrink:0}
.chat-input-row input{flex:1;padding:.6rem .9rem;border:1px solid #e2e8f0;border-radius:7px;font-size:.85rem;outline:none}
.chat-input-row input:focus{border-color:#63b3ed}
.chat-input-row button{padding:.6rem 1.1rem;background:#3182ce;color:white;border:none;border-radius:7px;cursor:pointer;font-size:.85rem;font-weight:500}
.chat-input-row button:hover{background:#2b6cb0}
.chat-input-row button:disabled{background:#a0aec0;cursor:not-allowed}
.refresh-note{text-align:center;font-size:.68rem;color:#a0aec0;padding:.5rem;flex-shrink:0}
</style>
</head>
<body>
<header>
  <div><h1>📧 AI Email Dashboard</h1><small>Kanasta Caravan Park — llama3.1:8b · all local</small></div>
  <span id="updated" style="font-size:.7rem;opacity:.65"></span>
</header>
<div class="tabs">
  <div class="tab active" onclick="showTab('overview',this)">Overview</div>
  <div class="tab" onclick="showTab('log',this)">Full Log</div>
  <div class="tab" onclick="showTab('chat',this)">💬 Chat with AI</div>
</div>

<!-- OVERVIEW TAB -->
<div class="tab-content active" id="tab-overview">
  <div class="overview">
    <div class="cards" id="cards">Loading…</div>
    <div class="sec-title">Run History</div>
    <div class="run-list" id="runs">Loading…</div>
    <div class="refresh-note">Auto-refreshes every 30 s</div>
  </div>
</div>

<!-- LOG TAB -->
<div class="tab-content" id="tab-log">
  <div class="log-wrap">
    <div class="sec-title" style="margin-bottom:.75rem">Last 200 log lines</div>
    <div class="rawlog" id="rawlog">Loading…</div>
  </div>
</div>

<!-- CHAT TAB -->
<div class="tab-content" id="tab-chat">
  <div class="chat-wrap">
    <div class="chat-context">
      💡 Chat with <strong>llama3.1:8b</strong> — fully local, no cloud. Today's email activity is always included as context. Ask <em>"What emails came in today?"</em>, <em>"Draft a reply to…"</em>, or anything about Kanasta.
    </div>
    <div class="messages" id="messages">
      <div class="msg assistant">Hi! I'm the Kanasta AI assistant. Ask me anything about the park, guests, or today's emails.</div>
    </div>
    <div class="chat-input-row">
      <input type="text" id="chatInput" placeholder="Ask something…" onkeydown="if(event.key==='Enter')sendChat()">
      <button id="sendBtn" onclick="sendChat()">Send</button>
    </div>
  </div>
</div>

<script>
let statsCache = null;

function showTab(name, el) {
  document.querySelectorAll('.tab-content').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  el.classList.add('active');
}

function esc(s) { return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

async function load() {
  const res = await fetch('/api/stats');
  const data = await res.json();
  statsCache = data;
  const { summary: s, runs, rawLog } = data;
  document.getElementById('updated').textContent = 'Updated ' + new Date().toLocaleTimeString('en-AU');

  const sc = s.lastStatus === 'ok' ? 'ok' : s.lastStatus === 'error' ? 'err' : 'idle';
  const sl = s.lastStatus === 'ok' ? 'OK' : s.lastStatus === 'error' ? 'Error' : 'Idle';
  document.getElementById('cards').innerHTML = \`
    <div class="card"><div class="lbl">Status</div><div class="val"><span class="pill \${sc}">\${sl}</span></div></div>
    <div class="card"><div class="lbl">Last Run</div><div class="val" style="font-size:.85rem;padding-top:.25rem">\${s.lastRun ? s.lastRun.split(' ')[1] : '—'}</div></div>
    <div class="card"><div class="lbl">Runs Today</div><div class="val">\${s.todayRuns}</div></div>
    <div class="card"><div class="lbl">Drafts Today</div><div class="val \${s.todayDrafts>0?'ok':''}">\${s.todayDrafts}</div></div>
    <div class="card"><div class="lbl">Skipped</div><div class="val">\${s.todaySkipped}</div></div>
    <div class="card"><div class="lbl">Errors</div><div class="val \${s.todayErrors>0?'err':''}">\${s.todayErrors}</div></div>
    <div class="card"><div class="lbl">Pending Learn</div><div class="val \${s.pendingFeedback>0?'warn':''}">\${s.pendingFeedback}</div></div>
  \`;

  if (!runs.length) {
    document.getElementById('runs').innerHTML = '<div style="background:white;border-radius:7px;padding:1.5rem;text-align:center;color:#a0aec0;font-size:.85rem">No timestamped runs yet — next 5-min cron will appear here.</div>';
  } else {
    document.getElementById('runs').innerHTML = runs.slice(0,60).map((run,i) => {
      const hasEmails = run.emails.length > 0;
      const info = !hasEmails ? '<span style="color:#a0aec0">No new emails</span>' :
        run.emails.filter(e=>e.status!=='skipped').map(e=>\`<span style="color:\${e.status==='draft'?'#2b6cb0':e.status==='error'?'#e53e3e':'#718096'}">\${esc(e.from.split('<')[0].trim().substring(0,22))}</span>\`).join(', ');
      const badges = [
        run.drafts ? \`<span class="b draft">✓ \${run.drafts} draft\${run.drafts>1?'s':''}</span>\` : '',
        run.skipped ? \`<span class="b skip">⊘ \${run.skipped} skipped</span>\` : '',
        run.emails.some(e=>e.availability) ? '<span class="b avail">📅 avail</span>' : '',
        run.errors ? \`<span class="b err">✗ \${run.errors} err</span>\` : '',
      ].filter(Boolean).join('');
      const emailRows = run.emails.map(e => {
        const icon = e.status==='draft'?'<span style="color:#38a169">✓</span>':e.status==='skipped'?'<span style="color:#a0aec0">⊘</span>':e.status==='error'?'<span style="color:#e53e3e">✗</span>':'<span style="color:#a0aec0">·</span>';
        const tag = e.availability ? \`<span class="etag avail">📅 \${e.rooms||'?'} rooms</span>\` : '';
        const tip = e.skipReason ? \` title="\${esc(e.skipReason)}"\` : '';
        return \`<div class="erow"\${tip}><span class="eicon">\${icon}</span><span class="efrom">\${esc(e.from.replace(/<.*>/,'').trim().substring(0,28))}</span><span class="esubj">\${esc(e.subject||'(no subject)')}</span>\${tag}</div>\`;
      }).join('');
      return \`<div class="run">
        <div class="run-hdr" onclick="toggleRun(\${i})">
          <span class="chev" id="ch\${i}">▶</span>
          <span class="run-time">\${run.timestamp}</span>
          <span class="run-info">\${info}</span>
          <div class="badges">\${badges}</div>
        </div>
        <div class="run-emails" id="re\${i}">\${emailRows||'<div style="padding:.6rem .9rem;font-size:.78rem;color:#a0aec0">No emails this run</div>'}</div>
      </div>\`;
    }).join('');
  }

  // Log tab
  const logLines = (rawLog||'').split('\\n').map(l => {
    const cls = l.startsWith('--- RUN') ? 'lrun' : l.includes('socket.timeout')||l.includes('Traceback')||(l.includes('Error:')&&!l.startsWith(' ')) ? 'lerr' : l.includes('Draft saved') ? 'lok' : l.includes('Skipped') ? 'lskip' : '';
    return cls ? \`<span class="\${cls}">\${esc(l)}</span>\` : esc(l);
  }).join('\\n');
  document.getElementById('rawlog').innerHTML = logLines;
  const lw = document.getElementById('rawlog');
  lw.scrollTop = lw.scrollHeight;
}

function toggleRun(i) {
  const el = document.getElementById('re'+i);
  const ch = document.getElementById('ch'+i);
  const open = el.classList.toggle('open');
  ch.classList.toggle('open', open);
}

// Chat
let chatHistory = [];

async function sendChat() {
  const input = document.getElementById('chatInput');
  const btn = document.getElementById('sendBtn');
  const text = input.value.trim();
  if (!text) return;

  input.value = '';
  btn.disabled = true;

  chatHistory.push({ role: 'user', content: text });
  appendMsg('user', text);
  const thinkEl = appendMsg('thinking', 'Thinking…');

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ messages: chatHistory })
    });
    const data = await res.json();
    thinkEl.remove();
    const reply = data.message?.content || data.error || 'No response';
    chatHistory.push({ role: 'assistant', content: reply });
    appendMsg('assistant', reply);
  } catch(e) {
    thinkEl.remove();
    appendMsg('assistant', 'Error: ' + e.message);
  }
  btn.disabled = false;
  input.focus();
}

function appendMsg(role, text) {
  const el = document.createElement('div');
  el.className = 'msg ' + role;
  el.textContent = text;
  const box = document.getElementById('messages');
  box.appendChild(el);
  box.scrollTop = box.scrollHeight;
  return el;
}

load();
setInterval(load, 30000);
</script>
</body>
</html>`;

function buildSystemPrompt() {
  const today = new Date().toISOString().split('T')[0];
  const now = new Date().toLocaleString('en-AU', { timeZone: 'Australia/Melbourne' });
  const { runs, summary: s } = parseLog();

  const todayRuns = runs.filter(r => r.timestamp && r.timestamp.startsWith(today));
  const allEmails = todayRuns.flatMap(r => r.emails);
  const drafts = allEmails.filter(e => e.status === 'draft');
  const errors = allEmails.filter(e => e.status === 'error');
  const skipped = allEmails.filter(e => e.status === 'skipped');

  let emailSection = 'No emails have been processed today yet.';
  if (allEmails.length) {
    const lines = [];
    if (drafts.length) {
      lines.push(`DRAFTS SAVED (${drafts.length}):`);
      drafts.forEach(e => {
        const avail = e.availability ? ` [availability checked — ${e.rooms||'?'} rooms found]` : '';
        lines.push(`  - From: ${e.from}`);
        lines.push(`    Subject: ${e.subject}${avail}`);
      });
    }
    if (errors.length) {
      lines.push(`FAILED — NEEDS ATTENTION (${errors.length}):`);
      errors.forEach(e => lines.push(`  - From: ${e.from} | Subject: ${e.subject}`));
    }
    if (skipped.length) {
      lines.push(`SKIPPED AS SPAM/NEWSLETTER (${skipped.length}):`);
      skipped.forEach(e => lines.push(`  - From: ${e.from}`));
    }
    emailSection = lines.join('\n');
  }

  return `You are the AI assistant for Kanasta Caravan Park (Rye, VIC). Today is ${now}. Help staff with emails, guest replies, and park policies. Be concise.

TODAY'S EMAIL AI ACTIVITY:
- Runs: ${s.todayRuns} | Drafts saved: ${s.todayDrafts} | Skipped spam: ${s.todaySkipped} | Errors: ${s.todayErrors} | Pending learn: ${s.pendingFeedback}

${emailSection}

Use the data above when asked about today's emails. Do not say you lack access to email data.`;
}

async function handleChat(req, res) {
  let body = '';
  req.on('data', d => body += d);
  req.on('end', async () => {
    try {
      const { messages } = JSON.parse(body);
      const systemMsg = { role: 'system', content: buildSystemPrompt() };
      const payload = JSON.stringify({
        model: 'llama3.1:8b',
        messages: [systemMsg, ...messages],
        stream: false,
        keep_alive: 3600,
      });
      const ollamaReq = require('http').request({
        hostname: 'localhost', port: 11434, path: '/api/chat', method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(payload) }
      }, ollamaRes => {
        let data = '';
        ollamaRes.on('data', d => data += d);
        ollamaRes.on('end', () => {
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(data);
        });
      });
      ollamaReq.on('error', e => {
        if (!res.headersSent) {
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ message: { role: 'assistant', content: 'The AI is currently busy processing emails. Please try again in a moment.' } }));
        }
      });
      ollamaReq.setTimeout(240000, () => {
        ollamaReq.destroy();
        if (!res.headersSent) {
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ message: { role: 'assistant', content: 'The AI is still busy — it\'s likely processing an email batch. Try again in 30 seconds.' } }));
        }
      });
      ollamaReq.write(payload);
      ollamaReq.end();
    } catch(e) {
      res.writeHead(400, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: e.message }));
    }
  });
}

const server = http.createServer((req, res) => {
  if (req.method === 'POST' && req.url === '/api/chat') return handleChat(req, res);
  if (req.url === '/api/stats') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    return res.end(JSON.stringify(parseLog()));
  }
  res.writeHead(200, { 'Content-Type': 'text/html' });
  res.end(HTML);
});

server.listen(PORT, () => console.log(`Email dashboard: http://localhost:${PORT}`));
