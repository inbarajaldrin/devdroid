// The body of sign-in's GNOME Shell extension. desktop.mjs wraps it in the module format of the running shell
// (GNOME 40-44 or 45 and newer) when setup installs it; nothing here imports or exports.
//
// Chrome raises and focuses its window whenever DevTools presses the pointer in a page, and no GNOME setting
// stops that for one application. Sign-in's login browsers carry the window class devdroid-signin. When one of
// their windows takes focus from another window and the person did not click it, the guard lowers it and gives
// focus straight back. The shell's own activations (Alt+Tab, the overview, the dash) and the person's clicks
// are let through, and sign-in brings a login's window forward over D-Bus when the person must act.
const GUARD_CLASS = 'devdroid-signin';
const GUARD_NAME = 'org.devdroid.FocusGuard';
const GUARD_PATH = '/org/devdroid/FocusGuard';
const GUARD_VERSION = 1;
const GUARD_INTERFACE = `<node>
  <interface name="org.devdroid.FocusGuard">
    <method name="Allow"><arg type="u" name="ms" direction="in"/></method>
    <method name="Present"><arg type="b" name="presented" direction="out"/></method>
    <method name="PresentWindow"><arg type="u" name="pid" direction="in"/><arg type="s" name="title" direction="in"/><arg type="b" name="presented" direction="out"/></method>
    <property name="Version" type="u" access="read"/>
  </interface>
</node>`;

class FocusGuard {
  constructor(gi) { this.gi = gi; }

  enable() {
    const { Gio, Meta, Shell, shell } = this.gi, guard = this;
    this.last = shell.display.focus_window; this.allowUntil = 0; this.refused = null; this.pending = 0; this.restore = [];
    this.focusSignal = shell.display.connect('notify::focus-window', () => this.focusChanged());
    // Chrome un-minimizes a minimized window as it takes focus; such a window is minimized again.
    this.unminimized = null;
    this.minimizeSignal = shell.window_manager.connect('unminimize', (wm, actor) => {
      const w = actor.get_meta_window();
      if (this.ours(w) && !this.clicked() && this.gi.GLib.get_monotonic_time() > this.allowUntil) this.unminimized = w;
    });
    // Activations the shell makes from its own code (Alt+Tab, overview, dash, Main.activateWindow) go through
    // these methods; a client asking for focus does not.
    const wrap = (proto, name, ours) => {
      const original = proto && proto[name];
      if (typeof original !== 'function') return;
      proto[name] = function (...args) { if (ours(this, args)) guard.allow(1000); return original.apply(this, args); };
      this.restore.push(() => { proto[name] = original; });
    };
    for (const name of ['activate', 'activate_with_workspace']) wrap(Meta.Window.prototype, name, w => guard.ours(w));
    for (const name of ['activate', 'activate_full', 'activate_window'])
      wrap(Shell.App.prototype, name, (app, args) => args[0] && typeof args[0].get_wm_class === 'function' ? guard.ours(args[0]) : app.get_windows().some(w => guard.ours(w)));
    this.dbus = Gio.DBusExportedObject.wrapJSObject(GUARD_INTERFACE, this);
    this.dbus.export(Gio.DBus.session, GUARD_PATH);
    this.nameId = Gio.bus_own_name_on_connection(Gio.DBus.session, GUARD_NAME, Gio.BusNameOwnerFlags.NONE, null, null);
  }

  disable() {
    const { Gio, GLib, shell } = this.gi;
    if (this.focusSignal) shell.display.disconnect(this.focusSignal);
    if (this.minimizeSignal) shell.window_manager.disconnect(this.minimizeSignal);
    if (this.pending) GLib.source_remove(this.pending);
    for (const undo of (this.restore || []).reverse()) undo();
    if (this.nameId) Gio.bus_unown_name(this.nameId);
    if (this.dbus) this.dbus.unexport();
    this.focusSignal = 0; this.minimizeSignal = 0; this.unminimized = null; this.pending = 0; this.restore = []; this.nameId = 0; this.dbus = null; this.last = null; this.refused = null;
  }

  ours(w) {
    if (!w) return false;
    try { return w.get_wm_class() === GUARD_CLASS || w.get_wm_class_instance() === GUARD_CLASS; } catch { return false; }
  }
  alive(w) {
    try { return !!w && !!w.get_compositor_private(); } catch { return false; }
  }
  clicked() {
    const { Clutter, shell } = this.gi, [, , mods] = shell.get_pointer();
    return (mods & (Clutter.ModifierType.BUTTON1_MASK | Clutter.ModifierType.BUTTON2_MASK | Clutter.ModifierType.BUTTON3_MASK)) !== 0;
  }
  allow(ms) { this.allowUntil = Math.max(this.allowUntil, this.gi.GLib.get_monotonic_time() + ms * 1000); }

  focusChanged() {
    const { GLib, shell } = this.gi;
    const w = shell.display.focus_window, prev = this.last, click = this.clicked();
    // A login window's own popups (a bubble, a dialog) may take focus from it and give it back.
    const family = prev && w && (prev.is_ancestor_of_transient(w) || w.is_ancestor_of_transient(prev));
    if (this.ours(w) && prev && prev !== w && !family && !click && GLib.get_monotonic_time() > this.allowUntil && this.alive(prev)) {
      this.refused = w;
      if (this.pending) GLib.source_remove(this.pending);
      this.pending = GLib.idle_add(GLib.PRIORITY_HIGH, () => {
        this.pending = 0;
        if (this.alive(w) && this.unminimized === w) w.minimize();
        else if (this.alive(w)) w.lower();
        this.unminimized = null;
        if (this.alive(prev)) prev.activate(shell.get_current_time());
        return GLib.SOURCE_REMOVE;
      });
      return;
    }
    if (w) this.last = w;
  }

  windows() {
    const { Meta, shell } = this.gi;
    return shell.get_window_actors().map(a => a.get_meta_window()).filter(w => this.ours(w) && w.get_window_type() === Meta.WindowType.NORMAL);
  }
  present(w) {
    if (!w) return false;
    const { Main, shell } = this.gi;
    this.allow(1000);
    if (w.minimized) w.unminimize();
    Main.activateWindow(w, shell.get_current_time());
    return true;
  }

  // D-Bus: let sign-in's windows take focus for a moment, or bring one forward.
  Allow(ms) { this.allow(Math.min(ms, 60000)); }
  Present() {
    const recent = this.alive(this.refused) ? this.refused : this.windows().sort((a, b) => b.get_user_time() - a.get_user_time())[0];
    return this.present(recent);
  }
  // That login's browser process, preferring the window whose title starts with the person's tab title.
  PresentWindow(pid, title) {
    let best = null, score = -1;
    for (const w of this.windows()) {
      if (w.get_pid() !== pid) continue;
      const s = (title && String(w.get_title() || '').startsWith(title) ? 2 : 0) + (w === this.refused ? 1 : 0);
      if (s > score || s === score && w.get_user_time() > best.get_user_time()) { best = w; score = s; }
    }
    return this.present(best);
  }
  get Version() { return GUARD_VERSION; }
}
