"""Released bundled archives must retain their file locator through the catalogue."""
from __future__ import absolute_import,division,unicode_literals
import json,os,shutil,sys,tempfile,time,unittest,zipfile
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)));sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
from teny.gateway import save_private
from teny.identity import package_key,package_revision
from teny.service import Actor
from teny.errors import TenyError

class OfflineFetcher(object):
 def __init__(self):self.scope='public';self.calls=[]
 def download(self,url,*args,**kwargs):
  self.calls.append(url);raise TenyError('transport.offline')
 bytes=download
 json=download

class BundledFileLifecycle(unittest.TestCase):
 def start(self):
  self.actor=Actor(self.module,self.profile,fetcher_factory=lambda scope:self.fetch).start();self.assertTrue(self.actor.ready.wait(2));self.actor.call('health')
 def stop(self):
  if self.actor:self.actor.call('shutdown');self.actor.thread.join(3);self.assertFalse(self.actor.thread.is_alive());self.actor=None
 def tearDown(self):self.stop();shutil.rmtree(self.temp)
 def job(self,ident):
  state=self.wait(lambda s:any(j['id']==ident and j['state'] in ('ready','failed','cancelled') for j in s['jobs']))
  return next(j for j in state['jobs'] if j['id']==ident)
 def setUp(self):
  self.temp=tempfile.mkdtemp(prefix='teny-real-bundled-');self.profile=os.path.join(self.temp,'profile');self.module=os.path.join(self.temp,'module');self.actor=None
  os.makedirs(self.profile);resources=os.path.join(self.module,'resources')
  shutil.copytree(os.path.join(ROOT,'addons/script.module.teny.codecs/resources'),resources)
  shutil.copy2(os.path.join(ROOT,'docs/spec/contracts/profile-schema.sql'),os.path.join(resources,'profile-schema.sql'))
  shutil.copytree(os.path.join(ROOT,'source-data/bundled'),os.path.join(resources,'bundled'))
  with open(os.path.join(ROOT,'docs/spec/bundled-content-lock.json')) as stream:entries=json.load(stream)['entries']
  index=[]
  for entry in entries:
   with zipfile.ZipFile(os.path.join(resources,'bundled',entry['install_path'])) as package:meta=json.loads(package.read('manifest.json').decode('utf8'))
   kind='figure' if entry['kind']=='figure' else 'theatre' if entry['kind']=='theatre' else 'hands'
   item=dict(meta,kind=kind,title=meta.get('title') or meta.get('titles',{}).get('ru') or meta['id'],content_key=package_key(meta['schema'],'teny',meta['id']),revision_key=package_revision(meta),path=entry['install_path'],size_bytes=entry['size_bytes'])
   if kind=='hands':item['hands_kind']=meta['kind']
   index.append(item)
  save_private(os.path.join(resources,'bundled/index.json'),{'schema':1,'items':index})
  save_private(os.path.join(self.profile,'network.json'),{'online':False,'public_base':'https://site.test'})
  self.fetch=OfflineFetcher();self.start()
 def wait(self,predicate):
  deadline=time.time()+30
  while time.time()<deadline:
   value=self.actor.call('snapshot')
   if value.get('error'):self.fail(repr((value['error'],{k:v for k,v in value.get('current',{}).items() if k in ('path','uri','managed_uri','bundle','ownership','copy_id')})))
   if predicate(value):return value
   time.sleep(.02)
  self.fail('State: '+repr({k:value.get(k) for k in ('phase','error','jobs')}))
 def test_real_bundled_file_opens_saves_restarts_offline_and_survives_owned_deletion(self):
  item=next(i for i in self.actor.call('catalog.query',{'kind':'theatre'})['items'] if i['id']=='repka')
  reference={'content_key':item['content_key'],'catalogued':True,'general_card':True}
  self.actor.call('open',{'item':reference,'resume':False})
  state=self.wait(lambda s:s.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
  original=state['current']['path'];self.assertTrue(os.path.isfile(original));self.assertFalse(original.endswith('/source.package'))
  self.actor.call('command',{'command':'close'})
  job=self.job(self.actor.call('download',{'item':reference})['job_id']);self.assertEqual(job['state'],'ready',job)
  self.stop();self.start()
  saved=next(i for i in self.actor.call('copies',{'content_key':item['content_key']}) if i.get('copy_id')==job['copy_id'])
  self.actor.call('open',{'item':saved,'resume':True});self.wait(lambda s:s.get('frame') and self.actor.session.resources_ready)
  self.actor.call('command',{'command':'close'})
  self.assertEqual(self.job(self.actor.call('storage.delete',{'content_key':item['content_key'],'copy_id':job['copy_id']})['job_id'])['state'],'ready')
  self.assertTrue(os.path.isfile(original));preparing=self.actor.call('open',{'item':reference,'resume':False});self.assertIsNone(preparing.get('frame'));self.wait(lambda s:s.get('frame') and self.actor.session.resources_ready)
  self.assertEqual(self.fetch.calls,[])

if __name__=='__main__':unittest.main()
