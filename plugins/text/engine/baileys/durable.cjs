const fs = require('node:fs');
const path = require('node:path');

// The pinned receiver acknowledges before upsert. Persist its envelope and decrypted content first.
// Each edit replaces one unique passage, so the hook can be applied, and reversed, exactly.
const MARK = 'textDurableIntake: true';
const EDITS = [
  ['const sendMessageAck = async (node, errorCode) => {', "const sendMessageAck = async (node, errorCode) => {\n        if (node.tag === 'message') config.beforeInboundAck?.(node);"],
  ['const processNode = async (type, node, identifier, exec) => {', `const processNode = async (type, node, identifier, exec) => {
        if (type === 'message') {
            let envelope;
            try { envelope = decodeMessageNode(node, authState.creds.me.id, authState.creds.me.lid || '').fullMessage; }
            catch { envelope = { key: { id: node.attrs.id, remoteJid: node.attrs.from, participant: node.attrs.participant }, messageTimestamp: Number(node.attrs.t) }; }
            config.retainInbound?.({ ...envelope, unreadable: true, envelopeOnly: true, auditOnly: textAuditOnly(node) }, node);
        }`],
  ['const handleMessage = async (node) => {', `const textAuditOnly = node => { const enc = getBinaryNodeChild(node, 'enc'); return enc?.attrs.type === 'msmsg' || enc?.attrs['decrypt-fail'] === 'hide'; };
    const handleMessage = async (node) => {
        try {`],
  ['    };\n    const handleCall =', '        } finally { config.finishInbound?.(node); }\n    };\n    const handleCall ='],
  ['await decrypt();', 'await decrypt();\n                msg.auditOnly = textAuditOnly(node);\n                config.retainInbound?.(msg, node);'],
  ["logger.error({ error, node: binaryNodeToString(node) }, 'error in handling message');", "if (error.code === 'INBOUND_DURABILITY') throw error;\n            logger.error({ error, node: binaryNodeToString(node) }, 'error in handling message');"],
  ['        sendMessageAck,', '        ' + MARK + ',\n        sendMessageAck,'],
];
function swap(source, pairs) {
  for (const [before, after] of pairs) {
    if (source.split(before).length !== 2) throw new Error('BAILEYS_INTAKE_HOOK: pinned receiver changed; inspect before installing');
    source = source.replace(before, after);
  }
  return source;
}
function patched(source) { return source.includes(MARK) ? source : swap(source, EDITS); }
function original(source) { return source.includes(MARK) ? swap(source, EDITS.map(([before, after]) => [after, before]).reverse()) : source; }
function patch(root = path.join(__dirname, 'node_modules/baileys')) {
  const file = path.join(root, 'lib/Socket/messages-recv.js');
  const source = fs.readFileSync(file, 'utf8');
  if (!source.includes(MARK)) fs.writeFileSync(file, patched(source));
}
function verify(root) {
  if (!fs.readFileSync(path.join(root, 'lib/Socket/messages-recv.js'), 'utf8').includes(MARK)) throw new Error('BAILEYS_INTAKE_HOOK: dependency installation did not apply the durable intake hook');
}
if (require.main === module) { if (process.argv[2] === '--verify') verify(process.argv[3]); else patch(); }
module.exports = { patch, verify, patched, original };
