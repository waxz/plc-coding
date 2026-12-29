// The users, in the storage of one Durable Object: every login and every change goes through it, one after the other.
// It counts attempts too. No method waits for anything, so nothing comes between what it reads and what it writes.
//   user:<name>  {password, expires, disabled, note, created, login?: {device, place, since, session}}
// login is the one editor where the user is logged in; session is the hash of what that editor logs out with.
export class Book {
  constructor(kv) { this.kv = kv; this.tries = new Map(); this.most = 10; }  // ctx.storage.kv
  // false: too many attempts in this minute. In memory: after a while without requests there is nothing to count anyway
  allow(keys, now = Date.now()) {
    if (this.tries.size > 10000) for (const [key, { until }] of this.tries) if (until < now) this.tries.delete(key);
    return keys.map(key => {
      const had = this.tries.get(key), tried = had && had.until > now ? had : { count: 0, until: now + 60000 };
      this.tries.set(key, tried);
      return ++tried.count <= this.most;
    }).every(Boolean);
  }
  find(name) { return this.kv.get(`user:${name}`); }
  keep(name, user) { this.kv.put(`user:${name}`, user); }

  // {since} when it is logged in now, {there} when another editor has the login, {} when the user was changed meanwhile
  login(name, { password, device, place, session }) {
    const user = this.find(name);
    if (!user || user.disabled || user.password !== password) return {};
    if (user.login && user.login.device !== device) return { there: { place: user.login.place, since: user.login.since } };
    const since = user.login?.since || Date.now();  // the same editor may ask again
    this.keep(name, { ...user, login: { device, place, since, session } });
    return { since };
  }
  // the user whose login this is, undefined when it has ended
  holder(name, session) { const user = this.find(name); return user?.login?.session === session ? user : undefined; }
  logout(name, session) {
    const user = this.holder(name, session);
    if (user) this.keep(name, { ...user, login: undefined });
  }

  // a user's own new password; false when another one was set meanwhile, or the user is blocked. A login in an editor goes on
  renew(name, old, password) {
    const user = this.find(name);
    if (!user || user.disabled || user.password !== old) return false;
    this.keep(name, { ...user, password });
    return true;
  }

  list() {  // without the hashes; the names come sorted
    return [...this.kv.list({ prefix: "user:" })].map(([key, { expires, disabled, note, created, login }]) =>
      ({ name: key.slice(5), expires, disabled, note, created, place: login?.place, since: login?.since }));
  }
  // what the administrator does: "there", "missing" or undefined when it is done
  change(action, name, { password, expires, note }) {
    const user = this.find(name);
    if (action === "add") return user ? "there" : this.keep(name, { password, expires, note, disabled: false, created: Date.now() });
    if (!user) return "missing";
    if (action === "delete") return void this.kv.delete(`user:${name}`);
    this.keep(name, { ...user, ...{ edit: { expires, note }, password: { password }, block: { disabled: true, login: undefined }, unblock: { disabled: false }, release: { login: undefined } }[action] });
  }
}
