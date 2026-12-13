// One worker per active file. Only a single block is outstanding at a time.
importScripts('/sha256.js');
const hash = sha256.create();
self.onmessage = ({data}) => {
  hash.update(data.buffer);
  self.postMessage(data.last ? hash.hex() : null);
};
