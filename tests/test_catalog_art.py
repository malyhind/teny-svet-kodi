"""Assigned assets, independent revisions and permanent offline recovery."""
import copy,json,shutil,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.catalog_art import CatalogArt,validate_webp,descriptor
from teny.catalog import CatalogRefresh
from teny.errors import TenyError
class Fetcher:
    def __init__(self):self.calls=[];self.assets={};self.value=None
    def json(self,url,*args,**kwargs):self.calls.append(('json',url));return {'status':200,'value':self.value}
    def download(self,url,**kwargs):
        self.calls.append(('image',url))
        if url not in self.assets:raise TenyError('transport.http')
        return {'path':str(self.assets[url]),'http_status':200}
    def discard(self,*args):pass
class CatalogArtContract(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.mkdtemp(prefix='teny-catalog-art-');self.module=ROOT/'addons/script.module.teny.codecs';self.fetcher=Fetcher();self.art=CatalogArt(str(self.module),self.temp,fetcher=self.fetcher)
    def tearDown(self):shutil.rmtree(self.temp)
    def test_all_approved_bindings_work_on_first_offline_start_without_replacing_home_art(self):
        expected={'film':14,'slides':14,'theatre':6,'hands':11};counts={kind:0 for kind in expected}
        for row in self.art.rubrics['items']:
            for kind,image in row['images'].items():
                path=self.art.rubric_image(kind,row['id']);self.assertTrue(path);validate_webp(path);counts[kind]+=1
                self.assertEqual(Path(path).read_bytes(),Path(self.art.files[image['url']]).read_bytes())
        self.assertEqual(counts,expected);self.assertEqual(len(self.art.files),45);self.assertFalse(self.fetcher.calls)
        self.assertEqual(self.art.rubric_image('theatre','for-adults'),self.art.rubric_image('theatre','adults'))
        self.assertEqual(self.art.rubric_image('hands','skazki'),self.art.rubric_image('hands','fairy-tales'))
        self.assertFalse(self.art.collections);self.assertNotIn('collections',self.art.initial)
    def test_independent_revision_recovers_from_interruption_and_survives_restart_and_temporary_cleanup(self):
        before=self.art.rubric_image('film','fairy-tales');other=self.art.rubric_image('slides','fairy-tales')
        updated=copy.deepcopy(self.art.rubrics);updated['revision']+=1
        row=next(row for row in updated['items'] if row['id']=='fairy-tales');image=row['images']['film'];image.update(revision=3,url='/catalog/rubrics/images/film/fairy-tales/r3.webp')
        self.fetcher.value=updated;manifest={'rubrics':{'revision':updated['revision']}}
        self.art.refresh(manifest);self.assertEqual(self.art.rubric_image('film','fairy-tales'),before)
        self.fetcher.assets[self.art.base+image['url']]=before;self.art.refresh(manifest)
        ready=self.art.rubric_image('film','fairy-tales');self.assertNotEqual(ready,before);self.assertEqual(Path(ready).read_bytes(),Path(before).read_bytes())
        self.assertEqual(self.art.rubric_image('slides','fairy-tales'),other)
        for name in ('cache','covers'):
            folder=Path(self.temp)/name;folder.mkdir();shutil.rmtree(folder)
        restarted=CatalogArt(str(self.module),self.temp,fetcher=Fetcher());self.assertEqual(restarted.rubric_image('film','fairy-tales'),ready);self.assertFalse(restarted.fetcher.calls)
        self.assertEqual(sum(call[0]=='json' for call in self.fetcher.calls),1)
    def test_unchanged_sqlite_still_refreshes_resource_manifest(self):
        owner=object.__new__(CatalogRefresh);owner.fetcher=self.fetcher;owner.resources=self.art
        self.fetcher.value={'db_schema':'teny-editions-2','revision':'same','sqlite_gzip':'/catalog/catalog.sqlite.gz','rubrics':{'revision':self.art.rubrics['revision']}}
        result=owner.fetch({'base':self.art.base,'current':'same'});self.assertIsNone(result['path'])
        self.assertEqual(self.fetcher.calls,[('json',self.art.base+'/catalog/version.json')])
    def test_invalid_new_image_keeps_prior_binding_and_private_collections_do_not_use_public_art(self):
        image={'revision':1,'url':'/catalog/collections/images/theatre-krylov-fables/r1.webp','width':512,'height':288,'mime':'image/webp'}
        self.assertIsNone(self.art.collection_image('theatre','krylov-fables'))
        self.fetcher.assets[self.art.base+image['url']]=self.art.rubric_image('theatre','fables')
        self.art.remember([{'kind':'theatre','collections':[{'id':'krylov-fables','image':image}]}])
        original=self.art.collection_image('theatre','krylov-fables');self.assertTrue(original)
        image=dict(image,revision=2,url='/catalog/collections/images/theatre-krylov-fables/r2.webp')
        broken=Path(self.temp)/'broken.webp';broken.write_bytes(Path(original).read_bytes()[:-1]);self.fetcher.assets[self.art.base+image['url']]=broken
        self.art.remember([{'kind':'theatre','collections':[{'id':'krylov-fables','image':image}]}]);self.assertEqual(self.art.collection_image('theatre','krylov-fables'),original)
        private=CatalogArt(str(self.module),self.temp,'home-private',fetcher=Fetcher());self.assertIsNone(private.collection_image('theatre','krylov-fables'))
        self.assertTrue(private.rubric_image('theatre','fairy-tales'));self.assertFalse(descriptor({'url':[]}))
    def test_bad_optional_persistent_metadata_does_not_remove_bundled_art(self):
        (Path(self.art.root)/'state.json').write_text('[]')
        recovered=CatalogArt(str(self.module),self.temp,fetcher=self.fetcher)
        self.assertTrue(recovered.rubric_image('film','fairy-tales'))
        recovered.remember([{'kind':'theatre','collections':[{'id':'krylov-fables','image':None}]}])
        self.assertIsNone(recovered.collection_image('theatre','krylov-fables'))
    def test_existing_unchanged_catalogue_fetches_missing_collection_art_then_reopens_offline(self):
        from teny.offers import Offers
        image={'revision':2,'url':'/catalog/collections/images/theatre-krylov-fables/r2.webp','width':512,'height':288,'mime':'image/webp'}
        items=[{'kind':'theatre','collections':[{'id':'krylov-fables','descriptions':{'en':'Fables'},'image':image}]}]
        owner=Offers(self.temp,'public',self.fetcher,self.art.base);owner.resources=self.art
        (Path(owner.folder)/'theatre.json').write_text(json.dumps({'scope_id':'public','items':items}))
        self.fetcher.json=lambda *args,**kwargs:{'status':304}
        self.fetcher.assets[self.art.base+image['url']]=self.art.rubric_image('theatre','fables')
        owner.fetch({'scope_id':'public','datasets':['theatre']})
        path=self.art.collection_image('theatre','krylov-fables');self.assertTrue(path);self.assertTrue(str(path).startswith(self.art.root))
        restarted=CatalogArt(str(self.module),self.temp,fetcher=Fetcher())
        self.assertEqual(restarted.collection_image('theatre','krylov-fables'),path);self.assertFalse(restarted.fetcher.calls)
