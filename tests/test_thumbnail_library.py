"""Permanent cover contract: versions, separate storage, cancellation and VFS reads."""
import io,json,os,shutil,sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.artwork import Artwork
from teny.thumbnail_library import ThumbnailLibrary
from teny.image import Image
from teny.errors import TenyError
from teny.storage import Root as StoreRoot
from teny.gateway import serve_file,save_private
from teny.service import Actor
from teny.catalog import Catalog
from teny.database import Database,Preferences
from teny.policy import AccessPolicy

class Fetcher:
    def __init__(self,path):self.path=path;self.calls=[];self.status=200;self.headers={'etag':'cover-one'};self.discarded=[]
    def download(self,url,**kwargs):
        self.calls.append((url,kwargs));return {'path':self.path,'http_status':self.status,'headers':self.headers}
    def discard(self,value):self.discarded.append(value)

class LibraryContract(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name);self.profile=str(self.folder/'profile');os.makedirs(self.profile)
        self.image=str(self.folder/'image.png');Image.solid(9,7,(120,80,40,255)).save(self.image)
        self.fetcher=Fetcher(self.image);self.art=Artwork(self.profile,self.fetcher)
        self.library=ThumbnailLibrary(self.profile,self.fetcher,self.art);self.art.library=self.library
        save_private(os.path.join(self.profile,'domain.json'),{'port':19231,'token':'test-capability'})
    def tearDown(self):self.art.close();self.temp.cleanup()
    def item(self,**kwargs):return dict({'content_key':'work','revision_key':'v1','kind':'film','cover':'/covers/work.jpg','cover_stamp':'one'},**kwargs)
    def run_set(self,items=None,signature='catalog-one'):
        self.library.start(items or [self.item()],signature,'parent')
        while True:
            task=self.library.next_task()
            if not task:break
            self.library.accept(task,self.library.obtain(task,lambda:False))
        self.library.finish()
    def test_deduplicates_site_images_and_uses_shared_low_priority_transfer(self):
        self.run_set([self.item(),self.item(content_key='other'),self.item(cover='https://external.test/a.png'),self.item(cover='',path='/a/book.teny')])
        self.assertEqual(len(self.fetcher.calls),1);self.assertEqual(self.fetcher.calls[0][1]['priority'],20)
        self.assertEqual(self.fetcher.calls[0][0],'https://tenireel.ru/covers/work.jpg?v=one')
        self.assertEqual(self.library.snapshot()['stored'],1);self.assertEqual(self.library.state['unavailable'],2)
    def test_common_cache_seeds_library_then_library_survives_cache_clear_and_restart(self):
        item=self.item();plan=self.art.decorate([item])[0]['artwork'];self.art.obtain(plan['key']);self.fetcher.calls=[]
        self.run_set();self.assertFalse(self.fetcher.calls)
        saved=self.library.lookup(self.art._recipe(item))[0];self.art.clear();self.assertTrue(os.path.isfile(saved))
        self.library=ThumbnailLibrary(self.profile,self.fetcher,self.art);self.art.library=self.library
        self.fetcher.calls=[];plan=self.art.decorate([item])[0]['artwork'];path,mime=self.art.obtain(plan['key'])
        self.assertEqual(path,saved);self.assertEqual(mime,'image/png');self.assertFalse(self.fetcher.calls)
        self.assertFalse(self.library.wants_sync('catalog-one'))
    def test_new_stamp_and_missing_file_only_schedule_needed_images(self):
        items=[self.item(),self.item(content_key='b',cover='/covers/b.jpg')];self.run_set(items)
        self.fetcher.calls=[];self.run_set(items+[self.item(content_key='c',cover='/covers/c.jpg')],signature='catalog-two')
        self.assertEqual(len(self.fetcher.calls),1)
        saved=self.library.lookup(self.art._recipe(items[0]))[0];os.unlink(saved)
        self.assertIsNone(self.library.lookup(self.art._recipe(items[0])));self.assertTrue(self.library.wants_sync('catalog-two'))
        self.fetcher.calls=[];self.run_set(items,signature='catalog-three');self.assertEqual(len(self.fetcher.calls),1)
        self.fetcher.calls=[];self.run_set([dict(items[0],cover_stamp='two'),items[1]],signature='catalog-four')
        self.assertEqual(len(self.fetcher.calls),1);self.assertIn('v=two',self.fetcher.calls[0][0])
    def test_unversioned_images_use_conditional_http_only_after_catalog_change(self):
        item=self.item(cover_stamp='');self.run_set([item]);self.fetcher.calls=[]
        self.assertFalse(self.library.wants_sync('catalog-one'));self.assertTrue(self.library.wants_sync('catalog-two'))
        previous=self.library.lookup(self.art._recipe(item))[0];self.fetcher.status=304
        self.run_set([item],'catalog-two')
        self.assertEqual(self.fetcher.calls[0][1]['headers'],{'If-None-Match':'cover-one'})
        self.assertEqual(self.library.lookup(self.art._recipe(item))[0],previous)
    def test_initial_unversioned_common_cache_is_reused_but_later_revision_rechecks(self):
        item=self.item(cover_stamp='');plan=self.art.decorate([item])[0]['artwork'];self.art.obtain(plan['key']);self.fetcher.calls=[]
        self.run_set([item]);self.assertFalse(self.fetcher.calls)
        self.run_set([item],'catalog-two');self.assertEqual(len(self.fetcher.calls),1)
    def test_outage_stops_remaining_requests_and_restart_keeps_completed_data(self):
        self.library.start([self.item(),self.item(cover='/covers/b.jpg')],'catalog-one','parent')
        task=self.library.next_task();self.library.accept(task,error={'code':'transport.http','detail':{'status':503}})
        self.assertIsNone(self.library.next_task());self.library.finish();self.assertEqual(self.library.state['phase'],'partial')
        self.run_set();self.library.start([self.item()],'catalog-two','interrupted')
        restarted=ThumbnailLibrary(self.profile,self.fetcher,self.art)
        self.assertEqual(restarted.state['phase'],'interrupted');self.assertEqual(restarted.snapshot()['stored'],1)
    def test_invalid_replacement_does_not_replace_previous_ready_file(self):
        item=self.item(cover_stamp='');self.run_set([item]);saved=self.library.lookup(self.art._recipe(item))[0]
        bad=self.folder/'bad';bad.write_bytes(b'<html>not an image</html>');self.fetcher.path=str(bad)
        self.library.start([item],'catalog-two','again');task=self.library.next_task()
        with self.assertRaises(TenyError):self.library.obtain(task,lambda:False)
        self.library.accept(task,error={'code':'artwork.invalid'});self.library.finish()
        self.assertEqual(self.library.state['phase'],'partial');self.assertEqual(self.library.lookup(self.art._recipe(item))[0],saved)
    def test_pause_resume_and_late_result_cannot_remove_a_newer_accepted_file(self):
        self.library.start([self.item()],'catalog-one','old');old=self.library.next_task();late=self.library.obtain(old,lambda:False)
        self.library.pause();self.assertFalse(self.library.wants_sync('catalog-one'))
        self.run_set();saved=self.library.lookup(self.art._recipe(self.item()))[0]
        self.assertFalse(self.library.accept(old,late));self.assertTrue(os.path.isfile(saved));self.assertFalse(os.path.exists(late.root.path(late.entry['relative'])))
        self.fetcher.calls=[];self.run_set();self.assertFalse(self.fetcher.calls)
    def test_unavailable_or_replaced_volume_preserves_index_and_never_adopts_another_root(self):
        self.library.configure(folder=str(self.folder/'chosen'));self.run_set();uri=self.library.root.uri;owned=self.library.root.id
        os.rename(uri,uri+'-disconnected');self.library=ThumbnailLibrary(self.profile,self.fetcher,self.art)
        self.assertEqual(self.library.snapshot()['stored'],1)
        with self.assertRaises(TenyError):self.library.start([self.item()],'catalog-two','failed')
        self.assertFalse(os.path.exists(uri))
        foreign=StoreRoot(uri,create=True);self.assertNotEqual(foreign.id,owned)
        with self.assertRaises(TenyError) as raised:self.library.start([self.item()],'catalog-two','wrong')
        self.assertEqual(raised.exception.code,'storage.wrong_volume');self.assertEqual(self.library.snapshot()['stored'],1)
        shutil.rmtree(uri);os.rename(uri+'-disconnected',uri)
        self.assertIsNotNone(self.library.lookup(self.art._recipe(self.item())))
    def test_own_clear_keeps_common_cache_work_storage_and_other_folder(self):
        item=self.item();plan=self.art.decorate([item])[0]['artwork'];cached=self.art.obtain(plan['key'])[0]
        self.run_set();saved=self.library.lookup(self.art._recipe(item))[0];unrelated=self.folder/'saved-work';unrelated.write_bytes(b'keep')
        self.library.clear();self.assertFalse(os.path.exists(saved));self.assertTrue(os.path.exists(cached));self.assertEqual(unrelated.read_bytes(),b'keep')
        self.assertEqual(self.library.snapshot()['stored'],0);self.assertFalse(self.library.state['enabled'])
    def test_scope_and_collection_changes_preserve_previously_stored_images(self):
        self.run_set();saved=self.library.lookup(self.art._recipe(self.item()))[0]
        self.library.configure(collection='kids');self.assertTrue(os.path.isfile(saved));self.assertEqual(self.library.snapshot()['stored'],1)
        self.library.bind(self.fetcher,self.art,'home:another','https://tenireel.ru');self.assertIsNone(self.library.lookup(self.art._recipe(self.item())))
        self.library.bind(self.fetcher,self.art,'public','https://tenireel.ru');self.assertEqual(self.library.lookup(self.art._recipe(self.item()))[0],saved)

class ThumbnailCoordinator(unittest.TestCase):
    setUp=LibraryContract.setUp
    tearDown=LibraryContract.tearDown
    item=LibraryContract.item
    def actor(self,items=None):
        pending=[];owner=self
        class FakeCatalog:
            scope='public'
            calls=[]
            def archive(self):return None
            def namespace(self):return 'public'
            def query(self,query,**kw):self.calls.append((query,kw));return {'items':items or [owner.item()]}
        class Workers:
            def submit(self,kind,operation):
                ident='step-'+str(len(pending));pending.append((ident,kind,operation));return ident
            def cancel(self,ident):pass
            def retire(self,ident):pass
        a=Actor.__new__(Actor);a.thumbnails=self.library;a.network_config={'online':True};a.suspended=False;a.catalog_refresh=None
        a.catalog=FakeCatalog();a.policy=types.SimpleNamespace(rule=lambda kind:{},defaults={});a.prefs=types.SimpleNamespace(get=lambda key:False)
        a.jobs={};a.thumbnail_steps={};a.workers=Workers();a.journal=types.SimpleNamespace(save=lambda job:None);a.notify_catalog_art=lambda scope:None
        return a,pending
    def test_same_catalog_skips_query_and_per_file_scan_then_missing_item_resumes(self):
        a,pending=self.actor();self.library.state['enabled']=True
        a.start_thumbnails(revision='one');self.assertEqual(len(pending),1)
        ident,kind,operation=pending.pop();a.worker_message({'type':'job_result','job_id':ident,'value':operation(lambda:False,None)})
        self.assertEqual(kind,'thumbnails.step');self.assertEqual(self.library.state['phase'],'ready')
        calls=len(a.catalog.calls)
        with patch.object(self.library,'available',side_effect=AssertionError('unchanged set must not scan files')):
            self.assertEqual(a.start_thumbnails(revision='one'),{'scheduled':False})
        self.assertEqual(len(a.catalog.calls),calls)
    def test_offline_never_enables_or_downloads_and_kids_uses_full_catalog_scope(self):
        a,pending=self.actor();a.network_config['online']=False
        self.assertEqual(a.start_thumbnails(True),{'scheduled':False,'offline':True});self.assertFalse(a.catalog.calls);self.assertTrue(self.library.state['enabled'])
        a.network_config['online']=True;self.library.state['collection']='kids';a.start_thumbnails(True,revision='one')
        query,kw=a.catalog.calls[0];self.assertEqual(query,{'kind':'film','collection':'kids'});self.assertTrue(kw['all_items']);self.assertEqual(len(pending),1)
    def test_enabling_configuration_starts_and_disabling_invalidates_active_generation(self):
        a,pending=self.actor()
        state=a.configure_thumbnails({'enabled':True,'collection':'all'})
        self.assertTrue(state['enabled']);self.assertTrue(state['busy']);self.assertEqual(len(pending),1)
        old=self.library.generation;a.configure_thumbnails({'enabled':False})
        self.assertFalse(self.library.state['enabled']);self.assertIsNone(self.library.active);self.assertGreater(self.library.generation,old)
    def test_folder_change_resumes_running_selection_but_preserves_explicit_pause(self):
        a,pending=self.actor();a.configure_thumbnails({'enabled':True,'collection':'kids'})
        state=a.configure_thumbnails({'folder':str(self.folder/'new')})
        self.assertTrue(state['busy']);self.assertFalse(state['paused']);self.assertEqual(state['collection'],'kids')
        a.pause_thumbnails();before=len(pending)
        state=a.configure_thumbnails({'folder':str(self.folder/'paused')})
        self.assertTrue(state['paused']);self.assertFalse(state['busy']);self.assertEqual(len(pending),before)
    def test_disabled_downloads_keep_previously_saved_covers_available(self):
        item=self.item();LibraryContract.run_set(self,[item]);saved=self.library.lookup(self.art._recipe(item))[0]
        a,pending=self.actor();a.configure_thumbnails({'enabled':False})
        restarted=ThumbnailLibrary(self.profile,self.fetcher,self.art)
        self.assertEqual(restarted.lookup(self.art._recipe(item))[0],saved);self.assertFalse(pending)

class FullSelection(unittest.TestCase):
    def test_internal_all_items_removes_page_cap_without_changing_normal_query(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Database(os.path.join(folder,'db'),str(ROOT/'docs/spec/contracts/profile-schema.sql'))
            try:
                policy=AccessPolicy(Preferences(db));catalog=Catalog(str(ROOT),db,policy,folder)
                catalog.bundled=[{'id':str(i),'kind':'film','title':'%04d'%i} for i in range(623)]
                self.assertEqual(len(catalog.query({'kind':'film','limit':10000})['items']),500)
                self.assertEqual(len(catalog.query({'kind':'film'},all_items=True)['items']),623)
            finally:db.close()

class VfsCoverHTTP(unittest.TestCase):
    def request(self,command='GET',range_header=None,remote=True):
        class Handler:
            def __init__(self):self.command=command;self.headers={'Range':range_header} if range_header else {};self.wfile=io.BytesIO();self.response={}
            def send_response(self,status):self.status=status
            def send_header(self,k,v):self.response[k]=v
            def end_headers(self):pass
        h=Handler();opened=[]
        class Stream(io.BytesIO):
            def __init__(self):super().__init__(b'0123456789');opened.append(self)
        fake=types.SimpleNamespace(Stat=lambda path:types.SimpleNamespace(st_size=lambda:10))
        with patch.dict(sys.modules,{'xbmcvfs':fake}),patch('teny.compat.open_vfs',lambda path:Stream()):
            serve_file(h,'smb://test/teny-film-thumbnails/cover.png','image/png')
        return h,opened
    def test_vfs_cover_stream_and_ranges_match_local_http_contract(self):
        for header,expected,status in [(None,b'0123456789',200),('bytes=2-5',b'2345',206),('bytes=-3',b'789',206),('bytes=10-',b'',416)]:
            h,streams=self.request(range_header=header);self.assertEqual(h.status,status);self.assertEqual(h.wfile.getvalue(),expected)
            self.assertTrue(all(s.closed for s in streams));self.assertEqual(h.response['Content-Length'],str(len(expected)))
    def test_head_never_opens_or_hydrates_the_vfs_image(self):
        h,streams=self.request(command='HEAD');self.assertEqual(h.status,200);self.assertEqual(h.wfile.getvalue(),b'');self.assertFalse(streams)

if __name__=='__main__':unittest.main()
