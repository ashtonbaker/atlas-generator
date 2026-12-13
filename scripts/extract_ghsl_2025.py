"""Extract reference-year rows from the supplied GHSL XLSX, preserving original fields."""
import zipfile,io,re,csv,html,sys
from pathlib import Path
from lxml import etree
src=Path(sys.argv[1]); out=Path(sys.argv[2]); year=int(sys.argv[3]) if len(sys.argv)>3 else 2025
ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
with zipfile.ZipFile(src) as z, zipfile.ZipFile(io.BytesIO(z.read(next(n for n in z.namelist() if n.endswith('.xlsx'))))) as x:
    strings=[]
    with x.open('xl/sharedStrings.xml') as f:
        for _, el in etree.iterparse(f,events=('end',),tag=ns+'si'):
            strings.append(''.join(el.itertext())); el.clear()
            while el.getprevious() is not None: del el.getparent()[0]
    raw=x.read('xl/worksheets/sheet2.xml')
    pattern=re.compile(rb'<c r="([A-O])\d+"([^>]*)><v>([^<]*)</v></c>')
    count=0
    with out.open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f)
        for m in re.finditer(rb'<row\b[^>]*>(.*?)</row>',raw,re.S):
            row=m.group(1)
            if count and not re.search(rb'<c r="G\d+"[^>]*><v>'+str(year).encode()+rb'</v></c>',row):continue
            vals=['']*15
            for col,attrs,v in pattern.findall(row):
                val=strings[int(v)] if b't="s"' in attrs else v.decode(); vals[col[0]-65]=val
            if not count and vals[0]!='ID_MTUC': raise ValueError(vals)
            if count and vals[6]!=str(year): continue
            w.writerow(vals);count+=1
    print('Rows:',count-1)
