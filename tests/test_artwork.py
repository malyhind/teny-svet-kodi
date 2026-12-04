import io,json,os,shutil,sys,tempfile,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.artwork import Artwork,image_type
from teny.image import Image
from teny.gateway import save_private
from teny.errors import TenyError
from teny.storage import Root as StoreRoot
from teny.bundles import SCHEMA

class Fetcher:
    def __init__(self,assets=None):self.assets=assets or {};self.calls=[];self.discarded=[];self.before=None;self.headers={}
    def download(self,url,**kwargs):
        self.calls.append((url,kwargs.get('priority')))
        if self.before:self.before()
        if kwargs['cancel']():raise TenyError('job.cancelled')
        if url not in self.assets:raise TenyError('transport.http')
        return {'id':str(len(self.calls)),'path':self.assets[url],'http_status':200,'headers':self.headers.get(url,{})}
    def discard(self,value):self.discarded.append(value['id'])

class ArtworkContract(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.mkdtemp(prefix='teny-artwork-');self.profile=os.path.join(self.temp,'profile');os.makedirs(self.profile)
        self.image=os.path.join(self.temp,'image.png');Image.solid(7,5,(30,100,190,255)).save(self.image)
        self.context={'focus':None,'active':None};self.fetcher=Fetcher();self.calls=[]
        self.manager=Artwork(self.profile,self.fetcher,context=lambda:(self.context['focus'],self.context['active']))
        save_private(os.path.join(self.profile,'domain.json'),{'port':19231,'token':'test-capability'})
    def tearDown(self):self.manager.close();shutil.rmtree(self.temp)
    def item(self,**kwargs):return dict({'content_key':'work','revision_key':'v1','kind':'film','cover':'/covers/work.jpg','cover_stamp':'one','thumb':'https://archive.test/thumb.png'},**kwargs)
    def plan(self,item=None):
        value=self.manager.decorate([item or self.item()])[0]['artwork'];self.context.update(focus=value['key'],active={value['key']});return value
    def test_prepared_then_original_then_persistent_cache_and_offline_restart(self):
        self.fetcher.assets['https://archive.test/thumb.png']=self.image;p=self.plan();path,mime=self.manager.obtain(p['key'])
        self.assertEqual(mime,'image/png');self.assertEqual(Path(path).read_bytes(),Path(self.image).read_bytes())
        self.assertEqual(self.fetcher.calls,[('https://tenireel.ru/covers/work.jpg?v=one',1),('https://archive.test/thumb.png',1)])
        self.manager.close();self.manager=Artwork(self.profile,Fetcher())
        self.assertEqual(self.manager.obtain(p['key']),(path,mime));self.assertFalse(self.manager.fetcher.calls)
    def test_source_scope_and_one_cover_stamp_do_not_invalidate_other_covers(self):
        self.fetcher.assets['https://tenireel.ru/covers/work.jpg?v=one']=self.image
        first=self.plan();self.manager.obtain(first['key']);other=self.plan(self.item(content_key='other'));self.manager.obtain(other['key'])
        calls=len(self.fetcher.calls);new=self.plan(self.item(cover_stamp='two'));self.assertNotEqual(first['key'],new['key'])
        self.context['active']={other['key']};self.manager.obtain(other['key']);self.assertEqual(len(self.fetcher.calls),calls)
        self.manager.configure(self.fetcher,'home:elsewhere','https://tenireel.ru')
        with self.assertRaises(TenyError):self.manager.obtain(other['key'])
        self.assertNotEqual(other['key'],self.plan(self.item(content_key='other'))['key'])
    def test_declared_package_cover_is_read_without_extracting_unrelated_files(self):
        path=os.path.join(self.temp,'theatre.teny')
        with zipfile.ZipFile(path,'w') as archive:
            archive.write(self.image,'art/cover.png');archive.writestr('other/unused.bin',b'not-image')
        p=self.plan(self.item(path=path,cover='art/cover.png',thumb=''))
        target,_=self.manager.obtain(p['key']);self.assertEqual(Path(target).read_bytes(),Path(self.image).read_bytes());self.assertFalse(self.fetcher.calls)
        self.assertFalse(os.path.exists(os.path.join(self.profile,'cache','prepared')));self.assertTrue(os.path.isfile(path))
    def test_saved_bundle_uses_its_selected_root_offline_and_cache_survives_temp_cleanup(self):
        root=StoreRoot(os.path.join(self.temp,'selected-storage'),create=True);relative='saved/owned';root.mkdir(relative)
        raw=Path(self.image).read_bytes();import hashlib
        root.write(relative+'/frames/000000',raw)
        index={'schema':SCHEMA,'root_id':root.id,'relative':relative,'assets':{'frames/000000':{'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}},'metadata':{}}
        root.write(relative+'/bundle.json',json.dumps(index).encode())
        p=self.plan(self.item(cover='',thumb='',bundle={'uri':root.uri,'root_id':root.id,'relative':relative}))
        target,_=self.manager.obtain(p['key']);self.assertEqual(Path(target).read_bytes(),raw);self.assertFalse(self.fetcher.calls)
        shutil.rmtree(root.uri);self.assertEqual(self.manager.obtain(p['key'])[0],target)
    def test_invalid_prepared_body_falls_back_and_never_becomes_a_cached_cover(self):
        bad=os.path.join(self.temp,'bad');Path(bad).write_bytes(b'<html>error</html>')
        self.fetcher.assets.update({'https://tenireel.ru/covers/work.jpg?v=one':bad,'https://archive.test/thumb.png':self.image})
        p=self.plan();path,_=self.manager.obtain(p['key']);self.assertEqual(image_type(path),'png');self.assertEqual(len(self.fetcher.discarded),2)
    def test_hal_thumbnail_follows_only_declared_bitstream_content_through_same_fetcher(self):
        metadata=os.path.join(self.temp,'thumbnail.json');url='https://archive.test/item/thumbnail';content='https://archive.test/bitstream/content'
        Path(metadata).write_text(json.dumps({'type':'bitstream','_links':{'content':{'href':'/bitstream/content'}}}))
        self.fetcher.assets.update({url:metadata,content:self.image});self.fetcher.headers[url]={'content-type':'application/hal+json;charset=UTF-8'}
        p=self.plan(self.item(cover='',thumb=url));path,_=self.manager.obtain(p['key'])
        self.assertEqual(image_type(path),'png');self.assertEqual(self.fetcher.calls,[(url,1),(content,1)]);self.assertEqual(len(self.fetcher.discarded),2)
    def test_hal_cycle_and_nonimage_content_never_publish_metadata_as_art(self):
        metadata=os.path.join(self.temp,'thumbnail.json');url='https://archive.test/item/thumbnail'
        Path(metadata).write_text(json.dumps({'type':'bitstream','_links':{'content':{'href':url}}}))
        self.fetcher.assets[url]=metadata;self.fetcher.headers[url]={'content-type':'application/hal+json'}
        p=self.plan(self.item(cover='',thumb=url))
        with self.assertRaises(TenyError):self.manager.obtain(p['key'])
        self.assertEqual(len(self.fetcher.calls),1);self.assertFalse(os.path.isfile(self.manager._path(p['key'],'.json')))
        Path(metadata).write_text(json.dumps({'type':'bitstream','_links':{'content':{'href':'/wrong'}}}));self.fetcher.assets['https://archive.test/wrong']=metadata
        with self.assertRaises(TenyError):self.manager.obtain(p['key'])
        self.assertEqual(len(self.fetcher.calls),3);self.assertFalse(os.path.isfile(self.manager._path(p['key'],'.json')))
    def test_selected_foreground_and_native_requested_background_use_shared_transfer_lanes(self):
        self.fetcher.assets['https://archive.test/thumb.png']=self.image
        values=self.manager.decorate([self.item(content_key='one',cover=''),self.item(content_key='two',cover='')])
        keys=[v['artwork']['key'] for v in values];self.context.update(focus=keys[1],active=set(keys))
        self.manager.obtain(keys[0]);self.manager.obtain(keys[1]);self.assertEqual([p for u,p in self.fetcher.calls],[10,1])
    def test_superseded_view_cancels_and_cannot_publish_a_late_result(self):
        self.fetcher.assets['https://tenireel.ru/covers/work.jpg?v=one']=self.image;p=self.plan()
        self.fetcher.before=lambda:self.context.update(active=set())
        with self.assertRaises(TenyError):self.manager.obtain(p['key'])
        self.assertFalse(os.path.isfile(self.manager._path(p['key'],'.json')))
    def test_clear_cancels_old_write_and_preserves_packages_and_other_texture_owners(self):
        p=self.plan(self.item(path=self.image,cover='',thumb=''));self.manager.obtain(p['key'])
        own=p['url'];other='http://127.0.0.1:99/another-owner/'+self.manager.namespace
        def rpc(method,params):
            self.calls.append((method,params))
            if method=='Textures.GetTextures':self.assertEqual(params['properties'],['url'])
            return {'textures':[{'textureid':4,'url':own},{'textureid':5,'url':other}]} if method=='Textures.GetTextures' else 'OK'
        self.manager.rpc=rpc;self.manager.clear()
        self.assertTrue(os.path.isfile(self.image));self.assertEqual([v for m,v in self.calls if m=='Textures.RemoveTexture'],[{'textureid':4}])
        self.assertTrue(all(n.endswith('.plan.json') for n in os.listdir(self.manager.folder)))
        self.assertTrue(os.path.isfile(self.manager.obtain(p['key'])[0]))
        self.fetcher.assets['https://tenireel.ru/covers/work.jpg?v=one']=self.image;p=self.plan();self.fetcher.before=self.manager.clear
        with self.assertRaises(TenyError):self.manager.obtain(p['key'])
        self.assertFalse(os.path.isfile(self.manager._path(p['key'],'.json')))
    def test_unavailable_optional_art_is_neutral_and_one_bad_item_does_not_block_others(self):
        values=self.manager.decorate([self.item(cover={'bad':'shape'},poses=['bad'],bundle=[]),self.item(content_key='good',path=self.image,cover='',thumb='')])
        self.assertEqual(len(values),2);p=values[1]['artwork'];self.assertEqual(image_type(self.manager.obtain(p['key'])[0]),'png')
    def test_loose_cbz_and_mutable_local_image_use_specific_source_versions(self):
        path=os.path.join(self.temp,'plain.cbz')
        with zipfile.ZipFile(path,'w') as archive:archive.write(self.image,'01.png');archive.writestr('02.png',b'unreadable later frame')
        p=self.plan(self.item(path=path,cover='',thumb=''));self.assertEqual(image_type(self.manager.obtain(p['key'])[0]),'png')
        first=self.plan(self.item(path=self.image,cover='',thumb=''))['key'];Image.solid(9,8).save(self.image)
        second=self.plan(self.item(path=self.image,cover='',thumb=''))['key'];self.assertNotEqual(first,second)

if __name__=='__main__':unittest.main()
