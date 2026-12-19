"""Admin ke apne result card (photo / PDF) ko template bana kar uske upar har student ka data bharna.

Mapping (JSON, sab positions page ke fraction me 0..1, y upar se neeche):
{
  "size": 11, "bold": false, "color": "#111111",
  "items":  { "name": {"x":.3,"y":.2, "s":12, "a":"left|center|right", "w":.4}, ... },   # w = wrap width (fraction), s/a/w optional
  "masks":  [ {"x0":.1,"y0":.2,"x1":.3,"y1":.25}, ... ],   # purane (bhare hue) card ka data dhakne ke dabbe
  "tables": { "marks": {"y0":.4, "dy":.03, "s":10, "cols": {"subject":{"x":.1,"a":"left"}, "c:Unit Test":{"x":.4,"a":"center"}, "total":{...}, "grade":{...}}},
              "co":    {"y0":.8, "dy":.03, "cols": {"area":{"x":.1}, "grade":{"x":.4}}} }
}
"""
import io, os, datetime
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader, simpleSplit

A4_P, A4_L = 595.2756, 841.8898

# (key, label, sample) — admin ko "kahan likhna hai" chunne ke liye
FIELD_CATALOG = [
    ('school_name', 'School ka naam', 'DEMO PUBLIC SCHOOL'), ('school_address', 'School ka address', 'Sigra, Varanasi - 221010'), ('logo', 'School Logo (agar card me nahi hai)', ''),
    ('name', 'Student Name', 'Rahul Kumar'), ('roll', 'Roll No', '12'), ('class', 'Class', '5-A'), ('exam', 'Exam', 'Half Yearly Exam 2026-27'),
    ('father', "Father's Name", 'Suresh Kumar'), ('mother', "Mother's Name", 'Sunita Devi'), ('sid', 'Student ID / SR No', 'S101'), ('dob', 'Date of Birth', '12-05-2015'),
    ('gender', 'Gender', 'M'), ('mobile', 'Mobile No', '9876543210'), ('aadhaar', 'Aadhaar No', '1234 5678 9012'), ('address', 'Address', 'Sigra, Varanasi'),
    ('total', 'Grand Total (mile hue marks)', '412'), ('max', 'Grand Total (kul marks)', '500'), ('percent', 'Percentage', '82.4%'),
    ('grade', 'Overall Grade', 'A'), ('rank', 'Rank', '3'), ('result', 'Result (PASS / FAIL)', 'PASS'),
    ('remark', 'Remarks (teacher ki tippani)', 'Rahul ne achha kiya. Mehnat jaari rakhein.'), ('date', 'Date (aaj ki)', ''),
]
WRAP_DEFAULT = {'remark': .5, 'address': .5}

# table ke column: subject | c:<marks column> | total | smax | grade     /  co-scholastic: area | grade
CO_COLS = [('area', 'Area ka naam'), ('grade', 'Grade')]


def field_catalog(components):
    """Fixed fields + har marks column ke 'TOTAL' row wale fields (sab subjects ka jod)."""
    extra = []
    for c in components:
        extra += [('xt:' + c, c + ' - TOTAL row: kul max marks', '200'), ('ct:' + c, c + ' - TOTAL row: mile hue marks', '156')]
    return FIELD_CATALOG[:-1] + extra + FIELD_CATALOG[-1:]


def marks_cols(components):
    cols = [('subject', 'Subject ka naam')]
    for c in components:
        cols += [('c:' + c, c + ' - Marks Obtained'), ('x:' + c, c + ' - Max Marks')]
    return cols + [('total', 'Subject Total'), ('smax', 'Subject ke kul marks'), ('grade', 'Subject Grade')]


def page_size(iw, ih):
    w = A4_P if ih >= iw else A4_L
    return w, w * ih / iw


def _txt(s):
    return ('' if s is None else str(s)).encode('latin-1', 'replace').decode('latin-1')


def _n(x):
    s = ('%.2f' % float(x)).rstrip('0').rstrip('.')
    return s or '0'


def values_for(school, d, exam):
    st = d['student']
    v = {k: st.get(k, '') or '' for k in ('name', 'roll', 'father', 'mother', 'sid', 'dob', 'gender', 'mobile', 'aadhaar', 'address')}
    v.update({'class': st.get('class_name', ''), 'exam': exam, 'school_name': school.get('name', ''), 'school_address': school.get('address', ''),
              'total': _n(d['total']), 'max': _n(d['max']), 'percent': _n(d['percent']) + '%', 'grade': d['grade'],
              'rank': str(d['rank'] or '-'), 'result': d['result'], 'remark': d.get('remark', ''), 'date': datetime.date.today().strftime('%d-%m-%Y')})
    for j, comp in enumerate(d.get('cols', [])):      # TOTAL row: us column ke sab subjects ka jod
        cs = [sb['cells'][j] for sb in d['subjects'] if j < len(sb['cells']) and not sb['cells'][j].get('na')]
        v['xt:' + comp] = _n(sum(x['max'] for x in cs)); v['ct:' + comp] = _n(sum((x['marks'] or 0) for x in cs if not x.get('absent')))
    return v


def _cell(c):
    if c.get('na'): return ''
    if c.get('absent'): return 'AB'
    return '-' if c.get('marks') is None else _n(c['marks'])


def _hex(h):
    try: return colors.HexColor(h)
    except Exception: return colors.HexColor('#111111')


def _mask_rects(img_path, masks, iw, ih):
    """Har mask ke neeche ka sabse jyada rang (card ka background) nikalo, taaki dhakna dikhe nahi."""
    from PIL import Image as PI
    im = PI.open(img_path).convert('RGB'); out = []
    for mk in masks:
        x0, y0, x1, y1 = mk['x0'], mk['y0'], mk['x1'], mk['y1']
        crop = im.crop((int(x0 * iw), int(y0 * ih), max(int(x0 * iw) + 1, int(x1 * iw)), max(int(y0 * ih) + 1, int(y1 * ih))))
        small = crop.resize((min(crop.width, 30), min(crop.height, 30)), PI.NEAREST)
        cnt, col = max(small.getcolors(1000) or [(1, (255, 255, 255))])
        out.append(((x0, y0, x1, y1), tuple(v / 255 for v in col)))
    return out


def build_template_pdf(school, results, exam, img_path, mapping):
    """results: app.calc() ke dicts. Har student = card ka ek page. Returns PDF bytes."""
    from PIL import Image as PI
    iw, ih = PI.open(img_path).size
    W, H = page_size(iw, ih)
    bg = ImageReader(img_path)
    logo = None
    if school.get('logo') and os.path.exists(school['logo']):
        try: logo = ImageReader(school['logo'])
        except Exception: logo = None
    m = mapping or {}
    gsize = float(m.get('size') or 11)
    font = 'Helvetica-Bold' if m.get('bold') else 'Helvetica'
    ink = _hex(m.get('color') or '#111111')
    items, tables = m.get('items') or {}, m.get('tables') or {}
    masks = _mask_rects(img_path, m.get('masks') or [], iw, ih)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setTitle('Result'); c.setAuthor(school.get('name', ''))

    def put(text, fx, fy, size, align, maxw=None):
        text = _txt(text)
        if not text: return
        w = c.stringWidth(text, font, size)
        if maxw and w > maxw: size = max(5.5, size * maxw / w); w = c.stringWidth(text, font, size)
        x = fx * W
        if align == 'center': x -= w / 2
        elif align == 'right': x -= w
        c.setFont(font, size); c.drawString(x, H - fy * H - .35 * size, text)

    def wrapped(text, fx, fy, size, align, wfrac):
        lines = simpleSplit(_txt(text), font, size, wfrac * W)
        for i, ln in enumerate(lines):
            put(ln, fx, fy + i * size * 1.25 / H, size, align)

    for idx, d in enumerate(results):
        c.drawImage(bg, 0, 0, W, H)
        for (x0, y0, x1, y1), rgb in masks:      # bhare hue card ka purana data dhako (card ke apne rang se)
            c.setFillColorRGB(*rgb); c.rect(x0 * W, H - y1 * H, (x1 - x0) * W, (y1 - y0) * H, stroke=0, fill=1)
        c.setFillColor(ink)
        val = values_for(school, d, exam)
        for key, it in items.items():
            if key == 'logo':
                if logo:
                    bw = float(it.get('w') or .09) * W; lw, lh = logo.getSize(); r = min(bw / lw, bw / lh)
                    c.drawImage(logo, it['x'] * W - lw * r / 2, H - it['y'] * H - lh * r / 2, lw * r, lh * r, mask='auto', preserveAspectRatio=True)
                continue
            text = val.get(key, '')
            if not text: continue
            size, al = float(it.get('s') or gsize), it.get('a') or 'left'
            wf = it.get('w') or WRAP_DEFAULT.get(key)
            if wf and it.get('nw'): put(text, it['x'], it['y'], size, al, maxw=float(wf) * W)
            elif wf and key in WRAP_DEFAULT: wrapped(text, it['x'], it['y'], size, al, float(wf))
            else: put(text, it['x'], it['y'], size, al, maxw=(W - it['x'] * W - 12) if al == 'left' else None)
        # ---- marks table
        t = tables.get('marks')
        if t and t.get('cols'):
            size, dy = float(t.get('s') or gsize), float(t.get('dy') or .03)
            xs = sorted(cc['x'] for cc in t['cols'].values())
            comp_idx = {name: i for i, name in enumerate(d['cols'])}
            for ri, s in enumerate(d['subjects']):
                y = float(t['y0']) + ri * dy
                for key, cc in t['cols'].items():
                    if key == 'subject': tx = s['name']
                    elif key.startswith('c:'):
                        j = comp_idx.get(key[2:]); tx = _cell(s['cells'][j]) if j is not None else ''
                    elif key.startswith('x:'):
                        j = comp_idx.get(key[2:]); cj = s['cells'][j] if j is not None else None
                        tx = _n(cj['max']) if cj and not cj.get('na') else ''
                    elif key == 'total': tx = _n(s['total'])
                    elif key == 'smax': tx = _n(s['max'])
                    elif key == 'grade': tx = s['grade']
                    else: tx = ''
                    al = cc.get('a') or ('left' if key == 'subject' else 'center')
                    nxt = [x for x in xs if x > cc['x'] + 1e-6]
                    mw = ((nxt[0] - cc['x']) * W - 14) if (al == 'left' and nxt) else None
                    put(tx, cc['x'], y, size, al, maxw=mw)
        # ---- co-scholastic
        t = tables.get('co')
        if t and t.get('cols') and d.get('co'):
            size, dy = float(t.get('s') or gsize), float(t.get('dy') or .03)
            for ri, (area, gr) in enumerate(d['co']):
                y = float(t['y0']) + ri * dy
                for key, cc in t['cols'].items():
                    put(area if key == 'area' else gr, cc['x'], y, size, cc.get('a') or ('left' if key == 'area' else 'center'))
        c.showPage()
    c.save()
    return buf.getvalue()


def clean_mapping(raw, allowed_items, allowed_cols):
    """Browser se aaya JSON saaf karo: sirf jaane-pehchane keys, numbers 0..1 me."""
    def f(v, lo=0.0, hi=1.0, d=None):
        try: x = float(v)
        except (TypeError, ValueError): return d
        return min(max(x, lo), hi)
    out = {'size': f(raw.get('size'), 5, 40, 11), 'bold': bool(raw.get('bold')), 'color': raw.get('color') if isinstance(raw.get('color'), str) and len(raw['color']) == 7 and raw['color'][0] == '#' else '#111111',
           'items': {}, 'tables': {}, 'masks': []}
    for k, it in (raw.get('items') or {}).items():
        if k not in allowed_items or not isinstance(it, dict): continue
        x, y = f(it.get('x')), f(it.get('y'))
        if x is None or y is None: continue
        o = {'x': round(x, 5), 'y': round(y, 5)}
        if f(it.get('s'), 5, 40): o['s'] = f(it.get('s'), 5, 40)
        if it.get('a') in ('left', 'center', 'right'): o['a'] = it['a']
        if f(it.get('w'), .02, 1): o['w'] = round(f(it.get('w'), .02, 1), 4)
        if it.get('nw'): o['nw'] = 1
        out['items'][k] = o
    for mk in (raw.get('masks') or [])[:600]:
        if not isinstance(mk, dict): continue
        x0, y0, x1, y1 = (f(mk.get(k)) for k in ('x0', 'y0', 'x1', 'y1'))
        if None in (x0, y0, x1, y1) or x1 - x0 < .002 or y1 - y0 < .002: continue
        out['masks'].append({'x0': round(x0, 5), 'y0': round(y0, 5), 'x1': round(x1, 5), 'y1': round(y1, 5)})
    for tn, cols_allowed in allowed_cols.items():
        t = (raw.get('tables') or {}).get(tn)
        if not isinstance(t, dict): continue
        y0 = f(t.get('y0'))
        if y0 is None: continue
        o = {'y0': round(y0, 5), 'dy': round(f(t.get('dy'), .005, .2, .03), 5), 'cols': {}}
        if f(t.get('s'), 5, 40): o['s'] = f(t.get('s'), 5, 40)
        for k, cc in (t.get('cols') or {}).items():
            if k not in cols_allowed or not isinstance(cc, dict) or f(cc.get('x')) is None: continue
            oc = {'x': round(f(cc.get('x')), 5)}
            if cc.get('a') in ('left', 'center', 'right'): oc['a'] = cc['a']
            o['cols'][k] = oc
        if o['cols']: out['tables'][tn] = o
    return out


def _box(b):
    """AI ka box [ymin,xmin,ymax,xmax] (0-1000) -> (y0,x0,y1,x1) fraction."""
    try:
        v = [min(max(float(x) / 1000, 0.0), 1.0) for x in b]
    except (TypeError, ValueError): return None
    if len(v) != 4 or v[2] <= v[0] or v[3] <= v[1]: return None
    return v


def layout_to_mapping(j, ph, allowed_items, marks_keys, co_keys):
    """AI ke padhe layout (j) se mapping banao. filled=True ho to purana data dhakne ke masks bhi."""
    filled = bool(j.get('filled'))
    items, masks, tables = {}, [], {}
    for k, b in (j.get('fields') or {}).items():
        bx = _box(b)
        if k not in allowed_items or k == 'logo' or not bx: continue
        y0, x0, y1, x1 = bx
        it = {'x': round(x0 + .003, 5), 'y': round((y0 + y1) / 2, 5)}
        if k in WRAP_DEFAULT:
            it['w'] = round(max(.12, x1 - x0), 4); it['y'] = round(y0 + min(.012, (y1 - y0) / 2), 5)
            if (y1 - y0) * ph < 20: it['y'] = round((y0 + y1) / 2, 5); it['nw'] = 1      # ek line ki jagah: wrap nahi, fit
        items[k] = it
        if filled: masks.append({'x0': x0 - .003, 'y0': y0, 'x1': x1 + .003, 'y1': y1})
    dys = []
    for tn, keys, tag in (('marks', marks_keys, 'marks_table'), ('co', co_keys, 'co_table')):
        t = j.get(tag)
        if not isinstance(t, dict): continue
        try: y0c, rh, n = float(t['first_row_center_y']) / 1000, float(t['row_height']) / 1000, int(t.get('filled_rows') or 0)
        except (KeyError, TypeError, ValueError): continue
        if rh <= .004: continue
        cols = {}
        for key, b in (t.get('columns') or {}).items():
            bx = _box(b)
            if key not in keys or not bx: continue
            _, x0, _, x1 = bx
            left = key in ('subject', 'area')
            cols[key] = {'x': round(x0 + .004 if left else (x0 + x1) / 2, 5), 'a': 'left' if left else 'center'}
            if filled:
                for r in range(min(n, 40)):
                    cy = y0c + r * rh
                    masks.append({'x0': x0 + .002, 'y0': cy - rh * .36, 'x1': x1 - .002, 'y1': cy + rh * .36})
        if cols:
            tables[tn] = {'y0': round(y0c, 5), 'dy': round(rh, 5), 'cols': cols}; dys.append(rh)
    size = min(12, max(7, (sum(dys) / len(dys)) * ph * .5)) if dys else 10
    return {'size': round(size, 1), 'items': items, 'tables': tables, 'masks': masks, 'filled': filled}
