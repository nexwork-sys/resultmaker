"""PDF result card generator (reportlab)."""
import io, os
from xml.sax.saxutils import escape
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, PageBreak
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_CENTER

THEMES = {
    'modern':   dict(label='Modern (colour header)', accent='#4f46e5', font='Helvetica', border='none', band=True),
    'classic':  dict(label='Classic (blue border)', accent='#1a3c78', font='Times', border='thick'),
    'minimal':  dict(label='Minimal (clean)', accent='#111111', font='Helvetica', border='none', rule=True),
    'formal':   dict(label='Formal (double border)', accent='#333333', font='Times', border='double', upper=True),
    'coaching': dict(label='Coaching (orange)', accent='#e65100', font='Helvetica', border='thick'),
}

def n(x):
    s = ('%.2f' % float(x)).rstrip('0').rstrip('.')
    return s or '0'

def _fonts(t):
    return ('Times-Roman', 'Times-Bold') if t['font'] == 'Times' else ('Helvetica', 'Helvetica-Bold')

def _logo(path, box=20 * mm):
    if not path or not os.path.exists(path):
        return None
    try:
        from PIL import Image as PI
        w, h = PI.open(path).size
        r = min(box / w, box / h)
        return Image(path, width=w * r, height=h * r)
    except Exception:
        return None

def build_pdf(school, results, exam, tpl='modern', fields=None, opts=None):
    """school: dict(name,address,logo). results: list of result dicts. Returns PDF bytes."""
    t = THEMES.get(tpl, THEMES['modern'])
    acc = colors.HexColor(t['accent'])
    reg, bold = _fonts(t)
    buf = io.BytesIO()
    fields = fields or [('roll', 'Roll No'), ('name', 'Student Name'), ('father', "Father's Name"), ('mother', "Mother's Name"), ('sid', 'Student ID / SR No'), ('dob', 'Date of Birth')]
    opts = opts or {'rank': True, 'remarks': True}

    def border(c, d):
        c.saveState()
        c.setStrokeColor(acc)
        if t['border'] == 'thick':
            c.setLineWidth(3); c.rect(8 * mm, 8 * mm, A4[0] - 16 * mm, A4[1] - 16 * mm)
        elif t['border'] == 'double':
            c.setLineWidth(2.5); c.rect(8 * mm, 8 * mm, A4[0] - 16 * mm, A4[1] - 16 * mm)
            c.setLineWidth(0.8); c.rect(10 * mm, 10 * mm, A4[0] - 20 * mm, A4[1] - 20 * mm)
        c.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title='Result', author=school['name'])
    W = A4[0] - 30 * mm
    S = lambda **k: ParagraphStyle('x', fontName=k.pop('fontName', reg), **k)
    white = t.get('band', False)
    tc = colors.white if white else acc
    name_txt = school['name'].upper() if t.get('upper') or True else school['name']
    story = []
    for idx, d in enumerate(results):
        if idx:
            story.append(PageBreak())
        st = d['student']
        # ---- header ----
        text = [Paragraph(escape(name_txt), S(fontName=bold, fontSize=19, leading=22, alignment=TA_CENTER, textColor=tc))]
        if school.get('address'):
            text.append(Paragraph(escape(school['address']), S(fontSize=9.5, leading=12, alignment=TA_CENTER, textColor=colors.white if white else colors.HexColor('#444444'))))
        lg = _logo(school.get('logo'))
        if lg:
            ht = Table([[lg, text, '']], colWidths=[24 * mm, W - 48 * mm, 24 * mm])
        else:
            ht = Table([[text]], colWidths=[W])
        ht.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('ALIGN', (0, 0), (0, 0), 'LEFT')]))
        if white:
            box = Table([[ht]], colWidths=[W])
            box.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), acc), ('TOPPADDING', (0, 0), (-1, -1), 8), ('BOTTOMPADDING', (0, 0), (-1, -1), 8)]))
            story.append(box)
        else:
            story.append(ht)
            if t.get('rule'):
                story.append(Spacer(1, 4))
                r = Table([['']], colWidths=[W], rowHeights=[1]); r.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 1.5, acc)])); story.append(r)
        story.append(Spacer(1, 8))
        story.append(Paragraph(escape('%s — PROGRESS REPORT' % exam.upper()), S(fontName=bold, fontSize=12, alignment=TA_CENTER, textColor=colors.black)))
        story.append(Spacer(1, 10))
        # ---- student info ----
        def cell(k, v):
            if not k: return ''
            return Paragraph('<font color="#666666">%s</font><br/><b>%s</b>' % (escape(k), escape(v or '-')), S(fontSize=10, leading=13))
        # result format ke hisab se: Name, Roll, Class, (chuni hui details...), Exam
        labels = {f[0]: f[1] for f in fields}
        order = ['name', 'roll'] + [f[0] for f in fields if f[0] not in ('name', 'roll')]
        cells = [cell(labels.get(k, k), st.get(k, '')) for k in order[:2]] + [cell('Class', st['class_name'])]
        cells += [cell(labels[k], st.get(k, '')) for k in order[2:]] + [cell('Exam', exam)]
        while len(cells) % 3: cells.append('')
        info = [cells[i:i + 3] for i in range(0, len(cells), 3)]
        it = Table(info, colWidths=[W * .4, W * .33, W * .27])
        it.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BOTTOMPADDING', (0, 0), (-1, -1), 5), ('LEFTPADDING', (0, 0), (-1, -1), 2)]))
        story.append(it)
        story.append(Spacer(1, 6))
        # ---- marks table ----
        cols = d['cols']
        head = ['Subject'] + cols + ['Total', 'Grade']
        rows = [head]
        for s in d['subjects']:
            r = [s['name']]
            for c in s['cells']:
                r.append('-' if c['na'] else ('AB' if c['absent'] else ('-' if c['marks'] is None else '%s/%s' % (n(c['marks']), n(c['max'])))))
            r += ['%s/%s' % (n(s['total']), n(s['max'])), s['grade']]
            rows.append(r)
        rows.append(['Grand Total'] + [''] * len(cols) + ['%s/%s' % (n(d['total']), n(d['max'])), d['grade']])
        sw, tw, gw = 42 * mm, 26 * mm, 17 * mm
        cw = [sw] + [(W - sw - tw - gw) / max(len(cols), 1)] * len(cols) + [tw, gw]
        mt = Table(rows, colWidths=cw, repeatRows=1)
        n_rows = len(rows)
        style = [('FONTNAME', (0, 0), (-1, -1), reg), ('FONTSIZE', (0, 0), (-1, -1), 10), ('GRID', (0, 0), (-1, -1), 0.6, colors.HexColor('#555555')),
                 ('ALIGN', (1, 0), (-1, -1), 'CENTER'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                 ('FONTNAME', (0, 0), (-1, 0), bold), ('FONTNAME', (0, -1), (-1, -1), bold), ('SPAN', (0, -1), (len(cols), -1)),
                 ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#f1f1f1'))]
        if t.get('rule'):
            style += [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#eeeeee'))]
        elif t['border'] == 'double':
            style += [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e8e8e8'))]
        else:
            style += [('BACKGROUND', (0, 0), (-1, 0), acc), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white)]
        mt.setStyle(TableStyle(style))
        story.append(mt)
        story.append(Spacer(1, 10))
        # ---- summary ----
        res_col = {'PASS': '#15803d', 'FAIL': '#b91c1c'}.get(d['result'], '#b45309')
        def box(k, v, c='#111111'):
            return Paragraph('<font color="#666666" size="9">%s</font><br/><font color="%s" size="14"><b>%s</b></font>' % (k, c, escape(str(v))), S(alignment=TA_CENTER, leading=18))
        boxes = [box('Percentage', '%s%%' % n(d['percent'])), box('Grade', d['grade'])] + ([box('Rank', d['rank'] or '-')] if opts.get('rank', True) else []) + [box('Result', d['result'], res_col)]
        sm = Table([boxes], colWidths=[W / len(boxes)] * len(boxes))
        sm.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.8, acc), ('INNERGRID', (0, 0), (-1, -1), 0.8, acc), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
        story.append(sm)
        # ---- co-scholastic ----
        if d['co']:
            story.append(Spacer(1, 10))
            co = Table([['Co-Scholastic Areas', 'Grade']] + [[a, g] for a, g in d['co']], colWidths=[W * .35, W * .15], hAlign='LEFT')
            co.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.6, colors.HexColor('#555555')), ('FONTNAME', (0, 0), (-1, -1), reg), ('FONTNAME', (0, 0), (-1, 0), bold),
                                    ('FONTSIZE', (0, 0), (-1, -1), 9.5), ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#eeeeee')), ('ALIGN', (1, 0), (1, -1), 'CENTER'),
                                    ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]))
            story.append(co)
        if d['remark'] and opts.get('remarks', True):
            story.append(Spacer(1, 10))
            rm = Table([[Paragraph('<b>Remarks:</b> ' + escape(d['remark']), S(fontSize=10, leading=14))]], colWidths=[W])
            rm.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#888888')), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
            story.append(rm)
        story.append(Spacer(1, 55))
        sg = Table([['Class Teacher', 'Parent', 'Principal']], colWidths=[W / 3] * 3)
        sg.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 0.7, colors.black), ('FONTNAME', (0, 0), (-1, -1), reg), ('ALIGN', (0, 0), (-1, -1), 'CENTER'), ('FONTSIZE', (0, 0), (-1, -1), 10)]))
        # keep gaps between signature boxes
        sg = Table([['Class Teacher', '', 'Parent', '', 'Principal']], colWidths=[W * .26, W * .11, W * .26, W * .11, W * .26])
        sg.setStyle(TableStyle([('LINEABOVE', (0, 0), (0, 0), 0.7, colors.black), ('LINEABOVE', (2, 0), (2, 0), 0.7, colors.black), ('LINEABOVE', (4, 0), (4, 0), 0.7, colors.black),
                                ('FONTNAME', (0, 0), (-1, -1), reg), ('ALIGN', (0, 0), (-1, -1), 'CENTER'), ('FONTSIZE', (0, 0), (-1, -1), 10)]))
        story.append(sg)
    doc.build(story, onFirstPage=border, onLaterPages=border)
    return buf.getvalue()


# ====================================================================== printable blank sheets
from reportlab.lib.pagesizes import landscape

def _page_border(t, ps):
    acc = colors.HexColor(t['accent'])
    def border(c, d):
        c.saveState(); c.setStrokeColor(acc)
        if t['border'] == 'thick':
            c.setLineWidth(3); c.rect(5 * mm, 5 * mm, ps[0] - 10 * mm, ps[1] - 10 * mm)
        elif t['border'] == 'double':
            c.setLineWidth(2.5); c.rect(5 * mm, 5 * mm, ps[0] - 10 * mm, ps[1] - 10 * mm)
            c.setLineWidth(0.8); c.rect(7 * mm, 7 * mm, ps[0] - 14 * mm, ps[1] - 14 * mm)
        c.restoreState()
    return border

def _sheet_header(school, W, title, sub, reg, bold, accent='#4f46e5'):
    S = lambda **k: ParagraphStyle('s', fontName=k.pop('fontName', reg), **k)
    text = [Paragraph(escape(school['name'].upper()), S(fontName=bold, fontSize=15, leading=18, alignment=TA_CENTER)),
            Paragraph(escape(title), S(fontName=bold, fontSize=11, leading=14, alignment=TA_CENTER, textColor=colors.HexColor(accent)))]
    if sub:
        text.append(Paragraph(escape(sub), S(fontSize=9, leading=11, alignment=TA_CENTER, textColor=colors.HexColor('#555555'))))
    lg = _logo(school.get('logo'), 16 * mm)
    t = Table([[lg or '', text, '']], colWidths=[22 * mm, W - 44 * mm, 22 * mm])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    return t

def build_students_sheet(school, cls, n_rows=40, fields=None, tpl='modern'):
    """Blank student-details form - columns school ke result format (setup me chuni fields) ke hisab se. Print, haath se bharo, photo kheencho."""
    t = THEMES.get(tpl, THEMES['modern']); reg, bold = _fonts(t)
    fields = fields or [('roll', 'Roll No', '', 1.0), ('name', 'Student Name', '', 4.0)]
    # app.py se (key,label,ai_label,weight) aata hai
    heads = {'roll': 'Roll\nNo', 'name': 'Student Name', 'sid': 'Student ID /\nSR No', 'dob': 'Date of Birth\n(DD-MM-YYYY)', 'gender': 'Gender\n(M / F)'}
    cols = [(f[0], heads.get(f[0], f[1]), f[3] if len(f) > 3 else 2.0) for f in fields]
    land = len(cols) > 6
    PS = landscape(A4) if land else A4
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=PS, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm, title='Student Details Form')
    W = PS[0] - 20 * mm
    per = 12 if land else 20
    rh = 11.3 * mm
    pages = max(1, -(-n_rows // per))
    S = lambda **k: ParagraphStyle('s', fontName=k.pop('fontName', reg), **k)
    tw = sum(c[2] for c in cols)
    cw = [W * c[2] / tw for c in cols]
    story = []
    for p in range(pages):
        if p: story.append(PageBreak())
        story.append(_sheet_header(school, W, 'STUDENT DETAILS FORM — Class %s' % cls, 'Teacher: ______________________     Page %d of %d' % (p + 1, pages), reg, bold, t['accent']))
        story.append(Spacer(1, 4))
        story.append(Paragraph('Saaf aur bade akshar (CAPITAL) me likhein. Ek row me ek student. Bharne ke baad poori sheet ki seedhi, roshni wali photo kheench kar upload karein.',
                               S(fontSize=8.5, leading=11, textColor=colors.HexColor('#555555'))))
        story.append(Spacer(1, 4))
        rows = [[Paragraph('<b>%s</b>' % escape(c[1]).replace('\n', '<br/>'), S(fontName=bold, fontSize=8.5, leading=10, alignment=TA_CENTER, textColor=colors.white if t.get('band') else colors.black)) for c in cols]]
        rows += [[''] * len(cols) for _ in range(per)]
        tb = Table(rows, colWidths=cw, rowHeights=[11 * mm] + [rh] * per)
        head_bg = colors.HexColor(t['accent']) if t.get('band') else colors.HexColor('#e5e7eb')
        tb.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.8, colors.black), ('BACKGROUND', (0, 0), (-1, 0), head_bg), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
        story.append(tb)
    bd = _page_border(t, PS)
    doc.build(story, onFirstPage=bd, onLaterPages=bd)
    return buf.getvalue()

def build_marks_sheet(school, cls, exam, students, groups, teacher='', tpl='modern'):
    """Blank marks sheet (landscape A4). groups = [(group_name, [ {label, max, w?} ... ]), ...].
    Bahut saare columns ho to alag-alag 'Part' me baant deta hai (har part me roll + naam repeat)."""
    th = THEMES.get(tpl, THEMES['modern']); reg, bold = _fonts(th)
    PS = landscape(A4)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=PS, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=9 * mm, bottomMargin=9 * mm, title='Marks Sheet')
    W = PS[0] - 20 * mm
    S = lambda **k: ParagraphStyle('s', fontName=k.pop('fontName', reg), **k)
    LIMIT = 13
    wt = lambda g: sum(c.get('w', 1) for c in g[1])
    chunks, cur, curw = [], [], 0
    for g in groups:
        if cur and curw + wt(g) > LIMIT:
            chunks.append(cur); cur, curw = [], 0
        cur.append(g); curw += wt(g)
    if cur: chunks.append(cur)
    story = []
    for pi, ch in enumerate(chunks):
        if pi: story.append(PageBreak())
        story.append(_sheet_header(school, W, 'MARKS SHEET — Class %s — %s' % (cls, exam),
                                   'Teacher: %s        Part %d of %d' % (teacher or '______________________', pi + 1, len(chunks)), reg, bold, th['accent']))
        story.append(Spacer(1, 3))
        story.append(Paragraph('Marks saaf akshar me, box ke andar likhein. Absent ho to <b>AB</b> likhein. Co-scholastic me sirf grade (A+, A, B, C, D). Poori sheet ki seedhi photo lein.',
                               S(fontSize=8.5, leading=10, textColor=colors.HexColor('#555555'))))
        story.append(Spacer(1, 3))
        cols = [c for g in ch for c in g[1]]
        tw = sum(c.get('w', 1) for c in cols)
        unit = min(24 * mm, (W - 54 * mm) / tw)
        cw = [11 * mm, 43 * mm] + [unit * c.get('w', 1) for c in cols]
        h0, h1, spans, ci = ['Roll', 'Student Name'], ['', ''], [('SPAN', (0, 0), (0, 1)), ('SPAN', (1, 0), (1, 1))], 2
        for name, cs in ch:
            h0 += [Paragraph('<b>%s</b>' % escape(name), S(fontSize=8.5, leading=10, alignment=TA_CENTER))] + [''] * (len(cs) - 1)
            if len(cs) > 1: spans.append(('SPAN', (ci, 0), (ci + len(cs) - 1, 0)))
            for c in cs:
                lab = escape(c['label']) + ('<br/><font size="7">(%s)</font>' % escape(str(c['max'])) if c.get('max') else '')
                h1.append(Paragraph(lab, S(fontSize=7, leading=8.5, alignment=TA_CENTER)))
            ci += len(cs)
        rows = [h0, h1]
        for st in students:
            rows.append([Paragraph('<b>%s</b>' % escape(str(st['roll'])), S(fontSize=9, alignment=TA_CENTER)), Paragraph(escape(st['name']), S(fontSize=8.5, leading=10))] + [''] * len(cols))
        t = Table(rows, colWidths=cw, rowHeights=[6.5 * mm, 9.5 * mm] + [8.6 * mm] * len(students), repeatRows=2)
        t.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.8, colors.black), ('BACKGROUND', (0, 0), (-1, 1), colors.HexColor('#e5e7eb')),
                               ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('ALIGN', (0, 0), (-1, 1), 'CENTER'), ('FONTNAME', (0, 0), (-1, 1), bold), ('FONTSIZE', (0, 0), (-1, 1), 8.5)] + spans))
        story.append(t)
    bd = _page_border(th, PS)
    doc.build(story, onFirstPage=bd, onLaterPages=bd)
    return buf.getvalue()
