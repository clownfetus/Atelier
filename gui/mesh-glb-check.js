// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
'use strict';
self.exports = {};
importScripts('./vendor/gltf-validator/gltf_validator.dart.js');
const {validateBytes} = self.exports;

// This is a fast structure check, not a strict conformance gate. Atlas materials,
// weights that Atelier can repair, and unsupported glTF extensions still belong
// to the normal replacement path. Never read/fetch a URI from an uploaded file.
const checked = [
  'INVALID_JSON','UNKNOWN_ASSET_MAJOR_VERSION','UNRESOLVED_REFERENCE','BUFFER_MISSING_GLB_DATA',
  'BUFFER_BYTE_LENGTH_MISMATCH','BUFFER_VIEW_TOO_LONG','ACCESSOR_TOO_LONG','ACCESSOR_SMALL_BYTESTRIDE',
  'ACCESSOR_INDEX_OOB','ACCESSOR_SPARSE_INDEX_OOB','NODE_LOOP'
];
self.onmessage = async ({data:file}) => {
  let data;
  try { data = await file.arrayBuffer(); }
  catch { self.postMessage({skipped:true}); return; }
  const header = new DataView(data);
  if (data.byteLength < 20 || header.getUint32(0,true) !== 0x46546c67 || header.getUint32(4,true) !== 2) {
    self.postMessage({errors:['Expected a binary glTF 2.0 (.glb) file.']}); return;
  }
  if (header.getUint32(8,true) !== data.byteLength || header.getUint32(12,true) > data.byteLength-20 ||
      header.getUint32(16,true) !== 0x4e4f534a) {
    self.postMessage({errors:['The GLB has an invalid length or first chunk. Export it again.']}); return;
  }
  try {
    const {issues} = await validateBytes(new Uint8Array(data),{
      format:'glb', maxIssues:8, onlyIssues:checked,
      externalResourceFunction:() => Promise.reject(new Error('Only embedded data is checked'))
    });
    const errors=issues.messages.filter(issue=>issue.severity===0).map(({message,pointer})=>
      [message,pointer && '('+pointer+')'].filter(Boolean).join(' ').slice(0,320));
    self.postMessage({errors});
  } catch {
    self.postMessage({skipped:true});
  }
};
