const el = id => document.getElementById(id);
const token = location.hash.slice(1) || sessionStorage.getItem('desktop');
if (token) sessionStorage.setItem('desktop', token);
history.replaceState(null, '', '/');
let busy = false;
let stopped = false;

function draw(state) {
  el('setup').hidden = state.open;
  el('active').hidden = !state.open;
  el('confirm').hidden = !state.code || state.approved;
  el('invite').hidden = !state.qr;
  el('live').hidden = !state.approved;
  el('badge').textContent = state.approved ? 'Connected' : state.open ? 'Pairing' : 'Offline';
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
  el('count').textContent = state.files.length || '';
  el('empty').hidden = state.files.length > 0;
  el('items').replaceChildren(...state.files.slice().reverse().map(file => {
    const row = document.createElement('div');
    row.className = 'file';
    row.textContent = file.name;
    const info = document.createElement('p');
    info.textContent = file.done ? 'Verified · Saved' : Math.floor(file.offset / file.size * 100) + '% received';
    row.append(info);
    if (!file.done) {
      const meter = document.createElement('progress');
      meter.max = file.size;
      meter.value = file.offset;
      row.append(meter);
    }
    return row;
  }));
}

async function control(action = 'status') {
  if (stopped || (busy && action === 'status')) return;
  busy = true;
  try {
    const res = await fetch('/control', {
      method:'POST', headers:{'X-Pickup': token, 'Content-Type':'application/json'},
      body: JSON.stringify({action, ip:el('network').value, code:el('code').textContent})
    });
    if (!res.ok) throw new Error(await res.text());
    if (action === 'quit') {
      stopped = true;
      document.querySelector('main').textContent = 'Pickup has stopped. You can close this tab.';
      el('quit').hidden = true;
      return;
    }
    if (!stopped) draw(await res.json());
  } catch (error) {
    if (!stopped) el('error').textContent = error.message || 'Check the receiver.';
  } finally {
    busy = false;
  }
}
for (const action of ['open', 'approve', 'close', 'folder', 'quit']) {
  el(action).onclick = () => {
    if (['close', 'quit'].includes(action) && !el('active').hidden &&
      !confirm('End the session? Incomplete uploads will be discarded.')) return;
    el('error').textContent = '';
    control(action);
  };
}
control();
setInterval(() => control(), 1200);
