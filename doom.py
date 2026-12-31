# DELIBERATELY VULNERABLE. For local security practice only. Do not expose beyond localhost.
# The command, SSRF and upload missions are simulations: nothing is executed, fetched or saved.
import ipaddress
import re
import secrets
import socket
import time
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, make_response, redirect, render_template, request, session
from jinja2 import DictLoader
from pymongo import MongoClient

app = Flask(__name__)
app.secret_key = "sunshine"  # intentionally weak & guessable — that's The Vault
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
db = MongoClient("mongodb://127.0.0.1:27017").doom_ctf

POINTS = {"Easy": 100, "Medium": 200, "Hard": 300}
HINT_COST = 50

# key: (title, category, difficulty, hint, flag, where to start, paid hint)
C = {
 "login":  ("Gatecrasher", "Auth", "Easy", "Become admin without the password. One query operator slips past the filter.", "FLAG{operators_open_doors}", "/logout",
            "The form parser turns field[op]=value into a query operator. $ne is blocked, but it isn't the only one."),
 "search": ("Mirror Mirror", "XSS", "Easy", "Make the search box run an event handler of your choosing.", "FLAG{reflected_in_neon}", "/shop",
            "Your search text is printed back unescaped. Script tags are stripped, event attributes aren't."),
 "review": ("Graffiti Wall", "XSS", "Medium", "Leave a review that executes. The word 'script' is banned — find another tag.", "FLAG{ink_that_executes}", "/shop",
            "Try an event-handler attribute on a tag other than <script>, like <details ontoggle=...>."),
 "price":  ("Bargain Hunter", "Business logic", "Easy", "Convince the server to charge you less than sticker price.", "FLAG{never_trust_the_client}", "/shop",
            "Look at the hidden fields in the add-to-cart form."),
 "qty":    ("Anti-Matter", "Business logic", "Medium", "Order a negative quantity and still check out.", "FLAG{less_than_nothing}", "/shop",
            "The server trusts the quantity. Keep the cart total above zero."),
 "idor":   ("Peeping Tom", "Access control", "Easy", "Someone else's parcel has a lower order number than yours.", "FLAG{not_your_parcel}", "/order/mine",
            "Change the number in the order page's address."),
 "staff":  ("Backstage Pass", "Access control", "Medium", "A well-known file lists a path the front door doesn't. A cookie guards it.", "FLAG{crumbs_of_power}", None,
            "Read /robots.txt, then look at the cookie that page gives you."),
 "redir":  ("Wrong Turn", "Open redirect", "Medium", "Make a trusted login link send someone to a site we don't own.", "FLAG{two_slashes_astray}", "/logout",
            "A URL can leave the site without starting with http. Check the ?next= parameter."),
 "vault":  ("The Vault", "Session forgery", "Hard", "The session cookie is just signed data. Who picked the signature?", "FLAG{signed_sealed_forged}", "/vault",
            "flask-unsign can guess a weak secret and sign a new session. Keep your own username in it."),
 "priv":   ("Self Promotion", "Mass assignment", "Hard", "Sign-up accepts more fields than the form shows.", "FLAG{assign_yourself_admin}", "/logout",
            "Add a field the HTML form never sends, like role=admin, with a proxy or curl."),
 "spoof":  ("Trusted Origin", "Header spoofing", "Medium", "An internal page trusts a header that any client can set.", "FLAG{x_forwarded_for_lies}", "/internal/metrics",
            "Call the page with an X-Forwarded-For header."),
 "upload": ("Trojan Horse", "File upload", "Medium", "The avatar uploader only wants pictures. Sneak in something that isn't.", "FLAG{double_extension_trouble}", "/avatar",
            "The filter looks for .png/.jpg/.gif anywhere in the name. The server cares about the last extension."),
 "cmd":    ("Echo Chamber", "Command injection", "Hard", "A network tool hands your input to a shell. Read flag.txt.", "FLAG{pipes_carry_secrets}", "/ping",
            "; and & are blocked. A shell has other ways to chain commands."),
 "ssrf":   ("Fetch Me Local", "SSRF", "Medium", "A preview feature fetches any URL you hand it. Reach its own /admin page.", "FLAG{server_fetches_anywhere}", "/preview",
            "'localhost' and '127.0.0.1' are blocked, but the loopback address can be written other ways."),
 "brute":  ("Combination Lock", "Rate limiting", "Medium", "A three-digit PIN, and nobody is counting your attempts.", "FLAG{no_limit_no_lock}", "/lock",
            "Script it: POST pin=000 to 999 to /lock with your session cookie."),
}
XSS = re.compile(r"<[^>]*[\s/]on\w+\s*=", re.I)
NAME = re.compile(r"[A-Za-z0-9_]{2,20}")

if not db.products.count_documents({}):
    db.users.insert_many([{"name": "admin", "password": "Tr0ub4dor-9x!", "role": "admin"},
                          {"name": "alice", "password": "alice123", "role": "user"}])
    db.products.insert_many([{"name": "Quantum Laptop", "price": 55000},
                             {"name": "Nebula Headphones", "price": 2500},
                             {"name": "Plasma Bottle", "price": 400}])
    db.orders.insert_one({"_id": 1337, "user": "admin", "note": "Classified shipment"})

# ---------- templates ----------
CSS = r"""
@font-face{font-family:'JetBrains Mono';font-weight:400 700;font-display:swap;src:url(/static/jetbrains-mono.woff2) format('woff2')}
*{box-sizing:border-box}
html{color-scheme:dark}
body{margin:0;min-height:100vh;background:#030605;color:#cdeede;font:14px/1.6 'JetBrains Mono',monospace}
a{color:#30ffa0}a:hover{color:#e8fff2}
[hidden]{display:none !important}
h1{margin:0 0 14px;font-size:24px;color:#4dffb0}
pre{margin:0;font:inherit;white-space:pre-wrap;word-break:break-word}
#rain{position:fixed;inset:0;width:100%;height:100%;opacity:.45;pointer-events:none}
.scan{position:fixed;inset:0;z-index:9;pointer-events:none;background:repeating-linear-gradient(transparent 0 3px,rgba(0,0,0,.2) 3px 4px)}
#motion{position:fixed;left:8px;bottom:8px;z-index:10;background:#08110c;font-size:11px;font-weight:400;padding:3px 8px;opacity:.7}
#motion:hover,#motion:focus-visible{opacity:1}
.page{position:relative;z-index:1}
button,.btn{font:700 13px 'JetBrains Mono',monospace;background:#30ffa0;color:#04140c;border:1px solid #30ffa0;border-radius:3px;padding:9px 16px;cursor:pointer;text-decoration:none;display:inline-block;transition:transform .12s,box-shadow .12s}
button:hover,.btn:hover{color:#04140c;transform:translateY(-1px);box-shadow:0 0 14px rgba(48,255,160,.55)}
button.ghost,.btn.ghost{background:transparent;color:#30ffa0;border-color:#1d6e46}
button.ghost:hover,.btn.ghost:hover{background:#0f3122;color:#e8fff2}
input,textarea{flex:1;min-width:0;background:#020403;border:1px solid #1d6e46;border-radius:3px;color:#e8fff2;font:inherit;padding:8px 10px}
input:focus-visible,textarea:focus-visible,button:focus-visible,a:focus-visible{outline:2px solid #e8fff2;outline-offset:2px}
.term{border:1px solid #1d6e46;border-radius:6px;background:rgba(3,11,7,.94);box-shadow:0 0 22px rgba(48,255,160,.07);overflow:hidden}
.bar{display:flex;justify-content:space-between;gap:10px;padding:5px 14px;background:#0b2016;border-bottom:1px solid #1d6e46;font-size:12px;color:#8fd9b5}
.body{padding:16px}
pre[data-stream]{height:170px;overflow:hidden;display:flex;flex-direction:column;justify-content:flex-end;padding:8px 14px;font-size:12px;color:#39c98a}
.dot{display:inline-block;width:8px;height:8px;margin-right:6px;border-radius:50%;background:#30ffa0;box-shadow:0 0 8px #30ffa0;animation:blink 1.4s infinite}
@keyframes blink{50%{opacity:.2}}
.glitch{animation:glitch 2.4s infinite}
@keyframes glitch{0%,90%,100%{text-shadow:none;transform:none}92%{text-shadow:-3px 0 #ff3b6b,3px 0 #38f6ff;transform:translateX(3px)}96%{text-shadow:3px 0 #ff3b6b,-3px 0 #38f6ff;transform:translateX(-3px)}}
.bad{color:#ff7b7b}.dim{color:#7ca390}.deep{color:#8dffcb}

header{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;padding:12px 32px;border-bottom:1px solid #1d6e46;background:rgba(3,11,7,.94)}
.logo{font-size:19px;font-weight:700;color:#4dffb0;text-decoration:none}.logo small{margin-left:8px;font-size:11px;color:#5e9c7f}
nav{display:flex;gap:8px;flex-wrap:wrap}nav a{padding:3px 12px;border:1px solid #184d36;border-radius:3px;text-decoration:none}
nav a:hover{background:#30ffa0;color:#04140c}
.status{display:flex;gap:16px;align-items:center;flex-wrap:wrap;font-size:12px;color:#7ca390}

.gate{min-height:100vh;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,430px) minmax(0,1fr);gap:28px;align-items:center;max-width:1400px;margin:auto;padding:28px}
.gate .side pre{height:430px}
.boot{min-height:4.8em;margin:0 0 16px;white-space:pre-line;color:#4dffb0}
.tabs{display:flex;gap:8px;margin-bottom:16px}.tabs button{flex:1}
.gate form{display:flex;flex-direction:column;gap:12px}
@media(max-width:1000px){.gate{grid-template-columns:minmax(0,430px);justify-content:center;padding:18px}.gate .side{display:none}}

.hud{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;max-width:1500px;margin:auto;padding:22px 32px 0}
.stat{padding:10px 16px;font-size:12px;color:#5e9c7f}.stat b{display:block;font-size:26px;color:#4dffb0}
.meter{height:6px;border-radius:3px;background:#0b2016;overflow:hidden}.meter i{display:block;height:100%;width:0;background:#30ffa0;box-shadow:0 0 10px #30ffa0;transition:width .3s}
.deck{display:grid;grid-template-columns:minmax(0,1fr) 390px;gap:22px;align-items:start;max-width:1500px;margin:auto;padding:20px 32px 64px}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}
.chips button{font-weight:400;padding:4px 12px}.chips button[aria-pressed=true]{background:#30ffa0;color:#04140c}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:16px}
.mission{display:flex;flex-direction:column;transition:transform .18s,border-color .18s,box-shadow .18s}
.mission:hover,.mission:focus-within{transform:translateY(-4px);border-color:#30ffa0;box-shadow:0 0 26px rgba(48,255,160,.28)}
.mission .body{flex:1;display:flex;flex-direction:column;gap:9px}
.mission h2{margin:0;font-size:17px;color:#e8fff2;word-break:break-all}
.mission p{margin:0;color:#8fb3a1}.mission p.deep{color:#8dffcb}
.meta{font-size:11px;color:#5e9c7f;text-transform:uppercase}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:auto}.actions .btn,.actions button{font-size:12px;padding:4px 10px}
.flagform{display:flex;gap:8px}
.msg:empty{display:none}
.mission.solved{border-color:#30ffa0}.mission.solved .bar{background:#14503a;color:#fff}.mission.solved h2{color:#4dffb0}
aside{display:flex;flex-direction:column;gap:16px;position:sticky;top:12px;max-height:calc(100vh - 24px);overflow-y:auto}
aside>.term{flex-shrink:0}
#log{height:220px;overflow:auto;padding:8px 14px;font-size:12px;color:#8dffcb;white-space:pre-wrap}
#console-form{display:flex;align-items:center;gap:8px;padding:6px 14px;border-top:1px solid #184d36}
#console-form input{border:0;background:transparent;padding:4px 0;outline:none}
#console-form:focus-within{background:#0b2016;box-shadow:inset 0 0 0 1px #30ffa0}
.board{list-style:none;margin:0;padding:8px 14px}.board li{display:flex;justify-content:space-between;gap:8px;color:#7fcfab}.board li.me{color:#fff;font-weight:700}
@media(max-width:1050px){.deck{grid-template-columns:minmax(0,1fr)}aside{position:static;max-height:none}}
@media(max-width:650px){header{padding:12px 16px}.hud{grid-template-columns:1fr 1fr;padding:16px 16px 0}.deck{padding:16px 16px 64px}.grid{grid-template-columns:minmax(0,1fr)}}

.narrow{max-width:760px;margin:28px auto;padding:0 18px;display:flex;flex-direction:column;gap:16px}
.feed{margin-bottom:56px}
.row{display:flex;gap:10px;flex-wrap:wrap}
.flag{border-color:#4dffb0;color:#4dffb0;font-weight:700;animation:pop .5s}
@keyframes pop{0%{transform:scale(.9)}60%{transform:scale(1.03)}100%{transform:scale(1)}}
.hero{text-align:center;padding:32px 20px}.hero h1{font-size:clamp(22px,4.5vw,40px)}.hero h1.bad{color:#ff7b7b;font-size:clamp(20px,3.6vw,30px)}
#roll{margin:18px 0;padding:18px;border:1px dashed #1d6e46;font-size:clamp(14px,3.4vw,21px);color:#8dffcb;word-break:break-all}
.bit{position:fixed;top:-20px;z-index:8;pointer-events:none;color:#4dffb0;animation:drop 2.4s ease-in forwards}
@keyframes drop{to{transform:translateY(105vh) rotate(360deg);opacity:0}}
.shake{animation:shake .45s}@keyframes shake{20%,60%{transform:translateX(-7px)}40%,80%{transform:translateX(7px)}}
@media(prefers-reduced-motion:reduce){.glitch,.shake,.flag,.dot{animation:none}.mission{transition:none}}
"""

# All behaviour lives here and uses delegated events, so it works on every page.
JS = r"""
const doom = {
  go: url => { location.href = url; },
  api: async (url, body) => (await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})})).json()
};
(() => {
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const pick = list => list[Math.floor(Math.random() * list.length)];
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---- falling numbers that react to the pointer ----
  const cv = $('#rain'), g = cv.getContext('2d');
  const words = ['0','1','0','1','7','3','9','4','0x1F','404','{}','</>',';','$_','&&','==','GET','SSH','root','sudo'];
  const step = 18, gap = 46, mouse = {x: -999, y: -999};
  let cols = [], bits = [];
  function size() {
    cv.width = innerWidth; cv.height = innerHeight;
    cols = Array.from({length: Math.ceil(innerWidth / gap)}, () => ({
      y: Math.random() * innerHeight, speed: 1 + Math.random() * 2.2,
      tail: Array.from({length: 10 + Math.floor(Math.random() * 14)}, () => pick(words))}));
  }
  function draw() {
    g.clearRect(0, 0, cv.width, cv.height);
    g.font = "13px 'JetBrains Mono', monospace";
    cols.forEach((c, i) => c.tail.forEach((t, j) => {
      let x = i * gap + 8;
      const y = c.y - j * step, dx = x - mouse.x, d = Math.hypot(dx, y - mouse.y), near = d < 130;
      if (near) x += (dx < 0 ? -1 : 1) * (130 - d) * .35;
      g.fillStyle = near || !j ? '#e8fff2' : 'rgba(48,255,160,' + (1 - j / c.tail.length) + ')';
      g.fillText(t, x, y);
    }));
    for (const b of bits) { g.fillStyle = 'rgba(232,255,242,' + Math.max(b.life, 0) + ')'; g.fillText(b.t, b.x, b.y); }
  }
  function rain() {
    for (const c of cols) {
      c.y += c.speed * 5;
      if (c.y - c.tail.length * step > cv.height) c.y = 0;
      if (Math.random() < .15) c.tail[Math.floor(Math.random() * c.tail.length)] = pick(words);
    }
    for (const b of bits) { b.x += b.vx; b.y += b.vy; b.life -= .04; }
    bits = bits.filter(b => b.life > 0);
    draw();
  }
  addEventListener('pointermove', e => { mouse.x = e.clientX; mouse.y = e.clientY; });
  document.documentElement.addEventListener('pointerleave', () => { mouse.x = mouse.y = -999; });
  addEventListener('pointerdown', e => {
    for (let i = 0; i < 18; i++) {
      const a = i / 18 * Math.PI * 2, v = 3 + Math.random() * 4;
      bits.push({x: e.clientX, y: e.clientY, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1, t: pick(words)});
    }
  });

  // ---- code typing itself in the terminal windows (decoration only) ----
  const code = ['$ ./recon.sh --target 127.0.0.1', '[*] probing port 5000 ... open', 'import socket, hashlib', 'for guess in wordlist:',
    '    if try_login(guess): break', '[+] handshake complete', 'const sig = hmac(secret, cookie);', "if role != 'admin': deny()",
    '[!] firewall rule triggered', '0x7ffe4a1c  55 48 89 e5 90 c3', 'while (!access) { attempts++; }', '[*] decrypting block 0x1F ...',
    'GET /robots.txt HTTP/1.1  200', 'root@doom:~# tail -f access.log', '[-] access denied, rotating payload', 'payload = encode(payload, rounds=3)'];
  const streams = new WeakMap();
  function typeStreams() {
    for (const el of $$('[data-stream]')) {
      let s = streams.get(el);
      if (!s) streams.set(el, s = {done: Array.from({length: 26}, () => pick(code)), line: pick(code), n: 0});
      s.n += 2;
      if (s.n > s.line.length + 4) { s.done.push(s.line); s.done.shift(); s.line = pick(code); s.n = 0; }
      el.textContent = s.done.join('\n') + '\n' + s.line.slice(0, s.n) + '_';
    }
  }

  // ---- sign-in boot text and the "cracked it" sequence ----
  function boot() {
    for (const el of $$('[data-boot]')) {
      const text = el.dataset.boot.split('|').join('\n'), n = Number(el.dataset.n || 0);
      if (n <= text.length) { el.textContent = text.slice(0, n) + '_'; el.dataset.n = n + 2; }
    }
  }
  function celebrate() {
    if (!calm) {
      $('#page').classList.add('shake');
      setTimeout(() => $('#page').classList.remove('shake'), 500);
      for (let i = 0; i < 70; i++) {
        const b = document.createElement('span'); b.className = 'bit'; b.textContent = '01#$*'[i % 5];
        b.style.left = Math.random() * 100 + 'vw'; b.style.animationDelay = Math.random() * .9 + 's';
        document.body.appendChild(b); setTimeout(() => b.remove(), 3600);
      }
    }
    try {
      const a = new AudioContext();
      [523, 659, 784, 1047].forEach((f, i) => { const o = a.createOscillator(), v = a.createGain();
        o.type = 'square'; o.frequency.value = f; v.gain.value = .04; o.connect(v).connect(a.destination);
        o.start(a.currentTime + i * .12); o.stop(a.currentTime + i * .12 + .11); });
    } catch (e) {}
  }
  function crack() {
    for (const el of $$('[data-crack]:not([data-done])')) {
      const n = Math.min(100, Number(el.dataset.n || 0) + 4);
      el.dataset.n = n;
      $('.meter i', el).style.width = n + '%';
      $('[data-percent]', el).textContent = 'decrypting ' + n + '%';
      if (n === 100) { el.dataset.done = 1; $('[data-reveal]', el).hidden = false; celebrate(); }
    }
  }

  // ---- console, hints, flags ----
  function say(text) {
    const log = $('#log'); if (!log) return;
    const line = document.createElement('div'); line.textContent = text; log.appendChild(line); log.scrollTop = log.scrollHeight;
  }
  doom.stats = data => {
    $('#score').textContent = data.score; $('#rank').textContent = '#' + data.rank;
    const me = $('[data-user]').textContent;
    $('#board').replaceChildren(...data.board.map((row, i) => {
      const li = document.createElement('li'); if (row.name === me) li.className = 'me';
      for (const text of ['#' + (i + 1) + ' ' + row.name, row.score]) { const s = document.createElement('span'); s.textContent = text; li.append(s); }
      return li;
    }));
  };
  async function sendFlag(card, flag) {
    if (card.classList.contains('solved')) return say('already cleared');
    if (!flag.trim()) return say('usage: submit <n> FLAG{...}');
    const msg = $('.msg', card), data = await doom.api('/api/submit/' + card.dataset.key, {flag: flag.trim()});
    const text = data.ok ? 'ACCESS GRANTED - redirecting...' : 'ACCESS DENIED - redirecting...';
    msg.textContent = text; msg.className = data.ok ? 'msg' : 'msg bad'; say(text);
    setTimeout(() => doom.go(data.next), 900);
  }
  async function buyHint(card) {
    const button = $('.reveal', card);
    if (!button) return say($('.deep', card) ? 'hint: ' + $('.deep', card).textContent : 'already cleared');
    if (button.disabled) return;
    button.disabled = true;
    const data = await doom.api('/api/hint/' + card.dataset.key);
    const p = document.createElement('p'); p.className = 'deep'; p.textContent = data.hint;
    $('.body', card).insertBefore(p, $('.actions', card)); button.remove();
    say('hint: ' + data.hint); doom.stats(data);
  }
  const HELP = 'ls              list targets\ninfo <n>        describe a target\nopen <n>        go to a target\nhint <n>        buy a hint (-50)\nsubmit <n> <flag>\nrank            leaderboard\nwhoami\nclear';
  function run(line) {
    const [cmd, n, ...rest] = line.trim().split(/\s+/);
    if (!cmd) return;
    say('$ ' + line);
    if (cmd === 'help') return say(HELP);
    if (cmd === 'clear') return $('#log').replaceChildren();
    if (cmd === 'whoami') return say($('[data-user]').textContent);
    if (cmd === 'rank') return $$('#board li').forEach(li => say([...li.children].map(s => s.textContent).join('  ')));
    if (cmd === 'ls') return $$('.mission').forEach(c => say(c.dataset.n.padStart(2, '0') + (c.classList.contains('solved') ? '  [x] ' : '  [ ] ') + c.dataset.title));
    if (!['info', 'open', 'hint', 'submit'].includes(cmd)) return say(cmd + ': command not found. try help');
    const card = $$('.mission').find(c => Number(c.dataset.n) === Number(n));
    if (!card) return say('no such target. try ls');
    if (cmd === 'info') return say(card.dataset.title + ': ' + $('p', card).textContent);
    if (cmd === 'open') return card.dataset.url ? doom.go(card.dataset.url) : say('no direct link: you have to find this one');
    if (cmd === 'hint') return buyHint(card);
    sendFlag(card, rest.join(' '));
  }
  addEventListener('submit', e => {
    if (e.target.matches('.flagform')) { e.preventDefault(); sendFlag(e.target.closest('.mission'), e.target.elements.flag.value); }
    if (e.target.id === 'console-form') { e.preventDefault(); const input = e.target.elements.cmd; run(input.value); input.value = ''; }
  });

  // ---- clicks: tabs, filters, hints, the consolation game, pause ----
  let paused = false;
  try { paused = localStorage.getItem('doomPaused') === '1'; } catch (e) {}
  const motion = $('#motion');
  const label = () => { motion.textContent = paused ? 'play animation' : 'pause animation'; };
  label();
  function scramble(el, text, done) {
    clearInterval(el.timer); let i = 0;
    el.timer = setInterval(() => {
      el.textContent = [...text].map((c, k) => k < i || c === ' ' ? c : pick('01#$%&<>/')).join('');
      if (i++ >= text.length) { clearInterval(el.timer); el.textContent = text; if (done) done(); }
    }, 25);
  }
  addEventListener('click', e => {
    const tab = e.target.closest('[data-t]'), chip = e.target.closest('[data-filter]');
    if (tab) for (const t of ['in', 'up']) {
      $('#f-' + t).hidden = t !== tab.dataset.t;
      const b = $('[data-t=' + t + ']'); b.setAttribute('aria-selected', t === tab.dataset.t); b.classList.toggle('ghost', t !== tab.dataset.t);
    }
    if (chip) {
      $$('[data-filter]').forEach(c => c.setAttribute('aria-pressed', c === chip));
      $$('.mission').forEach(m => { m.hidden = chip.dataset.filter !== 'all' && !m.dataset.tags.split(' ').includes(chip.dataset.filter); });
    }
    if (e.target.matches('.reveal')) buyHint(e.target.closest('.mission'));
    if (e.target.id === 'go') {
      const a = ['mega','turbo','quantum','sneaky','soggy','cursed'], b = ['packet','cookie','firewall','toaster','kernel','goblin'], c = ['overflow','meltdown','heist','sandwich','panic','disco'];
      scramble($('#roll'), 'FLAG{' + pick(a) + '_' + pick(b) + '_' + pick(c) + '}');
      $('#count').textContent = Number($('#count').textContent) + 1;
    }
    if (e.target === motion) { paused = !paused; label(); try { localStorage.setItem('doomPaused', paused ? '1' : '0'); } catch (err) {} }
  });
  addEventListener('pointerover', e => {  // card titles "decrypt" when you hover them
    const card = e.target.closest && e.target.closest('.mission');
    if (card && !card.contains(e.relatedTarget)) scramble($('h2', card), card.dataset.title);
  });

  // ---- main loop ----
  let last = 0;
  function tick(now) {
    requestAnimationFrame(tick);
    if (now - last < 40) return;
    last = now;
    for (const el of $$('[data-clock]')) el.textContent = new Date().toLocaleTimeString('en-GB');
    boot(); crack();
    if (!paused) { rain(); typeStreams(); }
  }
  addEventListener('resize', () => { size(); draw(); });
  size(); typeStreams(); draw();
  requestAnimationFrame(tick);
})();
"""

BASE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DOOM — {% block title %}{% endblock %}</title><style>{{ css|safe }}</style></head><body>
<canvas id="rain" aria-hidden="true"></canvas>
<div class="page" id="page"><!--page-->
{% if session.user %}<header><a class="logo" href="/dashboard">D00M//console<small>v2.0</small></a>
<nav><a href="/dashboard">missions</a><a href="/shop">shop</a><a href="/cart">cart</a><a href="/order/mine">my_order</a></nav>
<div class="status"><span><i class="dot"></i>127.0.0.1 connected</span><span data-clock></span><span>user: <b data-user>{{ session.user }}</b></span><a href="/logout">sign_out</a></div></header>{% endif %}
{% block body %}{% endblock %}
{% block feed %}<div class="narrow feed"><div class="term"><div class="bar"><span>live_feed</span><span>simulated</span></div><pre data-stream aria-hidden="true"></pre></div></div>{% endblock %}
<!--/page--></div>
<div class="scan" aria-hidden="true"></div>
<button type="button" id="motion" class="ghost">pause animation</button>
<script>{{ js|safe }}</script></body></html>"""

LOGIN = """{% extends "base" %}{% block title %}sign in{% endblock %}{% block feed %}{% endblock %}
{% block body %}<div class="gate">
<div class="term side"><div class="bar"><span>recon.log</span><span>simulated</span></div><pre data-stream aria-hidden="true"></pre></div>
<main><p class="boot" data-boot="> booting DOOM console v2.0|> 15 targets online|> identify yourself, hacker"></p>
<div class="term"><div class="bar"><span>root@doom: ~/gate</span><span><i class="dot"></i>live</span></div><div class="body">
<h1 class="glitch">D00M</h1>
<div class="tabs" role="tablist"><button type="button" role="tab" data-t="in" aria-selected="true">Sign in</button><button type="button" role="tab" data-t="up" aria-selected="false" class="ghost">Sign up</button></div>
{% if msg %}<p class="bad">{{ msg }}</p>{% endif %}
<form method="post" id="f-in"><input type="hidden" name="action" value="signin">
<input name="name" placeholder="username" aria-label="Username" autocomplete="username" required>
<input name="password" type="password" placeholder="password" aria-label="Password" autocomplete="current-password"><button>SIGN IN</button></form>
<form method="post" id="f-up" hidden><input type="hidden" name="action" value="signup">
<input name="name" placeholder="choose a username" aria-label="Choose a username" required>
<input name="password" type="password" placeholder="choose a password" aria-label="Choose a password" required><button>CREATE ACCOUNT</button></form>
<p class="dim" style="font-size:12px;margin:14px 0 0">Practice lab. Never use a real password here.</p>
</div></div></main>
<div class="term side"><div class="bar"><span>payload.py</span><span>simulated</span></div><pre data-stream aria-hidden="true"></pre></div>
</div>{% endblock %}"""

DASHBOARD = """{% extends "base" %}{% block title %}mission control{% endblock %}{% block feed %}{% endblock %}
{% block body %}{% set pct = (100 * solved|length / C|length)|round|int %}
<div class="hud">
<div class="term stat">SCORE<b id="score">{{ score }}</b></div>
<div class="term stat">FLAGS<b id="flags">{{ solved|length }} / {{ C|length }}</b></div>
<div class="term stat">RANK<b id="rank">#{{ rank }}</b></div>
<div class="term stat">BREACH<b id="pct">{{ pct }}%</b><div class="meter"><i id="progress" style="width:{{ pct }}%"></i></div></div>
</div>
<div class="deck"><main>
<div class="chips" role="group" aria-label="Filter targets">{% for f in ['all','open','cleared','easy','medium','hard'] %}<button type="button" class="ghost" data-filter="{{ f }}" aria-pressed="{{ 'true' if f == 'all' else 'false' }}">{{ f }}</button>{% endfor %}</div>
<div class="grid">{% for k, v in C.items() %}
<section class="term mission {{ 'solved' if k in solved }}" data-key="{{ k }}" data-n="{{ loop.index }}" data-title="{{ v[0] }}" data-url="{{ v[5] or '' }}" data-tags="{{ v[2]|lower }} {{ 'cleared' if k in solved else 'open' }}">
<div class="bar"><span>target_{{ '%02d'|format(loop.index) }}</span><span class="state">{{ '[ CLEARED ]' if k in solved else '[ LOCKED ]' }}</span></div>
<div class="body"><div class="meta">{{ v[1] }} · {{ v[2] }} · {{ points[v[2]] }} pts</div><h2>{{ v[0] }}</h2><p>{{ v[3] }}</p>
{% if k in hints %}<p class="deep">{{ v[6] }}</p>{% endif %}
<div class="actions">{% if v[5] %}<a class="btn ghost" href="{{ v[5] }}">open target</a>{% endif %}{% if k not in solved and k not in hints %}<button type="button" class="ghost reveal">hint (-{{ cost }})</button>{% endif %}</div>
{% if k not in solved %}<form class="flagform"><input name="flag" placeholder="FLAG{...}" aria-label="Flag for {{ v[0] }}" required><button>SUBMIT</button></form>
<div class="msg" role="status"></div>{% endif %}
</div></section>{% endfor %}</div></main>
<aside>
<div class="term"><div class="bar"><span>console</span><span>type help</span></div><div id="log" aria-live="polite"><div>DOOM console ready. Type help and press Enter.</div></div>
<form id="console-form"><span>$</span><input name="cmd" autocomplete="off" spellcheck="false" aria-label="Console command" placeholder="help"></form></div>
<div class="term"><div class="bar"><span>leaderboard</span></div><ol class="board" id="board">{% for row in board %}<li class="{{ 'me' if row.name == session.user }}"><span>#{{ loop.index }} {{ row.name }}</span><span>{{ row.score }}</span></li>{% endfor %}</ol></div>
<div class="term"><div class="bar"><span>live_feed</span><span>simulated</span></div><pre data-stream aria-hidden="true"></pre></div>
</aside></div>{% endblock %}"""

CRACKED = """{% extends "base" %}{% block title %}access granted{% endblock %}
{% block body %}<div class="narrow"><div class="term" data-crack><div class="bar"><span>decrypt.sh</span><span>ACCESS GRANTED</span></div><div class="body hero">
<div class="meter"><i></i></div><p class="dim" data-percent>decrypting 0%</p>
<div data-reveal hidden><h1 class="glitch">BOOM! Cracked it. Take a bow, hacker.</h1><p>{{ title }} is cleared. +{{ points }} pts</p><a class="btn" href="/dashboard">NEXT TARGET</a></div>
</div></div></div>{% endblock %}"""

TRYAGAIN = """{% extends "base" %}{% block title %}nice try{% endblock %}
{% block body %}<div class="narrow"><div class="term"><div class="bar"><span>intrusion.log</span><span class="bad">ACCESS DENIED</span></div><div class="body hero">
<h1 class="glitch bad">Hack it till you crack it!!!!!</h1>
<p class="dim">Consolation game: the random flag generator. Spoiler: none of these will work.</p>
<pre id="roll">FLAG{????????}</pre><p>attempts: <span id="count">0</span></p>
<button type="button" id="go">ROLL A FLAG</button> <a class="btn ghost" href="/dashboard">back to missions</a></div></div></div>{% endblock %}"""

SHOP = """{% extends "base" %}{% block title %}shop{% endblock %}
{% block body %}<div class="narrow"><h1>shop</h1>
<form class="row"><input name="q" placeholder="Search the galaxy" aria-label="Search"><button>SEARCH</button></form>
{% if q %}<p>Results for {{ q|safe }}</p>{% endif %}
{% if flag %}<div class="term flag"><div class="body">{{ flag }}</div></div>{% endif %}
{% for p in products %}<div class="term"><div class="bar"><span>{{ p.name }}</span><span>₹{{ p.price }}</span></div><div class="body">
<form class="row" method="post" action="/add"><input type="hidden" name="item" value="{{ p.name }}"><input type="hidden" name="price" value="{{ p.price }}">
<input type="number" name="qty" value="1" min="-99" aria-label="Quantity"><button>ADD TO CART</button></form>
{% for r in reviews if r.item == p.name %}<div>&gt; {{ r.body|safe }}</div>{% endfor %}
<form class="row" method="post" action="/review" style="margin-top:10px"><input type="hidden" name="item" value="{{ p.name }}"><input name="body" placeholder="Leave a review" aria-label="Review"><button>POST</button></form></div></div>{% endfor %}
</div>{% endblock %}"""

CART = """{% extends "base" %}{% block title %}cart{% endblock %}
{% block body %}<div class="narrow"><h1>cart</h1>{% if note %}<p>{{ note }}</p>{% endif %}
{% for f in flags %}<div class="term flag"><div class="body">{{ f }}</div></div>{% endfor %}
<div class="term"><div class="bar"><span>cart.txt</span><span>total ₹{{ total }}</span></div><div class="body">
{% for i in items %}<div>{{ i[0] }}: ₹{{ i[1] }} × {{ i[2] }}</div>{% else %}<div class="dim">empty</div>{% endfor %}</div></div>
<form class="row" method="post"><button>PLACE ORDER</button><button name="clear" value="1" class="ghost">EMPTY CART</button></form></div>{% endblock %}"""

# one generic page for the small targets
TOOL = """{% extends "base" %}{% block title %}{{ heading }}{% endblock %}
{% block body %}<div class="narrow"><div class="term"><div class="bar"><span>{{ heading }}</span><span>target</span></div><div class="body"><p>{{ text }}</p>
{% if field == 'file' %}<form class="row" method="post" enctype="multipart/form-data"><input type="file" name="file" aria-label="Avatar" required><button>UPLOAD</button></form>
{% elif field == 'host' %}<form class="row" method="post"><textarea name="host" rows="2" aria-label="Host" placeholder="example.com"></textarea><button>PING</button></form>
{% elif field == 'url' %}<form class="row" method="post"><input name="url" aria-label="URL" placeholder="http://example.com"><button>PREVIEW</button></form>
{% elif field == 'pin' %}<form class="row" method="post"><input name="pin" aria-label="PIN" placeholder="000" maxlength="3" inputmode="numeric"><button>UNLOCK</button></form>{% endif %}</div></div>
{% if output %}<div class="term"><div class="bar"><span>output</span></div><pre class="body">{{ output }}</pre></div>{% endif %}
{% if flag %}<div class="term flag"><div class="body">{{ flag }}</div></div>{% endif %}
<a href="/dashboard">back to missions</a></div>{% endblock %}"""

app.jinja_loader = DictLoader({"base": BASE, "login": LOGIN, "dashboard": DASHBOARD, "cracked": CRACKED,
                               "tryagain": TRYAGAIN, "shop": SHOP, "cart": CART, "tool": TOOL})
app.jinja_env.autoescape = True

def page(name, **kw):
    return render_template(name, css=CSS, js=JS, **kw)

def tool(heading, text, **kw):
    return page("tool", heading=heading, text=text, **kw)

def flag(key):
    return C[key][4]

# ---------- progress, per player ----------
def progress(name):
    return db.progress.find_one({"_id": name}) or {"solved": [], "hints": [], "last": 0}

def score_of(p):
    return sum(POINTS[C[k][2]] for k in p.get("solved", []) if k in C) - HINT_COST * len(p.get("hints", []))

def record(name, field, key):
    update = {"$addToSet": {field: key}}
    if field == "solved":
        update["$set"] = {"last": time.time()}  # ties go to whoever got there first
    db.progress.update_one({"_id": name}, update, upsert=True)

def leaderboard():
    rows = []
    for u in db.users.find({"name": {"$ne": "admin"}}):
        p = progress(u["name"])
        rows.append({"name": u["name"], "score": score_of(p), "last": p.get("last", 0)})
    return sorted(rows, key=lambda r: (-r["score"], r["last"], r["name"]))

# ---------- guards ----------
@app.before_request
def local_only():
    if request.remote_addr != "127.0.0.1" or request.host.split(":")[0] not in ("localhost", "127.0.0.1"):
        abort(403)

@app.before_request
def require_login():
    if request.path.startswith(("/login", "/static", "/robots.txt")) or request.path == "/":
        return
    if "user" not in session or not db.users.find_one({"name": session["user"]}):
        session.clear()
        return redirect("/login")

# ---------- auth ----------
@app.route("/")
def root():
    return redirect("/dashboard" if "user" in session else "/login")

@app.route("/login", methods=["GET", "POST"])
def login():
    msg = ""
    if request.method == "POST":
        if request.form.get("action") == "signup":
            name, pw = request.form.get("name", ""), request.form.get("password")
            if not NAME.fullmatch(name) or not pw:
                msg = "Username: 2-20 letters, numbers or _. Password required."
            elif db.users.find_one({"name": name}):
                msg = "That username is taken."
            else:
                doc = {"name": name, "password": pw, "role": "user"}
                doc.update({k: v for k, v in request.form.items() if k not in ("action", "name", "password", "_id")})
                db.users.insert_one(doc)  # mass-assignment: extra form fields land straight in the document
                db.progress.delete_one({"_id": name})
                msg = "Account created. Sign in now."
        else:
            d = {}
            for k, v in request.form.items():
                if "[" in k:
                    field, op = k[:-1].split("[", 1)
                    d[field] = {op: v}
                else:
                    d[k] = v
            if "$ne" in str(d.get("password")):
                msg = "Firewall: $ne is blocked."
            else:
                try:
                    user = db.users.find_one({"name": d.get("name"), "password": d.get("password")})
                except Exception:  # unknown operator
                    user = None
                if user:
                    session.clear()
                    session["user"], session["role"] = user["name"], user.get("role", "user")
                    nxt = request.args.get("next", "")
                    won = []
                    if user["name"] == "admin" and isinstance(d.get("password"), dict):
                        won.append("login")
                    if user.get("role") == "admin" and user["name"] != "admin":
                        won.append("priv")
                    if nxt.startswith(("//", "http")):
                        won.append("redir")  # we show the flag instead of really leaving the site
                    if won:
                        return tool("breach detected", "Copy the flag, then submit it on its mission card. If you broke in as someone else, sign in as yourself first.",
                                    flag="   ".join(flag(k) for k in won))
                    if nxt.startswith("/"):
                        return redirect(nxt)
                    return redirect("/dashboard")
                msg = "Access denied."
    return page("login", msg=msg)

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

# ---------- dashboard & flags ----------
@app.route("/dashboard")
def dashboard():
    name = session["user"]
    p, board = progress(name), leaderboard()
    rank = next((i for i, r in enumerate(board, 1) if r["name"] == name), "-")
    return page("dashboard", C=C, points=POINTS, cost=HINT_COST, solved=p.get("solved", []), hints=p.get("hints", []),
                score=score_of(p), board=board[:10], rank=rank)

@app.route("/api/submit/<key>", methods=["POST"])
def api_submit(key):
    if key not in C:
        return jsonify(ok=False), 404
    given = str((request.get_json(silent=True) or {}).get("flag", "")).strip()
    if given != flag(key):
        return jsonify(ok=False, next="/tryagain")
    record(session["user"], "solved", key)
    return jsonify(ok=True, next=f"/cracked/{key}")

@app.route("/api/hint/<key>", methods=["POST"])
def api_hint(key):
    if key not in C:
        return jsonify(ok=False), 404
    if key not in progress(session["user"]).get("solved", []):
        record(session["user"], "hints", key)
    name, board = session["user"], leaderboard()
    rank = next((i for i, r in enumerate(board, 1) if r["name"] == name), "-")
    return jsonify(ok=True, hint=C[key][6], score=score_of(progress(name)), rank=rank,
                   board=[{"name": r["name"], "score": r["score"]} for r in board[:10]])

@app.route("/cracked/<key>")
def cracked(key):
    if key not in progress(session["user"]).get("solved", []):
        return redirect("/dashboard")
    return page("cracked", title=C[key][0], points=POINTS[C[key][2]])

@app.route("/tryagain")
def tryagain():
    return page("tryagain")

# ---------- the vulnerable shop ----------
@app.route("/shop")
def shop():
    q = re.sub(r"<\s*script", "", request.args.get("q", ""), flags=re.I)
    return page("shop", q=q, flag=flag("search") if XSS.search(q) else session.pop("review_flag", None),
                products=list(db.products.find({"name": {"$regex": re.escape(q), "$options": "i"}})),
                reviews=list(db.reviews.find({"user": session["user"]})))

@app.route("/review", methods=["POST"])
def review():
    item, body = request.form.get("item", ""), request.form.get("body", "")[:500]
    if not re.search(r"<\s*script|onerror|onload", body, re.I):  # naive filter
        db.reviews.insert_one({"user": session["user"], "item": item, "body": body})
        if XSS.search(body):
            session["review_flag"] = flag("review")
    return redirect("/shop")

@app.route("/add", methods=["POST"])
def add():
    try:
        price, qty = int(request.form["price"]), int(request.form["qty"])
    except (KeyError, ValueError):
        abort(400)
    session["cart"] = session.get("cart", []) + [[request.form.get("item", ""), price, qty]]
    return redirect("/cart")

@app.route("/cart", methods=["GET", "POST"])
def cart():
    items = session.get("cart", [])
    total = sum(p * n for _, p, n in items)
    note, flags = "", []
    if request.method == "POST" and request.form.get("clear"):
        session["cart"] = []
        return redirect("/cart")
    if request.method == "POST" and total > 0:
        real = {p["name"]: p["price"] for p in db.products.find()}
        if any(p < real.get(i, 0) for i, p, _ in items):
            flags.append(flag("price"))
        if any(n < 0 for _, _, n in items):
            flags.append(flag("qty"))
        oid = 2000 + db.orders.count_documents({})
        db.orders.insert_one({"_id": oid, "user": session["user"], "note": f"Total ₹{total}"})
        session["cart"] = []
        note, items, total = f"Order #{oid} placed.", [], 0
    return page("cart", items=items, total=total, note=note, flags=flags)

@app.route("/order/mine")
def my_order():
    o = db.orders.find_one({"user": session["user"]})
    if not o:
        o = {"_id": 2000 + db.orders.count_documents({}), "user": session["user"], "note": "Welcome sticker pack"}
        db.orders.insert_one(o)
    return redirect(f"/order/{o['_id']}")

@app.route("/order/<int:oid>")
def order(oid):
    o = db.orders.find_one({"_id": oid})
    found = flag("idor") if o and o["user"] != session["user"] else None
    return tool(f"order {oid}", o["note"] if o else "Nothing here.", flag=found)

@app.route("/robots.txt")
def robots():
    return "User-agent: *\nDisallow: /staff-portal\n", 200, {"Content-Type": "text/plain"}

@app.route("/staff-portal")
def staff():
    ok = request.cookies.get("role") == "staff"
    # only the seeded accounts, so players never see each other's passwords here
    rows = "\n".join(f"{u['name']} / {u['password']} ({u['role']})" for u in db.users.find({"name": {"$in": ["admin", "alice"]}}))
    res = make_response(tool("staff portal", "Staff accounts" if ok else "Staff only.",
                             output=rows if ok else None, flag=flag("staff") if ok else None))
    if "role" not in request.cookies:
        res.set_cookie("role", "guest")
    return res

@app.route("/vault")
def vault():
    ok = session.get("role") == "owner"
    return tool("the vault", "Open! The signature matched." if ok else "Sealed. Only the owner gets in.", flag=flag("vault") if ok else None)

@app.route("/internal/metrics")
def internal_metrics():
    ok = request.headers.get("X-Forwarded-For") == "127.0.0.1"  # trusts a header any client can set
    return tool("internal metrics", "Access granted from trusted proxy." if ok else "Not from the internal network.", flag=flag("spoof") if ok else None)

# ---------- simulated targets ----------
@app.route("/avatar", methods=["GET", "POST"])
def avatar():
    output = found = None
    f = request.files.get("file")
    if f and f.filename:
        name = f.filename.lower()
        if not re.search(r"\.(png|jpe?g|gif)", name):  # should check the END of the name
            output = "Rejected: images only."
        elif name.endswith((".php", ".phtml", ".py", ".jsp", ".sh")):
            output, found = f"Saved {f.filename}. The server would now run it as code.", flag("upload")
        else:
            output = f"Saved {f.filename}. Nice picture."
    return tool("avatar upload", "Pictures only (png, jpg, gif).", field="file", output=output, flag=found)

def fake_shell(command):
    command = command.strip()
    known = {"whoami": "www-data", "id": "uid=33(www-data) gid=33(www-data)", "pwd": "/var/www/tools",
             "ls": "flag.txt\nping.sh", "cat ping.sh": "#!/bin/sh\nping -c 1 $HOST"}
    if command == "cat flag.txt":
        return flag("cmd")
    return known.get(command, f"sh: {command.split()[0]}: not found") if command else ""

@app.route("/ping", methods=["GET", "POST"])
def ping():
    output = None
    if request.method == "POST":
        host = request.form.get("host", "")[:200].replace("\r", "")
        if ";" in host or "&" in host:
            output = "Firewall: ; and & are blocked."
        else:
            first, *rest = re.split(r"\|+|\n|\$\(|`|\)", host)
            output = "\n".join([f"PING {first.strip() or '?'}: 1 packet sent, 1 received"] + [r for r in map(fake_shell, rest) if r])
    return tool("ping tool", "Check whether a host is up.", field="host", output=output)

def is_loopback(host):
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:
            ip = ipaddress.ip_address(socket.inet_aton(host))  # parses 127.1, 2130706433, 0x7f000001; no DNS lookup
        except OSError:
            return False
    return ip.is_loopback or ip.is_unspecified

@app.route("/preview", methods=["GET", "POST"])
def preview():
    output = found = None
    if request.method == "POST":
        try:
            u = urlsplit(request.form.get("url", "").strip())
            host = (u.hostname or "").lower()
        except ValueError:
            u, host = None, ""
        if not host or u.scheme not in ("http", "https"):
            output = "Give a full http:// URL."
        elif host in ("localhost", "127.0.0.1"):  # naive block list
            output = "Firewall: that host is blocked."
        elif is_loopback(host):
            if u.path.rstrip("/") == "/admin":
                output, found = "200 OK\nInternal admin panel", flag("ssrf")
            else:
                output = "200 OK\nInternal service. Pages: /admin"
        else:
            output = f"200 OK\nPreview of {host} (simulated, nothing left this machine)"
    return tool("link preview", "We fetch a page and show you what it says.", field="url", output=output, flag=found)

@app.route("/lock", methods=["GET", "POST"])
def lock():
    db.pins.update_one({"_id": session["user"]}, {"$setOnInsert": {"pin": f"{secrets.randbelow(1000):03d}"}}, upsert=True)
    output = found = None
    if request.method == "POST":  # no rate limit, no lockout
        if request.form.get("pin") == db.pins.find_one({"_id": session["user"]})["pin"]:
            output, found = "UNLOCKED", flag("brute")
        else:
            output = "Wrong PIN."
    return tool("combination lock", "Enter the three-digit PIN.", field="pin", output=output, flag=found)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
