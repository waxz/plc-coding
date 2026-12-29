// The Worker: the whole server, and the Durable Object with the users, which the server on Pages uses too.
import { DurableObject } from "cloudflare:workers";
import { app } from "./app.js";
import { Book } from "./users.js";

export default { fetch: app };  // the pages in public/ are served before it is asked

export class Users extends DurableObject {
  constructor(ctx, env) { super(ctx, env); this.book = new Book(ctx.storage.kv); }
  act(what, ...given) { return this.book[what](...given); }
}
