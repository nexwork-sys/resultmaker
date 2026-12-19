"""PDF result card generator (reportlab)."""
import io, os
from xml.sax.saxutils import escape
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, PageBreak
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT

THEMES = {
    'modern':   dict(label='Modern (colour header)', accent='#4f46e5', font='Helvetica', border='none', band=True),
    'classic':  dict(label='Classic (blue border)', accent='#1a3c78', font='Times', border='thick'),
    'minimal':  dict(label='Minimal (clean)', accent='#111111', font='Helvetica', border='none', rule=True),
    'formal':   dict(label='Formal (double border)', accent='#333333', font='Times', border='double', upper=True),
    'coaching': dict(label='Coaching (orange)', accent='#e65100', font='Helvetica', border='thick'),
}

def _get_theme(tpl):
    return tpl if isinstance(tpl, dict) else THEMES.get(tpl, THEMES['modern'])

def n(x):
    s = ('%.2f' % float(x)).rstrip('0').rstrip('.')
    return s or '0'

def _fonts(t):
    return ('Times-Roman', 'Times-Bold') if t.get('font') == 'Times' else ('Helvetica', 'Helvetica-Bold')

def _logo(path, box=22 * mm):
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
    """school: dict(name,address,logo,logo2). results: list of result dicts. Returns PDF bytes."""
    t = _get_theme(tpl)
    acc = colors.HexColor(t.get('accent', '#4f46e5'))
    sub_acc = colors.HexColor(t.get('sub_accent', t.get('accent', '#4f46e5')))
    reg, bold = _fonts(t)
    buf = io.BytesIO()
    fields = fields or [('roll', 'Roll No'), ('name', 'Student Name'), ('father', "Father's Name"), ('mother', "Mother's Name"), ('sid', 'Student ID / SR No'), ('dob', 'Date of Birth')]
    opts = opts or {'rank': True, 'remarks': True}

    split_cols = bool(t.get('split_cols'))
    boxed_info = bool(t.get('boxed_info'))
    bottom_split = bool(t.get('bottom_split'))
    subtitle = t.get('subtitle', '')

    def border(c, d):
        c.saveState()
        c.setStrokeColor(acc)
        if t.get('border') == 'thick':
            c.setLineWidth(2.2); c.rect(7 * mm, 7 * mm, A4[0] - 14 * mm, A4[1] - 14 * mm)
        elif t.get('border') == 'double':
            c.setLineWidth(2.2); c.rect(7 * mm, 7 * mm, A4[0] - 14 * mm, A4[1] - 14 * mm)
            c.setLineWidth(0.8); c.rect(9 * mm, 9 * mm, A4[0] - 18 * mm, A4[1] - 18 * mm)
        c.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=11 * mm, bottomMargin=11 * mm,
                            title='Result', author=school['name'])
    W = A4[0] - 24 * mm
    S = lambda **k: ParagraphStyle('x', fontName=k.pop('fontName', reg), **k)
    white = t.get('band', False)
    tc = colors.white if white else acc
    name_txt = school['name'].upper()
    story = []

    for idx, d in enumerate(results):
        if idx:
            story.append(PageBreak())
        st = d['student']

        # ---- 1. HEADER (Left Logo + Title/Subtitle/Website + Optional Right Logo) ----
        text_blocks = [Paragraph(escape(name_txt), S(fontName=bold, fontSize=20, leading=23, alignment=TA_CENTER, textColor=tc))]
        if subtitle:
            text_blocks.append(Paragraph(escape(subtitle), S(fontName=bold, fontSize=10.5, leading=13, alignment=TA_CENTER,
                                                            textColor=colors.white if white else sub_acc)))
        if school.get('address'):
            addr_col = colors.white if white else (acc if school['address'].upper().startswith('VISIT') else colors.HexColor('#222222'))
            text_blocks.append(Paragraph(escape(school['address']), S(fontName=bold if school['address'].upper().startswith('VISIT') else reg,
                                                                     fontSize=10.5, leading=13, alignment=TA_CENTER, textColor=addr_col)))

        lg1 = _logo(school.get('logo'), 23 * mm)
        lg2 = _logo(school.get('logo2'), 23 * mm)
        if lg1 or lg2:
            ht = Table([[lg1 or '', text_blocks, lg2 or '']], colWidths=[25 * mm, W - 50 * mm, 25 * mm])
        else:
            ht = Table([[text_blocks]], colWidths=[W])
        ht.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (0, 0), (0, 0), 'LEFT'),
            ('ALIGN', (2, 0), (2, 0), 'RIGHT') if (lg1 or lg2) else ('ALIGN', (0, 0), (0, 0), 'CENTER'),
            ('LEFTPADDING', (0, 0), (-1, -1), 2),
            ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ]))

        if white:
            box = Table([[ht]], colWidths=[W])
            box.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), acc), ('TOPPADDING', (0, 0), (-1, -1), 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 7)]))
            story.append(box)
        else:
            story.append(ht)
            if t.get('rule'):
                story.append(Spacer(1, 3))
                r = Table([['']], colWidths=[W], rowHeights=[1])
                r.setStyle(TableStyle([('LINEABOVE', (0, 0), (-1, 0), 1.8, acc)]))
                story.append(r)

        story.append(Spacer(1, 5))
        story.append(Paragraph(escape(exam), S(fontName=bold, fontSize=12.5, leading=15, alignment=TA_CENTER, textColor=acc if not white else colors.black)))
        story.append(Paragraph('<u>%s</u>' % escape('PROGRESS REPORT - CLASS %s' % st['class_name'].upper()),
                               S(fontName=bold, fontSize=11.5, leading=15, alignment=TA_CENTER, textColor=acc if not white else colors.black)))
        story.append(Spacer(1, 7))

        # ---- 2. STUDENT INFO (Boxed CBSE-style bar OR clean grid) ----
        labels = {f[0]: f[1] for f in fields}
        order = ['name', 'roll'] + [f[0] for f in fields if f[0] not in ('name', 'roll')]
        pairs = [(labels.get(k, k), st.get(k, '') or '-') for k in order]
        if boxed_info:
            info_cells = [Paragraph('%s : <b>%s</b>' % (escape(k), escape(v)), S(fontSize=9.5, leading=12)) for k, v in pairs]
            while len(info_cells) % 3:
                info_cells.append('')
            info_rows = [info_cells[i:i + 3] for i in range(0, len(info_cells), 3)]
            it = Table(info_rows, colWidths=[W * 0.36, W * 0.36, W * 0.28])
            it.setStyle(TableStyle([
                ('BOX', (0, 0), (-1, -1), 0.9, colors.black),
                ('INNERGRID', (0, 0), (-1, -1), 0.9, colors.black),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ]))
            story.append(it)
            story.append(Spacer(1, 7))
        else:
            def cell(k, v):
                if not k: return ''
                return Paragraph('<font color="#666666">%s</font><br/><b>%s</b>' % (escape(k), escape(v or '-')), S(fontSize=10, leading=13))
            cells = [cell(labels.get(k, k), st.get(k, '')) for k in order[:2]] + [cell('Class', st['class_name'])]
            cells += [cell(labels[k], st.get(k, '')) for k in order[2:]] + [cell('Exam', exam)]
            while len(cells) % 3: cells.append('')
            info = [cells[i:i + 3] for i in range(0, len(cells), 3)]
            it = Table(info, colWidths=[W * .4, W * .33, W * .27])
            it.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BOTTOMPADDING', (0, 0), (-1, -1), 5), ('LEFTPADDING', (0, 0), (-1, -1), 2)]))
            story.append(it)
            story.append(Spacer(1, 6))

        # ---- 3. MARKS TABLE (Split Max Marks / Marks Obt. OR Single-column) ----
        cols = d['cols']
        if split_cols:
            h0 = [Paragraph('<b>SUBJECTS</b>', S(fontName=bold, fontSize=10.5, alignment=TA_CENTER))]
            h1 = ['']
            spans = [('SPAN', (0, 0), (0, 1))]
            ci = 1
            for c in cols:
                h0 += [Paragraph('<b>%s</b>' % escape(c.upper()), S(fontName=bold, fontSize=9.5, alignment=TA_CENTER)), '']
                h1 += [Paragraph('<b>Max Marks</b>', S(fontName=bold, fontSize=8.5, alignment=TA_CENTER)),
                       Paragraph('<b>Marks Obt.</b>', S(fontName=bold, fontSize=8.5, alignment=TA_CENTER))]
                spans.append(('SPAN', (ci, 0), (ci + 1, 0)))
                ci += 2
            h0.append(Paragraph('<b>Grand Total</b>', S(fontName=bold, fontSize=10, alignment=TA_CENTER)))
            h1.append('')
            spans.append(('SPAN', (ci, 0), (ci, 1)))

            rows = [h0, h1]
            col_max_totals = [0.0] * len(cols)
            col_obt_totals = [0.0] * len(cols)

            for s in d['subjects']:
                r = [Paragraph(escape(s['name']), S(fontSize=9.5, leading=11))]
                for idx_c, c in enumerate(s['cells']):
                    if c['na']:
                        r += ['-', '-']
                    else:
                        col_max_totals[idx_c] += float(c['max'] or 0)
                        if not c['absent'] and c['marks'] is not None:
                            col_obt_totals[idx_c] += float(c['marks'])
                        r.append(n(c['max']))
                        r.append('AB' if c['absent'] else ('-' if c['marks'] is None else n(c['marks'])))
                r.append('%s / %s' % (n(s['total']), n(s['max'])))
                rows.append(r)

            tot_row = [Paragraph('<b>TOTAL</b>', S(fontName=bold, fontSize=9.5))]
            for idx_c in range(len(cols)):
                tot_row.append(Paragraph('<b>%s</b>' % n(col_max_totals[idx_c]), S(fontName=bold, fontSize=9.5, alignment=TA_CENTER)))
                tot_row.append(Paragraph('<b>%s</b>' % n(col_obt_totals[idx_c]), S(fontName=bold, fontSize=9.5, alignment=TA_CENTER)))
            tot_row.append(Paragraph('<b>%s</b>' % n(d['max']), S(fontName=bold, fontSize=9.5, alignment=TA_CENTER)))
            rows.append(tot_row)

            comp_join = ' + '.join(cols)
            sum_text = 'Obtained %s: %s Out Of %s' % (comp_join, n(d['total']), n(d['max']))
            sum_row_idx = len(rows)
            rows.append([Paragraph('<b>%s</b>' % escape(sum_text), S(fontName=bold, fontSize=9.5, alignment=TA_CENTER))] + [''] * (len(cols) * 2 + 1))
            spans.append(('SPAN', (0, sum_row_idx), (len(cols) * 2 + 1, sum_row_idx)))

            sw = 46 * mm
            gtw = 26 * mm
            rem_w = W - sw - gtw
            sub_cw = rem_w / max(len(cols) * 2, 1)
            cw = [sw] + [sub_cw] * (len(cols) * 2) + [gtw]

            mt = Table(rows, colWidths=cw, repeatRows=2)
            style = [
                ('FONTNAME', (0, 0), (-1, -1), reg),
                ('FONTSIZE', (0, 0), (-1, -1), 9.5),
                ('GRID', (0, 0), (-1, -1), 0.8, colors.black),
                ('ALIGN', (1, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 3.5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
                ('LEFTPADDING', (0, 0), (-1, -1), 5),
                ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                ('FONTNAME', (0, 0), (-1, 1), bold),
                ('FONTNAME', (0, -2), (-1, -1), bold),
                ('BACKGROUND', (0, 0), (-1, 1), colors.HexColor('#f8fafc')),
                ('BACKGROUND', (0, -2), (-1, -2), colors.HexColor('#f3f4f6')),
            ] + spans
            mt.setStyle(TableStyle(style))
            story.append(mt)
        else:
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
            style = [('FONTNAME', (0, 0), (-1, -1), reg), ('FONTSIZE', (0, 0), (-1, -1), 10), ('GRID', (0, 0), (-1, -1), 0.6, colors.HexColor('#555555')),
                     ('ALIGN', (1, 0), (-1, -1), 'CENTER'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('TOPPADDING', (0, 0), (-1, -1), 4.5), ('BOTTOMPADDING', (0, 0), (-1, -1), 4.5),
                     ('FONTNAME', (0, 0), (-1, 0), bold), ('FONTNAME', (0, -1), (-1, -1), bold), ('SPAN', (0, -1), (len(cols), -1)),
                     ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#f1f1f1'))]
            if t.get('rule'):
                style += [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#eeeeee'))]
            elif t.get('border') == 'double':
                style += [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e8e8e8'))]
            else:
                style += [('BACKGROUND', (0, 0), (-1, 0), acc), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white)]
            mt.setStyle(TableStyle(style))
            story.append(mt)

        story.append(Spacer(1, 8))

        # ---- 4. BOTTOM SECTION (Two-column split like CBSE card OR stacked) ----
        res_col = '#15803d' if d['result'] == 'PASS' else ('#b91c1c' if d['result'] == 'FAIL' else '#b45309')
        if bottom_split:
            left_w = W * 0.48
            gap_w = W * 0.04
            right_w = W * 0.48

            if d['co']:
                co_rows = [[Paragraph('<b>Co-Scholastic Areas</b>', S(fontName=bold, fontSize=9.5, alignment=TA_CENTER)), '']]
                for a, g in d['co']:
                    co_rows.append([Paragraph('<b>%s</b>' % escape(a), S(fontName=bold, fontSize=9)),
                                    Paragraph('<b>%s</b>' % escape(g), S(fontName=bold, fontSize=9))])
                left_tbl = Table(co_rows, colWidths=[left_w * 0.58, left_w * 0.42])
                left_tbl.setStyle(TableStyle([
                    ('GRID', (0, 0), (-1, -1), 0.8, colors.black),
                    ('SPAN', (0, 0), (1, 0)),
                    ('BACKGROUND', (0, 0), (1, 0), colors.HexColor('#f8fafc')),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                    ('TOPPADDING', (0, 0), (-1, -1), 3.5),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
                    ('LEFTPADDING', (0, 0), (-1, -1), 6),
                ]))
            else:
                left_tbl = ''

            stat_rows = [
                [Paragraph('<b>Result</b>', S(fontName=bold, fontSize=9.5)),
                 Paragraph('<font color="%s"><b>%s</b></font>' % (res_col, escape(d['result'])), S(fontName=bold, fontSize=9.5))],
                [Paragraph('<b>Percentage</b>', S(fontName=bold, fontSize=9.5)),
                 Paragraph('<b>%s%%</b>' % n(d['percent']), S(fontName=bold, fontSize=9.5))],
                [Paragraph('<b>Grade</b>', S(fontName=bold, fontSize=9.5)),
                 Paragraph('<b>%s</b>' % escape(d['grade']), S(fontName=bold, fontSize=9.5))],
            ]
            if opts.get('rank', True):
                stat_rows.append([Paragraph('<b>Rank</b>', S(fontName=bold, fontSize=9.5)),
                                  Paragraph('<b>%s</b>' % escape(str(d['rank'] or '-')), S(fontName=bold, fontSize=9.5))])
            stat_tbl = Table(stat_rows, colWidths=[right_w * 0.62, right_w * 0.38])
            stat_tbl.setStyle(TableStyle([
                ('GRID', (0, 0), (-1, -1), 0.8, colors.black),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 3.5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ]))

            sig_box = Table([
                [Paragraph('<b>SIGNATURES</b>', S(fontName=bold, fontSize=9, alignment=TA_CENTER, textColor=acc)), '', ''],
                ['', '', ''],
                [Paragraph('Class Teacher', S(fontSize=8.5, alignment=TA_CENTER)),
                 Paragraph('Parent', S(fontSize=8.5, alignment=TA_CENTER)),
                 Paragraph('Principal', S(fontSize=8.5, alignment=TA_CENTER))],
            ], colWidths=[right_w / 3.0] * 3, rowHeights=[6 * mm, 11 * mm, 5.5 * mm])
            sig_box.setStyle(TableStyle([
                ('BOX', (0, 0), (-1, -1), 0.8, colors.black),
                ('SPAN', (0, 0), (2, 0)),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LINEABOVE', (0, 2), (0, 2), 0.6, colors.black),
                ('LINEABOVE', (1, 2), (1, 2), 0.6, colors.black),
                ('LINEABOVE', (2, 2), (2, 2), 0.6, colors.black),
                ('LEFTPADDING', (0, 0), (-1, -1), 4),
                ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ]))

            right_stack = Table([[stat_tbl], [Spacer(1, 6)], [sig_box]], colWidths=[right_w])
            right_stack.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                                             ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))

            split_tbl = Table([[left_tbl, '', right_stack]], colWidths=[left_w, gap_w, right_w])
            split_tbl.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                ('TOPPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ]))
            story.append(split_tbl)

            if d['remark'] and opts.get('remarks', True):
                story.append(Spacer(1, 8))
                rm = Table([[Paragraph('<b>Remarks :</b> <font color="#1d4ed8"><b>%s</b></font>' % escape(d['remark']),
                                       S(fontSize=10.5, leading=14, alignment=TA_CENTER))]], colWidths=[W])
                rm.setStyle(TableStyle([
                    ('BOX', (0, 0), (-1, -1), 0.8, colors.black),
                    ('TOPPADDING', (0, 0), (-1, -1), 5),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                ]))
                story.append(rm)
        else:
            def box(k, v, c='#111111'):
                return Paragraph('<font color="#666666" size="9">%s</font><br/><font color="%s" size="14"><b>%s</b></font>' % (k, c, escape(str(v))), S(alignment=TA_CENTER, leading=18))
            boxes = [box('Percentage', '%s%%' % n(d['percent'])), box('Grade', d['grade'])] + ([box('Rank', d['rank'] or '-')] if opts.get('rank', True) else []) + [box('Result', d['result'], res_col)]
            sm = Table([boxes], colWidths=[W / len(boxes)] * len(boxes))
            sm.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.8, acc), ('INNERGRID', (0, 0), (-1, -1), 0.8, acc), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
            story.append(sm)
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
            story.append(Spacer(1, 45))
            sg = Table([['Class Teacher', '', 'Parent', '', 'Principal']], colWidths=[W * .26, W * .11, W * .26, W * .11, W * .26])
            sg.setStyle(TableStyle([('LINEABOVE', (0, 0), (0, 0), 0.7, colors.black), ('LINEABOVE', (2, 0), (2, 0), 0.7, colors.black), ('LINEABOVE', (4, 0), (4, 0), 0.7, colors.black),
                                    ('FONTNAME', (0, 0), (-1, -1), reg), ('ALIGN', (0, 0), (-1, -1), 'CENTER'), ('FONTSIZE', (0, 0), (-1, -1), 10)]))
            story.append(sg)

    doc.build(story, onFirstPage=border, onLaterPages=border)
    return buf.getvalue()


# ====================================================================== printable blank sheets
def _page_border(t, ps):
    acc = colors.HexColor(t.get('accent', '#4f46e5'))
    def border(c, d):
        c.saveState(); c.setStrokeColor(acc)
        if t.get('border') == 'thick':
            c.setLineWidth(3); c.rect(5 * mm, 5 * mm, ps[0] - 10 * mm, ps[1] - 10 * mm)
        elif t.get('border') == 'double':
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
    """Blank student-details form - columns school ke result format (setup me chuni fields) ke hisab se."""
    t = _get_theme(tpl); reg, bold = _fonts(t); acc = t.get('accent', '#4f46e5')
    fields = fields or [('roll', 'Roll No', '', 1.0), ('name', 'Student Name', '', 4.0)]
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
        story.append(_sheet_header(school, W, 'STUDENT DETAILS FORM — Class %s' % cls, 'Teacher: ______________________     Page %d of %d' % (p + 1, pages), reg, bold, acc))
        story.append(Spacer(1, 4))
        story.append(Paragraph('Saaf aur bade akshar (CAPITAL) me likhein. Ek row me ek student. Bharne ke baad poori sheet ki seedhi, roshni wali photo kheench kar upload karein.',
                               S(fontSize=8.5, leading=11, textColor=colors.HexColor('#555555'))))
        story.append(Spacer(1, 4))
        rows = [[Paragraph('<b>%s</b>' % escape(c[1]).replace('\n', '<br/>'), S(fontName=bold, fontSize=8.5, leading=10, alignment=TA_CENTER, textColor=colors.white if t.get('band') else colors.black)) for c in cols]]
        rows += [[''] * len(cols) for _ in range(per)]
        tb = Table(rows, colWidths=cw, rowHeights=[11 * mm] + [rh] * per)
        head_bg = colors.HexColor(acc) if t.get('band') else colors.HexColor('#e5e7eb')
        tb.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.8, colors.black), ('BACKGROUND', (0, 0), (-1, 0), head_bg), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
        story.append(tb)
    bd = _page_border(t, PS)
    doc.build(story, onFirstPage=bd, onLaterPages=bd)
    return buf.getvalue()

def build_marks_sheet(school, cls, exam, students, groups, teacher='', tpl='modern'):
    """Blank marks sheet (landscape A4)."""
    th = _get_theme(tpl); reg, bold = _fonts(th); acc = th.get('accent', '#4f46e5')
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
                                   'Teacher: %s        Part %d of %d' % (teacher or '______________________', pi + 1, len(chunks)), reg, bold, acc))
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