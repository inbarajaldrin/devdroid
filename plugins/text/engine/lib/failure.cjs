// A positive non-delivery signal is required; error prose is never evidence.
function transient(error) {
  // Retried by itself: WhatsApp reconnecting, SSH that never reached the other machine, or an incoming message the
  // engine stopped on before handing it to any agent. None of them delivered anything.
  return error?.sameIdRetry === true || error?.notDelivered === true && ['WA_RECONNECTING', 'SSH_UNREACHABLE', 'INTAKE_INTERRUPTED'].includes(error.code);
}
module.exports = { transient };
