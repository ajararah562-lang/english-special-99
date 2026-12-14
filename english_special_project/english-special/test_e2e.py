#!/usr/bin/env python3
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROD_DB = os.path.join(BASE_DIR, "english_special.db")
TEST_DB = os.path.join(BASE_DIR, "test_e2e.db")
PORT = 18080
BASE_URL = f"http://127.0.0.1:{PORT}"


def req(method, path, body=None, headers=None):
    url = BASE_URL + path
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            ctype = resp.headers.get("Content-Type", "")
            return resp.status, (json.loads(raw) if "application/json" in ctype else raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


def run_tests():
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)
    shutil.copyfile(PROD_DB, TEST_DB)

    env = os.environ.copy()
    env["ES_DB_PATH"] = TEST_DB
    env["PORT"] = str(PORT)

    proc = subprocess.Popen(
        [sys.executable, os.path.join(BASE_DIR, "server.py")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    results = []
    def check(name, cond, detail=""):
        results.append({"name": name, "passed": bool(cond), "detail": detail})
        status = "PASS" if cond else "FAIL"
        print(f"[{status}] {name} {('-> ' + detail) if detail else ''}")
        if not cond:
            raise AssertionError(f"Failed: {name} ({detail})")

    try:
        # Wait for server
        for _ in range(30):
            try:
                code, d = req("GET", "/api/health")
                if code == 200 and d.get("ok"):
                    break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("Server did not start")

        # 1. Static assets & Official Identity & No hardcoded password
        c, html = req("GET", "/")
        check("T1: Index HTML loads & contains Official Identity",
              c == 200 and "English Special" in html and "مؤسسة القوة" in html and "بإشراف الأستاذ حسان الحسن" in html)
        c, js = req("GET", "/app.js")
        check("T2: No admin password leaked in public HTML/JS",
              "Alaseri@2009" not in html and "Alaseri@2009" not in js)
        c, man = req("GET", "/manifest.json")
        check("T3: PWA manifest & service worker available", c == 200 and req("GET", "/sw.js")[0] == 200)

        # 2. Curriculum & Semester 1/2 isolation
        c, cur = req("GET", "/api/curriculum")
        check("T4: Curriculum API returns 200", c == 200)
        u_map = {u["unit_number"]: u for u in cur["units"]}
        check("T5: Unit 5 strictly in Semester 1, Units 6-10 in Semester 2",
              u_map[5]["semester_id"] == 1 and u_map[6]["semester_id"] == 2 and len(cur["units"]) == 10)
        check("T6: Active question count excludes unapproved duplicates",
              cur["total_active_questions"] == 1185, f"active={cur['total_active_questions']}")

        # 3. Student Registration & Recovery & Privacy
        c, st1 = req("POST", "/api/students/register", {"full_name": "أحمد خالد", "major": "العلوم الصحية – Health Sciences"})
        check("T7: Student 1 registration", c == 201 and bool(st1.get("device_token")))
        tok1 = st1["device_token"]
        rec1 = st1["student"]["recovery_code"]

        c, st2 = req("POST", "/api/students/register", {"full_name": "سارة محمود", "major": "الهندسة والتكنولوجيا – Engineering & Technology"})
        tok2 = st2["device_token"]

        c, me1 = req("GET", "/api/students/me", headers={"X-Device-Token": tok1})
        check("T8: Student persistence via device_token", c == 200 and me1["student"]["full_name"] == "أحمد خالد")

        # 4. Practice Mode + Unit Isolation + 10-line Excerpt
        u1_gram = next(s for s in u_map[1]["sections"] if s["section_key"] == "grammar")
        u2_gram = next(s for s in u_map[2]["sections"] if s["section_key"] == "grammar")
        u1_read = next(s for s in u_map[1]["sections"] if s["section_key"] == "reading")

        c, p1 = req("POST", "/api/practice/start", {"unit_id": u_map[1]["id"], "section_id": u1_gram["id"]}, {"X-Device-Token": tok1})
        check("T9: Unit 1 Grammar practice isolated to Unit 1",
              c == 201 and all(q["unit_id"] == u_map[1]["id"] and q["skill_key"] == "grammar" for q in p1["questions"]),
              f"count={len(p1['questions'])}")

        c, p2 = req("POST", "/api/practice/start", {"unit_id": u_map[2]["id"], "section_id": u2_gram["id"]}, {"X-Device-Token": tok1})
        check("T10: Unit 2 Grammar practice isolated to Unit 2",
              c == 201 and all(q["unit_id"] == u_map[2]["id"] and q["skill_key"] == "grammar" for q in p2["questions"]),
              f"count={len(p2['questions'])}")

        c, pr = req("POST", "/api/practice/start", {"unit_id": u_map[1]["id"], "section_id": u1_read["id"]}, {"X-Device-Token": tok1})
        has_excerpt = all(bool(q.get("excerpt_text")) and "\n" in q["excerpt_text"] for q in pr["questions"])
        check("T11: Unit 1 Reading questions include fixed multi-line excerpt", c == 201 and has_excerpt, f"count={len(pr['questions'])}")

        # Check practice answer & finish
        q0 = p1["questions"][0]
        c, chk = req("POST", "/api/practice/check", {"attempt_id": p1["attempt_id"], "question_id": q0["id"], "selected_option": "A"}, {"X-Device-Token": tok1})
        check("T12: Practice check returns feedback & explanation", c == 200 and "correct_option" in chk)
        c, fin = req("POST", "/api/practice/finish", {"attempt_id": p1["attempt_id"]}, {"X-Device-Token": tok1})
        check("T13: Practice finish grades and saves", c == 200 and fin["attempt"]["status"] == "submitted")

        # Privacy check: Student 2 cannot view Student 1's attempt
        c, _ = req("GET", f"/api/students/attempts/{p1['attempt_id']}", headers={"X-Device-Token": tok2})
        check("T14: Student privacy enforced (403 on other student's attempt)", c == 403)

        # Recovery check
        c, rec_res = req("POST", "/api/students/recover", {"recovery_code": rec1})
        check("T15: Account recovery with recovery_code succeeds", c == 200 and rec_res["student"]["full_name"] == "أحمد خالد")
        tok1 = rec_res["device_token"]

        # 5. Exams: Unit Level, Writing, Semester, Literature
        u1_easy = next(e for e in cur["exams"] if e["scope_type"] == "unit_level" and e["unit_id"] == u_map[1]["id"] and e["difficulty"] == "easy")
        c, ex1 = req("POST", "/api/exams/start", {"exam_id": u1_easy["id"]}, {"X-Device-Token": tok1})
        qids_ex1 = [q["id"] for q in ex1["questions"]]
        check("T16: Unit 1 Easy Exam draws 25 unique questions from Unit 1 only",
              c == 201 and len(qids_ex1) == 25 and len(set(qids_ex1)) == 25 and all(q["unit_id"] == u_map[1]["id"] for q in ex1["questions"]))
        check("T17: Exam questions hide correct_option before submission",
              all("correct_option" not in q for q in ex1["questions"]))

        # Submit exam
        ans_payload = {str(qid): "A" for qid in qids_ex1}
        c, sub = req("POST", "/api/exams/submit", {"attempt_id": ex1["attempt_id"], "answers": ans_payload}, {"X-Device-Token": tok1})
        check("T18: Exam server-side grading & submission", c == 200 and sub["attempt"]["status"] == "submitted" and sub["attempt"]["max_score"] == 25.0)

        # Writing, Semester 1, Literature 1 Exams
        wr_ex = next(e for e in cur["exams"] if e["scope_type"] == "writing")
        c, ex_w = req("POST", "/api/exams/start", {"exam_id": wr_ex["id"]}, {"X-Device-Token": tok1})
        check("T19: Writing Exam draws 25 questions", c == 201 and len(ex_w["questions"]) == 25)

        sem1_ex = next(e for e in cur["exams"] if e["scope_type"] == "semester" and e["semester_id"] == 1)
        c, ex_s1 = req("POST", "/api/exams/start", {"exam_id": sem1_ex["id"]}, {"X-Device-Token": tok1})
        sem1_unit_ids = {u["id"] for u in cur["units"] if u["semester_id"] == 1}
        check("T20: Semester 1 Exam draws strictly from Units 1-5",
              c == 201 and len(ex_s1["questions"]) == sem1_ex["total_questions"] and all(q["unit_id"] in sem1_unit_ids for q in ex_s1["questions"]))

        lit1_ex = next(e for e in cur["exams"] if e["scope_type"] == "literature" and e["semester_id"] == 1)
        c, ex_l1 = req("POST", "/api/exams/start", {"exam_id": lit1_ex["id"]}, {"X-Device-Token": tok1})
        check("T21: Literature Exam starts with literature items", c == 201 and len(ex_l1["questions"]) >= 1)

        # Timer expiry auto-submit test
        conn = sqlite3.connect(TEST_DB)
        conn.execute("UPDATE attempts SET expires_at = '2020-01-01T00:00:00Z' WHERE id = ?", (ex_w["attempt_id"],))
        conn.commit()
        conn.close()
        c, exp_res = req("POST", "/api/exams/answer", {"attempt_id": ex_w["attempt_id"], "question_id": ex_w["questions"][0]["id"], "selected_option": "B"}, {"X-Device-Token": tok1})
        check("T22: Expired exam auto-submits on server", c == 200 and exp_res.get("expired") is True and exp_res["attempt"]["status"] == "submitted")

        # 6. Admin Login, Forced Password Change, Live Counter, Audit Log, Coming Soon
        c, adm = req("POST", "/api/admin/login", {"username": "admin", "password": "Alaseri@2009"})
        check("T23: Admin login with initial password & must_change_password=True",
              c == 200 and adm["must_change_password"] is True)
        adm_tok = adm["token"]

        c, cp = req("POST", "/api/admin/change-password", {"current_password": "Alaseri@2009", "new_password": "NewStrong@2026"}, {"Authorization": f"Bearer {adm_tok}"})
        check("T24: Admin forced password change succeeds", c == 200 and cp["must_change_password"] is False)

        c, ov1 = req("GET", "/api/admin/overview", headers={"Authorization": f"Bearer {adm_tok}"})
        before_cnt = ov1["live_counter"]["total_active_questions"]

        # Add question -> live counter +1
        c, aq = req("POST", "/api/admin/questions", {
            "unit_id": u_map[1]["id"], "section_id": u1_gram["id"],
            "question_text": "Test live counter question?",
            "options": {"A": "Opt A", "B": "Opt B", "C": "Opt C", "D": "Opt D"},
            "correct_option": "A", "explanation": "Test",
        }, {"Authorization": f"Bearer {adm_tok}"})
        check("T25: Admin add question increments live counter", c == 201 and aq["total_active_questions"] == before_cnt + 1)

        # Delete question -> live counter -1
        c, dq = req("DELETE", f"/api/admin/questions/{aq['id']}", headers={"Authorization": f"Bearer {adm_tok}"})
        check("T26: Admin delete question decrements live counter", c == 200 and dq["total_active_questions"] == before_cnt)

        # Coming soon toggle enforced server-side
        c, _ = req("POST", "/api/admin/toggle", {"target_type": "unit", "target_id": u_map[2]["id"], "is_enabled": False}, {"Authorization": f"Bearer {adm_tok}"})
        check("T27: Admin disables Unit 2", c == 200)
        c, _ = req("POST", "/api/practice/start", {"unit_id": u_map[2]["id"], "section_id": u2_gram["id"]}, {"X-Device-Token": tok1})
        check("T28: Disabled unit blocked on server (403 Coming Soon)", c == 403)

        # Add Unit 11
        c, u11 = req("POST", "/api/admin/units", {"unit_number": 11, "title_ar": "الوحدة الحادية عشرة", "title_en": "Unit 11: Future", "semester_id": 2}, {"Authorization": f"Bearer {adm_tok}"})
        check("T29: Admin can add Unit 11+", c == 201 and u11["unit_number"] == 11)

        print(f"\nALL {len(results)} E2E TESTS PASSED!")
        return results
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)


if __name__ == "__main__":
    res = run_tests()
    with open(os.path.join(BASE_DIR, "test_results.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
