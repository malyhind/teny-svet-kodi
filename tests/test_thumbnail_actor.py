"""Actual actor/workers/journal lifecycle, with local fixture transfers only."""
import os,unittest,json,shutil
import test_loading as fixtures
from teny.image import Image
from teny.formats import Package

class ThumbnailRuntime(unittest.TestCase):
    setUp=fixtures.LoadingContract.setUp
    def tearDown(self):
        if self.actor and self.actor.startup_error:
            self.actor.thread.join(3);self.actor=None
        fixtures.LoadingContract.tearDown(self)
    start=fixtures.LoadingContract.start
    stop=fixtures.LoadingContract.stop
    job=fixtures.LoadingContract.job
    wait=fixtures.LoadingContract.wait
    def sample(self,persist=False):
        image=os.path.join(self.temp,'cover.png');Image.solid(8,6,(110,65,20,255)).save(image)
        item={'id':'one','kind':'film','title':'One','cover':'/covers/one.png','cover_stamp':'one'}
        self.actor.catalog.bundled=[item];self.fetch.files['https://site.test/covers/one.png?v=one']=image
        if persist:
            item['path']='one.cbz';folder=os.path.join(self.module,'resources/bundled');os.makedirs(folder,exist_ok=True)
            package=fixtures.LoadingContract.film(self,'film');shutil.copyfile(self.fetch.files[package['download_url']],os.path.join(folder,item['path']))
            parsed=Package(os.path.join(folder,item['path']))
            try:item.update(content_key=parsed.content_key,revision_key=parsed.revision_key)
            finally:parsed.close()
            with open(os.path.join(folder,'index.json'),'w') as stream:json.dump({'items':[item]},stream)
        return item
    def thumbnail_job(self):
        jobs=[j for j in self.actor.call('jobs') if j['kind']=='thumbnails']
        self.assertTrue(jobs);return self.job(jobs[-1]['id'])
    def test_enabling_itself_downloads_without_start_command(self):
        self.sample();self.actor.network_config['online']=True;self.actor.startup_check=False
        self.actor.call('thumbnails.configure',{'enabled':True,'collection':'all'})
        self.assertEqual(self.thumbnail_job()['state'],'ready')
        self.assertEqual(self.actor.call('thumbnails.state')['stored'],1)
    def test_offline_enable_downloads_after_network_configuration_completes(self):
        self.sample();state=self.actor.call('thumbnails.configure',{'enabled':True,'collection':'all'})
        self.assertTrue(state['offline']);self.assertTrue(state['enabled']);self.assertFalse(self.fetch.calls)
        self.actor.gw=lambda method,params=None:True
        self.actor.call('network.configure',{'online':True,'public_base':'https://site.test'})
        self.wait(lambda s:self.actor.thumbnails.state.get('done')==1)
        self.assertEqual(self.thumbnail_job()['state'],'ready')
    def test_enabled_selection_resumes_on_restart_without_catalogue_network_success(self):
        self.sample(persist=True);self.actor.call('thumbnails.configure',{'enabled':True,'collection':'all'});self.stop()
        fixtures.save_private(os.path.join(self.profile,'network.json'),{'online':True,'public_base':'https://site.test'})
        self.start();self.assertEqual(self.thumbnail_job()['state'],'ready')
        self.assertEqual(self.actor.call('thumbnails.state')['stored'],1)
    def test_restart_does_not_override_explicit_pause(self):
        self.sample(persist=True);self.actor.call('thumbnails.configure',{'enabled':True,'collection':'all'});self.actor.call('thumbnails.pause');self.stop()
        fixtures.save_private(os.path.join(self.profile,'network.json'),{'online':True,'public_base':'https://site.test'})
        self.start();state=self.actor.call('thumbnails.state')
        self.assertTrue(state['paused']);self.assertFalse(state['busy']);self.assertEqual(state['stored'],0)
        self.assertFalse([j for j in self.actor.call('jobs') if j['kind']=='thumbnails'])
    def test_public_job_finishes_then_survives_shutdown_and_offline_restart(self):
        image=os.path.join(self.temp,'cover.png');Image.solid(8,6,(110,65,20,255)).save(image)
        self.actor.catalog.bundled=[{'id':'one','kind':'film','title':'One','cover':'/covers/one.png','cover_stamp':'one'}]
        self.fetch.files['https://site.test/covers/one.png?v=one']=image
        self.actor.network_config['online']=True;self.actor.startup_check=False
        result=self.actor.call('thumbnails.start');job=self.job(result['job_id'])
        self.assertEqual(job['state'],'ready',job);self.assertEqual((job['done'],job['total']),(1,1))
        state=self.actor.call('thumbnails.state');self.assertEqual(state['stored'],1);calls=list(self.fetch.calls)
        self.stop();self.fetch.online=False;self.start()
        state=self.actor.call('thumbnails.state');self.assertEqual(state['stored'],1);self.assertEqual(state['phase'],'ready')
        self.assertEqual(self.actor.call('thumbnails.start'),{'scheduled':False,'offline':True});self.assertEqual(self.fetch.calls,calls)
        self.assertTrue(self.actor.call('thumbnails.clear'));self.assertEqual(self.actor.call('thumbnails.state')['stored'],0)

if __name__=='__main__':unittest.main()
