// A positive non-delivery signal is required; error prose is never evidence.
function transient(error) {
  // Retried by itself: WhatsApp reconnecting, or SSH that never reached the other machine. Neither delivered anything.
  return error?.sameIdRetry === true || error?.notDelivered === true && ['WA_RECONNECTING', 'SSH_UNREACHABLE'].includes(error.code);
}
module.exports = { transient };
