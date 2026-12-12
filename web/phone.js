const el = id => document.getElementById(id);
let token = sessionStorage.getItem('phone');
let chunkSize;
let queue = [];

async function request(path, data, key = token) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const res = await fetch(path, {method:'POST', headers:{'X-Pickup':key},
      body:data, signal:controller.signal});
    if ([408, 502, 503, 504].includes(res.status)) throw new TypeError('Receiver unavailable.');
    if (!res.ok) throw new Error(await res.text());
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

async function connect() {
  const invite = location.hash.slice(1);
  history.replaceState(null, '', '/');
  if (invite) {
    sessionStorage.removeItem('phone');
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

// Reset the deadline on progress so slow but active transfers can continue.
function sendBlock(path, block, progress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    let deadline;
    function arm() {
      clearTimeout(deadline);
      deadline = setTimeout(() => xhr.abort(), 15000);
    }
    xhr.upload.onprogress = event => {
      arm();
      progress(event.loaded);
    };
    xhr.onloadend = () => clearTimeout(deadline);
    xhr.onerror = xhr.onabort = () => reject(new TypeError('Transfer interrupted.'));
    xhr.onload = () => {
      if (xhr.status === 200) {
        try { resolve(JSON.parse(xhr.responseText)); }
        catch { reject(new TypeError('Incomplete reply.')); }
      } else if ([408, 502, 503, 504].includes(xhr.status) ||
                 (xhr.status === 409 && xhr.responseText.startsWith('Offset changed'))) {
        reject(new TypeError('Resyncing with the computer.'));
      } else {
        reject(new Error(xhr.responseText || 'Receiver refused the upload.'));
      }
    };
    xhr.open('POST', path);
    xhr.setRequestHeader('X-Pickup', token);
    arm();
    xhr.send(block);
  });
}

const mib = bytes => (bytes / 1048576).toFixed(2);

async function upload(item) {
  const {file, meter, info} = item;
  if (file.size > 16 * 1024 ** 3) throw new Error('File exceeds the 16 GiB limit.');
  if (!item.digest) {
    info.textContent = 'Checking file…';
    if (file.size <= 8 * 1048576) {
      // Read small files once, including when a phone imports from cloud storage.
      item.bytes = new Uint8Array(await file.arrayBuffer());
      if (globalThis.crypto?.subtle) {
        const digest = await crypto.subtle.digest('SHA-256', item.bytes);
        item.digest = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
      } else {
        item.digest = sha256(item.bytes);
      }
    } else {
      const hash = sha256.create();
      for (let pos = 0; pos < file.size; pos += chunkSize) {
        info.textContent = 'Checking file · ' + Math.floor(pos / file.size * 100) + '%';
        hash.update(await file.slice(pos, pos + chunkSize).arrayBuffer());
      }
      item.digest = hash.hex();
    }
  }
  info.textContent = 'Checking saved progress…';
  const meta = {digest:item.digest, size:file.size, name:file.name};
  let state = await request('/begin', JSON.stringify(meta));
  const duplicate = state.done && file.size > 0 && !item.started;
  const started = performance.now();
  const baseline = state.offset;
  item.started = true;
  function report(sent) {
    meter.value = sent;
    const seconds = (performance.now() - started) / 1000;
    const rate = (sent - baseline) / Math.max(seconds, 0.001);
    let label = sent === file.size ? 'Verifying' : 'Sending ' + Math.floor(sent / file.size * 100) + '%';
    label += ' · ' + mib(sent) + ' / ' + mib(file.size) + ' MiB';
    if (seconds >= 0.15 && rate > 0) {
      label += ' · ' + mib(rate) + ' MiB/s';
      if (sent < file.size) label += ' · ~' + Math.ceil((file.size - sent) / rate) + 's left';
    }
    info.textContent = label;
  }
  while (!state.done) {
    const offset = state.offset;
    report(offset);
    const block = item.bytes ? item.bytes.subarray(offset, offset + chunkSize)
                             : file.slice(offset, offset + chunkSize);
    state = await sendBlock('/chunk/' + item.digest + '/' + offset, block,
                            loaded => report(offset + loaded));
  }
  delete item.bytes;
  meter.value = meter.max;
  info.parentNode.classList.add('done');
  info.textContent = (duplicate ? 'Already saved · ' : 'Verified · ') + state.name;
  if (!duplicate && state.offset > baseline) {
    const elapsed = (performance.now() - started) / 1000;
    info.textContent += ' · ' + mib(file.size) + ' MiB · ' + elapsed.toFixed(2) + 's';
    if (elapsed >= 0.1) info.textContent += ' · ' + mib((state.offset - baseline) / elapsed) + ' MiB/s';
  }
}

let retryTimer;
async function run(attempt = 0) {
  clearTimeout(retryTimer);
  const picker = el('picker');
  picker.disabled = true;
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
    queue[0].info.textContent = 'Paused · waiting to resume';
    if ((error instanceof TypeError || error.name === 'AbortError') && attempt < 3) {
      const delay = [2, 4, 8][attempt];
      el('error').textContent = 'Connection interrupted. Retrying in ' + delay + 's…';
      retryTimer = setTimeout(() => run(attempt + 1), delay * 1000);
    } else {
      el('error').textContent = error.message + ' Resume or choose files again.';
    }
    el('resume').hidden = false;
  } finally {
    picker.disabled = false;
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
