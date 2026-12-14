import sqlite3
import json
import os
import hashlib
import secrets

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "english_special.db")
SCHEMA_PATH = os.path.join(BASE_DIR, "schema.sql")
BANK_PATH = os.path.join(os.path.dirname(BASE_DIR), "final_bank.json")
SEED_SQL_PATH = os.path.join(BASE_DIR, "seed.sql")

def hash_password(password: str, salt: str = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000)
    return f"pbkdf2_sha256$100000${salt}${dk.hex()}"

def run():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        cur.executescript(f.read())

    # 1. Semesters
    cur.execute("INSERT INTO semesters (id, number, title_ar, title_en, is_enabled) VALUES (1, 1, 'الفصل الأول', 'First Semester', 1)")
    cur.execute("INSERT INTO semesters (id, number, title_ar, title_en, is_enabled) VALUES (2, 2, 'الفصل الثاني', 'Second Semester', 1)")

    # 2. Units 1-10 (Units 1-5 in Semester 1, Units 6-10 in Semester 2)
    unit_titles = {
        1: ("الوحدة الأولى", "Unit 1: Get the Message"),
        2: ("الوحدة الثانية", "Unit 2: Looking Ahead"),
        3: ("الوحدة الثالثة", "Unit 3: Influences"),
        4: ("الوحدة الرابعة", "Unit 4: Inside Story"),
        5: ("الوحدة الخامسة", "Unit 5: Making Sense of the Senses"),
        6: ("الوحدة السادسة", "Unit 6: Where We Live"),
        7: ("الوحدة السابعة", "Unit 7: Going Places"),
        8: ("الوحدة الثامنة", "Unit 8: Keeping Up"),
        9: ("الوحدة التاسعة", "Unit 9: Nature's Way"),
        10: ("الوحدة العاشرة", "Unit 10: Reaching Out"),
    }

    section_defs = [
        ("meanings", "المعاني", "Meanings", 1),
        ("antonyms", "الأضداد", "Antonyms", 2),
        ("vocabulary", "المفردات", "Vocabulary", 3),
        ("reading", "القطع والفقرات", "Reading Passages", 4),
        ("grammar", "القواعد", "Grammar", 5),
        ("speaking", "التحدث", "Speaking", 6),
        ("writing", "الكتابة", "Writing", 7),
    ]

    unit_id_map = {}
    section_id_map = {} # (unit_num, section_key) -> section_id

    for u_num in range(1, 11):
        sem_id = 1 if u_num <= 5 else 2
        t_ar, t_en = unit_titles[u_num]
        cur.execute(
            "INSERT INTO units (semester_id, unit_number, title_ar, title_en, sort_order, is_enabled) VALUES (?, ?, ?, ?, ?, 1)",
            (sem_id, u_num, t_ar, t_en, u_num),
        )
        uid = cur.lastrowid
        unit_id_map[u_num] = uid
        for s_key, s_ar, s_en, s_ord in section_defs:
            cur.execute(
                "INSERT INTO sections (unit_id, section_key, title_ar, title_en, sort_order, is_enabled) VALUES (?, ?, ?, ?, ?, 1)",
                (uid, s_key, s_ar, s_en, s_ord),
            )
            section_id_map[(u_num, s_key)] = cur.lastrowid

    # 3. Load final_bank.json
    with open(BANK_PATH, "r", encoding="utf-8") as f:
        bank = json.load(f)

    for p in bank["passages"]:
        cur.execute(
            "INSERT INTO passages (id, unit_id, title, full_text) VALUES (?, ?, ?, ?)",
            (p["id"], unit_id_map[p["unit"]], p["title"], p["full_text"]),
        )

    diffs = ["easy", "medium", "hard"]
    for idx, q in enumerate(bank["questions"]):
        uid = unit_id_map[q["unit"]]
        sid = section_id_map[(q["unit"], q["section"])]
        diff = diffs[idx % 3]
        cur.execute(
            """INSERT INTO questions (
                unit_id, section_id, skill_key, passage_id, excerpt_text,
                question_text, options_json, correct_option, explanation,
                marks, difficulty, source_page, original_q_num,
                answer_status, is_duplicate, duplicate_approved, flipped_from_original
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
            (
                uid, sid, q["section"], q.get("passage_id"), q.get("excerpt_text"),
                q["question_text"], json.dumps(q["options"], ensure_ascii=False),
                q.get("correct_option"), q.get("explanation", ""),
                1.0, diff, q.get("page"), q.get("num"),
                q.get("answer_status", "verified"),
                1 if q.get("is_duplicate") else 0,
                1 if q.get("flipped_from_original") else 0,
            ),
        )

    # 4. Exams
    # 4a. Unit Level Exams (Easy, Medium, Hard for Units 1-10)
    default_dist_easy = {"meanings": 5, "vocabulary": 5, "reading": 5, "grammar": 5, "writing": 5}
    default_dist_med = {"meanings": 4, "vocabulary": 6, "reading": 6, "grammar": 6, "speaking": 3}
    default_dist_hard = {"vocabulary": 5, "reading": 8, "grammar": 8, "speaking": 2, "writing": 2}

    for u_num in range(1, 11):
        uid = unit_id_map[u_num]
        sem_id = 1 if u_num <= 5 else 2
        for lvl, lvl_ar, dist, dur in [
            ("easy", "سهل", default_dist_easy, 25),
            ("medium", "متوسط", default_dist_med, 30),
            ("hard", "صعب", default_dist_hard, 35),
        ]:
            cur.execute(
                """INSERT INTO exams (scope_type, unit_id, semester_id, difficulty, title_ar, title_en, total_questions, duration_minutes, distribution_json, unit_ids_json, is_enabled)
                VALUES ('unit_level', ?, ?, ?, ?, ?, 25, ?, ?, ?, 1)""",
                (
                    uid, sem_id, lvl,
                    f"امتحان الوحدة {u_num} — المستوى {lvl_ar}",
                    f"Unit {u_num} Exam ({lvl.capitalize()})",
                    dur,
                    json.dumps(dist),
                    json.dumps([uid]),
                ),
            )

    # 4b. Independent Writing Exam (25 questions across 5 approved skills)
    cur.execute(
        """INSERT INTO exams (scope_type, unit_id, semester_id, difficulty, title_ar, title_en, total_questions, duration_minutes, distribution_json, unit_ids_json, is_enabled)
        VALUES ('writing', NULL, NULL, 'mixed', 'امتحان الكتابة الشامل', 'Comprehensive Writing Exam', 25, 35, ?, ?, 1)""",
        (
            json.dumps({"writing": 10, "grammar": 5, "vocabulary": 4, "meanings": 3, "reading": 3}),
            json.dumps([unit_id_map[1], unit_id_map[2], unit_id_map[3], unit_id_map[4]]),
        ),
    )

    # 4c. Semester 1 & Semester 2 Exams
    cur.execute(
        """INSERT INTO exams (scope_type, unit_id, semester_id, difficulty, title_ar, title_en, total_questions, duration_minutes, distribution_json, unit_ids_json, is_enabled)
        VALUES ('semester', NULL, 1, 'mixed', 'امتحان الفصل الأول الشامل', 'First Semester Comprehensive Exam', 40, 60, ?, ?, 1)""",
        (
            json.dumps({"meanings": 6, "vocabulary": 8, "reading": 10, "grammar": 10, "speaking": 3, "writing": 3}),
            json.dumps([unit_id_map[i] for i in range(1, 6)]),
        ),
    )
    cur.execute(
        """INSERT INTO exams (scope_type, unit_id, semester_id, difficulty, title_ar, title_en, total_questions, duration_minutes, distribution_json, unit_ids_json, is_enabled)
        VALUES ('semester', NULL, 2, 'mixed', 'امتحان الفصل الثاني الشامل', 'Second Semester Comprehensive Exam', 40, 60, ?, ?, 1)""",
        (
            json.dumps({"meanings": 6, "vocabulary": 8, "reading": 10, "grammar": 10, "speaking": 3, "writing": 3}),
            json.dumps([unit_id_map[i] for i in range(6, 11)]),
        ),
    )

    # 4d. Literature Exams (Semester 1 & Semester 2)
    cur.execute(
        """INSERT INTO exams (scope_type, unit_id, semester_id, difficulty, title_ar, title_en, total_questions, duration_minutes, distribution_json, unit_ids_json, is_enabled)
        VALUES ('literature', NULL, 1, 'mixed', 'امتحان الأدب — الفصل الأول', 'Literature Exam — First Semester', 10, 25, '{}', '[]', 1)"""
    )
    cur.execute(
        """INSERT INTO exams (scope_type, unit_id, semester_id, difficulty, title_ar, title_en, total_questions, duration_minutes, distribution_json, unit_ids_json, is_enabled)
        VALUES ('literature', NULL, 2, 'mixed', 'امتحان الأدب — الفصل الثاني', 'Literature Exam — Second Semester', 10, 25, '{}', '[]', 1)"""
    )

    # Seed initial Literature items (editable by Admin)
    lit_samples = [
        (1, "Semester 1 Literature — Poem", "I wandered lonely as a cloud / That floats on high o'er vales and hills...", "What literary device is used in 'I wandered lonely as a cloud'?", [{"label":"A","text":"Simile"},{"label":"B","text":"Alliteration"},{"label":"C","text":"Onomatopoeia"},{"label":"D","text":"Oxymoron"}], "A", "Comparing the speaker's wandering to a cloud using 'as' is a simile."),
        (1, "Semester 1 Literature — Prose", "In every age, storytelling preserves the collective wisdom of communities...", "What is the central theme emphasized in the excerpt?", [{"label":"A","text":"The preservation of cultural wisdom through stories"},{"label":"B","text":"The decline of modern technology"},{"label":"C","text":"Economic competition"},{"label":"D","text":"Urban architecture"}], "A", "The excerpt highlights storytelling preserving collective wisdom."),
        (2, "Semester 2 Literature — Drama", "All the world's a stage, / And all the men and women merely players...", "What metaphor does the speaker use to describe life?", [{"label":"A","text":"A theatre stage"},{"label":"B","text":"A stormy sea"},{"label":"C","text":"A quiet garden"},{"label":"D","text":"A distant mountain"}], "A", "The world is compared directly to a stage."),
        (2, "Semester 2 Literature — Novel", "Through perseverance and empathy, the protagonist learns to look beyond first impressions...", "Which character trait is central to the protagonist's growth?", [{"label":"A","text":"Empathy and perseverance"},{"label":"B","text":"Stubbornness"},{"label":"C","text":"Indifference"},{"label":"D","text":"Recklessness"}], "A", "The text explicitly highlights perseverance and empathy."),
    ]
    for sem_id, topic, excerpt, q_txt, opts, ans, exp in lit_samples:
        cur.execute(
            "INSERT INTO literature_items (semester_id, topic, text_excerpt, question_text, options_json, correct_option, explanation, marks) VALUES (?, ?, ?, ?, ?, ?, ?, 1.0)",
            (sem_id, topic, excerpt, q_txt, json.dumps(opts), ans, exp),
        )

    # 5. Admin account (Initial password: Alaseri@2009 — hashed with PBKDF2-SHA256, forced change on first login)
    admin_hash = hash_password("Alaseri@2009")
    cur.execute(
        "INSERT INTO admins (username, password_hash, must_change_password) VALUES ('admin', ?, 1)",
        (admin_hash,),
    )

    # 6. Initial Audit Log for PDF Import
    cur.execute(
        """INSERT INTO admin_audit_log (action, unit_name, section_name, before_count, after_count, delta, admin_username, details)
        VALUES ('pdf_import', 'Units 1–4', 'All Sections', 0, ?, ?, 'system', 'استيراد بنك الأسئلة الشامل (1209 أسئلة، 1207 معتمد، 2 للمراجعة، 24 مكرر مرصود)')""",
        (len(bank["questions"]), len(bank["questions"])),
    )

    conn.commit()

    # Export seed.sql for Cloudflare D1
    with open(SEED_SQL_PATH, "w", encoding="utf-8") as f:
        for line in conn.iterdump():
            if not line.startswith("BEGIN TRANSACTION") and not line.startswith("COMMIT") and "sqlite_sequence" not in line:
                f.write(f"{line}\n")

    conn.close()
    print(f"Seeded {DB_PATH} and exported {SEED_SQL_PATH} successfully!")

if __name__ == "__main__":
    run()
