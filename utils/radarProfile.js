const topics = new Set(["ai", "dev", "web", "data", "science", "hardware", "productivity", "creative", "other"]);
const isString = (s, max) => typeof s === "string" && s.length <= max;
const isCount = n => Number.isSafeInteger(n) && n >= 0 && n <= 1e8;
const only = (value, keys) => Object.keys(value).every(key => keys.includes(key));

function parseItem(input) {
  if (!input || typeof input !== "object" || !isString(input.id, 12) || !/^\d+$/.test(input.id)
    || !isString(input.title, 320) || !input.title.trim() || !isString(input.summary, 400)
    || !isString(input.url, 550) || !topics.has(input.topic)
    || !Number.isSafeInteger(input.published) || input.published < 1 || input.published > 5e9
    || !isCount(input.points) || !isCount(input.comments)
    || typeof input.embedding !== "string" || !/^[A-Za-z0-9+/]{512}$/.test(input.embedding)) return null;
  let url;
  try {
    url = new URL(input.url);
    if (url.protocol !== "https:" || url.username || url.password || url.href.length > 550) return null;
  } catch { return null; }
  const { id, title, summary, topic, published, points, comments, embedding } = input;
  return { id, title, summary, topic, published, points, comments, embedding, url: url.href };
}

function validateChange(body) {
  if (!body || typeof body !== "object" || !isCount(body.version)) return null;
  const { type, version, value } = body;
  if (type === "reset" && only(body, ["type", "version"])) return { type, version };
  if (type === "topics" && only(body, ["type", "version", "value"]) && Array.isArray(value)
    && value.length <= topics.size && value.every(topic => topics.has(topic))) {
    return { type, version, value: [...new Set(value)] };
  }
  if (!only(body, ["type", "version", "value", "item"])) return null;
  if (!((type === "vote" && [-1, 0, 1].includes(value))
    || (type === "saved" && typeof value === "boolean"))) return null;
  const item = parseItem(body.item);
  return item ? { type, version, value, item } : null;
}

function view(doc) {
  return { version: doc && !doc.isNew ? (doc.__v ?? 0) + 1 : 0, interests: doc?.interests || [], entries: doc?.entries || [] };
}

function applyChange(profile, change) {
  const { type, value, item } = change;
  if (type === "reset") return { interests: [], entries: [] };
  if (type === "topics") return { interests: value };
  const old = profile.entries.find(s => s.id === item.id);
  const latest = { ...item, saved: !!old?.saved, vote: old?.vote || 0, [type]: value };
  const list = [latest, ...profile.entries.filter(s => s.id !== item.id)];
  if (list.filter(s => s.saved).length > 60) return null;
  let votes = 0;
  const entries = [];
  for (const entry of list) {
    const expire = entry.vote && ++votes > 80;
    if (entry.saved || (entry.vote && !expire)) {
      entries.push(expire ? { ...(entry.toObject ? entry.toObject() : entry), vote: 0 } : entry);
    }
  }
  return { entries };
}
module.exports = { view, validateChange, applyChange };
