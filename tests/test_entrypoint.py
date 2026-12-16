import io
import sys
import unittest
from unittest.mock import patch
from quartet.app import main


class EntrypointTests(unittest.TestCase):
    def test_packaged_session_worker_routes_before_updater_or_gui(self):
        with patch.object(sys,'argv',['MapleQuartet','--session-worker']),patch.object(sys,'frozen',True,create=True),patch('quartet.session.worker_main') as worker,patch('quartet.update.startup') as update:
            main();worker.assert_called_once_with();update.assert_not_called()

    def test_packaged_broker_routes_before_updater_or_gui(self):
        with patch.object(sys,'argv',['MapleQuartet','--input-broker','123']),patch.object(sys,'frozen',True,create=True),patch('quartet.inputs.broker_entry') as broker,patch('quartet.update.startup') as update:
            main();broker.assert_called_once_with(123);update.assert_not_called()

    def test_diagnostics_do_not_update_or_acquire_a_controller_worker(self):
        with patch.object(sys,'argv',['MapleQuartet','--diagnostics']),patch.object(sys,'frozen',True,create=True),patch('quartet.app.report',return_value={'live_enabled':False}),patch('quartet.app.Instance') as instance,patch('quartet.update.startup') as update,patch('sys.stdout',new_callable=io.StringIO) as output:
            main();update.assert_not_called();instance.assert_not_called()
            self.assertIn('false',output.getvalue())


if __name__=='__main__':unittest.main()
