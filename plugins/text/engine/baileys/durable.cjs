const fs = require('node:fs');
const path = require('node:path');

// The pinned receiver acknowledges before upsert. Persist its envelope and decrypted content first.
function patch(root = path.join(__dirname, 'node_modules/baileys')) {
  const file = path.join(root, 'lib/Socket/messages-recv.js');
  let source = fs.readFileSync(file, 'utf8');
  if (source.includes('textDurableIntake: true')) return;
  const replace = (before, after) => {
    if (source.split(before).length !== 2) throw new Error('BAILEYS_INTAKE_HOOK: pinned receiver changed; inspect before installing');
    source = source.replace(before, after);
  };
  replace('const processNode = async (type, node, identifier, exec) => {', `const processNode = async (type, node, identifier, exec) => {
        if (type === 'message') {
            let envelope;
            try { envelope = decodeMessageNode(node, authState.creds.me.id, authState.creds.me.lid || '').fullMessage; }
            catch { envelope = { key: { id: node.attrs.id, remoteJid: node.attrs.from, participant: node.attrs.participant }, messageTimestamp: Number(node.attrs.t) }; }
            config.retainInbound?.({ ...envelope, unreadable: true, envelopeOnly: true }, node);
        }`);
  replace('const handleMessage = async (node) => {', 'const handleMessage = async (node) => {\n        try {');
  replace('    };\n    const handleCall =', '        } finally { config.finishInbound?.(node); }\n    };\n    const handleCall =');
  replace('await decrypt();', 'await decrypt();\n                config.retainInbound?.(msg);');
  replace("logger.error({ error, node: binaryNodeToString(node) }, 'error in handling message');", "if (error.code === 'INBOUND_DURABILITY') throw error;\n            logger.error({ error, node: binaryNodeToString(node) }, 'error in handling message');");
  replace('        sendMessageAck,', '        textDurableIntake: true,\n        sendMessageAck,');
  fs.writeFileSync(file, source);
}
if (require.main === module) patch();
module.exports = { patch };
