"""AgentDesk core: Hindi/Hinglish/English command parsing + tools + memory.

Zero required dependencies. Known commands run instantly through local
rules. Free-form Hindi/Hinglish goes to the NVIDIA LLM brain through the
connector helper (key stays in the Secure Vault, never in this code);
any LLM failure falls back to rules. Sensitive actions always require
explicit approval in the UI and are only simulated.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import secrets
import subprocess
import threading
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import quote_plus

BASE_DIR = Path(__file__).resolve().parent
NOTES_DIR = BASE_DIR / "notes"
NVIDIA_HELPER = Path.home() / "workspace/custom-connectors/custom.nvidia/bin/chat.py"
NVIDIA_MODEL = os.environ.get("NVIDIA_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b")


def _notes_dir() -> Path:
    return Path(os.environ.get("AGENTDESK_NOTES_DIR", NOTES_DIR))


def _memory_file() -> Path:
    return Path(os.environ.get("AGENTDESK_MEMORY_FILE", BASE_DIR / "memory.json"))

KNOWN_SITES = {
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "linkedin": "https://www.linkedin.com",
    "instagram": "https://www.instagram.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "whatsapp": "https://web.whatsapp.com",
    "naukri": "https://www.naukri.com",
    "internshala": "https://internshala.com",
}

SENSITIVE_WORDS = (
    "email bhejo", "mail bhejo", "send email", "send mail", "email send",
    "delete", "hata do", "mita do", "remove file", "payment", "pay karo",
    "paise bhejo", "transfer karo",
)

# Pending sensitive actions awaiting approval: id -> dict
_pending: dict[str, dict] = {}



# ---------------------------------------------------------------- memory
_mem_lock = threading.Lock()


def load_memory() -> dict:
    try:
        data = json.loads(_memory_file().read_text(encoding="utf-8"))
    except Exception:
        data = {}
    return {"facts": data.get("facts", []), "todos": data.get("todos", []),
            "notes": data.get("notes", []), "history": data.get("history", [])}


def save_memory(mem: dict) -> None:
    f = _memory_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(mem, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(f)


def _remember(kind: str, text: str, extra: dict | None = None) -> None:
    with _mem_lock:
        mem = load_memory()
        entry = {"text": text, "at": datetime.datetime.now().isoformat(timespec="seconds")}
        if extra:
            entry.update(extra)
        mem[kind].append(entry)
        save_memory(mem)


def tool_remember(text: str) -> dict:
    text = text.strip(" :.-")
    if not text:
        return {"tool": "remember", "reply": "Kya yaad rakhun? Bolo: yaad rakho mera interview kal hai"}
    _remember("facts", text)
    return {"tool": "remember", "reply": f"Yaad rakh liya: {text}"}


def tool_add_todo(text: str) -> dict:
    text = text.strip(" :.-")
    if not text:
        return {"tool": "add_todo", "reply": "Kaunsa kaam add karun? Bolo: todo add karo resume bhejna"}
    _remember("todos", text, {"done": False})
    return {"tool": "add_todo", "reply": f"Todo add ho gaya: {text}"}


def tool_list_todos() -> dict:
    todos = load_memory()["todos"]
    if not todos:
        return {"tool": "list_todos", "todos": [], "reply": "Koi todo nahi hai. Bolo: todo add karo ..."}
    lines = [f"{i}. {'[x]' if x.get('done') else '[ ]'} {x['text']}"
             for i, x in enumerate(todos, 1)]
    return {"tool": "list_todos", "todos": todos,
            "reply": "Tumhare kaam:\n" + "\n".join(lines)}


def tool_complete_todo(index: int) -> dict:
    with _mem_lock:
        mem = load_memory()
        if not (1 <= index <= len(mem["todos"])):
            return {"tool": "complete_todo", "reply": f"Todo number {index} mila nahi."}
        mem["todos"][index - 1]["done"] = True
        save_memory(mem)
        text = mem["todos"][index - 1]["text"]
    return {"tool": "complete_todo", "reply": f"Done mark kar diya: {text}"}


def tool_recall(query: str = "") -> dict:
    mem = load_memory()
    q = query.strip().lower()
    def match(items):
        return [x for x in items if not q or q in x["text"].lower()]
    facts, todos, notes = match(mem["facts"]), match(mem["todos"]), match(mem["notes"])
    parts = []
    if facts:
        parts.append("Yaad rakha hai:\n" + "\n".join(f"• {x['text']}" for x in facts))
    if todos:
        parts.append("Kaam:\n" + "\n".join(
            f"{i}. {'[x]' if x.get('done') else '[ ]'} {x['text']}"
            for i, x in enumerate(mem["todos"], 1) if x in todos))
    if notes:
        parts.append("Notes:\n" + "\n".join(f"• {x['text']}" for x in notes))
    reply = "\n\n".join(parts) or "Abhi kuch yaad nahi hai. Bolo: yaad rakho ..."
    return {"tool": "recall", "facts": facts, "todos": todos, "notes": notes,
            "reply": reply}


# ---------------------------------------------------------------- tools
def tool_open_website(target: str) -> dict:
    target = target.strip().lower().strip(".")
    url = KNOWN_SITES.get(target)
    if not url:
        if re.match(r"^(https?://)?[\w.-]+\.[a-z]{2,}(/\S*)?$", target):
            url = target if target.startswith("http") else f"https://{target}"
        else:
            url = f"https://www.google.com/search?q={quote_plus(target)}"
    return {"tool": "open_website", "url": url,
            "reply": f"Khul raha hai: {url}"}


def tool_search(query: str) -> dict:
    query = query.strip(" :.-")
    url = f"https://www.google.com/search?q={quote_plus(query)}"
    return {"tool": "search_web", "url": url, "query": query,
            "reply": f"'{query}' search kar raha hoon."}


def tool_create_note(text: str) -> dict:
    text = text.strip(" :.-") or "Khali note"
    notes_dir = _notes_dir()
    notes_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower())[:40].strip("-") or "note"
    path = notes_dir / f"{stamp}-{slug}.md"
    path.write_text(
        f"# Note\n\n{text}\n\n_Created by AgentDesk, "
        f"{datetime.datetime.now().isoformat(timespec='seconds')}_\n",
        encoding="utf-8",
    )
    _remember("notes", text, {"file": path.name})
    try:
        shown = str(path.relative_to(BASE_DIR))
    except ValueError:
        shown = str(path)
    return {"tool": "create_note", "file": shown,
            "reply": f"Note ban gaya: {shown}"}


def tool_split_bill(total: float, people: int, tip_percent: float = 10.0) -> dict:
    people = max(1, int(people))
    grand = total * (1 + tip_percent / 100)
    return {"tool": "split_bill", "total": total, "people": people,
            "tip_percent": tip_percent, "per_person": round(grand / people, 2),
            "reply": (f"₹{total:.0f} + {tip_percent:.0f}% tip = ₹{grand:.0f}. "
                      f"{people} log, har ek ₹{grand / people:.0f} dega.")}


def tool_days_until(date_text: str) -> dict:
    target = datetime.date.fromisoformat(date_text)
    days = (target - datetime.date.today()).days
    if days > 0:
        reply = f"{date_text} mein {days} din bache hain."
    elif days == 0:
        reply = f"{date_text} aaj hi hai!"
    else:
        reply = f"{date_text} {-days} din pehle tha."
    return {"tool": "days_until", "date": date_text, "days": days, "reply": reply}


def tool_emi(principal: float, annual_rate: float, years: float) -> dict:
    r = annual_rate / 1200
    n = int(years * 12)
    emi = principal * r * (1 + r) ** n / ((1 + r) ** n - 1) if r else principal / n
    return {"tool": "emi_calculator", "principal": principal,
            "annual_rate": annual_rate, "years": years,
            "emi": round(emi, 2), "total": round(emi * n, 2),
            "reply": f"EMI ₹{emi:.0f}/mahina, {n} mahine. Kul ₹{emi * n:.0f}."}


TOOLS = [
    {"name": "open_website", "example": "YouTube kholo / open github"},
    {"name": "search_web", "example": "Python jobs search karo"},
    {"name": "create_note", "example": "Note banao: kal interview hai"},
    {"name": "split_bill", "example": "2400 ka bill 4 logo mein baanto"},
    {"name": "days_until", "example": "2027-02-19 tak kitne din"},
    {"name": "emi_calculator", "example": "EMI 500000 par 10% 5 saal"},
    {"name": "remember", "example": "Yaad rakho mera interview kal 11 baje hai"},
    {"name": "add_todo", "example": "Todo add karo resume bhejna hai"},
    {"name": "list_todos", "example": "Mere kaam dikhao"},
    {"name": "complete_todo", "example": "Todo 1 done karo"},
    {"name": "recall", "example": "Kya yaad hai tumhe"},
    {"name": "chat", "example": "Bhai remote job kaise milegi (free-form, NVIDIA brain)"},
    {"name": "sensitive_action", "example": "Email bhejo HR ko (approval lagega)"},
]


# ---------------------------------------------------------------- parsing
def _numbers(text: str) -> list[float]:
    return [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*\.?\d*", text)]


def parse_command(raw: str) -> dict:
    """Return an action dict. Sensitive actions are NOT executed here."""
    text = " ".join(raw.strip().split())
    low = text.lower()

    if not text:
        return {"tool": "none", "reply": "Kuch bolo ya type karo, bhai."}

    # Sensitive first: never run without approval.
    if any(w in low for w in SENSITIVE_WORDS):
        return {"tool": "sensitive_action", "needs_approval": True,
                "description": text,
                "reply": "Ye sensitive action hai. Pehle approval do, phir hi hoga."}

    if low in ("help", "madad", "kya kar sakte ho", "commands") or "help" == low:
        examples = "\n".join(f"• {t['example']}" for t in TOOLS)
        return {"tool": "help", "reply": f"Main ye kar sakta hoon:\n{examples}"}

    if any(w in low for w in ("namaste", "hello", "hi agent", "hey")) and len(low) < 25:
        return {"tool": "greeting",
                "reply": "Namaste Shaurya! Bolo, kya karna hai? 'YouTube kholo' ya 'note banao' try karo."}

    if any(w in low for w in ("time kya", "samay", "kitne baje", "what time")):
        now = datetime.datetime.now().strftime("%I:%M %p")
        return {"tool": "time", "reply": f"Abhi {now} baje hain."}

    # EMI before generic numbers
    if "emi" in low:
        nums = _numbers(low)
        if len(nums) >= 3:
            return tool_emi(nums[0], nums[1], nums[2])
        return {"tool": "emi_calculator",
                "reply": "EMI ke liye bolo: EMI 500000 par 10% 5 saal"}

    # Split bill
    if any(w in low for w in ("bill", "baanto", "split", "banto")):
        nums = _numbers(low)
        if len(nums) >= 2:
            tip = nums[2] if len(nums) >= 3 else 10.0
            return tool_split_bill(nums[0], int(nums[1]), tip)
        return {"tool": "split_bill",
                "reply": "Bolo: 2400 ka bill 4 logo mein baanto"}

    # Days until (ISO date)
    m = re.search(r"\d{4}-\d{2}-\d{2}", low)
    if m and any(w in low for w in ("din", "days", "tak", "until", "bache")):
        try:
            return tool_days_until(m.group(0))
        except ValueError:
            return {"tool": "days_until", "reply": "Date galat hai, YYYY-MM-DD mein do."}

    # Note
    m = re.match(r"(?:note\s+(?:banao|likho|create|bana do)|create note|likho)\s*[:\-]?\s*(.*)", low)
    if m:
        # keep original casing for note body
        body = text[m.start(1):] if m.group(1) else ""
        return tool_create_note(body)

    # Memory: remember / todo / recall (before search/open so they win)
    m = re.match(r"(?:yaad rakho|yaad rakhna|remember(?: that)?|note kar lo)\s*[:\-]?\s*(.*)", low)
    if m:
        return tool_remember(text[m.start(1):] if m.group(1) else "")
    m = re.match(r"(?:todo|kaam)\s+(?:add karo|add kar do|add|likho)\s*[:\-]?\s*(.*)", low)
    if m:
        return tool_add_todo(text[m.start(1):] if m.group(1) else "")
    m = re.match(r"(?:add todo|add task)\s*[:\-]?\s*(.*)", low)
    if m:
        return tool_add_todo(text[m.start(1):] if m.group(1) else "")
    if any(w in low for w in ("mere kaam", "todo dikhao", "todos dikhao",
                              "kaam dikhao", "list todo", "my todos")):
        return tool_list_todos()
    m = re.search(r"(?:todo|kaam)\s*(\d+)\s*(?:done|pura|complete|ho gaya)", low)
    if m:
        return tool_complete_todo(int(m.group(1)))
    m = re.match(r"(?:kya yaad hai|recall|memory dikhao|yaad dilao)\s*(.*)", low)
    if m:
        q = re.sub(r"^(tumhe|tumko|bhai)\s*", "", m.group(1).strip(" ?"))
        return tool_recall("" if q in ("", "tumhe") else q)
    if any(w in low for w in ("mere notes", "notes dikhao")):
        return tool_recall()

    # Search
    m = re.match(r"(?:search|dhundo|khojo)\s+(.+)", low)
    if m:
        return tool_search(re.sub(r"\s+(karo|kar do|please)$", "", m.group(1)))
    m = re.match(r"(.+?)\s+(?:search karo|search kar do|dhundo|google karo)$", low)
    if m:
        return tool_search(m.group(1))

    # Open website: "<site> kholo" / "open <site>" / bare known site / URL
    m = re.match(r"(?:open|kholo|launch)\s+(.+)", low)
    if m:
        return tool_open_website(re.sub(r"\s+(karo|kar do|please)$", "", m.group(1)))
    m = re.match(r"(.+?)\s+(?:kholo|khol do|open karo)$", low)
    if m:
        return tool_open_website(m.group(1))
    if low in KNOWN_SITES or re.match(r"^(https?://)?[\w.-]+\.[a-z]{2,}(/\S*)?$", low):
        return tool_open_website(low)

    # Fallback: treat as web search, say so honestly.
    result = tool_search(text)
    result["fallback"] = True
    result["reply"] = f"Samajh nahi aaya, to search kar raha hoon: '{text}'. 'help' bolo commands ke liye."
    return result


# ---------------------------------------------------------------- LLM brain
def brain_mode() -> str:
    if os.environ.get("AGENTDESK_BRAIN") == "rules":
        return "demo-rules"
    if NVIDIA_HELPER.exists():
        return "nvidia-llm+rules"
    if os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"):
        return "llm+rules"
    return "demo-rules"


def _nvidia_chat(system: str, prompt: str) -> str | None:
    """Call NVIDIA through the connector helper. Key stays in the vault."""
    if not NVIDIA_HELPER.exists():
        return None
    try:
        proc = subprocess.run(
            ["python3", str(NVIDIA_HELPER), "--stdin-json", "--json"],
            input=json.dumps({"system": system, "prompt": prompt}),
            capture_output=True, text=True,
            timeout=int(os.environ.get("AGENTDESK_LLM_TIMEOUT", "45")),
        )
        if proc.returncode != 0:
            return None
        content = (json.loads(proc.stdout).get("content") or "").strip()
        return content or None
    except Exception:
        return None


def _openai_chat(system: str, prompt: str) -> str | None:
    """Optional fallback: user's own OpenAI-compatible key from env."""
    key = os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        return None
    base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
    body = json.dumps({"model": model, "temperature": 0.2, "max_tokens": 1000,
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(
        f"{base}/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
        msg = data["choices"][0]["message"]
        return (msg.get("content") or "").strip() or None
    except Exception:
        return None


def llm_brain(text: str) -> dict | None:
    """Free-form Hindi/Hinglish intent + chat via NVIDIA. None = use rules.

    The model only *proposes* a tool + arguments as JSON; every tool runs
    locally, and sensitive actions were already gated before this is called.
    """
    if os.environ.get("AGENTDESK_BRAIN") == "rules":
        return None
    mem = load_memory()
    context = {
        "facts": [x["text"] for x in mem["facts"][-10:]],
        "open_todos": [x["text"] for x in mem["todos"] if not x.get("done")][-10:],
        "recent": [x["text"] for x in mem["history"][-6:]],
    }
    system = (
        "You are AgentDesk, Shaurya's Hindi/Hinglish voice agent. "
        "Reply with FINAL ANSWER ONLY: one JSON object, no reasoning, no markdown. "
        'Schema: {"tool":"open_website|search_web|create_note|remember|add_todo|'
        'list_todos|complete_todo|recall|split_bill|days_until|emi_calculator|chat",'
        '"arg":"main argument","numbers":[numbers in order],'
        '"reply":"short friendly Hinglish reply"}. '
        "Use chat for questions/advice/conversation and put the full helpful "
        "answer in reply (Hinglish, max 120 words). Use a tool only when the "
        "user clearly wants that action. Never claim you sent email, deleted "
        "anything, or paid money."
    )
    prompt = f"Memory context: {json.dumps(context, ensure_ascii=False)}\nUser: {text}"
    content = _nvidia_chat(system, prompt) or _openai_chat(system, prompt)
    if not content:
        return None
    try:
        intent = json.loads(re.search(r"\{.*\}", content, re.S).group(0))
    except Exception:
        # Model answered in plain text: treat as chat, it is still useful.
        return {"tool": "chat", "brain": "nvidia", "reply": content[:1500]}
    tool = intent.get("tool")
    arg = str(intent.get("arg") or "")
    nums = intent.get("numbers") or []
    reply = str(intent.get("reply") or "").strip()
    try:
        if tool == "open_website" and arg:
            result = tool_open_website(arg)
        elif tool == "search_web" and arg:
            result = tool_search(arg)
        elif tool == "create_note" and arg:
            result = tool_create_note(arg)
        elif tool == "remember" and arg:
            result = tool_remember(arg)
        elif tool == "add_todo" and arg:
            result = tool_add_todo(arg)
        elif tool == "list_todos":
            result = tool_list_todos()
        elif tool == "complete_todo" and nums:
            result = tool_complete_todo(int(nums[0]))
        elif tool == "recall":
            result = tool_recall(arg)
        elif tool == "split_bill" and len(nums) >= 2:
            result = tool_split_bill(nums[0], int(nums[1]),
                                     nums[2] if len(nums) >= 3 else 10.0)
        elif tool == "days_until" and arg:
            result = tool_days_until(arg[:10])
        elif tool == "emi_calculator" and len(nums) >= 3:
            result = tool_emi(nums[0], nums[1], nums[2])
        elif tool == "chat" and reply:
            result = {"tool": "chat", "reply": reply}
        else:
            return None
    except Exception:
        return None
    result["brain"] = "nvidia"
    if reply and tool == "chat":
        result["reply"] = reply
    return result


# Back-compat name
llm_classify = llm_brain


# ---------------------------------------------------------------- entry points
def handle_command(text: str) -> dict:
    # Sensitive check always runs locally, before any LLM call.
    low = text.lower()
    if any(w in low for w in SENSITIVE_WORDS):
        result = parse_command(text)
    elif os.environ.get("AGENTDESK_LLM_FIRST") == "1":
        result = llm_brain(text) or parse_command(text)
    else:
        # Fast path: known commands via rules instantly; free-form
        # Hindi/Hinglish (rule fallback) goes to the NVIDIA brain.
        result = parse_command(text)
        if result.pop("fallback", False):
            result = llm_brain(text) or result

    result.setdefault("needs_approval", False)
    if result.get("needs_approval"):
        approval_id = secrets.token_hex(6)
        _pending[approval_id] = {"description": result.get("description", text),
                                 "created": datetime.datetime.now().isoformat()}
        result["approval_id"] = approval_id
    result["mode"] = brain_mode()
    _remember("history", text)
    with _mem_lock:  # keep history bounded
        mem = load_memory()
        if len(mem["history"]) > 50:
            mem["history"] = mem["history"][-50:]
            save_memory(mem)
    return result


def handle_approval(approval_id: str, approved: bool) -> dict:
    pending = _pending.pop(approval_id, None)
    if not pending:
        return {"ok": False, "reply": "Ye approval expire ho gaya ya mila nahi."}
    if not approved:
        return {"ok": True, "approved": False,
                "reply": f"Cancel kar diya: {pending['description']}. Kuch nahi bheja/delete kiya."}
    # Simulated on purpose: MVP never actually sends email or deletes files.
    return {"ok": True, "approved": True, "simulated": True,
            "reply": (f"Approved (simulation): '{pending['description']}'. "
                      "MVP mein asli email/delete nahi hota — ye safety gate ka demo hai.")}
