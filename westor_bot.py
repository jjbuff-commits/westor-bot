import os, asyncio, logging
from datetime import datetime
from dotenv import load_dotenv
import httpx

load_dotenv(dotenv_path=r"C:\westor\.env")
TOKEN         = os.environ.get("TELEGRAM_TOKEN")
ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY")
NOTION_TOKEN  = os.environ.get("NOTION_TOKEN", "")
TASKS_DB      = os.environ.get("NOTION_TASKS_DB", "")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("WESTOR")

OFFSET = 0
NOTION_H = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json"
}

# ── Notion: Tasks lesen ───────────────────────────────────────
async def get_tasks():
    if not TASKS_DB:
        return "Keine Notion DB konfiguriert."
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(
                f"https://api.notion.com/v1/databases/{TASKS_DB}/query",
                headers=NOTION_H,
                json={"page_size": 20}
            )
            pages = r.json().get("results", [])
            lines = []
            for p in pages:
                for val in p.get("properties", {}).values():
                    if val.get("type") == "title":
                        t = val.get("title", [])
                        if t:
                            lines.append(f"• {t[0]['plain_text']}")
                        break
            return "\n".join(lines) if lines else "Keine Tasks gefunden."
    except Exception as e:
        return f"Notion Fehler: {e}"

# ── Notion: Task erstellen ────────────────────────────────────
async def add_task(name):
    if not TASKS_DB:
        return False
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            await c.post(
                "https://api.notion.com/v1/pages",
                headers=NOTION_H,
                json={
                    "parent": {"database_id": TASKS_DB},
                    "properties": {
                        "Name": {"title": [{"text": {"content": name}}]}
                    }
                }
            )
        return True
    except:
        return False

# ── Claude API ────────────────────────────────────────────────
async def claude(user_text, tasks=""):
    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    system = f"""Du bist WESTOR, Business-Operator von Jean.
Datum: {now}
BMR Medical Resort: 118 Zimmer, 10.000€/Gast

OFFENE TASKS AUS NOTION:
{tasks if tasks else 'Keine Tasks geladen.'}

Regeln: Sprich Jean mit Sir an. Kurz, direkt, Deutsch. Max 250 Wörter.
Task hinzufügen: Wenn Jean sagt 'Task: [Name]' oder 'Füge Task hinzu: [Name]', 
antworte mit ADDTASK:[Name] am Anfang."""
    
    async with httpx.AsyncClient(timeout=40) as c:
        r = await c.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": ANTHROPIC_KEY,
                     "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": "claude-sonnet-4-20250514",
                  "max_tokens": 600,
                  "system": system,
                  "messages": [{"role": "user", "content": user_text}]}
        )
        return r.json()["content"][0]["text"]

# ── Telegram Helpers ──────────────────────────────────────────
async def send(chat_id, text):
    async with httpx.AsyncClient(timeout=30) as c:
        await c.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                     json={"chat_id": chat_id, "text": text})

async def get_updates():
    global OFFSET
    async with httpx.AsyncClient(timeout=35) as c:
        r = await c.get(f"https://api.telegram.org/bot{TOKEN}/getUpdates",
                        params={"offset": OFFSET, "timeout": 30})
        return r.json().get("result", [])

# ── Haupt-Loop ────────────────────────────────────────────────
async def main():
    global OFFSET
    log.info("WESTOR online — Notion verbunden, wartet auf Nachrichten...")
    while True:
        try:
            updates = await get_updates()
            for u in updates:
                OFFSET = u["update_id"] + 1
                msg    = u.get("message", {})
                chat_id = msg.get("chat", {}).get("id")
                text    = msg.get("text", "")
                if not chat_id or not text:
                    continue

                log.info(f"Nachricht: {text}")

                if text == "/start":
                    await send(chat_id,
                        "⚡ WESTOR online, Sir.\n\n"
                        "/briefing — Tagesbriefing mit Notion-Tasks\n"
                        "/tasks — Alle offenen Tasks\n"
                        "Task: [Name] — Task in Notion speichern\n"
                        "Oder schreib mir direkt.")

                elif text == "/tasks":
                    await send(chat_id, "⏳ Lade Tasks aus Notion...")
                    tasks = await get_tasks()
                    await send(chat_id, f"📋 Offene Tasks:\n\n{tasks}")

                elif text == "/briefing":
                    await send(chat_id, "⏳ WESTOR analysiert Notion...")
                    tasks = await get_tasks()
                    antwort = await claude(
                        "Erstelle mein Tagesbriefing. Top 3 Prioritäten aus den Tasks, Sofort-Aktionen, Tagesplan.",
                        tasks
                    )
                    await send(chat_id, antwort)

                elif text.lower().startswith("task:") or text.lower().startswith("füge task hinzu:"):
                    task_name = text.split(":", 1)[1].strip()
                    ok = await add_task(task_name)
                    if ok:
                        await send(chat_id, f"✅ Task gespeichert, Sir:\n'{task_name}'")
                    else:
                        await send(chat_id, "❌ Fehler beim Speichern. Notion DB ID prüfen.")

                else:
                    await send(chat_id, "⏳ WESTOR denkt...")
                    tasks = await get_tasks()
                    antwort = await claude(text, tasks)
                    # Check ob Claude einen Task hinzufügen will
                    if antwort.startswith("ADDTASK:"):
                        lines = antwort.split("\n", 1)
                        task_name = lines[0].replace("ADDTASK:", "").strip()
                        await add_task(task_name)
                        antwort = f"✅ Task '{task_name}' in Notion gespeichert.\n\n" + (lines[1] if len(lines) > 1 else "")
                    await send(chat_id, antwort)

        except Exception as e:
            log.error(f"Fehler: {e}")
            await asyncio.sleep(3)

if __name__ == "__main__":
    asyncio.run(main())
