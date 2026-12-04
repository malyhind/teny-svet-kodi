#!/usr/bin/env python3
"""Deterministic Kodi packaging. Publication is a separate explicit operation."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import sys
import zipfile
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
LIB=ROOT/'addons/script.module.teny.codecs/lib'
sys.path.insert(0,str(LIB))
from teny.identity import package_key,package_revision,package_version
from teny.image import Image

def xml_bytes(element):
    ET.indent(element,space='  ')
    return ET.tostring(element,encoding='utf-8',xml_declaration=True)+b'\n'

def verify_text_inputs():
    from check_translations import validate
    validate(ROOT/'addons/script.module.teny.codecs/resources')
    for row in json.loads((ROOT/'docs/about-resource-lock.json').read_text())['entries']:
        if hashlib.sha256((ROOT/row['file']).read_bytes()).hexdigest()!=row['sha256']:raise RuntimeError('Changed about resource: '+row['file'])
    for row in json.loads((ROOT/'docs/audio-source-lock.json').read_text())['entries']:
        if hashlib.sha256((ROOT/row['file']).read_bytes()).hexdigest()!=row['sha256']:raise RuntimeError('Changed audio data dependency: '+row['file'])
    for row in json.loads((ROOT/'docs/font-resource-lock.json').read_text())['entries']:
        path=ROOT/row['file'];data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=row['sha256'] or len(data)!=row['bytes']:raise RuntimeError('Changed font resource: '+str(path))
    lock=json.loads((ROOT/'docs/unicode-resource-lock.json').read_text())
    for row in [dict(resource=lock['resource'],sha256=lock['sha256'])]+lock['notices']:
        if hashlib.sha256((ROOT/row['resource']).read_bytes()).hexdigest()!=row['sha256']:raise RuntimeError('Changed Unicode resource: '+row['resource'])
    vendor=LIB/'teny/vendor';lock=json.loads((vendor/'text-source-lock.json').read_text())
    for row in lock['files']:
        if hashlib.sha256((vendor/row['path']).read_bytes()).hexdigest()!=row['ported_sha256']:raise RuntimeError('Changed private text dependency: '+row['path'])
    flac=vendor/'pyflac';lock=json.loads((flac/'source-lock.json').read_text())
    for path,digest in lock['ported_files'].items():
        if hashlib.sha256((flac/path).read_bytes()).hexdigest()!=digest:raise RuntimeError('Changed private FLAC dependency: '+path)
    alac=vendor/'pyalac';lock=json.loads((alac/'source-lock.json').read_text())
    for path,digest in lock['ported_files'].items():
        if hashlib.sha256((alac/path).read_bytes()).hexdigest()!=digest:raise RuntimeError('Changed private ALAC dependency: '+path)

PROVIDER_ID='script.module.teny.openmpt'
def provider_version():return json.loads((ROOT/'docs/openmpt-provider-lock.json').read_text())['version']
DESKTOP='osx windows'
PORTABLE='linux freebsd android ios tvos'
SUPPORTED=DESKTOP+' '+PORTABLE

def metadata(addon,summary,platforms=SUPPORTED):
    ext=ET.SubElement(addon,'extension',point='xbmc.addon.metadata')
    ET.SubElement(ext,'summary',lang='ru_RU').text=summary
    ET.SubElement(ext,'description',lang='ru_RU').text='Диафильмы, слайды, театр теней и тени руками.'
    ET.SubElement(ext,'platform').text=platforms
    ET.SubElement(ext,'license').text='MIT'
    if addon.get('id')=='script.teny.svet':
        ET.SubElement(ET.SubElement(ext,'assets'),'icon').text='icon.png'

def manifest(ident,version,python_api=None,module_version=None,desktop=False,platforms=SUPPORTED):
    names={'script.teny.svet':'TeniReel','service.teny.svet':'Тени и свет: служба',
           'service.teny.gateway':'Тени и свет: транспорт','script.module.teny.codecs':'Тени и свет: общие модули'}
    addon=ET.Element('addon',id=ident,name=names[ident],version=version,**{'provider-name':'Тени и свет'})
    if python_api:
        requires=ET.SubElement(addon,'requires');ET.SubElement(requires,'import',addon='xbmc.python',version=python_api)
        if ident!='script.module.teny.codecs':ET.SubElement(requires,'import',addon='script.module.teny.codecs',version=module_version)
        elif desktop:ET.SubElement(requires,'import',addon=PROVIDER_ID,version=provider_version())
        if ident=='script.teny.svet':ET.SubElement(requires,'import',addon='service.teny.svet',version=module_version)
        if ident in ('script.teny.svet','service.teny.svet'):
            ET.SubElement(requires,'import',addon='service.teny.gateway',version='1.0.0')
    if ident=='script.teny.svet':
        plugin=ET.SubElement(addon,'extension',point='xbmc.python.pluginsource',library='browser.py');ET.SubElement(plugin,'provides').text='video image'
        ext=ET.SubElement(addon,'extension',point='xbmc.python.script',library='default.py');ET.SubElement(ext,'provides').text='executable'
        ET.SubElement(addon,'extension',point='xbmc.service',library='settings_service.py',start='startup')
    elif ident=='script.module.teny.codecs':ET.SubElement(addon,'extension',point='xbmc.python.module',library='lib')
    else:ET.SubElement(addon,'extension',point='xbmc.service',library='bootstrap.py' if ident=='service.teny.gateway' else 'service.py',start='startup')
    metadata(addon,names[ident],platforms)
    if ident=='script.module.teny.codecs':addon.find('./extension[@point="xbmc.addon.metadata"]/license').text='MIT AND Apache-2.0 AND BSD-3-Clause AND Unicode-3.0 AND OFL-1.1'
    return addon

def provider_manifest():
    addon=ET.Element('addon',id=PROVIDER_ID,name='Трекерная музыка: готовые desktop-библиотеки',version=provider_version(),**{'provider-name':'Тени и свет'})
    ET.SubElement(addon,'extension',point='xbmc.python.module',library='lib')
    metadata(addon,'Готовая библиотека для трекерной музыки',DESKTOP)
    addon.find('./extension[@point="xbmc.addon.metadata"]/license').text='BSD-3-Clause AND GPL-2.0-or-later AND MIT'
    return addon

def line_manifests(version,api,base,data_url):
    return [manifest('script.module.teny.codecs',version,api,version,platforms=PORTABLE),
            manifest('script.module.teny.codecs',version+'.1',api,version,desktop=True,platforms=DESKTOP),
            provider_manifest(),manifest('service.teny.gateway','1.0.0'),
            manifest('service.teny.svet',version,api,version),manifest('script.teny.svet',version,api,version),repository_addon(base,data_url)]

def zipped(folder,target):
    target.parent.mkdir(parents=True,exist_ok=True)
    lock=json.loads((ROOT/'docs/openmpt-provider-lock.json').read_text()) if folder.name==PROVIDER_ID else None
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for source in sorted(folder.rglob('*')):
            if not source.is_file() or '__pycache__' in source.parts or source.suffix in ('.pyc','.pyo'):continue
            raw=source.read_bytes();magic=raw[:4];relative=source.relative_to(folder).as_posix()
            native=source.suffix.lower() in ('.so','.dll','.dylib','.pyd','.exe','.wasm','.a','.lib','.o') or magic in (b'\x7fELF',b'\0asm',b'\xcf\xfa\xed\xfe',b'\xce\xfa\xed\xfe',b'\xca\xfe\xba\xbe') or magic[:2]==b'MZ'
            if native and not (lock and relative in lock['native_files'] and hashlib.sha256(raw).hexdigest()==lock['files'][relative]):raise RuntimeError('Unapproved executable payload: '+str(source))
            if lock and relative!='addon.xml' and hashlib.sha256(raw).hexdigest()!=lock['files'].get(relative):raise RuntimeError('Unpinned provider data: '+relative)
            info=zipfile.ZipInfo(folder.name+'/'+source.relative_to(folder).as_posix(),(2026,1,1,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16
            archive.writestr(info,raw)

def stage_resources(stage,catalog_snapshot=None):
    module=stage/'script.module.teny.codecs';resources=module/'resources'
    shutil.copy2(ROOT/'docs/spec/contracts/profile-schema.sql',resources/'profile-schema.sql')
    for entry in json.loads((ROOT/'docs/catalog-source-lock.json').read_text())['entries']:
        source=catalog_snapshot/entry['install_path'] if catalog_snapshot else build_input('catalog',entry);data=source.read_bytes()
        if len(data)!=entry['size_bytes'] or hashlib.sha256(data).hexdigest()!=entry['sha256']:raise RuntimeError('Frozen catalog changed: '+source.name)
        target=module/entry['install_path'];target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    lock=json.loads((ROOT/'docs/spec/bundled-content-lock.json').read_text())
    index=[]
    for entry in lock['entries']:
        source=build_input('bundled',entry);data=source.read_bytes()
        if len(data)!=entry['size_bytes'] or hashlib.sha256(data).hexdigest()!=entry['sha256']:raise RuntimeError('Frozen content changed: '+source.name)
        target=resources/'bundled'/entry['install_path'];target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        with zipfile.ZipFile(source) as archive:meta=json.loads(archive.read('manifest.json'))
        schema=meta['schema'];kind='figure' if entry['kind']=='figure' else 'theatre' if entry['kind']=='theatre' else 'hands'
        title=meta.get('title') or meta.get('titles',{}).get('ru') or meta['id']
        item=dict(meta,kind=kind,title=title,content_key=package_key(schema,'teny',meta['id']),revision_key=package_revision(meta),
                  path=entry['install_path'],size_bytes=entry['size_bytes'],sha256=entry['sha256'])
        if entry.get('previous_bundled_versions'):item['previous_bundled_versions']=entry['previous_bundled_versions']
        if kind=='hands':item['hands_kind']=meta['kind']
        if kind=='figure':item['cover']=meta['poses'][0]['shadow']
        index.append(item)
    (resources/'bundled/index.json').write_text(json.dumps({'schema':1,'items':index},ensure_ascii=False,indent=2)+'\n')
    ca=json.loads((ROOT/'docs/spec/ca-resource-lock.json').read_text())
    for entry in ca['entries']:
        source=build_input('ca',entry);data=source.read_bytes()
        if hashlib.sha256(data).hexdigest()!=entry['sha256']:raise RuntimeError('Frozen CA asset changed')
        target=module/entry['install_path'];target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    media=stage/'script.teny.svet/resources/media';media.mkdir(parents=True,exist_ok=True)
    Image.solid(4,4,(255,255,255,255)).save(str(media/'white.png'))
    skin_media=stage/'script.teny.svet/resources/skins/Default/media';skin_media.mkdir(parents=True,exist_ok=True)
    shutil.copy2(media/'white.png',skin_media/'white.png')
    skin=stage/'script.teny.svet/resources/skins/Default/1080i'
    overlay=skin/'Overlay.xml'
    (overlay.parent/'OverlayLight.xml').write_text(light_skin(overlay.read_text()))
    source_assets=ROOT/'source-data/artwork'
    if not source_assets.is_dir():source_assets=ROOT.parent/'output/teny-svet-kodi-2026-11-29/assets'
    candidates=sorted(source_assets.glob('*.jpg'))+sorted(source_assets.glob('*.png'))
    for kind in ('film','slides','theatre','hands'):
        named=[p for p in candidates if kind in p.stem.lower()]
        if named:shutil.copy2(named[0],media/(kind+named[0].suffix.lower()))
        else:Image.solid(64,36,(239,222,184,255)).save(str(media/(kind+'.png')))
    return len(index)

def build_input(kind,entry):
    """A clone carries the exact locked data, not another client's checkout."""
    local=ROOT/'source-data'/kind/entry['install_path']
    return local if local.is_file() else Path(entry['source'])

def light_skin(source):
    root=ET.fromstring(source)
    colors={'FF101820':'FFF4F3EE','FF131C28':'FFF5F0E6','FFF4F3EE':'FF172434','FFFFFFFF':'FF172434','FF263548':'FFE6DDCE','FFBAC4CE':'FF596373','FFE5DBCA':'FF596373'}
    for node in root.iter():
        if node.text in colors:node.text=colors[node.text]
        for key,value in list(node.attrib.items()):
            if value in colors:node.set(key,colors[value])
    for node in root.iter('focusedcolor'):node.text='FF172434'
    for layout in root.iter('focusedlayout'):
        for node in layout.iter('textcolor'):node.text='FF172434'
    return xml_bytes(root).decode('utf-8')

def repository_addon(base_url,data_url=None):
    addon=ET.Element('addon',id='repository.teny.svet',name='Тени и свет',version='1.0.0',**{'provider-name':'Тени и свет'})
    ext=ET.SubElement(addon,'extension',point='xbmc.addon.repository',name='Тени и свет')
    for line,minimum,maximum in [('legacy','17.0.0','18.99.99'),('modern','19.0.0',None)]:
        attrs={'minversion':minimum}
        if maximum:attrs['maxversion']=maximum
        directory=ET.SubElement(ext,'dir',attrs)
        ET.SubElement(directory,'info',compressed='false').text=base_url+'/'+line+'/addons.xml'
        checksum=ET.SubElement(directory,'checksum',**({'verify':'sha256'} if line=='modern' else {}))
        checksum.text=base_url+'/'+line+'/addons.xml.'+('sha256' if line=='modern' else 'md5')
        ET.SubElement(directory,'datadir',zip='true').text=data_url or base_url+'/'+line
        if line=='modern':ET.SubElement(directory,'hashes').text='sha256'
    metadata(addon,'Репозиторий «Тени и свет»');return addon

def checked_update_accepted(review,version,pending,root=ROOT):
    scope=review.get('checked_update') or {}
    hashes=scope.get('source_hashes') or {}
    return bool(review.get('functional_version')==version and review.get('changed_source_contracts_accepted') is True
                and scope.get('kind')=='changed-path-acceptance' and hashes
                and set(scope.get('pending_requirements',[]))==set(pending)
                and all((root/name).is_file() and hashlib.sha256((root/name).read_bytes()).hexdigest()==digest for name,digest in hashes.items())
                and all(not (root/name).exists() for name in scope.get('removed_sources',[])))

def build(args):
    verify_text_inputs()
    output=getattr(args,'output',None) or ROOT/'dist';output.mkdir(parents=True,exist_ok=True)
    base=args.base_url or (output/'repository').resolve().as_uri()
    data_url=None
    if args.github:
        if len(args.github.split('/'))!=2:raise SystemExit('--github requires owner/repository')
        base='https://raw.githubusercontent.com/'+args.github+'/'+args.branch+'/repository'
        data_url='https://github.com/'+args.github+'/releases/download'
    if args.release:
        constraints=json.loads((ROOT/'docs/current-constraints.json').read_text())
        if constraints.get('project_license_approval')=='pending-owner-decision' or constraints.get('public_documentation_approval')=='pending-owner-review':
            raise SystemExit('Release blocked: project licence and public documentation require owner approval')
        statuses=json.loads((ROOT/'docs/implementation-status.json').read_text())['requirements']
        pending=[r['id'] for r in statuses if r['implementation_status'] not in ('verified','not-applicable')]
        # Source acceptance precedes assembly; final artifact/installation rows
        # can only be verified after this build. No source obligation is waived.
        delivery={'APP-01','APP-03','DELIVERY-01','PUB-02','USR-01','USR-04','USR-05','USR-09'}
        review=ROOT/'docs/release-acceptance.json'
        if not review.exists():review=ROOT/'reports/source-acceptance-2026-12-02.json'
        review_data=json.loads(review.read_text()) if review.is_file() else {}
        accepted=review_data.get('source_acceptance_complete') is True
        scoped=checked_update_accepted(review_data,args.version,pending)
        if pending and not ((accepted and set(pending)<=delivery) or scoped):raise SystemExit('Release blocked: unaccepted open source requirements '+', '.join(pending))
    staging=ROOT/'.build/package';shutil.rmtree(staging,ignore_errors=True);staging.mkdir(parents=True)
    manifests=[];count=0
    try:
        for line,modern,api in [('legacy',False,'2.25.0'),('modern',True,'3.0.0')]:
            stage=staging/line;stage.mkdir()
            for ident in ('script.teny.svet','service.teny.svet','service.teny.gateway','script.module.teny.codecs'):
                shutil.copytree(ROOT/'addons'/ident,stage/ident,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            # One author PO source; identical standard resources are exposed
            # by the UI addon API and retained beside the shared fallback code.
            language=stage/'script.teny.svet/resources/language'
            shutil.rmtree(language)
            shutil.copytree(stage/'script.module.teny.codecs/resources/language',language)
            count=stage_resources(stage,args.catalog_snapshot)
            version=package_version(args.version,modern)
            config={'schema':1,'product_id':'script.teny.svet','channel':'kodi-repository','functional_version':args.version,'line':line,'minimum_kodi':'17.0',
                    'info_url':base+'/'+line+'/addons.xml','datadir':data_url or base+'/'+line,
                    'development':not args.release,'sources':{name:{'info_url':base+'/'+name+'/addons.xml','datadir':data_url or base+'/'+name} for name in ('legacy','modern')}}
            (stage/'script.module.teny.codecs/resources/release-config.json').write_text(json.dumps(config,indent=2)+'\n')
            index=ET.Element('addons');index.extend(line_manifests(version,api,base,data_url))
            records=[]
            for seed_line,seed_modern,seed_api in [('legacy',False,'2.25.0'),('modern',True,'3.0.0')]:
                seed_index=ET.Element('addons');seed_version=package_version(args.version,seed_modern)
                seed_index.extend(line_manifests(seed_version,seed_api,base,data_url))
                (stage/'script.module.teny.codecs/resources'/('bootstrap-index-'+seed_line+'.xml')).write_bytes(xml_bytes(seed_index))
            desktop=stage/'desktop/script.module.teny.codecs'
            shutil.copytree(stage/'script.module.teny.codecs',desktop)
            shutil.copytree(ROOT/'addons'/PROVIDER_ID,stage/PROVIDER_ID,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            pins=json.loads((ROOT/'docs/openmpt-provider-lock.json').read_text())
            assert all(hashlib.sha256((stage/PROVIDER_ID/n).read_bytes()).hexdigest()==s for n,s in pins['files'].items())
            for element in index:
                ident=element.get('id');own_version=element.get('version')
                if ident=='repository.teny.svet':continue
                folder=desktop if ident=='script.module.teny.codecs' and own_version==version+'.1' else stage/ident
                (folder/'addon.xml').write_bytes(xml_bytes(element));records.append((folder,element))
            for folder,element in records:
                ident=element.get('id');own_version=element.get('version')
                artifact=output/'repository'/line/ident/(ident+'-'+own_version+'.zip');zipped(folder,artifact)
                artifact.with_suffix('.zip.sha256').write_text(hashlib.sha256(artifact.read_bytes()).hexdigest())
                manifests.append({'line':line,'id':ident,'version':own_version,'path':str(artifact.relative_to(output)),
                                  'size':artifact.stat().st_size,'sha256':hashlib.sha256(artifact.read_bytes()).hexdigest(),
                                  'platform':element.findtext('./extension[@point="xbmc.addon.metadata"]/platform')})
            xml=xml_bytes(index);directory=output/'repository'/line;directory.mkdir(parents=True,exist_ok=True)
            (directory/'addons.xml').write_bytes(xml);(directory/'addons.xml.md5').write_text(hashlib.md5(xml).hexdigest())
            (directory/'addons.xml.sha256').write_text(hashlib.sha256(xml).hexdigest())
        repo=staging/'repository.teny.svet';repo.mkdir()
        (repo/'addon.xml').write_bytes(xml_bytes(repository_addon(base,data_url)))
        zipped(repo,output/'repository.teny.svet-1.0.0.zip')
        repo_zip=output/'repository.teny.svet-1.0.0.zip'
        for line in ('legacy','modern'):
            target=output/'repository'/line/'repository.teny.svet'/repo_zip.name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(repo_zip,target)
            target.with_suffix('.zip.sha256').write_text(hashlib.sha256(target.read_bytes()).hexdigest())
        record={'schema':'teny-kodi-release-1','functional_version':args.version,'minimum_kodi':'17.0',
                'development':not args.release,'source_status':('accepted-by-specification' if accepted else 'changed-path-accepted; whole-product-acceptance-open') if args.release else 'in-development','artifact_acceptance':'pending','artifacts':manifests,
                'bundled_archives':count,'own_executable_payloads':[],'third_party_native_provider':{'id':PROVIDER_ID,'version':provider_version(),'payloads':pins['native_files'],'lock':'docs/openmpt-provider-lock.json'},'media_contract_status':'source-contract-accepted; reports/source-acceptance-2026-12-02.json' if args.release else 'in-development; see reports/kodi-standard-audit.md',
                'portable_fonts_allowed':True,'signing':{'developer_id':'not-required-for-data-addon','authenticode':'not-required-for-data-addon'},
                'publication_performed':False,'catalog_snapshot':str(args.catalog_snapshot.resolve()) if args.catalog_snapshot else None}
        (output/'release.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
        if args.release:
            from stage_site import prepare_input
            prepare_input(output)
        print(json.dumps({'development':not args.release,'artifacts':len(manifests)+1,'bundled_archives':count,'output':str(output)},ensure_ascii=False))
    finally:shutil.rmtree(staging,ignore_errors=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--version',default='0.1.0');parser.add_argument('--base-url');parser.add_argument('--release',action='store_true')
    parser.add_argument('--github');parser.add_argument('--branch',default='main')
    parser.add_argument('--catalog-snapshot',type=Path,help='Explicit immutable catalog snapshot; size/SHA must still match catalog-source-lock.json')
    parser.add_argument('--output',type=Path,help='Isolated packaging output; does not publish or overwrite the current dist by default')
    build(parser.parse_args())
