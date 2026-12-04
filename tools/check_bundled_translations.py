#!/usr/bin/env python3
"""Exercise every authored built-in translation through Kodi's actual reader."""
import argparse,copy,hashlib,json,sys,tempfile,zipfile
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
_input=argparse.ArgumentParser(add_help=False);_input.add_argument('--module-root',type=Path)
_options,_unused=_input.parse_known_args()
MODULE=_options.module_root or ROOT/'addons/script.module.teny.codecs'
sys.path.insert(0,str(MODULE/'lib'))
from teny.engine import Prepared
from teny.content_language import metadata_text
from teny.text import parse_vtt,vtt_cues,graphemes
from teny.text_flow import windows_for
from teny.text_layout import FontBook,TextLayoutPort

LANGUAGES=('ru','en','es','fr','de')
STEP_FIELDS=('title','instruction','success','correction')
CUE_FIELDS=('title','instruction','line','operator_note','success','correction')
TEXT_FIELDS=set(STEP_FIELDS+('text_blocks','grip','orientation'))

def load(path):return json.loads(Path(path).read_text())
def source(entry):return (MODULE/'resources/bundled' if _options.module_root else ROOT/'source-data/bundled')/entry['install_path']
def technical(units):return [{key:copy.deepcopy(value) for key,value in row.items() if key not in TEXT_FIELDS} for row in units]
def document(archive,manifest,field):return json.loads(archive.read(manifest[field])) if manifest.get(field) else {}
def check_fields(base,translated,fields,language,author):
    for field in fields:
        value=base.get(field)
        if language!=author and value:
            assert field in translated and isinstance(translated[field],type(value)) and bool(translated[field]),(language,field,'incomplete translation')
def expected_document(base,field,language,author):
    collection='steps' if field=='lesson' else 'cues';fields=STEP_FIELDS if field=='lesson' else CUE_FIELDS
    overlay=base.get('locales',{}).get(language,{})
    top=('objective','equipment') if field=='lesson' else ('setup',)
    check_fields(base,overlay,top,language,author)
    result={key:copy.deepcopy(value) for key,value in base.items() if key!='locales'}
    for key in top:
        if key in overlay:result[key]=copy.deepcopy(overlay[key])
    for row in result.get(collection,[]):
        translated=overlay.get(collection,{}).get(row['id'],{})
        check_fields(row,translated,fields,language,author);row.update(translated)
    return result

def check(output):
    lock=load(ROOT/'docs/spec/bundled-content-lock.json');figures={};records=[];figure_records=[];samples={language:set() for language in LANGUAGES}
    for entry in lock['entries']:
        path=source(entry);assert path.is_file() and path.stat().st_size==entry['size_bytes'];assert hashlib.sha256(path.read_bytes()).hexdigest()==entry['sha256']
        if entry['kind']=='figure':figures[(entry['id'],entry['version'])]=str(path)
    packages=[row for row in lock['entries'] if row['kind']!='figure'];assert len(packages)==14 and len(figures)==86
    with tempfile.TemporaryDirectory(prefix='teny-real-bundled-translations-') as folder:
        for entry in [row for row in lock['entries'] if row['kind']=='figure']:
            context=Prepared(str(source(entry)),folder)
            try:
                manifest=context.metadata;original=copy.deepcopy(manifest);baseline=technical(context.units)
                assert set(LANGUAGES).issubset(context.text_languages())
                for language in LANGUAGES:
                    context.text_language(language)
                    assert technical(context.units)==baseline and context.metadata==original
                    assert metadata_text(manifest,language)['title']==manifest['titles'][language]
                    for actual,base in zip(context.units,manifest['poses']):
                        assert actual['id']==base['id'] and actual['title']==base['titles'][language]
                        overlay=manifest.get('locales',{}).get(language,{}).get('poses',{}).get(base['id'],{})
                        for field in ('grip','orientation'):
                            if language!=manifest.get('language','ru'):assert overlay.get(field)
                            assert actual[field]==overlay.get(field,base[field])
                        caption=context.caption(context.units.index(actual))
                        assert caption=='\n\n'.join(actual[field] for field in ('grip','orientation') if actual[field])
                        samples[language].update(cluster for cluster in graphemes(actual['title']+' '+caption) if cluster.strip())
                    figure_records.append(dict(figure=entry['id'],version=entry['version'],language=language,poses=len(context.units),passed=True))
            finally:context.close()
        for entry in packages:
            with zipfile.ZipFile(source(entry)) as archive:
                manifest=json.loads(archive.read('manifest.json'));author=manifest.get('language','ru');text=document(archive,manifest,'text');lesson=document(archive,manifest,'lesson');score=document(archive,manifest,'score')
                context=Prepared(str(source(entry)),folder,bank=figures,language=author)
                try:
                    baseline=technical(context.units);ids=[row['id'] for row in context.units]
                    assert set(LANGUAGES).issubset(context.text_languages())
                    for language in LANGUAGES:
                        context.text_language(language);assert context.language==language
                        assert [row['id'] for row in context.units]==ids and technical(context.units)==baseline
                        selected=metadata_text(manifest,language)
                        for field in ('title','description'):
                            values=manifest[field+'s'];assert values[language].strip() and selected[field]==values[language]
                            samples[language].update(cluster for cluster in graphemes(selected[field]) if cluster.strip())
                        row={'package':entry['id'],'version':manifest['version'],'language':language,'units':len(ids),'metadata':True,'technical_state_unchanged':True,'subtitle_windows':0}
                        if lesson:
                            expected=expected_document(lesson,'lesson',language,author);assert context.lesson_view==expected
                            for actual,wanted in zip(context.units,expected['steps']):
                                for field in STEP_FIELDS:assert actual.get(field,'')==wanted.get(field,''),(entry['id'],language,wanted['id'],field)
                            row['lesson_steps']=len(expected['steps'])
                        if score:
                            expected=expected_document(score,'score',language,author);assert context.score_view==expected
                            row['score_cues']=len(expected['cues'])
                        if text:
                            locale=text['locales'][language];paragraphs={value['id']:value['text'] for value in locale['paragraphs']};episodes=locale['episodes'];assert [value['episode_id'] for value in episodes]==ids
                            for actual,wanted in zip(context.units,episodes):
                                assert actual.get('title')==wanted['title'];expected_blocks=[]
                                for block in wanted['blocks']:
                                    value=paragraphs[block['paragraph_id']];start,end=block.get('start',0),block.get('end',len(value));assert 0<=start<end<=len(value)
                                    expected_blocks.append(value[start:end])
                                assert [block['text'] for block in actual.get('text_blocks',[])]==expected_blocks,(entry['id'],language,wanted['episode_id'])
                            row['text_blocks']=sum(len(value['blocks']) for value in episodes)
                        plan=SimpleNamespace(voice_windows=[],voice_language=None)
                        for index,unit in enumerate(context.units):
                            windows=windows_for(context,index,plan)
                            for value in windows:
                                if context.kind!='lesson':assert 0<=value['start_ms']<value['end_ms']<=unit['duration_ms']
                            row['subtitle_windows']+=len(windows)
                            track=next((value for value in manifest.get('subtitle_tracks',[]) if value['language']==language and value['episode_id']==unit['id']),None)
                            if track:
                                expected=parse_vtt(archive.read(track['path']).decode('utf8'),unit.get('text_blocks',[]),unit['duration_ms']);assert windows==expected
                            # Bank/path ownership is independent of translated text.
                            if unit.get('figure_id'):
                                figure=context.figures[unit['figure_id']];assert set(unit['pose_ids']).issubset(pose['id'] for pose in figure.metadata['poses'])
                            if unit.get('diagram'):assert (Path(context.root)/unit['diagram']).is_file()
                        track=next((value for value in manifest.get('captions',[]) if value['language']==language),None)
                        if track:
                            expected=vtt_cues(archive.read(track['path']).decode('utf8'),sum(unit['duration_ms'] for unit in context.units));offset=0;actual=[]
                            for index,unit in enumerate(context.units):
                                for value in windows_for(context,index,plan):actual.append((value['start_ms']+offset,value['end_ms']+offset,value['text']))
                                offset+=unit['duration_ms']
                            assert actual==[(value['start_ms'],value['end_ms'],value['text']) for value in expected]
                            row['whole_show_captions']=len(expected)
                        for paragraph in context.text_paragraphs()+context.text_paragraphs(True):samples[language].update(cluster for cluster in graphemes(paragraph['text']) if cluster.strip())
                        if entry['id']=='dve-obezyany-holden':assert not context.has_text and row['subtitle_windows']==0 and row['score_cues']==4
                        row['passed']=True;records.append(row)
                    context.text_language(author);assert technical(context.units)==baseline
                finally:context.close()
        glyphs=[];book=FontBook(folder)
        try:
            for language in LANGUAGES:
                text=' '.join(sorted(samples[language]));port=TextLayoutPort(book,language=language)
                pages=port.layout({'id':'all-real-graphemes','text':text,'start_ms':0,'end_ms':1000},width=1640,height=810)
                assert ''.join(page['text'] for page in pages)==text and pages
                bitmap=port.render(pages[0]);assert bitmap.width==1640 and bitmap.height==810
                glyphs.append({'language':language,'distinct_real_graphemes':len(samples[language]),'pages':len(pages),'rasterized_first_page':True})
        finally:book.close()
    report={'schema':1,'passed':True,'scope':'Every translated field and declared subtitle track in the fourteen built-in works and eighty-six pinned figures, through the actual reader and text-layout code','packages':len(packages),'language_variants':len(records),'figure_language_variants':len(figure_records),'languages':list(LANGUAGES),'exact_bank_dependencies':len(figures),'records':records,'figure_records':figure_records,'glyph_checks':glyphs,'module_source':str(MODULE),'final_artifact_input':bool(_options.module_root),'emulators_used':False,'native_GUI_claimed':False,'physical_audio_output_claimed':False,'unchanged_author_editorial_checks_rerun':False}
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':True,'packages':len(packages),'language_variants':len(records),'figure_language_variants':len(figure_records),'glyph_languages':len(glyphs),'report':str(output)}))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--module-root',type=Path);parser.add_argument('--report',type=Path,default=ROOT/'reports/bundled-translations-runtime-1.0.18.json');check(parser.parse_args().report)
