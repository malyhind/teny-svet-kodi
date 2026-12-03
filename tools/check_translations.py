#!/usr/bin/env python3
"""Validate standard PO data without rerunning Kodi's unchanged GUI."""
import collections,hashlib,json,re,string,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.kodi_po import read_po
RESOURCES=ROOT/'addons/script.module.teny.codecs/resources'
NAMES={'en_gb':'English','ru_ru':'Русский','es_es':'Español','fr_fr':'Français','de_de':'Deutsch'}
PRINTF=re.compile(r'%(?:[0-9]+\$)?[-+#0 ]*(?:[0-9]+|\*)?(?:\.(?:[0-9]+|\*))?[hlL]?[diouxXeEfFgGcrsa%]')
def signature(value):
    percent=collections.Counter(v for v in PRINTF.findall(value) if v!='%%')
    fields=collections.Counter((field,spec,conversion) for literal,field,spec,conversion in string.Formatter().parse(value) if field is not None)
    return percent,fields
def validate(resources=RESOURCES):
    ids=json.loads((resources/'ui-string-ids.json').read_text())['strings']
    english=read_po((resources/'language/resource.language.en_gb/strings.po').read_bytes())
    assert len(set(ids.values()))==len(ids),'Duplicate permanent Kodi string ID'
    reports=[];files=[]
    paths={p.parent.name[len('resource.language.'):]:p for p in (resources/'language').glob('resource.language.*/strings.po')}
    assert set(NAMES).issubset(paths),'Missing bundled language'
    for locale,path in sorted(paths.items()):
        raw=path.read_bytes();rows=read_po(raw);builtin=locale in NAMES
        assert set(rows).issubset(ids.values()), 'Unexpected permanent ID: '+locale
        if builtin:
            assert set(rows)==set(ids.values()), 'Missing IDs: '+locale
            assert not re.search(r'^#,.*\bfuzzy\b',raw.decode('utf-8'),re.M),'Unreviewed fuzzy entry: '+locale
        native_name=rows.get(ids['language_name'],{}).get('msgstr','')
        assert native_name.strip(),'Missing native language name: '+locale
        if builtin:assert native_name==NAMES[locale],'Wrong native language name: '+locale
        unchanged=[];parameters=0
        for key,ident in ids.items():
            if ident not in rows:continue
            row=rows[ident];assert row['msgid']==english[ident]['msgid'], 'Changed source msgid: '+locale+'/'+key
            if builtin:assert row['msgstr'].strip(), 'Empty translation: '+locale+'/'+key
            if not row['msgstr'].strip():continue
            assert signature(row['msgstr'])==signature(row['msgid']), 'Changed formatting parameters: '+locale+'/'+key
            parameters+=sum(signature(row['msgid'])[0].values())+sum(signature(row['msgid'])[1].values())
            if row['msgstr']==row['msgid']:unchanged.append(key)
        translated=sum(bool(row.get('msgstr','').strip()) for row in rows.values())
        reports.append({'locale':locale,'native_name':native_name,'complete_strings':translated,'missing':len(ids)-translated,'fuzzy':len(re.findall(r'^#,.*\bfuzzy\b',raw.decode('utf-8'),re.M)),'format_parameters_preserved':parameters,'identical_to_English':sorted(unchanged)})
        files.append({'path':str(path),'sha256':hashlib.sha256(raw).hexdigest()})
    return {'locales':reports,'files':files}

def check():
    validated=validate();reports=validated['locales'];files=validated['files'];ids=json.loads((RESOURCES/'ui-string-ids.json').read_text())['strings']
    report={'schema':1,'kind':'Kodi-standard-PO-data-check','passed':True,'GUI_rerun':False,'GUI_mechanism_changed':False,'regional_selection_checks':'reports/kodi-localization-contract-checks.json','product_complete':False,'locales':reports,'files':files}
    (ROOT/'reports/translation-data-checks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':True,'locales':len(reports),'strings_per_locale':len(ids),'es_fr_de_translated_entries':3*len(ids),'GUI_rerun':False}))
if __name__=='__main__':check()
