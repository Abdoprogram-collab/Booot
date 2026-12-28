#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import asyncio, csv, html, io, json, logging, os, secrets, sqlite3, string, sys, threading, time
from datetime import datetime, timedelta
from pathlib import Path

import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (Application, CommandHandler, CallbackQueryHandler,
                          MessageHandler, filters, ContextTypes)

# ==================== الإعدادات ====================
BOT_TOKEN       = os.getenv("BOT_TOKEN", "9052387133:AAHBbMdFcKzB8bQ5NjW6V-hBPDJwjOZeuhw")
OWNER_ID        = 5816094514
OWNER_USERNAME  = "@Abdokhalil09"
OWNER_WHATSAPP  = "+201287058193"
CHANNEL_URL     = "https://t.me/botqureo"
CHANNEL_NAME    = "حل منصه كيريو و الثقافه الماليه"
GROUP_URL       = "https://t.me/Qureobot01group"
CHANNEL_USERNAME = "@botqureo"
GROUP_USERNAME   = "@Qureobot01group"
ADMIN_IDS       = [5816094514]

FREE_CHANCES           = 1
DEFAULT_PLATFORM_LIMIT = 1

BASE_DIR = Path(__file__).resolve().parent
DB_PATH  = str(BASE_DIR / "qureo_bot.db")
TIMEOUT  = 69

SPEED = {"factor": 5.0}

# ==================== البروكسي المصري ====================
PROXIES = [
    "http://156.200.110.114:1981",
    "http://41.178.6.36:3130",
    "http://45.240.232.61:8080",
    "http://84.36.141.180:1976",
    "http://197.44.1.1:8080",
]

logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)
log = logging.getLogger("qureo")

# ==================== أدوات مساعدة ====================
def safe_json(r):
    try: return r.json()
    except Exception: return None

def pause(base: float):
    try: time.sleep(max(0.0, base) / max(SPEED["factor"], 0.1))
    except Exception: pass

def bar(pct: int) -> str:
    pct = max(0, min(100, int(pct)))
    filled = pct // 10
    return "█" * filled + "░" * (10 - filled)

def pick_proxy(session, label=""):
    """يجرب البروكسيات المخزنة في القائمة ويرجع أول واحد شغال"""
    for p in PROXIES:
        try:
            test = session.get("https://api.ipify.org",
                               proxies={"http": p, "https": p}, timeout=8)
            if test.status_code == 200:
                session.proxies = {"http": p, "https": p}
                print(f"✅ {label} proxy: {p}", flush=True)
                return p
        except Exception:
            continue
    print(f"⚠️ {label}: مفيش بروكسي شغال", flush=True)
    return None

class ProgressState:
    def __init__(self, label: str, code: str):
        self.label = label
        self.code = code
        self.total = 0
        self.done = 0
        self.current = ""
        self.activities = []
        self.lock = threading.Lock()

    def set_total(self, n):
        with self.lock: self.total = max(0, int(n))

    def start_item(self, name):
        with self.lock: self.current = name

    def finish_item(self, name, status="PERFECT"):
        with self.lock:
            self.done += 1
            self.activities.append((name, status))
            self.current = ""

    def render(self):
        with self.lock:
            pct = int(self.done * 100 / self.total) if self.total else 0
            acts = self.activities[-6:]
            lines = [
                f"⏳ جاري الحل ({self.label})...",
                "━━━━━━━━━━━━━━━━━━━━",
                f"👤 كود: {self.code}",
                f"📊 التقدم: [{bar(pct)}] {pct}%",
                f"🎯 العنصر: {self.current or '...'}",
                "━━━━━━━━━━━━━━━━━━━━",
                "📝 آخر النشاطات:",
            ]
            if acts:
                for n, s in acts: lines.append(f"• ✅ {n} ({s})")
            else: lines.append("• ⏳ في الانتظار...")
            return "\n".join(lines)

    def render_final(self):
        with self.lock:
            acts = self.activities[-20:]
            lines = [
                f"🎉 تم إنهاء {self.label}",
                "━━━━━━━━━━━━━━━━━━━━",
                f"👤 كود: {self.code}",
                f"📸 أرسل صورة النتيجة لـ {OWNER_USERNAME}",
                "━━━━━━━━━━━━━━━━━━━━",
                "📝 ملخص النشاط:",
            ]
            if acts:
                for n, s in acts: lines.append(f"• ✅ {n} ({s})")
            else: lines.append("• لا أنشطة.")
            return "\n".join(lines)

# ==================== قاعدة البيانات ====================
def _conn():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.execute("PRAGMA journal_mode=WAL;")
    c.row_factory = sqlite3.Row
    return c

def init_db():
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            grade TEXT, track TEXT, platform_limit INTEGER DEFAULT 1,
            chances INTEGER DEFAULT 1, is_banned INTEGER DEFAULT 0,
            vip_until TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, last_seen TEXT);
        CREATE TABLE IF NOT EXISTS usage(
            user_id INTEGER, kind TEXT, used INTEGER DEFAULT 0, PRIMARY KEY(user_id, kind));
        CREATE TABLE IF NOT EXISTS codes(
            code TEXT PRIMARY KEY, kind TEXT, max_uses INTEGER DEFAULT 1,
            used INTEGER DEFAULT 0, created_by INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS admins(user_id INTEGER PRIMARY KEY);
        """)
    with _conn() as c:
        c.execute("INSERT OR IGNORE INTO admins(user_id) VALUES(?)", (OWNER_ID,))

def touch(uid):
    with _conn() as c: c.execute("UPDATE users SET last_seen=? WHERE user_id=?",
                                 (datetime.now().isoformat(timespec="seconds"), uid))

def ensure_user(uid, username=None, first_name=None):
    with _conn() as c:
        c.execute(
            "INSERT INTO users(user_id,username,first_name,platform_limit,chances,last_seen) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name, last_seen=excluded.last_seen",
            (uid, username, first_name, DEFAULT_PLATFORM_LIMIT, FREE_CHANCES,
             datetime.now().isoformat(timespec="seconds")))
    return get_user(uid)

def get_user(uid):
    with _conn() as c:
        r = c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
    return dict(r) if r else None

def all_users():
    with _conn() as c: return [dict(x) for x in c.execute("SELECT * FROM users ORDER BY created_at DESC")]

def set_grade(uid, grade, track=None):
    with _conn() as c: c.execute("UPDATE users SET grade=?, track=? WHERE user_id=?", (grade, track, uid))

def set_ban(uid, b=True):
    with _conn() as c: c.execute("UPDATE users SET is_banned=? WHERE user_id=?", (1 if b else 0, uid))

def set_platform_limit(uid, n):
    with _conn() as c: c.execute("UPDATE users SET platform_limit=? WHERE user_id=?", (max(1, n), uid))

def set_chances(uid, n):
    with _conn() as c: c.execute("UPDATE users SET chances=? WHERE user_id=?", (max(0, n), uid))

def add_chances(uid, n):
    with _conn() as c: c.execute("UPDATE users SET chances=chances+? WHERE user_id=?", (n, uid))

def set_vip(uid, until: str):
    with _conn() as c: c.execute("UPDATE users SET vip_until=? WHERE user_id=?", (until, uid))

def is_vip(uid) -> bool:
    u = get_user(uid)
    if not u or not u.get("vip_until"): return False
    if u["vip_until"] == "perm": return True
    try: return datetime.fromisoformat(u["vip_until"]) > datetime.now()
    except Exception: return False

def get_used(uid, kind):
    with _conn() as c:
        r = c.execute("SELECT used FROM usage WHERE user_id=? AND kind=?", (uid, kind)).fetchone()
    return r["used"] if r else 0

def inc_used(uid, kind, n=1):
    with _conn() as c:
        c.execute("INSERT INTO usage(user_id,kind,used) VALUES(?,?,?) "
                  "ON CONFLICT(user_id,kind) DO UPDATE SET used=used+excluded.used", (uid, kind, n))

def reset_usage(uid):
    with _conn() as c: c.execute("DELETE FROM usage WHERE user_id=?", (uid,))

def create_code(kind, max_uses=1, created_by=None):
    a = string.ascii_uppercase + string.digits
    code = "QUR-" + "".join(secrets.choice(a) for _ in range(10))
    with _conn() as c: c.execute("INSERT INTO codes(code,kind,max_uses,used,created_by) VALUES(?,?,?,0,?)",
                                 (code, kind, max_uses, created_by))
    return code

def redeem_code(uid, code):
    code = code.strip().upper()
    with _conn() as c:
        r = c.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
        if not r: return False, "❌ الكود غير موجود."
        if r["used"] >= r["max_uses"]: return False, "❌ انتهت صلاحية الكود أو استُنفد."
        c.execute("UPDATE codes SET used=used+1 WHERE code=?", (code,))
        k = r["kind"]
        if k == "bundle":
            c.execute("UPDATE users SET platform_limit=3, chances=chances+3 WHERE user_id=?", (uid,))
        elif k == "free":
            c.execute("UPDATE users SET chances=chances+1 WHERE user_id=?", (uid,))
        elif k == "vip7":
            until = (datetime.now() + timedelta(days=7)).isoformat(timespec="seconds")
            c.execute("UPDATE users SET vip_until=? WHERE user_id=?", (until, uid))
        elif k == "vip30":
            until = (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds")
            c.execute("UPDATE users SET vip_until=? WHERE user_id=?", (until, uid))
        elif k == "vipperm":
            c.execute("UPDATE users SET vip_until='perm' WHERE user_id=?", (uid,))
        else:
            c.execute("UPDATE users SET chances=chances+1 WHERE user_id=?", (uid,))
    return True, f"✅ تم تفعيل الكود ({k})"

def list_codes():
    with _conn() as c: return [dict(x) for x in c.execute("SELECT * FROM codes ORDER BY created_at DESC LIMIT 40")]

def add_log(text):
    with _conn() as c: c.execute("INSERT INTO logs(text) VALUES(?)", (text,))
    log.info(text)

def get_logs(n=20):
    with _conn() as c: return [dict(x) for x in c.execute("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (n,))]

def get_user_logs(n=20):
    with _conn() as c: return [dict(x) for x in c.execute("SELECT * FROM logs WHERE text LIKE 'USER %' ORDER BY id DESC LIMIT ?", (n,))]

def get_setting(k, default=None):
    with _conn() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
    return r["value"] if r else default

def set_setting(k, v):
    with _conn() as c: c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))

def db_admins():
    with _conn() as c: return [r["user_id"] for r in c.execute("SELECT user_id FROM admins")]

def add_admin(uid):
    with _conn() as c: c.execute("INSERT OR IGNORE INTO admins(user_id) VALUES(?)", (uid,))

def stats():
    users = all_users()
    return {"users": len(users), "banned": sum(1 for u in users if u["is_banned"]),
            "vip": sum(1 for u in users if u["vip_until"]), "codes": len(list_codes())}

def user_ids():
    with _conn() as c: return [r["user_id"] for r in c.execute("SELECT user_id FROM users WHERE is_banned=0")]

# ==================== إعدادات البروكسي (من الأدمن) ====================
def get_saved_proxy():
    return get_setting("proxy", "")

def set_saved_proxy(proxy_url):
    set_setting("proxy", proxy_url or "")

# ==================== Qureo API ====================
class QureoClient:
    BASE = "https://me-tp.qureo.education/api/study"
    LOGIN = "https://me-portal.qureo.education/oauth2/password-login"
    USERINFO = "https://me-portal.qureo.education/oauth2/userinfo"
    TP_HOME = "https://me-tp.qureo.education/"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36",
            "Content-Type": "application/json",
            "origin": "https://me-portal.qureo.education",
            "referer": "https://me-portal.qureo.education/login",
            "accept-language": "en-US,en;q=0.9,ar;q=0.8"
        })
        saved = get_saved_proxy()
        if saved:
            self.session.proxies = {"http": saved, "https": saved}
            print(f"✅ Using saved proxy: {saved}", flush=True)
        else:
            pick_proxy(self.session, "Qureo")
        self.userinfo = {}
        self.courses = []

    def login(self, student_id, password):
        r = self.session.post(self.LOGIN, data=json.dumps({"student_id": student_id, "password": password}),
                              allow_redirects=True, timeout=TIMEOUT)
        if r.status_code not in (200, 302):
            raise RuntimeError(f"فشل تسجيل الدخول ({r.status_code})")
        u = self.session.get(self.USERINFO, timeout=TIMEOUT)
        self.userinfo = safe_json(u) or {}
        if not self.userinfo.get("id"):
            raise RuntimeError("بيانات الطالب غير صحيحة.")
        raw = self.userinfo.get("available_courses") or []
        self.courses = [c for c in raw if "trial" not in (c.get("course_code") or "").lower()
                        and "trial" not in (c.get("content_id") or "").lower()] or raw
        return self.userinfo

    def find_course(self, kind):
        for c in self.courses:
            t = f"{c.get('course_code','')} {c.get('content_id','')}".lower()
            if kind == "javascript" and ("javascript" in t or ("java" in t and "python" not in t)): return c
            if kind == "python" and "python" in t: return c
        return None

    def _select_course(self, content_id):
        self.session.headers.update({"referer": self.TP_HOME})
        self.session.cookies.set("student_selected_content_id", content_id, domain="me-tp.qureo.education")
        self.session.get(f"{self.TP_HOME}?content_id={content_id}", allow_redirects=False, timeout=TIMEOUT)
        self.session.get(f"{self.BASE}/students/me", allow_redirects=True, timeout=TIMEOUT)

    def _get_section_id(self, content_id):
        data = safe_json(self.session.get(f"{self.BASE}/courses/{content_id}", timeout=TIMEOUT)) or {}
        basic = data.get("basic_section")
        if isinstance(basic, dict) and basic.get("id") is not None: return basic["id"]
        sections = data.get("sections")
        if isinstance(sections, list) and sections and isinstance(sections[0], dict):
            if sections[0].get("id") is not None: return sections[0]["id"]
        return 5 if content_id == "javascript_ar" else None

    def _get_test_result(self, cid, is_review):
        path = "review/result" if is_review else "test/result"
        data = safe_json(self.session.get(f"{self.BASE}/students/chapters/{cid}/{path}", timeout=TIMEOUT))
        if isinstance(data, dict) and "result" in data: return data["result"]
        return data or {}

    def _extract_answers(self, result):
        answers = {}
        for c in result.get("choice_results", []):
            correct = next((ch["choice"]["id"] for ch in c.get("choices", []) if ch.get("correct")), None)
            if correct: answers[c["question_id"]] = ("choice", correct)
        for d in result.get("description_results", []):
            if d.get("model_answer"): answers[d["question_id"]] = ("desc", d["model_answer"])
        return answers

    def _solve_try_talk(self, talk, default_lang):
        talk_type = talk.get("type", "try")
        body = talk.get("body") or {}
        codes = body.get("codes", [])
        if not codes: return
        code = next((c for c in codes if c.get("editable")), codes[0])
        editor_type = body.get("editor_type", "code")
        lang = code.get("lang") or default_lang
        url = f"{self.BASE}/students/lecture-talks/{talk['id']}"
        if editor_type == "demo":
            self.session.put(url, json={"value": {f"{talk_type}_demo": {"lang": lang, "answer": code.get("code") or ""}}}, timeout=TIMEOUT)
            return
        if editor_type in ("part", "line"):
            placeholders = code.get("placeholders") or []
            if not placeholders: return
            partial = [{"name": p.get("name", ""), "code": p.get("model_answer", "")} for p in placeholders]
            r = self.session.put(url, json={"value": {f"{talk_type}_partial": {"lang": lang, "answers": partial}}}, timeout=TIMEOUT)
            if r.status_code != 200:
                values = [p.get("model_answer", "") for p in placeholders]
                self.session.put(url, json={"value": {talk_type: {"lang": lang, "answer": json.dumps({"parts": values})}}}, timeout=TIMEOUT)
            return
        answer = code.get("model_answer") or ""
        if answer: self.session.put(url, json={"value": {talk_type: {"lang": lang, "answer": answer}}}, timeout=TIMEOUT)

    def _solve_talk(self, talk, default_lang):
        ttype = talk.get("type")
        body = talk.get("body") or {}
        url = f"{self.BASE}/students/lecture-talks/{talk['id']}"
        if ttype in ("choice_question", "choice_survey"):
            choices = body.get("choices", [])
            if choices: self.session.put(url, json={"value": {ttype: {"value": choices[0]["value"]}}}, timeout=TIMEOUT)
        elif ttype == "puzzle":
            model = body.get("model_answer") or [c.get("id", "") for c in (body.get("cards") or []) if isinstance(c, dict) and c.get("id")]
            if model: self.session.put(url, json={"value": {"puzzle": {"answer": model}}}, timeout=TIMEOUT)
        elif ttype in ("try", "try_large"): self._solve_try_talk(talk, default_lang)

    def _solve_lectures(self, lectures, default_lang):
        for lec in lectures:
            lid = lec["id"]
            self.session.put(f"{self.BASE}/students/lectures/{lid}", timeout=TIMEOUT)
            lec_data = safe_json(self.session.get(f"{self.BASE}/lectures/{lid}", timeout=TIMEOUT)) or {}
            for talk in lec_data.get("talks", []): self._solve_talk(talk, default_lang)
            self.session.put(f"{self.BASE}/students/lectures/{lid}/complete", timeout=TIMEOUT)
            pause(0.05)

    def _answer_question(self, qid, typ, val, is_review):
        path = "review-questions" if is_review else "test-questions"
        if typ == "choice": self.session.put(f"{self.BASE}/students/{path}/{qid}/answer/choice", json={"choice_id": val}, timeout=TIMEOUT)
        else: self.session.put(f"{self.BASE}/students/{path}/{qid}/answer/description", json={"answer_code": val}, timeout=TIMEOUT)

    def _fill_dummy(self, questions, is_review, default_lang):
        for q in questions:
            if not isinstance(q, dict) or "question" not in q: continue
            qid = q["question"]["id"]
            choices = q.get("choices")
            if choices: self._answer_question(qid, "choice", choices[0]["id"], is_review)
            elif q.get("descriptions") is not None:
                descs = q.get("descriptions") or []
                editable = next((d for d in descs if isinstance(d, dict) and d.get("editable")), descs[0] if descs else {})
                lang = (editable.get("lang") if isinstance(editable, dict) else None) or default_lang
                dummy = "print()" if "python" in lang.lower() else "console.log();"
                self._answer_question(qid, "desc", dummy, is_review)

    def _submit_answers(self, questions, answers, is_review):
        for q in questions:
            if not isinstance(q, dict) or "question" not in q: continue
            qid = q["question"]["id"]
            if qid in answers:
                typ, val = answers[qid]
                self._answer_question(qid, typ, val, is_review)

    def _solve_chapter(self, cid, is_review, default_lang):
        ch = safe_json(self.session.get(f"{self.BASE}/chapters/{cid}", timeout=TIMEOUT)) or {}
        if not ch: return
        lectures = sorted(ch.get("lectures", []), key=lambda x: x["seq"])
        total = (ch.get("chapter") or {}).get("question_count", 0)
        state = safe_json(self.session.get(f"{self.BASE}/students/chapters/{cid}/test", timeout=TIMEOUT)) or {}
        result = self._get_test_result(cid, is_review)
        correct = result.get("correct_count", 0) or 0
        if not state.get("work_in_process") and state.get("visible_result") and correct >= total: return
        self._solve_lectures(lectures, default_lang)
        if total == 0 or correct >= total: return
        self.session.put(f"{self.BASE}/students/chapters/{cid}/test", timeout=TIMEOUT)
        pause(0.3)
        questions = safe_json(self.session.get(f"{self.BASE}/chapters/{cid}/test", timeout=TIMEOUT))
        if not isinstance(questions, list) or not questions: return
        answers = self._extract_answers(result)
        if len(answers) < len(questions):
            self._fill_dummy(questions, is_review, default_lang)
            pause(1.2)
            result = self._get_test_result(cid, is_review)
            correct = result.get("correct_count", 0) or 0
            answers = self._extract_answers(result)
            if correct >= total: return
            self.session.put(f"{self.BASE}/students/chapters/{cid}/test", timeout=TIMEOUT)
            pause(0.5)
            questions = safe_json(self.session.get(f"{self.BASE}/chapters/{cid}/test", timeout=TIMEOUT))
            if not isinstance(questions, list) or not questions: return
        self._submit_answers(questions, answers, is_review)
        pause(1.2)
        result = self._get_test_result(cid, is_review)
        correct = result.get("correct_count", 0) or 0
        if 0 < correct < total:
            answers = self._extract_answers(result)
            if len(answers) >= total:
                self.session.put(f"{self.BASE}/students/chapters/{cid}/test", timeout=TIMEOUT)
                pause(0.5)
                questions = safe_json(self.session.get(f"{self.BASE}/chapters/{cid}/test", timeout=TIMEOUT))
                if isinstance(questions, list) and questions:
                    self._submit_answers(questions, answers, is_review)
                    pause(1.2)

# ==================== SPX API ====================
class SPXClient:
    BASE = "https://egy.app.spx-learning-square.com/api/v1"
    ORIGIN = "https://egy.app.spx-learning-square.com"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:159.0) Gecko/20100101 Firefox/159.0",
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Origin": self.ORIGIN,
            "Referer": f"{self.ORIGIN}/login",
            "Accept-Language": "en-US,en;q=0.9,ar;q=0.8"
        })
        saved = get_saved_proxy()
        if saved:
            self.session.proxies = {"http": saved, "https": saved}
            print(f"✅ Using saved proxy: {saved}", flush=True)
        else:
            pick_proxy(self.session, "SPX")
        self.subjects = []

    def login(self, login_id, password):
        r = self.session.post(f"{self.BASE}/auth/login", json={"login_id": login_id, "password": password}, timeout=TIMEOUT)
        body = safe_json(r) or {}
        if r.status_code != 200 or not body.get("success"):
            raise RuntimeError(f"فشل الدخول (SPX {r.status_code})")
        me = safe_json(self.session.get(f"{self.BASE}/auth/me", timeout=TIMEOUT)) or {}
        userinfo = me.get("data") or body.get("data") or {}
        if not userinfo.get("id"): raise RuntimeError("ملف الطالب غير متاح.")
        raw = (safe_json(self.session.get(f"{self.BASE}/subjects", timeout=TIMEOUT)) or {}).get("data") or []
        self.subjects = [s for s in raw if s.get("kind") != "game" and (s.get("total_items") or 0) > 0] or \
                        [s for s in raw if s.get("kind") != "game"]
        return userinfo

    def _get_curriculum(self, subject_id):
        data = (safe_json(self.session.get(f"{self.BASE}/subjects/{subject_id}/curriculum", timeout=TIMEOUT)) or {}).get("data")
        return data if isinstance(data, list) else []

    def _solve_chapter(self, subject_id, chapter_id):
        r = self.session.get(f"{self.BASE}/chapters/{chapter_id}/blocks", timeout=TIMEOUT)
        if r.status_code != 200: return False
        data = (safe_json(r) or {}).get("data") or {}
        info = data.get("chapter") or {}
        if info.get("is_completed"): return True
        cleared = set(info.get("cleared_block_ids") or [])
        blocks = [b for b in (data.get("blocks") or []) if b.get("type") == "question" and b.get("id") not in cleared]
        for number, block in enumerate(blocks, 1):
            for opt in (block.get("options") or []):
                ans = self.session.post(f"{self.BASE}/chapters/{chapter_id}/answer",
                                        json={"block_id": block["id"], "selected_option_id": opt["id"], "hint_used": 0},
                                        timeout=TIMEOUT)
                d = (safe_json(ans) or {}).get("data") or {}
                if ans.status_code == 200 and d.get("is_correct"): break
                pause(0.03)
        comp = self.session.post(f"{self.BASE}/chapters/{chapter_id}/complete", json={}, timeout=TIMEOUT)
        if comp.status_code == 200 and (safe_json(comp) or {}).get("success"):
            self.session.post(f"{self.BASE}/subjects/{subject_id}/achievements/unlock", json={}, timeout=TIMEOUT)
            return True
        return False

    def _complete_review(self, review_id):
        self.session.get(f"{self.BASE}/reviews/{review_id}/items", timeout=TIMEOUT)
        r = self.session.post(f"{self.BASE}/reviews/{review_id}/complete", json={}, timeout=TIMEOUT)
        return r.status_code == 200 and bool((safe_json(r) or {}).get("success"))

    def _solve_test(self, test_id):
        known, wrong, best = {}, {}, False
        for _ in range(1, 11):
            start = self.session.post(f"{self.BASE}/tests/{test_id}/start", json={}, timeout=TIMEOUT)
            if start.status_code != 200: return best
            data = (safe_json(start) or {}).get("data") or {}
            tqs = data.get("test_questions") or []
            opts_map = data.get("options") or {}
            if not tqs: return False
            chosen = {}
            for tq in tqs:
                tq_id = tq["id"]
                q_id = str(tq["question_id"])
                opts = opts_map.get(q_id) or []
                if not opts: continue
                if q_id in known: sel = known[q_id]
                else:
                    bad = wrong.get(q_id, set())
                    sel = next((o["id"] for o in opts if o["id"] not in bad), opts[0]["id"])
                chosen[tq_id] = (q_id, sel)
                self.session.put(f"{self.BASE}/tests/{test_id}/questions/{tq_id}/answer",
                                 json={"selected_option_id": sel}, timeout=TIMEOUT)
            sub = self.session.post(f"{self.BASE}/tests/{test_id}/submit", json={}, timeout=TIMEOUT)
            sb = safe_json(sub) or {}
            if sub.status_code != 200 or not sb.get("success"): return best
            sd = sb.get("data") or {}
            resp = sd.get("response") or {}
            score = resp.get("total_score", 0) or 0
            if resp.get("passed"): best = True
            for qr in sd.get("question_responses") or []:
                tq_id = qr.get("test_question_id")
                if tq_id not in chosen: continue
                q_id, opt_id = chosen[tq_id]
                if qr.get("correct_option_id") is not None: known[q_id] = qr["correct_option_id"]
                elif qr.get("is_correct"): known[q_id] = opt_id
                else: wrong.setdefault(q_id, set()).add(opt_id)
            if score >= 100: return True
            pause(0.3)
        return best

# ==================== دوال الحل ====================
KIND_LABEL = {"javascript": "جافا سكريبت", "python": "بايثون", "spx": "الثقافة المالية"}

def run_qureo(student_id, password, kind, max_chapters, state: ProgressState):
    client = QureoClient()
    client.login(student_id, password)
    course = client.find_course(kind)
    if not course: raise RuntimeError(f"لم يتم العثور على مادة {KIND_LABEL.get(kind, kind)}.")
    cid = course["content_id"]
    lang = "python" if kind == "python" else "javascript"
    client._select_course(cid)
    section_id = client._get_section_id(cid)
    if section_id is None: raise RuntimeError("لم يتم العثور على قسم.")
    chapters = (safe_json(client.session.get(f"{client.BASE}/sections/{section_id}", timeout=TIMEOUT)) or {}).get("chapters", [])
    if not chapters: raise RuntimeError("لا توجد فصول.")
    chapters.sort(key=lambda c: c.get("seq", 0))
    limit = min(len(chapters), max_chapters) if max_chapters is not None else len(chapters)
    state.set_total(limit)
    done = 0
    for idx, ch in enumerate(chapters, 1):
        if done >= limit: break
        is_review = ch.get("test_type", "review") == "review"
        chap_name = (ch.get("chapter") or {}).get("name") or f"فصل {idx}"
        state.start_item(chap_name)
        client._solve_chapter(ch["id"], is_review, lang)
        done += 1
        state.finish_item(chap_name, "PERFECT")
        pause(0.1)
    return done

def run_spx(student_id, password, max_items, state: ProgressState):
    client = SPXClient()
    client.login(student_id, password)
    if not client.subjects: raise RuntimeError("لا توجد مواد.")
    total_items = sum((s.get("total_items") or 0) for s in client.subjects)
    limit = min(total_items, max_items) if max_items is not None else total_items
    state.set_total(limit)
    done = 0
    for sub in client.subjects:
        sid = sub["id"]
        while done < limit:
            curr = client._get_curriculum(sid)
            if not curr: break
            nxt = None
            for unit in curr:
                for item in unit.get("items") or []:
                    if item.get("is_unlocked") and not item.get("is_completed"):
                        nxt = item; break
                if nxt: break
            if not nxt: break
            t = nxt.get("item_type")
            name = nxt.get("name") or f"عنصر {done + 1}"
            state.start_item(name)
            if t == "chapter": ok = client._solve_chapter(sid, nxt["id"])
            elif t == "review": ok = client._complete_review(nxt["id"])
            elif t == "test": ok = client._solve_test(nxt["id"])
            else: break
            if not ok: break
            done += 1
            state.finish_item(name, "PERFECT")
            pause(0.1)
        if done >= limit: break
    return done

# ==================== صلاحيات ====================
def is_admin(uid: int) -> bool:
    return uid == OWNER_ID or uid in ADMIN_IDS or uid in db_admins()

def is_subscribed(uid: int) -> bool:
    if is_admin(uid): return True
    try:
        return bot_api_get_chat_member(CHANNEL_USERNAME, uid) and bot_api_get_chat_member(GROUP_USERNAME, uid)
    except Exception:
        return True

def bot_api_get_chat_member(chat_username: str, uid: int) -> bool:
    try:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/getChatMember"
        r = requests.get(url, params={"chat_id": chat_username, "user_id": uid}, timeout=10)
        j = r.json()
        if not j.get("ok"): return False
        status = (j.get("result") or {}).get("status", "")
        return status in ("member", "administrator", "creator")
    except Exception:
        return True

# ==================== الأزرار ====================
def contact_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👑 OWNER", url=f"https://t.me/{OWNER_USERNAME.lstrip('@')}"),
         InlineKeyboardButton("💬 واتساب", url=f"https://wa.me/{OWNER_WHATSAPP.lstrip('+')}")],
        [InlineKeyboardButton("🎟️ تفعيل كود", callback_data="menu:redeem"),
         InlineKeyboardButton("💰 رصيدي", callback_data="menu:balance")],
        [InlineKeyboardButton("📢 قناة التحديثات", url=CHANNEL_URL),
         InlineKeyboardButton("👥 جروب تليجرام", url=GROUP_URL)],
    ])

def grade_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔵 الصف الأول الثانوي", callback_data="grade:1")],
        [InlineKeyboardButton("🟢 الصف الثاني الثانوي", callback_data="grade:2")],
        [InlineKeyboardButton("رجوع", callback_data="back:start")]
    ])

def track_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔴 ثانوي عام", callback_data="track:عام")],
        [InlineKeyboardButton("🟡 لغات", callback_data="track:لغات")],
        [InlineKeyboardButton("🟠 فني", callback_data="track:فني")],
        [InlineKeyboardButton("رجوع", callback_data="back:grade")]
    ])

def subjects_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("☕ جافا سكريبت", callback_data="subj:javascript")],
        [InlineKeyboardButton("🐍 بايثون", callback_data="subj:python")],
        [InlineKeyboardButton("💰 الثقافة المالية", callback_data="subj:spx")],
        [InlineKeyboardButton("⚡ جافا + بايثون", callback_data="subj:jp")],
        [InlineKeyboardButton("🔥 الكل (جافا + بايثون + ثقافة)", callback_data="subj:all")],
        [InlineKeyboardButton("رجوع", callback_data="back:track")]
    ])

def admin_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👥 المستخدمين", callback_data="adm:users:0"), InlineKeyboardButton("📊 الإحصائيات", callback_data="adm:stats")],
        [InlineKeyboardButton("🎟️ الأكواد", callback_data="adm:codes"), InlineKeyboardButton("📢 إذاعة", callback_data="adm:broadcast")],
        [InlineKeyboardButton("📜 السجل", callback_data="adm:logs"), InlineKeyboardButton("👤 سجل المستخدمين", callback_data="adm:user_logs")],
        [InlineKeyboardButton("⚙️ الإعدادات", callback_data="adm:settings"), InlineKeyboardButton("💾 نسخة", callback_data="adm:backup")],
        [InlineKeyboardButton("📤 تصدير", callback_data="adm:export"), InlineKeyboardButton("🛡️ الأدمنز", callback_data="adm:admins")],
        [InlineKeyboardButton("🌐 إعدادات البروكسي", callback_data="adm:proxy")],  # <-- الزرار الجديد
        [InlineKeyboardButton("🎁 العروض", callback_data="adm:offers"), InlineKeyboardButton("🔧 فحص النظام", callback_data="adm:check")],
        [InlineKeyboardButton("🔴 إغلاق", callback_data="adm:close")],
    ])

def speed_kb():
    cur = SPEED["factor"]
    def mark(v): return "✅ " if abs(cur - v) < 1e-9 else ""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{mark(5.0)}⏱️ عادي", callback_data="spd:5.0")],
        [InlineKeyboardButton(f"{mark(10.0)}🚀 سريع", callback_data="spd:10.0")],
        [InlineKeyboardButton(f"{mark(20.0)}⚡ فائق السرعة", callback_data="spd:20.0")],
        [InlineKeyboardButton(f"{mark(30.0)}🔥 طيران", callback_data="spd:30.0")],
        [InlineKeyboardButton("رجوع", callback_data="adm:settings")]
    ])

def subscribe_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 اشترك في القناة", url=CHANNEL_URL),
         InlineKeyboardButton("👥 انضم للجروب", url=GROUP_URL)],
        [InlineKeyboardButton("✅ تم الاشتراك", callback_data="check_sub")],
    ])

def welcome_admin(name):
    return (f"👑 أهلاً بك يا مالك البوت، {name}!\n━━━━━━━━━━━━━━━━━━━━\n"
            f"👨‍💻 المطور: {OWNER_USERNAME}\n📱 واتساب: {OWNER_WHATSAPP}\n"
            f"🤖 البوت: {BOT_USERNAME}\n📢 قناة التحديثات: {CHANNEL_NAME}\n{CHANNEL_URL}\n"
            f"👥 جروب تليجرام: {GROUP_URL}\n")

def welcome_user(first_name, chances, vip):
    vip_line = "💎 VIP: نعم (غير محدود)" if vip else (f"🎁 نقاطك: {chances} (كل نقطة = منصة)" if chances < 9999 else "🎁 رصيدك: غير محدود")
    return (f"👋 أهلاً بك يا {first_name} في بوت Qureoo Solver 1!\n{vip_line}\n━━━━━━━━━━━━━━━━━━━━\n"
            f"👨‍💻 المطور: {OWNER_USERNAME}\n📱 واتساب: {OWNER_WHATSAPP}\n"
            f"🤖 البوت: {BOT_USERNAME}\n📢 قناة التحديثات: {CHANNEL_NAME}\n{CHANNEL_URL}\n"
            f"👥 جروب تليجرام: {GROUP_URL}\n")

EXHAUSTED_TEXT = ("⚠️ عذراً يا صديقي!\n\nلقد استنفدت النقاط المتاحة لك.\n(نقاطك خلصت)\n\n"
                  "💳 متاح شراء الأداة وتفعيل المحاولات فوراً:\n━━━━━━━━━━━━━━━━━━━━\n"
                  "🐍 بايثون (Qureo): 50 ج\n💰 الثقافة المالية (SPX): 50 ج\n☕ جافا سكريبت (Qureo): 50 ج\n\n"
                  "🔥 عرض خاص: جافا + الثقافة + بايثون معاً بـ 100 ج فقط!\n━━━━━━━━━━━━━━━━━━━━\n"
                  "👇 اضغط على زر OWNER أدناه للتواصل مع المالك وتفعيل حسابك:")
# ==================== الأوامر ====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    ensure_user(u.id, u.username, u.first_name)
    if get_user(u.id)["is_banned"]:
        await update.message.reply_text("🚫 تم حظرك من استخدام البوت.")
        return
    if not is_subscribed(u.id):
        await update.message.reply_text(
            "⚠️ <b>لازم تشترك في القناة والجروب الأول:</b>\n\n"
            "1️⃣ اضغط على زر القناة واشترك\n"
            "2️⃣ اضغط على زر الجروب وانضم\n"
            "3️⃣ اضغط على زر «تم الاشتراك»",
            parse_mode="HTML", reply_markup=subscribe_kb()
        )
        return
    text = welcome_admin(u.first_name) if is_admin(u.id) else welcome_user(u.first_name, get_user(u.id)["chances"], is_vip(u.id))
    await update.message.reply_text(text, reply_markup=contact_kb())
    await update.message.reply_text("اختر الصف الدراسي أولاً:", reply_markup=grade_kb())

async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if is_admin(update.effective_user.id):
        await update.message.reply_text("🛠️ لوحة التحكم:", reply_markup=admin_kb())

async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"🆔 آيديك: `{update.effective_user.id}`", parse_mode="Markdown")

async def cmd_redeem(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.args:
        ok, msg = redeem_code(update.effective_user.id, context.args[0])
        await update.message.reply_text(msg)
        return
    context.user_data["awaiting"] = "redeem_code"
    await update.message.reply_text("🎟️ أرسل الكود الآن:")

async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    uid = update.effective_user.id

    if data == "check_sub":
        if is_subscribed(uid):
            u = get_user(uid) or ensure_user(uid, update.effective_user.username, update.effective_user.first_name)
            text = welcome_admin(update.effective_user.first_name) if is_admin(uid) else welcome_user(update.effective_user.first_name, u["chances"], is_vip(uid))
            await q.edit_message_text(text, reply_markup=contact_kb())
            await context.bot.send_message(uid, "اختر الصف الدراسي أولاً:", reply_markup=grade_kb())
        else:
            await q.answer("❌ لم تشترك بعد!", show_alert=True)
        return

    if not is_subscribed(uid):
        await q.edit_message_text("⚠️ <b>لازم تشترك في القناة والجروب الأول:</b>", parse_mode="HTML", reply_markup=subscribe_kb())
        return

    if data == "back:start":
        text = welcome_admin(update.effective_user.first_name) if is_admin(uid) else welcome_user(update.effective_user.first_name, get_user(uid)["chances"], is_vip(uid))
        await q.edit_message_text(text, reply_markup=contact_kb())
        await context.bot.send_message(uid, "اختر الصف الدراسي أولاً:", reply_markup=grade_kb())
        return
    if data == "back:grade":
        await q.edit_message_text("اختر الصف الدراسي أولاً:", reply_markup=grade_kb())
        return
    if data == "back:track":
        await q.edit_message_text("اختر نوع التعليم:", reply_markup=track_kb())
        return
    if data == "menu:channel":
        await q.edit_message_text(f"📢 قناة التحديثات: {CHANNEL_NAME}\n{CHANNEL_URL}")
        return
    if data == "menu:redeem":
        context.user_data["awaiting"] = "redeem_code"
        await q.edit_message_text("🎟️ أرسل الكود الآن:")
        return
    if data == "menu:balance":
        user = get_user(uid)
        if not user: return
        vip = is_vip(uid)
        ch = "غير محدود 💎" if vip or user['chances'] >= 9999 else str(user['chances']) + ' نقاط'
        lines = [f"👤 رصيدك: {ch}", f"🌐 المنصات المفتوحة: {'الكل' if vip else str(user['platform_limit'])}", f"🚫 الحالة: {'محظور' if user['is_banned'] else 'نشط'}"]
        await q.edit_message_text("\n".join(lines), reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back:start")]]))
        return
    if data.startswith("grade:"):
        context.user_data["grade"] = data.split(":")[1]
        await q.edit_message_text("اختر نوع التعليم:", reply_markup=track_kb())
        return
    if data.startswith("track:"):
        track = data.split(":")[1]
        grade = context.user_data.get("grade")
        context.user_data["track"] = track
        set_grade(uid, grade, track)
        if grade == "1":
            context.user_data["subject"] = "javascript"
            context.user_data["awaiting"] = "student_id"
            await q.edit_message_text(f"🟡 أولى ثانوي — {track}\n☕ سيتم حل جافا سكريبت.\n\n👤 أرسل كود الطالب (Student ID):",
                                      reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back:track")]]))
        else:
            await q.edit_message_text("🔵 اختر المواد التي تريد حلها:", reply_markup=subjects_kb())
        return
    if data.startswith("subj:"):
        context.user_data["subject"] = data.split(":")[1]
        context.user_data["awaiting"] = "student_id"
        await q.edit_message_text("👤 أرسل كود الطالب (Student ID):",
                                  reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back:track")]]))
        return

    if not is_admin(uid): return

    if data == "adm:close": await q.edit_message_text("🔴 تم إغلاق لوحة التحكم.")
    elif data == "adm:stats":
        s = stats()
        await q.edit_message_text(f"📊 الإحصائيات:\n👥 المستخدمون: {s['users']}\n🚫 المحظورون: {s['banned']}\n💎 VIP: {s['vip']}\n🎟️ الأكواد: {s['codes']}\n⚡ السرعة: ×{SPEED['factor']}",
                                  reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
    elif data.startswith("adm:users:"):
        page = int(data.split(":")[2])
        users = all_users()
        per_page = 8
        chunk = users[page*per_page:(page+1)*per_page]
        lines = [f"👥 المستخدمون — صفحة {page+1}"]
        btns = []
        for usr in chunk:
            tag = "🟢" if not usr["is_banned"] else "🔴"
            name = usr.get("first_name") or usr.get("username") or str(usr["user_id"])
            lines.append(f"{tag} {name} • {usr['user_id']}")
            btns.append([InlineKeyboardButton(f"{tag} {name}", callback_data=f"adm:user:{usr['user_id']}")])
        nav = []
        if page > 0: nav.append(InlineKeyboardButton("⬅️ السابق", callback_data=f"adm:users:{page-1}"))
        if (page + 1) * per_page < len(users): nav.append(InlineKeyboardButton("التالي ➡️", callback_data=f"adm:users:{page+1}"))
        if nav: btns.append(nav)
        btns.append([InlineKeyboardButton("رجوع", callback_data="adm:back")])
        await q.edit_message_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(btns))
    elif data.startswith("adm:user:"):
        target = int(data.split(":")[2])
        usr = get_user(target)
        if not usr: return
        ch = "غير محدود 💎" if is_vip(target) or usr['chances'] >= 9999 else f"{usr['chances']} نقاط"
        await q.edit_message_text(
            f"👤 بيانات المستخدم\n🆔 ID: `{target}`\n👨 الاسم: {usr.get('first_name') or '-'}\n🔗 اليوزر: @{usr.get('username') or '-'}\n💰 الرصيد: {ch}\n🌐 المنصات: {usr['platform_limit']}\n💎 VIP: {'نعم' if is_vip(target) else 'لا'}\n🟢 الحالة: {'محظور' if usr['is_banned'] else 'نشط'}",
            parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🐍 فتح بايثون", callback_data=f"adm:open_ask:{target}:python")],
                [InlineKeyboardButton("☕ فتح جافا", callback_data=f"adm:open_ask:{target}:javascript")],
                [InlineKeyboardButton("💰 فتح الثقافة", callback_data=f"adm:open_ask:{target}:spx")],
                [InlineKeyboardButton("⚡ فتح جافا + بايثون", callback_data=f"adm:open_ask:{target}:jp")],
                [InlineKeyboardButton("🔥 فتح الكل", callback_data=f"adm:open_ask:{target}:all")],
                [InlineKeyboardButton("🟢 7 أيام VIP", callback_data=f"adm:vip:{target}:7"),
                 InlineKeyboardButton("🔵 30 يوم VIP", callback_data=f"adm:vip:{target}:30"),
                 InlineKeyboardButton("🟣 دائم VIP", callback_data=f"adm:vip:{target}:perm")],
                [InlineKeyboardButton("🔴 تصفير", callback_data=f"adm:reset:{target}"),
                 InlineKeyboardButton("🚫 حظر" if not usr["is_banned"] else "✅ فك الحظر", callback_data=f"adm:ban:{target}")],
                [InlineKeyboardButton("✉️ مراسلة", callback_data=f"adm:msg:{target}")],
                [InlineKeyboardButton("رجوع", callback_data="adm:users:0")],
            ]))
    elif data.startswith("adm:open_ask:"):
        _, _, t, plat = data.split(":")
        t = int(t)
        plat_name = {"python": "بايثون 🐍", "javascript": "جافا سكريبت ☕", "spx": "الثقافة المالية 💰", "jp": "جافا + بايثون ⚡", "all": "كل المنصات 🔥"}.get(plat, plat)
        context.user_data["adm_await"] = f"chances:{t}:{plat}"
        await q.edit_message_text(f"أنت على وشك فتح {plat_name} للمستخدم `{t}`.\n\nأرسل عدد النقاط التي تريد إضافتها (النقطة الواحدة = منصة كاملة):",
                                  parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data=f"adm:user:{t}")]]))
    elif data.startswith("adm:vip:"):
        _, _, t, d = data.split(":")
        t = int(t)
        if d == "perm": set_vip(t, "perm")
        else: set_vip(t, (datetime.now() + timedelta(days=int(d))).isoformat(timespec="seconds"))
        await q.edit_message_text(f"✅ VIP {d} للمستخدم {t}.",
                                  reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data=f"adm:user:{t}")]]))
    elif data.startswith("adm:reset:"):
        t = int(data.split(":")[2])
        reset_usage(t)
        set_chances(t, FREE_CHANCES)
        await q.edit_message_text("✅ تصفير.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data=f"adm:user:{t}")]]))
    elif data.startswith("adm:ban:"):
        t = int(data.split(":")[2])
        set_ban(t, not get_user(t)["is_banned"])
        await q.edit_message_text("✅ تغيير الحظر.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data=f"adm:user:{t}")]]))
    elif data.startswith("adm:msg:"):
        t = data.split(":")[2]
        context.user_data["adm_await"] = f"msg:{t}"
        await q.edit_message_text("✉️ اكتب الرسالة:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data=f"adm:user:{t}")]]))
    elif data == "adm:codes":
        await q.edit_message_text("🎟️ إدارة الأكواد:", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🐍 بايثون", callback_data="gen:python"), InlineKeyboardButton("💰 SPX", callback_data="gen:spx"), InlineKeyboardButton("☕ جافا", callback_data="gen:javascript")],
            [InlineKeyboardButton("📦 bundle", callback_data="gen:bundle"), InlineKeyboardButton("💎 VIP 7", callback_data="gen:vip7"), InlineKeyboardButton("💎 VIP 30", callback_data="gen:vip30")],
            [InlineKeyboardButton("👑 VIP دائم", callback_data="gen:vipperm"), InlineKeyboardButton("🎁 نقطة", callback_data="gen:free")],
            [InlineKeyboardButton("📜 عرض", callback_data="adm:listcodes")],
            [InlineKeyboardButton("رجوع", callback_data="adm:back")],
        ]))
    elif data.startswith("gen:"):
        c = create_code(data.split(":")[1], 1, uid)
        await q.edit_message_text(f"✅ كود {data.split(':')[1]}:\n`{c}`", parse_mode="Markdown",
                                  reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:codes")]]))
    elif data == "adm:listcodes":
        codes = list_codes()
        txt = "\n".join(f"`{c['code']}` — {c['kind']} ({c['used']}/{c['max_uses']})" for c in codes) or "لا توجد."
        await q.edit_message_text(txt, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:codes")]]))
    elif data == "adm:broadcast":
        context.user_data["adm_await"] = "broadcast"
        await q.edit_message_text("📢 أرسل النص:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
    elif data == "adm:logs":
        logs = get_logs(15)
        txt = "\n".join(f"[{l['created_at'][11:19]}] {l['text']}" for l in logs) or "لا سجلات."
        await q.edit_message_text(f"📜 السجلات:\n{txt}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
    elif data == "adm:user_logs":
        logs = get_user_logs(20)
        txt = "\n".join(f"[{l['created_at'][11:19]}] {l['text']}" for l in logs) or "لا سجلات."
        await q.edit_message_text(f"👤 سجل المستخدمين:\n{txt}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
    elif data == "adm:settings":
        await q.edit_message_text(f"⚙️ السرعة: ×{SPEED['factor']}\n🎁 النقاط الافتراضية: {FREE_CHANCES}",
                                  reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⚡ ضبط", callback_data="adm:speed")], [InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
    elif data == "adm:speed":
        await q.edit_message_text(f"⚡ اختر سرعة الحل (الحالية ×{SPEED['factor']}):", reply_markup=speed_kb())
    elif data.startswith("spd:"):
        SPEED["factor"] = float(data.split(":")[1])
        set_setting("speed", SPEED["factor"])
        await q.edit_message_text(f"✅ السرعة ×{SPEED['factor']}.", reply_markup=speed_kb())
    elif data == "adm:backup":
        try:
            await q.message.reply_document(document=open(DB_PATH, "rb"), filename="backup.db", caption="backup")
            await q.answer("done")
        except Exception as e: await q.edit_message_text(f"failed: {e}")
    elif data == "adm:export":
        try:
            sio = io.StringIO()
            w = csv.writer(sio)
            w.writerow(["user_id","first_name","chances","platform_limit","vip_until"])
            for u_ in all_users(): w.writerow([u_["user_id"], u_.get("first_name"), u_["chances"], u_["platform_limit"], u_.get("vip_until")])
            await q.message.reply_document(document=io.BytesIO(sio.getvalue().encode("utf-8")), filename="users.csv", caption="export")
            await q.answer("done")
        except Exception as e: await q.edit_message_text(f"failed: {e}")
    elif data == "adm:admins":
        admins = db_admins()
        await q.edit_message_text("\n".join(f"🛡️ `{a}`" for a in admins), parse_mode="Markdown",
                                  reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("➕ إضافة", callback_data="adm:addadmin")], [InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
    elif data == "adm:addadmin":
        context.user_data["adm_await"] = "addadmin"
        await q.edit_message_text("أرسل الآيدي:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))

    # ==================== البروكسي (الأدمن) ====================
    elif data == "adm:proxy":
        cur = get_saved_proxy() or "مفيش (اتصال مباشر)"
        await q.edit_message_text(
            f"🌐 <b>إعدادات البروكسي</b>\n\n"
            f"الحالي: <code>{html.escape(cur)}</code>\n\nاختر عملية:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("➕ إضافة بروكسي جديد", callback_data="adm:proxy_set")],
                [InlineKeyboardButton("🧪 تجربة البروكسيات المخزنة", callback_data="adm:proxy_test")],
                [InlineKeyboardButton("🗑️ مسح البروكسي", callback_data="adm:proxy_clear")],
                [InlineKeyboardButton("🔙 رجوع", callback_data="adm:back")],
            ])
        )
    elif data == "adm:proxy_set":
        context.user_data["adm_await"] = "proxy"
        await q.edit_message_text("أرسل البروكسي بالشكل ده:\n<code>http://ip:port</code>", parse_mode="HTML")
    elif data == "adm:proxy_clear":
        set_saved_proxy("")
        await q.edit_message_text("✅ تم مسح البروكسي (اتصال مباشر).", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:proxy")]]))
    elif data == "adm:proxy_test":
        await q.edit_message_text("🧪 جاري تجربة البروكسيات المخزنة...")
        res = []
        for p in PROXIES:
            try:
                r = requests.get("https://api.ipify.org", proxies={"http": p, "https": p}, timeout=8)
                if r.status_code == 200:
                    res.append(f"✅ {p} (IP: {r.text})")
                else:
                    res.append(f"❌ {p} ({r.status_code})")
            except Exception:
                res.append(f"❌ {p} (فشل)")
        await q.edit_message_text("نتيجة التجربة:\n" + "\n".join(res), reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:proxy")]]))

    elif data == "adm:offers":
        await q.edit_message_text("🎁 الأسعار:\n🐍 بايثون: 50 ج\n💰 SPX: 50 ج\n☕ جافا: 50 ج\n🔥 عرض: 100 ج للكل!",
                                  reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
    elif data == "adm:check":
        await q.edit_message_text("🔧 جارٍ الفحص...")
        res = []
        try: res.append(f"Qureo: {'✅' if requests.get('https://me-tp.qureo.education/', timeout=10).status_code < 500 else '⚠️'}")
        except: res.append("Qureo: ❌")
        try: res.append(f"SPX: {'✅' if requests.get('https://egy.app.spx-learning-square.com/api/v1/subjects', timeout=10).status_code < 500 else '⚠️'}")
        except: res.append("SPX: ❌")
        await q.edit_message_text("🔧 النتيجة:\n" + "\n".join(res), reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
    elif data == "adm:back":
        await q.edit_message_text("🛠️ لوحة التحكم:", reply_markup=admin_kb())

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    text = update.message.text.strip()
    waiting = context.user_data.get("awaiting")
    adm_wait = context.user_data.get("adm_await")

    if is_admin(u.id) and adm_wait:
        context.user_data["adm_await"] = None
        if adm_wait == "broadcast":
            ok = 0
            for t in user_ids():
                try:
                    await context.bot.send_message(t, text)
                    ok += 1
                except: pass
            await update.message.reply_text(f"📢 {ok} مستلم.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
        elif adm_wait == "addadmin":
            try:
                add_admin(int(text))
                await update.message.reply_text("✅ تم.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
            except: await update.message.reply_text("❌ آيدي خطأ.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
        elif adm_wait == "proxy":
            set_saved_proxy(text)
            await update.message.reply_text(f"✅ تم حفظ البروكسي: <code>{html.escape(text)}</code>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:proxy")]]))
        elif adm_wait.startswith("msg:"):
            try:
                t_id = int(adm_wait.split(":")[1])
                await context.bot.send_message(t_id, f"📩 من المالك:\n{text}")
                await update.message.reply_text("✅ تم.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data=f"adm:user:{t_id}")]]))
            except: await update.message.reply_text("❌ فشل.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="adm:back")]]))
        elif adm_wait.startswith("chances:"):
            _, t_str, plat = adm_wait.split(":")
            t = int(t_str)
            try: n = int(text)
            except ValueError:
                await update.message.reply_text("❌ أرسل رقم صحيح.")
                return
            plat_name = {"python": "بايثون 🐍", "javascript": "جافا سكريبت ☕", "spx": "الثقافة المالية 💰", "jp": "جافا + بايثون ⚡", "all": "كل المنصات 🔥"}.get(plat, plat)
            user = get_user(t)
            if n == 0 or n >= 9999:
                set_chances(t, 999)
                set_platform_limit(t, 3)
                msg = f"🎉 تم فتح {plat_name} بالكامل لك!\n💰 رصيدك الآن غير محدود."
            else:
                add_chances(t, n)
                set_platform_limit(t, max(3, user["platform_limit"]))
                msg = f"🎉 تم إضافة {n} نقطة لك!\n💰 نقاطك الآن: {get_user(t)['chances']} نقطة."
            try: await context.bot.send_message(t, msg)
            except: pass
            add_log(f"ADMIN {u.id} opened {plat_name} for {t} with {n} points")
            await update.message.reply_text(f"✅ تم فتح {plat_name} للمستخدم {t}.\nالنقاط الحالية: {get_user(t)['chances']}.",
                                            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data=f"adm:user:{t}")]]))
        return

    if waiting == "redeem_code":
        context.user_data["awaiting"] = None
        ok, msg = redeem_code(u.id, text)
        try: await update.message.delete()
        except: pass
        await context.bot.send_message(u.id, msg, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back:start")]]))
        return
    if waiting == "student_id":
        context.user_data["student_id"] = text
        context.user_data["awaiting"] = "password"
        try: await update.message.delete()
        except: pass
        await context.bot.send_message(u.id, "🔐 أرسل كلمة المرور (سيتم حذفها):",
                                       reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back:start")]]))
        return
    if waiting == "password":
        context.user_data["awaiting"] = None
        try: await update.message.delete()
        except: pass
        await solve(update, context, text)

async def run_one_kind(update, context, kind, sid, pwd, limit, msg):
    label = KIND_LABEL[kind]
    state = ProgressState(label, sid)
    stop = asyncio.Event()
    async def updater():
        while not stop.is_set():
            try: await msg.edit_text(state.render())
            except: pass
            try: await asyncio.wait_for(stop.wait(), timeout=1.0)
            except asyncio.TimeoutError: pass
    task = asyncio.create_task(updater())
    try:
        if kind == "spx": done = await asyncio.to_thread(run_spx, sid, pwd, limit, state)
        else: done = await asyncio.to_thread(run_qureo, sid, pwd, kind, limit, state)
    finally:
        stop.set()
        await task
    try: await msg.edit_text(state.render_final())
    except: pass
    return done

async def solve(update: Update, context: ContextTypes.DEFAULT_TYPE, password: str):
    u = update.effective_user
    sid = context.user_data.get("student_id")
    subj = context.user_data.get("subject")
    if not sid or not subj: return

    kinds = {"javascript": ["javascript"], "python": ["python"], "spx": ["spx"],
             "jp": ["javascript", "python"], "all": ["javascript", "python", "spx"]}.get(subj, [])
    user = get_user(u.id)
    vip = is_vip(u.id)
    cost = len(kinds)

    if not vip:
        if int(user["chances"] or 0) < cost:
            await context.bot.send_message(u.id, f"⚠️ عذراً، نقاطك لا تكفي لحل هذه المنصات (تحتاج {cost} نقاط).\nرصيدك الحالي: {user['chances']}.\n\n{EXHAUSTED_TEXT}", reply_markup=contact_kb())
            return
        set_chances(u.id, int(user["chances"]) - cost)

    status = await context.bot.send_message(u.id, "⏳ جارٍ التحقق...")
    total = 0
    for k in kinds:
        try:
            done = await run_one_kind(update, context, k, sid, password, None, status)
            total += done
            inc_used(u.id, k, done)
            add_log(f"USER {u.username or u.id} solved {KIND_LABEL[k]} ({done} items)")
        except Exception as e:
            await context.bot.send_message(u.id, f"❌ {KIND_LABEL.get(k, k)}: {e}")

    ch_str = "غير محدود 💎" if vip else get_user(u.id)['chances']
    msg = f"📊 انتهى.\n✅ {total} عنصر.\n💰 رصيدك: {ch_str} نقاط."
    if not vip and int(get_user(u.id)['chances']) == 0:
        msg += f"\n\n{EXHAUSTED_TEXT}"
        await context.bot.send_message(u.id, msg, reply_markup=contact_kb())
    else:
        await context.bot.send_message(u.id, msg, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back:start")]]))

def main():
    init_db()
    try: SPEED["factor"] = float(get_setting("speed", "5.0") or 5.0)
    except: SPEED["factor"] = 5.0
    if OWNER_ID not in ADMIN_IDS: ADMIN_IDS.append(OWNER_ID)

    global BOT_USERNAME
    try:
        me = requests.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getMe", timeout=10).json()
        if me.get("ok"):
            BOT_USERNAME = f"@{me['result']['username']}"
        else:
            print("❌ التوكن غلط أو البوت مش شغال")
            return
    except Exception as e:
        print(f"⚠️ تحذير: مش قادر أتأكد من التوكن: {e}")
        BOT_USERNAME = "@Qureo01_bot"

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("redeem", cmd_redeem))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("✅ البوت يعمل الآن.")
    app.run_polling(drop_pending_updates=True)

BOT_USERNAME = "@Qureo01_bot"

if __name__ == "__main__":
    main()
