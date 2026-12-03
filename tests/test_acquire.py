from __future__ import absolute_import,division,unicode_literals
import os,sys,tempfile,shutil,json,zipfile,unittest,threading
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)));sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
from teny.acquire import Acquirer,verify_package
from teny.sources import resolve,site_package,remote_url,binding
from teny.compat import integer_types,text_type
from teny.bundles import Bundle,BundleRegistry
from teny.offers import Offers,normalize,DATASETS
from teny.storage import Root
from teny.image import Image
from teny.errors import TenyError
from teny.database import Database
class MemoryFetcher(object):
 def __init__(self,files=None,scope='public'):self.files=files or {};self.scope=scope;self.calls=[];self.online=True
 def download(self,url,cancel=None,progress=None,headers=None,byte_range=None,priority=0,expected_size=None):
  self.calls.append(url)
  if not self.online:raise TenyError('transport.offline')
  if cancel and cancel():raise TenyError('job.cancelled')
  if url not in self.files:raise TenyError('transport.http',detail={'status':404})
  path=self.files[url];size=os.path.getsize(path)
  if expected_size is not None and size!=expected_size:raise TenyError('transport.size_mismatch')
  if progress:progress(size,size)
  return {'id':url,'path':path,'size':size,'http_status':200,'headers':{}}
 def discard(self,value):pass
 def prefix(self,url,count,cancel=None,headers=None):
  value=self.download(url,cancel,headers=headers)
  with open(value['path'],'rb') as f:return f.read(count)
 def bytes(self,url,cancel=None,progress=None,headers=None,**kwargs):
  value=self.download(url,cancel,progress,headers)
  with open(value['path'],'rb') as f:raw=f.read()
  return raw,{'status':200,'headers':{'content-type':'text/html; charset=utf-8'}}
 def json(self,url,cancel=None,headers=None):
  raw,info=self.bytes(url,cancel,headers=headers);return dict(info,value=json.loads(raw.decode('utf8')))
class AcquisitionContract(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.mkdtemp(prefix='teny-acquire-');self.root=Root(os.path.join(self.temp,'saved'),create=True);self.fetch=MemoryFetcher();self.acq=Acquirer(self.temp,self.fetch,base='https://site.test');self.spec={'uri':self.root.uri,'root_id':self.root.id}
 def tearDown(self):shutil.rmtree(self.temp)
 def file(self,name,data):
  path=os.path.join(self.temp,name)
  with open(path,'wb') as f:f.write(data)
  return path
 def archive(self,frames=2,revision=1,edition='e',copy='su:1',sequence='seq'):
  metadata={'format':'teny-film-1','content_kind':'film','title':'Real order','revision':revision,'edition_id':edition,'copy_key':copy,'voice_base':{'edition_id':edition,'copy_key':copy,'sequence_id':sequence,'frame_count':frames},'frames':['frames/%d.png'%i for i in range(frames)]}
  path=os.path.join(self.temp,'film-'+str(revision)+'.cbz')
  with zipfile.ZipFile(path,'w') as z:
   z.writestr('film.json',json.dumps(metadata));
   for i,name in enumerate(metadata['frames']):z.writestr(name,Image.solid(2,2,(i*70,0,0,255)).png_bytes())
  return path,metadata
 def item(self,path,frames=2):
  return {'catalogued':True,'kind':'film','source':'su','id':'1','edition_id':'e','copy_key':'su:1','url':'https://source.test/film','title':'Film','playback':{'frames':['https://source.test/%d.png'%i for i in range(frames)],'voice_base':{'edition_id':'e','copy_key':'su:1','sequence_id':'seq','frame_count':frames},'site_media':{'package':'/films/packs/exact.cbz','revision':1,'size_bytes':os.path.getsize(path)}}}
 def test_healthy_original_fetches_only_current_frame_and_never_the_reserve(self):
  package,m=self.archive();item=self.item(package)
  self.fetch.files.update({'https://source.test/0.png':self.file('zero.png',Image.solid(2,2).png_bytes()),'https://site.test/films/packs/exact.cbz':package})
  b=self.acq.create(item,self.spec)
  try:
   self.assertEqual(b.index['source_type'],'original');self.assertFalse(b.index['complete']);self.assertEqual(self.fetch.calls,['https://source.test/0.png']);self.assertTrue(self.acq.frame(b,0).endswith('.png'))
  finally:b.close()
 def test_late_missing_frame_switches_to_same_copy_without_changing_position(self):
  package,m=self.archive();self.fetch.files={'https://source.test/0.png':self.file('zero.png',Image.solid(2,2).png_bytes()),'https://site.test/films/packs/exact.cbz':package};b=self.acq.create(self.item(package),self.spec)
  try:
   ck,rk=b.index['content_key'],b.index['revision_key'];path=self.acq.frame(b,1)
   self.assertTrue(os.path.isfile(path));self.assertEqual(b.index['source_type'],'package');self.assertEqual((ck,rk),(b.index['content_key'],b.index['revision_key']))
   self.acq.complete(b);self.assertTrue(b.index['complete'])
  finally:b.close()
 def test_download_and_reopen_all_frames_with_network_forbidden(self):
  package,m=self.archive();self.fetch.files={'https://source.test/%d.png'%i:self.file('f%d.png'%i,Image.solid(2,2).png_bytes()) for i in range(2)};b=self.acq.create(self.item(package),self.spec,'save');b.keep();receipt=b.descriptor();self.fetch.online=False;calls=list(self.fetch.calls)
  again=self.acq.reopen(receipt)
  for i in range(2):self.assertTrue(os.path.isfile(self.acq.frame(again,i)))
  self.assertEqual(calls,self.fetch.calls);self.assertTrue(again.index['complete'])
 def test_wrong_copy_and_revision_reserve_are_never_committed(self):
  package,m=self.archive(copy='su:another');self.fetch.files={'https://site.test/films/packs/exact.cbz':package}
  with self.assertRaises(TenyError) as e:self.acq.create(self.item(package),self.spec,'save')
  self.assertEqual(e.exception.code,'format.wrong_copy');self.assertFalse(os.listdir(os.path.join(self.root.uri,'saved')))
 def test_cancel_retains_previously_saved_generation(self):
  package,m=self.archive();self.fetch.files={'https://source.test/%d.png'%i:self.file('f%d.png'%i,Image.solid(2,2).png_bytes()) for i in range(2)};b=self.acq.create(self.item(package),self.spec,'save');b.keep()
  with self.assertRaises(TenyError):self.acq.create(self.item(package),self.spec,'save',cancel=lambda:True)
  self.assertTrue(os.path.isfile(self.root.path(b.relative+'/bundle.json')))
 def test_changed_volume_is_not_assigned_the_old_root_identity(self):
  os.unlink(self.root.path('.teny-root.json'))
  with self.assertRaises(TenyError) as e:self.acq.create({'download_url':'https://x.test/a','id':'x','version':'1'},self.spec,'save')
  self.assertEqual(e.exception.code,'storage.disconnected');self.assertFalse(os.path.exists(self.root.path('.teny-root.json')))
 def test_late_wrong_reserve_preserves_original_cached_frame_and_identity(self):
  package,m=self.archive(copy='su:other');self.fetch.files={'https://source.test/0.png':self.file('zero.png',Image.solid(2,2).png_bytes()),'https://site.test/films/packs/exact.cbz':package};b=self.acq.create(self.item(package),self.spec);before=(b.index['content_key'],b.index['revision_key']);first=self.acq.frame(b,0)
  try:
   with self.assertRaises(TenyError) as e:self.acq.frame(b,1)
   self.assertEqual(e.exception.code,'format.wrong_copy');self.assertEqual(b.index['source_type'],'original');self.assertEqual(before,(b.index['content_key'],b.index['revision_key']));self.assertEqual(self.acq.frame(b,0),first);self.assertNotIn('source.package',b.index['assets'])
  finally:b.close()
 def test_exact_declared_original_sources_use_one_resolver_without_source_specific_storage(self):
  package,m=self.archive();original=self.item(package);original['playback'].pop('site_media')
  for source in ('su','gff','rgdb'):
   item=dict(original,source=source);self.fetch.files={'https://source.test/%d.png'%i:self.file(source+str(i)+'.png',Image.solid(2,2).png_bytes()) for i in range(2)}
   b=self.acq.create(item,self.spec,'save');b.keep();receipt=b.descriptor();self.fetch.online=False
   try:self.assertTrue(self.acq.reopen(receipt).index['complete'])
   finally:self.fetch.online=True
 def test_site_reserve_rejects_encoded_traversal(self):
  with self.assertRaises(TenyError):site_package({'playback':{'site_media':{'package':'/films/packs/%2e%2e/x.cbz','size_bytes':1,'revision':1}}},'https://site.test')
 def test_parser_byte_urls_are_normalized_without_relaxing_url_validation(self):
  self.assertEqual(remote_url(b'frames/1.png',b'https://source.test/film/'),'https://source.test/film/frames/1.png')
  self.assertIsInstance(remote_url(b'https://source.test/1.png'),text_type)
  for invalid in (b'\xff',b'file:///tmp/frame.png',b'https://user:pass@source.test/a',1,True):
   with self.assertRaises(TenyError):remote_url(invalid)
 def test_local_image_identity_and_saved_reopen_are_the_same_without_a_network_source(self):
  path=self.file('local.png',Image.solid(2,2).png_bytes());opened=self.acq.create({'path':path},self.spec)
  keys=(opened.index['content_key'],opened.index['revision_key']);opened.close()
  saved=self.acq.create({'path':path},self.spec,'save');saved.keep();receipt=saved.descriptor()
  self.assertEqual((saved.index['content_key'],saved.index['revision_key']),keys);self.fetch.online=False
  reopened=self.acq.reopen(receipt)
  try:
   self.assertEqual((reopened.index['content_key'],reopened.index['revision_key']),keys)
   self.assertTrue(reopened.index['complete']);self.assertTrue(os.path.isfile(reopened.local(reopened.index['source_name'])))
   self.assertEqual(self.fetch.calls,[])
  finally:reopened.close()
 def test_integer_metadata_accepts_legacy_long_and_rejects_non_integer_values(self):
  integer=integer_types[-1];size=integer(5)*1024*1024*1024
  media={'package':'/films/packs/exact.cbz','size_bytes':size,'revision':integer(2)}
  self.assertEqual(site_package({'playback':{'site_media':media}},'https://site.test')['size_bytes'],size)
  voice={'edition_id':'e','copy_key':'c','sequence_id':'s','frame_count':integer(2)}
  self.assertEqual(binding(voice)['frame_count'],2)
  for invalid in (True,False,0,-1,1.5,'1',None):
   for field in ('size_bytes','revision'):
    with self.assertRaises(TenyError):site_package({'playback':{'site_media':dict(media,**{field:invalid})}},'https://site.test')
   with self.assertRaises(TenyError):binding(dict(voice,frame_count=invalid))
if __name__=='__main__':unittest.main()
