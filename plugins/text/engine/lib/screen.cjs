// The owner approves on the screen they are at, with one click, the way /sign-in asks; WhatsApp is for when
// they are away. The window is opened by the engine itself, so the agent that asked cannot answer it.
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const run = promisify(execFile);
const AWAY_SECONDS = 120;
const WAIT_SECONDS = 120;
const MAC = `on run argv
  -- No default or cancel button: keystrokes meant for another window (Return, Escape) answer nothing here.
  set answer to display dialog (item 2 of argv) with title (item 1 of argv) buttons (items 3 thru -1 of argv) with icon caution giving up after ${WAIT_SECONDS}
  if gave up of answer then return ""
  return button returned of answer
end run`;

function screen({ platform = process.platform, env = process.env, execute = run } = {}) {
  const linux = platform === 'linux' && (env.DISPLAY || env.WAYLAND_DISPLAY);
  if (env.TEXT_NO_WINDOW || platform !== 'darwin' && !linux) return null;
  return {
    // macOS requires readable presence. Linux skips the window on a readable lock or two-minute idle;
    // unavailable Linux probes keep the window, with WhatsApp after its two-minute unanswered wait.
    async present() {
      if (platform === 'linux') {
        try {
          const lock = (await execute('loginctl', ['show-session', env.XDG_SESSION_ID || 'self', '-p', 'LockedHint'], { timeout: 2000 })).stdout;
          if (/^LockedHint=yes\s*$/m.test(lock)) return false;
        } catch { /* A desktop can run without logind. */ }
        try {
          const idle = (await execute('gdbus', ['call', '--session', '--dest', 'org.gnome.Mutter.IdleMonitor', '--object-path', '/org/gnome/Mutter/IdleMonitor/Core', '--method', 'org.gnome.Mutter.IdleMonitor.GetIdletime'], { timeout: 2000 })).stdout.match(/^\s*\(uint64 (\d+),\)\s*$/);
          if (idle) return Number(idle[1]) / 1000 < AWAY_SECONDS;
        } catch { /* Other desktops may expose X11 idle time instead. */ }
        if (env.DISPLAY) try {
          const idle = (await execute('xprintidle', [], { timeout: 2000 })).stdout.trim();
          if (/^\d+$/.test(idle)) return Number(idle) / 1000 < AWAY_SECONDS;
        } catch { /* Unreadable presence keeps the window-first behaviour. */ }
        return true;
      }
      try {
        const root = (await execute('ioreg', ['-n', 'Root', '-d1'], { timeout: 5000 })).stdout;
        if (/"CGSSessionScreenIsLocked"\s*=\s*Yes/.test(root)) return false;
        const idle = (await execute('ioreg', ['-c', 'IOHIDSystem', '-d4'], { timeout: 5000 })).stdout.match(/"HIDIdleTime" = (\d+)/);
        return !!idle && Number(idle[1]) / 1e9 < AWAY_SECONDS;
      } catch { return false; }
    },
    // The chosen button's label, or null when nobody answered or no window could be shown.
    async ask(title, message, buttons) {
      try {
        if (platform === 'darwin') return (await execute('osascript', ['-e', MAC, title, message, ...buttons], { timeout: (WAIT_SECONDS + 30) * 1000 })).stdout.trim() || null;
        if (buttons.length > 2) return null;
        const [no, yes] = [buttons[0], buttons.at(-1)];
        await execute('zenity', ['--question', '--title', title, '--text', message, '--ok-label', yes, '--cancel-label', no, '--timeout', String(WAIT_SECONDS)], { timeout: (WAIT_SECONDS + 30) * 1000 });
        return yes;
      } catch (e) {
        if (platform === 'linux' && e.code === 1) return buttons[0];
        return null;
      }
    },
  };
}
module.exports = { screen, WAIT_SECONDS };
