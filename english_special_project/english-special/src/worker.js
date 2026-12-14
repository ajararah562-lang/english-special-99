// English Special - Cloudflare Workers + D1 Backend

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

function randomHex(bytes = 24) {
  const arr = new Uint8Array(bytes);
  crypto.getRandomValues(arr);
  return Array.from(arr, (b) => b.toString(16).padStart(2, "0")).join("");
}

function generateRecoveryCode() {
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const pick = (n) => {
    const arr = new Uint8Array(n);
    crypto.getRandomValues(arr);
    return Array.from(arr, (b) => chars[b % chars.length]).join("");
  };
  return `ES-${pick(4)}-${pick(4)}`;
}

async function hashPassword(password, salt = null) {
  if (!salt) salt = randomHex(16);
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits(
    { name: "PBKDF2", salt: enc.encode(salt), iterations: 100000, hash: "SHA-256" },
    key,
    256
  );
  const hex = Array.from(new Uint8Array(bits), (b) => b.toString(16).padStart(2, "0")).join("");
  return `pbkdf2_sha256$100000$${salt}$${hex}`;
}

async function verifyPassword(password, stored) {
  try {
    const [algo, iters, salt, hex] = stored.split("$");
    if (algo !== "pbkdf2_sha256" || iters !== "100000") return false;
    const computed = await hashPassword(password, salt);
    return computed === stored;
  } catch {
    return false;
  }
}

function shuffle(arr) {
  const a = [...arr];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

async function getStudent(request, env) {
  const url = new URL(request.url);
  const token = request.headers.get("X-Device-Token") || url.searchParams.get("device_token") || "";
  if (!token) return null;
  return await env.DB.prepare("SELECT * FROM students WHERE device_token = ?").bind(token).first();
}

async function getAdmin(request, env) {
  const auth = request.headers.get("Authorization") || "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : request.headers.get("X-Admin-Token") || "";
  if (!token) return null;
  const sess = await env.DB.prepare("SELECT * FROM admin_sessions WHERE token = ?").bind(token).first();
  if (!sess) return null;
  if (new Date(sess.expires_at).getTime() < Date.now()) {
    await env.DB.prepare("DELETE FROM admin_sessions WHERE token = ?").bind(token).run();
    return null;
  }
  return await env.DB.prepare("SELECT * FROM admins WHERE username = ?").bind(sess.username).first();
}

async function activeQuestionCount(env) {
  const row = await env.DB.prepare(
    "SELECT COUNT(*) AS cnt FROM questions WHERE is_deleted = 0 AND (is_duplicate = 0 OR duplicate_approved = 1)"
  ).first();
  return row ? row.cnt : 0;
}

async function logAudit(env, action, unitName, sectionName, before, after, adminUser, details = "") {
  await env.DB.prepare(
    `INSERT INTO admin_audit_log (action, unit_name, section_name, before_count, after_count, delta, admin_username, details)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?)`
  )
    .bind(action, unitName, sectionName, before, after, after - before, adminUser, details)
    .run();
}


function normalizeOptions(raw) {
  if (Array.isArray(raw)) {
    const keys = ["A", "B", "C", "D", "E", "F"];
    return raw.map((item, i) => {
      if (item && typeof item === "object") {
        return [String(item.label || item.key || keys[i] || i + 1), String(item.text || "")];
      }
      return [keys[i] || String(i + 1), String(item)];
    });
  }
  if (raw && typeof raw === "object") return Object.entries(raw);
  return [];
}

async function buildAttemptQuestions(env, att) {
  const qids = JSON.parse(att.question_ids_json || "[]");
  const shuffledMap = JSON.parse(att.shuffled_options_json || "{}");
  let isLit = false;
  if (att.exam_id) {
    const ex = await env.DB.prepare("SELECT scope_type FROM exams WHERE id = ?").bind(att.exam_id).first();
    if (ex && ex.scope_type === "literature") isLit = true;
  }
  const out = [];
  for (let i = 0; i < qids.length; i++) {
    const qid = qids[i];
    if (isLit) {
      const row = await env.DB.prepare("SELECT * FROM literature_items WHERE id = ?").bind(qid).first();
      if (!row) continue;
      const opts = JSON.parse(row.options_json);
      const disp = shuffledMap[String(qid)];
      const optsOut = disp ? disp.map((o) => ({ key: o.display_key, text: o.text })) : normalizeOptions(opts).map(([k, v]) => ({ key: k, text: v }));
      out.push({
        index: i + 1, id: row.id, topic: row.topic, excerpt_text: row.text_excerpt,
        question_text: row.question_text, options: optsOut, marks: row.marks, skill_key: "literature", is_literature: true,
      });
    } else {
      const row = await env.DB.prepare(
        `SELECT q.*, p.title AS passage_title FROM questions q LEFT JOIN passages p ON q.passage_id = p.id WHERE q.id = ?`
      ).bind(qid).first();
      if (!row) continue;
      const opts = JSON.parse(row.options_json);
      const disp = shuffledMap[String(qid)];
      const optsOut = disp ? disp.map((o) => ({ key: o.display_key, text: o.text })) : normalizeOptions(opts).map(([k, v]) => ({ key: k, text: v }));
      out.push({
        index: i + 1, id: row.id, unit_id: row.unit_id, section_id: row.section_id, skill_key: row.skill_key,
        passage_id: row.passage_id, passage_title: row.passage_title, excerpt_text: row.excerpt_text,
        question_text: row.question_text, options: optsOut, marks: row.marks, difficulty: row.difficulty,
        source_page: row.source_page, original_q_num: row.original_q_num, answer_status: row.answer_status,
      });
    }
  }
  return out;
}

async function gradeAttempt(env, aid) {
  const att = await env.DB.prepare("SELECT * FROM attempts WHERE id = ?").bind(aid).first();
  if (!att) return null;
  if (att.status === "submitted") return att;

  const qids = JSON.parse(att.question_ids_json || "[]");
  const shuffledMap = JSON.parse(att.shuffled_options_json || "{}");
  const answers = JSON.parse(att.answers_json || "{}");
  let isLit = false;
  if (att.exam_id) {
    const ex = await env.DB.prepare("SELECT scope_type FROM exams WHERE id = ?").bind(att.exam_id).first();
    if (ex && ex.scope_type === "literature") isLit = true;
  }

  let correctCount = 0, wrongCount = 0, score = 0, maxScore = 0;
  for (const qid of qids) {
    const row = isLit
      ? await env.DB.prepare("SELECT correct_option, marks FROM literature_items WHERE id = ?").bind(qid).first()
      : await env.DB.prepare("SELECT correct_option, marks, answer_status FROM questions WHERE id = ?").bind(qid).first();
    if (!row) continue;
    const status = isLit ? "verified" : row.answer_status;
    if (status === "needs_review" || !row.correct_option) continue;
    const marks = Number(row.marks || 1);
    maxScore += marks;
    const selDisp = answers[String(qid)];
    let selOrig = selDisp;
    if (shuffledMap[String(qid)] && selDisp) {
      const found = shuffledMap[String(qid)].find((o) => o.display_key === selDisp);
      if (found) selOrig = found.orig_key;
    }
    if (selOrig === row.correct_option) {
      correctCount++;
      score += marks;
    } else {
      wrongCount++;
    }
  }
  const pct = maxScore > 0 ? Math.round((score / maxScore) * 10000) / 100 : 0;
  const durSec = Math.max(0, Math.floor((Date.now() - new Date(att.started_at).getTime()) / 1000));
  const nowStr = new Date().toISOString();
  await env.DB.prepare(
    `UPDATE attempts SET correct_count=?, wrong_count=?, score=?, max_score=?, percentage=?, duration_seconds=?, submitted_at=?, status='submitted' WHERE id=?`
  ).bind(correctCount, wrongCount, score, maxScore, pct, durSec, nowStr, aid).run();
  return await env.DB.prepare("SELECT * FROM attempts WHERE id = ?").bind(aid).first();
}

async function buildReviewItems(env, att) {
  const qids = JSON.parse(att.question_ids_json || "[]");
  const shuffledMap = JSON.parse(att.shuffled_options_json || "{}");
  const answers = JSON.parse(att.answers_json || "{}");
  let isLit = false;
  if (att.exam_id) {
    const ex = await env.DB.prepare("SELECT scope_type FROM exams WHERE id = ?").bind(att.exam_id).first();
    if (ex && ex.scope_type === "literature") isLit = true;
  }
  const items = [];
  for (let i = 0; i < qids.length; i++) {
    const qid = qids[i];
    const row = isLit
      ? await env.DB.prepare("SELECT * FROM literature_items WHERE id = ?").bind(qid).first()
      : await env.DB.prepare("SELECT * FROM questions WHERE id = ?").bind(qid).first();
    if (!row) continue;
    const opts = JSON.parse(row.options_json);
    const disp = shuffledMap[String(qid)];
    const selDisp = answers[String(qid)] || null;
    let corrDisp = row.correct_option;
    let optsOut;
    if (disp) {
      optsOut = disp.map((o) => ({ key: o.display_key, text: o.text }));
      const f = disp.find((o) => o.orig_key === row.correct_option);
      if (f) corrDisp = f.display_key;
    } else {
      optsOut = normalizeOptions(opts).map(([k, v]) => ({ key: k, text: v }));
    }
    const status = isLit ? "verified" : row.answer_status;
    items.push({
      index: i + 1, id: row.id, skill_key: isLit ? "literature" : row.skill_key,
      question_text: row.question_text, excerpt_text: isLit ? row.text_excerpt : row.excerpt_text,
      options: optsOut, selected_option: selDisp, correct_option: corrDisp,
      is_correct: status === "verified" ? selDisp === corrDisp : null,
      explanation: row.explanation || "", marks: row.marks, answer_status: status,
    });
  }
  return items;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method;

    if (!path.startsWith("/api/")) {
      return env.ASSETS.fetch(request);
    }

    try {
      if (method === "GET" && path === "/api/health") {
        return json({ ok: true, server_time: new Date().toISOString() });
      }

      if (method === "GET" && path === "/api/curriculum") {
        const sems = (await env.DB.prepare("SELECT * FROM semesters ORDER BY number").all()).results;
        const units = (await env.DB.prepare("SELECT * FROM units ORDER BY sort_order, unit_number").all()).results;
        const sections = (await env.DB.prepare("SELECT * FROM sections ORDER BY sort_order").all()).results;
        const exams = (await env.DB.prepare("SELECT * FROM exams ORDER BY id").all()).results;
        const counts = (await env.DB.prepare(
          `SELECT unit_id, section_id, COUNT(*) AS cnt FROM questions
           WHERE is_deleted = 0 AND (is_duplicate = 0 OR duplicate_approved = 1) GROUP BY unit_id, section_id`
        ).all()).results;
        const litCounts = (await env.DB.prepare(
          "SELECT semester_id, COUNT(*) AS cnt FROM literature_items WHERE is_deleted = 0 GROUP BY semester_id"
        ).all()).results;

        const secMap = {};
        const unitCountMap = {};
        for (const c of counts) {
          secMap[`${c.unit_id}:${c.section_id}`] = c.cnt;
          unitCountMap[c.unit_id] = (unitCountMap[c.unit_id] || 0) + c.cnt;
        }
        const litMap = {};
        for (const l of litCounts) litMap[l.semester_id] = l.cnt;

        for (const s of sections) s.question_count = secMap[`${s.unit_id}:${s.id}`] || 0;
        for (const u of units) {
          u.question_count = unitCountMap[u.id] || 0;
          u.sections = sections.filter((s) => s.unit_id === u.id);
        }
        for (const ex of exams) {
          ex.distribution = JSON.parse(ex.distribution_json || "{}");
          ex.unit_ids = JSON.parse(ex.unit_ids_json || "[]");
          if (ex.scope_type === "literature") ex.available_count = litMap[ex.semester_id] || 0;
        }
        return json({ semesters: sems, units, exams, total_active_questions: await activeQuestionCount(env) });
      }

      if (method === "POST" && path === "/api/students/register") {
        const body = await request.json();
        const fullName = (body.full_name || "").trim();
        const major = (body.major || "").trim();
        if (fullName.length < 2 || !major) return json({ error: "يرجى إدخال الاسم الكامل واختيار التخصص" }, 400);
        const token = randomHex(24);
        const code = generateRecoveryCode();
        const res = await env.DB.prepare(
          "INSERT INTO students (full_name, major, device_token, recovery_code) VALUES (?, ?, ?, ?)"
        ).bind(fullName, major, token, code).run();
        const st = await env.DB.prepare("SELECT * FROM students WHERE id = ?").bind(res.meta.last_row_id).first();
        return json({ device_token: token, student: { id: st.id, full_name: st.full_name, major: st.major, recovery_code: st.recovery_code } }, 201);
      }

      if (method === "POST" && path === "/api/students/recover") {
        const body = await request.json();
        const code = (body.recovery_code || "").trim().toUpperCase();
        const st = await env.DB.prepare("SELECT * FROM students WHERE UPPER(recovery_code) = ?").bind(code).first();
        if (!st) return json({ error: "رمز الاستعادة غير صحيح" }, 404);
        const token = randomHex(24);
        await env.DB.prepare("UPDATE students SET device_token = ? WHERE id = ?").bind(token, st.id).run();
        return json({ device_token: token, student: { id: st.id, full_name: st.full_name, major: st.major, recovery_code: st.recovery_code } });
      }

      if (method === "GET" && path === "/api/students/me") {
        const st = await getStudent(request, env);
        if (!st) return json({ error: "غير مسجل" }, 401);
        const stats = await env.DB.prepare(
          `SELECT COUNT(*) AS total_attempts,
                  SUM(CASE WHEN mode='exam' AND status='submitted' THEN 1 ELSE 0 END) AS exams_taken,
                  AVG(CASE WHEN mode='exam' AND status='submitted' THEN percentage END) AS avg_exam_pct
           FROM attempts WHERE student_id = ?`
        ).bind(st.id).first();
        return json({
          student: { id: st.id, full_name: st.full_name, major: st.major, recovery_code: st.recovery_code, created_at: st.created_at },
          stats: { total_attempts: stats.total_attempts || 0, exams_taken: stats.exams_taken || 0, avg_exam_pct: Math.round((stats.avg_exam_pct || 0) * 10) / 10 },
        });
      }

      if (method === "GET" && path === "/api/students/attempts") {
        const st = await getStudent(request, env);
        if (!st) return json({ error: "غير مسجل" }, 401);
        const rows = (await env.DB.prepare(
          `SELECT id, exam_id, mode, unit_id, section_id, title_snapshot, level_snapshot,
                  total_questions, correct_count, wrong_count, score, max_score, percentage,
                  duration_seconds, started_at, submitted_at, status
           FROM attempts WHERE student_id = ? ORDER BY id DESC`
        ).bind(st.id).all()).results;
        return json({ attempts: rows });
      }

      const attMatch = path.match(/^\/api\/students\/attempts\/(\d+)$/);
      if (method === "GET" && attMatch) {
        const st = await getStudent(request, env);
        if (!st) return json({ error: "غير مسجل" }, 401);
        const att = await env.DB.prepare("SELECT * FROM attempts WHERE id = ?").bind(Number(attMatch[1])).first();
        if (!att) return json({ error: "المحاولة غير موجودة" }, 404);
        if (att.student_id !== st.id) return json({ error: "لا يمكنك عرض نتائج طالب آخر" }, 403);
        if (att.status !== "submitted" && att.mode === "exam") return json({ error: "لا يمكن عرض الإجابات قبل تسليم الامتحان" }, 403);
        return json({ attempt: att, items: await buildReviewItems(env, att) });
      }

      if (method === "POST" && path === "/api/practice/start") {
        const st = await getStudent(request, env);
        if (!st) return json({ error: "يرجى تسجيل الدخول أولاً" }, 401);
        const body = await request.json();
        const unit = await env.DB.prepare(
          "SELECT u.*, sem.is_enabled AS sem_enabled FROM units u JOIN semesters sem ON u.semester_id = sem.id WHERE u.id = ?"
        ).bind(Number(body.unit_id)).first();
        const sec = await env.DB.prepare("SELECT * FROM sections WHERE id = ? AND unit_id = ?").bind(Number(body.section_id), Number(body.unit_id)).first();
        if (!unit || !sec) return json({ error: "الوحدة أو القسم غير موجود" }, 404);
        if (!unit.sem_enabled || !unit.is_enabled || !sec.is_enabled) return json({ error: "هذا القسم قريبًا 🔒 وسيتم تفعيله لاحقًا" }, 403);

        const qRows = (await env.DB.prepare(
          "SELECT id FROM questions WHERE unit_id = ? AND section_id = ? AND is_deleted = 0 AND (is_duplicate = 0 OR duplicate_approved = 1) ORDER BY id ASC"
        ).bind(unit.id, sec.id).all()).results;
        if (!qRows.length) return json({ error: "لا توجد أسئلة متاحة في هذا القسم حاليًا" }, 404);
        const qids = qRows.map((r) => r.id);
        const title = `${unit.title_en} - ${sec.title_ar} (${sec.title_en})`;
        const res = await env.DB.prepare(
          `INSERT INTO attempts (student_id, exam_id, mode, unit_id, section_id, title_snapshot, level_snapshot,
            question_ids_json, shuffled_options_json, answers_json, total_questions, started_at, status)
           VALUES (?, NULL, 'practice', ?, ?, ?, 'تدريب', ?, '{}', '{}', ?, ?, 'in_progress')`
        ).bind(st.id, unit.id, sec.id, title, JSON.stringify(qids), qids.length, new Date().toISOString()).run();
        const att = await env.DB.prepare("SELECT * FROM attempts WHERE id = ?").bind(res.meta.last_row_id).first();
        return json({ attempt_id: att.id, title, total_questions: qids.length, questions: await buildAttemptQuestions(env, att) }, 201);
      }

      if (method === "POST" && (path === "/api/practice/answer" || path === "/api/exams/answer")) {
        const st = await getStudent(request, env);
        if (!st) return json({ error: "غير مسجل" }, 401);
        const body = await request.json();
        const att = await env.DB.prepare("SELECT * FROM attempts WHERE id = ? AND student_id = ?").bind(Number(body.attempt_id), st.id).first();
        if (!att) return json({ error: "المحاولة غير موجودة" }, 404);
        if (att.status === "submitted") return json({ already_submitted: true, attempt: att });
        if (path === "/api/exams/answer" && att.expires_at && Date.now() > new Date(att.expires_at).getTime()) {
          const graded = await gradeAttempt(env, att.id);
          return json({ expired: true, attempt: graded, items: await buildReviewItems(env, graded) });
        }
        const answers = JSON.parse(att.answers_json || "{}");
        if (body.selected_option) answers[String(body.question_id)] = String(body.selected_option).trim().toUpperCase();
        await env.DB.prepare("UPDATE attempts SET answers_json = ? WHERE id = ?").bind(JSON.stringify(answers), att.id).run();
        return json({ ok: true, saved_count: Object.keys(answers).length });
      }

      if (method === "POST" && path === "/api/practice/check") {
        const st = await getStudent(request, env);
        if (!st) return json({ error: "غير مسجل" }, 401);
        const body = await request.json();
        const att = await env.DB.prepare("SELECT * FROM attempts WHERE id = ? AND student_id = ?").bind(Number(body.attempt_id), st.id).first();
        if (!att) return json({ error: "المحاولة غير موجودة" }, 404);
        const q = await env.DB.prepare("SELECT correct_option, explanation, answer_status FROM questions WHERE id = ?").bind(Number(body.question_id)).first();
        if (!q) return json({ error: "السؤال غير موجود" }, 404);
        const opt = (body.selected_option || "").trim().toUpperCase();
        const answers = JSON.parse(att.answers_json || "{}");
        if (opt) answers[String(body.question_id)] = opt;
        await env.DB.prepare("UPDATE attempts SET answers_json = ? WHERE id = ?").bind(JSON.stringify(answers), att.id).run();
        return json({
          is_correct: q.answer_status === "verified" ? opt === q.correct_option : null,
          correct_option: q.correct_option, explanation: q.explanation || "", answer_status: q.answer_status,
        });
      }

      if (method === "POST" && (path === "/api/practice/finish" || path === "/api/exams/submit")) {
        const st = await getStudent(request, env);
        if (!st) return json({ error: "غير مسجل" }, 401);
        const body = await request.json();
        const att = await env.DB.prepare("SELECT * FROM attempts WHERE id = ? AND student_id = ?").bind(Number(body.attempt_id), st.id).first();
        if (!att) return json({ error: "المحاولة غير موجودة" }, 404);
        if (body.answers && typeof body.answers === "object" && att.status !== "submitted") {
          const answers = JSON.parse(att.answers_json || "{}");
          for (const [k, v] of Object.entries(body.answers)) if (v) answers[String(k)] = String(v).trim().toUpperCase();
          await env.DB.prepare("UPDATE attempts SET answers_json = ? WHERE id = ?").bind(JSON.stringify(answers), att.id).run();
        }
        const graded = await gradeAttempt(env, att.id);
        return json({ attempt: graded, items: await buildReviewItems(env, graded) });
      }

      if (method === "POST" && path === "/api/exams/start") {
        const st = await getStudent(request, env);
        if (!st) return json({ error: "يرجى تسجيل الدخول أولاً" }, 401);
        const body = await request.json();
        const ex = await env.DB.prepare("SELECT * FROM exams WHERE id = ?").bind(Number(body.exam_id)).first();
        if (!ex) return json({ error: "الامتحان غير موجود" }, 404);
        if (!ex.is_enabled) return json({ error: "هذا الامتحان قريبًا 🔒 وسيتم تفعيله لاحقًا" }, 403);
        if (ex.semester_id) {
          const sem = await env.DB.prepare("SELECT is_enabled FROM semesters WHERE id = ?").bind(ex.semester_id).first();
          if (sem && !sem.is_enabled) return json({ error: "هذا الفصل قريبًا 🔒" }, 403);
        }
        if (ex.unit_id) {
          const un = await env.DB.prepare("SELECT is_enabled FROM units WHERE id = ?").bind(ex.unit_id).first();
          if (un && !un.is_enabled) return json({ error: "هذه الوحدة قريبًا 🔒" }, 403);
        }

        let qids = [];
        const optsById = {};
        const dist = JSON.parse(ex.distribution_json || "{}");
        const baseWhere = "is_deleted = 0 AND answer_status = 'verified' AND (is_duplicate = 0 OR duplicate_approved = 1)";

        if (ex.scope_type === "literature") {
          const rows = (await env.DB.prepare("SELECT id, options_json FROM literature_items WHERE semester_id = ? AND is_deleted = 0").bind(ex.semester_id).all()).results;
          const chosen = shuffle(rows).slice(0, ex.total_questions);
          qids = chosen.map((c) => c.id);
          for (const c of chosen) optsById[c.id] = JSON.parse(c.options_json);
        } else {
          if (ex.scope_type === "unit_level") {
            let chosen = [];
            for (const [skill, wantRaw] of Object.entries(dist)) {
              const want = Number(wantRaw);
              if (want <= 0) continue;
              const rows = (await env.DB.prepare(`SELECT id FROM questions WHERE unit_id = ? AND skill_key = ? AND ${baseWhere}`).bind(ex.unit_id, skill).all()).results;
              chosen.push(...shuffle(rows.map((r) => r.id)).slice(0, want));
            }
            qids = shuffle(chosen).slice(0, ex.total_questions);
          } else if (ex.scope_type === "writing") {
            let chosen = [];
            for (const [skill, wantRaw] of Object.entries(dist)) {
              const rows = (await env.DB.prepare(
                `SELECT q.id FROM questions q JOIN units u ON q.unit_id = u.id WHERE u.is_enabled = 1 AND q.skill_key = ? AND ${baseWhere}`
              ).bind(skill).all()).results;
              chosen.push(...shuffle(rows.map((r) => r.id)).slice(0, Number(wantRaw || 5)));
            }
            qids = shuffle(chosen).slice(0, ex.total_questions);
          } else if (ex.scope_type === "semester") {
            const unitIds = JSON.parse(ex.unit_ids_json || "[]");
            if (unitIds.length) {
              const ph = unitIds.map(() => "?").join(",");
              const rows = (await env.DB.prepare(`SELECT id FROM questions WHERE unit_id IN (${ph}) AND ${baseWhere}`).bind(...unitIds).all()).results;
              qids = shuffle(rows.map((r) => r.id)).slice(0, ex.total_questions);
            }
          }
          if (qids.length) {
            const ph = qids.map(() => "?").join(",");
            const rows = (await env.DB.prepare(`SELECT id, options_json FROM questions WHERE id IN (${ph})`).bind(...qids).all()).results;
            for (const r of rows) optsById[r.id] = JSON.parse(r.options_json);
          }
        }
        if (!qids.length) return json({ error: "لا توجد أسئلة كافية ومعتمدة لهذا الامتحان حاليًا" }, 404);

        const shuffledMap = {};
        const dispKeys = ["A", "B", "C", "D"];
        for (const qid of qids) {
          const pairs = shuffle(normalizeOptions(optsById[qid] || []));
          shuffledMap[String(qid)] = pairs.map(([origKey, text], i) => ({
            display_key: dispKeys[i] || origKey, orig_key: origKey, text,
          }));
        }
        const startedAt = new Date();
        const expiresAt = new Date(startedAt.getTime() + Number(ex.duration_minutes || 30) * 60000);
        const res = await env.DB.prepare(
          `INSERT INTO attempts (student_id, exam_id, mode, unit_id, section_id, title_snapshot, level_snapshot,
            question_ids_json, shuffled_options_json, answers_json, total_questions, started_at, expires_at, status)
           VALUES (?, ?, 'exam', ?, NULL, ?, ?, ?, ?, '{}', ?, ?, ?, 'in_progress')`
        ).bind(st.id, ex.id, ex.unit_id, ex.title_ar, ex.difficulty, JSON.stringify(qids), JSON.stringify(shuffledMap), qids.length, startedAt.toISOString(), expiresAt.toISOString()).run();
        const att = await env.DB.prepare("SELECT * FROM attempts WHERE id = ?").bind(res.meta.last_row_id).first();
        return json({
          attempt_id: att.id, title: ex.title_ar, title_en: ex.title_en, difficulty: ex.difficulty,
          duration_minutes: ex.duration_minutes, started_at: att.started_at, expires_at: att.expires_at,
          server_now: startedAt.toISOString(), total_questions: qids.length, questions: await buildAttemptQuestions(env, att),
        }, 201);
      }

      // Admin endpoints
      if (method === "POST" && path === "/api/admin/login") {
        const body = await request.json();
        const adm = await env.DB.prepare("SELECT * FROM admins WHERE username = ?").bind((body.username || "admin").trim()).first();
        if (!adm || !(await verifyPassword(body.password || "", adm.password_hash))) {
          return json({ error: "كلمة المرور غير صحيحة" }, 401);
        }
        const token = randomHex(32);
        const exp = new Date(Date.now() + 24 * 3600 * 1000).toISOString();
        await env.DB.prepare("INSERT INTO admin_sessions (token, username, expires_at) VALUES (?, ?, ?)").bind(token, adm.username, exp).run();
        return json({ token, username: adm.username, must_change_password: Boolean(adm.must_change_password) });
      }

      if (method === "POST" && path === "/api/admin/change-password") {
        const adm = await getAdmin(request, env);
        if (!adm) return json({ error: "غير مصرح" }, 401);
        const body = await request.json();
        if (!(await verifyPassword(body.current_password || "", adm.password_hash))) return json({ error: "كلمة المرور الحالية غير صحيحة" }, 400);
        if ((body.new_password || "").length < 8) return json({ error: "يجب أن تتكون كلمة المرور الجديدة من 8 أحرف على الأقل" }, 400);
        const newHash = await hashPassword(body.new_password);
        await env.DB.prepare("UPDATE admins SET password_hash = ?, must_change_password = 0, updated_at = ? WHERE id = ?")
          .bind(newHash, new Date().toISOString(), adm.id).run();
        return json({ ok: true, must_change_password: false });
      }

      if (method === "GET" && path === "/api/admin/overview") {
        const adm = await getAdmin(request, env);
        if (!adm) return json({ error: "غير مصرح" }, 401);
        const totalActive = await activeQuestionCount(env);
        const needsReview = (await env.DB.prepare("SELECT COUNT(*) AS cnt FROM questions WHERE is_deleted = 0 AND answer_status = 'needs_review'").first()).cnt;
        const dups = (await env.DB.prepare("SELECT COUNT(*) AS cnt FROM questions WHERE is_deleted = 0 AND is_duplicate = 1 AND duplicate_approved = 0").first()).cnt;
        const lit = (await env.DB.prepare("SELECT COUNT(*) AS cnt FROM literature_items WHERE is_deleted = 0").first()).cnt;
        const students = (await env.DB.prepare("SELECT COUNT(*) AS cnt FROM students").first()).cnt;
        const attempts = (await env.DB.prepare("SELECT COUNT(*) AS cnt FROM attempts WHERE status = 'submitted'").first()).cnt;
        const perUnit = (await env.DB.prepare(
          `SELECT u.id, u.unit_number, u.title_ar, u.title_en, u.semester_id, u.is_enabled, COUNT(q.id) AS active_count
           FROM units u LEFT JOIN questions q ON q.unit_id = u.id AND q.is_deleted = 0 AND (q.is_duplicate = 0 OR q.duplicate_approved = 1)
           GROUP BY u.id ORDER BY u.sort_order, u.unit_number`
        ).all()).results;
        const audit = (await env.DB.prepare("SELECT * FROM admin_audit_log ORDER BY id DESC LIMIT 40").all()).results;
        return json({
          must_change_password: Boolean(adm.must_change_password),
          live_counter: {
            total_active_questions: totalActive, needs_review_count: needsReview,
            duplicates_pending_count: dups, literature_count: lit,
            students_count: students, submitted_attempts_count: attempts,
          },
          per_unit: perUnit, audit_log: audit,
        });
      }

      if (method === "POST" && path === "/api/admin/toggle") {
        const adm = await getAdmin(request, env);
        if (!adm) return json({ error: "غير مصرح" }, 401);
        const body = await request.json();
        const tbl = { semester: "semesters", unit: "units", section: "sections", exam: "exams" }[body.target_type];
        if (!tbl) return json({ error: "نوع غير صالح" }, 400);
        const val = body.is_enabled ? 1 : 0;
        await env.DB.prepare(`UPDATE ${tbl} SET is_enabled = ? WHERE id = ?`).bind(val, Number(body.target_id)).run();
        const cnt = await activeQuestionCount(env);
        await logAudit(env, `toggle_${body.target_type}`, String(body.target_id), "", cnt, cnt, adm.username, `is_enabled=${val}`);
        return json({ ok: true, is_enabled: val });
      }

      return json({ error: "المسار غير موجود" }, 404);
    } catch (e) {
      return json({ error: e.message || "خطأ في الخادم" }, 500);
    }
  },
};
