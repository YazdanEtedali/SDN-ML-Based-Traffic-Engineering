#!/usr/bin/python3
"""Build PROJECT_GUIDE_FA.docx from PROJECT_GUIDE_FA.md (pandoc 2.5) and fix right-to-left details.

pandoc (metadata dir: rtl) already marks paragraphs <w:bidi/> and runs <w:rtl/>. Post-processing
(stdlib only):
  * code blocks (SourceCode) and inline code (VerbatimChar) become left-to-right: no bidi/rtl,
    code blocks left-aligned; inline code is wrapped in LRM marks so trailing '/' etc. stay in place
  * <w:pPr> children are de-duplicated and put in schema order (Word is strict about it)
  * tables get <w:bidiVisual/> (first column on the right)
  * styles: complex-script font Tahoma (on Windows), bidi language fa-IR

  python3 -B docs/fa_guide/build_docx.py
"""

import os
import re
import shutil
import subprocess
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
MD = os.path.join(HERE, 'PROJECT_GUIDE_FA.md')
OUT = os.path.join(HERE, 'PROJECT_GUIDE_FA.docx')
CS_FONT = 'Tahoma'
LRM = '‎'
PPR_ORDER = ['pStyle', 'keepNext', 'keepLines', 'pageBreakBefore', 'framePr', 'widowControl', 'numPr',
             'suppressLineNumbers', 'pBdr', 'shd', 'tabs', 'suppressAutoHyphens', 'kinsoku', 'wordWrap',
             'overflowPunct', 'topLinePunct', 'autoSpaceDE', 'autoSpaceDN', 'bidi', 'adjustRightInd',
             'snapToGrid', 'spacing', 'ind', 'contextualSpacing', 'mirrorIndents', 'suppressOverlap', 'jc',
             'textDirection', 'textAlignment', 'textboxTightWrap', 'outlineLvl', 'divId', 'cnfStyle', 'rPr',
             'sectPr', 'pPrChange']


def children(xml):
    """Split the inner XML of an element into its top-level child elements."""
    out, i, n = [], 0, len(xml)
    while i < n:
        j = xml.find('<', i)
        if j < 0:
            break
        m = re.match(r'<w:([A-Za-z]+)\b[^>]*?(/?)>', xml[j:])
        if not m:
            i = j + 1
            continue
        name = m.group(1)
        if m.group(2) == '/':
            out.append((name, m.group(0)))
            i = j + len(m.group(0))
            continue
        depth, k = 1, j + len(m.group(0))
        pat = re.compile(r'<(/?)w:%s\b[^>]*?(/?)>' % name)
        while depth:
            t = pat.search(xml, k)
            if t.group(1):
                depth -= 1
            elif not t.group(2):
                depth += 1
            k = t.end()
        out.append((name, xml[j:k]))
        i = k
    return out


def fix_ppr(inner, code):
    seen, kids = set(), []
    for name, x in children(inner):
        if name in seen or (code and name in ('bidi', 'jc')):
            continue
        seen.add(name)
        kids.append((name, x))
    if code:
        kids += [('jc', '<w:jc w:val="left"/>')]
    kids.sort(key=lambda k: PPR_ORDER.index(k[0]) if k[0] in PPR_ORDER else len(PPR_ORDER))
    return ''.join(x for _, x in kids)


def fix_paragraph(m):
    p = m.group(0)
    code = 'w:val="SourceCode"' in p
    p = re.sub(r'<w:pPr>(.*?)</w:pPr>', lambda mm: '<w:pPr>%s</w:pPr>' % fix_ppr(mm.group(1), code), p,
               count=1, flags=re.S)

    def fix_run(rm):
        r = rm.group(0)
        r = re.sub(r'(<w:rtl ?/>)+', '<w:rtl/>', r)
        if code or 'VerbatimChar' in r:
            r = r.replace('<w:rtl/>', '')
            if not code:
                r = re.sub(r'(<w:t[^>]*>)(.*?)(</w:t>)', lambda t: t.group(1) + LRM + t.group(2) + LRM + t.group(3),
                           r, flags=re.S)
        return r
    return re.sub(r'<w:r(?: [^>]*)?>.*?</w:r>', fix_run, p, flags=re.S)


def fix_table_width(m):
    """pandoc gives 'simple' tables (all rows short) width 0 and no grid; LibreOffice then collapses them in
    right-to-left layout. Give them full page width and equal columns."""
    t = m.group(0)
    if '<w:tblGrid>' in t:
        return t
    row = re.search(r'<w:tr(?: [^>]*)?>.*?</w:tr>', t, re.S).group(0)
    n = len(re.findall(r'<w:tc>', row))
    grid = '<w:tblGrid>%s</w:tblGrid>' % ('<w:gridCol w:w="%d"/>' % (9000 // n) * n)
    t = re.sub(r'<w:tblW [^>]*/>', '<w:tblW w:type="pct" w:w="5000"/>', t, count=1)
    return t.replace('</w:tblPr>', '</w:tblPr>' + grid, 1)


def main():
    subprocess.run(['pandoc', MD, '-o', OUT, '--resource-path', HERE, '-f', 'markdown', '-t', 'docx'],
                   check=True, cwd=HERE)
    tmp = tempfile.mkdtemp()
    with zipfile.ZipFile(OUT) as z:
        z.extractall(tmp)
        names = z.namelist()
    dp = os.path.join(tmp, 'word', 'document.xml')
    with open(dp, encoding='utf-8') as f:
        d = f.read()
    d = re.sub(r'<w:p(?: [^>]*)?>.*?</w:p>', fix_paragraph, d, flags=re.S)
    d = re.sub(r'<w:tblPr>(?!<w:bidiVisual)', '<w:tblPr><w:bidiVisual/>', d)
    d = re.sub(r'<w:tbl>.*?</w:tbl>', fix_table_width, d, flags=re.S)
    with open(dp, 'w', encoding='utf-8') as f:
        f.write(d)
    npth = os.path.join(tmp, 'word', 'numbering.xml')
    if os.path.exists(npth):                 # logical indents: mirrored for right-to-left list items
        with open(npth, encoding='utf-8') as f:
            nx = f.read()
        nx = re.sub(r'<w:ind w:left="(\d+)" w:hanging="(\d+)" ?/>', r'<w:ind w:start="\1" w:hanging="\2"/>', nx)
        nx = nx.replace('<w:lvlJc w:val="left" />', '<w:lvlJc w:val="start"/>')
        with open(npth, 'w', encoding='utf-8') as f:
            f.write(nx)
    sp = os.path.join(tmp, 'word', 'styles.xml')
    with open(sp, encoding='utf-8') as f:
        s = f.read()
    s = re.sub(r'<w:rFonts [^>]*/>', '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" '
               'w:cs="%s"/>' % CS_FONT, s, count=1)
    s = re.sub(r'<w:lang [^>]*/>', '<w:lang w:val="en-US" w:eastAsia="en-US" w:bidi="fa-IR"/>', s, count=1)
    with open(sp, 'w', encoding='utf-8') as f:
        f.write(s)
    os.remove(OUT)
    with zipfile.ZipFile(OUT, 'w', zipfile.ZIP_DEFLATED) as z:
        for n in names:
            if not n.endswith('/'):
                z.write(os.path.join(tmp, n), n)
    shutil.rmtree(tmp)
    print('written', OUT, os.path.getsize(OUT), 'bytes')


if __name__ == '__main__':
    main()
