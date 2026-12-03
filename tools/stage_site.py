#!/usr/bin/env python3
"""Prepare the approved Kodi repository installer using the shared site contract.

Only local inputs are read. This command does not query GitHub or run publishers.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]

def release_metadata(version, filename, size, publication):
    row = dict(publication['installer']['site_metadata'])
    row.update(schema=1, platform='kodi', variant='kodi', version=version,
               channel='stable', format='zip', file=filename, bytes=size,
               kodi={'addon_id':'script.teny.svet', 'repository_id':'repository.teny.svet',
                     'functional_version':version, 'python_branches':['legacy17-18','modern19+'],
                     'repository_url':publication['repository_url']})
    return row

def prepare_input(release_dir):
    release_dir=Path(release_dir)
    record=json.loads((release_dir/'release.json').read_text())
    if record.get('development'):
        raise ValueError('Этот выпуск не предназначен для стабильной публикации.')
    publication=json.loads((ROOT/'docs/site-release-profile.json').read_text())
    name='repository.teny.svet-'+publication['installer']['repository_addon_version']+'.zip'
    bundle=release_dir/name
    metadata=release_metadata(record['functional_version'],name,bundle.stat().st_size,publication)
    local=release_dir/'publication-input/kodi';local.mkdir(parents=True,exist_ok=True)
    pending=local/(name+'.tmp');shutil.copyfile(bundle,pending);os.replace(pending,local/name)
    pending=local/'release.json.tmp';pending.write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n');os.replace(pending,local/'release.json')
    return local/name,metadata

def stage(release_dir, app_root, contract_path):
    bundle,metadata=prepare_input(release_dir)
    previous=Path(app_root)/'releases/kodi/release.json'
    if previous.is_file():
        current=json.loads(previous.read_text()).get('version','0.0.0')
        number=lambda value:tuple(int(part) for part in value.split('-',1)[0].split('.'))
        if number(current)>number(metadata['version']):
            raise ValueError('В публикации уже подготовлен более новый выпуск Kodi: '+current)
    spec=importlib.util.spec_from_file_location('teny_site_release_contract',contract_path)
    contract=importlib.util.module_from_spec(spec);spec.loader.exec_module(contract)
    receipt=contract.prepare(Path(app_root),bundle,metadata)
    # Retain the same metadata in this release's prepared local input.
    local=Path(release_dir)/'publication-input/kodi'
    (local/'release.json').write_text(Path(receipt).read_text())
    return receipt

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release-dir',type=Path,required=True)
    parser.add_argument('--app-root',type=Path,required=True)
    parser.add_argument('--contract',type=Path,required=True)
    args=parser.parse_args()
    print(stage(args.release_dir,args.app_root,args.contract))
