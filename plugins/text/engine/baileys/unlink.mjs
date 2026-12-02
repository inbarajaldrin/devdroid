// Logs one linked device out of WhatsApp with its own saved credentials, so it leaves the phone's Linked devices list.
// Used only for a device nothing uses any more (setup unlink-stale checks that first). A device the phone already
// removed answers 401 and counts as gone.
export async function unlink(authDirectory, deps) {
  const d = deps || { ...(await import('baileys')), pino: (await import('pino')).default };
  const { default: makeWASocket, useMultiFileAuthState, Browsers, fetchLatestBaileysVersion, pino } = d;
  const { state } = await useMultiFileAuthState(authDirectory);
  if (!state.creds.me?.id) return { status: 'not-linked' };
  let version; try { ({ version } = await fetchLatestBaileysVersion()); } catch { /* Baileys ships a default version */ }
  const sock = makeWASocket({ auth: state, version, browser: Browsers.macOS('Safari'), logger: pino({ level: 'silent' }), markOnlineOnConnect: false, syncFullHistory: false });
  const device = state.creds.me.id.split('@')[0];
  return new Promise(resolve => {
    const done = r => { clearTimeout(timer); try { sock.end(undefined); } catch { /* already closed */ } resolve({ device, ...r }); };
    const timer = setTimeout(() => done({ status: 'timeout' }), 60000);
    sock.ev.on('connection.update', async u => {
      if (u.connection === 'open') { try { await sock.logout(); done({ status: 'logged-out' }); } catch (e) { done({ status: 'error', error: String(e?.message || e).slice(0, 200) }); } }
      else if (u.connection === 'close' && u.lastDisconnect?.error?.output?.statusCode === 401) done({ status: 'already-gone' });
    });
  });
}
if (import.meta.url === `file://${process.argv[1]}`) {
  const r = await unlink(process.argv[2]); console.log(JSON.stringify(r)); process.exit(0);
}
