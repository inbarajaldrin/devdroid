const threshold = config => (config.lateMessageMinutes ?? 2) * 60000;
// People read these times: the machine's own zone (or config.timeZone), with the zone named.
const time = (ms, config = {}) => new Date(ms).toLocaleString('en-US', { timeZone: config.timeZone || undefined, month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short' });
function late(config, start, end) { return Number.isFinite(start) && end - start > threshold(config); }
function inbound(config, message, deliveredAt) {
  const sent = message.timestamp * 1000;
  if (!late(config, sent, deliveredAt)) return '';
  return '[sent ' + time(sent, config) + ', reached engine ' + time(message.receivedAt, config) + ', delivered ' + time(deliveredAt, config) +
    ' (' + Math.floor((deliveredAt - sent) / 60000) + ' min late' + (message.delayReason ? '; ' + message.delayReason : '') + ')]\n';
}
function outbound(config, writtenAt, sentAt, reason) {
  return late(config, writtenAt, sentAt) ? '\n\n_written ' + time(writtenAt, config) + ', sent ' + time(sentAt, config) + (reason ? ' (' + reason + ')' : '') + '_' : '';
}
function validate(config, insist) {
  if (config.timeZone !== undefined) { let ok = false; try { new Intl.DateTimeFormat('en-US', { timeZone: config.timeZone }); ok = true; } catch {} insist(ok, 'INVALID_CONFIG', 'timeZone must be an IANA zone such as America/Phoenix'); }
  for (const key of ['lateMessageMinutes', 'unreadableGraceMs']) insist(config[key] === undefined || Number.isFinite(config[key]) && config[key] >= 0, 'INVALID_CONFIG', key + ' must be a nonnegative number');
}
module.exports = { inbound, outbound, time, validate };
