from __future__ import absolute_import,division,unicode_literals
import base64
import hashlib
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from .compat import atomic_write,json_bytes,urljoin,urlsplit,text
from .gateway import load_json,save_private
from .errors import TenyError,require

OWN_IDS=('script.module.teny.codecs','service.teny.gateway','service.teny.svet','script.teny.svet','repository.teny.svet')
PROVIDER_ID='script.module.teny.openmpt'
MANAGED_IDS=OWN_IDS+(PROVIDER_ID,)
BOOTSTRAPS=('service.teny.gateway','repository.teny.svet')
INTERVALS={'manual':None,'startup':None,'1h':3600,'6h':21600,'24h':86400}

def version(value):
    require(isinstance(value,type(text(''))) and re.match(r'^\d+\.\d+\.\d+(?:\.\d+)?$',value),'repository.invalid_version')
    return tuple(int(x) for x in value.split('.'))

def platform_tags():
    tags=set(['all'])
    try:import xbmc
    except ImportError:return tags
    # Match the repository's portable tags, including webOS's Linux platform.
    for name,tag in [('Android','android'),('UWP','windowsstore'),('IOS','ios'),('TVOS','tvos'),('OSX','osx'),('FreeBSD','freebsd'),('Linux','linux')]:
        if xbmc.getCondVisibility('System.Platform.'+name):tags.add(tag)
    if xbmc.getCondVisibility('System.Platform.Windows') and 'windowsstore' not in tags:tags.add('windows')
    return tags

def index_packages(data,datadir,platforms=None):
    try:root=ET.fromstring(data)
    except (ET.ParseError,ValueError):raise TenyError('repository.schema')
    require(root.tag=='addons','repository.schema')
    packages={};platforms=platform_tags() if platforms is None else set(platforms)|set(['all'])
    for addon in root.findall('addon'):
        ident=addon.get('id');release=addon.get('version')
        require(ident in MANAGED_IDS and release,'repository.unexpected_addon')
        version(release)
        declared=addon.findtext('./extension[@point="xbmc.addon.metadata"]/platform')
        if declared and not set(declared.split()).intersection(platforms):continue
        require(ident not in packages,'repository.unexpected_addon')
        packages[ident]={'id':ident,'version':release,'url':datadir.rstrip('/')+'/'+ident+'/'+ident+'-'+release+'.zip',
                         'dependencies':[dict(x.attrib) for x in addon.findall('./requires/import')]}
    require(set(OWN_IDS).issubset(packages),'repository.incomplete_index')
    for p in packages.values():
        for dependency in p['dependencies']:
            ident=dependency.get('addon')
            if ident in MANAGED_IDS and dependency.get('optional')!='true':
                require(ident in packages and version(packages[ident]['version'])>=version(dependency.get('version','0.0.0')),'repository.incomplete_index')
    require(packages['service.teny.gateway']['version']=='1.0.0','repository.bootstrap_update_not_allowed')
    require(not packages['service.teny.gateway']['dependencies'],'repository.bootstrap_dependency')
    require(packages['repository.teny.svet']['version']=='1.0.0','repository.bootstrap_update_not_allowed')
    return packages

class RepositoryConfigurator(object):
    def __init__(self,profile,repository_path,endpoint,notify):
        self.profile,self.path,self.endpoint,self.notify=profile,repository_path,endpoint,notify
        self.backup=os.path.join(profile,'repository-original.xml')
    def original(self):
        if os.path.isfile(self.backup):
            with open(self.backup,'rb') as stream:data=stream.read()
        else:
            with open(os.path.join(self.path,'addon.xml'),'rb') as stream:data=stream.read()
        root=ET.fromstring(data);require(root.get('id')=='repository.teny.svet','repository.not_owned')
        return data
    def activate(self):
        original=self.original();root=ET.fromstring(original)
        require(self.endpoint.get('port'),'service.gateway_unavailable')
        for directory in root.findall('./extension[@point="xbmc.addon.repository"]/dir'):
            minimum=directory.get('minversion','17.0.0');line='modern' if version(minimum)>=(19,0,0) else 'legacy'
            base='http://127.0.0.1:'+str(self.endpoint['port'])+'/repository/'+line
            for name,suffix in [('info','/addons.xml'),('checksum','/addons.xml.'+('sha256' if line=='modern' else 'md5')),('datadir','')]:
                node=directory.find(name);require(node is not None,'repository.invalid_metadata');node.text=base+suffix
        if not os.path.isfile(self.backup):atomic_write(self.backup,original)
        target=os.path.join(self.path,'addon.xml');updated=ET.tostring(root,encoding='utf-8',xml_declaration=True)
        with open(target,'rb') as stream:current=stream.read()
        if current==updated:return False
        atomic_write(target,updated)
        self.notify('UpdateLocalAddons')
        return True

class UpdateController(object):
    """No Kodi database/package-cache edits. Only standard repository protocol."""
    def __init__(self,profile,gateway,line,info_url,datadir,installed,clock=None):
        self.profile,self.gateway,self.line,self.info_url,self.datadir,self.installed=profile,gateway,line,info_url,datadir,dict(installed)
        self.clock=clock or time.time
        self.state_path=os.path.join(profile,'update-state-'+line+'.json')
        self.state=load_json(self.state_path,{'available':None,'prepared':None,'last_attempt':None})
        self._digests={};self._published=None
    def seed(self,data):
        packages=index_packages(data,self.datadir)
        old=self.state.get('available')
        if old and version(old['packages']['script.teny.svet']['version'])>version(packages['script.teny.svet']['version']):self.publish_plan();return
        self.state['available']={'line':self.line,'packages':packages,'index':data.decode('utf8'),'available':False,'bootstrap':True}
        self.save();self.publish_plan()
    def save(self):save_private(self.state_path,self.state)
    def due(self,interval,startup=False):
        require(interval in INTERVALS,'update.invalid_interval')
        if interval=='manual':return False
        if interval=='startup':return startup
        last=self.state.get('last_attempt')
        return last is None or self.clock()-last>=INTERVALS[interval]
    def check(self):
        self.begin_check()
        result=self.fetch_check()
        self.accept_check(result)
        return self.snapshot()
    def snapshot(self):
        value=json.loads(json.dumps(self.state))
        packages=(value.get('available') or {}).get('packages',{})
        needed={ident:p for ident,p in packages.items() if ident not in BOOTSTRAPS and version(p['version'])>version(self.installed.get(ident,'0.0.0'))}
        if value.get('available'):value['available']['available']=bool(needed)
        prepared=value.get('prepared') or {}
        value['ready']=bool(needed) and all(ident in prepared and prepared[ident]['version']==p['version'] and os.path.isfile(prepared[ident]['path']) for ident,p in needed.items())
        value['release']=packages.get('script.teny.svet',{}).get('version')
        value['installed_version']=self.installed.get('script.teny.svet')
        return value
    def begin_check(self):
        self.state.pop('error',None);self.state['last_attempt']=self.clock();self.save()
    def clear_error(self):
        if 'error' in self.state:self.state.pop('error');self.save()
    def record_error(self,error):
        self.state['error']=dict(error);self.save()
    def fetch_check(self):
        result=self.gateway('fetch_bytes',{'url':self.info_url,'purpose':'repository-index'})
        require(result['status']==200,'repository.index_unavailable')
        data=base64.b64decode(result['data']);packages=index_packages(data,self.datadir)
        available=any(version(p['version'])>version(self.installed.get(ident,'0.0.0')) for ident,p in packages.items() if ident not in BOOTSTRAPS)
        return {'line':self.line,'packages':packages,'index':data.decode('utf8'),'available':available}
    def accept_check(self,result):
        self.state.pop('error',None)
        self.state['available']=result
        self.save()
        self.publish_plan()
        # check never requests an installable archive.
    def prepare(self,cancel=None,progress=None):
        result=self.fetch_prepare(self.prepare_plan(),cancel,progress)
        self.accept_prepare(result);return self.snapshot()
    def prepare_plan(self):
        require(self.state.get('available'),'update.check_required')
        return dict(json.loads(json.dumps(self.state['available'])),prepared=json.loads(json.dumps(self.state.get('prepared') or {})))
    def fetch_prepare(self,plan,cancel=None,progress=None):
        packages=plan['packages'];prepared={}
        for index,ident in enumerate(sorted(packages)):
            if cancel and cancel():raise TenyError('job.cancelled')
            package=packages[ident]
            if ident in BOOTSTRAPS or version(package['version'])<=version(self.installed.get(ident,'0.0.0')):continue
            cached=plan.get('prepared',{}).get(ident)
            if cached and cached['version']==package['version'] and os.path.isfile(cached['path']):prepared[ident]=cached;continue
            job_id='update-'+hashlib.sha256(json_bytes([plan['line'],ident,package['version']])).hexdigest()
            result=self.gateway('download',{'url':package['url'],'job_id':job_id,'purpose':'repository'})
            prepared[ident]=dict(package,path=result['path'],size=result['size'])
            if progress:progress(index+1,len(packages))
        return {'available':plan,'prepared':prepared}
    def accept_prepare(self,result):
        require(self.state['available']['packages']==result['available']['packages'],'update.stale_plan')
        self.state.pop('error',None)
        self.state['prepared']=result['prepared'];self.save();self.publish_plan()
    def publish_plan(self):
        require(self.state.get('available'),'update.check_required')
        data=self.state['available']['index'];prefix=self.line+'/'
        artifacts={prefix+'addons.xml':{'data':data,'mime':'application/xml'},
                   prefix+'addons.xml.md5':{'data':hashlib.md5(data.encode('utf8')).hexdigest(),'mime':'text/plain'},
                   prefix+'addons.xml.sha256':{'data':hashlib.sha256(data.encode('utf8')).hexdigest(),'mime':'text/plain'}}
        for ident,p in self.state['available']['packages'].items():
            name=prefix+ident+'/'+ident+'-'+p['version']+'.zip'
            prepared=(self.state.get('prepared') or {}).get(ident)
            ready=prepared and prepared['version']==p['version'] and os.path.isfile(prepared['path'])
            artifacts[name]={'path':prepared['path']} if ready else {'url':p['url']}
            if self.line=='modern':
                if ready:
                    path=prepared['path'];stat=os.stat(path);signature=(stat.st_size,stat.st_mtime,getattr(stat,'st_ino',None))
                    cached=self._digests.get(path)
                    if not cached or cached[0]!=signature:
                        digest=hashlib.sha256()
                        with open(path,'rb') as stream:
                            while True:
                                block=stream.read(1024*1024)
                                if not block:break
                                digest.update(block)
                        cached=(signature,digest.hexdigest());self._digests[path]=cached
                    artifacts[name+'.sha256']={'data':cached[1],'mime':'text/plain'}
                else:artifacts[name+'.sha256']={'url':p['url']+'.sha256','mime':'text/plain'}
        # Gateway merges this line atomically; other compatible install entries remain available.
        if self._published==artifacts:return True
        result=self.gateway('repository_plan_line',{'line':self.line,'artifacts':artifacts})
        self._published=artifacts;return result
