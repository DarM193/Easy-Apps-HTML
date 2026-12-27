/* Meine Bibliothek: Abgleich über Cloudflare Workers und D1.
   Benötigt im Worker:  Binding  DB          (D1-Datenbank)
                        Secret   SCHLUESSEL  (dein Zugangsschlüssel, mindestens 16 Zeichen)
   Die Tabellen legt der Worker beim ersten Aufruf selbst an. Lizenz: MIT */
const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Headers': 'Authorization, Content-Type',
  'Access-Control-Allow-Methods': 'GET, PUT, DELETE, OPTIONS',
  'Access-Control-Max-Age': '86400'
};
const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { ...CORS, 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });
const fail = (status, fehler) => json({ fehler }, status);

let tables;
const setup = db => tables ||= db.batch([
  db.prepare('CREATE TABLE IF NOT EXISTS books (id TEXT PRIMARY KEY, t INTEGER NOT NULL, dead INTEGER NOT NULL DEFAULT 0, name TEXT, parts INTEGER, meta TEXT)'),
  db.prepare('CREATE TABLE IF NOT EXISTS parts (id TEXT NOT NULL, n INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY (id, n))'),
  db.prepare('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)')
]).catch(e => { tables = null; throw e });

async function allowed(request, key) {
  const sha = async s => new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s)));
  const [a, b] = await Promise.all([sha(request.headers.get('Authorization') || ''), sha('Bearer ' + key)]);
  let d = 0; for (let i = 0; i < a.length; i++) d |= a[i] ^ b[i];
  return d === 0;
}

export default {
  async fetch(request, env) {
    if (request.method === 'OPTIONS') return new Response(null, { headers: CORS });
    if (!env.DB) return fail(500, 'Das Binding DB fehlt.');
    if (!env.SCHLUESSEL || env.SCHLUESSEL.length < 16) return fail(500, 'Das Secret SCHLUESSEL fehlt oder ist kürzer als 16 Zeichen.');
    if (!await allowed(request, env.SCHLUESSEL)) return fail(401, 'Falscher Schlüssel.');
    try {
      await setup(env.DB);
      const url = new URL(request.url), [what, rawId, rawN] = url.pathname.split('/').filter(Boolean), m = request.method;
      const id = decodeURIComponent(rawId || ''), n = Number(rawN), db = env.DB;

      if (what === 'state' && m === 'GET') {
        const [books, days] = await db.batch([db.prepare('SELECT id, t, dead FROM books'), db.prepare("SELECT v FROM kv WHERE k = 'days'")]);
        return json({ books: books.results, days: JSON.parse(days.results[0]?.v || '{}') });
      }
      if (what === 'days' && m === 'PUT') {
        const v = JSON.stringify(await request.json()); if (v.length > 1e6) return fail(413, 'Zu groß.');
        await db.prepare("INSERT INTO kv (k, v) VALUES ('days', ?) ON CONFLICT (k) DO UPDATE SET v = excluded.v").bind(v).run();
        return json({ ok: true });
      }
      if (!id || id.length > 200) return fail(404, 'Unbekannte Adresse.');

      if (what === 'book' && m === 'GET') {
        const b = await db.prepare('SELECT t, name, parts, meta FROM books WHERE id = ? AND dead = 0').bind(id).first();
        return b ? json({ ...b, meta: JSON.parse(b.meta) }) : fail(404, 'Buch nicht gefunden.');
      }
      if (what === 'book' && m === 'PUT') {
        const b = await request.json(), meta = JSON.stringify(b.meta);
        if (!Number.isFinite(b.t) || !b.meta) return fail(400, 'Ungültige Daten.');
        if (meta.length > 1.8e6) return fail(413, 'Zu viele Notizen für einen Eintrag.');
        // Nur eine neuere Fassung überschreibt die vorhandene
        await db.prepare(`INSERT INTO books (id, t, dead, name, parts, meta) VALUES (?1, ?2, 0, ?3, ?4, ?5)
          ON CONFLICT (id) DO UPDATE SET t = excluded.t, dead = 0, name = COALESCE(excluded.name, name), parts = COALESCE(excluded.parts, parts), meta = excluded.meta
          WHERE excluded.t > books.t`).bind(id, b.t, b.name ?? null, b.parts ?? null, meta).run();
        return json({ ok: true });
      }
      if (what === 'book' && m === 'DELETE') {
        const t = Number(url.searchParams.get('t')) || Date.now();
        await db.batch([
          db.prepare('DELETE FROM parts WHERE id = ?1 AND EXISTS (SELECT 1 FROM books WHERE id = ?1 AND t <= ?2)').bind(id, t),
          db.prepare('UPDATE books SET dead = 1, t = ?2, meta = NULL, name = NULL, parts = NULL WHERE id = ?1 AND t <= ?2').bind(id, t)
        ]);
        return json({ ok: true });
      }
      if (what === 'part' && Number.isInteger(n) && n >= 0) {
        if (m === 'GET') {
          const p = await db.prepare('SELECT data FROM parts WHERE id = ? AND n = ?').bind(id, n).first();
          return p ? new Response(p.data, { headers: { ...CORS, 'Content-Type': 'text/plain', 'Cache-Control': 'no-store' } }) : fail(404, 'Teil fehlt.');
        }
        if (m === 'PUT') {
          const data = await request.text(); if (!data || data.length > 1.5e6) return fail(413, 'Teil zu groß.');
          await db.prepare('INSERT INTO parts (id, n, data) VALUES (?, ?, ?) ON CONFLICT (id, n) DO UPDATE SET data = excluded.data').bind(id, n, data).run();
          return json({ ok: true });
        }
      }
      return fail(404, 'Unbekannte Adresse.');
    } catch (e) {
      return fail(/full|size|limit/i.test(e.message) ? 507 : 500, String(e.message || e));
    }
  }
};
