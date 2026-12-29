// The server on Pages: the same code as in the Worker. Pages serves public/ itself.
import { app } from "../../../src/app.js";

export const onRequest = ({ request, env }) => app(request, env);
