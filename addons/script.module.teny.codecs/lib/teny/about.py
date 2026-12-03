# -*- coding: utf-8 -*-
"""Local project/source attribution and licences; no network or media actions."""
from __future__ import absolute_import,unicode_literals
import json
import os
from .compat import text
from .errors import require

def module_root():return os.path.abspath(os.path.join(os.path.dirname(__file__),'..','..'))

def resource(root,relative):
    require(isinstance(relative,type(text(''))) and not relative.startswith(('/','\\')) and '..' not in relative.replace('\\','/').split('/'),'storage.not_owned')
    path=os.path.realpath(os.path.join(root,*relative.split('/')))
    require(path.startswith(os.path.realpath(root)+os.sep),'storage.not_owned')
    require(os.path.isfile(path),'storage.asset_missing',path=relative)
    return path

def load(root=None):
    root=root or module_root()
    with open(resource(root,'resources/about.json'),'rb') as stream:value=json.loads(stream.read().decode('utf-8'))
    require(value.get('schema')=='teny-kodi-about-1' and isinstance(value.get('links'),list) and isinstance(value.get('sources'),list) and isinstance(value.get('licenses'),list),'format.about_resource')
    return value

def label(row,tr):
    value=tr(row['label_key']) if row.get('label_key') else text(row['name'])
    if row.get('credit'):value+=' · '+text(row['credit'])
    return value

def overview(data,version,tr):
    lines=[tr('title')+' · '+text(version),tr('brandline'),tr('author')+': '+data['author'],data['initiative'],tr('contact')+': '+data['contact'],tr('code_license')+': AGPL-3.0-or-later']
    for row in data['links']:lines.append(label(row,tr)+'\n'+row['url'])
    lines.append(tr('catalogue_notice'))
    for row in data.get('references',[]):lines.append(row['name']+' · '+tr(row['notice_key']))
    return '\n\n'.join(lines)

def source_info(row,tr):
    lines=[label(row,tr),row['url']]
    if row.get('license'):lines.append(tr('license')+': '+row['license'])
    return '\n\n'.join(lines)

def license_entries(data,root=None,provider_root=None):
    root=root or module_root()
    entries=[{'name':row['name'],'path':resource(root,row['file'])} for row in data['licenses']]
    if provider_root:
        folder=os.path.join(provider_root,'licenses')
        for directory,dirs,files in os.walk(folder):
            dirs.sort()
            for name in sorted(files):
                if not name.lower().endswith(('.txt','.md')) or any(v in name.lower() for v in ('contents','portfile')):continue
                relative=os.path.relpath(os.path.join(directory,name),provider_root).replace(os.sep,'/')
                entries.append({'name':'Tracker / '+relative[len('licenses/'):],'path':resource(provider_root,relative)})
    return entries

def license_text(entry):
    with open(entry['path'],'rb') as stream:return stream.read().decode('utf-8-sig')
