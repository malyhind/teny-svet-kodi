"""Installation ordering and failed-start cleanup found by native Kodi21."""
import os,socket,sys,tempfile,threading,types,unittest
from unittest.mock import patch
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
sys.path.insert(0,os.path.join(ROOT,'tools'))
from teny import service
from teny.compat import Queue
import build

class InstallationLifecycle(unittest.TestCase):
    def test_waits_for_main_addon_registration_after_service_install(self):
        installed={'script.module.teny.codecs','service.teny.svet'};waits=[]
        class Monitor:
            def abortRequested(self):return False
            def waitForAbort(self,seconds):
                waits.append(seconds)
                installed.add('service.teny.gateway' if len(waits)==1 else 'script.teny.svet')
                return False
        host=types.SimpleNamespace(getCondVisibility=lambda c:c[len('System.HasAddon('):-1] in installed)
        self.assertTrue(service.wait_for_installation(host,Monitor()))
        self.assertEqual(waits,[.25,.25])

    def test_abort_during_install_never_constructs_actor_or_reads_addon_metadata(self):
        host=types.ModuleType('xbmc');addons=types.ModuleType('xbmcaddon');calls=[]
        host.getCondVisibility=lambda c:False
        host.Monitor=lambda:types.SimpleNamespace(abortRequested=lambda:False,waitForAbort=lambda s:True)
        addons.Addon=lambda ident:calls.append(ident)
        with patch.dict(sys.modules,{'xbmc':host,'xbmcaddon':addons}),patch.object(service,'Actor',side_effect=AssertionError('early actor')):
            service.run()
        self.assertEqual(calls,[])

    def exercise_shutdown(self,failed):
        state={};events=[]
        class Actor:
            def __init__(self,*args):
                self.queue=Queue();self.ready=threading.Event();state['actor']=self
                self.startup_error=RuntimeError('failed startup') if failed else None
                def work():
                    self.ready.set()
                    if failed:return
                    request=self.queue.get(timeout=2);events.append(request.method)
                self.thread=threading.Thread(target=work);self.thread.daemon=True
            def start(self):self.thread.start();return self
            def call(self,*args):raise AssertionError('shutdown used unavailable RPC')
        host=types.ModuleType('xbmc');addons=types.ModuleType('xbmcaddon')
        host.getCondVisibility=lambda c:True
        host.Monitor=lambda:types.SimpleNamespace(abortRequested=lambda:False,waitForAbort=lambda s:True)
        monitor=types.SimpleNamespace(waitForAbort=lambda s:True,close=lambda:events.append('monitor.close'))
        with tempfile.TemporaryDirectory() as folder:
            addons.Addon=lambda ident:types.SimpleNamespace(getAddonInfo=lambda key:folder if key=='path' else '1.0.5.1')
            def save(path,data):state['port']=data['port']
            with patch.dict(sys.modules,{'xbmc':host,'xbmcaddon':addons}),patch.object(service,'Actor',Actor),patch.object(service,'translate_path',return_value=folder),patch.object(service,'load_json',return_value={'port':1}),patch.object(service,'adopt_gateway'),patch.object(service,'save_private',side_effect=save),patch.object(service,'lifecycle_monitor',return_value=monitor):
                service.run()
            self.assertFalse(state['actor'].thread.is_alive())
            with self.assertRaises(OSError):socket.create_connection(('127.0.0.1',state['port']),timeout=.2)
        self.assertIn('monitor.close',events)
        if not failed:self.assertEqual(events.count('shutdown'),1)

    def test_failed_actor_cannot_skip_HTTP_server_cleanup(self):self.exercise_shutdown(True)
    def test_live_actor_receives_one_shutdown_without_RPC_wait(self):self.exercise_shutdown(False)

    def test_service_declares_transport_dependency_in_both_Python_lines(self):
        for api in ('2.25.0','3.0.0'):
            service_manifest=build.manifest('service.teny.svet','1.0.5',api,'1.0.5')
            deps={n.get('addon'):n.get('version') for n in service_manifest.findall('./requires/import')}
            self.assertEqual(deps['service.teny.gateway'],'1.0.0')
            self.assertNotIn('script.teny.svet',deps)

if __name__=='__main__':unittest.main()
