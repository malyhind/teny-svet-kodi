"""Public commands exercise catalogue -> open/save -> restart/offline -> deletion."""
from __future__ import absolute_import,division,unicode_literals
import contextlib
import os,sys,json,zipfile,tempfile,shutil,time,unittest,threading,types
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)));sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
from teny.service import Actor
from teny.gateway import save_private
from teny.offers import normalize,DATASETS
from teny.acquire import Acquirer
from teny.image import Image
from teny.errors import TenyError
from teny.ready import Ready
from teny.storage import Root
from teny.compat import open_vfs
from teny.audio import Pcm
from test_acquire import MemoryFetcher

class LoadingContract(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.mkdtemp(prefix='teny-loading-');self.profile=os.path.join(self.temp,'profile');self.module=os.path.join(self.temp,'module');os.makedirs(os.path.join(self.module,'resources'));os.makedirs(self.profile)
  shutil.copy2(os.path.join(ROOT,'docs/spec/contracts/profile-schema.sql'),os.path.join(self.module,'resources/profile-schema.sql'));save_private(os.path.join(self.profile,'network.json'),{'online':False,'public_base':'https://site.test'})
  self.fetch=MemoryFetcher();self.actor=None;self.start()
 def start(self):
  self.actor=Actor(self.module,self.profile,fetcher_factory=lambda scope:self.fetch).start();self.assertTrue(self.actor.ready.wait(2));self.actor.call('health')
 def stop(self):
  if self.actor:self.actor.call('shutdown');self.actor.thread.join(3);self.assertFalse(self.actor.thread.is_alive());self.actor=None
 def tearDown(self):self.stop();shutil.rmtree(self.temp)
 def wait(self,predicate):
  deadline=time.time()+4
  while time.time()<deadline:
   value=self.actor.call('snapshot')
   if predicate(value):return value
   time.sleep(.01)
  self.fail('Actor result: '+repr(value))
 def job(self,ident):
  value=self.wait(lambda s:any(j['id']==ident and j['state'] in ('ready','failed','cancelled') for j in s['jobs']));return next(j for j in value['jobs'] if j['id']==ident)
 def package(self,kind,ident='show',version='1',bank=()):
  path=os.path.join(self.temp,ident+'-'+version+'.zip');png=Image.solid(2,2).png_bytes()
  m={'schema':{'theatre':'teny-theatre-2-draft','hands':'teny-hands-2','figure':'teny-hands-figure-1'}[kind],'standard_version':'1.0.0' if kind=='figure' else '2.0.0' if kind=='hands' else '0.2.0','id':ident,'version':version,'title':ident,'language':'ru'}
  files={}
  if kind=='figure':m['poses']=[{'id':'one','shadow':'frame.png','hands':'frame.png'}];files['frame.png']=png
  else:
   m.update(scene='scene.json',timeline='timeline.json',script_revision='script1');files['scene.json']=json.dumps({'width':2,'height':2,'nodes':[]}).encode();files['timeline.json']=json.dumps({'episodes':[{'id':'unit1','action_ms':100,'duration_ms':200,'initial':[]}]}).encode()
   if kind=='hands':m['kind']='show'
  if bank:m['bank']=list(bank)
  with zipfile.ZipFile(path,'w') as z:
   z.writestr('manifest.json',json.dumps(m))
   for name,raw in files.items():z.writestr(name,raw)
  dataset={'theatre':'theatre','hands':'hands','figure':'bank'}[kind];row=dict(m,download_url='/'+ident+'-'+version+'.zip',package_url='/'+ident+'-'+version+'.zip',size_bytes=os.path.getsize(path));item=normalize(dataset,row,'https://site.test','public');self.fetch.files[item['download_url']]=path;self.offer(item);return item,path
 def offer(self,item):
  path=os.path.join(self.actor.offers.folder,item['catalog_dataset']+'.json')
  old=[]
  if os.path.isfile(path):
   with open(path) as f:old=json.load(f)['items']
  save_private(path,{'scope_id':'public','items':[i for i in old if (i['id'],i['version'])!=(item['id'],item['version'])]+[item]})
 def voice(self,item):
  path=os.path.join(self.temp,'voice.zip');base={'package_id':item['id'],'script_revision':item['script_revision'],'language':'ru'}
  m={'schema':'teny-theatre-voice-1-draft','standard_version':'0.2.0','id':'narrator','version':'1','base':base,'audio':'audio.json'}
  a={'resources':[{'id':'clip','kind':'file','path':'clip.wav','duration_ms':100}], 'voices':[{'id':'ru','language':'ru','cues':[{'id':'cue','episode_id':'unit1','resource_id':'clip','at_ms':0,'required':True}]}]}
  import io,wave
  output=io.BytesIO()
  with contextlib.closing(wave.open(output,'wb')) as wav:wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(48000);wav.writeframes(b'\0'*9600)
  with zipfile.ZipFile(path,'w') as z:
   z.writestr('manifest.json',json.dumps(m));z.writestr('audio.json',json.dumps(a));z.writestr('clip.wav',output.getvalue())
  voice=dict(m,download_url='https://site.test/voice.zip',size_bytes=os.path.getsize(path));self.fetch.files[voice['download_url']]=path;item['voice_packs']=[voice];self.offer(item);return voice
 def film(self,kind):
  path=os.path.join(self.temp,kind+'.cbz');m={'format':'teny-film-1','content_kind':kind,'id':kind,'title':kind,'frames':['one.png']}
  with zipfile.ZipFile(path,'w') as z:z.writestr('film.json',json.dumps(m));z.writestr('one.png',Image.solid(2,2).png_bytes())
  item={'id':kind,'kind':kind,'download_url':'https://site.test/'+kind+'.cbz','size_bytes':os.path.getsize(path),'version':None};self.fetch.files[item['download_url']]=path;return item
 def test_every_section_downloads_reopens_after_restart_offline_and_deletes_owned_copy(self):
  saved=[]
  for item in (self.film('film'),self.film('slides'),self.package('theatre')[0],self.package('hands','hands')[0],self.package('figure','bird')[0]):
   ident=self.actor.call('download',{'item':item})['job_id'];job=self.job(ident);self.assertEqual(job['state'],'ready',job);saved.append((item,job))
  self.stop();self.fetch.online=False;calls=list(self.fetch.calls);self.start()
  for item,job in saved:
   copies=self.actor.call('copies',{'content_key':job['content_key']});copy=next(i for i in copies if i.get('copy_id')==job['copy_id']);self.assertEqual(copy['state'],'ready')
   self.actor.call('open',{'item':copy,'resume':False});state=self.wait(lambda s:s.get('frame') and self.actor.prepared and self.actor.session.resources_ready);self.assertNotEqual(state['phase'],'error',state)
   self.actor.call('command',{'command':'close'});result=self.actor.call('storage.delete',{'content_key':job['content_key'],'copy_id':job['copy_id']});self.assertEqual(self.job(result['job_id'])['state'],'ready');self.assertFalse(any(c.get('copy_id') for c in self.actor.call('copies',{'content_key':job['content_key']})))
  self.assertEqual(self.fetch.calls,calls)
 def test_interrupted_download_retries_checked_assets_without_committing_partial_copy(self):
  item,path=self.package('hands','lesson',bank=[{'figure_id':'bird','version':'1'}]);bird,birdpath=self.package('figure','bird')
  save_private(os.path.join(self.actor.offers.folder,'bank.json'),{'scope_id':'public','items':[bird]});self.fetch.files.pop(bird['download_url'])
  result=self.actor.call('download',{'item':item});job=self.job(result['job_id']);self.assertEqual(job['state'],'failed',job);self.assertIn('staging_bundle',job['plan']);self.assertFalse(any(i.get('copy_id') for i in self.actor.call('catalog.query',{'kind':'hands'})['items']))
  self.stop();self.fetch.files[bird['download_url']]=birdpath;calls=len([u for u in self.fetch.calls if u==item['download_url']]);self.start();retry=self.actor.call('job.retry',{'job_id':job['id']});job=self.job(retry['job_id']);self.assertEqual(job['state'],'ready',job);self.assertEqual(len([u for u in self.fetch.calls if u==item['download_url']]),calls)
  self.fetch.online=False;self.actor.call('open',{'content_key':job['content_key'],'copy_id':job['copy_id'],'resume':False});self.wait(lambda s:self.actor.prepared and self.actor.session.resources_ready);self.assertIn('bird',self.actor.prepared.figures)
 def test_cache_clear_preserves_favorites_and_current_copy(self):
  items=[self.package('theatre',ident)[0] for ident in ('a','b','c')];copies=[]
  for item in items:
   self.actor.call('open',{'item':item,'resume':False});state=self.wait(lambda s:self.actor.prepared and self.actor.session.resources_ready);copies.append(dict(state['current']))
  self.actor.call('favorites.toggle',{'content_key':copies[0]['content_key']});jobs=self.actor.call('storage.clear_temp')['jobs'];self.assertEqual(len(jobs),1);self.assertEqual(self.job(jobs[0])['state'],'ready')
  for index in (0,2):self.assertTrue(self.actor.call('copies',{'content_key':copies[index]['content_key']}))
  self.assertFalse(any(c.get('copy_id') for c in self.actor.call('copies',{'content_key':copies[1]['content_key']})))
 def test_failed_replacement_and_cancel_do_not_replace_a_saved_generation(self):
  item,path=self.package('theatre');first=self.job(self.actor.call('download',{'item':item})['job_id']);self.assertEqual(first['state'],'ready')
  # Identical declared identity with other bytes is rejected before registration.
  with zipfile.ZipFile(path,'a') as z:z.writestr('unrelated.txt',b'changed')
  item['size_bytes']=os.path.getsize(path);self.offer(item);direct=dict(item);direct.pop('content_key');direct.pop('revision_key');direct['catalogued']=False;failed=self.job(self.actor.call('download',{'item':direct})['job_id']);self.assertEqual(failed['state'],'failed');self.assertEqual(failed['error']['code'],'format.immutable_release_conflict')
  self.assertEqual([c['copy_id'] for c in self.actor.call('copies',{'content_key':first['content_key']}) if c.get('copy_id')],[first['copy_id']])
 def test_offline_open_retains_selected_saved_voice_even_if_catalogue_has_gone(self):
  item,path=self.package('theatre');voice=self.voice(item)
  self.actor.call('voice.choose',{'item':item,'voice':{'id':voice['id'],'version':'1','source':'prepared','track_id':'ru'}})
  job=self.job(self.actor.call('download',{'item':item})['job_id']);self.assertEqual(job['state'],'ready',job)
  self.stop();self.fetch.online=False;self.start();os.unlink(os.path.join(self.actor.offers.folder,'theatre.json'))
  self.actor.call('open',{'content_key':job['content_key'],'copy_id':job['copy_id'],'resume':False});self.wait(lambda s:self.actor.prepared and self.actor.session.resources_ready)
  self.assertEqual(self.actor.prepared.bundle.index['voices'][0]['id'],voice['id']);self.assertTrue(self.actor.prepared.bundle.index['voices'][0]['package']);self.assertGreater(self.actor.plan.required_end,0)
 def test_cancelled_background_download_does_not_change_active_viewer(self):
  current,_=self.package('theatre','current');self.actor.call('open',{'item':current,'resume':False});before=self.wait(lambda s:self.actor.prepared and self.actor.session.resources_ready)
  entered=threading.Event();release=threading.Event();original=self.fetch.download
  def slow(url,cancel=None,*args,**kwargs):
   if '/slow-' in url:
    entered.set()
    while not release.wait(.01):
     if cancel and cancel():raise TenyError('job.cancelled')
   return original(url,cancel,*args,**kwargs)
  self.fetch.download=slow;item,_=self.package('theatre','slow');ident=self.actor.call('download',{'item':item})['job_id'];self.assertTrue(entered.wait(1));self.actor.call('job.cancel',{'job_id':ident});self.assertEqual(self.job(ident)['state'],'cancelled');release.set();after=self.actor.call('snapshot');self.assertEqual(before['session_id'],after['session_id']);self.assertEqual(before['index'],after['index']);self.assertEqual(before['current']['copy_id'],after['current']['copy_id'])
 def test_favorite_can_be_added_before_remote_work_is_downloaded(self):
  item,_=self.package('theatre');self.assertTrue(self.actor.call('favorites.toggle',{'content_key':item['content_key']}));self.assertFalse(self.actor.call('favorites.toggle',{'content_key':item['content_key']}));self.assertFalse(any(c.get('copy_id') for c in self.actor.call('copies',{'content_key':item['content_key']})))
 def test_home_catalogue_filename_is_portable_and_does_not_reuse_public_snapshot(self):
  from teny.catalog import scope_file
  scope='scope1:some-home-hash';self.assertNotIn(':',scope_file(scope));self.assertNotEqual(scope_file(scope),scope_file('public'));self.assertNotEqual(scope_file(scope),scope_file(scope+'2'))
 def test_cache_clear_retains_ready_selected_voice_and_budget_cannot_shrink_below_saved_data(self):
  item,_=self.package('theatre');voice=self.voice(item);self.actor.call('voice.choose',{'item':item,'voice':{'id':voice['id'],'version':'1','source':'prepared','track_id':'ru'}})
  self.actor.call('open',{'item':item,'resume':False});self.wait(lambda s:self.actor.prepared and self.actor.session.resources_ready);self.actor.call('command',{'command':'close'});self.assertEqual(self.actor.call('storage.clear_temp')['jobs'],[])
  job=self.job(self.actor.call('download',{'item':item})['job_id']);self.assertEqual(job['state'],'ready',job)
  with self.assertRaises(TenyError) as error:self.actor.call('settings.set',{'key':'saved_budget','value':0})
  self.assertEqual(error.exception.code,'storage.protected_quota');self.assertGreater(self.actor.call('settings.get')['values']['saved_budget'],0)

class VfsContract(unittest.TestCase):
 def test_documented_kodi17_readbytes_zero_write_bool_and_nonatomic_directory_operations(self):
  temp=tempfile.mkdtemp();previous=sys.modules.get('xbmcvfs');calls=[]
  def local(path):return os.path.join(temp,path.split('://',1)[1])
  class File(object):
   def __init__(self,path,mode='r'):self.f=open(local(path),'wb' if mode=='w' else 'rb')
   def readBytes(self,count=0):calls.append(count);selfcheck=count>=0;assert selfcheck;return bytearray(self.f.read(-1 if count==0 else count))
   def write(self,data):self.f.write(data);return True
   def close(self):self.f.close()
   def seek(self,*args):return self.f.seek(*args)
  def mkdirs(path):
   target=local(path)
   if not os.path.isdir(target):os.makedirs(target)
   return True
  fake=types.ModuleType('xbmcvfs');fake.File=File;fake.exists=lambda p:os.path.exists(local(p));fake.mkdirs=mkdirs;fake.delete=lambda p:(os.unlink(local(p)) or True);fake.rmdir=lambda p:(os.rmdir(local(p)) or True)
  def listing(p):
   entries=os.listdir(local(p));return ([n for n in entries if os.path.isdir(os.path.join(local(p),n))],[n for n in entries if os.path.isfile(os.path.join(local(p),n))])
  fake.listdir=listing;sys.modules['xbmcvfs']=fake
  try:
   root=Root('smb://share',create=True);root.probe();source=os.path.join(temp,'source')
   with open(source,'wb') as f:f.write(b'a'*300000)
   root.copy_in(source,'saved/test/asset');target=os.path.join(temp,'hydrated');root.copy_out('saved/test/asset',target)
   with open(target,'rb') as f:self.assertEqual(f.read(),b'a'*300000)
   root.remove_tree('saved/test');self.assertIn(0,calls);self.assertNotIn(-1,calls)
   image=os.path.join(temp,'frame.png');Image.solid(2,2).save(image);fetch=MemoryFetcher();acquire=Acquirer(temp,fetch);b=acquire.create({'path':image},{'uri':root.uri,'root_id':root.id},'save');b.keep();fetch.online=False;again=acquire.reopen(b.descriptor());self.assertTrue(again.index['complete']);self.assertTrue(os.path.isfile(again.local(again.index['source_name'])));root.remove_tree(b.relative)
  finally:
   if previous is None:sys.modules.pop('xbmcvfs',None)
   else:sys.modules['xbmcvfs']=previous
   shutil.rmtree(temp)
if __name__=='__main__':unittest.main()
