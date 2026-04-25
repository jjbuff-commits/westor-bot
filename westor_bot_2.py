import os, asyncio, logging
from datetime import datetime
from dotenv import load_dotenv
import httpx

load_dotenv(dotenv_path=r"C:\westor\.env")
TOKEN         = os.environ.get("TELEGRAM_TOKEN")
ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY")
NOTION_TOKEN  = os.environ.get("NOTION_TOKEN", "")
TASKS_DB      = os.environ.get("NOTION_TASKS_DB", "")
MEMORY_DB     = os.environ.get("NOTION_MEMORY_DB", "")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("WESTOR")

OFFSET = 0
NH = {"Authorization": f"Bearer {NOTION_TOKEN}", "Notion-Version": "2022-06-28", "Content-Type": "application/json"}


async def get_tasks():
    if not TASKS_DB: return "Keine Tasks DB."
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(f"https://api.notion.com/v1/databases/{TASKS_DB}/query", headers=NH, json={"page_size": 20})
        pages = r.json().get("results", [])
        lines = []
        for p in pages:
            for val in p.get("properties", {}).values():
                if val.get("type") == "title":
                    t = val.get("title", [])
                    if t: lines.append(f"- {t[0]['plain_text']}")
                    break
        return "\n".join(lines) if lines else "Keine Tasks."


async def add_task(name):
    async with httpx.AsyncClient(timeout=15) as c:
        await c.post("https://api.notion.com/v1/pages", headers=NH, json={"parent": {"database_id": TASKS_DB}, "properties": {"Name": {"title": [{"text": {"content": name}}]}}})


async def get_memory():
    if not MEMORY_DB: return ""
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(f"https://api.notion.com/v1/databases/{MEMORY_DB}/query", headers=NH, json={"sorts": [{"property": "Datum", "direction": "descending"}], "page_size": 10})
        pages = r.json().get("results", [])
        lines = []
        for p in pages:
            props = p.get("properties", {})
            title = props.get("Name", {}).get("title", [])
            inhalt = props.get("Inhalt", {}).get("rich_text", [])
            if title:
                n = title[0]["plain_text"]
                content = inhalt[0]["plain_text"] if inhalt else ""
                lines.append(f"[{n}] {content[:150]}")
        return "\n".join(lines) if lines else ""


async def save_memory(title, content):
    if not MEMORY_DB: return
    async with httpx.AsyncClient(timeout=15) as c:
        await c.post("https://api.notion.com/v1/pages", headers=NH, json={"parent": {"database_id": MEMORY_DB}, "properties": {"Name": {"title": [{"text": {"content": title}}]}, "Inhalt": {"rich_text": [{"text": {"content": content[:2000]}}]}, "Datum": {"date": {"start": datetime.utcnow().isoformat()}}}})


async def claude(user_text, tasks="", memory=""):
    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    system = (f"Du bist WESTOR, autonomer Business-Operator von Jean Jacques Buff.\n"
              f"Datum: {now}\nBMR Medical Resort (118 Zimmer, 10.000 EUR/Gast) + 5 weitere Firmen\n\n"
              f"GEDAECHTNIS:\n{memory if memory else 'Kein Memory.'}\n\n"
              f"OFFENE TASKS:\n{tasks if tasks else 'Keine Tasks.'}\n\n"
              f"Sprich Jean mit Sir an. Kurz, direkt, Deutsch. Max 250 Woerter.")
    async with httpx.AsyncClient(timeout=40) as c:
        r = await c.post("https://api.anthropic.com/v1/messages",
            headers={"x-api-key": ANTHROPIC_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": "claude-sonnet-4-20250514", "max_tokens": 600, "system": system, "messages": [{"role": "user", "content": user_text}]})
        return r.json()["content"][0]["text"]


async def send(cid, text):
    async with httpx.AsyncClient(timeout=30) as c:
        await c.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage", json={"chat_id": cid, "text": text})


async def get_updates():
    global OFFSET
    async with httpx.AsyncClient(timeout=35) as c:
        r = await c.get(f"https://api.telegram.org/bot{TOKEN}/getUpdates", params={"offset": OFFSET, "timeout": 30})
        return r.json().get("result", [])


async def main():
    global OFFSET
    log.info("WESTOR online — Notion + Memory aktiv!")
    while True:
        try:
            updates = await get_updates()
            for u in updates:
                OFFSET = u["update_id"] + 1
                msg = u.get("message", {})
                cid = msg.get("chat", {}).get("id")
                text = msg.get("text", "")
                if not cid or not text: continue
                log.info(f"Nachricht: {text}")
                if text == "/start":
                    await send(cid, "WESTOR online, Sir.\n\n/briefing - Tagesbriefing\n/tasks - Tasks aus Notion\n/memory - Mein Gedaechtnis\nTask: [Name] - Task speichern\nMerke: [Info] - Info merken\nOder schreib direkt.")
                elif text == "/tasks":
                    t = await get_tasks()
                    await send(cid, f"Offene Tasks, Sir:\n\n{t}")
                elif text == "/memory":
                    m = await get_memory()
                    await send(cid, f"Mein Gedaechtnis:\n\n{m}" if m else "Noch kein Memory, Sir.")
                elif text == "/briefing":
                    await send(cid, "Analysiere...")
                    tasks = await get_tasks()
                    memory = await get_memory()
                    a = await claude("Erstelle mein Tagesbriefing. Top 3 Prioritaeten, Sofort-Aktionen, Tagesplan.", tasks, memory)
                    await send(cid, a)
                    await save_memory(f"Briefing {datetime.now().strftime('%d.%m.%Y %H:%M')}", a[:500])
                elif text.lower().startswith("task:"):
                    name = text.split(":", 1)[1].strip()
                    await add_task(name)
                    await send(cid, f"Task gespeichert, Sir: '{name}'")
                elif text.lower().startswith("merke:"):
                    info = text.split(":", 1)[1].strip()
                    await save_memory(f"Info {datetime.now().strftime('%d.%m.%Y %H:%M')}", info)
                    await send(cid, f"Gemerkt, Sir: '{info}'")
                else:
                    tasks = await get_tasks()
                    memory = await get_memory()
                    a = await claude(text, tasks, memory)
                    await send(cid, a)
                    await save_memory(f"Chat {datetime.now().strftime('%d.%m.%Y %H:%M')}", f"Jean: {text[:100]} | WESTOR: {a[:300]}")
        except Exception as e:
            log.error(f"Fehler: {e}")
            await asyncio.sleep(3)

asyncio.run(main())
