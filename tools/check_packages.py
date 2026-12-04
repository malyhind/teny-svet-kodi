#!/usr/bin/env python3
"""Packaging evidence only; never labels media/platform requirements complete."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile
import xml.etree.ElementTree as ET
from urllib.parse import unquote,urlsplit
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.identity import package_version
from teny.updates import index_packages

def check(output=None):
    output=output or ROOT/'dist';release=json.loads((output/'release.json').read_text());records=[];module_members={};navigation_members={}
    provider_id='script.module.teny.openmpt';pins=json.loads((ROOT/'docs/openmpt-provider-lock.json').read_text());native_count=0
    for line,api,modern in [('legacy','2.25.0',False),('modern','3.0.0',True)]:
        directory=output/'repository'/line;data=(directory/'addons.xml').read_bytes();index=ET.fromstring(data)
        assert (directory/'addons.xml.md5').read_text()==hashlib.md5(data).hexdigest()
        assert (directory/'addons.xml.sha256').read_text()==hashlib.sha256(data).hexdigest()
        assert {a.get('id') for a in index}=={'script.teny.svet','script.module.teny.codecs','service.teny.svet','service.teny.gateway','repository.teny.svet',provider_id}
        for host in ['osx','windows','linux','android','freebsd','ios','tvos','windowsstore']:
            if host=='windowsstore':
                assert not any(set((a.findtext('./extension[@point="xbmc.addon.metadata"]/platform') or '').split())&{'all','windowsstore'} for a in index),'Excluded UWP/Xbox must not receive the addon'
                continue
            selected=index_packages(data,directory.as_uri(),platforms=[host]);assert (provider_id in selected)==(host in ['osx','windows'])
            assert set(selected)=={'script.teny.svet','script.module.teny.codecs','service.teny.svet','service.teny.gateway','repository.teny.svet'}|({provider_id} if host in ['osx','windows'] else set())
            assert all(Path(unquote(urlsplit(p['url']).path)).is_file() for p in selected.values())
        for addon in index:
            ident=addon.get('id');version=addon.get('version');path=directory/ident/(ident+'-'+version+'.zip')
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            assert path.with_suffix('.zip.sha256').read_text()==digest
            with zipfile.ZipFile(path) as archive:
                assert archive.testzip() is None
                names=archive.namelist();metadata=ET.fromstring(archive.read(ident+'/addon.xml'))
                assert metadata.get('id')==ident and metadata.get('version')==version
                for name in names:
                    raw=archive.read(name);magic=raw[:4];relative=name[len(ident)+1:]
                    native=name.endswith(('.dll','.so','.dylib','.pyd','.a','.o','.lib','.exe','.wasm')) or magic in (b'\x7fELF',b'\0asm',b'\xcf\xfa\xed\xfe',b'\xce\xfa\xed\xfe',b'\xca\xfe\xba\xbe') or magic[:2]==b'MZ'
                    assert not name.endswith('.pyc')
                    if native:
                        assert ident==provider_id and relative in pins['native_files']
                        assert hashlib.sha256(raw).hexdigest()==pins['files'][relative];native_count+=1
                    if name.endswith('.py'):
                        source=ROOT/'addons'/name
                        assert source.is_file() and hashlib.sha256(source.read_bytes()).digest()==hashlib.sha256(archive.read(name)).digest(), 'Stale Python source in ZIP: '+name
                imports={r.get('addon'):r.get('version') for r in metadata.findall('./requires/import')}
                if ident in ('service.teny.gateway','repository.teny.svet',provider_id):assert version==(pins['version'] if ident==provider_id else '1.0.0') and not imports
                else:
                    base=package_version(release['functional_version'],modern)
                    assert version in ([base,base+'.1'] if ident=='script.module.teny.codecs' else [base]) and imports['xbmc.python']==api
                if ident==provider_id:
                    assert all(hashlib.sha256(archive.read(ident+'/'+n)).hexdigest()==s for n,s in pins['files'].items())
                if ident=='script.teny.svet':
                    assert addon.get('name') == metadata.get('name') == 'TeniReel', 'Incorrect approved addon name'
                    extensions={e.get('point'):e for e in metadata.findall('extension')}
                    assert extensions['xbmc.python.pluginsource'].get('library')=='browser.py'
                    assert set(extensions['xbmc.python.pluginsource'].findtext('provides').split())=={'video','image'}
                    assert extensions['xbmc.python.script'].get('library')=='default.py'
                    assert extensions['xbmc.service'].get('library')=='settings_service.py'
                    assert extensions['xbmc.service'].get('start')=='startup'
                    assert ident+'/settings_service.py' in names
                    assert metadata.findtext('./extension[@point="xbmc.addon.metadata"]/assets/icon')=='icon.png'
                    assert archive.read(ident+'/icon.png')==(ROOT/'addons'/ident/'icon.png').read_bytes()
                    nav_prefix=ident+'/resources/media/navigation/'
                    nav_index=json.loads(archive.read(nav_prefix+'index.json'))
                    nav_hashes={}
                    for row in nav_index['files']:
                        payload=archive.read(ident+'/'+row['path'])
                        assert len(payload)==row['bytes'] and hashlib.sha256(payload).hexdigest()==row['sha256']
                        assert payload==(ROOT/'addons'/ident/row['path']).read_bytes(), 'Stale navigation artwork: '+row['path']
                        nav_hashes[row['path']]=row['sha256']
                    assert nav_index==json.loads((ROOT/'addons'/ident/'resources/media/navigation/index.json').read_text())
                    assert {ident+'/'+p for p in nav_hashes}=={n for n in names if n.startswith(nav_prefix) and n.endswith('.png')}
                    assert len(nav_hashes)==68 and not any(n.startswith(nav_prefix) and n.endswith('.svg') for n in names)
                    navigation_members[line]=nav_hashes
                    for kind in ('film','slides','theatre','hands'):
                        assert archive.read(ident+'/resources/media/'+kind+'.jpg')==(ROOT/'source-data/artwork'/('home-'+kind+'.jpg')).read_bytes(), 'Approved main picture changed'
                    assert ident+'/browser.py' in names and ident+'/default.py' in names
                    skin=ident+'/resources/skins/Default/1080i/'
                    assert not any(skin+n in names for n in ('Main.xml','MainLight.xml','Updates.xml'))
                    assert all(skin+n in names for n in ('Scene.xml','Overlay.xml','OverlayLight.xml'))
                    from native_settings_xml import resource
                    from teny.settings_schema import BY_KEY,PREFIX
                    raw_settings=archive.read(ident+'/resources/settings.xml')
                    assert raw_settings==resource(), 'Stale native settings schema in UI ZIP'
                    settings=ET.fromstring(raw_settings)
                    fields={row.get('id'):row for row in settings.findall('.//setting') if row.get('id')}
                    assert set(fields)=={PREFIX+key for key in BY_KEY}
                    assert all(row.get('type') in ('enum','bool','number') for row in fields.values())
                    assert not any(row.get('action')=='RunScript(script.teny.svet,settings)' for row in settings.findall('.//setting'))
                    for language in ('en_gb','ru_ru','es_es','fr_fr','de_de'):
                        from teny.kodi_po import read_po
                        resources=ROOT/'addons/script.module.teny.codecs/resources'
                        raw=archive.read(ident+'/resources/language/resource.language.'+language+'/strings.po')
                        assert raw==(resources/'language'/('resource.language.'+language)/'strings.po').read_bytes(), 'Stale native PO in UI ZIP'
                        ids=json.loads((resources/'ui-string-ids.json').read_text())['strings']
                        assert set(read_po(raw))==set(ids.values()) and ids['open_settings']==32001
                if ident=='script.module.teny.codecs':
                    assert not any('/vendor/segno' in name or '/tools/' in name for name in names), 'Build-only QR encoder in runtime ZIP'
                    for row in json.loads((ROOT/'docs/about-resource-lock.json').read_text())['entries']:
                        assert hashlib.sha256(archive.read(ident+'/'+row['install_path'])).hexdigest()==row['sha256'], 'Stale or missing about resource: '+row['install_path']
                    for row in json.loads((ROOT/'docs/audio-source-lock.json').read_text())['entries']:
                        assert hashlib.sha256(archive.read(ident+'/'+row['install_path'])).hexdigest()==row['sha256'], 'Changed audio data dependency: '+row['install_path']
                    assert not any(name.startswith(ident+'/resources/ui/') for name in names), 'Cancelled Android UI data in Kodi ZIP'
                    for filename in ('language_package.py','ui_resources.py','plurals.py'):
                        assert ident+'/lib/teny/'+filename not in names, 'Cancelled custom language importer in Kodi ZIP'
                    resources=ROOT/'addons/script.module.teny.codecs/resources'
                    art_prefix=ident+'/resources/catalog-art/'
                    artwork=json.loads(archive.read(art_prefix+'index.json'))
                    assert not artwork.get('collections'), 'Collections must be received from their catalogues'
                    assert len(artwork['rubrics']['items'])==27
                    assert {kind:sum(kind in row.get('images',{}) for row in artwork['rubrics']['items']) for kind in ('film','slides','theatre','hands')}=={'film':14,'slides':14,'theatre':6,'hands':11}
                    assert len(artwork['files'])==45 and all(row['url'].startswith('/catalog/rubrics/images/') for row in artwork['files'])
                    assert len([name for name in names if name.startswith(art_prefix) and name.endswith('.webp')])==45
                    for row in artwork['files']:
                        assert archive.read(art_prefix+row['file'])==(resources/'catalog-art'/row['file']).read_bytes(), 'Changed approved rubric image'
                    for relative in ['ui-string-ids.json']+['language/resource.language.'+language+'/strings.po' for language in ('en_gb','ru_ru','es_es','fr_fr','de_de')]:
                        assert archive.read(ident+'/resources/'+relative)==(resources/relative).read_bytes(), 'Stale localization data in shared module'
                    audio_prefix=ident+'/resources/audio/'
                    for recording in json.loads(archive.read(audio_prefix+'sources.json')):
                        payload=archive.read(audio_prefix+recording['file'])
                        assert hashlib.sha256(payload).hexdigest()==recording['sha256']
                        assert payload[:4]==b'RIFF' and payload[8:12]==b'WAVE' and payload[20:22]==b'\x01\x00'
                    assert audio_prefix+'NOTICE.txt' in names
                    for recording in json.loads(archive.read(audio_prefix+'music-sources.json')):
                        payload=archive.read(audio_prefix+recording['file'])
                        assert len(payload)==recording['bytes'] and hashlib.sha256(payload).hexdigest()==recording['sha256']
                    assert audio_prefix+'rain-NOTICE.txt' in names
                    stations=json.loads(archive.read(audio_prefix+'radio-stations.json'))
                    assert stations and all(s.get('title') and s.get('url','').startswith(('http://','https://')) for s in stations)
                    prefix=ident+'/lib/teny/'
                    assert prefix+'codecs.py' not in names and prefix+'platforms.py' not in names
                    assert not any(n.startswith(prefix+'pdf/') for n in names)
                    assert prefix+'pdf_cache.py' not in names and prefix+'raster.py' not in names
                    assert not any('js2py' in n.lower() for n in names)
                    assert prefix+'vendor/meltysynth.py' in names
                    module_members[line+'-'+version]={n[len(prefix):]:hashlib.sha256(archive.read(n)).hexdigest() for n in names if n.startswith(prefix)}
                    for seed in ('legacy','modern'):
                        seed_index=ET.fromstring(archive.read(ident+'/resources/bootstrap-index-'+seed+'.xml'))
                        assert len(seed_index)==7
                    lock=json.loads((ROOT/'docs/spec/bundled-content-lock.json').read_text())
                    built_index=json.loads(archive.read(ident+'/resources/bundled/index.json'))['items']
                    assert len(built_index)==len(lock['entries'])
                    for entry in lock['entries']:
                        payload=archive.read(ident+'/resources/bundled/'+entry['install_path'])
                        assert len(payload)==entry['size_bytes'] and hashlib.sha256(payload).hexdigest()==entry['sha256']
                        built=next(row for row in built_index if row['id']==entry['id'] and row['version']==entry['version'])
                        assert built['sha256']==entry['sha256'] and built['path']==entry['install_path']
                        assert built.get('previous_bundled_versions',[])==entry.get('previous_bundled_versions',[])
                    assert len(lock['entries'])==100
                    for entry in json.loads((ROOT/'docs/catalog-source-lock.json').read_text())['entries']:
                        assert hashlib.sha256(archive.read(ident+'/'+entry['install_path'])).hexdigest()==entry['sha256']
                records.append({'line':line,'id':ident,'version':version,'sha256':digest,'own_executable_payloads':0,'status':'passed'})
    assert len(module_members)==4 and all(v==next(iter(module_members.values())) for v in module_members.values())
    assert navigation_members['legacy']==navigation_members['modern']
    assert native_count==len(pins['native_files'])*2
    report={'schema':1,'kind':'development-packaging' if release.get('development',True) else 'release-artifact-acceptance','functional_version':release['functional_version'],'passed':True,
            'own_executable_payloads':0,'same_python_core_both_lines':True,'bundled_archives':100,'entries':records,
            'python_sources_match_worktree':True,'music_assets_and_presets_verified':True,'desktop_provider_pinned_native_files':len(pins['native_files']),'host_dependency_selection_verified':True,
            'native_configure_entry_both_lines':True,'native_browser_and_secondary_script_both_lines':True,'custom_catalogue_templates_shipped':False,
            'same_navigation_art_both_lines':True,'local_navigation_PNG_resources':68,'four_approved_main_images_preserved':True,
            'full_functional_conformance':False,'publication_performed':False}
    (ROOT/'reports').mkdir(exist_ok=True)
    (ROOT/'reports/packaging-checks.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':True,'index_entries_checked':len(records),'own_executable_payloads':0,'same_python_core':True}))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path);args=parser.parse_args();check(args.output.resolve() if args.output else None)
