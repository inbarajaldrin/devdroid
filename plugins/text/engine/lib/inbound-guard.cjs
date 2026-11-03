const bareNumber = (value) => String(value || '').split('@')[0].split(':')[0].replace(/\D/g, '');

function createInboundGuard(ownNumbers = new Set()) {
  const daemonSends = new Set();
  return {
    noteDaemonSend(id) {
      if (id) daemonSends.add(id);
      if (daemonSends.size > 600) for (const key of daemonSends) { daemonSends.delete(key); if (daemonSends.size <= 500) break; }
    },
    consumeDaemonSend(id) {
      if (!id || !daemonSends.has(id)) return false;
      daemonSends.delete(id);
      return true;
    },
    isOwn(message, chat) {
      if (message?.key?.fromMe) return true;
      const sender = message?.key?.participant || chat || '';
      const number = bareNumber(sender);
      return !!number && ownNumbers.has(number);
    },
  };
}

module.exports = { createInboundGuard, bareNumber };
