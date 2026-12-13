const el = id => document.getElementById(id);
const token = location.hash.slice(1) || sessionStorage.getItem('desktop');
if (token) sessionStorage.setItem('desktop', token);
history.replaceState(null, '', '/');
let busy = false;
let connectionError = false;
let lastFiles = '';
let startup = false;
let stopped = false;

function draw(state) {
  el('version').textContent = 'v' + state.version;
  el('startup').hidden = state.startup == null;
  startup = state.startup === true;
  el('startup').setAttribute('aria-pressed', String(startup));
  el('tick').textContent = startup ? '☑' : '☐';
  el('setup').hidden = state.open;
  el('active').hidden = !state.open;
  el('confirm').hidden = !state.code || state.approved;
  el('invite').hidden = !state.qr;
  el('live').hidden = !state.approved;
  el('badge').textContent = state.approved ? 'Connected' : state.open ? 'Pairing' : 'Ready';
  el('badge').classList.toggle('online', state.approved);
  if (!state.open) {
    const menu = el('network');
    const values = state.networks.length ? state.networks : ['No private network found'];
    if (JSON.stringify(values) !== menu.dataset.values) {
      menu.replaceChildren(...values.map(ip => new Option(ip, ip)));
      menu.dataset.values = JSON.stringify(values);
    }
    el('open').disabled = !state.networks.length;
  }
  if (state.qr && el('qr').getAttribute('src') !== state.qr) el('qr').src = state.qr;
  if (!state.qr) el('qr').removeAttribute('src');
  el('code').textContent = state.code;
  const seconds = state.remaining;
  el('timer').textContent = (state.approved ? 'Idle timeout in ' : 'Expires in ') +
    Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
  const files = JSON.stringify(state.files);
  if (lastFiles === files) return;
  lastFiles = files;
  const complete = state.files.filter(file => file.done).length;
  const saved = state.files.filter(file => file.done).reduce((sum, file) => sum + file.size, 0);
  const bytes = state.files.reduce((sum, file) => sum + file.offset, 0);
  el('count').textContent = state.files.length ? complete + ' of ' + state.files.length + ' saved' : '';
  el('stats').textContent = complete + (complete === 1 ? ' file received' : ' files received');
  el('volume').textContent = formatSize(bytes);
  el('summary').textContent = complete < state.files.length ? 'Receiving · ' + formatSize(bytes) : complete ? 'Verified and saved · ' + formatSize(saved) : state.files.length ? 'Receiving files…' : 'Ready for your first file';
  el('empty').hidden = state.files.length > 0;
  el('items').replaceChildren(...state.files.slice().reverse().map(file => {
    const row = document.createElement('div');
    row.className = file.done ? 'file done' : 'file';
    const name = document.createElement('div');
    name.className = 'filename';
    const icon = document.createElement('img');
    icon.src = '/file.png';
    icon.alt = '';
    name.append(icon, document.createTextNode(file.name));
    const size = document.createElement('span');
    size.className = 'size';
    size.textContent = formatSize(file.size);
    const info = document.createElement('p');
    info.textContent = file.done ? '✓ Verified and saved' : file.offset === file.size ? 'Verifying…' : Math.floor(file.offset / file.size * 100) + '% received';
    if (file.elapsed >= 0.1 && file.offset) {
      info.textContent += ' · ' + formatSize(file.offset / file.elapsed) + '/s avg';
      if (file.offset < file.size) info.textContent += ' · ~' + Math.ceil((file.size - file.offset) * file.elapsed / file.offset) + 's left';
    }
    if (!file.done) {
      const meter = document.createElement('progress');
      meter.max = file.size || 1;
      meter.value = file.offset;
      info.append(meter);
    }
    row.append(name, size, info);
    return row;
  }));
}

function formatSize(bytes) {
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KiB';
  return (bytes / 1048576).toFixed(1) + ' MiB';
}

el('help').onclick = () => el('instructions').showModal();

async function control(action = 'status') {
  if (stopped) return;
  if (busy) {
    if (action !== 'status') setTimeout(() => control(action), 120);
    return;
  }
  busy = true;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 8000);
  try {
    const res = await fetch('/control', {
      signal:controller.signal, method:'POST', headers:{'X-Pickup': token, 'Content-Type':'application/json'},
      body: JSON.stringify({action, enabled:!startup, ip:el('network').value, code:el('code').textContent})
    });
    if (!res.ok) throw new Error(await res.text());
    if (action === 'quit') {
      stopped = true;
      document.querySelector('main').textContent = 'Pickup has stopped. You can close this tab.';

      return;
    }
    if (connectionError) el('error').textContent = '';
    connectionError = false;
    if (!stopped) draw(await res.json());
  } catch (error) {
    connectionError = action === 'status';
    if (!stopped) el('error').textContent = error.message || 'Check the receiver.';
  } finally {
    clearTimeout(timeout);
    busy = false;
  }
}
for (const action of ['open', 'approve', 'close', 'folder', 'quit', 'startup']) {
  el(action).onclick = () => {
    if (action === 'startup' && !confirm(startup ?
      'Stop starting Pickup LAN when you sign in?' :
      'Start Pickup LAN in the Windows tray when you sign in? Receiving stays off until you show a QR code.')) return;
    if (['close', 'quit'].includes(action) && !el('active').hidden &&
      !confirm('End the session? Incomplete uploads will be discarded.')) return;
    el('error').textContent = '';
    control(action);
  };
}
function poll() {
  control();
  setTimeout(poll, document.hidden ? 2500 : el('active').hidden ? 1500 : 550);
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) control(); });
poll();
