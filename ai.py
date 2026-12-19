"""Google Gemini (free tier) se handwritten sheet aur result card template ki photo padhna (standard urllib)."""
import os, json, base64, re, time, urllib.request, urllib.error

BASE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MODEL = 'gemini-3.8-flash'
FALLBACKS = ['gemini-3.6-flash', 'gemini-3.5-flash-lite']


class AIError(Exception):
    pass


def _env():
    """.env file har baar dobara padhta hai, to key badalne par restart nahi chahiye."""
    p = os.path.join(BASE, '.env')
    if os.path.exists(p):
        for line in open(p, encoding='utf-8-sig'):
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            k, v = k.strip(), v.strip().strip('"\'')
            if k and v:
                os.environ[k] = v


def api_key():
    _env()
    return os.environ.get('GEMINI_API_KEY', '').strip()


def have_key():
    return bool(api_key())


def _post(model, body, key):
    url = 'https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent' % model
    req = urllib.request.Request(
        url,
        json.dumps(body).encode(),
        {'Content-Type': 'application/json', 'x-goog-api-key': key}
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def _mime(data):
    if data.startswith(b'\x89PNG'):
        return 'image/png'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    if data.startswith(b'%PDF'):
        return 'application/pdf'
    return 'image/jpeg'


def call(prompt, image_paths):
    key = api_key()
    if not key:
        raise AIError('Gemini key set nahi hai. Project folder me .env file ya Vercel Environment Variables me GEMINI_API_KEY=... likho.')
    parts = [{'text': prompt}]
    for p in image_paths:
        with open(p, 'rb') as f:
            data = f.read()
        parts.append({'inline_data': {'mime_type': _mime(data), 'data': base64.b64encode(data).decode()}})
    body = {
        'contents': [{'role': 'user', 'parts': parts}],
        'generationConfig': {'responseMimeType': 'application/json', 'maxOutputTokens': 32768},
    }

    first_model = os.environ.get('GEMINI_MODEL', '').strip() or DEFAULT_MODEL
    models = [first_model] + [m for m in FALLBACKS if m != first_model]
    last, j, busy, limit = '', None, False, False

    for rnd in range(3):
        busy = False
        for m in models:
            try:
                j = _post(m, body, key)
                break
            except urllib.error.HTTPError as e:
                try: msg = json.load(e).get('error', {}).get('message', '')
                except Exception: msg = ''
                last = '%s (model %s, code %s)' % (msg or 'API error', m, e.code)
                if e.code in (401, 403) or (e.code == 400 and 'api key' in msg.lower()):
                    raise AIError('Gemini API key galat hai ya active nahi hai: ' + msg)
                if e.code == 404:
                    continue
                if e.code == 429:
                    limit = True; continue
                if e.code in (500, 502, 503, 504):
                    busy = True; continue
                raise AIError('Gemini error: ' + last)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                busy = True; last = 'network: %s' % getattr(e, 'reason', e); continue
        if j is not None or not busy:
            break
        time.sleep(3 * (rnd + 1))

    if j is None:
        if busy:
            raise AIError('Gemini server abhi busy hai. Kuch der baad dobara try karo. Last: ' + last)
        if limit:
            raise AIError('Gemini ki free limit abhi poori ho gayi hai. Thodi der baad ya kal try karo. Last: ' + last)
        raise AIError('Gemini model nahi mila. GEMINI_MODEL sahi naam se likho. Last: ' + last)

    cand = (j.get('candidates') or [{}])[0]
    text = ''.join(p.get('text', '') for p in (cand.get('content') or {}).get('parts', []) if not p.get('thought'))
    if not text.strip():
        raise AIError('Gemini ne khali jawab diya, dobara try karo (photo saaf aur seedhi lo).')
    text = re.sub(r'^```(?:json)?|```$', '', text.strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r'\{.*\}', text, re.S)
        if m:
            try: return json.loads(m.group(0))
            except ValueError: pass
    raise AIError('Gemini ka jawab samajh nahi aaya, dobara try karo.')


def read_students(images, fields=None):
    """fields: [(key, 'AI ke liye column naam'), ...] — school ke result format ke hisab se. Roll aur name hamesha."""
    fields = fields or [('roll', 'Roll No'), ('name', 'Student Name'), ('father', "Father's Name"), ('mother', "Mother's Name"),
                        ('sid', 'Student ID / SR No'), ('dob', 'Date of Birth (DD-MM-YYYY)')]
    keys = [k for k, _ in fields]
    cols = ', '.join(l for _, l in fields)
    shape = '{"students":[{%s}]}' % ','.join('"%s":""' % k for k in keys)
    prompt = ("Ye ek school ki handwritten 'Student Details' form ki photo(s) hai (printed table, haath se bhari hui). "
              "Columns left se right: %s. "
              "Har bhari hui row ke liye ek object do. Bilkul khali rows chhod do. Jo likha hai wahi padho, andaza sirf tab lagao jab akshar dhundhle ho. "
              "Date of Birth ho to DD-MM-YYYY format me likho. Gender ho to M ya F. "
              "Sirf JSON do is shape me: %s") % (cols, shape)
    j = call(prompt, images)
    out = []
    for r in j.get('students', []):
        if isinstance(r, dict) and str(r.get('roll', '')).strip() and str(r.get('name', '')).strip():
            out.append({k: str(r.get(k, '') or '').strip() for k in keys})
    return out


def read_marks(images, cls, cols):
    """cols: [{'i':0,'desc':'Hindi - Unit Test (max 20)'}, ...]  (+ remark). Returns {roll: {'c0':'17',..., 'remark':''}}"""
    lines = '\n'.join('  "c%d": %s' % (c['i'], c['desc']) for c in cols)
    prompt = ("Ye ek school ki handwritten 'Marks Sheet' ki photo(s) hai, Class %s. Printed table hai jisme har student ki row hai "
              "(Roll No aur naam printed hain) aur marks haath se likhe hain. Ek se zyada photo ho sakti hain (alag-alag part / page).\n"
              "Columns ke keys ye hain (header me jo likha hai usse match karo):\n%s\n  \"remark\": Remarks column\n\n"
              "Har student row ke liye roll number (jaisa printed hai) aur har column ki likhi hui value do. "
              "Number sirf digits me (decimal ho to jaise 7.5). Absent ho to \"AB\". Grade wale columns me A+, A, B, C ya D. "
              "Cell khali ho to \"\" do. Jo likha hai wahi padho — apni taraf se marks mat banao. Sirf utne keys do jo photo me dikhte hain.\n"
              'Sirf JSON do: {"rows":[{"roll":"1","values":{"c0":"17","c1":"62"}}]}') % (cls, lines)
    j = call(prompt, images)
    out = {}
    for r in j.get('rows', []):
        if not isinstance(r, dict): continue
        roll = str(r.get('roll', '')).strip()
        if not roll: continue
        if roll.endswith('.0'): roll = roll[:-2]
        vals = r.get('values') or {}
        d = out.setdefault(roll, {})
        for k, v in vals.items():
            v = '' if v is None else str(v).strip()
            if v != '' or k not in d: d[k] = v
    return out


def _parse_box(box, pad=0.0):
    if not (isinstance(box, list) and len(box) == 4):
        return None
    try:
        y0, x0, y1, x1 = [float(x) for x in box]
        if y1 <= y0 or x1 <= x0:
            return None
        return [max(0.0, y0 - pad), max(0.0, x0 - pad), min(1000.0, y1 + pad), min(1000.0, x1 + pad)]
    except (TypeError, ValueError):
        return None


def _hex(val, default):
    s = str(val or '').strip()
    return s if re.fullmatch(r'#[0-9a-fA-F]{6}', s) else default


def crop_region(image_path, box, out_path, trim_white=True, max_w=1600, quality=92):
    """Photo se exact region kaat kar crisp JPEG save karta hai."""
    if not box or not os.path.exists(image_path):
        return False
    try:
        from PIL import Image, ImageChops
        im = Image.open(image_path).convert('RGB')
        w, h = im.size
        y0, x0, y1, x1 = box
        c0 = (max(0, int(x0 * w / 1000)), max(0, int(y0 * h / 1000)),
              min(w, int(x1 * w / 1000)), min(h, int(y1 * h / 1000)))
        if c0[2] - c0[0] < 16 or c0[3] - c0[1] < 16:
            return False
        cropped = im.crop(c0)
        if trim_white:
            bg = Image.new('RGB', cropped.size, (255, 255, 255))
            diff = ImageChops.difference(cropped, bg).convert('L').point(lambda px: 255 if px > 18 else 0)
            bb = diff.getbbox()
            if bb:
                pad = 4
                cropped = cropped.crop((
                    max(0, bb[0] - pad), max(0, bb[1] - pad),
                    min(cropped.width, bb[2] + pad), min(cropped.height, bb[3] + pad)
                ))
        if cropped.width > max_w:
            nh = max(1, int(cropped.height * max_w / cropped.width))
            cropped = cropped.resize((max_w, nh), Image.LANCZOS)
        cropped.save(out_path, format='JPEG', quality=quality, optimize=True)
        return True
    except Exception:
        return False


def crop_logo(image_path, box, out_path):
    """Photo se school logo kaat kar save karta hai."""
    return crop_region(image_path, box, out_path, trim_white=True, max_w=500, quality=94)


def read_format(images, field_defs):
    """Uploaded result card photo/PDF ko SAME-TO-SAME template ki tarah padhta hai."""
    fl = '\n'.join('  "%s": %s' % (k, l) for k, l in field_defs)
    prompt = (
        "Ye ek school ke Result Card / Progress Report / Marksheet ki photo hai. Hume bilkul SAME-TO-SAME is card jaisa "
        "result PDF banana hai (same header banner, logos, school name style, outer frame, colors, aur table layout).\n"
        "Jo card par dikh raha hai wahi exact nikalo, kuch bhi guess karke mat badlo:\n"
        "1. school_name: Top header me chhapa school ka main naam exact copy karo.\n"
        "2. subtitle: School naam ke neeche chhoti tagline / board line, na ho to \"\".\n"
        "3. address: Header me address / website / phone line ho to, na ho to \"\".\n"
        "4. exam: Exam ka naam (na dikhe to \"\"). class: Class (jaise '5', '8', 'UKG'; na dikhe to \"\").\n"
        "5. Visual Bounding Boxes (0 se 1000 scale par [ymin, xmin, ymax, xmax]):\n"
        "   - header_box: Top school header ka POORA banner box (left logo, school name, subtitle, address/website, right logo, aur neeche divider line shamil karte hue, outer page border chhodkar aur Exam title se upar khatam).\n"
        "   - logo_box: Left side ke school logo / emblem ka exact box. Na ho to null.\n"
        "   - logo2_box: Right side me dusra logo / crest ho to uska exact box. Na ho to null.\n"
        "   - notice_box: Bottom-right side me koi extra bordered notice/admission box hai to uska box, warna null.\n"
        "   - footer_box: Neeche koi 'Disclaimer' ya 'Instructions' wala bordered box hai to uska box, warna null.\n"
        "6. components: Marks table ke main exam columns ke naam left se right (jaise ['UNIT TEST', 'HALF YEARLY']). "
        "'Max Marks', 'Marks Obt.', 'Total', 'Grand Total', 'Grade', 'Percentage', 'Rank', 'Subject' ko components me mat daalo.\n"
        "7. subjects: Har subject ka exact naam aur har component ke max marks (number).\n"
        "8. coareas: Co-scholastic areas ke naam. Na ho to [].\n"
        "9. student_fields: Card par dikhne wali student details — sirf in keys me se chuno:\n%s\n"
        "(Student Name aur Roll No is list me mat daalo.)\n"
        "10. show_rank: Card par Rank hai to true. show_remarks: Remarks box/line hai to true.\n"
        "11. design: Card ke EXACT frame, colors aur layout nikalo:\n"
        "   - page_border: 'double', 'thick', 'thin', ya 'none'.\n"
        "   - page_border_color: Outer page border line ka ASLI hex rang.\n"
        "   - accent: Exam title / Progress Report heading ka primary hex rang.\n"
        "   - sub_accent: Subtitle/tagline ka hex rang, warna accent jaisa.\n"
        "   - table_head_bg: Marks table ke header row ka ASLI background hex rang.\n"
        "   - table_head_fg: Marks table ke header text ka hex rang.\n"
        "   - grid_color: Table lines ka hex rang.\n"
        "   - remark_color: Remarks ke text ka hex rang.\n"
        "   - band: true agar school name ke peeche solid colored header patti hai, false agar safed background hai.\n"
        "   - rule: true agar header ke neeche colored divider line hai, warna false.\n"
        "   - exam_underline: true agar 'PROGRESS REPORT - CLASS ...' underlined hai, warna false.\n"
        "   - font: 'Times' agar serif font hai, 'Helvetica' agar clean sans-serif font hai.\n"
        "   - split_cols: true agar har exam component ke neeche 2 alag sub-columns ('Max Marks' aur 'Marks Obt.') bane hain, warna false.\n"
        "   - boxed_info: true agar Student Details ek bordered horizontal table box me hain, warna false.\n"
        "   - bottom_split: true agar Co-Scholastic table LEFT side me aur Result/Percentage/Rank table RIGHT side me hain, warna false.\n"
        "   - show_grade_col: true agar marks table ke right end me 'Grade' column bana hai, warna false.\n"
        "   - show_signatures: true agar card par Teacher / Parent / Principal ke signature lines hain, warna false.\n"
        'Sirf JSON do: {"school_name":"","subtitle":"","address":"","exam":"","class":"",'
        '"header_box":[6,8,132,992],"logo_box":null,"logo2_box":null,"notice_box":null,"footer_box":null,'
        '"components":["UNIT TEST","HALF YEARLY"],"subjects":[{"name":"ENGLISH","max":{"UNIT TEST":20,"HALF YEARLY":25}}],'
        '"coareas":[],"student_fields":["father","sid"],"show_rank":true,"show_remarks":true,'
        '"design":{"page_border":"thin","page_border_color":"#444444","accent":"#b91c1c","sub_accent":"#15803d",'
        '"table_head_bg":"#ffffff","table_head_fg":"#000000","grid_color":"#222222","remark_color":"#1d4ed8",'
        '"band":false,"rule":true,"exam_underline":true,"font":"Helvetica","split_cols":true,"boxed_info":true,'
        '"bottom_split":true,"show_grade_col":false,"show_signatures":false}}'
    ) % fl
    j = call(prompt, images)
    keys = {k for k, _ in field_defs}
    comps, subs = [], []
    for c in j.get('components') or []:
        c = re.sub(r'[|\[\]<>"]', '', str(c)).strip()
        if c and c not in comps: comps.append(c)
    for s in j.get('subjects') or []:
        if not isinstance(s, dict): continue
        nm = re.sub(r'[|\[\]<>"]', '', str(s.get('name', ''))).strip()
        mx = {}
        for c, v in (s.get('max') or {}).items():
            try: v = float(v)
            except (TypeError, ValueError): continue
            if v > 0:
                c = str(c).strip()
                if c not in comps: comps.append(c)
                mx[c] = v
        if nm: subs.append({'name': nm, 'max': mx})

    header_box = _parse_box(j.get('header_box'), pad=0.0)
    logo_box = _parse_box(j.get('logo_box'), pad=6.0)
    logo2_box = _parse_box(j.get('logo2_box'), pad=6.0)
    notice_box = _parse_box(j.get('notice_box'), pad=2.0)
    footer_box = _parse_box(j.get('footer_box'), pad=2.0)

    if not logo_box and logo2_box:
        logo_box, logo2_box = logo2_box, None

    des = j.get('design') if isinstance(j.get('design'), dict) else {}
    accent = _hex(des.get('accent'), '#4f46e5')
    sub_accent = _hex(des.get('sub_accent'), accent)
    page_border = des.get('page_border') if des.get('page_border') in ('none', 'thin', 'thick', 'double') else (
        des.get('border') if des.get('border') in ('none', 'thin', 'thick', 'double') else 'thin'
    )
    page_border_color = _hex(des.get('page_border_color'), '#444444' if page_border == 'thin' else accent)
    table_head_bg = _hex(des.get('table_head_bg'), '#ffffff' if des.get('split_cols') else accent)
    table_head_fg = _hex(des.get('table_head_fg'), '#000000' if table_head_bg.lower() in ('#ffffff', '#f8fafc', '#f3f4f6', '#eeeeee', '#e8e8e8', '#f5f5f5') else '#ffffff')
    grid_color = _hex(des.get('grid_color'), '#222222')
    remark_color = _hex(des.get('remark_color'), '#111111')
    fnt = 'Times' if des.get('font') == 'Times' else 'Helvetica'
    subtitle = str(j.get('subtitle') or '').strip()

    design = {
        'label': 'Exact Clone (%s)' % ('Split Max/Obt' if des.get('split_cols') else page_border),
        'accent': accent,
        'sub_accent': sub_accent,
        'subtitle': subtitle,
        'border': page_border,
        'page_border': page_border,
        'page_border_color': page_border_color,
        'table_head_bg': table_head_bg,
        'table_head_fg': table_head_fg,
        'grid_color': grid_color,
        'remark_color': remark_color,
        'band': bool(des.get('band')),
        'rule': bool(des.get('rule')),
        'exam_underline': bool(des.get('exam_underline', True)),
        'font': fnt,
        'split_cols': bool(des.get('split_cols')),
        'boxed_info': bool(des.get('boxed_info')),
        'bottom_split': bool(des.get('bottom_split')),
        'show_grade_col': bool(des.get('show_grade_col', not des.get('split_cols'))),
        'show_signatures': bool(des.get('show_signatures', not bool(notice_box or footer_box))),
    }
    return {
        'school_name': str(j.get('school_name') or '').strip(),
        'subtitle': subtitle,
        'address': str(j.get('address') or '').strip(),
        'exam': str(j.get('exam') or '').strip(),
        'class': str(j.get('class') or '').strip(),
        'components': comps,
        'subjects': subs,
        'coareas': [str(x).strip() for x in (j.get('coareas') or []) if str(x).strip()],
        'fields': [k for k in (j.get('student_fields') or []) if k in keys],
        'show_rank': bool(j.get('show_rank')),
        'show_remarks': bool(j.get('show_remarks')),
        'header_box': header_box,
        'logo_box': logo_box,
        'logo2_box': logo2_box,
        'notice_box': notice_box,
        'footer_box': footer_box,
        'design': design,
    }

def read_card_layout(image_path, fields, marks_cols, co_cols):
    """Admin ke apne result card ki photo dekh kar batata hai ki har cheez card par KAHAN likhi jayegi (boxes, 0-1000 scale).
    fields / marks_cols / co_cols: [(key, label), ...]"""
    fl = '\n'.join('  "%s": %s' % (k, l) for k, l in fields)
    ml = '\n'.join('  "%s": %s' % (k, l) for k, l in marks_cols)
    cl = '\n'.join('  "%s": %s' % (k, l) for k, l in co_cols)
    prompt = (
        "Ye school ke apne Result Card ki photo hai. Is card ka design BILKUL waisa hi rahega; hum bas iske upar har student ka data likhenge. "
        "Tumhara kaam sirf ye batana hai ki har cheez card par KAHAN aayegi. Sab boxes 0 se 1000 scale par [ymin, xmin, ymax, xmax] "
        "(poori image ke hisab se, upar-left = 0,0).\n"
        "1. filled: agar card par kisi student ka data pehle se bhara hua hai (naam, marks, grade) to true. Bilkul khali card ho to false.\n"
        "2. fields: neeche di hui har cheez ke liye WO JAGAH ka box jahan uski VALUE likhi jayegi. Label ka box nahi, sirf value ki jagah.\n"
        "   - Card bhara hua ho to purani value ke text ka box. Khali ho to label ke saamne ki khali jagah / line ka box.\n"
        "   - Sirf wahi keys do jo card par sach me dikhti hain. Guess mat karo.\n"
        "   - school_name, school_address, logo, date: sirf tab do jab card par unke liye KHALI jagah ho. Agar school ka naam / logo pehle se chhapa hai to mat do.\n"
        "   Fields:\n%s\n"
        "3. marks_table: subjects wali marks table.\n"
        "   - first_row_center_y: PEHLI subject row ke beech ki y (0-1000).\n"
        "   - row_height: do subject rows ke beech ka gap (0-1000).\n"
        "   - filled_rows: kitni rows me abhi data bhara hai (khali card ho to 0).\n"
        "   - columns: har column ka box (poore column ka, data rows ke upar-neeche ke hisab se). Sirf wahi keys jo table me hain:\n%s\n"
        "   Table na ho to marks_table null.\n"
        "4. co_table: Co-scholastic (grade wali) table, usi tarah (first_row_center_y, row_height, filled_rows, columns). Na ho to null.\n%s\n"
        'Sirf JSON do: {"filled":false,"fields":{"name":[200,300,230,700]},'
        '"marks_table":{"first_row_center_y":400,"row_height":35,"filled_rows":0,"columns":{"subject":[380,60,420,300]}},'
        '"co_table":null}'
    ) % (fl, ml, ('   Columns:\n' + cl) if cl else '')
    j = call(prompt, [image_path])
    if not isinstance(j, dict):
        raise AIError('Card ka layout samajh nahi aaya. Poora card seedha aur saaf dikhe aisi photo / PDF do.')
    return j
