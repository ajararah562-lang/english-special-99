-- English Special Database Schema (Compatible with Cloudflare D1 & SQLite 3)

CREATE TABLE IF NOT EXISTS students (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  full_name TEXT NOT NULL,
  major TEXT NOT NULL,
  device_token TEXT UNIQUE NOT NULL,
  recovery_code TEXT UNIQUE NOT NULL,
  created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS semesters (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  number INTEGER UNIQUE NOT NULL,
  title_ar TEXT NOT NULL,
  title_en TEXT NOT NULL,
  is_enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS units (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  semester_id INTEGER NOT NULL,
  unit_number INTEGER UNIQUE NOT NULL,
  title_ar TEXT NOT NULL,
  title_en TEXT NOT NULL,
  sort_order INTEGER NOT NULL,
  is_enabled INTEGER NOT NULL DEFAULT 1,
  FOREIGN KEY (semester_id) REFERENCES semesters(id)
);

CREATE TABLE IF NOT EXISTS sections (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  unit_id INTEGER NOT NULL,
  section_key TEXT NOT NULL,
  title_ar TEXT NOT NULL,
  title_en TEXT NOT NULL,
  sort_order INTEGER NOT NULL,
  is_enabled INTEGER NOT NULL DEFAULT 1,
  UNIQUE(unit_id, section_key),
  FOREIGN KEY (unit_id) REFERENCES units(id)
);

CREATE TABLE IF NOT EXISTS passages (
  id TEXT PRIMARY KEY,
  unit_id INTEGER NOT NULL,
  title TEXT NOT NULL,
  full_text TEXT NOT NULL,
  created_at TEXT DEFAULT (datetime('now')),
  FOREIGN KEY (unit_id) REFERENCES units(id)
);

CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  unit_id INTEGER NOT NULL,
  section_id INTEGER NOT NULL,
  skill_key TEXT NOT NULL,
  passage_id TEXT,
  excerpt_text TEXT,
  question_text TEXT NOT NULL,
  options_json TEXT NOT NULL,
  correct_option TEXT,
  explanation TEXT DEFAULT '',
  marks REAL NOT NULL DEFAULT 1.0,
  difficulty TEXT NOT NULL DEFAULT 'medium',
  source_page INTEGER,
  original_q_num INTEGER,
  answer_status TEXT NOT NULL DEFAULT 'verified',
  is_duplicate INTEGER NOT NULL DEFAULT 0,
  duplicate_approved INTEGER NOT NULL DEFAULT 0,
  flipped_from_original INTEGER NOT NULL DEFAULT 0,
  is_deleted INTEGER NOT NULL DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now')),
  FOREIGN KEY (unit_id) REFERENCES units(id),
  FOREIGN KEY (section_id) REFERENCES sections(id)
);

CREATE TABLE IF NOT EXISTS literature_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  semester_id INTEGER NOT NULL,
  topic TEXT NOT NULL,
  text_excerpt TEXT NOT NULL,
  question_text TEXT NOT NULL,
  options_json TEXT NOT NULL,
  correct_option TEXT NOT NULL,
  explanation TEXT DEFAULT '',
  marks REAL NOT NULL DEFAULT 1.0,
  is_deleted INTEGER NOT NULL DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now')),
  FOREIGN KEY (semester_id) REFERENCES semesters(id)
);

CREATE TABLE IF NOT EXISTS exams (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scope_type TEXT NOT NULL, -- 'unit_level', 'writing', 'semester', 'literature'
  unit_id INTEGER,
  semester_id INTEGER,
  difficulty TEXT NOT NULL DEFAULT 'medium',
  title_ar TEXT NOT NULL,
  title_en TEXT NOT NULL,
  total_questions INTEGER NOT NULL DEFAULT 25,
  duration_minutes INTEGER NOT NULL DEFAULT 30,
  distribution_json TEXT NOT NULL DEFAULT '{}',
  unit_ids_json TEXT NOT NULL DEFAULT '[]',
  is_enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  student_id INTEGER NOT NULL,
  exam_id INTEGER,
  mode TEXT NOT NULL, -- 'practice', 'exam'
  unit_id INTEGER,
  section_id INTEGER,
  title_snapshot TEXT NOT NULL,
  level_snapshot TEXT NOT NULL,
  question_ids_json TEXT NOT NULL,
  shuffled_options_json TEXT NOT NULL DEFAULT '{}',
  answers_json TEXT NOT NULL DEFAULT '{}',
  total_questions INTEGER NOT NULL DEFAULT 0,
  correct_count INTEGER NOT NULL DEFAULT 0,
  wrong_count INTEGER NOT NULL DEFAULT 0,
  score REAL NOT NULL DEFAULT 0,
  max_score REAL NOT NULL DEFAULT 0,
  percentage REAL NOT NULL DEFAULT 0,
  duration_seconds INTEGER NOT NULL DEFAULT 0,
  started_at TEXT NOT NULL,
  expires_at TEXT,
  submitted_at TEXT,
  status TEXT NOT NULL DEFAULT 'in_progress',
  FOREIGN KEY (student_id) REFERENCES students(id)
);

CREATE TABLE IF NOT EXISTS question_exposure_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  student_id INTEGER NOT NULL,
  question_id INTEGER NOT NULL,
  attempt_id INTEGER NOT NULL,
  shown_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS admins (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  must_change_password INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS admin_sessions (
  token TEXT PRIMARY KEY,
  username TEXT NOT NULL,
  created_at TEXT DEFAULT (datetime('now')),
  expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  action TEXT NOT NULL,
  unit_name TEXT DEFAULT '',
  section_name TEXT DEFAULT '',
  before_count INTEGER DEFAULT 0,
  after_count INTEGER DEFAULT 0,
  delta INTEGER DEFAULT 0,
  admin_username TEXT NOT NULL,
  details TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now'))
);
