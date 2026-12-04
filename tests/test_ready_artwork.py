"""Ready thumbnails keep a native identity without starting list-time transfers."""
import json,os,types,unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote
import test_artwork as ordinary
import test_thumbnail_library as permanent
import test_browser as native
from teny.artwork import Artwork
from teny.thumbnail_library import ThumbnailLibrary
from teny.catalog_ui import ArtworkRefresh
from teny.gateway import save_private

class ReadyArtworkContract(unittest.TestCase):
    setUp=ordinary.ArtworkContract.setUp
    tearDown=ordinary.ArtworkContract.tearDown
    item=ordinary.ArtworkContract.item
    plan=ordinary.ArtworkContract.plan
    def test_ready_identity_survives_service_restart_and_missing_neighbors_without_network(self):
        item=self.item(path=self.image,cover='',thumb='')
        before=self.plan(item);saved=self.manager.obtain(before['key'])[0]
        self.manager.close();self.manager=Artwork(self.profile,ordinary.Fetcher())
        save_private(os.path.join(self.profile,'domain.json'),{'port':19232,'token':'new-capability'})
        self.manager.fetcher.before=lambda:self.fail('A directory listing started a transfer')
        rows=self.manager.decorate([self.item(content_key='missing'),item])
        self.assertNotIn('local_path',rows[0]['artwork'])
        ready=rows[1]['artwork'];self.assertEqual(ready['local_path'],saved)
        self.assertEqual(ready['key'],before['key']);self.assertNotEqual(ready['url'],before['url'])
        self.assertFalse(self.manager.fetcher.calls);self.assertEqual(rows[1]['path'],item['path'])
    def test_no_endpoint_still_exposes_ready_bytes_but_never_caller_artwork(self):
        item=self.item(path=self.image,cover='',thumb='')
        plan=self.plan(item);saved=self.manager.obtain(plan['key'])[0]
        os.unlink(os.path.join(self.profile,'domain.json'))
        rows=self.manager.decorate([dict(item,artwork={'url':'https://foreign.test/a','local_path':'/foreign'}),self.item(content_key='missing',artwork={'local_path':'/foreign'})])
        self.assertEqual(rows[0]['artwork'],{'key':plan['key'],'local_path':saved})
        self.assertNotIn('artwork',rows[1]);self.assertFalse(self.fetcher.calls)
    def test_changed_revision_or_corrupt_bytes_fall_back_without_directory_download(self):
        item=self.item(path=self.image,cover='',thumb='');plan=self.plan(item)
        saved=self.manager.obtain(plan['key'])[0];Path(saved).write_bytes(b'bad')
        rows=self.manager.decorate([item,dict(item,revision_key='v2',cover_stamp='two')])
        for row in rows:
            self.assertNotIn('local_path',row['artwork']);self.assertIn('url',row['artwork'])
        self.assertNotEqual(rows[0]['artwork']['key'],rows[1]['artwork']['key']);self.assertFalse(self.fetcher.calls)
    def test_clear_removes_only_owned_native_and_loopback_textures_then_reopens_offline(self):
        item=self.item(path=self.image,cover='',thumb='');plan=self.plan(item)
        saved=self.manager.obtain(plan['key'])[0]
        library=Path(self.profile)/'catalog-thumbnails'/'saved.png';library.parent.mkdir();library.write_bytes(Path(self.image).read_bytes())
        foreign=os.path.join(self.manager.folder,'user-picture.png')
        urls=[saved,'image://'+quote(saved,safe='')+'/',plan['url'],str(library),self.image,foreign,'http://127.0.0.1:99/another-owner/'+self.manager.namespace]
        removed=[];queries=[]
        def rpc(method,params):
            if method=='Textures.GetTextures':queries.append(params);return {'textures':[{'textureid':i,'url':url} for i,url in enumerate(urls)]}
            removed.append(params['textureid']);return 'OK'
        self.manager.rpc=rpc;self.manager.clear()
        self.assertEqual(removed,[0,1,2]);self.assertEqual(queries[0]['properties'],['url'])
        self.assertIn('or',queries[0]['filter']);self.assertTrue(library.is_file());self.assertTrue(os.path.isfile(self.image))
        self.assertNotIn('local_path',self.manager.decorate([item])[0]['artwork'])
        self.assertEqual(self.manager.obtain(plan['key'])[0],saved)
        self.assertEqual(self.manager.decorate([item])[0]['artwork']['local_path'],saved)
        self.assertEqual(Path(saved).read_bytes(),Path(self.image).read_bytes());self.assertFalse(self.fetcher.calls)

class ReadyLibraryContract(unittest.TestCase):
    setUp=permanent.LibraryContract.setUp
    tearDown=permanent.LibraryContract.tearDown
    item=permanent.LibraryContract.item
    run_set=permanent.LibraryContract.run_set
    def test_default_and_selected_storage_survive_disabled_downloads_and_cache_cleanup(self):
        for folder in ('',str(self.folder/'selected-storage')):
            with self.subTest(folder=folder):
                self.library.configure(folder=folder);self.run_set()
                saved=self.library.lookup(self.art._recipe(self.item()))[0]
                self.library.state['enabled']=False;self.library.save();self.art.clear()
                self.library=ThumbnailLibrary(self.profile,self.fetcher,self.art);self.art.library=self.library
                self.assertIsNone(self.library.root);calls=len(self.fetcher.calls)
                row=self.art.decorate([self.item()])[0]
                self.assertEqual(row['artwork']['local_path'],saved);self.assertTrue(os.path.isfile(saved))
                self.assertEqual(len(self.fetcher.calls),calls)
                self.library.clear();self.assertFalse(os.path.exists(saved))
                self.assertNotIn('local_path',self.art.decorate([self.item()])[0]['artwork'])
    def test_listing_never_opens_vfs_or_unc_storage_and_keeps_loopback_fallback(self):
        for folder in ('smb://server/pictures','special://profile/pictures','//server/pictures','\\\\server\\pictures'):
            with self.subTest(folder=folder):
                self.library.state.update(folder=folder,root_id='known');self.library.root=None
                with patch.object(self.library,'make_root',side_effect=AssertionError('List opened remote storage')):
                    art=self.art.decorate([self.item()])[0]['artwork']
                self.assertNotIn('local_path',art);self.assertTrue(art['url'].startswith('http://127.0.0.1:'))
        # Existing HTTP/VFS lookup is still allowed to open that same root.
        with patch.object(self.library,'make_root',side_effect=OSError('disconnected')) as create:
            self.assertIsNone(self.library.lookup(self.art._recipe(self.item())));self.assertEqual(create.call_count,1)
        self.assertFalse(self.fetcher.calls)

class NativeReadyArtworkContract(unittest.TestCase):
    setUp=native.NativeBrowserContract.setUp
    browser=native.NativeBrowserContract.browser
    def test_all_content_kinds_use_ready_native_files_and_preserve_open_identity(self):
        for kind in ('film','slides','theatre','hands'):
            with self.subTest(kind=kind):
                item={'title':'Ready','kind':kind,'content_key':'work','revision_key':'v1','copy_id':'copy','artwork':{'key':'own','local_path':'/selected-storage/ready.png','url':'http://127.0.0.1:19231/teny-svet-covers/n/c/key'}}
                self.responses['catalog.query']={'items':[item],'total':1};self.browser('list',{'kind':kind}).run()
                url,entry,folder=self.plugin.rows[0];self.assertEqual(entry.art['thumb'],'/selected-storage/ready.png')
                ref=json.loads(native.module.parameters(url.split('?',1)[1])['item'])
                self.assertEqual(ref['content_key'],'work');self.assertEqual(ref['copy_id'],'copy');self.assertNotIn('artwork',ref)
                self.assertEqual(entry.values['teny.cover_id'],'own');self.assertFalse(folder)
    def test_remote_or_relative_paths_are_not_opened_as_native_art(self):
        items=[{'title':'A','kind':'film','content_key':str(i),'artwork':{'local_path':value}} for i,value in enumerate(('smb://server/a.png','https://foreign.test/a.png','../a.png','//server/a.png','\\\\server\\a.png'))]
        self.responses['catalog.query']={'items':items,'total':len(items)};self.browser('list',{'kind':'film'}).run()
        self.assertTrue(all(row[1].art['thumb']=='DefaultVideo.png' for row in self.plugin.rows))
    def test_explicit_cleanup_refresh_waits_for_dialog_and_keeps_same_container(self):
        labels={'Container.PluginName':'script.teny.svet','Container.Property(teny.catalog_policy)':'true'}
        visibility={'Window.IsActive(videos)':True,'System.HasModalDialog':True};calls=[]
        host=types.SimpleNamespace(getInfoLabel=lambda k:labels.get(k,''),getCondVisibility=lambda k:visibility.get(k,False),executebuiltin=calls.append)
        refresh=ArtworkRefresh();refresh.notify('script.teny.svet','Other.catalog_policy')
        self.assertFalse(refresh.apply(host));self.assertFalse(calls)
        visibility['System.HasModalDialog']=False;self.assertTrue(refresh.apply(host));self.assertEqual(calls,['Container.Refresh'])
        self.assertFalse(refresh.apply(host));self.assertEqual(calls,['Container.Refresh'])

if __name__=='__main__':unittest.main()
