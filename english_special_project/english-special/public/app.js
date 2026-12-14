// English Special - Frontend SPA & PWA Controller
const MAJORS = [
  { id: "العلوم الصحية – Health Sciences", icon: "🩺", ar: "العلوم الصحية", en: "Health Sciences" },
  { id: "الهندسة والتكنولوجيا – Engineering & Technology", icon: "⚙️", ar: "الهندسة والتكنولوجيا", en: "Engineering & Technology" },
  { id: "الأعمال – Business", icon: "💼", ar: "الأعمال", en: "Business" },
  { id: "اللغات والشريعة والقانون – Languages, Sharia & Law", icon: "⚖️", ar: "اللغات والشريعة والقانون", en: "Languages, Sharia & Law" },
];

const state = {
  view: "loading",
  deviceToken: localStorage.getItem("es_device_token") || "",
  adminToken: sessionStorage.getItem("es_admin_token") || "",
  student: null,
  stats: null,
  curriculum: null,
  selectedMajor: "",
  currentUnit: null,
  runner: null,
  timerInterval: null,
  reviewData: null,
  adminOverview: null,
  adminTab: "overview",
  adminQuestions: [],
  adminFilterUnit: "",
  adminFilterStatus: "",
  adminLitItems: [],
  deferredPrompt: null,
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function identityBannerHtml(titleAr, subtitleAr) {
  return `
    <div class="identity-banner">
      <div>
        <h2>${esc(titleAr)}</h2>
        <p><strong>English Special</strong> • <strong>مؤسسة القوة</strong> • <strong>بإشراف الأستاذ حسان الحسن</strong></p>
        ${subtitleAr ? `<p style="font-size:0.9rem; opacity:0.9;">${esc(subtitleAr)}</p>` : ""}
      </div>
      <span class="badge-gold">التوجيهي الأردني – جيل 2009</span>
    </div>
  `;
}

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  if (state.deviceToken) headers["X-Device-Token"] = state.deviceToken;
  if (state.adminToken) headers["Authorization"] = `Bearer ${state.adminToken}`;
  const res = await fetch(path, { ...opts, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `خطأ ${res.status}`);
  return data;
}

function stopTimer() {
  if (state.timerInterval) {
    clearInterval(state.timerInterval);
    state.timerInterval = null;
  }
}

async function init() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    state.deferredPrompt = e;
    const btn = document.getElementById("install-pwa-btn");
    if (btn) btn.style.display = "inline-flex";
  });
  document.getElementById("install-pwa-btn")?.addEventListener("click", async () => {
    if (!state.deferredPrompt) return;
    state.deferredPrompt.prompt();
    await state.deferredPrompt.userChoice;
    state.deferredPrompt = null;
    document.getElementById("install-pwa-btn").style.display = "none";
  });

  document.getElementById("main-nav")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-view]");
    if (!btn) return;
    const v = btn.getAttribute("data-view");
    stopTimer();
    if (v === "home") {
      state.view = state.student ? "home" : "register";
      render();
    } else if (v === "results") {
      loadResults();
    } else if (v === "admin") {
      state.view = "admin";
      if (state.adminToken) loadAdminOverview();
      else render();
    }
  });

  try {
    state.curriculum = await api("/api/curriculum");
  } catch (e) {
    console.error(e);
  }

  if (state.deviceToken) {
    try {
      const me = await api("/api/students/me");
      state.student = me.student;
      state.stats = me.stats;
      state.view = "home";
      document.getElementById("nav-results").style.display = "inline-flex";
    } catch {
      localStorage.removeItem("es_device_token");
      state.deviceToken = "";
      state.view = "register";
    }
  } else {
    state.view = "register";
  }
  render();
}

function render() {
  const root = document.getElementById("app-root");
  if (state.view === "register") root.innerHTML = renderRegister();
  else if (state.view === "home") root.innerHTML = renderHome();
  else if (state.view === "unit") root.innerHTML = renderUnit();
  else if (state.view === "runner") root.innerHTML = renderRunner();
  else if (state.view === "review") root.innerHTML = renderReview();
  else if (state.view === "results") root.innerHTML = renderResults();
  else if (state.view === "admin") root.innerHTML = renderAdmin();
  bindViewEvents();
}

function renderRegister() {
  return `
    ${identityBannerHtml("تسجيل الطالب الجديد", "سجّل اسمك وتخصصك مرة واحدة ليتم حفظ جميع نتائجك وتقدمك تلقائيًا")}
    <div class="grid-2">
      <div class="card">
        <h3 style="margin-top:0; color:var(--navy);">1. إنشاء ملف طالب جديد</h3>
        <label style="display:block; font-weight:700; margin-bottom:6px;">الاسم الكامل للطالب</label>
        <input class="input" id="reg-name" placeholder="مثال: أحمد محمد علي" />
        <label style="display:block; font-weight:700; margin:14px 0 8px;">اختر التخصص الدراسي (بطاقة واحدة)</label>
        <div class="grid-2" style="gap:10px;">
          ${MAJORS.map((m) => `
            <div class="major-card ${state.selectedMajor === m.id ? "selected" : ""}" data-major="${esc(m.id)}">
              <span class="major-icon">${m.icon}</span>
              <div class="major-ar">${esc(m.ar)}</div>
              <div class="major-en">${esc(m.en)}</div>
            </div>
          `).join("")}
        </div>
        <div id="reg-err" class="alert alert-danger" style="display:none;"></div>
        <button class="btn btn-gold" id="reg-submit" style="width:100%; margin-top:16px;">بدء الرحلة التعليمية وحفظ الحساب</button>
      </div>

      <div class="card">
        <h3 style="margin-top:0; color:var(--navy);">2. استعادة حساب من جهاز آخر</h3>
        <p style="color:var(--muted);">إذا كنت مسجلًا مسبقًا وتستخدم جهازًا أو متصفحًا جديدًا، أدخل رمز الاستعادة الخاص بك:</p>
        <input class="input ltr-block" id="rec-code" placeholder="ES-XXXX-XXXX" />
        <div id="rec-err" class="alert alert-danger" style="display:none;"></div>
        <button class="btn btn-primary" id="rec-submit" style="width:100%; margin-top:12px;">استعادة الحساب والنتائج</button>
      </div>
    </div>
  `;
}

function renderHome() {
  const st = state.student;
  const cur = state.curriculum || { semesters: [], units: [], exams: [] };
  const sems = cur.semesters || [];
  const units = cur.units || [];
  const exams = cur.exams || [];

  const renderSemester = (semNum) => {
    const sem = sems.find((s) => s.number === semNum) || { id: semNum, title_ar: semNum === 1 ? "الفصل الأول" : "الفصل الثاني", is_enabled: 1 };
    const semUnits = units.filter((u) => u.semester_id === sem.id);
    const semExams = exams.filter((e) => e.semester_id === sem.id && (e.scope_type === "semester" || e.scope_type === "literature"));
    return `
      <div class="card">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:14px;">
          <h3 style="margin:0; color:var(--navy);">${esc(sem.title_ar)} (${esc(sem.title_en || "")})</h3>
          ${!sem.is_enabled ? `<span class="badge-gold">قريبًا 🔒</span>` : ""}
        </div>
        <div class="grid-3">
          ${semUnits.map((u) => {
            const locked = !sem.is_enabled || !u.is_enabled;
            return `
              <div class="unit-card ${locked ? "disabled-card" : ""}">
                <div style="display:flex; justify-content:space-between; align-items:center;">
                  <strong style="color:var(--navy);">${esc(u.title_ar)}</strong>
                  ${locked ? `<span class="badge-gold">قريبًا 🔒</span>` : `<span style="font-size:0.8rem; color:var(--muted);">${u.question_count} سؤال</span>`}
                </div>
                <div class="ltr-block" style="font-size:0.9rem; color:var(--muted); margin:4px 0 12px;">${esc(u.title_en)}</div>
                <button class="btn btn-primary btn-sm open-unit-btn" data-unit-id="${u.id}" ${locked ? "disabled" : ""} style="width:100%;">
                  ${locked ? "قريبًا 🔒" : "دخول الوحدة والمهارات"}
                </button>
              </div>
            `;
          }).join("")}
        </div>
        <div style="margin-top:16px; display:flex; flex-wrap:wrap; gap:10px;">
          ${semExams.map((ex) => {
            const locked = !sem.is_enabled || !ex.is_enabled;
            return `
              <button class="btn btn-gold start-exam-btn" data-exam-id="${ex.id}" ${locked ? "disabled" : ""}>
                ${locked ? `🔒 ${esc(ex.title_ar)} (قريبًا)` : `📝 ${esc(ex.title_ar)}`}
              </button>
            `;
          }).join("")}
        </div>
      </div>
    `;
  };

  const writingExam = exams.find((e) => e.scope_type === "writing");

  return `
    ${identityBannerHtml(`مرحبًا ${st.full_name}`, `التخصص: ${st.major} | رمز استعادة الحساب: ${st.recovery_code}`)}
    <div class="grid-3" style="margin-bottom:18px;">
      <div class="card" style="margin:0; text-align:center;">
        <div style="color:var(--muted); font-size:0.9rem;">الامتحانات المقدمة</div>
        <div style="font-size:1.7rem; font-weight:800; color:var(--navy);">${state.stats?.exams_taken || 0}</div>
      </div>
      <div class="card" style="margin:0; text-align:center;">
        <div style="color:var(--muted); font-size:0.9rem;">إجمالي المحاولات</div>
        <div style="font-size:1.7rem; font-weight:800; color:var(--navy);">${state.stats?.total_attempts || 0}</div>
      </div>
      <div class="card" style="margin:0; text-align:center;">
        <div style="color:var(--muted); font-size:0.9rem;">معدل الامتحانات</div>
        <div style="font-size:1.7rem; font-weight:800; color:var(--gold-dark);">${state.stats?.avg_exam_pct || 0}%</div>
      </div>
    </div>

    ${writingExam ? `
      <div class="card" style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; border-right:5px solid var(--gold);">
        <div>
          <h3 style="margin:0; color:var(--navy);">✍️ ${esc(writingExam.title_ar)}</h3>
          <div style="color:var(--muted); font-size:0.9rem;">امتحان مستقل من ${writingExam.total_questions} سؤالًا موزعة على 5 مهارات معتمدة (${writingExam.duration_minutes} دقيقة)</div>
        </div>
        <button class="btn btn-gold start-exam-btn" data-exam-id="${writingExam.id}" ${!writingExam.is_enabled ? "disabled" : ""}>
          ${writingExam.is_enabled ? "بدء امتحان الكتابة" : "قريبًا 🔒"}
        </button>
      </div>
    ` : ""}

    ${renderSemester(1)}
    ${renderSemester(2)}
  `;
}

function renderUnit() {
  const u = state.currentUnit;
  if (!u) return renderHome();
  const unitExams = (state.curriculum?.exams || []).filter((e) => e.scope_type === "unit_level" && e.unit_id === u.id);
  return `
    ${identityBannerHtml(`${u.title_ar} — ${u.title_en}`, "اختر قسم المهارة للتدريب الفردي أو اختر مستوى الامتحان")}
    <div style="margin-bottom:14px;">
      <button class="btn btn-outline btn-sm" id="back-home-btn">→ العودة إلى الوحدات والفصول</button>
    </div>

    <div class="card">
      <h3 style="margin-top:0; color:var(--navy);">أقسام المهارات (تدريب مستقل لكل مهارة)</h3>
      <div class="grid-3">
        ${(u.sections || []).map((s) => {
          const locked = !u.is_enabled || !s.is_enabled;
          const empty = s.question_count === 0;
          return `
            <div class="section-pill ${locked || empty ? "disabled-card" : ""}">
              <div>
                <div style="font-weight:700; color:var(--navy);">${esc(s.title_ar)}</div>
                <div class="ltr-block" style="font-size:0.85rem; color:var(--muted);">${esc(s.title_en)} • ${s.question_count} سؤال</div>
              </div>
              <button class="btn btn-primary btn-sm start-practice-btn" data-unit-id="${u.id}" data-section-id="${s.id}" ${locked || empty ? "disabled" : ""}>
                ${locked ? "قريبًا 🔒" : empty ? "لا توجد أسئلة" : "تدريب"}
              </button>
            </div>
          `;
        }).join("")}
      </div>
    </div>

    <div class="card">
      <h3 style="margin-top:0; color:var(--navy);">امتحانات المستويات الثلاثة للوحدة</h3>
      <div class="grid-3">
        ${unitExams.map((ex) => {
          const locked = !u.is_enabled || !ex.is_enabled;
          return `
            <div class="unit-card ${locked ? "disabled-card" : ""}">
              <strong style="color:var(--navy);">${esc(ex.title_ar)}</strong>
              <div style="font-size:0.85rem; color:var(--muted); margin:6px 0 12px;">
                ${ex.total_questions} سؤالًا عشوائيًا • ${ex.duration_minutes} دقيقة
              </div>
              <button class="btn btn-gold btn-sm start-exam-btn" data-exam-id="${ex.id}" ${locked ? "disabled" : ""} style="width:100%;">
                ${locked ? "قريبًا 🔒" : "بدء الامتحان"}
              </button>
            </div>
          `;
        }).join("")}
      </div>
    </div>
  `;
}

function renderRunner() {
  const r = state.runner;
  if (!r || !r.questions.length) return `<div class="card">لا توجد أسئلة</div>`;
  const q = r.questions[r.currentIndex];
  const selected = r.answers[String(q.id)] || "";
  const checked = r.checked[String(q.id)];

  return `
    <div class="runner-header">
      <div>
        <div style="font-weight:800; color:var(--gold);">${esc(r.title)}</div>
        <div style="font-size:0.85rem;">السؤال ${r.currentIndex + 1} من ${r.questions.length} • العلامة: ${q.marks || 1}</div>
      </div>
      <div style="display:flex; align-items:center; gap:10px;">
        ${r.mode === "exam" ? `<div class="timer-box" id="exam-timer">--:--</div>` : `<span class="badge-gold">وضع التدريب (بدون مؤقت)</span>`}
        <button class="btn btn-danger btn-sm" id="finish-runner-btn">${r.mode === "exam" ? "تسليم الامتحان" : "إنهاء التدريب"}</button>
      </div>
    </div>

    <div class="card">
      ${q.source_page ? `<div style="font-size:0.8rem; color:var(--muted); margin-bottom:6px;">المصدر: صفحة ${q.source_page} ${q.original_q_num ? `• سؤال ${q.original_q_num}` : ""} ${q.answer_status === "needs_review" ? "• ⚠️ قيد المراجعة" : ""}</div>` : ""}

      <!-- 1. Question Text -->
      <div class="ltr-block" style="font-size:1.12rem; font-weight:700; color:var(--navy); margin-bottom:10px;">
        ${esc(q.question_text)}
      </div>

      <!-- 2. Fixed 10-line Passage Excerpt (if reading/literature) -->
      ${q.excerpt_text ? `
        <div style="font-size:0.85rem; font-weight:700; color:var(--navy); margin-top:8px;">
          ${q.passage_title ? `📖 ${esc(q.passage_title)} (النص المخصص للسؤال):` : "📖 النص المرفق:"}
        </div>
        <div class="passage-excerpt-box ltr-block">${esc(q.excerpt_text)}</div>
      ` : ""}

      <!-- 3. Options (Manual selection only - NEVER auto-advances) -->
      <div style="margin-top:16px;">
        ${q.options.map((o) => {
          let cls = "option-item ltr-block";
          if (selected === o.key) cls += " selected";
          if (checked) {
            if (o.key === checked.correct_option) cls += " correct";
            else if (selected === o.key && !checked.is_correct) cls += " wrong";
          }
          return `
            <div class="${cls}" data-opt-key="${esc(o.key)}">
              <div class="option-key">${esc(o.key)}</div>
              <div style="flex:1;">${esc(o.text)}</div>
            </div>
          `;
        }).join("")}
      </div>

      ${r.mode === "practice" ? `
        <div style="margin-top:12px;">
          <button class="btn btn-gold btn-sm" id="check-practice-btn" ${!selected ? "disabled" : ""}>تحقق من الإجابة</button>
        </div>
      ` : ""}

      ${checked ? `
        <div class="alert ${checked.is_correct ? "alert-success" : "alert-danger"}">
          ${checked.is_correct ? "✔️ إجابة صحيحة!" : checked.answer_status === "needs_review" ? "⚠️ هذا السؤال قيد مراجعة المشرف." : `❌ إجابة غير صحيحة. الإجابة الصحيحة: ${esc(checked.correct_option)}`}
          ${checked.explanation ? `<div class="ltr-block" style="margin-top:6px; font-weight:400;">${esc(checked.explanation)}</div>` : ""}
        </div>
      ` : ""}

      <!-- 4. Manual Prev / Next Navigation -->
      <div style="display:flex; justify-content:space-between; align-items:center; margin-top:20px; padding-top:14px; border-top:1px solid var(--border);">
        <button class="btn btn-outline" id="prev-q-btn" ${r.currentIndex === 0 ? "disabled" : ""}>→ السؤال السابق</button>
        <span style="font-weight:700; color:var(--muted);">تمت الإجابة على ${Object.keys(r.answers).length} من ${r.questions.length}</span>
        <button class="btn btn-primary" id="next-q-btn" ${r.currentIndex >= r.questions.length - 1 ? "disabled" : ""}>السؤال التالي ←</button>
      </div>
    </div>

    <div class="card">
      <div style="font-weight:700; color:var(--navy);">شبكة أرقام الأسئلة (تنقل يدوي مباشر)</div>
      <div class="q-grid">
        ${r.questions.map((item, idx) => {
          const isAns = Boolean(r.answers[String(item.id)]);
          const isCur = idx === r.currentIndex;
          return `<button class="q-num-btn ${isAns ? "answered" : ""} ${isCur ? "current" : ""}" data-jump-idx="${idx}">${idx + 1}</button>`;
        }).join("")}
      </div>
    </div>
  `;
}

function renderReview() {
  const data = state.reviewData;
  if (!data) return renderHome();
  const att = data.attempt;
  const items = data.items || [];
  return `
    ${identityBannerHtml("نتيجة المحاولة والتصحيح الآلي", `${att.title_snapshot} • الطالب: ${state.student?.full_name || ""}`)}
    <div class="grid-4" style="margin-bottom:18px;">
      <div class="card" style="margin:0; text-align:center;">
        <div style="color:var(--muted);">العلامة</div>
        <div style="font-size:1.6rem; font-weight:800; color:var(--navy);">${att.score} / ${att.max_score}</div>
      </div>
      <div class="card" style="margin:0; text-align:center;">
        <div style="color:var(--muted);">النسبة المئوية</div>
        <div style="font-size:1.6rem; font-weight:800; color:var(--gold-dark);">${att.percentage}%</div>
      </div>
      <div class="card" style="margin:0; text-align:center;">
        <div style="color:var(--muted);">إجابات صحيحة</div>
        <div style="font-size:1.6rem; font-weight:800; color:var(--success);">${att.correct_count}</div>
      </div>
      <div class="card" style="margin:0; text-align:center;">
        <div style="color:var(--muted);">إجابات خاطئة</div>
        <div style="font-size:1.6rem; font-weight:800; color:var(--danger);">${att.wrong_count}</div>
      </div>
    </div>
    <div style="margin-bottom:14px; display:flex; gap:10px;">
      <button class="btn btn-primary btn-sm" id="review-home-btn">العودة للرئيسية</button>
      <button class="btn btn-outline btn-sm" id="review-results-btn">سجل جميع النتائج</button>
    </div>
    ${items.map((it) => `
      <div class="card" style="border-right:5px solid ${it.is_correct ? "var(--success)" : it.answer_status === "needs_review" ? "var(--warning)" : "var(--danger)"};">
        <div style="font-weight:700; margin-bottom:6px;">سؤال ${it.index}</div>
        <div class="ltr-block" style="font-weight:700; color:var(--navy);">${esc(it.question_text)}</div>
        ${it.excerpt_text ? `<div class="passage-excerpt-box ltr-block">${esc(it.excerpt_text)}</div>` : ""}
        <div class="ltr-block" style="margin-top:10px; font-size:0.92rem;">
          <div>إجابتك: <strong>${esc(it.selected_option || "لم تجب")}</strong> • الإجابة الصحيحة: <strong style="color:var(--success);">${esc(it.correct_option || "قيد المراجعة")}</strong></div>
          ${it.explanation ? `<div style="margin-top:6px; color:var(--muted);">${esc(it.explanation)}</div>` : ""}
        </div>
      </div>
    `).join("")}
  `;
}

function renderResults() {
  const attempts = state.attemptsList || [];
  return `
    ${identityBannerHtml("سجل نتائجي وتقدمي", `الطالب: ${state.student?.full_name || ""} • التخصص: ${state.student?.major || ""}`)}
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>العنوان</th>
              <th>النوع</th>
              <th>العلامة</th>
              <th>النسبة</th>
              <th>الحالة</th>
              <th>التفاصيل</th>
            </tr>
          </thead>
          <tbody>
            ${attempts.length === 0 ? `<tr><td colspan="6" style="text-align:center;">لا توجد محاولات مسجلة بعد.</td></tr>` : attempts.map((a) => `
              <tr>
                <td>${esc(a.title_snapshot)}</td>
                <td>${a.mode === "exam" ? "امتحان" : "تدريب"}</td>
                <td>${a.score} / ${a.max_score}</td>
                <td><strong>${a.percentage}%</strong></td>
                <td>${a.status === "submitted" ? "مكتمل" : "قيد التنفيذ"}</td>
                <td>
                  ${a.status === "submitted" ? `<button class="btn btn-outline btn-sm view-attempt-btn" data-aid="${a.id}">مراجعة</button>` : "—"}
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderAdmin() {
  if (!state.adminToken) {
    return `
      ${identityBannerHtml("لوحة تحكم المشرف", "دخول محمي للإدارة والتحكم ببنك الأسئلة والامتحانات")}
      <div class="card" style="max-width:440px; margin:20px auto;">
        <h3 style="margin-top:0; color:var(--navy);">تسجيل دخول المشرف</h3>
        <label style="display:block; font-weight:700; margin-bottom:6px;">اسم المستخدم</label>
        <input class="input ltr-block" id="adm-user" value="admin" />
        <label style="display:block; font-weight:700; margin:12px 0 6px;">كلمة المرور</label>
        <input class="input ltr-block" id="adm-pass" type="password" placeholder="••••••••" />
        <div id="adm-err" class="alert alert-danger" style="display:none;"></div>
        <button class="btn btn-primary" id="adm-login-btn" style="width:100%; margin-top:14px;">دخول المشرف</button>
      </div>
    `;
  }

  const ov = state.adminOverview;
  if (!ov) return `<div class="card">جارٍ تحميل بيانات لوحة المشرف...</div>`;

  if (ov.must_change_password) {
    return `
      ${identityBannerHtml("تغيير كلمة مرور المشرف الإجباري", "يرجى تغيير كلمة المرور الافتراضية فورًا لتأمين لوحة التحكم")}
      <div class="card" style="max-width:460px; margin:20px auto;">
        <h3 style="margin-top:0; color:var(--danger);">تحديث كلمة المرور</h3>
        <label>كلمة المرور الحالية</label>
        <input class="input ltr-block" id="cp-old" type="password" />
        <label style="display:block; margin-top:10px;">كلمة المرور الجديدة (8 أحرف على الأقل)</label>
        <input class="input ltr-block" id="cp-new" type="password" />
        <div id="cp-err" class="alert alert-danger" style="display:none;"></div>
        <button class="btn btn-gold" id="cp-submit" style="width:100%; margin-top:14px;">حفظ كلمة المرور الجديدة</button>
      </div>
    `;
  }

  const lc = ov.live_counter;
  const cur = state.curriculum || { semesters: [], units: [], exams: [] };

  return `
    ${identityBannerHtml("لوحة تحكم المشرف", "إدارة بنك الأسئلة، عداد الأسئلة التلقائي، التفعيل والإيقاف، ومراجعة الأسئلة")}
    <div style="display:flex; flex-wrap:wrap; gap:8px; margin-bottom:16px;">
      <button class="btn ${state.adminTab === "overview" ? "btn-gold" : "btn-outline"} btn-sm adm-tab-btn" data-tab="overview">العداد التلقائي والتفعيل</button>
      <button class="btn ${state.adminTab === "questions" ? "btn-gold" : "btn-outline"} btn-sm adm-tab-btn" data-tab="questions">بنك الأسئلة والمراجعة</button>
      <button class="btn ${state.adminTab === "literature" ? "btn-gold" : "btn-outline"} btn-sm adm-tab-btn" data-tab="literature">بنك الأدب</button>
      <button class="btn btn-outline btn-sm" id="adm-backup-btn">تصدير نسخة احتياطية JSON</button>
      <button class="btn btn-danger btn-sm" id="adm-logout-btn">تسجيل خروج</button>
    </div>

    ${state.adminTab === "overview" ? `
      <div class="grid-3" style="margin-bottom:16px;">
        <div class="card" style="margin:0; text-align:center;">
          <div style="color:var(--muted);">عداد الأسئلة التلقائي الفعّال</div>
          <div style="font-size:2rem; font-weight:800; color:var(--navy);">${lc.total_active_questions}</div>
        </div>
        <div class="card" style="margin:0; text-align:center;">
          <div style="color:var(--muted);">أسئلة بحاجة لمراجعة</div>
          <div style="font-size:2rem; font-weight:800; color:var(--warning);">${lc.needs_review_count}</div>
        </div>
        <div class="card" style="margin:0; text-align:center;">
          <div style="color:var(--muted);">الطلاب / المحاولات المكتملة</div>
          <div style="font-size:2rem; font-weight:800; color:var(--gold-dark);">${lc.students_count} / ${lc.submitted_attempts_count}</div>
        </div>
      </div>

      <div class="card">
        <h3 style="margin-top:0; color:var(--navy);">التحكم في التفعيل والإيقاف (قريبًا 🔒) + إضافة وحدة جديدة</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>الوحدة</th><th>الفصل</th><th>الأسئلة الفعالة</th><th>الحالة</th><th>تحكم</th></tr></thead>
            <tbody>
              ${(cur.units || []).map((u) => `
                <tr>
                  <td>${esc(u.title_ar)} (${esc(u.title_en)})</td>
                  <td>الفصل ${u.semester_id}</td>
                  <td>${u.question_count}</td>
                  <td>${u.is_enabled ? "مفعّلة" : "قريبًا 🔒"}</td>
                  <td>
                    <button class="btn btn-sm ${u.is_enabled ? "btn-danger" : "btn-success"} toggle-entity-btn"
                      data-type="unit" data-id="${u.id}" data-val="${u.is_enabled ? 0 : 1}">
                      ${u.is_enabled ? "إيقاف (قريبًا)" : "تفعيل"}
                    </button>
                  </td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
        <div style="margin-top:14px; display:flex; flex-wrap:wrap; gap:8px; align-items:center;">
          <input class="input" id="new-unit-num" type="number" placeholder="رقم الوحدة (مثلاً 11)" style="width:160px;" />
          <input class="input" id="new-unit-ar" placeholder="الاسم بالعربية" style="width:200px;" />
          <input class="input ltr-block" id="new-unit-en" placeholder="Unit 11 Title" style="width:200px;" />
          <button class="btn btn-primary btn-sm" id="add-unit-btn">+ إضافة وحدة جديدة</button>
        </div>
      </div>

      <div class="card">
        <h3 style="margin-top:0; color:var(--navy);">سجل تدقيق العداد التلقائي (Audit Log)</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>العملية</th><th>الوحدة</th><th>القسم</th><th>قبل</th><th>بعد</th><th>التغيير</th><th>الوقت</th></tr></thead>
            <tbody>
              ${(ov.audit_log || []).map((a) => `
                <tr>
                  <td>${esc(a.action)}</td>
                  <td>${esc(a.unit_name)}</td>
                  <td>${esc(a.section_name)}</td>
                  <td>${a.before_count}</td>
                  <td>${a.after_count}</td>
                  <td><strong>${a.delta >= 0 ? `+${a.delta}` : a.delta}</strong></td>
                  <td class="ltr-block">${esc(a.created_at)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    ` : ""}

    ${state.adminTab === "questions" ? `
      <div class="card">
        <h3 style="margin-top:0; color:var(--navy);">إضافة سؤال جديد</h3>
        <div class="grid-3">
          <select id="aq-unit">
            ${(cur.units || []).map((u) => `<option value="${u.id}">${esc(u.title_ar)} - ${esc(u.title_en)}</option>`).join("")}
          </select>
          <select id="aq-section"></select>
          <select id="aq-correct">
            <option value="A">الإجابة الصحيحة: A</option>
            <option value="B">الإجابة الصحيحة: B</option>
            <option value="C">الإجابة الصحيحة: C</option>
            <option value="D">الإجابة الصحيحة: D</option>
          </select>
        </div>
        <textarea class="input ltr-block" id="aq-text" rows="2" placeholder="Question text..." style="margin-top:10px;"></textarea>
        <div class="grid-2" style="margin-top:8px;">
          <input class="input ltr-block" id="aq-a" placeholder="Option A" />
          <input class="input ltr-block" id="aq-b" placeholder="Option B" />
          <input class="input ltr-block" id="aq-c" placeholder="Option C" />
          <input class="input ltr-block" id="aq-d" placeholder="Option D" />
        </div>
        <button class="btn btn-gold btn-sm" id="aq-submit" style="margin-top:10px;">حفظ السؤال وتحديث العداد</button>
      </div>

      <div class="card">
        <div style="display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:12px;">
          <select id="filter-status" style="width:220px;">
            <option value="">كل الأسئلة</option>
            <option value="needs_review" ${state.adminFilterStatus === "needs_review" ? "selected" : ""}>بحاجة لمراجعة فقط</option>
          </select>
          <button class="btn btn-primary btn-sm" id="refresh-qs-btn">تحديث القائمة</button>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>#</th><th>الوحدة / القسم</th><th>السؤال</th><th>الإجابة</th><th>الحالة</th><th>إجراء</th></tr></thead>
            <tbody>
              ${(state.adminQuestions || []).map((q) => `
                <tr>
                  <td>${q.id}</td>
                  <td>Unit ${q.unit_number} / ${esc(q.section_key)}</td>
                  <td class="ltr-block" style="max-width:380px;">${esc(q.question_text.slice(0, 120))}</td>
                  <td>${esc(q.correct_option || "—")}</td>
                  <td>${esc(q.answer_status)}</td>
                  <td><button class="btn btn-danger btn-sm del-q-btn" data-qid="${q.id}">حذف</button></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    ` : ""}

    ${state.adminTab === "literature" ? `
      <div class="card">
        <h3 style="margin-top:0; color:var(--navy);">أسئلة الأدب (الفصل الأول والثاني)</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>#</th><th>الفصل</th><th>الموضوع</th><th>السؤال</th><th>الإجابة</th></tr></thead>
            <tbody>
              ${(state.adminLitItems || []).map((l) => `
                <tr>
                  <td>${l.id}</td>
                  <td>الفصل ${l.semester_id}</td>
                  <td class="ltr-block">${esc(l.topic)}</td>
                  <td class="ltr-block">${esc(l.question_text)}</td>
                  <td>${esc(l.correct_option)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    ` : ""}
  `;
}

function bindViewEvents() {
  // Registration
  document.querySelectorAll("[data-major]").forEach((el) => {
    el.addEventListener("click", () => {
      state.selectedMajor = el.getAttribute("data-major");
      render();
    });
  });

  document.getElementById("reg-submit")?.addEventListener("click", async () => {
    const name = document.getElementById("reg-name").value.trim();
    const errEl = document.getElementById("reg-err");
    try {
      const res = await api("/api/students/register", {
        method: "POST",
        body: JSON.stringify({ full_name: name, major: state.selectedMajor }),
      });
      localStorage.setItem("es_device_token", res.device_token);
      state.deviceToken = res.device_token;
      state.student = res.student;
      state.stats = { total_attempts: 0, exams_taken: 0, avg_exam_pct: 0 };
      document.getElementById("nav-results").style.display = "inline-flex";
      state.view = "home";
      render();
    } catch (e) {
      errEl.textContent = e.message;
      errEl.style.display = "block";
    }
  });

  document.getElementById("rec-submit")?.addEventListener("click", async () => {
    const code = document.getElementById("rec-code").value.trim();
    const errEl = document.getElementById("rec-err");
    try {
      const res = await api("/api/students/recover", {
        method: "POST",
        body: JSON.stringify({ recovery_code: code }),
      });
      localStorage.setItem("es_device_token", res.device_token);
      state.deviceToken = res.device_token;
      const me = await api("/api/students/me");
      state.student = me.student;
      state.stats = me.stats;
      document.getElementById("nav-results").style.display = "inline-flex";
      state.view = "home";
      render();
    } catch (e) {
      errEl.textContent = e.message;
      errEl.style.display = "block";
    }
  });

  // Home & Unit navigation
  document.querySelectorAll(".open-unit-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const uid = Number(btn.getAttribute("data-unit-id"));
      state.currentUnit = (state.curriculum?.units || []).find((u) => u.id === uid);
      state.view = "unit";
      render();
    });
  });

  document.getElementById("back-home-btn")?.addEventListener("click", () => {
    state.view = "home";
    render();
  });

  document.querySelectorAll(".start-practice-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const unit_id = Number(btn.getAttribute("data-unit-id"));
      const section_id = Number(btn.getAttribute("data-section-id"));
      try {
        const res = await api("/api/practice/start", {
          method: "POST",
          body: JSON.stringify({ unit_id, section_id }),
        });
        state.runner = {
          mode: "practice",
          attempt_id: res.attempt_id,
          title: res.title,
          questions: res.questions,
          currentIndex: 0,
          answers: {},
          checked: {},
        };
        state.view = "runner";
        render();
      } catch (e) {
        alert(e.message);
      }
    });
  });

  document.querySelectorAll(".start-exam-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const exam_id = Number(btn.getAttribute("data-exam-id"));
      try {
        const res = await api("/api/exams/start", {
          method: "POST",
          body: JSON.stringify({ exam_id }),
        });
        state.runner = {
          mode: "exam",
          attempt_id: res.attempt_id,
          title: res.title,
          expires_at: res.expires_at,
          questions: res.questions,
          currentIndex: 0,
          answers: {},
          checked: {},
        };
        state.view = "runner";
        render();
        startExamTimer();
      } catch (e) {
        alert(e.message);
      }
    });
  });

  // Runner events (STRICTLY NO AUTO-ADVANCE)
  document.querySelectorAll("[data-opt-key]").forEach((el) => {
    el.addEventListener("click", async () => {
      const r = state.runner;
      if (!r) return;
      const q = r.questions[r.currentIndex];
      const key = el.getAttribute("data-opt-key");
      r.answers[String(q.id)] = key;
      render(); // Stay on the SAME question!
      if (r.mode === "exam") startExamTimer();
      try {
        const endpoint = r.mode === "exam" ? "/api/exams/answer" : "/api/practice/answer";
        const resp = await api(endpoint, {
          method: "POST",
          body: JSON.stringify({ attempt_id: r.attempt_id, question_id: q.id, selected_option: key }),
        });
        if (resp.expired) {
          stopTimer();
          state.reviewData = resp;
          state.view = "review";
          render();
        }
      } catch (e) {
        console.error(e);
      }
    });
  });

  document.getElementById("prev-q-btn")?.addEventListener("click", () => {
    if (state.runner && state.runner.currentIndex > 0) {
      state.runner.currentIndex--;
      render();
      if (state.runner.mode === "exam") startExamTimer();
    }
  });

  document.getElementById("next-q-btn")?.addEventListener("click", () => {
    if (state.runner && state.runner.currentIndex < state.runner.questions.length - 1) {
      state.runner.currentIndex++;
      render();
      if (state.runner.mode === "exam") startExamTimer();
    }
  });

  document.querySelectorAll("[data-jump-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.runner.currentIndex = Number(btn.getAttribute("data-jump-idx"));
      render();
      if (state.runner.mode === "exam") startExamTimer();
    });
  });

  document.getElementById("check-practice-btn")?.addEventListener("click", async () => {
    const r = state.runner;
    const q = r.questions[r.currentIndex];
    const sel = r.answers[String(q.id)];
    if (!sel) return;
    const res = await api("/api/practice/check", {
      method: "POST",
      body: JSON.stringify({ attempt_id: r.attempt_id, question_id: q.id, selected_option: sel }),
    });
    r.checked[String(q.id)] = res;
    render();
  });

  document.getElementById("finish-runner-btn")?.addEventListener("click", finishRunner);

  // Review & Results
  document.getElementById("review-home-btn")?.addEventListener("click", async () => {
    const me = await api("/api/students/me");
    state.stats = me.stats;
    state.view = "home";
    render();
  });
  document.getElementById("review-results-btn")?.addEventListener("click", loadResults);
  document.querySelectorAll(".view-attempt-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const aid = btn.getAttribute("data-aid");
      state.reviewData = await api(`/api/students/attempts/${aid}`);
      state.view = "review";
      render();
    });
  });

  // Admin
  document.getElementById("adm-login-btn")?.addEventListener("click", async () => {
    const username = document.getElementById("adm-user").value.trim();
    const password = document.getElementById("adm-pass").value;
    const errEl = document.getElementById("adm-err");
    try {
      const res = await api("/api/admin/login", { method: "POST", body: JSON.stringify({ username, password }) });
      state.adminToken = res.token;
      sessionStorage.setItem("es_admin_token", res.token);
      await loadAdminOverview();
    } catch (e) {
      errEl.textContent = e.message;
      errEl.style.display = "block";
    }
  });

  document.getElementById("cp-submit")?.addEventListener("click", async () => {
    const current_password = document.getElementById("cp-old").value;
    const new_password = document.getElementById("cp-new").value;
    const errEl = document.getElementById("cp-err");
    try {
      await api("/api/admin/change-password", { method: "POST", body: JSON.stringify({ current_password, new_password }) });
      await loadAdminOverview();
    } catch (e) {
      errEl.textContent = e.message;
      errEl.style.display = "block";
    }
  });

  document.getElementById("adm-logout-btn")?.addEventListener("click", () => {
    state.adminToken = "";
    sessionStorage.removeItem("es_admin_token");
    state.adminOverview = null;
    render();
  });

  document.querySelectorAll(".adm-tab-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      state.adminTab = btn.getAttribute("data-tab");
      if (state.adminTab === "questions") await loadAdminQuestions();
      else if (state.adminTab === "literature") await loadAdminLiterature();
      else render();
    });
  });

  document.querySelectorAll(".toggle-entity-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api("/api/admin/toggle", {
        method: "POST",
        body: JSON.stringify({
          target_type: btn.getAttribute("data-type"),
          target_id: Number(btn.getAttribute("data-id")),
          is_enabled: Number(btn.getAttribute("data-val")) === 1,
        }),
      });
      state.curriculum = await api("/api/curriculum");
      await loadAdminOverview();
    });
  });

  document.getElementById("add-unit-btn")?.addEventListener("click", async () => {
    const unit_number = Number(document.getElementById("new-unit-num").value);
    const title_ar = document.getElementById("new-unit-ar").value.trim();
    const title_en = document.getElementById("new-unit-en").value.trim();
    if (!unit_number) return;
    await api("/api/admin/units", { method: "POST", body: JSON.stringify({ unit_number, title_ar, title_en, semester_id: unit_number <= 5 ? 1 : 2 }) });
    state.curriculum = await api("/api/curriculum");
    await loadAdminOverview();
  });

  // Populate section dropdown when unit changes in Admin Add Question
  const aqUnit = document.getElementById("aq-unit");
  const aqSec = document.getElementById("aq-section");
  if (aqUnit && aqSec) {
    const syncSecs = () => {
      const u = (state.curriculum?.units || []).find((x) => x.id === Number(aqUnit.value));
      aqSec.innerHTML = (u?.sections || []).map((s) => `<option value="${s.id}">${esc(s.title_ar)} (${esc(s.section_key)})</option>`).join("");
    };
    syncSecs();
    aqUnit.addEventListener("change", syncSecs);
  }

  document.getElementById("aq-submit")?.addEventListener("click", async () => {
    const unit_id = Number(document.getElementById("aq-unit").value);
    const section_id = Number(document.getElementById("aq-section").value);
    const correct_option = document.getElementById("aq-correct").value;
    const question_text = document.getElementById("aq-text").value.trim();
    const options = {
      A: document.getElementById("aq-a").value.trim(),
      B: document.getElementById("aq-b").value.trim(),
      C: document.getElementById("aq-c").value.trim(),
      D: document.getElementById("aq-d").value.trim(),
    };
    if (!question_text) return;
    await api("/api/admin/questions", {
      method: "POST",
      body: JSON.stringify({ unit_id, section_id, correct_option, question_text, options }),
    });
    state.curriculum = await api("/api/curriculum");
    await loadAdminOverview();
    await loadAdminQuestions();
  });

  document.getElementById("refresh-qs-btn")?.addEventListener("click", async () => {
    state.adminFilterStatus = document.getElementById("filter-status").value;
    await loadAdminQuestions();
  });

  document.querySelectorAll(".del-q-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/api/admin/questions/${btn.getAttribute("data-qid")}`, { method: "DELETE" });
      await loadAdminOverview();
      await loadAdminQuestions();
    });
  });

  document.getElementById("adm-backup-btn")?.addEventListener("click", async () => {
    const data = await api("/api/admin/export-backup");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "english-special-backup.json";
    a.click();
  });
}

function startExamTimer() {
  stopTimer();
  const r = state.runner;
  if (!r || r.mode !== "exam" || !r.expires_at) return;
  const tick = async () => {
    const el = document.getElementById("exam-timer");
    const rem = Math.max(0, Math.floor((new Date(r.expires_at).getTime() - Date.now()) / 1000));
    const mm = String(Math.floor(rem / 60)).padStart(2, "0");
    const ss = String(rem % 60).padStart(2, "0");
    if (el) el.textContent = `${mm}:${ss}`;
    if (rem <= 0) {
      stopTimer();
      await finishRunner();
    }
  };
  tick();
  state.timerInterval = setInterval(tick, 1000);
}

async function finishRunner() {
  stopTimer();
  const r = state.runner;
  if (!r) return;
  const endpoint = r.mode === "exam" ? "/api/exams/submit" : "/api/practice/finish";
  const res = await api(endpoint, {
    method: "POST",
    body: JSON.stringify({ attempt_id: r.attempt_id, answers: r.answers }),
  });
  state.reviewData = res;
  state.runner = null;
  state.view = "review";
  render();
}

async function loadResults() {
  const res = await api("/api/students/attempts");
  state.attemptsList = res.attempts;
  state.view = "results";
  render();
}

async function loadAdminOverview() {
  state.adminOverview = await api("/api/admin/overview");
  state.view = "admin";
  render();
}

async function loadAdminQuestions() {
  const q = new URLSearchParams({ limit: "30" });
  if (state.adminFilterStatus) q.set("answer_status", state.adminFilterStatus);
  const res = await api(`/api/admin/questions?${q.toString()}`);
  state.adminQuestions = res.questions;
  render();
}

async function loadAdminLiterature() {
  const res = await api("/api/admin/literature");
  state.adminLitItems = res.items;
  render();
}

init();
