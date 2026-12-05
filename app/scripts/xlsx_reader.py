"""Lecture minimale d'un fichier .xlsx (bibliothèque standard uniquement)."""
import sys, zipfile, re, xml.etree.ElementTree as ET
NS={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
def col_idx(ref):
    c=re.match(r'([A-Z]+)',ref).group(1); n=0
    for ch in c: n=n*26+ord(ch)-64
    return n-1
def read(path):
    z=zipfile.ZipFile(path)
    ss=[]
    if 'xl/sharedStrings.xml' in z.namelist():
        for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si',NS):
            ss.append(''.join(t.text or '' for t in si.iter('{%s}t'%NS['m'])))
    wb=ET.fromstring(z.read('xl/workbook.xml'))
    rels=ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    rmap={r.get('Id'):r.get('Target') for r in rels}
    out={}
    for sh in wb.find('m:sheets',NS):
        tgt=rmap[sh.get('{%s}id'%NS['r'])]; tgt=tgt.lstrip('/'); tgt=tgt if tgt.startswith('xl/') else 'xl/'+tgt
        root=ET.fromstring(z.read(tgt)); rows=[]
        for row in root.iter('{%s}row'%NS['m']):
            vals={}
            for c in row.findall('m:c',NS):
                v=c.find('m:v',NS); t=c.get('t'); txt=None
                if t=='s' and v is not None: txt=ss[int(v.text)]
                elif t=='inlineStr': txt=''.join(x.text or '' for x in c.iter('{%s}t'%NS['m']))
                elif v is not None: txt=v.text
                if txt not in (None,''): vals[col_idx(c.get('r'))]=txt
            if vals:
                m=max(vals)+1; rows.append([vals.get(i,'') for i in range(m)])
        out[sh.get('name')]=rows
    return out
if __name__=='__main__':
    data=read(sys.argv[1])
    for name,rows in data.items():
        print(f'=== Feuille « {name} » : {len(rows)} lignes')
        for r in rows[:int(sys.argv[2]) if len(sys.argv)>2 else 15]: print(r)
