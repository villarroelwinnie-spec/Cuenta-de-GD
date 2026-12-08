"""
GD -> Discord (Valen Server)
Revisa cada X minutos tus niveles y tus posts (comentarios de perfil) de Geometry Dash
y publica los nuevos en tu servidor de Discord mediante un webhook.

Sin dependencias: solo Python 3.
Uso:
    python gd_discord.py            -> corre en bucle
    python gd_discord.py --once     -> revisa una vez y termina
    python gd_discord.py --test     -> manda tu último nivel y último post a Discord (prueba)
"""
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG_FILE = BASE / "config.json"
STATE_FILE = BASE / "state.json"

GD_SERVER = "https://www.boomlings.com/database/"
SECRET = "Wmfd2893gb7"

DIFFICULTIES = {0: "N/A", 10: "Easy", 20: "Normal", 30: "Hard", 40: "Harder", 50: "Insane"}
DEMONS = {3: "Easy Demon", 4: "Medium Demon", 0: "Hard Demon", 5: "Insane Demon", 6: "Extreme Demon"}
LENGTHS = {0: "Tiny", 1: "Short", 2: "Medium", 3: "Long", 4: "XL", 5: "Platformer"}


# ---------------------------------------------------------------- GD servers
def gd_post(endpoint, data):
    data = {"gameVersion": "22", "binaryVersion": "42", "secret": SECRET, **data}
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(GD_SERVER + endpoint, data=body, headers={"User-Agent": ""})
    with urllib.request.urlopen(req, timeout=20) as r:
        text = r.read().decode("utf-8", errors="replace")
    if text.strip().startswith("-"):
        return None  # GD devuelve "-1" cuando no hay resultados / error
    return text


def parse_kv(s, sep=":"):
    parts = s.split(sep)
    return {parts[i]: parts[i + 1] for i in range(0, len(parts) - 1, 2)}


def b64(s):
    try:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode("utf-8", errors="replace")
    except Exception:
        return s


def boomlings_get_user(username):
    text = gd_post("getGJUsers20.php", {"str": username})
    if not text:
        raise SystemExit(f"No encontré la cuenta de GD '{username}'.")
    u = parse_kv(text.split("#")[0].split("|")[0])
    return {"name": u.get("1"), "player_id": u.get("2"), "account_id": u.get("16")}


def boomlings_get_levels(player_id, pages=3):
    """Lee tus niveles (10 por página). Con 3 páginas vigila tus 30 niveles más recientes."""
    raws = []
    for page in range(pages):
        text = gd_post("getGJLevels21.php", {"type": "5", "str": player_id, "page": str(page)})
        if not text:
            break
        chunk = text.split("#")[0].split("|")
        raws += chunk
        if len(chunk) < 10:
            break
        time.sleep(1)
    levels = []
    for raw in raws:
        l = parse_kv(raw)
        if "1" not in l:
            continue
        stars = int(l.get("18", "0") or 0)
        if l.get("25") == "1":
            diff = "Auto"
        elif l.get("17") == "1":
            diff = DEMONS.get(int(l.get("43", "0") or 0), "Demon")
        else:
            diff = DIFFICULTIES.get(int(l.get("9", "0") or 0), "N/A")
        slug = "unrated" if diff == "N/A" else diff.lower()
        if slug.endswith(" demon"):
            slug = "demon-" + slug.split()[0]
        if slug == "demon":
            slug = "demon-hard"
        epic = int(l.get("42", "0") or 0)
        rating = {1: "epic", 2: "legendary", 3: "mythic"}.get(epic) or ("featured" if int(l.get("19", "0") or 0) > 0 else ("rated" if stars else ""))
        levels.append({
            "id": l["1"],
            "name": l.get("2", "?"),
            "description": b64(l.get("3", "")),
            "downloads": l.get("10", "0"),
            "likes": l.get("14", "0"),
            "stars": l.get("18", "0"),
            "length": LENGTHS.get(int(l.get("15", "0") or 0), "?"),
            "difficulty": diff,
            "slug": slug,
            "rating": rating,
        })
    return levels


def boomlings_get_posts(account_id):
    text = gd_post("getGJAccountComments20.php", {"accountID": account_id, "page": "0"})
    if not text:
        return []
    posts = []
    for raw in text.split("#")[0].split("|"):
        c = parse_kv(raw, "~")
        if "6" not in c:
            continue
        posts.append({"id": c["6"], "text": b64(c.get("2", "")), "likes": c.get("4", "0"), "age": c.get("9", "")})
    return posts


# ---------------------------------------------------------------- GDBrowser (respaldo)
# Los servidores de GD bloquean a GitHub (403). GDBrowser consulta GD desde su propio
# servidor y devuelve los mismos datos, así que se usa cuando GD no responde.
GDBROWSER = "https://gdbrowser.com/api/"


def gdb_get(path):
    req = urllib.request.Request(GDBROWSER + path, headers={"User-Agent": "GD-Discord-Notifier/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8", errors="replace"))
    return None if data == -1 else data


def gdb_get_user(username):
    u = gdb_get("profile/" + urllib.parse.quote(username))
    if not u:
        raise SystemExit(f"No encontré la cuenta de GD '{username}'.")
    return {"name": u["username"], "player_id": str(u["playerID"]), "account_id": str(u["accountID"])}


def gdb_get_levels(player_id, pages=3):
    levels = []
    for page in range(pages):
        chunk = gdb_get(f"search/{player_id}?user&page={page}")
        if not isinstance(chunk, list) or not chunk:
            break
        for l in chunk:
            diff = l.get("difficulty", "N/A")
            slug = "unrated" if diff in ("N/A", "Unrated") else diff.lower()
            if slug.endswith(" demon"):
                slug = "demon-" + slug.split()[0]
            if slug == "demon":
                slug = "demon-hard"
            stars = int(l.get("stars", 0) or 0)
            rating = ("mythic" if l.get("mythic") else "legendary" if l.get("legendary")
                      else "epic" if l.get("epicValue") or l.get("epic") else "featured" if l.get("featured")
                      else "rated" if stars else "")
            length = l.get("length", "?")
            levels.append({
                "id": str(l["id"]),
                "name": l.get("name", "?"),
                "description": l.get("description", "") if l.get("description") != "(No description provided)" else "",
                "downloads": str(l.get("downloads", 0)),
                "likes": str(l.get("likes", 0)),
                "stars": str(stars),
                "length": "Platformer" if length == "Plat" else length,
                "difficulty": diff,
                "slug": slug,
                "rating": rating,
            })
        if len(chunk) < 10:
            break
        time.sleep(1)
    return levels


def gdb_get_posts(account_id):
    data = gdb_get(f"comments/{account_id}?type=profile")
    if not isinstance(data, list):
        return []
    return [{"id": str(c["ID"]), "text": c.get("content", ""), "likes": str(c.get("likes", 0)), "age": c.get("date", "")}
            for c in data]


# ---------------------------------------------------------------- elegir fuente
_use_gdbrowser = False


def _with_fallback(direct, backup, *args):
    global _use_gdbrowser
    if not _use_gdbrowser:
        try:
            return direct(*args)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as e:
            print(f"Servidores de GD no disponibles ({e}); uso GDBrowser.")
            _use_gdbrowser = True
    return backup(*args)


def get_user(username):
    return _with_fallback(boomlings_get_user, gdb_get_user, username)


def get_levels(player_id, pages=3):
    return _with_fallback(boomlings_get_levels, gdb_get_levels, player_id, pages)


def get_posts(account_id):
    return _with_fallback(boomlings_get_posts, gdb_get_posts, account_id)


# ---------------------------------------------------------------- Discord
def send_discord(webhook, payload):
    req = urllib.request.Request(
        webhook,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "GD-Discord-Notifier/1.0"},
    )
    for _ in range(3):
        try:
            urllib.request.urlopen(req, timeout=20)
            return
        except urllib.error.HTTPError as e:
            if e.code == 429:  # rate limit
                time.sleep(float(json.loads(e.read() or b"{}").get("retry_after", 2)))
                continue
            raise


# Emojis por defecto (Unicode). Se sustituyen por los emojis de GD de tu servidor
# si los pones en config.json -> "emojis": {"star": "<:star:123...>", ...}
DEFAULT_EMOJIS = {"star": "⭐", "download": "⬇️", "like": "👍", "length": "⏱️", "id": "🆔"}
UNICODE_FALLBACK = {"star": "⭐", "fire": "🔥", "eyes": "👀", "diamond": "💎", "tools": "🛠️", "moon": "🌙", "like": "👍"}
RATING_TEXT = {"rated": "Rated", "featured": "Featured", "epic": "Epic", "legendary": "Legendary", "mythic": "Mythic"}
RATING_COLOR = {"": 0x95A5A6, "rated": 0xF1C40F, "featured": 0xF1C40F, "epic": 0xE67E22, "legendary": 0x9B59B6, "mythic": 0xE91E63}


def emo(cfg, key):
    return cfg.get("emojis", {}).get(key) or DEFAULT_EMOJIS.get(key, "")


def gd_emojis(text, cfg):
    """Convierte :mediumdemon:, :star:, etc. en los emojis de GD subidos a tu servidor."""
    emojis = {**UNICODE_FALLBACK, **{k: v for k, v in cfg.get("emojis", {}).items() if v}}
    return re.sub(r":([A-Za-z0-9_]+):", lambda m: emojis.get(m.group(1).lower(), m.group(0)), text)


def ping(cfg, message):
    role = str(cfg.get("ping_role_id", "")).strip()
    content = (f"<@&{role}> " if role else "") + gd_emojis(message, cfg)
    return content.strip(), {"parse": [], "roles": [role] if role else []}


def level_embed(user, lvl, cfg):
    desc = gd_emojis(lvl["description"], cfg) or "*Sin descripción*"
    content, mentions = ping(cfg, cfg.get("level_message", ""))
    icon = lvl["slug"] + (f"-{lvl['rating']}" if lvl["rating"] not in ("", "rated") else "")
    diff = f"{emo(cfg, lvl['slug'])} {lvl['difficulty']}".strip()
    if lvl["rating"]:
        diff += f" • {emo(cfg, lvl['rating'])} {RATING_TEXT[lvl['rating']]}".replace("  ", " ")
    return {
        "content": content,
        "allowed_mentions": mentions,
        "embeds": [{
            "title": f"Nuevo nivel: {lvl['name']}",
            "url": f"https://gdbrowser.com/{lvl['id']}",
            "description": desc[:1000],
            "color": RATING_COLOR.get(lvl["rating"], 0x2ECC71),
            "thumbnail": {"url": f"https://gdbrowser.com/assets/difficulties/{icon}.png"},
            "fields": [
                {"name": f"{emo(cfg, 'id')} ID", "value": f"`{lvl['id']}`", "inline": True},
                {"name": "Dificultad", "value": diff, "inline": True},
                {"name": f"{emo(cfg, 'length')} Duración", "value": lvl["length"], "inline": True},
                {"name": f"{emo(cfg, 'star')} Estrellas", "value": lvl["stars"], "inline": True},
                {"name": f"{emo(cfg, 'download')} Descargas", "value": lvl["downloads"], "inline": True},
                {"name": f"{emo(cfg, 'like')} Likes", "value": lvl["likes"], "inline": True},
            ],
            "author": {"name": user["name"], "url": f"https://gdbrowser.com/u/{user['account_id']}"},
            "footer": {"text": "Geometry Dash • Valen Server"},
        }],
    }


RATING_RANK = {"": 0, "rated": 1, "featured": 2, "epic": 3, "legendary": 4, "mythic": 5}


def rate_key(lvl):
    return f"{lvl['stars']}|{lvl['rating']}"


def got_rated(old_key, lvl):
    """True si el nivel acaba de recibir rate o subió de categoría (Featured -> Epic, etc.)."""
    old_stars, _, old_rating = old_key.partition("|")
    if int(lvl["stars"]) > 0 and int(old_stars or 0) == 0:
        return True
    return RATING_RANK.get(lvl["rating"], 0) > RATING_RANK.get(old_rating, 0)


def rate_embed(user, lvl, cfg):
    msg = cfg.get("rate_message", "¡{name} recibió rate!").replace("{name}", lvl["name"])
    payload = level_embed(user, lvl, {**cfg, "level_message": msg})
    e = payload["embeds"][0]
    label = RATING_TEXT.get(lvl["rating"], "Rated")
    e["title"] = f"¡Nivel rateado! {lvl['name']}"
    e["description"] = f"**{lvl['name']}** ahora es **{label}** con **{lvl['stars']}** {emo(cfg, 'star')}"
    return payload


def post_embed(user, post, cfg):
    content, mentions = ping(cfg, cfg.get("post_message", ""))
    return {
        "content": content,
        "allowed_mentions": mentions,
        "embeds": [{
            "title": "Nuevo post en el perfil",
            "url": f"https://gdbrowser.com/u/{user['account_id']}",
            "description": gd_emojis(post["text"], cfg)[:2000] or "*vacío*",
            "color": 0x3498DB,
            "fields": [{"name": f"{emo(cfg, 'like')} Likes", "value": post["likes"], "inline": True}],
            "author": {"name": user["name"], "url": f"https://gdbrowser.com/u/{user['account_id']}"},
            "footer": {"text": "Geometry Dash • Valen Server"},
        }],
    }


# ---------------------------------------------------------------- YouTube (solo posts de comunidad)
YT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
    "Accept-Language": "es-419,es;q=0.9",
    "Cookie": "CONSENT=YES+1; SOCS=CAI",
}


def _runs_text(obj):
    if not obj:
        return ""
    if "simpleText" in obj:
        return obj["simpleText"]
    return "".join(r.get("text", "") for r in obj.get("runs", []))


def _find(o, key):
    if isinstance(o, dict):
        if key in o:
            yield o[key]
        for v in o.values():
            yield from _find(v, key)
    elif isinstance(o, list):
        for v in o:
            yield from _find(v, key)


def get_yt_posts(channel_id):
    req = urllib.request.Request(f"https://www.youtube.com/channel/{channel_id}/posts", headers=YT_HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        html = r.read().decode("utf-8", errors="replace")
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        raise RuntimeError("YouTube no devolvió la página de posts")
    posts, seen = [], set()
    for p in _find(json.loads(m.group(1)), "backstagePostRenderer"):
        pid = p.get("postId")
        if not pid or pid in seen:
            continue
        seen.add(pid)
        att = p.get("backstageAttachment") or {}
        image = video = None
        poll = []
        img = att.get("backstageImageRenderer") or next(iter(_find(att, "backstageImageRenderer")), None)
        if img:
            image = img["image"]["thumbnails"][-1]["url"].split("=")[0] + "=s1200"
        if "videoRenderer" in att and att["videoRenderer"].get("videoId"):
            video = att["videoRenderer"]["videoId"]
            image = image or f"https://i.ytimg.com/vi/{video}/hqdefault.jpg"
        if "pollRenderer" in att:
            poll = [_runs_text(c.get("text")) for c in att["pollRenderer"].get("choices", [])]
        posts.append({
            "id": pid,
            "text": _runs_text(p.get("contentText")),
            "author": _runs_text(p.get("authorText")),
            "time": _runs_text(p.get("publishedTimeText")),
            "likes": _runs_text(p.get("voteCount")) or "0",
            "image": image,
            "video": video,
            "poll": poll,
        })
    return posts


def yt_embed(post, cfg):
    content, mentions = ping(cfg, cfg.get("youtube_message", ""))
    text = post["text"] or ""
    if post["poll"]:
        text += "\n\n**Encuesta:**\n" + "\n".join(f"▫️ {c}" for c in post["poll"])
    if post["video"]:
        text += f"\n\n▶️ https://youtu.be/{post['video']}"
    e = {
        "title": "Nuevo post en YouTube",
        "url": f"https://www.youtube.com/post/{post['id']}",
        "description": text[:4000] or "*sin texto*",
        "color": 0xFF0000,
        "author": {"name": post["author"] or "YouTube", "url": f"https://www.youtube.com/channel/{cfg['youtube_channel_id']}"},
        "footer": {"text": "YouTube • Valen Server"},
    }
    if post["image"]:
        e["image"] = {"url": post["image"]}
    return {"content": content, "allowed_mentions": mentions, "embeds": [e]}


def yt_webhook(cfg):
    return cfg.get("youtube_webhook") or cfg.get("posts_webhook") or cfg["levels_webhook"]


def check_youtube(cfg, state, test=False):
    channel = cfg.get("youtube_channel_id")
    if not channel:
        return
    try:
        posts = get_yt_posts(channel)
    except Exception as e:
        print("YouTube no disponible (reintento en el próximo ciclo):", e)
        return
    if test:
        if posts:
            send_discord(yt_webhook(cfg), yt_embed(posts[0], cfg))
        print(f"Prueba de YouTube enviada ({len(posts)} posts encontrados).")
        return
    if not posts:
        return
    if "yt_posts" not in state:
        # Primera vez: memoriza los posts que ya existen sin publicarlos.
        state["yt_posts"] = sorted(p["id"] for p in posts)
        print(f"YouTube: memorizados {len(posts)} posts existentes.")
        return
    seen = set(state["yt_posts"])
    for post in reversed([p for p in posts if p["id"] not in seen]):
        send_discord(yt_webhook(cfg), yt_embed(post, cfg))
        print(f"Publicado post de YouTube: {post['text'][:50]}")
    state["yt_posts"] = sorted(seen | {p["id"] for p in posts})


# ---------------------------------------------------------------- main
def load_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def check(cfg, state, test=False):
    user = get_user(cfg["gd_username"])
    levels = get_levels(user["player_id"], int(cfg.get("level_pages", 3)))
    posts = get_posts(user["account_id"])
    first_run = not state.get("initialized")

    if test == "rate":
        rated = [l for l in levels if int(l["stars"]) > 0]
        if rated:
            send_discord(cfg.get("rates_webhook") or cfg["levels_webhook"], rate_embed(user, rated[0], cfg))
        print(f"Prueba de rate enviada ({rated[0]['name'] if rated else 'ningún nivel rateado'}).")
        return
    if test:
        if levels:
            send_discord(cfg["levels_webhook"], level_embed(user, levels[0], cfg))
        if posts:
            send_discord(cfg.get("posts_webhook") or cfg["levels_webhook"], post_embed(user, posts[0], cfg))
        print(f"Prueba enviada ({len(levels)} niveles, {len(posts)} posts encontrados).")
        check_youtube(cfg, state, test=True)
        return

    seen_l, seen_p = set(state.get("levels", [])), set(state.get("posts", []))
    newest_seen = max((int(i) for i in seen_l), default=0)
    # Solo cuenta como "nuevo" un nivel con ID mayor que el último visto (los niveles viejos de otras páginas no).
    new_l = [l for l in levels if l["id"] not in seen_l and int(l["id"]) > newest_seen]
    new_p = [p for p in posts if p["id"] not in seen_p]

    if first_run:
        # La primera vez solo memoriza lo que ya existe, para no spamear el canal.
        print(f"Primera ejecución: memorizados {len(levels)} niveles y {len(posts)} posts de {user['name']}.")
    else:
        for lvl in reversed(new_l):
            send_discord(cfg["levels_webhook"], level_embed(user, lvl, cfg))
            print(f"Publicado nivel: {lvl['name']} ({lvl['id']})")
        for post in reversed(new_p):
            send_discord(cfg.get("posts_webhook") or cfg["levels_webhook"], post_embed(user, post, cfg))
            print(f"Publicado post: {post['text'][:50]}")

    # Rates: compara estrellas/categoría con lo que había la última vez.
    ratings = state.get("ratings", {})
    for lvl in levels:
        old = ratings.get(lvl["id"])
        if old is not None and lvl["id"] in seen_l and got_rated(old, lvl):
            send_discord(cfg.get("rates_webhook") or cfg["levels_webhook"], rate_embed(user, lvl, cfg))
            print(f"Publicado rate: {lvl['name']} ({lvl['stars']}⭐ {lvl['rating']})")
        ratings[lvl["id"]] = rate_key(lvl)
    state["ratings"] = ratings

    check_youtube(cfg, state)

    state["levels"] = sorted(seen_l | {l["id"] for l in levels})
    state["posts"] = sorted(seen_p | {p["id"] for p in posts})
    state["initialized"] = True
    # Cambia una vez al mes para que GitHub vea actividad y no pause la tarea programada.
    state["keepalive"] = time.strftime("%Y-%m")
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def main():
    cfg = load_json(CONFIG_FILE, {})
    # En la nube (GitHub Actions) los datos secretos llegan como variables de entorno.
    for key, env in (("gd_username", "GD_USERNAME"), ("levels_webhook", "LEVELS_WEBHOOK"), ("posts_webhook", "POSTS_WEBHOOK"), ("rates_webhook", "RATES_WEBHOOK"), ("youtube_webhook", "YOUTUBE_WEBHOOK")):
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    if not cfg or "PEGA_AQUI" in cfg.get("levels_webhook", "PEGA_AQUI"):
        raise SystemExit("Edita config.json: pon tu usuario de GD y el link del webhook de Discord.")
    state = load_json(STATE_FILE, {})

    if "--test-rate" in sys.argv:
        return check(cfg, state, test="rate")
    if "--test" in sys.argv:
        return check(cfg, state, test=True)
    if "--once" in sys.argv:
        return check(cfg, state)

    interval = max(60, int(cfg.get("check_every_minutes", 5) * 60))
    print(f"Vigilando la cuenta '{cfg['gd_username']}' cada {interval // 60} min. Ctrl+C para parar.")
    while True:
        try:
            check(cfg, state)
        except Exception as e:
            print("Error (reintento en el próximo ciclo):", e)
        time.sleep(interval)


if __name__ == "__main__":
    main()
