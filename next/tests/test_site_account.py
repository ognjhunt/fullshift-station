"""Simulate only. No camera, arms, service install or network."""
from contextlib import ExitStack
from pathlib import Path, PurePosixPath
from threading import Event
from types import SimpleNamespace as NS
import tempfile
import unittest
from unittest.mock import Mock, patch

from station import app, site_account as site
from station.files import Trouble


class SiteTest(unittest.TestCase):
    def setUp(self):
        self.home = Path('/test/robots/fullshift')
        past = NS(_open=lambda: ['above', 'unlisted'], agreed=True, _cut=Mock(return_value=b'crop'))
        self.robot = NS(practice=False, home=self.home, over=Event(), bell=NS(past=past), phase='ready',
                        batch=NS(running=False, enough=False), interlock=Mock(return_value=True),
                        eyes=NS(peek=Mock(return_value=b'raw'), late=lambda n: []),
                        front=NS(start=Mock(), now=False, trouble=None), places=None, pair=NS(fault=None))
        self.app = NS(wanted='fullshift', joined=True, leaving=False, other=False, cut=False, done=Event(),
                      ask=None, post=Mock(), site=self.home, robot=self.robot)
        self.site = site.Site(self.app)
        self.site.device = 'dedicated'
        self.site.current = Mock(return_value=dict(id='site', key='secret'))
        self.site.poll()
        self.job = dict(id='job-' + 'a'*16, version=1, changed=False)
        mocks = ExitStack()
        self.addCleanup(mocks.close)
        self.assignment = mocks.enter_context(patch.object(site.approved, '_now', return_value=self.job))
        self.ask = mocks.enter_context(patch.object(site.fullshift, 'ask'))
        self.button = mocks.enter_context(patch.object(site, 'button'))
        self.permit = mocks.enter_context(patch.object(site.approved, 'permit'))
        self.action = dict(op='start', id='b'*32)

    def poll(self, **fields):
        self.ask.return_value = 200, dict(enabled=True, **fields)
        self.site.poll()
        return self.ask.call_args.args[3]

    def press(self):
        self.button.side_effect = [False, True]
        self.poll(request=self.action)

    @patch.object(site, 'Path', PurePosixPath)
    def test_background_uses_only_installed_path_and_never_opens_browser(self):
        unit = site.unit(['/tmp/Fullshift Station'], '')
        self.assertIn('ExecStart=:"/tmp/Fullshift Station" "--serve" "--background"', unit)
        self.assertNotIn('--open', unit)
        self.assertIn('FULLSHIFT_SITE_CAMERA=0', unit)
        with self.assertRaises(Trouble):
            site.unit(['/tmp/x\n[Service]'], '')
        with tempfile.TemporaryDirectory() as home, patch.object(app, 'data', return_value=Path(home)), \
                patch.object(app, 'serve') as serve, patch.object(app.sys, 'platform', 'linux'):
            app.main(['--serve', '--background'])
            serve.assert_called_once_with(background=True)
        with patch.object(site, 'install') as install:
            app.main(['--install-service', '/dev/example', '--enable-site-view'])
            install.assert_called_once_with('/dev/example', True)

    def test_only_fresh_confirmation_can_start_once(self):
        self.poll(execute=self.action)
        self.robot.front.start.assert_not_called()
        self.button.side_effect = [True, True, None]
        self.poll(request=self.action)
        self.assertNotIn('confirm', self.poll(execute=self.action))
        self.robot.front.start.assert_not_called()
        self.press()
        self.assertEqual(self.poll(execute=self.action)['confirm'], self.action['id'])
        self.permit.assert_called_once_with(self.robot)
        self.assertNotIn('confirm', self.poll(execute=self.action))
        self.robot.front.start.assert_called_once_with(clear=True)

    def test_lost_reply_changed_job_and_guard_block_start(self):
        self.press()
        self.poll()
        self.poll(execute=self.action)
        self.press()
        self.job['changed'] = True
        self.assertNotIn('confirm', self.poll(execute=self.action))
        self.job['changed'] = False
        self.press()
        self.robot.interlock.return_value = False
        self.poll(execute=self.action)
        self.robot.interlock.return_value = True
        self.press()
        self.permit.side_effect = Trouble('On hold')
        self.poll(execute=self.action)
        self.robot.front.start.assert_not_called()
        self.assertEqual(self.site.ack['result'], 'declined')

    def test_connect_only_for_specific_on_site_prompt(self):
        self.app.robot = None
        self.app.ask = dict(id=12, connectArms=True)
        self.action.update(op='connect')
        self.press()
        self.app.ask = dict(id=13, connectArms=True)
        self.poll(execute=self.action)
        self.app.post.assert_not_called()
        self.press()
        self.poll(execute=self.action)
        self.app.post.assert_called_once_with('answer', {'id':13})

    def test_pause_does_not_move_an_arm_or_clear_a_hold(self):
        self.robot.phase = 'held'
        self.poll(execute=self.action)
        self.robot.phase = 'running'
        self.poll(execute=dict(id='c'*32,op='pause'))
        self.assertTrue(self.robot.batch.enough)
        self.robot.front.start.assert_not_called()

    def test_only_authorized_cropped_camera_is_sent(self):
        watch = dict(id='w', view='above')
        with patch.dict(site.os.environ, FULLSHIFT_SITE_CAMERA='0'):
            self.poll(watch=watch)
            self.assertNotIn('frame', self.poll())
            self.robot.eyes.peek.assert_not_called()
        with patch.dict(site.os.environ, FULLSHIFT_SITE_CAMERA='1'):
            self.assertEqual(self.poll(watch=watch)['views'], ['above'])
            self.assertEqual(self.poll(watch=watch)['frame']['jpeg'], 'Y3JvcA==')
            self.robot.bell.past.agreed = False
            self.assertNotIn('frame', self.poll())
            self.robot.eyes.peek.assert_called_once()
