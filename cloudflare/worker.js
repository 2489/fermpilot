// The copy for visitors at Cloudflare (FC54, FC69): takes it from the Pi, which knows the key, and hands it out to anybody.
// Set up in the dashboard, docs/visitors.md. It needs two things there: the KV namespace bound as VISITORS, and the secret VISITORS_KEY.
// It never talks to the Pi, and there is no way through it to anything else.
const PATH = "/live/fermenting", KEY = "copy";
const LARGEST = 256 * 1024;              // as in fermctl/send.py
const KEEP_S = 7 * 24 * 3600;            // a Pi that has been silent that long: then there is nothing to show
const HEADERS = { "Content-Type": "application/json; charset=utf-8", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer" };
const NOTHING = '{"v":1,"made":null,"log":null}';

const say = (status, body = null, more = {}) => new Response(body, { status, headers: { ...HEADERS, "Cache-Control": "no-store", ...more } });

async function same(a, b) {              // takes as long whatever is wrong with it
  const [x, y] = await Promise.all([a, b].map(async (s) => new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))));
  let d = 0;
  for (let i = 0; i < x.length; i++) d |= x[i] ^ y[i];
  return d === 0;
}

async function take(request, env) {
  if (!env.VISITORS || !env.VISITORS_KEY) return say(503);
  if (!await same(request.headers.get("Authorization") || "", `Bearer ${env.VISITORS_KEY}`)) return say(401);     // before anything is read
  if (Number(request.headers.get("Content-Length") || 0) > LARGEST) return say(413);
  const text = await request.text();
  if (text.length > LARGEST) return say(413);
  let copy;
  try { copy = JSON.parse(text); } catch (e) { return say(400); }
  if (!copy || copy.v !== 1 || !Number.isFinite(copy.made) || typeof copy.log !== "object") return say(400);
  await env.VISITORS.put(KEY, text, { expirationTtl: KEEP_S });
  return say(204);
}

export default {
  async fetch(request, env) {
    if (new URL(request.url).pathname !== PATH) return say(404);
    if (request.method === "PUT") return take(request, env);
    if (request.method !== "GET" && request.method !== "HEAD") return say(405, null, { Allow: "GET, HEAD, PUT" });
    if (!env.VISITORS) return say(503);
    const text = (await env.VISITORS.get(KEY)) || NOTHING;
    return say(200, request.method === "HEAD" ? null : text, { "Cache-Control": "public, max-age=60" });
  },
};
