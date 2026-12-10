"""Gemini se handwritten sheet aur result card template ki photo padhna."""
import os, json, base64, re, time, urllib.request, urllib.error

BASE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MODEL = 'gemini-3.8-flash'
FALLBACKS = ['gemini-3.6-flash', 'gemini-3.5-flash', 'gemini-2.5-flash']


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
    req = urllib.request.Request(url, json.dumps(body).encode(), {'Content-Type': 'application/json', 'x-goog-api-key': key})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def call(prompt, image_paths):
    key = api_key()
    if not key:
        raise AIError('Gemini key set nahi hai. Project folder me .env file banao aur usme GEMINI_API_KEY=... likho.')
    parts = [{'text': prompt}]
    for p in image_paths:
        parts.append({'inline_data': {'mime_type': 'image/jpeg', 'data': base64.b64encode(open(p, 'rb').read()).decode()}})
    body = {'contents': [{'parts': parts}], 'generationConfig': {'temperature': 0, 'responseMimeType': 'application/json', 'maxOutputTokens': 32768}}
    models = [os.environ.get('GEMINI_MODEL', '').strip() or DEFAULT_MODEL] + FALLBACKS
    last, j, busy, limit = '', None, False, False
    for rnd in range(4):
        busy = False
        for m in models:
            try:
                j = _post(m, body, key)
                break
            except urllib.error.HTTPError as e:
                try: msg = json.load(e).get('error', {}).get('message', '')
                except Exception: msg = ''
                last = '%s (model %s, code %s)' % (msg or 'API error', m, e.code)
                if e.code in (400, 403) and 'API key' in msg:
                    raise AIError('Gemini key galat hai ya chalu nahi hai: ' + msg)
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
        time.sleep(4 * (rnd + 1))
    if j is None:
        if busy:
            raise AIError('Gemini abhi bahut busy hai (high demand). Kuch der baad dobara try karo. Last: ' + last)
        if limit:
            raise AIError('Gemini ki free limit poori ho gayi, thodi der baad try karo.')
        raise AIError('Koi Gemini model nahi mila. .env me GEMINI_MODEL sahi naam se likho. Last error: ' + last)
    text = ''.join(pt.get('text', '') for pt in (j.get('candidates') or [{}])[0].get('content', {}).get('parts', []))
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


def _parse_box(box):
    if not (isinstance(box, list) and len(box) == 4):
        return None
    try:
        y0, x0, y1, x1 = [float(x) for x in box]
        if y1 <= y0 or x1 <= x0:
            return None
        # Thoda sa margin jodo taaki gol logo / crest ke kinare na katein
        return [max(0.0, y0 - 8.0), max(0.0, x0 - 8.0), min(1000.0, y1 + 8.0), min(1000.0, x1 + 8.0)]
    except (TypeError, ValueError):
        return None


def crop_logo(image_path, box, out_path):
    """Photo se logo box kaat kar high-quality image save karta hai."""
    if not box or not os.path.exists(image_path):
        return False
    try:
        from PIL import Image
        im = Image.open(image_path).convert('RGB')
        w, h = im.size
        y0, x0, y1, x1 = box
        crop_area = (
            max(0, int(x0 * w / 1000)),
            max(0, int(y0 * h / 1000)),
            min(w, int(x1 * w / 1000)),
            min(h, int(y1 * h / 1000)),
        )
        if crop_area[2] - crop_area[0] > 16 and crop_area[3] - crop_area[1] > 16:
            im.crop(crop_area).save(out_path, quality=94)
            return True
    except Exception:
        pass
    return False


def read_format(images, field_defs):
    """Uploaded result card photo/PDF ko template ki tarah padhta hai:
    school name, logos, subjects, marks columns, layout structure aur exact visual design copy karta hai."""
    fl = '\n'.join('  "%s": %s' % (k, l) for k, l in field_defs)
    prompt = (
        "Ye ek school ke Result Card / Progress Report / Marksheet ki photo hai. Is photo ko ek TEMPLATE ki tarah analyze karo "
        "taaki naya result PDF bilkul isi photo ke design, header, logo, school name, colors aur table layout jaisa bane.\n"
        "Jo likha/chhapa hai wahi exact padho, apni taraf se kuch mat banao:\n"
        "1. school_name: Top header me likha school ka main naam exact copy karo (chahe outline, shadow ya stylish font me ho). "
        "Agar header me school ka naam dikh raha hai to kabhi khali mat chhodo.\n"
        "2. subtitle: School ke naam ke neeche chhoti tagline / board / medium line (jaise 'An English Medium School Based On CBSE...'), na ho to \"\".\n"
        "3. address: Header me school ka address, website ya phone line ho to (jaise 'VISIT: www...' ya city/pin), na ho to \"\".\n"
        "4. exam: Exam ka naam (jaise 'Half Yearly Examination 2020-2021'; na dikhe to \"\"). class: Class (jaise '5', '8', 'UKG'; na dikhe to \"\").\n"
        "5. logo_box: Top header ke LEFT side me jo school logo / emblem / round seal / badge hai uska exact bounding box "
        "[ymin, xmin, ymax, xmax] 0 se 1000 ke scale par do (poora logo cover ho). Logo na ho to null.\n"
        "6. logo2_box: Agar top header ke RIGHT side me bhi koi dusra logo / crest / shield hai to uska box [ymin, xmin, ymax, xmax] 0-1000 scale par do, warna null.\n"
        "7. components: Marks table ke main exam columns ke naam left se right (jaise ['UNIT TEST', 'HALF YEARLY'] ya ['Theory', 'Practical']). "
        "'Max Marks', 'Marks Obt.', 'Total', 'Grand Total', 'Grade', 'Percentage', 'Rank', 'Subject' ko components me mat daalo.\n"
        "8. subjects: Har subject ka exact naam (upar se neeche order me) aur har component ke max marks (number). "
        "Max marks alag column me ho ya '17/20' me ho wahan se nikalo.\n"
        "9. coareas: Co-scholastic / activity areas ke naam (jaise ['Discipline', 'Listening Skill', ...]). Na ho to [].\n"
        "10. student_fields: Student ki details me se kaun si card par hain — sirf in keys me se chuno:\n%s\n"
        "(Student Name aur Roll No ko is list me mat daalo.)\n"
        "11. show_rank: Card par Rank hai to true. show_remarks: Remarks box/line hai to true.\n"
        "12. design: Photo ke visual template ko clone karne ke liye exact style nikalo:\n"
        "   - template: in 5 me se sabse milta-julta base style chuno: 'modern' (colored header band), 'classic' (colored border frame), "
        "'minimal' (clean white header with line), 'formal' (double border), 'coaching' (bold orange/accent frame).\n"
        "   - accent: Card ka primary main rang hex code me (jaise '#dc2626' red, '#1a3c78' blue, '#15803d' green, '#4f46e5' indigo, '#e65100' orange).\n"
        "   - sub_accent: Subtitle/tagline ka rang hex code me (jaise '#15803d' green), agar alag nahi hai to accent wala hi hex code.\n"
        "   - band: true agar school name ke peeche dark/coloured solid background box ya patti hai, false agar safed/light background par coloured text hai.\n"
        "   - border: 'double' agar page ke charo taraf double border line hai, 'thick' agar single border frame hai, 'none' agar page border nahi hai.\n"
        "   - rule: true agar header ke neeche colored horizontal line hai, warna false.\n"
        "   - font: 'Times' agar serif/formal font hai, 'Helvetica' agar clean sans-serif font hai.\n"
        "   - split_cols: true agar har exam component ke neeche 2 alag sub-columns ('Max Marks' aur 'Marks Obt.') bane hain, false agar ek hi column me marks hain.\n"
        "   - boxed_info: true agar Student Name / Father's Name / Student ID ek bordered table bar ke andar hain, false agar bina border ke.\n"
        "   - bottom_split: true agar Co-Scholastic table LEFT side me aur Result/Percentage/Rank table RIGHT side me aamne-saamne hain, false agar upar-neeche hain.\n"
        'Sirf JSON do: {"school_name":"","subtitle":"","address":"","exam":"","class":"","logo_box":null,"logo2_box":null,'
        '"components":["UNIT TEST","HALF YEARLY"],"subjects":[{"name":"ENGLISH","max":{"UNIT TEST":20,"HALF YEARLY":25}}],'
        '"coareas":[],"student_fields":["father","sid"],"show_rank":true,"show_remarks":true,'
        '"design":{"template":"classic","accent":"#dc2626","sub_accent":"#15803d","band":false,"border":"thick","rule":true,"font":"Helvetica","split_cols":true,"boxed_info":true,"bottom_split":true}}'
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

    logo_box = _parse_box(j.get('logo_box'))
    logo2_box = _parse_box(j.get('logo2_box'))
    # Agar sirf right side me logo mila aur left me nahi, to use primary logo bana do
    if not logo_box and logo2_box:
        logo_box, logo2_box = logo2_box, None

    des = j.get('design') if isinstance(j.get('design'), dict) else {}
    accent = str(des.get('accent') or '#4f46e5').strip()
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', accent):
        accent = '#4f46e5'
    sub_accent = str(des.get('sub_accent') or accent).strip()
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', sub_accent):
        sub_accent = accent
    bdr = des.get('border') if des.get('border') in ('none', 'thick', 'double') else 'none'
    fnt = 'Times' if des.get('font') == 'Times' else 'Helvetica'
    tpl = des.get('template') if des.get('template') in ('modern', 'classic', 'minimal', 'formal', 'coaching') else 'modern'
    subtitle = str(j.get('subtitle') or '').strip()

    design = {
        'label': 'Auto-matched (%s, %s)' % (accent, 'Split Max/Obt' if des.get('split_cols') else bdr),
        'template': tpl,
        'accent': accent,
        'sub_accent': sub_accent,
        'subtitle': subtitle,
        'band': bool(des.get('band')),
        'border': bdr,
        'rule': bool(des.get('rule')),
        'font': fnt,
        'split_cols': bool(des.get('split_cols')),
        'boxed_info': bool(des.get('boxed_info')),
        'bottom_split': bool(des.get('bottom_split')),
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
        'logo_box': logo_box,
        'logo2_box': logo2_box,
        'template': tpl,
        'design': design,
    }