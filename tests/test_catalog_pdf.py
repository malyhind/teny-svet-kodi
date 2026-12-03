"""Excluded PDFs never become playable cards; declared alternatives stay usable."""
import json,sqlite3,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.sources import pdf_only,resolve
from teny.catalog import ArchiveIndex,Catalog
from teny.acquire import Acquirer
from teny.database import Database,Preferences
from teny.errors import TenyError
from teny.service import Actor

class Allowed:
    def allowed(self,*args):return True
    def filter(self,items,*args):return items

class PdfSourceContract(unittest.TestCase):
    def test_declared_pdf_is_rejected_before_fetch_for_every_content_kind(self):
        class Fetcher:
            def bytes(self,*args,**kwargs):raise AssertionError('PDF must not be fetched')
        for kind in ('film','slides','theatre','hands','figure','lesson'):
            for url in ('https://source.test/book.PDF','https://source.test/book%2Epdf?download=1'):
                item={'kind':kind,'url':url}
                self.assertTrue(pdf_only(item))
                with self.assertRaises(TenyError) as error:resolve(item,Fetcher(),'https://site.test')
                self.assertEqual(error.exception.code,'format.pdf_not_supported')
                with tempfile.TemporaryDirectory() as folder:
                    with self.assertRaises(TenyError) as error:Acquirer(folder,Fetcher()).create(item,{})
                    self.assertEqual(error.exception.code,'format.pdf_not_supported')
    def test_same_source_images_video_cbz_and_saved_package_remain_usable(self):
        base={'source':'rgdb','url':'https://source.test/record'}
        self.assertTrue(pdf_only(base))
        for extra in ({'playback':{'frames':['https://source.test/1.jpg']}},
                      {'playback':{'video':'https://source.test/movie.mp4'}},
                      {'url':'https://site.test/work.cbz'},
                      {'managed_uri':'/saved/work.cbz','url':'https://source.test/book.pdf'},
                      {'playback':{'site_media':{'package':'/films/packs/work.cbz','size_bytes':123,'revision':1}}}):
            self.assertFalse(pdf_only(dict(base,**extra)),extra)
        self.assertTrue(pdf_only(dict(base,download_url='https://source.test/only.pdf')))
    def test_gallery_sources_are_not_rejected_just_because_metadata_has_no_frames(self):
        for source in ('su','gff','another-source'):
            self.assertFalse(pdf_only({'source':source,'url':'https://source.test/gallery'}))
    def test_history_hides_pdf_only_but_keeps_its_valid_saved_conversion(self):
        rows=[]
        for name,metadata,copy_id in [('pdf',{'source':'rgdb','url':'https://source.test/record'},None),
                                      ('gallery',{'source':'su','url':'https://source.test/gallery'},None),
                                      ('saved',{'source':'rgdb','url':'https://source.test/book.pdf'},'saved-copy')]:
            rows.append({'content_key':name,'revision_key':'v1','kind':'film','metadata_json':json.dumps(metadata),'copy_id':copy_id,'position_json':'{}'})
        class Db:
            def query(self,*args):return list(rows)
        class Saved:
            def find(self,content,revision,copy):
                if content=='saved':return {'kind':'film','managed_uri':'/saved/work.cbz'}
                raise TenyError('storage.source_missing')
        actor=Actor.__new__(Actor);actor.db=Db();actor.policy=Allowed();actor.catalog=Saved()
        self.assertEqual([r['content_key'] for r in actor.dispatch('history',{})],['gallery','saved'])
        self.assertEqual(len(rows),3)

class PdfArchiveContract(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
        source=sqlite3.connect(str(ROOT/'source-data/catalog/resources/catalog/catalog.sqlite'));source.row_factory=sqlite3.Row
        self.with_alternative=source.execute("SELECT a.key FROM all_media a WHERE a.source='rgdb' AND a.kind='film' AND EXISTS(SELECT 1 FROM copies c WHERE c.edition_id=a.key AND c.source='su') LIMIT 1").fetchone()[0]
        self.pdf_alone=source.execute("SELECT a.key FROM all_media a WHERE a.source='rgdb' AND a.kind='film' AND NOT EXISTS(SELECT 1 FROM copies c WHERE c.edition_id=a.key AND c.source!='rgdb') LIMIT 1").fetchone()[0]
        self.path=self.folder/'catalog.sqlite';target=sqlite3.connect(str(self.path))
        for kind in ('table','index','view'):
            for row in source.execute('SELECT sql FROM sqlite_master WHERE type=? AND sql IS NOT NULL',(kind,)):target.execute(row[0])
        for edition in (self.with_alternative,self.pdf_alone):
            for table,column in (('editions','id'),('copies','edition_id')):
                for row in source.execute('SELECT * FROM '+table+' WHERE '+column+'=?',(edition,)):
                    target.execute('INSERT INTO '+table+' VALUES('+','.join('?' for _ in row)+')',tuple(row))
        target.commit();target.close();source.close();self.index=ArchiveIndex(str(self.path))
    def tearDown(self):self.temp.cleanup()
    def test_real_catalog_rows_choose_supported_alternative_before_pagination(self):
        result=self.index.query({'kind':'film','limit':1},Allowed())
        self.assertEqual(result['total'],1);self.assertEqual(len(result['items']),1)
        self.assertEqual(result['items'][0]['edition_id'],self.with_alternative)
        self.assertNotEqual(result['items'][0]['source'],'rgdb')
        self.assertFalse(pdf_only(result['items'][0]))
        self.assertEqual(self.index.query({'kind':'film','offset':1,'limit':1},Allowed())['items'],[])
        self.assertEqual(self.index.query({'kind':'film','source':'rgdb'},Allowed())['total'],0)
    def test_copies_find_and_favorites_do_not_offer_pdf_or_remove_the_saved_mark(self):
        self.assertTrue(self.index.copies(self.with_alternative));self.assertEqual(self.index.copies(self.pdf_alone),[])
        con=self.index.connection();row=con.execute('SELECT '+self.index.COPY_FIELDS+' FROM copies c JOIN editions e ON e.id=c.edition_id WHERE e.id=?',(self.pdf_alone,)).fetchone();pdf=self.index.item(row);con.close()
        self.assertIsNone(self.index.find(pdf['content_key']))
        db=Database(str(self.folder/'profile.sqlite'),str(ROOT/'docs/spec/contracts/profile-schema.sql'))
        try:
            with db.transaction() as con:
                con.execute('INSERT INTO works VALUES(?,?,?,?,?)',(pdf['content_key'],'film','teny','fixture',json.dumps(pdf)))
                con.execute('INSERT INTO favorites VALUES(?,?)',(pdf['content_key'],'1'))
            catalog=Catalog(str(self.folder/'module'),db,Allowed(),str(self.folder));catalog.archive_path=str(self.path)
            self.assertEqual(catalog.query({'view':'favorites'})['items'],[])
            self.assertEqual(len(db.query('SELECT * FROM favorites')),1)
        finally:db.close()
    def test_same_pdf_copy_with_declared_server_cbz_is_not_excluded(self):
        playback={'site_media':{'package':'/films/packs/same-copy.cbz','size_bytes':123,'revision':1}}
        con=sqlite3.connect(str(self.path));con.execute('UPDATE copies SET playback=? WHERE edition_id=?',(json.dumps(playback),self.pdf_alone));con.commit();con.close()
        result=self.index.query({'kind':'film','limit':10},Allowed())
        self.assertEqual(result['total'],2)
        supported=next(row for row in result['items'] if row['edition_id']==self.pdf_alone)
        self.assertEqual(supported['source'],'rgdb');self.assertFalse(pdf_only(supported))
        self.assertIsNotNone(self.index.find(supported['content_key']))

if __name__=='__main__':unittest.main()
