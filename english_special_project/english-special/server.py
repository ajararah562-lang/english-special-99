#!/usr/bin/env python3
import hashlib
import http.server
import json
import mimetypes
import os
import random
import re
import secrets
import sqlite3
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("ES_DB_PATH", os.path.join(BASE_DIR, "english_special.db"))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
PORT = int(os.environ.get("PORT", "8080"))


def utcnow():
    return datetime.now(timezone.utc)


def utcnow_iso():
    return utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(ts: str):
    if not ts:
        return None
    ts = ts.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(ts)
    except Exception:
        return None


def hash_password(password: str, salt: str = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000)
    return f"pbkdf2_sha256$100000${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt, hex_hash = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters))
        return secrets.compare_digest(dk.hex(), hex_hash)
    except Exception:
        return False


def generate_recovery_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    p1 = "".join(secrets.choice(alphabet) for _ in range(4))
    p2 = "".join(secrets.choice(alphabet) for _ in range(4))
    return f"ES-{p1}-{p2}"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def active_question_count(conn, unit_id=None, section_id=None):
    q = "SELECT COUNT(*) FROM questions WHERE is_deleted = 0 AND (is_duplicate = 0 OR duplicate_approved = 1)"
    params = []
    if unit_id is not None:
        q += " AND unit_id = ?"
        params.append(unit_id)
    if section_id is not None:
        q += " AND section_id = ?"
        params.append(section_id)
    return conn.execute(q, params).fetchone()[0]


def log_audit(conn, action, unit_name, section_name, before_count, after_count, admin_username, details=""):
    conn.execute(
        """INSERT INTO admin_audit_log
           (action, unit_name, section_name, before_count, after_count, delta, admin_username, details)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (action, unit_name, section_name, before_count, after_count, after_count - before_count, admin_username, details),
    )



def normalize_options(raw_opts):
    if isinstance(raw_opts, dict):
        return [(str(k), str(v)) for k, v in raw_opts.items()]
    if isinstance(raw_opts, list):
        out = []
        keys = ["A", "B", "C", "D", "E", "F"]
        for i, item in enumerate(raw_opts):
            if isinstance(item, dict):
                lbl = item.get("label") or item.get("key") or (keys[i] if i < len(keys) else str(i+1))
                out.append((str(lbl), str(item.get("text", ""))))
            else:
                out.append((keys[i] if i < len(keys) else str(i+1), str(item)))
        return out
    return []

def build_attempt_questions(conn, attempt_row):
    qids = json.loads(attempt_row["question_ids_json"])
    shuffled_map = json.loads(attempt_row["shuffled_options_json"] or "{}")
    is_lit = False
    if attempt_row["exam_id"]:
        ex = conn.execute("SELECT scope_type FROM exams WHERE id = ?", (attempt_row["exam_id"],)).fetchone()
        if ex and ex["scope_type"] == "literature":
            is_lit = True

    questions = []
    if is_lit:
        for idx, qid in enumerate(qids):
            row = conn.execute("SELECT * FROM literature_items WHERE id = ?", (qid,)).fetchone()
            if not row:
                continue
            opts = json.loads(row["options_json"])
            disp_opts = shuffled_map.get(str(qid))
            if disp_opts:
                opts_out = disp_opts
            else:
                opts_out = [{"key": k, "text": v} for k, v in normalize_options(opts)]
            questions.append({
                "index": idx + 1,
                "id": row["id"],
                "topic": row["topic"],
                "excerpt_text": row["text_excerpt"],
                "question_text": row["question_text"],
                "options": opts_out,
                "marks": row["marks"],
                "skill_key": "literature",
                "is_literature": True,
            })
    else:
        for idx, qid in enumerate(qids):
            row = conn.execute(
                """SELECT q.*, p.title AS passage_title
                   FROM questions q
                   LEFT JOIN passages p ON q.passage_id = p.id
                   WHERE q.id = ?""",
                (qid,),
            ).fetchone()
            if not row:
                continue
            opts = json.loads(row["options_json"])
            disp_opts = shuffled_map.get(str(qid))
            if disp_opts:
                opts_out = [{"key": o["display_key"], "text": o["text"]} for o in disp_opts]
            else:
                opts_out = [{"key": k, "text": v} for k, v in normalize_options(opts)]
            questions.append({
                "index": idx + 1,
                "id": row["id"],
                "unit_id": row["unit_id"],
                "section_id": row["section_id"],
                "skill_key": row["skill_key"],
                "passage_id": row["passage_id"],
                "passage_title": row["passage_title"],
                "excerpt_text": row["excerpt_text"],
                "question_text": row["question_text"],
                "options": opts_out,
                "marks": row["marks"],
                "difficulty": row["difficulty"],
                "source_page": row["source_page"],
                "original_q_num": row["original_q_num"],
                "answer_status": row["answer_status"],
            })
    return questions


def grade_attempt(conn, attempt_id):
    attempt = conn.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
    if not attempt:
        return None
    if attempt["status"] == "submitted":
        return dict(attempt)

    qids = json.loads(attempt["question_ids_json"])
    shuffled_map = json.loads(attempt["shuffled_options_json"] or "{}")
    answers = json.loads(attempt["answers_json"] or "{}")
    is_lit = False
    if attempt["exam_id"]:
        ex = conn.execute("SELECT scope_type FROM exams WHERE id = ?", (attempt["exam_id"],)).fetchone()
        if ex and ex["scope_type"] == "literature":
            is_lit = True

    correct_count = 0
    wrong_count = 0
    score = 0.0
    max_score = 0.0

    for qid in qids:
        if is_lit:
            row = conn.execute("SELECT correct_option, marks FROM literature_items WHERE id = ?", (qid,)).fetchone()
            if not row:
                continue
            correct_orig = row["correct_option"]
            marks = float(row["marks"] or 1.0)
            answer_status = "verified"
        else:
            row = conn.execute("SELECT correct_option, marks, answer_status FROM questions WHERE id = ?", (qid,)).fetchone()
            if not row:
                continue
            correct_orig = row["correct_option"]
            marks = float(row["marks"] or 1.0)
            answer_status = row["answer_status"]

        if answer_status == "needs_review" or not correct_orig:
            continue

        max_score += marks
        selected_disp = answers.get(str(qid))
        selected_orig = selected_disp
        if str(qid) in shuffled_map and selected_disp:
            for o in shuffled_map[str(qid)]:
                if o["display_key"] == selected_disp:
                    selected_orig = o["orig_key"]
                    break

        if selected_orig == correct_orig:
            correct_count += 1
            score += marks
        else:
            wrong_count += 1

    pct = round((score / max_score) * 100.0, 2) if max_score > 0 else 0.0
    now_dt = utcnow()
    started_dt = parse_iso(attempt["started_at"]) or now_dt
    dur_sec = max(0, int((now_dt - started_dt).total_seconds()))
    now_str = utcnow_iso()

    conn.execute(
        """UPDATE attempts
           SET correct_count = ?, wrong_count = ?, score = ?, max_score = ?, percentage = ?,
               duration_seconds = ?, submitted_at = ?, status = 'submitted'
           WHERE id = ?""",
        (correct_count, wrong_count, score, max_score, pct, dur_sec, now_str, attempt_id),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone())


def build_review_items(conn, attempt_row):
    qids = json.loads(attempt_row["question_ids_json"])
    shuffled_map = json.loads(attempt_row["shuffled_options_json"] or "{}")
    answers = json.loads(attempt_row["answers_json"] or "{}")
    is_lit = False
    if attempt_row["exam_id"]:
        ex = conn.execute("SELECT scope_type FROM exams WHERE id = ?", (attempt_row["exam_id"],)).fetchone()
        if ex and ex["scope_type"] == "literature":
            is_lit = True

    items = []
    for idx, qid in enumerate(qids):
        if is_lit:
            row = conn.execute("SELECT * FROM literature_items WHERE id = ?", (qid,)).fetchone()
            if not row:
                continue
            opts = json.loads(row["options_json"])
            disp_opts = shuffled_map.get(str(qid))
            selected_disp = answers.get(str(qid))
            correct_orig = row["correct_option"]
            correct_disp = correct_orig
            if disp_opts:
                opts_out = [{"key": o["display_key"], "text": o["text"]} for o in disp_opts]
                for o in disp_opts:
                    if o["orig_key"] == correct_orig:
                        correct_disp = o["display_key"]
            else:
                opts_out = [{"key": k, "text": v} for k, v in normalize_options(opts)]
            items.append({
                "index": idx + 1,
                "id": row["id"],
                "question_text": row["question_text"],
                "excerpt_text": row["text_excerpt"],
                "options": opts_out,
                "selected_option": selected_disp,
                "correct_option": correct_disp,
                "is_correct": selected_disp == correct_disp,
                "explanation": row["explanation"] or "",
                "marks": row["marks"],
                "answer_status": "verified",
            })
        else:
            row = conn.execute("SELECT * FROM questions WHERE id = ?", (qid,)).fetchone()
            if not row:
                continue
            opts = json.loads(row["options_json"])
            disp_opts = shuffled_map.get(str(qid))
            selected_disp = answers.get(str(qid))
            correct_orig = row["correct_option"]
            correct_disp = correct_orig
            if disp_opts:
                opts_out = [{"key": o["display_key"], "text": o["text"]} for o in disp_opts]
                for o in disp_opts:
                    if o["orig_key"] == correct_orig:
                        correct_disp = o["display_key"]
            else:
                opts_out = [{"key": k, "text": v} for k, v in normalize_options(opts)]
            items.append({
                "index": idx + 1,
                "id": row["id"],
                "skill_key": row["skill_key"],
                "question_text": row["question_text"],
                "excerpt_text": row["excerpt_text"],
                "options": opts_out,
                "selected_option": selected_disp,
                "correct_option": correct_disp,
                "is_correct": (selected_disp == correct_disp) if row["answer_status"] == "verified" else None,
                "explanation": row["explanation"] or "",
                "marks": row["marks"],
                "answer_status": row["answer_status"],
            })
    return items


class EnglishSpecialHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def get_student(self, conn):
        token = self.headers.get("X-Device-Token") or ""
        if not token:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            token = (qs.get("device_token") or [""])[0]
        if not token:
            return None
        return conn.execute("SELECT * FROM students WHERE device_token = ?", (token,)).fetchone()

    def get_admin(self, conn):
        auth = self.headers.get("Authorization") or ""
        token = ""
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
        elif self.headers.get("X-Admin-Token"):
            token = self.headers.get("X-Admin-Token").strip()
        if not token:
            return None
        sess = conn.execute("SELECT * FROM admin_sessions WHERE token = ?", (token,)).fetchone()
        if not sess:
            return None
        exp = parse_iso(sess["expires_at"])
        if exp and utcnow() > exp:
            conn.execute("DELETE FROM admin_sessions WHERE token = ?", (token,))
            conn.commit()
            return None
        return conn.execute("SELECT * FROM admins WHERE username = ?", (sess["username"],)).fetchone()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Device-Token, Authorization, X-Admin-Token")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path.startswith("/api/"):
            return self.handle_api_get(path, qs)
        return self.serve_static(path)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        return self.handle_api_post(parsed.path)

    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        return self.handle_api_put(parsed.path)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        return self.handle_api_delete(parsed.path)

    def serve_static(self, path):
        if path == "/" or path == "":
            rel = "index.html"
        else:
            rel = path.lstrip("/")
        full = os.path.normpath(os.path.join(PUBLIC_DIR, rel))
        if not full.startswith(os.path.normpath(PUBLIC_DIR)) or not os.path.isfile(full):
            full = os.path.join(PUBLIC_DIR, "index.html")
        ctype, _ = mimetypes.guess_type(full)
        if not ctype:
            ctype = "application/octet-stream"
        if full.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif full.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif full.endswith(".html"):
            ctype = "text/html; charset=utf-8"
        elif full.endswith(".json"):
            ctype = "application/manifest+json; charset=utf-8" if full.endswith("manifest.json") else "application/json; charset=utf-8"
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_api_get(self, path, qs):
        conn = get_db()
        try:
            if path == "/api/health":
                return self.send_json(200, {"ok": True, "server_time": utcnow_iso()})

            if path == "/api/curriculum":
                sems = [dict(r) for r in conn.execute("SELECT * FROM semesters ORDER BY number").fetchall()]
                units = [dict(r) for r in conn.execute("SELECT * FROM units ORDER BY sort_order, unit_number").fetchall()]
                sections = [dict(r) for r in conn.execute("SELECT * FROM sections ORDER BY sort_order").fetchall()]
                exams = [dict(r) for r in conn.execute("SELECT * FROM exams ORDER BY id").fetchall()]

                # Attach live active question counts per unit & section
                sec_counts = {}
                for row in conn.execute(
                    """SELECT unit_id, section_id, COUNT(*) AS cnt
                       FROM questions
                       WHERE is_deleted = 0 AND (is_duplicate = 0 OR duplicate_approved = 1)
                       GROUP BY unit_id, section_id"""
                ).fetchall():
                    sec_counts[(row["unit_id"], row["section_id"])] = row["cnt"]

                unit_counts = {}
                for (uid, _sid), cnt in sec_counts.items():
                    unit_counts[uid] = unit_counts.get(uid, 0) + cnt

                lit_counts = {}
                for row in conn.execute(
                    "SELECT semester_id, COUNT(*) AS cnt FROM literature_items WHERE is_deleted = 0 GROUP BY semester_id"
                ).fetchall():
                    lit_counts[row["semester_id"]] = row["cnt"]

                for s in sections:
                    s["question_count"] = sec_counts.get((s["unit_id"], s["id"]), 0)

                sec_by_unit = {}
                for s in sections:
                    sec_by_unit.setdefault(s["unit_id"], []).append(s)

                for u in units:
                    u["question_count"] = unit_counts.get(u["id"], 0)
                    u["sections"] = sec_by_unit.get(u["id"], [])

                for ex in exams:
                    ex["distribution"] = json.loads(ex["distribution_json"] or "{}")
                    ex["unit_ids"] = json.loads(ex["unit_ids_json"] or "[]")
                    if ex["scope_type"] == "literature":
                        ex["available_count"] = lit_counts.get(ex["semester_id"], 0)

                return self.send_json(200, {
                    "semesters": sems,
                    "units": units,
                    "exams": exams,
                    "total_active_questions": active_question_count(conn),
                })

            if path == "/api/students/me":
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "غير مسجل"})
                stats = conn.execute(
                    """SELECT COUNT(*) AS total_attempts,
                              SUM(CASE WHEN mode='exam' AND status='submitted' THEN 1 ELSE 0 END) AS exams_taken,
                              AVG(CASE WHEN mode='exam' AND status='submitted' THEN percentage END) AS avg_exam_pct
                       FROM attempts WHERE student_id = ?""",
                    (st["id"],),
                ).fetchone()
                return self.send_json(200, {
                    "student": {
                        "id": st["id"],
                        "full_name": st["full_name"],
                        "major": st["major"],
                        "recovery_code": st["recovery_code"],
                        "created_at": st["created_at"],
                    },
                    "stats": {
                        "total_attempts": stats["total_attempts"] or 0,
                        "exams_taken": stats["exams_taken"] or 0,
                        "avg_exam_pct": round(stats["avg_exam_pct"] or 0, 1),
                    },
                })

            if path == "/api/students/attempts":
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "غير مسجل"})
                rows = conn.execute(
                    """SELECT id, exam_id, mode, unit_id, section_id, title_snapshot, level_snapshot,
                              total_questions, correct_count, wrong_count, score, max_score, percentage,
                              duration_seconds, started_at, submitted_at, status
                       FROM attempts
                       WHERE student_id = ?
                       ORDER BY id DESC""",
                    (st["id"],),
                ).fetchall()
                return self.send_json(200, {"attempts": [dict(r) for r in rows]})

            m = re.match(r"^/api/students/attempts/(\d+)$", path)
            if m:
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "غير مسجل"})
                aid = int(m.group(1))
                att = conn.execute("SELECT * FROM attempts WHERE id = ?", (aid,)).fetchone()
                if not att:
                    return self.send_json(404, {"error": "المحاولة غير موجودة"})
                if att["student_id"] != st["id"]:
                    return self.send_json(403, {"error": "لا يمكنك عرض نتائج طالب آخر"})
                if att["status"] != "submitted" and att["mode"] == "exam":
                    return self.send_json(403, {"error": "لا يمكن عرض الإجابات قبل تسليم الامتحان"})
                return self.send_json(200, {
                    "attempt": dict(att),
                    "items": build_review_items(conn, att),
                })

            # Admin endpoints
            if path == "/api/admin/overview":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                total_active = active_question_count(conn)
                needs_review = conn.execute(
                    "SELECT COUNT(*) FROM questions WHERE is_deleted = 0 AND answer_status = 'needs_review'"
                ).fetchone()[0]
                dups_pending = conn.execute(
                    "SELECT COUNT(*) FROM questions WHERE is_deleted = 0 AND is_duplicate = 1 AND duplicate_approved = 0"
                ).fetchone()[0]
                lit_count = conn.execute("SELECT COUNT(*) FROM literature_items WHERE is_deleted = 0").fetchone()[0]
                students_count = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
                attempts_count = conn.execute("SELECT COUNT(*) FROM attempts WHERE status = 'submitted'").fetchone()[0]

                per_unit = [dict(r) for r in conn.execute(
                    """SELECT u.id, u.unit_number, u.title_ar, u.title_en, u.semester_id, u.is_enabled,
                              COUNT(q.id) AS active_count
                       FROM units u
                       LEFT JOIN questions q ON q.unit_id = u.id AND q.is_deleted = 0 AND (q.is_duplicate = 0 OR q.duplicate_approved = 1)
                       GROUP BY u.id
                       ORDER BY u.sort_order, u.unit_number"""
                ).fetchall()]

                audit = [dict(r) for r in conn.execute(
                    "SELECT * FROM admin_audit_log ORDER BY id DESC LIMIT 40"
                ).fetchall()]

                return self.send_json(200, {
                    "must_change_password": bool(adm["must_change_password"]),
                    "live_counter": {
                        "total_active_questions": total_active,
                        "needs_review_count": needs_review,
                        "duplicates_pending_count": dups_pending,
                        "literature_count": lit_count,
                        "students_count": students_count,
                        "submitted_attempts_count": attempts_count,
                    },
                    "per_unit": per_unit,
                    "audit_log": audit,
                })

            if path == "/api/admin/questions":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                where = ["q.is_deleted = 0"]
                params = []
                if qs.get("unit_id"):
                    where.append("q.unit_id = ?")
                    params.append(int(qs["unit_id"][0]))
                if qs.get("section_id"):
                    where.append("q.section_id = ?")
                    params.append(int(qs["section_id"][0]))
                if qs.get("answer_status"):
                    where.append("q.answer_status = ?")
                    params.append(qs["answer_status"][0])
                if qs.get("duplicates_only") == ["1"]:
                    where.append("q.is_duplicate = 1 AND q.duplicate_approved = 0")
                if qs.get("search"):
                    where.append("(q.question_text LIKE ? OR q.explanation LIKE ?)")
                    term = f"%{qs['search'][0]}%"
                    params.extend([term, term])

                page = max(1, int((qs.get("page") or ["1"])[0]))
                limit = min(100, max(1, int((qs.get("limit") or ["30"])[0])))
                offset = (page - 1) * limit

                where_sql = " AND ".join(where)
                total = conn.execute(f"SELECT COUNT(*) FROM questions q WHERE {where_sql}", params).fetchone()[0]
                rows = conn.execute(
                    f"""SELECT q.*, u.unit_number, s.section_key, s.title_ar AS section_title_ar
                        FROM questions q
                        JOIN units u ON q.unit_id = u.id
                        JOIN sections s ON q.section_id = s.id
                        WHERE {where_sql}
                        ORDER BY q.id DESC
                        LIMIT ? OFFSET ?""",
                    params + [limit, offset],
                ).fetchall()
                items = []
                for r in rows:
                    d = dict(r)
                    d["options"] = json.loads(d["options_json"])
                    items.append(d)
                return self.send_json(200, {"total": total, "page": page, "limit": limit, "questions": items})

            if path == "/api/admin/passages":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                rows = [dict(r) for r in conn.execute("SELECT * FROM passages ORDER BY unit_id, id").fetchall()]
                return self.send_json(200, {"passages": rows})

            if path == "/api/admin/literature":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                rows = []
                for r in conn.execute("SELECT * FROM literature_items WHERE is_deleted = 0 ORDER BY semester_id, id").fetchall():
                    d = dict(r)
                    d["options"] = json.loads(d["options_json"])
                    rows.append(d)
                return self.send_json(200, {"items": rows})

            if path == "/api/admin/students":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                rows = [dict(r) for r in conn.execute(
                    """SELECT s.id, s.full_name, s.major, s.recovery_code, s.created_at,
                              COUNT(a.id) AS total_attempts,
                              SUM(CASE WHEN a.mode='exam' AND a.status='submitted' THEN 1 ELSE 0 END) AS exams_taken,
                              AVG(CASE WHEN a.mode='exam' AND a.status='submitted' THEN a.percentage END) AS avg_pct
                       FROM students s
                       LEFT JOIN attempts a ON a.student_id = s.id
                       GROUP BY s.id
                       ORDER BY s.id DESC"""
                ).fetchall()]
                return self.send_json(200, {"students": rows})

            if path == "/api/admin/export-backup":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                backup = {
                    "exported_at": utcnow_iso(),
                    "semesters": [dict(r) for r in conn.execute("SELECT * FROM semesters").fetchall()],
                    "units": [dict(r) for r in conn.execute("SELECT * FROM units").fetchall()],
                    "sections": [dict(r) for r in conn.execute("SELECT * FROM sections").fetchall()],
                    "passages": [dict(r) for r in conn.execute("SELECT * FROM passages").fetchall()],
                    "questions": [dict(r) for r in conn.execute("SELECT * FROM questions WHERE is_deleted = 0").fetchall()],
                    "literature_items": [dict(r) for r in conn.execute("SELECT * FROM literature_items WHERE is_deleted = 0").fetchall()],
                    "exams": [dict(r) for r in conn.execute("SELECT * FROM exams").fetchall()],
                }
                return self.send_json(200, backup)

            return self.send_json(404, {"error": "المسار غير موجود"})
        finally:
            conn.close()

    def handle_api_post(self, path):
        conn = get_db()
        try:
            body = self.read_json()

            if path == "/api/students/register":
                full_name = (body.get("full_name") or "").strip()
                major = (body.get("major") or "").strip()
                if len(full_name) < 2 or not major:
                    return self.send_json(400, {"error": "يرجى إدخال الاسم الكامل واختيار التخصص"})
                device_token = secrets.token_hex(24)
                recovery_code = generate_recovery_code()
                cur = conn.execute(
                    "INSERT INTO students (full_name, major, device_token, recovery_code) VALUES (?, ?, ?, ?)",
                    (full_name, major, device_token, recovery_code),
                )
                conn.commit()
                st = conn.execute("SELECT * FROM students WHERE id = ?", (cur.lastrowid,)).fetchone()
                return self.send_json(201, {
                    "device_token": device_token,
                    "student": {
                        "id": st["id"],
                        "full_name": st["full_name"],
                        "major": st["major"],
                        "recovery_code": st["recovery_code"],
                    },
                })

            if path == "/api/students/recover":
                code = (body.get("recovery_code") or "").strip().upper()
                if not code:
                    return self.send_json(400, {"error": "يرجى إدخال رمز الاستعادة"})
                st = conn.execute("SELECT * FROM students WHERE UPPER(recovery_code) = ?", (code,)).fetchone()
                if not st:
                    return self.send_json(404, {"error": "رمز الاستعادة غير صحيح"})
                new_token = secrets.token_hex(24)
                conn.execute("UPDATE students SET device_token = ? WHERE id = ?", (new_token, st["id"]))
                conn.commit()
                return self.send_json(200, {
                    "device_token": new_token,
                    "student": {
                        "id": st["id"],
                        "full_name": st["full_name"],
                        "major": st["major"],
                        "recovery_code": st["recovery_code"],
                    },
                })

            if path == "/api/practice/start":
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "يرجى تسجيل الدخول أولاً"})
                unit_id = int(body.get("unit_id") or 0)
                section_id = int(body.get("section_id") or 0)
                unit = conn.execute(
                    """SELECT u.*, sem.is_enabled AS sem_enabled
                       FROM units u JOIN semesters sem ON u.semester_id = sem.id
                       WHERE u.id = ?""",
                    (unit_id,),
                ).fetchone()
                sec = conn.execute("SELECT * FROM sections WHERE id = ? AND unit_id = ?", (section_id, unit_id)).fetchone()
                if not unit or not sec:
                    return self.send_json(404, {"error": "الوحدة أو القسم غير موجود"})
                if not unit["sem_enabled"] or not unit["is_enabled"] or not sec["is_enabled"]:
                    return self.send_json(403, {"error": "هذا القسم قريبًا 🔒 وسيتم تفعيله لاحقًا"})

                q_rows = conn.execute(
                    """SELECT id FROM questions
                       WHERE unit_id = ? AND section_id = ? AND is_deleted = 0
                         AND (is_duplicate = 0 OR duplicate_approved = 1)
                       ORDER BY id ASC""",
                    (unit_id, section_id),
                ).fetchall()
                if not q_rows:
                    return self.send_json(404, {"error": "لا توجد أسئلة متاحة في هذا القسم حاليًا"})

                qids = [r["id"] for r in q_rows]
                title_snap = f"{unit['title_en']} - {sec['title_ar']} ({sec['title_en']})"
                cur = conn.execute(
                    """INSERT INTO attempts (
                        student_id, exam_id, mode, unit_id, section_id,
                        title_snapshot, level_snapshot, question_ids_json,
                        shuffled_options_json, answers_json, total_questions, started_at, status
                    ) VALUES (?, NULL, 'practice', ?, ?, ?, 'تدريب', ?, '{}', '{}', ?, ?, 'in_progress')""",
                    (st["id"], unit_id, section_id, title_snap, json.dumps(qids), len(qids), utcnow_iso()),
                )
                conn.commit()
                att = conn.execute("SELECT * FROM attempts WHERE id = ?", (cur.lastrowid,)).fetchone()
                return self.send_json(201, {
                    "attempt_id": att["id"],
                    "title": title_snap,
                    "total_questions": len(qids),
                    "questions": build_attempt_questions(conn, att),
                })

            if path == "/api/practice/answer":
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "غير مسجل"})
                aid = int(body.get("attempt_id") or 0)
                qid = str(body.get("question_id") or "")
                opt = (body.get("selected_option") or "").strip().upper()
                att = conn.execute("SELECT * FROM attempts WHERE id = ? AND student_id = ?", (aid, st["id"])).fetchone()
                if not att:
                    return self.send_json(404, {"error": "المحاولة غير موجودة"})
                answers = json.loads(att["answers_json"] or "{}")
                if opt:
                    answers[qid] = opt
                conn.execute("UPDATE attempts SET answers_json = ? WHERE id = ?", (json.dumps(answers), aid))
                conn.commit()
                return self.send_json(200, {"ok": True, "saved_count": len(answers)})

            if path == "/api/practice/check":
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "غير مسجل"})
                aid = int(body.get("attempt_id") or 0)
                qid = int(body.get("question_id") or 0)
                opt = (body.get("selected_option") or "").strip().upper()
                att = conn.execute("SELECT * FROM attempts WHERE id = ? AND student_id = ?", (aid, st["id"])).fetchone()
                if not att:
                    return self.send_json(404, {"error": "المحاولة غير موجودة"})
                q = conn.execute("SELECT correct_option, explanation, answer_status FROM questions WHERE id = ?", (qid,)).fetchone()
                if not q:
                    return self.send_json(404, {"error": "السؤال غير موجود"})
                answers = json.loads(att["answers_json"] or "{}")
                if opt:
                    answers[str(qid)] = opt
                conn.execute("UPDATE attempts SET answers_json = ? WHERE id = ?", (json.dumps(answers), aid))
                conn.commit()
                is_correct = (opt == q["correct_option"]) if q["answer_status"] == "verified" else None
                return self.send_json(200, {
                    "is_correct": is_correct,
                    "correct_option": q["correct_option"],
                    "explanation": q["explanation"] or "",
                    "answer_status": q["answer_status"],
                })

            if path == "/api/practice/finish":
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "غير مسجل"})
                aid = int(body.get("attempt_id") or 0)
                att = conn.execute("SELECT * FROM attempts WHERE id = ? AND student_id = ?", (aid, st["id"])).fetchone()
                if not att:
                    return self.send_json(404, {"error": "المحاولة غير موجودة"})
                graded = grade_attempt(conn, aid)
                return self.send_json(200, {"attempt": graded, "items": build_review_items(conn, graded)})

            if path == "/api/exams/start":
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "يرجى تسجيل الدخول أولاً"})
                exam_id = int(body.get("exam_id") or 0)
                ex = conn.execute("SELECT * FROM exams WHERE id = ?", (exam_id,)).fetchone()
                if not ex:
                    return self.send_json(404, {"error": "الامتحان غير موجود"})
                if not ex["is_enabled"]:
                    return self.send_json(403, {"error": "هذا الامتحان قريبًا 🔒 وسيتم تفعيله لاحقًا"})

                if ex["semester_id"]:
                    sem = conn.execute("SELECT is_enabled FROM semesters WHERE id = ?", (ex["semester_id"],)).fetchone()
                    if sem and not sem["is_enabled"]:
                        return self.send_json(403, {"error": "هذا الفصل قريبًا 🔒"})
                if ex["unit_id"]:
                    un = conn.execute("SELECT is_enabled FROM units WHERE id = ?", (ex["unit_id"],)).fetchone()
                    if un and not un["is_enabled"]:
                        return self.send_json(403, {"error": "هذه الوحدة قريبًا 🔒"})

                qids = []
                warnings = []
                dist = json.loads(ex["distribution_json"] or "{}")

                if ex["scope_type"] == "literature":
                    rows = conn.execute(
                        "SELECT id, options_json FROM literature_items WHERE semester_id = ? AND is_deleted = 0",
                        (ex["semester_id"],),
                    ).fetchall()
                    pool = [dict(r) for r in rows]
                    random.shuffle(pool)
                    chosen = pool[: ex["total_questions"]]
                    qids = [c["id"] for c in chosen]
                    opts_by_id = {c["id"]: json.loads(c["options_json"]) for c in chosen}
                else:
                    base_where = "is_deleted = 0 AND answer_status = 'verified' AND (is_duplicate = 0 OR duplicate_approved = 1)"
                    if ex["scope_type"] == "unit_level":
                        # Strictly draw ONLY from this unit's own sections
                        chosen_ids = []
                        for skill, want in dist.items():
                            want = int(want)
                            if want <= 0:
                                continue
                            rows = conn.execute(
                                f"SELECT id FROM questions WHERE unit_id = ? AND skill_key = ? AND {base_where}",
                                (ex["unit_id"], skill),
                            ).fetchall()
                            pool = [r["id"] for r in rows]
                            random.shuffle(pool)
                            take = pool[:want]
                            if len(take) < want:
                                warnings.append(f"مهارة {skill}: المتاح {len(take)} من أصل {want}")
                            chosen_ids.extend(take)
                        # Fallback if total < total_questions and other skills in same unit have spare verified questions
                        if len(chosen_ids) < ex["total_questions"]:
                            need = ex["total_questions"] - len(chosen_ids)
                            placeholders = ",".join("?" for _ in chosen_ids) if chosen_ids else "0"
                            extra_rows = conn.execute(
                                f"SELECT id FROM questions WHERE unit_id = ? AND {base_where} AND id NOT IN ({placeholders})",
                                [ex["unit_id"]] + chosen_ids,
                            ).fetchall()
                            extra_pool = [r["id"] for r in extra_rows]
                            random.shuffle(extra_pool)
                            chosen_ids.extend(extra_pool[:need])
                        random.shuffle(chosen_ids)
                        qids = chosen_ids[: ex["total_questions"]]
                    elif ex["scope_type"] == "writing":
                        # Independent 25-question exam across 5 approved skills
                        skills = list(dist.keys()) if dist else ["grammar", "vocabulary", "meanings", "reading", "writing"]
                        chosen_ids = []
                        for skill in skills:
                            want = int(dist.get(skill, 5))
                            rows = conn.execute(
                                f"""SELECT q.id FROM questions q
                                    JOIN units u ON q.unit_id = u.id
                                    WHERE u.is_enabled = 1 AND q.skill_key = ? AND {base_where}""",
                                (skill,),
                            ).fetchall()
                            pool = [r["id"] for r in rows]
                            random.shuffle(pool)
                            chosen_ids.extend(pool[:want])
                        random.shuffle(chosen_ids)
                        qids = chosen_ids[: ex["total_questions"]]
                    elif ex["scope_type"] == "semester":
                        unit_ids = json.loads(ex["unit_ids_json"] or "[]")
                        if not unit_ids:
                            unit_ids = [
                                r["id"]
                                for r in conn.execute("SELECT id FROM units WHERE semester_id = ? AND is_enabled = 1", (ex["semester_id"],)).fetchall()
                            ]
                        if unit_ids:
                            ph = ",".join("?" for _ in unit_ids)
                            rows = conn.execute(
                                f"SELECT id FROM questions WHERE unit_id IN ({ph}) AND {base_where}",
                                unit_ids,
                            ).fetchall()
                            pool = [r["id"] for r in rows]
                            random.shuffle(pool)
                            qids = pool[: ex["total_questions"]]

                    opts_by_id = {}
                    if qids:
                        ph = ",".join("?" for _ in qids)
                        for r in conn.execute(f"SELECT id, options_json FROM questions WHERE id IN ({ph})", qids).fetchall():
                            opts_by_id[r["id"]] = json.loads(r["options_json"])

                if not qids:
                    return self.send_json(404, {"error": "لا توجد أسئلة كافية ومعتمدة لهذا الامتحان حاليًا"})

                # Shuffle option order per question
                shuffled_map = {}
                disp_keys = ["A", "B", "C", "D"]
                for qid in qids:
                    orig_opts = opts_by_id.get(qid, {})
                    pairs = normalize_options(orig_opts)
                    random.shuffle(pairs)
                    shuffled_map[str(qid)] = [
                        {"display_key": disp_keys[i] if i < len(disp_keys) else orig_k, "orig_key": orig_k, "text": txt}
                        for i, (orig_k, txt) in enumerate(pairs)
                    ]

                started_dt = utcnow()
                expires_dt = started_dt + timedelta(minutes=int(ex["duration_minutes"] or 30))
                started_str = started_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                expires_str = expires_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

                cur = conn.execute(
                    """INSERT INTO attempts (
                        student_id, exam_id, mode, unit_id, section_id,
                        title_snapshot, level_snapshot, question_ids_json,
                        shuffled_options_json, answers_json, total_questions,
                        started_at, expires_at, status
                    ) VALUES (?, ?, 'exam', ?, NULL, ?, ?, ?, ?, '{}', ?, ?, ?, 'in_progress')""",
                    (
                        st["id"], ex["id"], ex["unit_id"], ex["title_ar"], ex["difficulty"],
                        json.dumps(qids), json.dumps(shuffled_map, ensure_ascii=False),
                        len(qids), started_str, expires_str,
                    ),
                )
                aid = cur.lastrowid
                for qid in qids:
                    conn.execute(
                        "INSERT INTO question_exposure_log (student_id, question_id, attempt_id) VALUES (?, ?, ?)",
                        (st["id"], qid, aid),
                    )
                conn.commit()
                att = conn.execute("SELECT * FROM attempts WHERE id = ?", (aid,)).fetchone()
                return self.send_json(201, {
                    "attempt_id": aid,
                    "title": ex["title_ar"],
                    "title_en": ex["title_en"],
                    "difficulty": ex["difficulty"],
                    "duration_minutes": ex["duration_minutes"],
                    "started_at": started_str,
                    "expires_at": expires_str,
                    "server_now": started_str,
                    "total_questions": len(qids),
                    "warnings": warnings,
                    "questions": build_attempt_questions(conn, att),
                })

            if path == "/api/exams/answer":
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "غير مسجل"})
                aid = int(body.get("attempt_id") or 0)
                qid = str(body.get("question_id") or "")
                opt = (body.get("selected_option") or "").strip().upper()
                att = conn.execute("SELECT * FROM attempts WHERE id = ? AND student_id = ?", (aid, st["id"])).fetchone()
                if not att:
                    return self.send_json(404, {"error": "المحاولة غير موجودة"})
                if att["status"] == "submitted":
                    return self.send_json(200, {"already_submitted": True, "attempt": dict(att)})

                exp = parse_iso(att["expires_at"])
                if exp and utcnow() > exp:
                    graded = grade_attempt(conn, aid)
                    return self.send_json(200, {"expired": True, "attempt": graded, "items": build_review_items(conn, graded)})

                answers = json.loads(att["answers_json"] or "{}")
                if opt:
                    answers[qid] = opt
                conn.execute("UPDATE attempts SET answers_json = ? WHERE id = ?", (json.dumps(answers), aid))
                conn.commit()
                return self.send_json(200, {"ok": True, "saved_count": len(answers)})

            if path == "/api/exams/submit":
                st = self.get_student(conn)
                if not st:
                    return self.send_json(401, {"error": "غير مسجل"})
                aid = int(body.get("attempt_id") or 0)
                att = conn.execute("SELECT * FROM attempts WHERE id = ? AND student_id = ?", (aid, st["id"])).fetchone()
                if not att:
                    return self.send_json(404, {"error": "المحاولة غير موجودة"})
                if body.get("answers") and isinstance(body["answers"], dict) and att["status"] != "submitted":
                    answers = json.loads(att["answers_json"] or "{}")
                    for k, v in body["answers"].items():
                        if v:
                            answers[str(k)] = str(v).strip().upper()
                    conn.execute("UPDATE attempts SET answers_json = ? WHERE id = ?", (json.dumps(answers), aid))
                    conn.commit()
                graded = grade_attempt(conn, aid)
                return self.send_json(200, {"attempt": graded, "items": build_review_items(conn, graded)})

            # Admin Auth & Operations
            if path == "/api/admin/login":
                username = (body.get("username") or "admin").strip()
                password = body.get("password") or ""
                adm = conn.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()
                if not adm or not verify_password(password, adm["password_hash"]):
                    return self.send_json(401, {"error": "كلمة المرور غير صحيحة"})
                token = secrets.token_hex(32)
                exp = (utcnow() + timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
                conn.execute("INSERT INTO admin_sessions (token, username, expires_at) VALUES (?, ?, ?)", (token, username, exp))
                conn.commit()
                return self.send_json(200, {
                    "token": token,
                    "username": adm["username"],
                    "must_change_password": bool(adm["must_change_password"]),
                })

            if path == "/api/admin/change-password":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                cur_pw = body.get("current_password") or ""
                new_pw = body.get("new_password") or ""
                if not verify_password(cur_pw, adm["password_hash"]):
                    return self.send_json(400, {"error": "كلمة المرور الحالية غير صحيحة"})
                if len(new_pw) < 8:
                    return self.send_json(400, {"error": "يجب أن تتكون كلمة المرور الجديدة من 8 أحرف على الأقل"})
                new_hash = hash_password(new_pw)
                conn.execute(
                    "UPDATE admins SET password_hash = ?, must_change_password = 0, updated_at = ? WHERE id = ?",
                    (new_hash, utcnow_iso(), adm["id"]),
                )
                conn.commit()
                return self.send_json(200, {"ok": True, "must_change_password": False})

            if path == "/api/admin/questions":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                unit_id = int(body.get("unit_id") or 0)
                section_id = int(body.get("section_id") or 0)
                sec = conn.execute("SELECT * FROM sections WHERE id = ? AND unit_id = ?", (section_id, unit_id)).fetchone()
                un = conn.execute("SELECT * FROM units WHERE id = ?", (unit_id,)).fetchone()
                if not sec or not un:
                    return self.send_json(400, {"error": "الوحدة أو القسم غير صالح"})
                before = active_question_count(conn)
                opts = body.get("options") or {}
                cur = conn.execute(
                    """INSERT INTO questions (
                        unit_id, section_id, skill_key, passage_id, excerpt_text,
                        question_text, options_json, correct_option, explanation,
                        marks, difficulty, source_page, original_q_num, answer_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        unit_id, section_id, sec["section_key"], body.get("passage_id"),
                        body.get("excerpt_text"), body.get("question_text") or "",
                        json.dumps([{"label": k, "text": v} for k, v in normalize_options(opts)], ensure_ascii=False), (body.get("correct_option") or "").upper(),
                        body.get("explanation") or "", float(body.get("marks") or 1.0),
                        body.get("difficulty") or "medium", body.get("source_page"), body.get("original_q_num"),
                        body.get("answer_status") or "verified",
                    ),
                )
                after = active_question_count(conn)
                log_audit(conn, "add_question", un["title_en"], sec["section_key"], before, after, adm["username"], f"q_id={cur.lastrowid}")
                conn.commit()
                return self.send_json(201, {"id": cur.lastrowid, "total_active_questions": after})

            if path == "/api/admin/toggle":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                target_type = body.get("target_type")
                target_id = int(body.get("target_id") or 0)
                is_enabled = 1 if body.get("is_enabled") else 0
                table_map = {
                    "semester": "semesters",
                    "unit": "units",
                    "section": "sections",
                    "exam": "exams",
                }
                tbl = table_map.get(target_type)
                if not tbl:
                    return self.send_json(400, {"error": "نوع غير صالح"})
                conn.execute(f"UPDATE {tbl} SET is_enabled = ? WHERE id = ?", (is_enabled, target_id))
                cnt = active_question_count(conn)
                log_audit(conn, f"toggle_{target_type}", str(target_id), "", cnt, cnt, adm["username"], f"is_enabled={is_enabled}")
                conn.commit()
                return self.send_json(200, {"ok": True, "target_type": target_type, "target_id": target_id, "is_enabled": is_enabled})

            if path == "/api/admin/units":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                sem_id = int(body.get("semester_id") or 2)
                u_num = int(body.get("unit_number") or 11)
                t_ar = (body.get("title_ar") or f"الوحدة {u_num}").strip()
                t_en = (body.get("title_en") or f"Unit {u_num}").strip()
                cur = conn.execute(
                    "INSERT INTO units (semester_id, unit_number, title_ar, title_en, sort_order, is_enabled) VALUES (?, ?, ?, ?, ?, 1)",
                    (sem_id, u_num, t_ar, t_en, u_num),
                )
                uid = cur.lastrowid
                section_defs = [
                    ("meanings", "المعاني", "Meanings", 1),
                    ("antonyms", "الأضداد", "Antonyms", 2),
                    ("vocabulary", "المفردات", "Vocabulary", 3),
                    ("reading", "القطع والفقرات", "Reading Passages", 4),
                    ("grammar", "القواعد", "Grammar", 5),
                    ("speaking", "التحدث", "Speaking", 6),
                    ("writing", "الكتابة", "Writing", 7),
                ]
                for sk, sar, sen, sord in section_defs:
                    conn.execute(
                        "INSERT INTO sections (unit_id, section_key, title_ar, title_en, sort_order, is_enabled) VALUES (?, ?, ?, ?, ?, 1)",
                        (uid, sk, sar, sen, sord),
                    )
                for lvl, lvl_ar, dist, dur in [
                    ("easy", "سهل", {"meanings": 5, "vocabulary": 5, "reading": 5, "grammar": 5, "writing": 5}, 25),
                    ("medium", "متوسط", {"meanings": 4, "vocabulary": 6, "reading": 6, "grammar": 6, "speaking": 3}, 30),
                    ("hard", "صعب", {"vocabulary": 5, "reading": 8, "grammar": 8, "speaking": 2, "writing": 2}, 35),
                ]:
                    conn.execute(
                        """INSERT INTO exams (scope_type, unit_id, semester_id, difficulty, title_ar, title_en,
                                              total_questions, duration_minutes, distribution_json, unit_ids_json, is_enabled)
                           VALUES ('unit_level', ?, ?, ?, ?, ?, 25, ?, ?, ?, 1)""",
                        (uid, sem_id, lvl, f"امتحان {t_ar} - المستوى {lvl_ar}", f"{t_en} - {lvl.title()} Exam", dur, json.dumps(dist), json.dumps([uid])),
                    )
                conn.commit()
                return self.send_json(201, {"id": uid, "unit_number": u_num})

            if path == "/api/admin/literature":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                cur = conn.execute(
                    """INSERT INTO literature_items (semester_id, topic, text_excerpt, question_text, options_json, correct_option, explanation, marks)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        int(body.get("semester_id") or 1),
                        body.get("topic") or "",
                        body.get("text_excerpt") or "",
                        body.get("question_text") or "",
                        json.dumps(body.get("options") or {}, ensure_ascii=False),
                        (body.get("correct_option") or "A").upper(),
                        body.get("explanation") or "",
                        float(body.get("marks") or 1.0),
                    ),
                )
                conn.commit()
                return self.send_json(201, {"id": cur.lastrowid})

            if path == "/api/admin/import-questions":
                adm = self.get_admin(conn)
                if not adm:
                    return self.send_json(401, {"error": "غير مصرح"})
                items = body.get("questions") or []
                before = active_question_count(conn)
                added = 0
                for q in items:
                    uid = int(q["unit_id"])
                    sid = int(q["section_id"])
                    sec = conn.execute("SELECT section_key FROM sections WHERE id = ?", (sid,)).fetchone()
                    if not sec:
                        continue
                    conn.execute(
                        """INSERT INTO questions (unit_id, section_id, skill_key, excerpt_text, question_text, options_json, correct_option, explanation, marks, answer_status)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            uid, sid, sec["section_key"], q.get("excerpt_text"), q["question_text"],
                            json.dumps(q["options"], ensure_ascii=False), (q.get("correct_option") or "").upper(),
                            q.get("explanation") or "", float(q.get("marks") or 1.0), q.get("answer_status") or "verified",
                        ),
                    )
                    added += 1
                after = active_question_count(conn)
                log_audit(conn, "bulk_import", "multiple", "multiple", before, after, adm["username"], f"imported={added}")
                conn.commit()
                return self.send_json(201, {"imported": added, "total_active_questions": after})

            return self.send_json(404, {"error": "المسار غير موجود"})
        finally:
            conn.close()

    def handle_api_put(self, path):
        conn = get_db()
        try:
            adm = self.get_admin(conn)
            if not adm:
                return self.send_json(401, {"error": "غير مصرح"})
            body = self.read_json()

            m = re.match(r"^/api/admin/questions/(\d+)$", path)
            if m:
                qid = int(m.group(1))
                existing = conn.execute("SELECT * FROM questions WHERE id = ?", (qid,)).fetchone()
                if not existing:
                    return self.send_json(404, {"error": "السؤال غير موجود"})
                before = active_question_count(conn)
                unit_id = int(body.get("unit_id", existing["unit_id"]))
                section_id = int(body.get("section_id", existing["section_id"]))
                sec = conn.execute("SELECT section_key FROM sections WHERE id = ?", (section_id,)).fetchone()
                skill_key = sec["section_key"] if sec else existing["skill_key"]
                opts_json = json.dumps(body["options"], ensure_ascii=False) if "options" in body else existing["options_json"]

                conn.execute(
                    """UPDATE questions SET
                        unit_id = ?, section_id = ?, skill_key = ?,
                        excerpt_text = ?, question_text = ?, options_json = ?,
                        correct_option = ?, explanation = ?, marks = ?,
                        answer_status = ?, duplicate_approved = ?
                       WHERE id = ?""",
                    (
                        unit_id, section_id, skill_key,
                        body.get("excerpt_text", existing["excerpt_text"]),
                        body.get("question_text", existing["question_text"]),
                        opts_json,
                        (body.get("correct_option", existing["correct_option"]) or "").upper(),
                        body.get("explanation", existing["explanation"]),
                        float(body.get("marks", existing["marks"])),
                        body.get("answer_status", existing["answer_status"]),
                        int(body.get("duplicate_approved", existing["duplicate_approved"])),
                        qid,
                    ),
                )
                after = active_question_count(conn)
                log_audit(conn, "edit_question", str(unit_id), skill_key, before, after, adm["username"], f"q_id={qid}")
                conn.commit()
                return self.send_json(200, {"ok": True, "total_active_questions": after})

            m = re.match(r"^/api/admin/exams/(\d+)$", path)
            if m:
                eid = int(m.group(1))
                ex = conn.execute("SELECT * FROM exams WHERE id = ?", (eid,)).fetchone()
                if not ex:
                    return self.send_json(404, {"error": "الامتحان غير موجود"})
                dist_json = json.dumps(body["distribution"], ensure_ascii=False) if "distribution" in body else ex["distribution_json"]
                conn.execute(
                    """UPDATE exams SET total_questions = ?, duration_minutes = ?, distribution_json = ?, is_enabled = ?
                       WHERE id = ?""",
                    (
                        int(body.get("total_questions", ex["total_questions"])),
                        int(body.get("duration_minutes", ex["duration_minutes"])),
                        dist_json,
                        int(body.get("is_enabled", ex["is_enabled"])),
                        eid,
                    ),
                )
                conn.commit()
                return self.send_json(200, {"ok": True})

            m = re.match(r"^/api/admin/passages/(.+)$", path)
            if m:
                pid = urllib.parse.unquote(m.group(1))
                conn.execute(
                    "UPDATE passages SET title = COALESCE(?, title), full_text = COALESCE(?, full_text) WHERE id = ?",
                    (body.get("title"), body.get("full_text"), pid),
                )
                conn.commit()
                return self.send_json(200, {"ok": True})

            m = re.match(r"^/api/admin/literature/(\d+)$", path)
            if m:
                lid = int(m.group(1))
                existing = conn.execute("SELECT * FROM literature_items WHERE id = ?", (lid,)).fetchone()
                if not existing:
                    return self.send_json(404, {"error": "غير موجود"})
                opts_json = json.dumps(body["options"], ensure_ascii=False) if "options" in body else existing["options_json"]
                conn.execute(
                    """UPDATE literature_items SET semester_id=?, topic=?, text_excerpt=?, question_text=?,
                       options_json=?, correct_option=?, explanation=?, marks=? WHERE id=?""",
                    (
                        int(body.get("semester_id", existing["semester_id"])),
                        body.get("topic", existing["topic"]),
                        body.get("text_excerpt", existing["text_excerpt"]),
                        body.get("question_text", existing["question_text"]),
                        opts_json,
                        (body.get("correct_option", existing["correct_option"]) or "").upper(),
                        body.get("explanation", existing["explanation"]),
                        float(body.get("marks", existing["marks"])),
                        lid,
                    ),
                )
                conn.commit()
                return self.send_json(200, {"ok": True})

            return self.send_json(404, {"error": "المسار غير موجود"})
        finally:
            conn.close()

    def handle_api_delete(self, path):
        conn = get_db()
        try:
            adm = self.get_admin(conn)
            if not adm:
                return self.send_json(401, {"error": "غير مصرح"})

            m = re.match(r"^/api/admin/questions/(\d+)$", path)
            if m:
                qid = int(m.group(1))
                existing = conn.execute("SELECT * FROM questions WHERE id = ?", (qid,)).fetchone()
                if not existing:
                    return self.send_json(404, {"error": "السؤال غير موجود"})
                before = active_question_count(conn)
                conn.execute("UPDATE questions SET is_deleted = 1 WHERE id = ?", (qid,))
                after = active_question_count(conn)
                log_audit(conn, "delete_question", str(existing["unit_id"]), existing["skill_key"], before, after, adm["username"], f"q_id={qid}")
                conn.commit()
                return self.send_json(200, {"ok": True, "total_active_questions": after})

            m = re.match(r"^/api/admin/literature/(\d+)$", path)
            if m:
                lid = int(m.group(1))
                conn.execute("UPDATE literature_items SET is_deleted = 1 WHERE id = ?", (lid,))
                conn.commit()
                return self.send_json(200, {"ok": True})

            return self.send_json(404, {"error": "المسار غير موجود"})
        finally:
            conn.close()


def main():
    server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), EnglishSpecialHandler)
    print(f"English Special server running on http://127.0.0.1:{PORT}")
    sys.stdout.flush()
    server.serve_forever()


if __name__ == "__main__":
    main()
