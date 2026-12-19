"""School Result Maker - Flask + SQLite (no login, local demo)
Run:  python app.py   ->  http://127.0.0.1:5000
"""
import os, io, re, json, sqlite3, random, datetime
from flask import session, Flask, request, redirect, url_for, render_template, flash, send_file, abort, g, Response
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
import pdfgen
import tplcard
import ai
import storage

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = '/tmp/resultdata' if os.environ.get('VERCEL') else os.path.join(BASE, 'data')
os.makedirs(DATA, exist_ok=True)
storage.init(DATA)
DB = os.path.join(DATA, 'result.db')

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'local-demo-key')
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024

ORDER = ['Nursery', 'LKG', 'UKG'] + [str(i) for i in range(1, 13)]
GRADES = ['A+', 'A', 'B', 'C', 'D']

# ------------------------------------------------------------------ db
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS classes(name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS subjects(id INTEGER PRIMARY KEY, class_name TEXT, name TEXT, maxes TEXT, pos INTEGER DEFAULT 0, UNIQUE(class_name,name));
CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY, class_name TEXT, roll TEXT, name TEXT, father TEXT DEFAULT '', mother TEXT DEFAULT '',
  sid TEXT DEFAULT '', dob TEXT DEFAULT '', gender TEXT DEFAULT '', mobile TEXT DEFAULT '', address TEXT DEFAULT '', aadhaar TEXT DEFAULT '', UNIQUE(class_name,roll));
CREATE TABLE IF NOT EXISTS marks(student_id INTEGER, exam TEXT, subject TEXT, comp TEXT, marks REAL, absent INTEGER DEFAULT 0, PRIMARY KEY(student_id,exam,subject,comp));
CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY, kind TEXT, class_name TEXT, exam TEXT, payload TEXT, images TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS extra(student_id INTEGER, exam TEXT, co TEXT, remark TEXT, PRIMARY KEY(student_id,exam));
"""
DEFAULTS = {'school_name': 'My School', 'address': '', 'logo': '', 'logo2': '', 'template': 'modern', 'design': '',
            'components': 'Unit Test,Half Yearly,Notebook', 'coareas': 'Discipline,Reading Skill,Writing Skill,Creative Thinking',
            'exam': 'Half Yearly Exam 2026-27', 'fields': 'father,mother,sid,dob', 'show_rank': '1', 'show_remarks': '1',
            'tpl_img': '', 'tpl_map': '', 'tpl_ver': ''}

# ---- Result format: student ki kaun si details result card / form / page me aayengi
# (key, label, AI ko batane ka naam, form me width-weight)
FIELD_DEFS = [
    ('roll', 'Roll No', 'Roll No', 1.0), ('name', 'Student Name', 'Student Name', 4.0),
    ('father', "Father's Name", "Father's Name", 3.2), ('mother', "Mother's Name", "Mother's Name", 3.2),
    ('sid', 'Student ID / SR No', 'Student ID / SR No', 2.0), ('dob', 'Date of Birth', 'Date of Birth (DD-MM-YYYY)', 2.2),
    ('gender', 'Gender', 'Gender (M/F)', 1.8), ('mobile', 'Mobile No', 'Mobile No', 2.4),
    ('aadhaar', 'Aadhaar No', 'Aadhaar No', 2.8), ('address', 'Address', 'Address', 4.5),
]
FIXED_FIELDS = ('roll', 'name')
OPTIONAL_FIELDS = [f for f in FIELD_DEFS if f[0] not in FIXED_FIELDS]
ALL_KEYS = [f[0] for f in FIELD_DEFS]

def db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.before_request
def sync_in():
    if request.endpoint != 'static':
        try: storage.pull(DB)
        except Exception as e: app.logger.error('Mongo pull failed: %s', e)

@app.after_request
def sync_out(resp):
    d = g.get('db')
    if d is not None and d.total_changes > 0:
        d.commit()
        try: storage.push(DB)
        except Exception as e: app.logger.error('Mongo push failed: %s', e)
    return resp

@app.teardown_appcontext
def close_db(_):
    d = g.pop('db', None)
    if d: d.close()

def q(sql, args=()):
    cur = db().execute(sql, args)
    return cur

def commit(): db().commit()

def init_db():
    try: storage.pull(DB, force=True)
    except Exception as e: app.logger.error('Init pull failed: %s', e)
    c = sqlite3.connect(DB); c.executescript(SCHEMA)
    have = {r[1] for r in c.execute('PRAGMA table_info(students)')}
    for k in ALL_KEYS:                       # purani DB me naye columns jodo
        if k not in have: c.execute("ALTER TABLE students ADD COLUMN %s TEXT DEFAULT ''" % k)
    c.commit(); c.close()
    if storage.MONGO_URI and storage._local_v in (None, 0):
        try: storage.push(DB)
        except Exception as e: app.logger.error('Init push failed: %s', e)

def S(k):
    r = q('SELECT v FROM settings WHERE k=?', (k,)).fetchone()
    return r['v'] if r else DEFAULTS[k]

def set_S(k, v):
    q('INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v', (k, v))

# ------------------------------------------------------------------ helpers
def clean(s):
    return re.sub(r'[|\[\]<>"]', '', str(s if s is not None else '')).strip()

def n(x):
    return pdfgen.n(x)

app.jinja_env.filters['n'] = n

def csv_list(s):
    out = []
    for x in str(s or '').split(','):
        x = clean(x)
        if x and x not in out: out.append(x)
    return out

def active_fields():
    """Result format ke hisab se student ki fields: roll+name hamesha, baaki setup me chuni hui."""
    on = set(csv_list(S('fields')))
    return [f for f in FIELD_DEFS if f[0] in FIXED_FIELDS or f[0] in on]

def fmt_opts():
    return {'rank': S('show_rank') == '1', 'remarks': S('show_remarks') == '1'}

def active_theme():
    raw = S('design')
    if raw:
        try:
            d = json.loads(raw)
            if isinstance(d, dict) and d.get('accent'):
                d.setdefault('label', 'Auto-matched (%s)' % d['accent'])
                return d
        except Exception:
            pass
    return pdfgen.THEMES.get(S('template'), pdfgen.THEMES['modern'])

def class_key(name):
    base = name.split('-')[0]
    return (ORDER.index(base) if base in ORDER else 99, name)

def classes():
    return sorted([r['name'] for r in q('SELECT name FROM classes')], key=class_key)

def grade(p):
    return 'A+' if p >= 90 else 'A' if p >= 80 else 'B' if p >= 70 else 'C' if p >= 60 else 'D' if p >= 50 else 'E' if p >= 33 else 'F'

def school():
    logo = S('logo'); logo2 = S('logo2')
    return {'name': S('school_name'), 'address': S('address'), 'logo': storage.ensure(os.path.join(DATA, logo)) if logo else None, 'logo2': storage.ensure(os.path.join(DATA, logo2)) if logo2 else None}

def flash_err(m): flash(m, 'err')

def pick_class():
    cl = classes()
    c = request.values.get('class', '').strip()
    return (c if c in cl else (cl[0] if cl else '')), cl

# ------------------------------------------------------------------ result engine
def load_class(cls, exam):
    stu = [dict(r) for r in q('SELECT * FROM students WHERE class_name=? ORDER BY CAST(roll AS INTEGER), roll', (cls,))]
    subs = []
    for r in q('SELECT * FROM subjects WHERE class_name=? ORDER BY pos,id', (cls,)):
        subs.append({'name': r['name'], 'maxes': json.loads(r['maxes'] or '{}')})
    m = {}
    for r in q('SELECT m.* FROM marks m JOIN students s ON s.id=m.student_id WHERE s.class_name=? AND m.exam=?', (cls, exam)):
        m.setdefault(r['student_id'], {})[(r['subject'], r['comp'])] = (r['marks'], bool(r['absent']))
    ex = {}
    for r in q('SELECT e.* FROM extra e JOIN students s ON s.id=e.student_id WHERE s.class_name=? AND e.exam=?', (cls, exam)):
        ex[r['student_id']] = dict(r)
    return {'stu': stu, 'subs': subs, 'm': m, 'ex': ex}

def class_cols(subs):
    used = set()
    for s in subs:
        for c, v in s['maxes'].items():
            if v > 0: used.add(c)
    cols = [c for c in csv_list(S('components')) if c in used]
    cols += sorted(used - set(cols))
    return cols

def calc(st, L):
    cols = class_cols(L['subs'])
    m = L['m'].get(st['id'], {})
    subjects, tot, mx_all, ok, missing = [], 0.0, 0.0, True, False
    for s in L['subs']:
        cells, got, smax, miss = [], 0.0, 0.0, False
        for c in cols:
            mx = float(s['maxes'].get(c, 0) or 0)
            if mx <= 0:
                cells.append({'na': True}); continue
            v, ab = m.get((s['name'], c), (None, False))
            cells.append({'na': False, 'max': mx, 'marks': v, 'absent': ab})
            smax += mx
            if v is None and not ab: miss = True
            else: got += (v or 0)
        pct = round(got * 100 / smax, 2) if smax else 0
        if miss: missing = True
        elif pct < 33: ok = False
        subjects.append({'name': s['name'], 'cells': cells, 'max': smax, 'total': got, 'pct': pct, 'grade': '-' if miss else grade(pct)})
        tot += got; mx_all += smax
    pct = round(tot * 100 / mx_all, 2) if mx_all else 0
    ex = L['ex'].get(st['id'])
    co = json.loads(ex['co']) if ex and ex['co'] else {}
    co_rows = [[a, co[a]] for a in csv_list(S('coareas')) if co.get(a)]
    has = st['id'] in L['m'] and bool(L['m'][st['id']])
    return {'student': st, 'cols': cols, 'subjects': subjects, 'total': tot, 'max': mx_all, 'percent': pct,
            'grade': '-' if (missing or not L['subs']) else grade(pct), 'result': 'PENDING' if (missing or not has) else ('PASS' if ok else 'FAIL'),
            'rank': None, 'remark': (ex['remark'] if ex else '') or '', 'co': co_rows, 'has': has}

def class_results(cls, exam):
    L = load_class(cls, exam)
    res = [calc(s, L) for s in L['stu']]
    totals = [r['total'] for r in res if r['has']]
    for r in res:
        if r['has']: r['rank'] = 1 + sum(1 for t in totals if t > r['total'])
    return res, L

# ------------------------------------------------------------------ pages
@app.context_processor
def inject():
    return {'S': S, 'school_logo': S('logo'), 'nav_classes': classes(), 'fields': active_fields(), 'opts': fmt_opts(),
            'theme': active_theme()}

@app.route('/')
def home():
    cl = classes()
    st = q('SELECT COUNT(*) c FROM students').fetchone()['c']
    mk = q('SELECT COUNT(DISTINCT student_id) c FROM marks').fetchone()['c']
    return render_template('home.html', ncl=len(cl), nst=st, nmk=mk)

@app.route('/logo')
def logo():
    p = school()['logo']
    if not p or not os.path.exists(p): abort(404)
    return send_file(p)

@app.route('/favicon.ico')
def favicon():
    return ('', 204)

# ---------- setup (admin)
def setup_action(a):
    """Setup ka ek hissa save karta hai. Galti ho to redirect (flash ke sath) return karta hai, theek ho to None."""
    if a == 'school':
        set_S('school_name', clean(request.form.get('school_name')) or 'My School')
        set_S('address', clean(request.form.get('address')))
        set_S('exam', clean(request.form.get('exam')) or DEFAULTS['exam'])
        f = request.files.get('logo')
        if request.form.get('rm_logo'):
            set_S('logo', '')
        elif f and f.filename:
            ext = os.path.splitext(f.filename)[1].lower()
            if ext not in ('.png', '.jpg', '.jpeg', '.webp'):
                flash_err('Logo sirf PNG / JPG / WEBP ho.'); return redirect(url_for('setup'))
            name = 'logo' + ext
            f.save(os.path.join(DATA, name)); storage.put(os.path.join(DATA, name)); set_S('logo', name)
        commit(); flash('School ki detail aur logo save ho gaye.')
    elif a == 'setup':
        comps = csv_list(request.form.get('components'))
        if not comps:
            flash_err('Kam se kam ek marks column do.'); return redirect(url_for('setup'))
        set_S('components', ','.join(comps)); set_S('coareas', ','.join(csv_list(request.form.get('coareas'))))
        secs = csv_list(request.form.get('sections'))
        names = []
        for c in request.form.getlist('classes'):
            c = clean(c)
            names += ['%s-%s' % (c, s) for s in secs] if secs else [c]
        rows = []
        sn = {int(k[3:-1]): v for k, v in request.form.items() if re.fullmatch(r'sn\[\d+\]', k)}
        for i in sorted(sn):
            nm = clean(sn[i])
            if not nm: continue
            mx = {}
            for ci, cn in enumerate(comps):
                try: v = float(request.form.get('mx[%d][%d]' % (i, ci)) or 0)
                except ValueError: v = 0
                if v > 0: mx[cn] = v
            if mx: rows.append((nm, mx))
        if not names: flash_err('Kam se kam ek class chuno.'); return redirect(url_for('setup'))
        if not rows: flash_err('Kam se kam ek subject ke marks bharo.'); return redirect(url_for('setup'))
        for cn in names:
            q('INSERT OR IGNORE INTO classes(name) VALUES(?)', (cn,))
            q('DELETE FROM subjects WHERE class_name=?', (cn,))
            for p, (nm, mx) in enumerate(rows):
                q('INSERT INTO subjects(class_name,name,maxes,pos) VALUES(?,?,?,?)', (cn, nm, json.dumps(mx), p))
        commit(); flash('%d class me %d subjects set ho gaye.' % (len(names), len(rows)))
    elif a == 'delclass':
        c = request.form.get('name')
        ids = [r['id'] for r in q('SELECT id FROM students WHERE class_name=?', (c,))]
        for i in ids:
            q('DELETE FROM marks WHERE student_id=?', (i,)); q('DELETE FROM extra WHERE student_id=?', (i,))
        q('DELETE FROM students WHERE class_name=?', (c,)); q('DELETE FROM subjects WHERE class_name=?', (c,)); q('DELETE FROM classes WHERE name=?', (c,))
        commit(); flash('Class hata di (students aur marks bhi).')
    elif a == 'template':
        if request.form.get('design_json'):
            set_S('design', request.form.get('design_json'))
        ok = {f[0] for f in OPTIONAL_FIELDS}
        set_S('fields', ','.join(k for k in request.form.getlist('fields') if k in ok))
        set_S('show_rank', '1' if request.form.get('show_rank') else '0')
        set_S('show_remarks', '1' if request.form.get('show_remarks') else '0')
        commit(); flash('Result format save ho gaya. Students page, form, Marks sheet aur result card ab isi ke hisab se banenge.')
    return None

@app.route('/setup', methods=['GET', 'POST'])
def setup():
    if request.method == 'POST':
        return setup_action(request.form.get('a')) or redirect(url_for('setup'))
    edit = request.args.get('edit', '')
    rows = []
    comps = csv_list(S('components'))
    if edit:
        for r in q('SELECT * FROM subjects WHERE class_name=? ORDER BY pos,id', (edit,)):
            rows.append({'n': r['name'], 'm': json.loads(r['maxes'])})
    setups = []
    for c in classes():
        ss = [(r['name'], json.loads(r['maxes'])) for r in q('SELECT name,maxes FROM subjects WHERE class_name=? ORDER BY pos,id', (c,))]
        ns = q('SELECT COUNT(*) c FROM students WHERE class_name=?', (c,)).fetchone()['c']
        setups.append({'name': c, 'subjects': ss, 'students': ns})
    base_edit = edit.split('-')[0] if edit else ''
    return render_template('setup.html', comps=comps, rows=rows, setups=setups, edit=edit, base_edit=base_edit,
                           all_classes=ORDER, optional_fields=OPTIONAL_FIELDS,
                           cur_fields=set(csv_list(S('fields'))), ai_on=ai.have_key(), tpl_img=bool(S('tpl_img')), tpl_ready=tpl_ready())

NO_KEY = 'Gemini key set nahi hai. Project folder (jahan app.py hai) me ".env" file banao: GEMINI_API_KEY=apni_key (README dekho). Tab tak neeche "haath se set karo" use kar sakte ho.'

@app.route('/setup/scan', methods=['POST'])
def setup_scan():
    back = redirect(url_for('setup'))
    if not ai.have_key():
        flash_err(NO_KEY); return back
    try:
        tmp = os.urandom(4).hex()
        imgs = save_photos(request.files.getlist('format'), tmp)
        fmt = ai.read_format([os.path.join(UP, i) for i in imgs], [(f[0], f[1]) for f in OPTIONAL_FIELDS])
        if not fmt['subjects'] and not fmt['components']:
            raise ai.AIError('Is photo se result ka format samajh nahi aaya. Poora result card, seedha aur saaf photo / PDF do.')
        src_img = os.path.join(UP, imgs[0])
        logo = '%s_9.jpg' % tmp
        if ai.crop_logo(src_img, fmt.get('logo_box'), os.path.join(UP, logo)):
            storage.put(os.path.join(UP, logo))
        else:
            logo = None
        logo2 = '%s_8.jpg' % tmp
        if ai.crop_logo(src_img, fmt.get('logo2_box'), os.path.join(UP, logo2)):
            storage.put(os.path.join(UP, logo2))
        else:
            logo2 = None
        fmt['logo'] = logo
        fmt['logo2'] = logo2
        did = new_draft('format', '', '', fmt, imgs)
    except ai.AIError as e:
        flash(str(e), 'aierr'); return back
    except ValueError as e:
        flash_err(str(e)); return back
    except Exception as e:
        app.logger.exception('setup_scan crash')
        flash_err('Scan error: %s' % e); return back
    return redirect(url_for('setup_review', draft=did))

def _guess_classes(c):
    m = re.search(r'(nursery|lkg|ukg|\d{1,2})', c or '', re.I)
    if not m: return []
    v = m.group(1); v = v.upper() if v.isalpha() and v.lower() != 'nursery' else (v.capitalize() if v.isalpha() else str(int(v)))
    return [v] if v in ORDER else []

@app.route('/setup/review')
def setup_review():
    d = get_draft(request.args.get('draft'), 'format', '')
    if not d: return redirect(url_for('setup'))
    f = d['payload']; comps = f['components'] or ['Marks']
    rows = [{'n': s['name'], 'm': s['max']} for s in f['subjects']]
    design = f.get('design') or {'label': 'Auto-matched (#4f46e5, none border)', 'accent': '#4f46e5', 'band': True, 'border': 'none', 'rule': False, 'font': 'Helvetica'}
    return render_template('setup_review.html', f=f, design=design, comps=comps, rows=rows, did=request.args.get('draft'), images=d['images'], all_classes=ORDER,
                           picked=_guess_classes(f['class']) or ORDER, optional_fields=OPTIONAL_FIELDS,
                           cur_fields=set(f['fields']))

@app.route('/setup/apply', methods=['POST'])
def setup_apply():
    try:
        for a in ('school', 'setup', 'template'):
            r = setup_action(a)
            if r:
                return redirect(url_for('setup_review', draft=request.form.get('draft')))
        session.pop('_flashes', None)
        d = get_draft(request.form.get('draft'), 'format', '')
        if d:
            if d['payload'].get('template'):
                set_S('template', d['payload']['template'])
            if d['images']:
                set_template_from(os.path.join(UP, d['images'][0]))     # admin ka apna card = result ka format
            if request.form.get('use_logo') and d['payload'].get('logo'):
                try:
                    from PIL import Image
                    Image.open(storage.ensure(os.path.join(UP, d['payload']['logo']))).convert('RGBA').save(os.path.join(DATA, 'logo.png'))
                    storage.put(os.path.join(DATA, 'logo.png'))
                    set_S('logo', 'logo.png')
                    if d['payload'].get('logo2'):
                        Image.open(storage.ensure(os.path.join(UP, d['payload']['logo2']))).convert('RGBA').save(os.path.join(DATA, 'logo2.png'))
                        storage.put(os.path.join(DATA, 'logo2.png'))
                        set_S('logo2', 'logo2.png')
                    else:
                        set_S('logo2', '')
                except Exception:
                    pass
            commit()
        flash('Aapka result card format ke roop me save ho gaya. Ab niche card par dikhao ki student ka naam, marks, grade wagairah kahan likhna hai (AI bhi ye kar dega).')
        return redirect(url_for('tplmap', auto=1 if ai.have_key() else 0))
    except Exception as e:
        app.logger.exception('setup_apply crash')
        flash_err('Save error: %s' % e)
        return redirect(url_for('setup'))

# ---------- admin ka apna result card (yahi result ka FORMAT hai; app apna koi design nahi lagata)
def tpl_path():
    nm = S('tpl_img')
    if not nm: return None
    p = storage.ensure(os.path.join(DATA, nm))
    return p if os.path.exists(p) else None

def tpl_mapping():
    try:
        m = json.loads(S('tpl_map') or '{}')
        return m if isinstance(m, dict) else {}
    except ValueError:
        return {}

def tpl_ready():
    m = tpl_mapping()
    return bool(S('tpl_img')) and bool(m.get('items') or m.get('tables'))

def set_template_from(src):
    """Admin ke card ki image ko result ka template bana do (purani placement hat jati hai)."""
    from PIL import Image
    src = storage.ensure(src)
    nm = 'card_tpl.jpg'; dst = os.path.join(DATA, nm)
    Image.open(src).convert('RGB').save(dst, quality=92)
    storage.put(dst)
    set_S('tpl_img', nm); set_S('tpl_map', ''); set_S('tpl_ver', os.urandom(3).hex())

def tpl_components():
    return csv_list(S('components'))

def tpl_allowed():
    comps = tpl_components()
    items = {k for k, _, _ in tplcard.field_catalog(comps)}
    cols = {'marks': {k for k, _ in tplcard.marks_cols(comps)}, 'co': {k for k, _ in tplcard.CO_COLS}}
    return comps, items, cols

def need_template_redirect():
    if not S('tpl_img'):
        flash_err('Pehle School Setup me apne school ke result card ki photo / PDF upload karo. Result usi card ke format me banega.')
        return redirect(url_for('setup'))
    flash_err('Card upload ho gaya hai, par abhi ye nahi bataya ki student ka data card par kahan likhna hai. Neeche card par jagah set karo.')
    return redirect(url_for('tplmap'))

@app.route('/tpl_img')
def tpl_img():
    p = tpl_path()
    if not p: abort(404)
    return send_file(p)

@app.route('/setup/template', methods=['POST'])
def tpl_upload():
    """Bina AI ke: sirf card ki photo / PDF lagao, fields haath se place karo."""
    try:
        tmp = os.urandom(4).hex()
        imgs = save_photos(request.files.getlist('card'), tmp)
        set_template_from(os.path.join(UP, imgs[0])); commit()
    except ValueError as e:
        flash_err(str(e)); return redirect(url_for('setup'))
    except Exception as e:
        app.logger.exception('tpl_upload crash'); flash_err('Card save nahi hua: %s' % e); return redirect(url_for('setup'))
    flash('Card save ho gaya. Ab card par jagah set karo.')
    return redirect(url_for('tplmap', auto=1 if ai.have_key() else 0))

@app.route('/setup/place')
def tplmap():
    p = tpl_path()
    if not p:
        flash_err('Pehle apne result card ki photo / PDF upload karo.'); return redirect(url_for('setup'))
    from PIL import Image
    iw, ih = Image.open(p).size
    pw, ph = tplcard.page_size(iw, ih)
    comps, _, _ = tpl_allowed()
    return render_template('tplmap.html', pw=round(pw, 2), ph=round(ph, 2), fields=tplcard.field_catalog(comps), mcols=tplcard.marks_cols(comps), cocols=tplcard.CO_COLS,
                           wrap=tplcard.WRAP_DEFAULT, comps=comps, has_co=bool(csv_list(S('coareas'))), mapping=tpl_mapping(), ver=S('tpl_ver'),
                           ai_on=ai.have_key(), autorun=bool(request.args.get('auto') == '1' and not tpl_ready()))

@app.route('/setup/place/save', methods=['POST'])
def tplmap_save():
    raw = request.get_json(silent=True)
    if not isinstance(raw, dict): return {'ok': False}, 400
    _, items, cols = tpl_allowed()
    m = tplcard.clean_mapping(raw, items, cols)
    set_S('tpl_map', json.dumps(m)); commit()
    return {'ok': True, 'items': len(m['items']), 'tables': len(m['tables']), 'masks': len(m['masks'])}

@app.route('/setup/place/auto', methods=['POST'])
def tplmap_auto():
    p = tpl_path()
    if not p: return {'ok': False, 'err': 'Pehle card upload karo.'}
    if not ai.have_key(): return {'ok': False, 'err': NO_KEY}
    comps, items, cols = tpl_allowed()
    from PIL import Image
    iw, ih = Image.open(p).size
    _, ph = tplcard.page_size(iw, ih)
    try:
        flds = [(k, l) for k, l, _ in tplcard.field_catalog(comps) if k != 'logo']
        j = ai.read_card_layout(p, flds, tplcard.marks_cols(comps), tplcard.CO_COLS if csv_list(S('coareas')) else [])
        m = tplcard.layout_to_mapping(j, ph, items, cols['marks'], cols['co'])
        m = tplcard.clean_mapping(m, items, cols)
    except ai.AIError as e:
        return {'ok': False, 'err': str(e)}
    except Exception as e:
        app.logger.exception('tplmap_auto crash')
        return {'ok': False, 'err': 'AI se layout nahi bana: %s' % e}
    return {'ok': True, 'map': m}

def demo_result(comps):
    comps = comps or ['Marks']
    mx = [20, 70, 10, 20, 50, 10, 10, 10]
    subs = []
    tot = tmx = 0
    for nm, lvl, gr in (('Hindi', .86, 'A'), ('English', .92, 'A+'), ('Maths', .75, 'B'), ('Science', .82, 'A')):
        cells = [{'na': False, 'max': float(mx[i % 8]), 'marks': round(mx[i % 8] * lvl), 'absent': False} for i in range(len(comps))]
        t = sum(c['marks'] for c in cells); m_ = sum(c['max'] for c in cells)
        subs.append({'name': nm, 'cells': cells, 'max': m_, 'total': t, 'pct': round(t * 100 / m_, 2), 'grade': gr}); tot += t; tmx += m_
    return {'student': {'name': 'Rahul Kumar', 'father': 'Suresh Kumar', 'mother': 'Sunita Devi', 'roll': '1', 'sid': 'S101', 'dob': '12-05-2015', 'class_name': '5-A',
                        'gender': 'M', 'mobile': '9876543210', 'aadhaar': '1234 5678 9012', 'address': 'Sigra, Varanasi'},
            'cols': comps, 'subjects': subs, 'total': tot, 'max': tmx, 'percent': round(tot * 100 / tmx, 2), 'grade': 'A', 'result': 'PASS', 'rank': 3,
            'remark': 'Rahul ne Maths aur Science me achha kiya. Mehnat jaari rakhein.', 'co': [[a, g] for a, g in zip(csv_list(S('coareas')) or ['Discipline'], ['A', 'B', 'A', 'A'])], 'has': True}

@app.route('/preview/<tpl>.pdf')
def preview(tpl):
    if tpl != 'custom': abort(404)
    p = tpl_path()
    if not p or not tpl_ready(): return need_template_redirect()
    data = tplcard.build_template_pdf(school(), [demo_result(tpl_components())], 'Sample Exam', p, tpl_mapping())
    return Response(data, mimetype='application/pdf')

# ---------- shared helpers: sheets, photos, drafts
UP = os.path.join(DATA, 'uploads')

def thin():
    sd = Side(style='thin', color='999999'); return Border(left=sd, right=sd, top=sd, bottom=sd)

def xlsx_response(wb, fname):
    b = io.BytesIO(); wb.save(b); b.seek(0)
    return send_file(b, as_attachment=True, download_name=fname, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

def exam_name():
    return clean(request.values.get('exam', '')) or S('exam')

def upsert_student(cls, roll, name, **extra):
    """Sirf diye gaye fields update hote hain (jo format me band hain unka purana data safe rehta hai)."""
    ks = [k for k in extra if k in ALL_KEYS and k not in FIXED_FIELDS]
    cols = ','.join(['class_name', 'roll', 'name'] + ks)
    q("INSERT INTO students(%s) VALUES(%s) ON CONFLICT(class_name,roll) DO UPDATE SET %s" % (cols, ','.join('?' * (3 + len(ks))), ','.join(['name=excluded.name'] + ['%s=excluded.%s' % (k, k) for k in ks])),
      [cls, roll, name] + [extra[k] for k in ks])

def open_images(f):
    """Photo (JPG/PNG) ya PDF (pehle 2 page) -> PIL images."""
    from PIL import Image, ImageOps
    try:
        if f.filename.lower().endswith('.pdf'):
            try: import fitz
            except ImportError: raise ValueError('PDF padhne ke liye "pip install pymupdf" chalao, ya result format ki photo (JPG/PNG) do.')
            doc = fitz.open(stream=f.stream.read(), filetype='pdf'); out = []
            for pg in list(doc)[:2]:
                pm = pg.get_pixmap(dpi=150); im = Image.frombytes('RGB', (pm.width, pm.height), pm.samples); im.thumbnail((2400, 2400)); out.append(im)
            return out
        im = ImageOps.exif_transpose(Image.open(f.stream)).convert('RGB'); im.thumbnail((2400, 2400)); return [im]
    except ValueError: raise
    except Exception:
        raise ValueError('"%s" khul nahi payi. JPG / PNG photo ya PDF do.' % f.filename)

def save_photos(files, draft_id):
    from PIL import Image, ImageOps
    os.makedirs(UP, exist_ok=True)
    names = []
    for f in files:
        if not f or not f.filename: continue
        for im in open_images(f):
            nm = '%s_%d.jpg' % (draft_id, len(names)); im.save(os.path.join(UP, nm), quality=88); storage.put(os.path.join(UP, nm)); names.append(nm)
    if not names: raise ValueError('Photo chuni nahi.')
    return names

def new_draft(kind, cls, exam, payload, images):
    did = os.urandom(5).hex()
    q('INSERT INTO drafts(id,kind,class_name,exam,payload,images) VALUES(?,?,?,?,?,?)', (did, kind, cls, exam, json.dumps(payload, ensure_ascii=False), json.dumps(images)))
    commit(); return did

def get_draft(did, kind, cls):
    r = q('SELECT * FROM drafts WHERE id=? AND kind=? AND class_name=?', (did or '', kind, cls)).fetchone()
    return {'payload': json.loads(r['payload']), 'images': json.loads(r['images']), 'exam': r['exam']} if r else None

@app.route('/scan_img/<name>')
def scan_img(name):
    if not re.fullmatch(r'[0-9a-f]+_\d+\.jpg', name): abort(404)
    p = storage.ensure(os.path.join(UP, name))
    if not os.path.exists(p): abort(404)
    return send_file(p)

# ---------- students (teacher)

@app.route('/students', methods=['GET', 'POST'])
def students():
    cls, cl = pick_class()
    if request.method == 'POST' and cls:
        saved = deleted = 0
        af = [f[0] for f in active_fields()]
        ids = request.form.getlist('id'); L_ = {k: request.form.getlist(k) for k in af}
        dels = set(request.form.getlist('del'))
        for i in range(len(L_['roll'])):
            sid_ = ids[i] if i < len(ids) else ''
            if sid_ and sid_ in dels:
                q('DELETE FROM marks WHERE student_id=?', (sid_,)); q('DELETE FROM extra WHERE student_id=?', (sid_,)); q('DELETE FROM students WHERE id=?', (sid_,)); deleted += 1; continue
            r, nm = clean(L_['roll'][i]), clean(L_['name'][i])
            if not r or not nm: continue
            upsert_student(cls, r, nm, **{k: clean(L_[k][i]) for k in af if k not in FIXED_FIELDS and i < len(L_[k])}); saved += 1
        commit(); flash('%d students save hue%s.' % (saved, (', %d hata diye' % deleted) if deleted else ''))
        return redirect(url_for('students', **{'class': cls}))
    draft = get_draft(request.args.get('draft'), 'students', cls) if cls else None
    if draft:
        stu = [dict(id='', **{k: r.get(k, '') for k in ALL_KEYS}) for r in draft['payload']['students']]
    else:
        stu = [dict(r) for r in q('SELECT * FROM students WHERE class_name=? ORDER BY CAST(roll AS INTEGER), roll', (cls,))] if cls else []
    return render_template('students.html', cls=cls, cl=cl, stu=stu, draft=draft, ai=ai.have_key(),
                           total=q('SELECT COUNT(*) c FROM students WHERE class_name=?', (cls,)).fetchone()['c'] if cls else 0)

@app.route('/students/sheet.pdf')
def students_sheet():
    cls, _ = pick_class()
    if not cls: abort(404)
    try: rows = max(10, min(100, int(request.args.get('rows', 40))))
    except ValueError: rows = 40
    return send_file(io.BytesIO(pdfgen.build_students_sheet(school(), cls, rows, active_fields(), active_theme())), mimetype='application/pdf', as_attachment=True, download_name='Student_Details_Form_Class_%s.pdf' % cls)

@app.route('/students/scan', methods=['POST'])
def students_scan():
    cls, _ = pick_class()
    back = redirect(url_for('students', **{'class': cls}))
    if not ai.have_key():
        flash_err('Gemini key set nahi hai. Project folder (jahan app.py hai) me ".env" file banao: GEMINI_API_KEY=apni_key'); return back
    try:
        tmp = os.urandom(4).hex()
        imgs = save_photos(request.files.getlist('photos'), tmp)
        rows = ai.read_students([os.path.join(UP, i) for i in imgs], [(f[0], f[2]) for f in active_fields()])
        if not rows: raise ai.AIError('Photo se koi student row nahi padh paaye. Saaf, seedhi aur roshni wali photo lo.')
        did = new_draft('students', cls, '', {'students': rows}, imgs)
    except ai.AIError as e:
        flash(str(e), 'aierr'); return back
    except ValueError as e:
        flash_err(str(e)); return back
    except Exception as e:
        app.logger.exception('students_scan crash')
        flash_err('Scan error: %s' % e); return back
    flash('AI ne %d students padhe. Neeche check karo, galti ho to theek karo, phir Save dabao.' % len(rows))
    return redirect(url_for('students', **{'class': cls, 'draft': did}))

# ---------- marks
def marks_columns(cls, exam):
    L = load_class(cls, exam); cols = class_cols(L['subs']); out = []
    for s in L['subs']:
        for c in cols:
            mx = s['maxes'].get(c, 0)
            if mx > 0: out.append({'i': len(out), 'kind': 'm', 'group': s['name'], 'label': c, 'max': mx, 'sub': s['name'], 'comp': c})
    for a in csv_list(S('coareas')):
        out.append({'i': len(out), 'kind': 'co', 'group': 'Co-Scholastic', 'label': a, 'max': None, 'area': a})
    return L, out

def grouped(cols):
    out = []
    for c in cols:
        if out and out[-1][0] == c['group']: out[-1][1].append(c)
        else: out.append((c['group'], [c]))
    return out

@app.route('/marks')
def marks():
    cls, cl = pick_class(); exam = exam_name()
    info = None
    if cls:
        res, L = class_results(cls, exam)
        info = {'students': len(res), 'entered': sum(1 for r in res if r['has']), 'pending': sum(1 for r in res if r['result'] == 'PENDING'), 'subs': L['subs']}
    exams = [r['exam'] for r in q('SELECT DISTINCT exam FROM marks')]
    if exam not in exams: exams.insert(0, exam)
    return render_template('marks.html', cls=cls, cl=cl, exam=exam, info=info, exams=exams, ai=ai.have_key())

@app.route('/marks/sheet.pdf')
def marks_sheet():
    cls, _ = pick_class(); exam = exam_name()
    if not cls: abort(404)
    L, cols = marks_columns(cls, exam)
    if not L['subs'] or not L['stu']:
        flash_err('Pehle is class ke subjects (School Setup) aur students (Students page) bharo.'); return redirect(url_for('marks', **{'class': cls}))
    groups = grouped(cols) + ([('Remarks', [{'label': 'Remarks', 'max': None, 'w': 4}])] if fmt_opts()['remarks'] else [])
    return send_file(io.BytesIO(pdfgen.build_marks_sheet(school(), cls, exam, L['stu'], groups, tpl=active_theme())), mimetype='application/pdf', as_attachment=True,
                     download_name='Marks_Sheet_Class_%s.pdf' % cls)

@app.route('/marks/scan', methods=['POST'])
def marks_scan():
    cls, _ = pick_class(); exam = exam_name()
    back = redirect(url_for('marks', **{'class': cls, 'exam': exam}))
    if not ai.have_key():
        flash_err('Gemini key set nahi hai. Project folder (jahan app.py hai) me ".env" file banao: GEMINI_API_KEY=apni_key'); return back
    L, cols = marks_columns(cls, exam)
    if not L['stu'] or not cols:
        flash_err('Pehle subjects aur students bharo.'); return back
    desc = [{'i': c['i'], 'desc': ('%s - %s (max %s)' % (c['sub'], c['comp'], n(c['max']))) if c['kind'] == 'm' else ('Co-Scholastic - %s (grade)' % c['area'])} for c in cols]
    try:
        tmp = os.urandom(4).hex()
        imgs = save_photos(request.files.getlist('photos'), tmp)
        got = ai.read_marks([os.path.join(UP, i) for i in imgs], cls, desc)
        if not got: raise ai.AIError('Photo se koi row nahi padh paaye. Saaf, seedhi aur roshni wali photo lo.')
        did = new_draft('marks', cls, exam, {'rows': got}, imgs)
    except ai.AIError as e:
        flash(str(e), 'aierr'); return back
    except ValueError as e:
        flash_err(str(e)); return back
    except Exception as e:
        app.logger.exception('marks_scan crash')
        flash_err('Scan error: %s' % e); return back
    flash('AI ne %d students ki rows padhi. Neeche check karo (peele cells AI ne bhare), phir Save dabao.' % len(got))
    return redirect(url_for('marks_review', **{'class': cls, 'exam': exam, 'draft': did}))

@app.route('/marks/review', methods=['GET', 'POST'])
def marks_review():
    cls, cl = pick_class(); exam = exam_name()
    if not cls: return redirect(url_for('marks'))
    L, cols = marks_columns(cls, exam)
    if request.method == 'POST':
        errors, cells, nst = [], 0, 0
        for s in L['stu']:
            sid = s['id']; touched = False; co = {}
            for c in cols:
                v = request.form.get('v_%d_%d' % (sid, c['i']), '').strip()
                if c['kind'] == 'm':
                    key = (sid, exam, c['sub'], c['comp'])
                    if v == '':
                        q('DELETE FROM marks WHERE student_id=? AND exam=? AND subject=? AND comp=?', key); continue
                    if v.upper() in ('AB', 'A', 'ABS', 'ABSENT'):
                        q('INSERT OR REPLACE INTO marks(student_id,exam,subject,comp,marks,absent) VALUES(?,?,?,?,NULL,1)', key); cells += 1; touched = True; continue
                    m_ = re.match(r'^\s*(\d+(?:\.\d+)?)', v)
                    if not m_: errors.append('Roll %s, %s %s: "%s" number nahi hai' % (s['roll'], c['sub'], c['label'], v)); continue
                    x = float(m_.group(1))
                    if x > c['max']: errors.append('Roll %s, %s %s: %s max (%s) se zyada hai' % (s['roll'], c['sub'], c['label'], n(x), n(c['max']))); continue
                    q('INSERT OR REPLACE INTO marks(student_id,exam,subject,comp,marks,absent) VALUES(?,?,?,?,?,0)', (sid, exam, c['sub'], c['comp'], x)); cells += 1; touched = True
                else:
                    if v == '': continue
                    v = v.upper()
                    if v in GRADES: co[c['area']] = v
                    else: errors.append('Roll %s, %s: grade "%s" galat (A+/A/B/C/D)' % (s['roll'], c['label'], v))
            if fmt_opts()['remarks']: remark = clean(request.form.get('r_%d' % sid, ''))
            else:
                old = L['ex'].get(sid); remark = (old['remark'] if old else '') or ''
            if co or remark:
                q('INSERT OR REPLACE INTO extra(student_id,exam,co,remark) VALUES(?,?,?,?)', (sid, exam, json.dumps(co, ensure_ascii=False), remark)); touched = True
            else:
                q('DELETE FROM extra WHERE student_id=? AND exam=?', (sid, exam))
            nst += touched
        commit()
        flash('%d students ke %d marks save ho gaye.' % (nst, cells))
        if errors: flash_err('%d galtiyan (wo cells save nahi hue, theek karke dobara Save karo): ' % len(errors) + ' • '.join(errors[:8]) + (' …' if len(errors) > 8 else ''))
        return redirect(url_for('marks_review', **{'class': cls, 'exam': exam}) if errors else url_for('results', **{'class': cls, 'exam': exam}))
    # ---- GET: existing values, AI draft ke upar
    draft = get_draft(request.args.get('draft'), 'marks', cls)
    got = draft['payload']['rows'] if draft else {}
    vals, aicell, unmatched = {}, set(), []
    rolls = {s['roll'] for s in L['stu']}
    unmatched = [r for r in got if r not in rolls]
    for s in L['stu']:
        m = L['m'].get(s['id'], {}); ex = L['ex'].get(s['id']); co = json.loads(ex['co']) if ex and ex['co'] else {}
        for c in cols:
            if c['kind'] == 'm':
                v, ab = m.get((c['sub'], c['comp']), (None, False)); vals[(s['id'], c['i'])] = 'AB' if ab else ('' if v is None else n(v))
            else: vals[(s['id'], c['i'])] = co.get(c['area'], '')
        vals[(s['id'], 'r')] = (ex['remark'] if ex else '') or ''
        g = got.get(s['roll'], {})
        for c in cols:
            v = str(g.get('c%d' % c['i'], '')).strip()
            if v != '': vals[(s['id'], c['i'])] = v; aicell.add((s['id'], c['i']))
        if str(g.get('remark', '')).strip(): vals[(s['id'], 'r')] = g['remark'].strip(); aicell.add((s['id'], 'r'))
    return render_template('marks_review.html', cls=cls, exam=exam, L=L, cols=cols, groups=grouped(cols), vals=vals, aicell=aicell,
                           draft=draft, did=request.args.get('draft', ''), unmatched=unmatched)

# ---------- results
@app.route('/results')
def results():
    cls, cl = pick_class(); exam = exam_name()
    res = class_results(cls, exam)[0] if cls else []
    exams = [r['exam'] for r in q('SELECT DISTINCT exam FROM marks')]
    if exam not in exams: exams.insert(0, exam)
    return render_template('results.html', cls=cls, cl=cl, exam=exam, res=res, exams=exams)

def pdf_response(results_, exam, fname, dl):
    p = tpl_path()
    if not p or not tpl_ready(): return need_template_redirect()      # app apna koi result design nahi deta
    data = tplcard.build_template_pdf(school(), results_, exam, p, tpl_mapping())
    return send_file(io.BytesIO(data), mimetype='application/pdf', as_attachment=dl, download_name=fname)

@app.route('/result/<int:sid>.pdf')
def result_one(sid):
    st = q('SELECT * FROM students WHERE id=?', (sid,)).fetchone()
    if not st: abort(404)
    exam = exam_name(); res, _ = class_results(st['class_name'], exam)
    d = next(r for r in res if r['student']['id'] == sid)
    safe = re.sub(r'[^A-Za-z0-9]+', '_', st['name']).strip('_') or 'student'
    return pdf_response([d], exam, 'Result_%s_%s_Roll%s.pdf' % (st['class_name'], safe, st['roll']), request.args.get('dl') == '1')

@app.route('/results/class.pdf')
def result_class():
    cls, _ = pick_class(); exam = exam_name()
    res, _ = class_results(cls, exam)
    res = [r for r in res if r['has']]
    if not res:
        flash_err('Is class/exam ke marks abhi save nahi hue.'); return redirect(url_for('results', **{'class': cls, 'exam': exam}))
    return pdf_response(res, exam, 'Results_Class_%s.pdf' % cls, request.args.get('dl') == '1')

@app.route('/results/summary.xlsx')
def result_summary():
    cls, _ = pick_class(); exam = exam_name(); res, L = class_results(cls, exam)
    wb = Workbook(); ws = wb.active; ws.title = 'Result'
    ws['A1'] = '%s — Class %s — %s' % (S('school_name'), cls, exam); ws['A1'].font = Font(bold=True, size=13)
    hdr = ['Roll', 'Name'] + [s['name'] for s in L['subs']] + ['Total', 'Max', '%', 'Grade', 'Rank', 'Result']
    for i, h in enumerate(hdr, 1):
        c = ws.cell(row=3, column=i, value=h); c.font = Font(bold=True, color='FFFFFF'); c.fill = PatternFill('solid', fgColor='4F46E5'); c.border = thin(); c.alignment = Alignment(horizontal='center')
        ws.column_dimensions[get_column_letter(i)].width = 24 if i == 2 else 12
    for r, d in enumerate(res, 4):
        vals = [d['student']['roll'], d['student']['name']] + [s['total'] for s in d['subjects']] + [d['total'], d['max'], d['percent'], d['grade'], d['rank'], d['result']]
        for i, v in enumerate(vals, 1): ws.cell(row=r, column=i, value=v).border = thin()
    return xlsx_response(wb, 'Result_Summary_%s.xlsx' % cls)

# ---------- demo data / reset
@app.route('/demo', methods=['POST'])
def demo():
    rnd = random.Random(7)
    set_S('school_name', 'Demo Public School'); set_S('address', 'Sigra, Varanasi, Uttar Pradesh - 221010'); set_S('exam', 'Half Yearly Exam 2026-27')
    set_S('components', 'Unit Test,Half Yearly,Notebook'); set_S('coareas', 'Discipline,Reading Skill,Writing Skill,Creative Thinking')
    set_S('fields', 'father,mother,sid,dob'); set_S('show_rank', '1'); set_S('show_remarks', '1')
    try:
        from PIL import Image, ImageDraw, ImageFont
        im = Image.new('RGBA', (300, 300), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        d.ellipse((6, 6, 294, 294), fill=(79, 70, 229, 255)); d.ellipse((24, 24, 276, 276), outline=(255, 255, 255, 255), width=8)
        try: f = ImageFont.load_default(size=110)
        except TypeError: f = ImageFont.load_default()
        d.text((150, 150), 'DPS', fill='white', font=f, anchor='mm'); im.save(os.path.join(DATA, 'logo.png')); storage.put(os.path.join(DATA, 'logo.png')); set_S('logo', 'logo.png')
    except Exception: pass
    subs = [('Hindi', {'Unit Test': 20, 'Half Yearly': 70, 'Notebook': 10}), ('English', {'Unit Test': 20, 'Half Yearly': 70, 'Notebook': 10}),
            ('Maths', {'Unit Test': 20, 'Half Yearly': 70, 'Notebook': 10}), ('Science', {'Unit Test': 20, 'Half Yearly': 70, 'Notebook': 10}),
            ('Social Science', {'Unit Test': 20, 'Half Yearly': 70, 'Notebook': 10}), ('Drawing', {'Half Yearly': 50})]
    names = [('Aarav Singh', 'Rakesh Singh', 'Meena Singh'), ('Ananya Gupta', 'Vikas Gupta', 'Pooja Gupta'), ('Rohan Yadav', 'Dinesh Yadav', 'Sarita Yadav'),
             ('Priya Sharma', 'Anil Sharma', 'Kavita Sharma'), ('Aditya Mishra', 'Rajesh Mishra', 'Neha Mishra'), ('Sneha Verma', 'Ajay Verma', 'Rekha Verma'),
             ('Harsh Tiwari', 'Manoj Tiwari', 'Anita Tiwari'), ('Ishita Jaiswal', 'Sunil Jaiswal', 'Geeta Jaiswal')]
    exam = S('exam'); remarks = ['Bahut achha pradarshan, aise hi mehnat karte rahein.', 'Padhai me niyamit rahein, sudhar ki gunjaish hai.', 'Maths me aur dhyan dene ki zaroorat hai.', 'Anushasit aur mehnati chhatra.']
    for cn in ['5-A', '8-A']:
        q('INSERT OR IGNORE INTO classes(name) VALUES(?)', (cn,)); q('DELETE FROM subjects WHERE class_name=?', (cn,))
        for p, (nm, mx) in enumerate(subs): q('INSERT INTO subjects(class_name,name,maxes,pos) VALUES(?,?,?,?)', (cn, nm, json.dumps(mx), p))
        for i, (nm, fa, mo) in enumerate(names, 1):
            upsert_student(cn, str(i), nm, father=fa, mother=mo, sid='S%s%02d' % (cn[0], i), dob='%02d-%02d-%d' % (rnd.randint(1, 28), rnd.randint(1, 12), 2016 - int(cn[0]) + 5),
                           gender=rnd.choice('MF'), mobile='98%08d' % rnd.randint(0, 99999999))
            sid = q('SELECT id FROM students WHERE class_name=? AND roll=?', (cn, str(i))).fetchone()['id']
            for sname, mx in subs:
                lvl = rnd.uniform(.45, .98)
                for comp, m in mx.items():
                    q('INSERT OR REPLACE INTO marks(student_id,exam,subject,comp,marks,absent) VALUES(?,?,?,?,?,0)', (sid, exam, sname, comp, round(min(m, m * lvl * rnd.uniform(.9, 1.05))), ))
            q('INSERT OR REPLACE INTO extra(student_id,exam,co,remark) VALUES(?,?,?,?)', (sid, exam, json.dumps({a: rnd.choice(['A+', 'A', 'B']) for a in csv_list(S('coareas'))}), rnd.choice(remarks)))
    commit(); flash('Demo data load ho gaya: Demo Public School, class 5-A aur 8-A, 8-8 students, marks, logo sab. Ab Results page dekho.')
    return redirect(url_for('results', **{'class': '5-A'}))

@app.route('/reset', methods=['POST'])
def reset():
    for t in ('marks', 'extra', 'students', 'subjects', 'classes', 'settings'): q('DELETE FROM %s' % t)
    commit(); flash('Sab data saaf ho gaya.')
    return redirect(url_for('home'))

init_db()
if __name__ == '__main__':
    print('\n  Result Maker chal raha hai ->  http://127.0.0.1:5000\n')
    app.run(host='127.0.0.1', port=5000, debug=False)