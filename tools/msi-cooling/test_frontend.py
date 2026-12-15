"""Exercise notification timing, status, and curve display without touching the real fans."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

loader = importlib.machinery.SourceFileLoader('cooling_ui', str(Path(__file__).parent / 'bin/msi-cooling'))
spec = importlib.util.spec_from_loader(loader.name, loader)
ui = importlib.util.module_from_spec(spec)
loader.exec_module(ui)


class NotificationTests(unittest.TestCase):
    def test_mode_selection_does_not_wait_for_hardware_status(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            helper = base / 'helper'
            helper.touch()
            calls = []

            def fake_run(args, **kwargs):
                calls.append(args)
                return subprocess.CompletedProcess(args, 0, 'boost\n' if args[0].endswith('pkexec') else '73\n', '')

            with patch.object(ui, 'HELPER', helper), patch.object(ui, 'UI_STATE', base), \
                 patch.object(ui.subprocess, 'run', side_effect=fake_run), \
                 patch.object(ui, 'status', side_effect=AssertionError('Must not wait for sensor status')), \
                 patch.object(ui.time, 'sleep', side_effect=AssertionError('Must not poll')), \
                 patch.object(ui.sys, 'argv', ['msi-cooling', 'cycle']), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ui.main(), 0)
            self.assertEqual(len(calls), 2)
            self.assertIn('Boost selected', calls[1][-1])
            self.assertNotIn('RPM', calls[1][-1])

    def test_consecutive_selections_replace_previous_toast(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            helper = base / 'helper'
            helper.touch()
            modes = iter(['quiet', 'balanced', 'dynamic', 'boost'])
            notifications = []

            def fake_run(args, **kwargs):
                if args[0].endswith('pkexec'):
                    return subprocess.CompletedProcess(args, 0, next(modes) + '\n', '')
                notifications.append(args)
                return subprocess.CompletedProcess(args, 0, '81\n', '')

            with patch.object(ui, 'HELPER', helper), patch.object(ui, 'UI_STATE', base), \
                 patch.object(ui.subprocess, 'run', side_effect=fake_run), \
                 patch.object(ui.sys, 'argv', ['msi-cooling', 'cycle']), contextlib.redirect_stdout(io.StringIO()):
                for _ in range(4):
                    self.assertEqual(ui.main(), 0)
            ids = [args[args.index('-r') + 1] for args in notifications]
            self.assertEqual(ids, ['0', '81', '81', '81'])
            self.assertEqual([a[-1].splitlines()[0] for a in notifications],
                             ['Quiet selected', 'Balanced selected', 'Dynamic selected', 'Boost selected'])

    def test_old_notification_id_is_not_reused(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            f = base / 'notification-id'
            f.write_text('123')
            os.utime(f, (time.time() - 60, time.time() - 60))
            with patch.object(ui, 'UI_STATE', base), patch.object(ui.subprocess, 'run') as run:
                run.return_value = subprocess.CompletedProcess([], 0, '82\n', '')
                ui.notify('Balanced selected')
                args = run.call_args.args[0]
                self.assertEqual(args[args.index('-r') + 1], '0')

    def test_failed_selection_does_not_claim_success(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            helper = base / 'helper'
            helper.touch()

            def fake_run(args, **kwargs):
                return subprocess.CompletedProcess(args, 1, '', 'Service unavailable')

            with patch.object(ui, 'HELPER', helper), patch.object(ui, 'UI_STATE', base), \
                 patch.object(ui.subprocess, 'run', side_effect=fake_run), patch.object(ui, 'notify') as notify, \
                 patch.object(ui.sys, 'argv', ['msi-cooling', 'cycle']), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(ui.main(), 1)
                notify.assert_called_once_with('Service unavailable')

    def test_closed_lid_status(self):
        status = dict(mode='dynamic', stage='custom 60%', profile='power-saver',
                      boost=False, on_ac=False, battery_pct=14, lid_guard=True,
                      lid_sleep='pending', lid_sleep_in_s=32)
        self.assertIn('14% battery', ui.describe(status))
        self.assertIn('sleep check in 32s', ui.describe(status))
        status['lid_sleep'] = 'inhibited'
        self.assertIn('sleep inhibited', ui.describe(status))

    def test_status_reports_custom_target_ec_and_fan_mode(self):
        value = dict(mode='dynamic', stage='custom 68%', temperature=67, rpm=3900,
                     target_fan=68, ec_fan=67, fan_mode='advanced', profile='balanced', boost=False)
        text = ui.describe(value)
        self.assertIn('67°C', text)
        self.assertIn('3900 RPM', text)
        self.assertIn('68% target', text)
        self.assertIn('67% EC', text)
        self.assertIn('fan:advanced', text)
        self.assertIn('Boost OFF', text)

    def test_status_reports_cpu_gpu_and_rapl_when_present(self):
        value = dict(mode='dynamic', stage='cyclic boost 54%', temperature=78.5,
                     cpu_temperature=73, gpu_temperature=71, rpm=6400,
                     target_fan=83, ec_fan=100, fan_mode='auto', profile='power-saver',
                     rapl_w=[25, 36], boost=True)
        text = ui.describe(value)
        self.assertIn('CPU 73°C · GPU 71°C (load 78°C)', text)
        self.assertIn('25W/36W', text)

    def test_status_reports_plateau_power_turbo_and_ac_status(self):
        value = dict(mode='dynamic', stage='custom 72% · turbo-off · power-saver',
                     temperature=81.0, cpu_temperature=81.0, gpu_temperature=56.0,
                     temp_rate=1.2, rpm=3609, target_fan=72, ec_fan=72,
                     fan_mode='advanced', fan_plateau=True, profile='power-saver',
                     rapl_w=[16, 22], rapl_tau_s=2.0, pkg_power_w=15.8, no_turbo=True,
                     max_perf_pct=60, on_ac=True, boost=False)
        text = ui.describe(value)
        self.assertIn('+1.2°C/s', text)
        self.assertIn('3609 RPM (EC ceiling)', text)
        self.assertIn('15.8W / 16W/22W·2s', text)
        self.assertIn('turbo:off', text)
        self.assertIn('AC', text)

    def test_curve_command_formats_heat_curve(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            out = io.StringIO()
            with patch.object(ui, 'UI_STATE', base), \
                 patch.object(ui, 'status', return_value={'curve_temps': [48, 58, 66, 74, 82, 88],
                                                          'curve_speeds': [30, 42, 55, 68, 80, 90, 100],
                                                          'curve_active': True}), \
                 patch.object(ui, 'notify') as notify, \
                 patch.object(ui.sys, 'argv', ['msi-cooling', 'curve']), contextlib.redirect_stdout(out):
                self.assertEqual(ui.main(), 0)
            text = out.getvalue()
            self.assertIn('EC active', text)
            self.assertIn('<48°C: 30%', text)
            self.assertIn('>=88°C: 100%', text)
            notify.assert_called_once()


if __name__ == '__main__':
    unittest.main()
