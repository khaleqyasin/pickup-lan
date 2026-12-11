const el = id => document.getElementById(id);
let token = sessionStorage.getItem('phone');
let chunkSize;
let queue = [];

async function request(path, data, key = token) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 45000);
  try {
    const res = await fetch(path, {method:'POST', headers:{'X-Pickup':key},
      body:data, signal:controller.signal});
    if (!res.ok) throw new Error(await res.text());
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

async function connect() {
  const invite = location.hash.slice(1);
  history.replaceState(null, '', '/');
  if (invite && !token) {
    const pair = await request('/pair', null, invite);
    token = pair.token;
    sessionStorage.setItem('phone', token);
  }
  if (!token) throw new Error('Scan a fresh QR code on the computer.');
  const state = await request('/status');
  if (!state.approved) {
    el('connection').textContent = 'Waiting for approval';
    el('code').textContent = state.code;
    setTimeout(start, 1000);
    return;
  }
  chunkSize = state.chunk;
  el('pairing').hidden = true;
  el('connection').textContent = 'Connected to computer';
  el('ready').hidden = false;
}

function start() {
  connect().catch(error => {
    el('pairing').hidden = true;
    el('connection').textContent = 'Disconnected';
    el('error').textContent = error.message + ' Check the computer and reload to retry.';
  });
}

function createItem(file) {
  const row = document.createElement('div');
  row.className = 'file';
  row.textContent = file.name;
  const info = document.createElement('p');
  info.textContent = 'Queued';
  const meter = document.createElement('progress');
  meter.max = file.size || 1;
  meter.value = 0;
  row.append(info, meter);
  el('items').append(row);
  return {file, info, meter};
}

async function upload(item) {
  const {file, meter, info} = item;
  if (file.size > 16 * 1024 ** 3) throw new Error('File exceeds the 16 GiB limit.');
  if (!item.digest) {
    const hash = sha256.create();
    for (let pos = 0; pos < file.size; pos += chunkSize) {
      info.textContent = 'Checking file · ' + Math.floor(pos / file.size * 100) + '%';
      hash.update(await file.slice(pos, pos + chunkSize).arrayBuffer());
    }
    item.digest = hash.hex();
  }
  const meta = {digest:item.digest, size:file.size, name:file.name};
  let state = await request('/begin', JSON.stringify(meta));
  const duplicate = state.done && file.size > 0 && !item.started;
  const started = performance.now();
  const baseline = state.offset;
  item.started = true;
  while (!state.done) {
    meter.value = state.offset;
    info.textContent = 'Sending · ' + Math.floor(state.offset / file.size * 100) + '%';
    const seconds = (performance.now() - started) / 1000;
    if (seconds > 0.4 && state.offset > baseline) {
      const rate = (state.offset - baseline) / seconds;
      const left = Math.ceil((file.size - state.offset) / rate);
      info.textContent += ' · ' + (rate / 1048576).toFixed(1) + ' MiB/s · ~' + left + 's left';
    }
    const block = file.slice(state.offset, state.offset + chunkSize);
    state = await request('/chunk/' + item.digest + '/' + state.offset, block);
  }
  meter.value = meter.max;
  info.parentNode.classList.add('done');
  info.textContent = (duplicate ? 'Already saved · ' : 'Verified · ') + state.name;
}

let retryTimer;
async function run(attempt = 0) {
  clearTimeout(retryTimer);
  el('choose').disabled = true;
  el('resume').hidden = true;
  el('error').textContent = '';
  try {
    while (queue.length) {
      await upload(queue[0]);
      queue.shift();
      attempt = 0;
    }
  } catch (error) {
    if ((error instanceof TypeError || error.name === 'AbortError') && attempt < 3) {
      const delay = [2, 4, 8][attempt];
      el('error').textContent = 'Connection interrupted. Retrying in ' + delay + 's…';
      retryTimer = setTimeout(() => run(attempt + 1), delay * 1000);
    } else {
      el('error').textContent = error.message + ' Resume or choose files again.';
    }
    el('resume').hidden = false;
  } finally {
    el('choose').disabled = false;
  }
}
el('choose').onclick = () => el('picker').click();
el('picker').onchange = () => {
  if (!el('picker').files.length) return;
  el('items').replaceChildren();
  queue = Array.from(el('picker').files, createItem);
  el('picker').value = '';
  run();
};
el('resume').onclick = () => run();
start();
