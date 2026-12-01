const threshold = config => (config.lateMessageMinutes ?? 2) * 60000;
const time = ms => new Date(ms).toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
function late(config, start, end) { return Number.isFinite(start) && end - start > threshold(config); }
function inbound(config, message, deliveredAt) {
  const sent = message.timestamp * 1000;
  if (!late(config, sent, deliveredAt)) return '';
  return '[sent ' + time(sent) + ', reached engine ' + time(message.receivedAt) + ', delivered ' + time(deliveredAt) +
    ' (' + Math.floor((deliveredAt - sent) / 60000) + ' min late' + (message.delayReason ? '; ' + message.delayReason : '') + ')]\n';
}
function outbound(config, writtenAt, sentAt, reason) {
  return late(config, writtenAt, sentAt) ? '\n\n_written ' + time(writtenAt) + ', sent ' + time(sentAt) + (reason ? ' (' + reason + ')' : '') + '_' : '';
}
function validate(config, insist) {
  for (const key of ['lateMessageMinutes', 'unreadableGraceMs']) insist(config[key] === undefined || Number.isFinite(config[key]) && config[key] >= 0, 'INVALID_CONFIG', key + ' must be a nonnegative number');
}
module.exports = { inbound, outbound, time, validate };
