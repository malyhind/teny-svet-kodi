"""Remaining catalogue-art lifecycle and event boundaries, without emulators."""
import copy,json,os,shutil,tempfile,types,unittest,zipfile
from pathlib import Path
import test_loading as loading
from teny.catalog_ui import ArtworkRefresh
from teny.bundles import Bundle
from teny.errors import TenyError
from teny.catalog_art import CatalogArt

class PortableArtworkContract(unittest.TestCase):
    setUp_base=loading.LoadingContract.setUp
    tearDown=loading.LoadingContract.tearDown
    start=loading.LoadingContract.start
    stop=loading.LoadingContract.stop
    wait=loading.LoadingContract.wait
    job=loading.LoadingContract.job
    package=loading.LoadingContract.package
    offer=loading.LoadingContract.offer
    def setUp(self):
        self.setUp_base();self.stop()
        shutil.copytree(Path(loading.ROOT)/'addons/script.module.teny.codecs/resources/catalog-art',Path(self.module)/'resources/catalog-art')
        self.start()
    def test_saved_copy_transfers_to_clean_profile_with_metadata_images_and_no_network(self):
        item,path=self.package('theatre','art-show')
        with zipfile.ZipFile(path) as archive:files={name:archive.read(name) for name in archive.namelist()}
        metadata=json.loads(files['manifest.json']);part={'id':'art-series','mode':'unordered','titles':{'en':'Art series','ru':'Collection'}};metadata['collections']=[part]
        files['manifest.json']=json.dumps(metadata).encode()
        with zipfile.ZipFile(path,'w') as archive:
            for name,data in files.items():archive.writestr(name,data)
        original=Path(path).read_bytes();item.update(collections=[part],size_bytes=len(original));self.offer(item)
        image={'url':'/catalog/collections/images/theatre-art-series/r2.webp','revision':2,'width':512,'height':288,'mime':'image/webp'}
        artwork=self.actor.catalog_art;source=artwork.rubric_image('theatre','fables');self.fetch.files['https://site.test'+image['url']]=source
        artwork.remember([dict(item,collections=[dict(part,image=image,descriptions={'en':'Saved description'})])])
        saved=self.job(self.actor.call('download',{'item':item})['job_id']);self.assertEqual(saved['state'],'ready',saved)
        receipt=saved['plan']['root'];bundle=Bundle.load(receipt['uri'],receipt.get('root_id'),'saved/'+saved['copy_id'].split(':',1)[1],os.path.join(self.temp,'inspection'))
        self.assertIn('catalog-resources.json',bundle.index['assets']);self.assertEqual(Path(bundle.local('source.package')).read_bytes(),original)
        mapping=json.loads(Path(bundle.local('catalog-resources.json')).read_text());self.assertEqual(len([r for r in mapping['files'] if '/catalog/rubrics/images/' in r['url']]),37)
        folder=bundle.root.path(bundle.relative);bundle.keep();bundle.close()
        moved=Path(self.temp)/'moved-copy';shutil.copytree(folder,moved)
        self.stop();self.fetch.online=False;before=list(self.fetch.calls);self.profile=os.path.join(self.temp,'clean-profile');os.makedirs(self.profile)
        Path(self.profile,'network.json').write_text(json.dumps({'online':False,'public_base':'https://site.test'}))
        self.start();self.assertIsNone(self.actor.catalog_art.collection_image('theatre','art-series'))
        self.actor.call('open',{'item':{'path':str(moved/'bundle.json'),'kind':'theatre'},'resume':False})
        state=self.wait(lambda state:self.actor.prepared and self.actor.session.resources_ready or state.get('error'))
        self.assertIsNone(state.get('error'),state);self.assertEqual(self.fetch.calls,before)
        received=self.actor.catalog_art.collection_image('theatre','art-series');self.assertTrue(received);self.assertEqual(Path(received).read_bytes(),Path(source).read_bytes())
        self.assertEqual(self.actor.catalog_art.collection('theatre','art-series')['descriptions']['en'],'Saved description')
        self.actor.call('command',{'command':'close'});self.stop();self.start()
        self.assertEqual(self.actor.catalog_art.collection_image('theatre','art-series'),received);self.assertEqual(self.fetch.calls,before)
        self.assertEqual(Path(path).read_bytes(),original);self.assertTrue((moved/'bundle.json').is_file())

class ArtworkEventContract(unittest.TestCase):
    def test_import_rejects_escape_and_cancel_without_replacing_prior_metadata(self):
        with tempfile.TemporaryDirectory(prefix='teny-art-import-') as profile:
            art=CatalogArt(str(Path(loading.ROOT)/'addons/script.module.teny.codecs'),profile);before=copy.deepcopy(art.rubrics);reads=[]
            manifest={'schema':'teny-catalog-resources-1','files':[{'url':'/catalog/rubrics.json','file':'../outside'}]}
            def reader(name):reads.append(name);return json.dumps(manifest).encode()
            with self.assertRaises(TenyError):art.import_files(reader)
            self.assertEqual(reads,['catalog-resources.json']);self.assertEqual(art.rubrics,before)
            image=art.rubrics['items'][0]['images']['film'];manifest['files']=[{'url':'/catalog/rubrics.json','file':'rubrics.json'},{'url':image['url'],'file':'image.webp'}]
            def valid_reader(name):return json.dumps(manifest if name=='catalog-resources.json' else art.rubrics).encode()
            with self.assertRaises(TenyError):art.import_files(valid_reader,cancel=lambda:True)
            self.assertEqual(art.rubrics,before);self.assertFalse(list(Path(art.root).glob('*.import')))
    def test_events_coalesce_wait_for_our_native_view_and_leave_player_and_dialogs_alone(self):
        gate=ArtworkRefresh();state={'plugin':'other','art':'true','native':True,'modal':False};calls=[]
        host=types.SimpleNamespace(getInfoLabel=lambda key:state['plugin' if key=='Container.PluginName' else 'art'],getCondVisibility=lambda key:state['native' if key=='Window.IsActive(videos)' else 'modal'],executebuiltin=calls.append)
        gate.notify('other','Other.catalog_art');self.assertFalse(gate.pending)
        gate.notify('script.teny.svet','Other.catalog_art');gate.notify('script.teny.svet','Other.catalog_art')
        self.assertFalse(gate.apply(host));state['plugin']='script.teny.svet';state['native']=False;self.assertFalse(gate.apply(host))
        state.update(native=True,modal=True);self.assertFalse(gate.apply(host))
        state['modal']=False;self.assertTrue(gate.apply(host));self.assertEqual(calls,['Container.Refresh']);self.assertFalse(gate.apply(host))
