"""Gemini se handwritten sheet ki photo padhna. Koi extra library nahi chahiye (sirf standard urllib)."""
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
    for rnd in range(4):                     # server busy ho to thodi der ruk ke dobara try (max 4 round)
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
                if e.code == 404:            # model naam nahi mila -> agla try karo
                    continue
                if e.code == 429:            # is model ki limit poori -> agla model
                    limit = True; continue
                if e.code in (500, 502, 503, 504):   # busy / temporary -> agla model, phir dobara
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


def read_format(images, field_defs):
    """School ke result card / report card (photo ya PDF) se poora format aur visual design padhta hai."""
    fl = '\n'.join('  "%s": %s' % (k, l) for k, l in field_defs)
    prompt = (
        "Ye ek school ke Result Card / Progress Report / Marksheet ki photo hai (khali format ho sakta hai ya bhara hua). "
        "Isse school ka poora result format AUR visual design nikalo. Jo likha/chhapa hai wahi padho, apni taraf se kuch mat banao.\n"
        "1. school_name, address (school ke header se), exam (jaise 'Half Yearly Exam 2026-27'; na dikhe to \"\"), class (jaise '5' ya 'UKG'; na dikhe to \"\").\n"
        "2. Marks table: components = marks ke columns ke naam left se right (jaise Unit Test, Half Yearly, Notebook, Theory, Practical). "
        "Agar sirf ek hi marks column ho to ek hi naam do (jaise 'Marks'). 'Total', 'Grade', 'Percentage', 'Rank', 'Subject' columns components nahi hain, unhe mat do.\n"
        "3. subjects: har subject ka naam aur har component ke max marks (number). Max marks seedha na dikhe to 'obtained/max' jaise 17/20 se nikalo; "
        "jis subject me wo column na ho (ya '-' ho) us component ko chhod do. Max marks bilkul pata na ho to 100 mat likho, 0 do.\n"
        "4. coareas: co-scholastic / activity ke areas jinka grade milta hai (Discipline, Drawing, Reading...). Na ho to [].\n"
        "5. student_fields: student ki details me se kaun si card par hain — sirf in keys me se chuno:\n%s\n"
        "(Student Name aur Roll No ko is list me mat daalo.)\n"
        "6. show_rank: card par Rank hai to true. show_remarks: Remarks/Teacher's remark hai to true.\n"
        "7. logo_box: school ke logo ka box [ymin, xmin, ymax, xmax] 0 se 1000 ke scale par (pehli photo me). Logo na ho to null.\n"
        "8. design: card ka visual look nikalo:\n"
        "   - accent: card ka main rang hex code me (jaise '#4f46e5', '#1a3c78', '#b91c1c', '#15803d', '#111111').\n"
        "   - band: true agar school name ke peeche dark/coloured header box ya patti hai, false agar safed background par text hai.\n"
        "   - border: 'double' agar page ke charo taraf double border line hai, 'thick' agar moti single border line hai, 'none' agar page border nahi hai.\n"
        "   - rule: true agar header ke neeche ek horizontal line hai aur border 'none' hai, warna false.\n"
        "   - font: 'Times' agar serif/formal font hai, 'Helvetica' agar clean sans-serif font hai.\n"
        'Sirf JSON do: {"school_name":"","address":"","exam":"","class":"","components":["Unit Test"],'
        '"subjects":[{"name":"Hindi","max":{"Unit Test":20}}],"coareas":[],"student_fields":["father"],"show_rank":true,"show_remarks":true,"logo_box":null,'
        '"design":{"accent":"#4f46e5","band":true,"border":"none","rule":false,"font":"Helvetica"}}'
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
    box = j.get('logo_box')
    if not (isinstance(box, list) and len(box) == 4):
        box = None
    else:
        try: box = [float(x) for x in box]
        except (TypeError, ValueError): box = None
    des = j.get('design') if isinstance(j.get('design'), dict) else {}
    accent = str(des.get('accent') or '#4f46e5').strip()
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', accent):
        accent = '#4f46e5'
    bdr = des.get('border') if des.get('border') in ('none', 'thick', 'double') else 'none'
    fnt = 'Times' if des.get('font') == 'Times' else 'Helvetica'
    design = {
        'label': 'Auto-matched (%s, %s border)' % (accent, bdr),
        'accent': accent,
        'band': bool(des.get('band')),
        'border': bdr,
        'rule': bool(des.get('rule')),
        'font': fnt,
    }
    return {
        'school_name': str(j.get('school_name') or '').strip(), 'address': str(j.get('address') or '').strip(),
        'exam': str(j.get('exam') or '').strip(), 'class': str(j.get('class') or '').strip(),
        'components': comps, 'subjects': subs,
        'coareas': [str(x).strip() for x in (j.get('coareas') or []) if str(x).strip()],
        'fields': [k for k in (j.get('student_fields') or []) if k in keys],
        'show_rank': bool(j.get('show_rank')), 'show_remarks': bool(j.get('show_remarks')), 'logo_box': box,
        'design': design,
    }
