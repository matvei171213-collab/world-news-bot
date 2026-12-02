import os, re, html, json, time, calendar
import requests
import feedparser
from deep_translator import GoogleTranslator, MyMemoryTranslator

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID   = os.environ["CHAT_ID"]

FEEDS = [
    # 🎮 Игровые новости
    "https://feeds.feedburner.com/ign/all",        # IGN
    "https://www.polygon.com/rss/index.xml",       # Polygon
    "https://www.pcgamer.com/rss/",                # PC Gamer
    "https://www.eurogamer.net/feed",              # Eurogamer
    # 📹 Ютуберы и стримеры
    "https://www.tubefilter.com/feed/",            # Tubefilter
    "https://www.dexerto.com/feed/",               # Dexerto
    # 🧱 Roblox
    "https://blog.roblox.com/feed/",               # официальный блог Roblox
]

STATE_FILE    = "posted.json"
MAX_POSTS     = 3               # максимум новостных постов за запуск
FRESH_HOURS   = 8               # окно свежести (перекрывает задержки GitHub)
SUMMARY_LEN   = 280
CAPTION_LIMIT = 1000
UA = {"User-Agent": "Mozilla/5.0 (news-bot)"}

def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text).replace("Continue reading...", "")
    return re.sub(r"\s+", " ", text).strip()

def short(text, limit):
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(".,;:") + "…"

def load_seen():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()

def save_seen(seen):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen)[-1000:], f)

def entry_id(e):
    return e.get("id") or e.get("link") or e.get("title", "")

def entry_time(e):
    t = e.get("published_parsed") or e.get("updated_parsed")
    return calendar.timegm(t) if t else None

def get_image(e):
    for th in reversed(e.get("media_thumbnail") or []):
        if th.get("url"):
            return th["url"]
    for m in e.get("media_content") or []:
        url = m.get("url", "")
        if url and (m.get("medium") == "image"
                    or str(m.get("type", "")).startswith("image")
                    or re.search(r"\.(jpe?g|png|webp)(\?|$)", url, re.I)):
            return url
    for enc in e.get("enclosures") or []:
        if str(enc.get("type", "")).startswith("image"):
            return enc.get("href") or enc.get("url")
    body = e.get("summary", "") or ""
    for c in e.get("content") or []:
        body += c.get("value", "") or ""
    m = re.search(r'<img[^>]+src=[\'"]([^\'"]+)', body)
    return m.group(1) if m else None

def to_ru(text):
    if not text:
        return ""
    for tr in (GoogleTranslator(source="en", target="ru"),
               MyMemoryTranslator(source="en-GB", target="ru-RU")):
        try:
            res = tr.translate(text)
            if res:
                return res
        except Exception:
            continue
    return ""

def build_post(en_title, en_sum, ru_title, ru_sum, link):
    en = "🇬🇧 EN: " + en_title + ("\n" + en_sum if en_sum else "")
    ru = ("🇷🇺 RU: " + ru_title + ("\n" + ru_sum if ru_sum else "")) if ru_title else ""
    text = en + ("\n\n" + ru if ru else "") + "\n\n🔗 " + link
    if len(text) > CAPTION_LIMIT:
        text = "🇬🇧 EN: " + en_title + ("\n\n🇷🇺 RU: " + ru_title if ru_title else "") + "\n\n🔗 " + link
    return text

def tg_call(method, data=None, files=None):
    r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
                      data=data, files=files, timeout=40)
    return r.json()

def publish(text, image_url):
    if image_url:
        try:
            img = requests.get(image_url, headers=UA, timeout=25)
            if img.status_code == 200 and img.content:
                res = tg_call("sendPhoto",
                              data={"chat_id": CHAT_ID, "caption": text},
                              files={"photo": ("news.jpg", img.content)})
                if res.get("ok"):
                    return True
                print("sendPhoto error:", res)
        except Exception as ex:
            print("image error:", ex)
    res = tg_call("sendMessage", data={"chat_id": CHAT_ID, "text": text})
    if not res.get("ok"):
        print("sendMessage error:", res)
    return bool(res.get("ok"))

def send_text(text):
    # Telegram: максимум 4096 символов на сообщение — длинные режем на части
    ok = True
    for i in range(0, len(text), 4000):
        res = tg_call("sendMessage", data={"chat_id": CHAT_ID, "text": text[i:i+4000]})
        ok = ok and bool(res.get("ok"))
        if not res.get("ok"):
            print("sendMessage error:", res)
    return ok

def manual_post(text, image_url):
    text = text.replace("\\n", "\n")   # \n в поле ввода -> настоящий перенос строки
    if image_url:
        try:
            img = requests.get(image_url, headers=UA, timeout=25)
            if img.status_code == 200 and img.content:
                if len(text) <= CAPTION_LIMIT:
                    res = tg_call("sendPhoto",
                                  data={"chat_id": CHAT_ID, "caption": text},
                                  files={"photo": ("img.jpg", img.content)})
                    if res.get("ok"):
                        return True
                    print("sendPhoto error:", res)
                else:
                    res = tg_call("sendPhoto", data={"chat_id": CHAT_ID},
                                  files={"photo": ("img.jpg", img.content)})
                    if res.get("ok"):
                        return send_text(text)
        except Exception as ex:
            print("image error:", ex)
    return send_text(text)

def main():
    # Ручной режим: если задано MESSAGE — отправляем его и выходим
    msg = os.environ.get("MESSAGE", "").strip()
    if msg:
        ok = manual_post(msg, os.environ.get("IMAGE_URL", "").strip())
        print("MANUAL POST:", "OK" if ok else "FAIL")
        return

    # Обычный новостной режим
    seen = load_seen()
    now = time.time()
    fresh = []
    for url in FEEDS:
        try:
            r = requests.get(url, headers=UA, timeout=25)
            feed = feedparser.parse(r.content)
            for e in feed.entries:
                uid, ts = entry_id(e), entry_time(e)
                if not uid or uid in seen or ts is None:
                    continue
                if now - ts > FRESH_HOURS * 3600:
                    continue
                fresh.append((ts, uid, e))
        except Exception as ex:
            print("feed error:", url, ex)

    fresh.sort(key=lambda x: x[0])
    for _, uid, _ in fresh:
        seen.add(uid)
    to_post = fresh[-MAX_POSTS:]

    for ts, uid, e in to_post:
        title   = short(clean(e.get("title", "")), 250)
        summary = short(clean(e.get("summary", "")), SUMMARY_LEN)
        link    = e.get("link", "")
        image   = get_image(e)
        text = build_post(title, summary, to_ru(title), to_ru(summary), link)
        if publish(text, image):
            print("POSTED:", title)
        time.sleep(3)

    save_seen(seen)
    print(f"done: {len(to_post)} posted, {len(fresh)} fresh seen")

if __name__ == "__main__":
    main()
