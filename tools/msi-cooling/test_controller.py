"""Policy, EC curve, and control tests use simulated temperatures and temporary files."""
import importlib.util
import json
import multiprocessing
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('cooling', Path(__file__).with_name('controller.py'))
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


def make_fake_ec_image(cpu_temp=55, fan_mode='auto'):
    img = bytearray(256)
    img[c.EC_CPU_TEMP_ADDR] = cpu_temp
    img[c.EC_FAN_MODE_ADDR] = c.EC_FAN_MODE_BYTES[fan_mode]
    orig_temps = [55, 64, 73, 76, 82, 88]
    orig_speeds = [49, 49, 48, 54, 60, 70, 85]
    img[c.EC_CPU_CURVE_TEMPS_ADDR:c.EC_CPU_CURVE_TEMPS_ADDR + 6] = bytes(orig_temps)
    img[c.EC_CPU_CURVE_SPEEDS_ADDR:c.EC_CPU_CURVE_SPEEDS_ADDR + 7] = bytes(orig_speeds)
    img[c.EC_GPU_CURVE_TEMPS_ADDR:c.EC_GPU_CURVE_TEMPS_ADDR + 6] = bytes(orig_temps)
    img[c.EC_GPU_CURVE_SPEEDS_ADDR:c.EC_GPU_CURVE_SPEEDS_ADDR + 7] = bytes(orig_speeds)
    return bytes(img)


class CoolingTests(unittest.TestCase):
    def test_lid_guard_and_ac_unplug(self):
        p = c.Policy()
        for i, ac in enumerate((True, False)):
            d = p.step('dynamic', 55, i * 2, closed_undocked=True, on_ac=ac)
            self.assertEqual((d.rapl_w, d.max_perf_pct, d.target_fan), ((12, 16), 50, 60))
            self.assertTrue(d.no_turbo)
            self.assertFalse(d.boost)
        d = p.step('dynamic', 50, 4, on_ac=False)
        self.assertFalse(d.no_turbo)
        self.assertNotEqual(d.rapl_w, c.CLOSED_RAPL_W)
        d = p.step('dynamic', 95, 6, closed_undocked=True, on_ac=False)
        self.assertEqual((d.tier, d.target_fan, d.boost, d.rapl_w),
                         ('emergency', 100, False, (12, 16)))

    def test_lid_firmware_fallback_and_manual_presets(self):
        p = c.Policy()
        d = p.step('dynamic', 51, 0, closed_undocked=True, ec_curve=False)
        self.assertEqual((d.fan_mode, d.target_fan, d.no_turbo), ('auto', None, True))
        for mode in ('balanced', 'quiet', 'boost'):
            self.assertEqual(p.step(mode, 50, 2, closed_undocked=True).boost, mode == 'boost')

    def test_battery_chassis_and_reserve(self):
        p = c.Policy()
        d = p.step('dynamic', 45, 0, on_ac=False, battery_pct=15)
        self.assertEqual((d.rapl_w, d.max_perf_pct), ((16, 22), 68))
        self.assertEqual(p.step('dynamic', 45, 2, on_ac=False, battery_pct=16).rapl_w, (20, 26))
        p.soak_temp = 56.2
        d = p.step('dynamic', 49, 4, on_ac=False)
        self.assertTrue(p.chassis_limit)
        self.assertEqual((d.rapl_w, d.max_perf_pct), ((16, 22), 68))
        self.assertGreaterEqual(d.target_fan, 55)
        p.soak_temp = 54.6
        p.step('dynamic', 49, 6, on_ac=False)
        self.assertFalse(p.chassis_limit)

    def test_lid_inputs_and_dock_uncertainty(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with patch.multiple(c, LID_ROOT=base, DRM=base, POWER_SUPPLY=base):
                self.assertIsNone(c.lid_closed())
                self.assertIsNone(c.external_display())
                self.assertIsNone(c.battery_percent())
                self.assertFalse(c.discharging())
                for path in ('LID0', 'card1-eDP-1', 'card1-HDMI-A-1', 'BAT1'):
                    (base / path).mkdir()
                lid = base / 'LID0/state'
                lid.write_text('state:  closed')
                self.assertTrue(c.lid_closed())
                lid.write_text('state: open')
                self.assertFalse(c.lid_closed())
                (base / 'BAT1/status').write_text('Discharging')
                (base / 'BAT1/capacity').write_text('17')
                self.assertTrue(c.discharging())
                self.assertEqual(c.battery_percent(), 17)
                (base / 'card1-eDP-1/status').write_text('connected')
                for state, expected in [('unknown', None), ('connected', True), ('disconnected', False)]:
                    (base / 'card1-HDMI-A-1/status').write_text(state)
                    self.assertIs(c.external_display(), expected)

    def test_resume_clock_and_uninterrupted_lid_grace(self):
        self.assertEqual(c.sleep_delta(50, 55, 10, 15), 0)
        self.assertEqual(c.sleep_delta(50, 245, 10, 15), 190)
        timer = c.LidTimer()
        with patch.object(c, 'request_lid_suspend', return_value='requested') as request:
            for t in range(0, 60, 2):
                timer.update(t, True)
            self.assertEqual(timer.update(60, False), (None, None))
            timer.update(62, True)
            self.assertEqual(timer.update(123, True), ('pending', 60))
            for t in range(125, 183, 2):
                timer.update(t, True)
            self.assertEqual(timer.update(183, True, resumed=True), ('pending', 60))
            for t in range(185, 243, 2):
                timer.update(t, True)
            request.assert_not_called()
            self.assertEqual(timer.update(243, True), ('requested', None))
            timer.update(245, True)
            request.assert_called_once()

    def test_sleep_checks_inhibitors_and_revalidates_inputs(self):
        def locks(mode):
            return json.dumps({'type': 'a(ssssuu)', 'data': [[['sleep:idle', 'app', '', mode, 1, 2]]]})
        with patch.multiple(c, configuration=lambda: {'mode': 'dynamic'},
                            on_ac_power=lambda: False, discharging=lambda: True,
                            external_display=lambda: False, lid_closed=lambda: True), patch.object(c, 'run') as run:
            for mode in ('block', 'block-weak'):
                run.return_value = locks(mode)
                self.assertEqual(c.request_lid_suspend(), 'inhibited')
            run.return_value = 'bad data'
            self.assertEqual(c.request_lid_suspend(), 'unavailable')
            run.return_value = locks('delay')
            for field, value in (('configuration', {'mode': 'quiet'}), ('lid_closed', False),
                                 ('on_ac_power', True), ('discharging', False),
                                 ('external_display', True), ('external_display', None)):
                with patch.object(c, field, return_value=value):
                    self.assertEqual(c.request_lid_suspend(), 'cancelled')
            self.assertTrue(all(x.args[0] == '/usr/bin/busctl' for x in run.call_args_list))
            self.assertEqual(c.request_lid_suspend(), 'requested')
            self.assertIn('--check-inhibitors=yes', run.call_args.args)
            self.assertEqual(run.call_args.args[-1], 'suspend')

    def test_failed_async_suspend_does_not_disarm_guard(self):
        timer = c.LidTimer()
        with patch.object(c, 'request_lid_suspend', return_value='requested') as request:
            for t in range(0, 120, 2):
                timer.update(t, True)
            request.assert_called_once()
            timer.update(120, True)
            self.assertEqual(request.call_count, 2)

    def test_inhibited_sleep_retries_after_full_grace(self):
        timer = c.LidTimer()
        with patch.object(c, 'request_lid_suspend', side_effect=['inhibited', 'requested']) as request:
            for t in range(0, 120, 2):
                state, remaining = timer.update(t, True)
            self.assertEqual((state, remaining), ('inhibited', 2))
            request.assert_called_once()
            self.assertEqual(timer.update(120, True), ('requested', None))

    def test_presets(self):
        p = c.Policy()
        q = p.step('quiet', 55, 0)
        self.assertEqual((q.profile, q.boost, q.fan_mode), ('power-saver', False, 'silent'))
        b = p.step('balanced', 55, 5)
        self.assertEqual((b.profile, b.boost, b.fan_mode), ('balanced', False, 'auto'))
        bo = p.step('boost', 55, 10)
        self.assertEqual((bo.profile, bo.boost, bo.fan_mode, bo.target_fan), ('balanced', True, 'auto', 100))

    def test_interpolate_curve(self):
        temps, speeds = c.DEFAULT_CURVE_TEMPS, c.DEFAULT_CURVE_SPEEDS
        self.assertEqual(c.interpolate_curve(35, temps, speeds), 30)
        self.assertEqual(c.interpolate_curve(36, temps, speeds), 30)
        for temp, expected in zip(temps, speeds[1:]):
            self.assertEqual(c.interpolate_curve(temp, temps, speeds), expected)
        self.assertEqual(c.interpolate_curve(68, temps, speeds), 60)
        self.assertEqual(c.interpolate_curve(95, temps, speeds), 100)

    def test_dynamic_custom_heat_curve_and_hysteresis(self):
        p = c.Policy()
        # Initial entry sets interpolated curve speed immediately (44% at 50C).
        d0 = p.step('dynamic', 50, 0, ec_curve=True)
        self.assertEqual((d0.profile, d0.boost, d0.fan_mode, d0.target_fan), ('balanced', False, 'advanced', 44))

        # Single-tick transient spike to 85C does not surge the fan.
        d1 = p.step('dynamic', 85, 5, ec_curve=True)
        self.assertEqual(d1.target_fan, 44)
        d2 = p.step('dynamic', 50, 10, ec_curve=True)
        self.assertEqual(d2.target_fan, 44)

        # Sustained 76C ramps smoothly up without triggering cooler_boost.
        p.step('dynamic', 76, 15, ec_curve=True)
        d4 = p.step('dynamic', 76, 20, ec_curve=True)
        self.assertGreaterEqual(d4.target_fan, 58)
        self.assertFalse(d4.boost)
        d5 = p.step('dynamic', 76, 25, ec_curve=True)
        self.assertGreaterEqual(d5.target_fan, 66)
        self.assertEqual((d5.profile, d5.boost, d5.fan_mode), ('balanced', False, 'advanced'))

        # Small oscillation inside 3C hysteresis band does not hunt downward.
        peak_fan = d5.target_fan
        d6 = p.step('dynamic', 71, 30, ec_curve=True)
        self.assertEqual(d6.target_fan, peak_fan)

        # Sustained drop cools smoothly down without abrupt drops and settles near 54-56% (60C + soak).
        steps = [p.step('dynamic', 60, 35 + i * 5, ec_curve=True).target_fan for i in range(14)]
        self.assertTrue(all(steps[i] >= steps[i + 1] for i in range(len(steps) - 1)))
        self.assertGreater(steps[0], steps[-1])
        self.assertLessEqual(abs(steps[-1] - 54), 3)

    def test_dynamic_sustained_high_heat_reduces_power_without_full_boost(self):
        p = c.Policy()
        p.step('dynamic', 73, 0, ec_curve=True)
        d = p.step('dynamic', 73, 4, ec_curve=True)
        self.assertEqual((d.profile, d.boost), ('balanced', False))
        d_hot = p.step('dynamic', 73, 9, ec_curve=True)
        self.assertEqual((d_hot.profile, d_hot.boost, d_hot.tier), ('power-saver', False, 'hot'))
        # Cools back to <= COOL_POWER_TEMP_C for 12s -> returns to balanced.
        p.step('dynamic', 58, 15, ec_curve=True)
        p.step('dynamic', 58, 30, ec_curve=True)
        d_cool = p.step('dynamic', 58, 45, ec_curve=True)
        self.assertEqual(d_cool.profile, 'balanced')
        self.assertFalse(d_cool.no_turbo)

    def test_fast_escalation_and_adaptive_cooldown(self):
        p = c.Policy()
        # Start warm (70C), then sustained 79C (warm-base jump is not spike-clamped):
        # filtered crosses 75C within two 2s ticks and immediately escalates to hot,
        # and 82C immediately escalates to throttle (no_turbo=True) without waiting 6-8s.
        p.step('dynamic', 70, 0, ec_curve=True)
        p.step('dynamic', 79, 2, ec_curve=True)
        d_hot = p.step('dynamic', 79, 4, ec_curve=True)
        self.assertEqual(d_hot.tier, 'hot')
        p.step('dynamic', 84, 6, ec_curve=True)
        d_thr = p.step('dynamic', 84, 8, ec_curve=True)
        self.assertEqual((d_thr.tier, d_thr.no_turbo, d_thr.rapl_tau_s), ('throttle', True, 2.0))

        # When load stops and CPU drops to 55C, adaptive cooldown decays filtered_temp quickly
        # and exits throttle after 12s hold without staying stuck for 30+s.
        p.step('dynamic', 55, 10, ec_curve=True)
        p.step('dynamic', 55, 16, ec_curve=True)
        d_mid = p.step('dynamic', 55, 22, ec_curve=True)
        self.assertLessEqual(p.filtered_temp, 66.0)
        d_exit = p.step('dynamic', 55, 36, ec_curve=True)
        self.assertFalse(d_exit.no_turbo)

    def test_dynamic_never_engages_cooler_boost_and_escalates_via_throttle(self):
        p = c.Policy()
        # Even when EC RPM plateaus around ~3600 RPM at 76-84C, Dynamic stays in advanced mode without Cooler Boost.
        for t in (0, 2, 4, 6, 8, 10, 20, 30):
            d = p.step('dynamic', 80, t, ec_curve=True, fan_rpm=3609)
            self.assertEqual((d.fan_mode, d.boost), ('advanced', False))
            self.assertTrue(d.stage.startswith('custom '))
            self.assertTrue(d.fan_plateau)

        # Even sustained >= 87C never turns on Cooler Boost; it caps turbo and drives custom EC curve to 100%.
        for t in (40, 42, 48, 52, 60):
            d_hot = p.step('dynamic', 87, t, ec_curve=True, fan_rpm=3609)
            self.assertFalse(d_hot.boost)
            self.assertEqual(d_hot.fan_mode, 'advanced')
        self.assertEqual((d_hot.profile, d_hot.tier, d_hot.target_fan, d_hot.no_turbo),
                         ('power-saver', 'throttle', 100, True))
        self.assertIn('turbo-off', d_hot.stage)

        # Exits throttle once cooled <= 68C for 12s.
        p.step('dynamic', 62, 70, ec_curve=True, fan_rpm=3500)
        p.step('dynamic', 62, 80, ec_curve=True, fan_rpm=3500)
        d_exit = p.step('dynamic', 62, 95, ec_curve=True, fan_rpm=3500)
        self.assertFalse(d_exit.no_turbo)
        self.assertEqual((d_exit.fan_mode, d_exit.boost), ('advanced', False))

    def test_raw_temp_guards_catch_bursts_without_false_tripping_spikes(self):
        p = c.Policy()
        p.step('dynamic', 52, 0, ec_curve=True)
        # Single-tick 80C spike steps warm briefly but does not trip hot/throttle.
        d1 = p.step('dynamic', 80, 5, ec_curve=True)
        self.assertEqual(d1.tier, 'warm')
        self.assertFalse(d1.no_turbo)
        d2 = p.step('dynamic', 52, 7, ec_curve=True)
        self.assertEqual(d2.tier, 'cool')

        # Sustained raw >= 78C for 3s trips hot; sustained raw >= 83C for 3s trips throttle.
        p.step('dynamic', 79, 10, ec_curve=True)
        d_hot = p.step('dynamic', 79, 13, ec_curve=True)
        self.assertEqual(d_hot.tier, 'hot')
        p.step('dynamic', 84, 15, ec_curve=True)
        d_thr = p.step('dynamic', 84, 18, ec_curve=True)
        self.assertEqual((d_thr.tier, d_thr.no_turbo, d_thr.rapl_w), ('throttle', True, (14, 19)))

    def test_chassis_soak_compensation(self):
        p = c.Policy()
        # Running steadily at 60C warms soak_temp over ~3 minutes, adding gentle fan bonus
        # and engaging warm tier to keep the aluminum chassis cool.
        d_start = p.step('dynamic', 60, 0, ec_curve=True, on_ac=True)
        self.assertEqual(d_start.target_fan, 54)
        for t in range(10, 300, 10):
            d_soaked = p.step('dynamic', 60, t, ec_curve=True, on_ac=True)
        self.assertGreaterEqual(p.soak_temp, 58.5)
        self.assertGreater(d_soaked.target_fan, d_start.target_fan)
        self.assertEqual(d_soaked.tier, 'warm')

    def test_quieter_ac_curve_keeps_settle_hold(self):
        p = c.Policy()
        self.assertEqual(p.step('dynamic', 44, 0).target_fan, 38)
        for t in (5, 10, 15):
            self.assertEqual(p.step('dynamic', 44, t, pkg_power_w=3).target_fan, 38)
        self.assertEqual(p.step('dynamic', 44, 20, pkg_power_w=8).target_fan, 36)
        self.assertEqual(p.step('dynamic', 44, 25, pkg_power_w=8).target_fan, 34)
        d = p.step('dynamic', 44, 30, pkg_power_w=8)
        self.assertEqual((d.target_fan, d.boost, d.rapl_w), (32, False, (26, 34)))
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)
        self.assertEqual(p.step('dynamic', 44, 35, pkg_power_w=8.1).target_fan, 32)
        self.assertIsNotNone(p.soak_power_proxy_c)
        self.assertGreater(p.soak_temp, 44)
        self.assertEqual(p.step('dynamic', 44, 40, pkg_power_w=11.9).target_fan, 32)
        self.assertEqual(p.step('dynamic', 44, 45, pkg_power_w=8.1).target_fan, 32)
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)

    def test_idle_power_bursts_do_not_toggle_ec_bins(self):
        p = c.Policy()
        for i, watts in enumerate([3, 8.2, 4.2, 9.5, 5.2, 4.1, 4.7, 7.5, 10.3, 3.4] * 3):
            d = p.step('dynamic', 44, i * 5, pkg_power_w=watts)
            self.assertEqual((d.target_fan, p.active_speeds[1], d.boost), (32, 32, False))
        self.assertEqual(p.step('dynamic', 44, 150, pkg_power_w=12).target_fan, 32)
        # Single-tick >= 20 W spike stays on the quieter AC curve; sustained load exits.
        self.assertEqual(p.step('dynamic', 44, 155, pkg_power_w=20).target_fan, 32)
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)
        self.assertEqual(p.step('dynamic', 44, 157, pkg_power_w=25).target_fan, 32)
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)
        self.assertEqual(p.step('dynamic', 44, 159, pkg_power_w=20).target_fan, 38)
        self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)
        # Hysteresis holds the standard curve until package power drops below 16 W.
        self.assertEqual(p.step('dynamic', 44, 164, pkg_power_w=18).target_fan, 38)
        self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)
        self.assertEqual(p.step('dynamic', 44, 169, pkg_power_w=15.9).target_fan, 38)
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)

    def test_short_high_power_burst_does_not_toggle_curve(self):
        p = c.Policy()
        p.step('dynamic', 56, 0, pkg_power_w=12.0)
        for t, temp, watts in ((5, 71, 33.3), (7, 67, 27.1), (9, 58, 12.0)):
            p.step('dynamic', temp, t, pkg_power_w=watts)
            self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)

    def test_idle_gpu_stays_quiet_and_hot_gpu_has_hysteresis(self):
        p = c.Policy()
        for t, gpu in ((0, 49), (5, 57), (10, 63)):
            p.step('dynamic', 56, t, pkg_power_w=12.0, gpu_temp=gpu)
            self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)
        d_hot = p.step('dynamic', 56, 15, pkg_power_w=12.0, gpu_temp=64)
        self.assertEqual((p.active_speeds, d_hot.tier), (c.DEFAULT_CURVE_SPEEDS, 'warm'))
        p.step('dynamic', 56, 20, pkg_power_w=12.0, gpu_temp=61)
        self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)
        p.step('dynamic', 56, 25, pkg_power_w=12.0, gpu_temp=60)
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)
        p.step('dynamic', 56, 30, pkg_power_w=12.0, gpu_temp=64)
        self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)
        p.step('dynamic', 56, 35, pkg_power_w=12.0, gpu_temp=None)
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)

    def test_idle_target_ignores_short_dip_and_limits_rebound(self):
        p = c.Policy()
        p.step('dynamic', 48, 0, pkg_power_w=21)
        p.step('dynamic', 48, 4, pkg_power_w=21)
        for t, temp, watts in [(9, 38, 2.2), (14, 48, 2.5), (19, 49, 8.2)]:
            d = p.step('dynamic', temp, t, pkg_power_w=watts)
            self.assertEqual(d.target_fan, 42)
        p = c.Policy()
        p.step('dynamic', 44, 0, pkg_power_w=3)
        self.assertEqual(p.step('dynamic', 50, 5, pkg_power_w=5).target_fan, 32)
        hot = p.step('dynamic', 95, 10, pkg_power_w=4)
        self.assertEqual((hot.tier, hot.target_fan, hot.boost), ('emergency', 100, False))
        self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)

    def test_idle_return_from_52c_and_reheating(self):
        p = c.Policy()
        self.assertEqual(p.step('dynamic', 52, 0, pkg_power_w=13).target_fan, 34)
        targets = [p.step('dynamic', 40, t, pkg_power_w=3).target_fan for t in range(5, 70, 5)]
        self.assertEqual(targets[:5], [34, 34, 34, 34, 32])
        self.assertTrue(all(0 <= a - b <= 2 for a, b in zip(targets, targets[1:])))
        self.assertLessEqual(targets[-1], 32)
        # Brief 62–68C blips must not flip off the quieter AC curve or reprogram EC bins.
        p.step('dynamic', 65, 70, pkg_power_w=3)
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)
        # Sustained 68C heat does take over with the standard curve and strong chassis floor.
        for t in (75, 80, 85, 90, 95):
            p.step('dynamic', 68, t, pkg_power_w=3)
        self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)
        p.soak_temp = 56.5
        d_hot = p.step('dynamic', 68, 100, pkg_power_w=3)
        self.assertTrue(p.chassis_limit)
        self.assertGreaterEqual(d_hot.target_fan, 60)
        self.assertFalse(d_hot.boost)
        # Once CPU cools to 44C / 3W, it returns to the quieter AC curve (40% while filtered temp decays).
        d_cool = p.step('dynamic', 44, 105, pkg_power_w=3)
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)
        self.assertEqual(d_cool.target_fan, 40)
        self.assertFalse(d_cool.boost)

    def test_desktop_ac_curve_keeps_cpu_performance_and_heat_tracking(self):
        for temp, expected in ((44, 32), (52, 34), (54, 36), (56, 37), (58, 38), (60, 40)):
            with self.subTest(temp=temp):
                p = c.Policy()
                p.step('dynamic', temp, 0, pkg_power_w=14)
                d = p.step('dynamic', temp, 5, pkg_power_w=14)
                self.assertEqual((d.target_fan, d.boost), (expected, False))
                self.assertEqual((d.profile, d.epp, d.max_perf_pct, d.no_turbo),
                                 ('balanced', 'balance_power', 90, False))
                self.assertEqual((d.rapl_w, d.rapl_tau_s), ((26, 34), 5.0))
                self.assertAlmostEqual(p.soak_power_proxy_c, 56.7)

    def test_moderate_ac_chassis_floor_and_full_cooling(self):
        p = c.Policy()
        self.assertEqual(p.step('dynamic', 54, 0, pkg_power_w=14).target_fan, 36)
        t = 0
        # Climbing onto the quiet chassis floor glides smoothly at <= 2 points per sample.
        p.soak_temp = 55.5
        d = p.step('dynamic', 54, t := t + 5, pkg_power_w=14)
        self.assertEqual(d.target_fan, 38)
        for soak, target in ((55.5, 38), (56, 38), (56.5, 39), (57, 40), (58, 42), (60, 46), (62, 48)):
            with self.subTest(soak=soak):
                for _ in range(4):
                    p.soak_temp = soak
                    d = p.step('dynamic', 54, t := t + 5, pkg_power_w=14)
                self.assertTrue(p.chassis_limit)
                self.assertEqual((d.tier, d.target_fan, d.boost), ('warm', target, False))
                self.assertEqual((d.rapl_w, d.rapl_tau_s, d.max_perf_pct, d.no_turbo),
                                 ((17, 23), 3.0, 74, False))
        # Releasing from 55.5 -> 54.9 stays flat on the quiet floor instead of jumping up.
        p.soak_temp = 55.5
        p.target_pct = 38
        p.step('dynamic', 54, t := t + 5, pkg_power_w=14)
        p.soak_temp = 54.9
        d_rel = p.step('dynamic', 54, t := t + 5, pkg_power_w=14)
        self.assertTrue(p.chassis_limit)
        self.assertEqual(d_rel.target_fan, 38)
        p.soak_temp = 54.8
        p.step('dynamic', 54, t, pkg_power_w=14)
        self.assertFalse(p.chassis_limit)

    def test_single_62c_spike_while_warm_keeps_quiet_ac_curve(self):
        p = c.Policy()
        p.step('dynamic', 56, 0, pkg_power_w=12.3)
        p.soak_temp = 56.3
        for t in (5, 10, 15):
            d = p.step('dynamic', 56, t, pkg_power_w=12.3)
        self.assertEqual((p.active_speeds, d.target_fan), (c.QUIET_AC_SPEEDS, 39))
        # Single-tick 65C spike must not switch curve bins or jump the floor to 59%.
        d_spk = p.step('dynamic', 65, 20, pkg_power_w=9.5)
        self.assertEqual(p.active_speeds, c.QUIET_AC_SPEEDS)
        self.assertLessEqual(d_spk.target_fan, 41)
        self.assertFalse(d_spk.boost)
        # Raw >= 74C still escalates immediately to the standard curve.
        d_raw = p.step('dynamic', 74, 25, pkg_power_w=12.3)
        self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)
        self.assertGreaterEqual(d_raw.target_fan, 58)

    def test_high_load_gpu_and_battery_keep_stronger_chassis_floor(self):
        for options in (dict(pkg_power_w=20), dict(gpu_temp=c.QUIET_AC_GPU_EXIT_TEMP_C), dict(on_ac=False),
                        dict(closed_undocked=True), dict(allow_quiet_curve=False)):
            with self.subTest(options=options):
                p = c.Policy()
                p.step('dynamic', 54, 0, pkg_power_w=12)
                p.soak_temp = 56.5
                d = p.step('dynamic', 54, 0, **{'pkg_power_w': 14, **options})
                if options.get('pkg_power_w') == 20:
                    d = p.step('dynamic', 54, c.QUIET_AC_POWER_HOLD_S, **{'pkg_power_w': 14, **options})
                self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)
                self.assertEqual((d.target_fan, d.boost), (60, False))

    def test_forecast_and_stall_override_quieter_ac(self):
        p = c.Policy()
        p.step('dynamic', 60, 0, pkg_power_w=14, fan_rpm=2200)
        p.step('dynamic', 67, 5, pkg_power_w=14, fan_rpm=2200)
        p.step('dynamic', 67, 10, pkg_power_w=14, fan_rpm=2200)
        self.assertGreaterEqual(p.control_temp, c.QUIET_AC_EXIT_TEMP_C)
        self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)
        p = c.Policy()
        p.step('dynamic', 54, 0, pkg_power_w=14, fan_rpm=2200)
        d = p.step('dynamic', 54, 5, pkg_power_w=14, fan_rpm=0)
        self.assertGreaterEqual(d.target_fan, 45)
        p.step('dynamic', 54, 10, pkg_power_w=14, fan_rpm=0)
        d = p.step('dynamic', 54, 22, pkg_power_w=14, fan_rpm=0)
        self.assertEqual((d.tier, d.target_fan, d.boost), ('emergency', 100, False))

    def test_quiet_curve_exclusions(self):
        for options in (dict(on_ac=False, battery_pct=15), dict(closed_undocked=True),
                        dict(gpu_temp=c.QUIET_AC_GPU_EXIT_TEMP_C), dict(pkg_power_w=None),
                        dict(pkg_power_w=float('nan')), dict(allow_quiet_curve=False), dict(fan_rpm=0)):
            with self.subTest(options=options):
                p = c.Policy()
                p.step('dynamic', 44, 0, pkg_power_w=3)
                d = p.step('dynamic', 44, 5, **{'pkg_power_w': 3, **options})
                self.assertEqual(p.active_speeds, c.DEFAULT_CURVE_SPEEDS)
                self.assertGreaterEqual(d.target_fan, 38)
                self.assertFalse(d.boost)
        custom = c.Policy(speeds=(35, 41, 47, 54, 60, 80, 100))
        self.assertEqual(custom.step('dynamic', 44, 0, pkg_power_w=3).target_fan, 41)
        for temp, target in zip(c.DEFAULT_CURVE_TEMPS[3:], c.DEFAULT_CURVE_SPEEDS[4:]):
            self.assertEqual(c.Policy().step('dynamic', temp, 0, pkg_power_w=3).target_fan, target)

    def test_idle_ac_releases_chassis_floor_without_54c_pin(self):
        p = c.Policy()
        p.step('dynamic', 42, 0, ec_curve=True, on_ac=True, pkg_power_w=2.5)
        # Seed a warm chassis state like after a real workload ends.
        for t in (2, 4, 6, 8, 10, 12, 14):
            p.soak_temp = 56.0
            d_warm = p.step('dynamic', 42, t, ec_curve=True, on_ac=True, pkg_power_w=2.5)
        self.assertIsNone(p.soak_power_proxy_c)
        self.assertTrue(p.chassis_limit)
        self.assertEqual(d_warm.target_fan, 38)
        # Once idle at 42C / 2.5W, soak_temp must decay well below 54C and fan must drop to quiet curve.
        for t in range(16, 196, 2):
            d_idle = p.step('dynamic', 42, t, ec_curve=True, on_ac=True, pkg_power_w=2.5)
        self.assertIsNone(p.soak_power_proxy_c)
        self.assertLess(p.soak_temp, 50.0)
        self.assertFalse(p.chassis_limit)
        self.assertLessEqual(d_idle.target_fan, 32)

        # Sustained load above 8W still engages the package-power soak proxy and quiet chassis cooling.
        for t in range(196, 910, 10):
            d_load = p.step('dynamic', 54, t, ec_curve=True, on_ac=True, pkg_power_w=12.2)
        self.assertIsNotNone(p.soak_power_proxy_c)
        self.assertGreaterEqual(p.soak_power_proxy_c, 55.8)
        self.assertTrue(p.chassis_limit)
        self.assertEqual(d_load.target_fan, 38)

    def test_predictive_lead_and_pstate_ladder(self):
        p = c.Policy()
        d0 = p.step('dynamic', 55, 0, ec_curve=True, on_ac=True)
        self.assertEqual((d0.tier, d0.epp, d0.max_perf_pct, d0.no_turbo, d0.rapl_w, d0.rapl_tau_s),
                         ('cool', 'balance_power', 90, False, (26, 34), 5.0))
        # Rapid sustained heating activates predictive dT/dt lead and steps into warm CPU tier.
        p.step('dynamic', 61, 2, ec_curve=True, on_ac=True)
        d2 = p.step('dynamic', 67, 4, ec_curve=True, on_ac=True)
        self.assertGreater(p.temp_rate, c.PREDICTIVE_LEAD_MIN_RATE)
        self.assertGreater(p.control_temp, p.filtered_temp)
        self.assertEqual(d2.tier, 'warm')
        self.assertEqual((d2.epp, d2.max_perf_pct, d2.hwp_dynamic_boost, d2.rapl_w, d2.rapl_tau_s),
                         ('balance_power', 78, False, (20, 27), 4.0))

        # On battery, limits tighten automatically even at cool/warm temps.
        p_bat = c.Policy()
        db = p_bat.step('dynamic', 57, 0, ec_curve=True, on_ac=False)
        self.assertEqual((db.tier, db.profile, db.epp, db.max_perf_pct, db.rapl_w, db.rapl_tau_s),
                         ('warm', 'power-saver', 'power', 68, (16, 22), 3.0))

    def test_fan_stall_protection_and_recovery(self):
        p = c.Policy()
        p.step('dynamic', 65, 0, ec_curve=True, fan_rpm=3200)
        self.assertFalse(p.step('dynamic', 65, 5, ec_curve=True, fan_rpm=0).tier == 'emergency')
        d_fault = p.step('dynamic', 65, 18, ec_curve=True, fan_rpm=0)
        self.assertTrue(p.emergency)
        self.assertFalse(d_fault.boost)
        self.assertEqual((d_fault.fan_mode, d_fault.target_fan), ('advanced', 100))
        self.assertEqual(d_fault.stage, 'fan fault protection')
        # Recovers once fan RPM returns and minimum protection window passes.
        p.step('dynamic', 65, 30, ec_curve=True, fan_rpm=3200)
        p.step('dynamic', 65, 65, ec_curve=True, fan_rpm=3200)
        p.step('dynamic', 65, 80, ec_curve=True, fan_rpm=3200)
        self.assertFalse(p.emergency)

    def test_pstate_backup_apply_and_restore(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            pstate, cpufreq, state = base / 'pstate', base / 'cpufreq', base / 'state'
            policy0 = cpufreq / 'policy0'
            pstate.mkdir()
            policy0.mkdir(parents=True)
            state.mkdir()
            (pstate / 'max_perf_pct').write_text('100\n')
            (pstate / 'no_turbo').write_text('0\n')
            (pstate / 'hwp_dynamic_boost').write_text('1\n')
            (policy0 / 'energy_performance_available_preferences').write_text(
                'default performance balance_performance balance_power power\n'
            )
            (policy0 / 'energy_performance_preference').write_text('balance_performance\n')
            with patch.object(c, 'PSTATE', pstate), patch.object(c, 'CPUFREQ', cpufreq), \
                 patch.object(c, 'PSTATE_BACKUP', state / 'pstate-backup.json'):
                c.apply_pstate('power', 74, True, False)
                self.assertEqual((pstate / 'max_perf_pct').read_text().strip(), '74')
                self.assertEqual((pstate / 'no_turbo').read_text().strip(), '1')
                self.assertEqual((pstate / 'hwp_dynamic_boost').read_text().strip(), '0')
                self.assertEqual((policy0 / 'energy_performance_preference').read_text().strip(), 'power')
                c.restore_pstate()
                self.assertEqual((pstate / 'max_perf_pct').read_text().strip(), '100')
                self.assertEqual((pstate / 'no_turbo').read_text().strip(), '0')
                self.assertEqual((pstate / 'hwp_dynamic_boost').read_text().strip(), '1')
                self.assertEqual((policy0 / 'energy_performance_preference').read_text().strip(), 'balance_performance')

    def test_on_ac_power_detection(self):
        with tempfile.TemporaryDirectory() as d:
            ps = Path(d)
            (ps / 'ADP1').mkdir()
            (ps / 'ADP1/type').write_text('Mains\n')
            (ps / 'ADP1/online').write_text('1\n')
            with patch.object(c, 'POWER_SUPPLY', ps):
                self.assertTrue(c.on_ac_power())
                (ps / 'ADP1/online').write_text('0\n')
                self.assertFalse(c.on_ac_power())

    def test_compute_pkg_power_w_and_wraparound(self):
        self.assertEqual(c.compute_pkg_power_w(10_000_000, 50_000_000, 2.0), 20.0)
        # Wraparound across max_energy_range_uj = 100_000_000 uJ -> delta 30_000_000 uJ over 2s = 15.0 W
        self.assertEqual(c.compute_pkg_power_w(90_000_000, 20_000_000, 2.0, wrap_uj=100_000_000), 15.0)
        self.assertIsNone(c.compute_pkg_power_w(10_000_000, 20_000_000, 0.05))

    def test_rapl_backup_apply_and_restore(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            rapl, state = base / 'rapl', base / 'state'
            rapl.mkdir()
            state.mkdir()
            (rapl / 'constraint_0_power_limit_uw').write_text('200000000\n')
            (rapl / 'constraint_1_power_limit_uw').write_text('200000000\n')
            (rapl / 'constraint_0_time_window_us').write_text('27983872\n')
            with patch.object(c, 'RAPL', rapl), patch.object(c, 'RAPL_BACKUP', state / 'rapl-backup.json'):
                c.apply_rapl(26, 35, tau1_s=6.0)
                self.assertEqual((rapl / 'constraint_0_power_limit_uw').read_text().strip(), '26000000')
                self.assertEqual((rapl / 'constraint_1_power_limit_uw').read_text().strip(), '35000000')
                self.assertEqual((rapl / 'constraint_0_time_window_us').read_text().strip(), '6000000')
                c.restore_rapl()
                self.assertEqual((rapl / 'constraint_0_power_limit_uw').read_text().strip(), '200000000')
                self.assertEqual((rapl / 'constraint_1_power_limit_uw').read_text().strip(), '200000000')
                self.assertEqual((rapl / 'constraint_0_time_window_us').read_text().strip(), '27983872')

    def test_effective_temperature_and_gpu_curve_weighting(self):
        self.assertEqual(c.effective_temperature(68, None), 68)
        self.assertEqual(c.effective_temperature(68, 45), 68)
        # Active GPU at 70C weighs +5C (75C) plus shared-heatsink bonus when CPU is also warm.
        self.assertEqual(c.effective_temperature(68, 70), 77.5)
        self.assertEqual(c.effective_temperature(78, 75), 84.0)
        self.assertEqual(c.gpu_curve_temps(c.DEFAULT_CURVE_TEMPS), (40, 48, 56, 64, 72, 80))

    def test_fallback_mode_without_ec_curve(self):
        p = c.Policy()
        d0 = p.step('dynamic', 45, 0, ec_curve=False)
        self.assertEqual((d0.fan_mode, d0.boost, d0.target_fan), ('auto', False, None))
        p.step('dynamic', 72, 5, ec_curve=False)
        p.step('dynamic', 72, 15, ec_curve=False)
        p.step('dynamic', 72, 26, ec_curve=False)
        d_hot = p.step('dynamic', 72, 36, ec_curve=False)
        self.assertEqual((d_hot.fan_mode, d_hot.boost, d_hot.profile), ('auto', False, 'power-saver'))
        d_thr = p.step('dynamic', 89, 42, ec_curve=False)
        self.assertEqual((d_thr.fan_mode, d_thr.boost, d_thr.no_turbo), ('auto', False, True))

    def test_manual_mode_change_cancels_boost(self):
        p = c.Policy()
        p.step('boost', 60, 0, ec_curve=False)
        d = p.step('dynamic', 60, 5, ec_curve=False)
        self.assertFalse(d.boost)
        self.assertEqual(d.fan_mode, 'auto')

    def test_manual_quiet_stays_unboosted(self):
        p = c.Policy()
        p.step('dynamic', 89, 0, ec_curve=False)
        p.step('dynamic', 89, 5, ec_curve=False)
        self.assertEqual(p.step('quiet', 80, 10, ec_curve=False)[:2], ('power-saver', False))

    def test_emergency_overrides_quiet_and_survives_mode_change(self):
        p = c.Policy()
        d0 = p.step('quiet', 92, 0)
        self.assertEqual((d0.profile, d0.boost, d0.fan_mode, d0.target_fan), ('power-saver', False, 'advanced', 100))
        self.assertTrue(p.emergency)
        d1 = p.step('balanced', 82, 5)
        self.assertEqual((d1.profile, d1.boost, d1.tier), ('power-saver', False, 'emergency'))
        p.step('balanced', 76, 10)
        self.assertTrue(p.step('balanced', 76, 40).tier == 'emergency')
        d_rec = p.step('balanced', 76, 60)
        self.assertEqual((d_rec.profile, d_rec.boost), ('balanced', False))
        self.assertFalse(p.emergency)

    def test_missing_sensor_and_recovery(self):
        p = c.Policy()
        p.step('dynamic', 60, 0)
        self.assertFalse(p.emergency)
        self.assertFalse(p.step('dynamic', None, 5).tier == 'emergency')
        self.assertFalse(p.step('dynamic', None, 10).tier == 'emergency')
        d_em = p.step('dynamic', None, 15)
        self.assertEqual((d_em.profile, d_em.boost, d_em.tier), ('power-saver', False, 'emergency'))
        p.step('dynamic', 60, 20)
        self.assertTrue(p.emergency)
        p.step('dynamic', 60, 50)
        self.assertTrue(p.emergency)
        p.step('dynamic', 60, 75)
        self.assertFalse(p.emergency)

    def test_curve_validation(self):
        temps, speeds = c.validate_curve([45, 55, 65, 75, 82, 88], [30, 40, 50, 65, 80, 90, 100])
        self.assertEqual(len(temps), 6)
        self.assertEqual(len(speeds), 7)
        with self.assertRaises(ValueError):
            c.validate_curve([50, 50, 65, 75, 82, 88], [30, 40, 50, 65, 80, 90, 100])
        with self.assertRaises(ValueError):
            c.validate_curve([45, 55, 65, 75, 82, 88], [30, 40, 50, 65, 80, 90, 75])

    def test_toggle_returns_to_each_previous_preset(self):
        for mode in c.MODES[:-1]:
            initial = {'mode': mode, 'return_mode': 'dynamic'}
            boost = c.next_configuration(initial, 'toggle')
            self.assertEqual(boost, {'mode': 'boost', 'return_mode': mode})
            self.assertEqual(c.next_configuration(boost, 'toggle')['mode'], mode)
            self.assertEqual(initial['mode'], mode)

    def test_cycle_and_reject_arbitrary_command(self):
        value = {'mode': 'quiet', 'return_mode': 'dynamic'}
        for expected in ['balanced', 'dynamic', 'quiet', 'balanced']:
            value = c.next_configuration(value, 'cycle')
            self.assertEqual(value['mode'], expected)
        # Cycling while manually in Boost returns to Dynamic instead of re-entering Boost.
        value = c.next_configuration({'mode': 'boost', 'return_mode': 'quiet'}, 'cycle')
        self.assertEqual(value['mode'], 'dynamic')
        with self.assertRaises(ValueError):
            c.next_configuration(value, '/bin/sh')

    def test_ec_probe_rejects_unknown_firmware(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            ec, ec_io = base / 'ec', base / 'ec0_io'
            ec.mkdir()
            (ec / 'cpu').mkdir()
            (ec / 'available_fan_modes').write_text('auto\nsilent\nadvanced\n')
            (ec / 'fw_version').write_text('15F2EMS1.100\n')
            (ec / 'fan_mode').write_text('auto\n')
            (ec / 'cpu/realtime_temperature').write_text('55\n')
            ec_io.write_bytes(make_fake_ec_image())
            with patch.object(c, 'EC', ec), patch.object(c, 'EC_IO', ec_io):
                self.assertFalse(c.probe_ec_curve()['available'])

    def test_control_write_and_status_atomic_save(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c, 'EC', Path(d)):
            control = Path(d) / 'cooler_boost'
            control.write_text('off\n')
            c.set_control('cooler_boost', 'on')
            self.assertEqual(control.read_text(), 'on\n')
            c.set_control('cooler_boost', 'off')
            self.assertEqual(control.read_text(), 'off\n')
            status = Path(d) / 'status.json'
            c.save(status, {'mode': 'dynamic'})
            self.assertEqual(json.loads(status.read_text()), {'mode': 'dynamic'})

    def test_daemon_applies_custom_ec_curve_modes_and_restores(self):
        # Real daemon loop, simulated EC image, atomic state files; all hardware and D-Bus are fake.
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            runtime, state, ec = base / 'run', base / 'state', base / 'ec'
            for p in (runtime, state, ec, ec / 'cpu', ec / 'gpu'):
                p.mkdir()
            (ec / 'available_fan_modes').write_text('auto\nsilent\nadvanced\n')
            (ec / 'fw_version').write_text('16R6EMS1.104\n')
            (ec / 'fan_mode').write_text('auto\n')
            (ec / 'cooler_boost').write_text('off\n')
            (ec / 'cpu/realtime_temperature').write_text('68\n')
            (ec / 'cpu/realtime_fan_speed').write_text('68\n')
            (ec / 'gpu/realtime_temperature').write_text('0\n')
            ec_io = base / 'ec0_io'
            orig_img = make_fake_ec_image(cpu_temp=68, fan_mode='auto')
            ec_io.write_bytes(orig_img)
            profile = base / 'profile'
            profile.write_text('balanced')
            status = runtime / 'status.json'
            config = state / 'mode.json'
            backup = state / 'ec-curve-backup.json'
            curve_cfg = state / 'curve.json'
            rapl = base / 'rapl'
            pstate = base / 'pstate'
            cpufreq = base / 'cpufreq'
            rapl.mkdir()
            pstate.mkdir()
            (cpufreq / 'policy0').mkdir(parents=True)
            (rapl / 'constraint_0_power_limit_uw').write_text('200000000\n')
            (rapl / 'constraint_1_power_limit_uw').write_text('200000000\n')
            (pstate / 'max_perf_pct').write_text('100\n')
            (pstate / 'no_turbo').write_text('0\n')
            (pstate / 'hwp_dynamic_boost').write_text('1\n')
            (cpufreq / 'policy0/energy_performance_preference').write_text('balance_performance\n')
            real_sleep = time.sleep
            patches = dict(
                RUNTIME=runtime, STATE=state, EC=ec, EC_IO=ec_io,
                RAPL=rapl, RAPL_BACKUP=state / 'rapl-backup.json',
                PSTATE=pstate, CPUFREQ=cpufreq, PSTATE_BACKUP=state / 'pstate-backup.json',
                CONFIG=config, STATUS=status, EC_CURVE_BACKUP=backup, CURVE_CONFIG=curve_cfg,
                temperature=lambda: 44 if (base / 'idle').exists() else 68,
                gpu_temperature=lambda: None, rpm=lambda: 3600,
                lid_closed=lambda: (base / 'closed').exists(), battery_percent=lambda: 50,
                external_display=lambda: False, discharging=lambda: True,
                request_lid_suspend=lambda: 'inhibited', LID_SLEEP_DELAY_S=0.05,
                on_ac_power=lambda: not (base / 'unplugged').exists(), cpu_freq_mhz=lambda: 3100,
                package_energy_uj=lambda: None, compute_pkg_power_w=lambda *args: 3.0,
                profile_get=lambda: profile.read_text(),
                profile_set=lambda value: profile.write_text(value),
            )

            def worker():
                with patch.object(c.time, 'sleep', lambda delay: real_sleep(min(delay, .01))):
                    c.daemon()

            def wait_for(predicate):
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    try:
                        value = json.loads(status.read_text())
                        if predicate(value):
                            return value
                    except (OSError, ValueError):
                        pass
                    real_sleep(.02)
                self.fail('Daemon did not reach expected state')

            with patch.multiple(c, **patches):
                proc = multiprocessing.get_context('fork').Process(target=worker)
                proc.start()
                try:
                    s = wait_for(lambda v: v.get('mode') == 'dynamic' and v.get('fan_mode') == 'advanced')
                    self.assertEqual(s['target_fan'], 60)
                    self.assertTrue(s['curve_active'])
                    self.assertTrue(s['fan_plateau'])
                    self.assertEqual(s['tier'], 'warm')
                    self.assertEqual((pstate / 'max_perf_pct').read_text().strip(), '78')
                    self.assertEqual((ec / 'fan_mode').read_text().strip(), 'advanced')
                    img = ec_io.read_bytes()
                    self.assertEqual(list(img[c.EC_CPU_CURVE_TEMPS_ADDR:c.EC_CPU_CURVE_TEMPS_ADDR + 6]),
                                     list(c.DEFAULT_CURVE_TEMPS))
                    self.assertEqual(list(img[c.EC_CPU_CURVE_SPEEDS_ADDR:c.EC_CPU_CURVE_SPEEDS_ADDR + 7]),
                                     [60, 60, 60, 60, 60, 80, 100])

                    (base / 'closed').touch()
                    guarded = wait_for(lambda v: v.get('lid_guard'))
                    self.assertIsNone(guarded['lid_sleep'])
                    self.assertEqual(guarded['rapl_w'], [12, 16])
                    self.assertTrue(guarded['no_turbo'])
                    self.assertFalse(guarded['boost'])
                    (base / 'unplugged').touch()
                    wait_for(lambda v: v.get('lid_sleep') == 'inhibited')
                    (base / 'closed').unlink()
                    opened = wait_for(lambda v: v.get('lid_guard') is False)
                    self.assertIsNone(opened['lid_sleep'])
                    self.assertFalse(opened['no_turbo'])
                    (base / 'unplugged').unlink()

                    c.save(config, {'mode': 'quiet', 'return_mode': 'dynamic'})
                    wait_for(lambda v: v.get('mode') == 'quiet' and v.get('profile') == 'power-saver')
                    self.assertEqual((ec / 'fan_mode').read_text().strip(), 'silent')
                    self.assertEqual(profile.read_text(), 'power-saver')
                    self.assertEqual((pstate / 'no_turbo').read_text().strip(), '1')

                    (base / 'idle').touch()
                    c.save(config, {'mode': 'dynamic', 'return_mode': 'dynamic'})
                    idle = wait_for(lambda v: v.get('target_fan') == 32)
                    self.assertEqual(idle['curve_speeds'], [30, 32, 34, 40, 52, 76, 100])
                    img = ec_io.read_bytes()
                    for addr in (c.EC_CPU_CURVE_SPEEDS_ADDR, c.EC_GPU_CURVE_SPEEDS_ADDR):
                        self.assertEqual(list(img[addr:addr + 7]), [32, 32, 34, 40, 52, 76, 100])
                    c.save(curve_cfg, {'temps': c.DEFAULT_CURVE_TEMPS, 'speeds': c.DEFAULT_CURVE_SPEEDS})
                    wait_for(lambda v: v.get('target_fan') == 38)

                    c.save(config, {'mode': 'boost', 'return_mode': 'quiet'})
                    wait_for(lambda v: v.get('mode') == 'boost' and v.get('boost') is True)
                    self.assertEqual((ec / 'cooler_boost').read_text().strip(), 'on')
                    self.assertEqual((pstate / 'no_turbo').read_text().strip(), '0')
                finally:
                    proc.terminate()
                    proc.join(timeout=3)
                    if proc.is_alive():
                        proc.kill()
                        proc.join()
                self.assertEqual(proc.exitcode, 0)
                c.restore()
                self.assertEqual(profile.read_text(), 'balanced')
                self.assertEqual((ec / 'cooler_boost').read_text().strip(), 'off')
                self.assertEqual((ec / 'fan_mode').read_text().strip(), 'auto')
                self.assertEqual((pstate / 'max_perf_pct').read_text().strip(), '100')
                self.assertEqual(ec_io.read_bytes()[c.EC_CPU_CURVE_SPEEDS_ADDR:c.EC_CPU_CURVE_SPEEDS_ADDR + 7],
                                 orig_img[c.EC_CPU_CURVE_SPEEDS_ADDR:c.EC_CPU_CURVE_SPEEDS_ADDR + 7])
                self.assertFalse(status.exists())

    def test_ec_write_blocks_batches_span_and_skips_noop(self):
        with tempfile.TemporaryDirectory() as d:
            ec_io = Path(d) / 'ec0_io'
            ec_io.write_bytes(make_fake_ec_image())
            read_ranges = []
            orig_open = Path.open

            class CountingFile:
                def __init__(self, f):
                    self._f = f
                    self._pos = 0

                def seek(self, offset):
                    self._pos = offset
                    return self._f.seek(offset)

                def read(self, n=-1):
                    read_ranges.append((self._pos, n))
                    data = self._f.read(n)
                    self._pos += len(data)
                    return data

                def write(self, b):
                    res = self._f.write(b)
                    self._pos += len(b)
                    return res

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return self._f.__exit__(*args)

            def tracked_open(self, mode='r', *args, **kwargs):
                f = orig_open(self, mode, *args, **kwargs)
                return CountingFile(f) if self == ec_io else f

            with patch.object(c, 'EC_IO', ec_io), patch.object(Path, 'open', tracked_open):
                c.apply_ec_curve(c.DEFAULT_CURVE_TEMPS, c.DEFAULT_CURVE_SPEEDS, 68, has_gpu_curve=True)
                # Initial apply: one span read (39 bytes) + one span verify (39 bytes).
                self.assertEqual(read_ranges, [(0x6A, 39), (0x6A, 39)])
                read_ranges.clear()
                # Re-applying identical values does one span check and skips write + verify.
                c.apply_ec_curve(c.DEFAULT_CURVE_TEMPS, c.DEFAULT_CURVE_SPEEDS, 68, has_gpu_curve=True)
                self.assertEqual(read_ranges, [(0x6A, 39)])

    def test_hwmon_cache_and_renumber_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            hwmon, ec = base / 'hwmon', base / 'ec'
            (ec / 'cpu').mkdir(parents=True)
            (ec / 'cpu/realtime_temperature').write_text('50\n')
            (hwmon / 'hwmon0').mkdir(parents=True)
            (hwmon / 'hwmon0/name').write_text('coretemp\n')
            (hwmon / 'hwmon0/temp1_input').write_text('64000\n')
            (hwmon / 'hwmon1').mkdir()
            (hwmon / 'hwmon1/name').write_text('msi_wmi_platform\n')
            (hwmon / 'hwmon1/fan1_input').write_text('3100\n')

            with patch.object(c, 'HWMON', hwmon), patch.object(c, 'EC', ec), \
                 patch.object(c, '_CORETEMP_DIR', None), patch.object(c, '_CORETEMP_INPUTS', ()), \
                 patch.object(c, '_WMI_FAN_INPUT', None):
                self.assertEqual(c.cpu_temperature(), 64.0)
                self.assertEqual(c.rpm(), 3100.0)
                with patch.object(c, '_find_hwmon_dir', side_effect=AssertionError('Must use cached hwmon')):
                    (hwmon / 'hwmon0/temp1_input').write_text('66000\n')
                    (hwmon / 'hwmon1/fan1_input').write_text('3250\n')
                    self.assertEqual(c.cpu_temperature(), 66.0)
                    self.assertEqual(c.rpm(), 3250.0)
                # Simulate hwmon renumbering after resume.
                (hwmon / 'hwmon0').rename(hwmon / 'hwmon5')
                (hwmon / 'hwmon1').rename(hwmon / 'hwmon4')
                self.assertEqual(c.cpu_temperature(), 66.0)
                self.assertEqual(c.rpm(), 3250.0)

    def test_select_mode_wakes_daemon_immediately_without_systemctl(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            runtime, state, ec = base / 'run', base / 'state', base / 'ec'
            for p in (runtime, state, ec, ec / 'cpu', ec / 'gpu'):
                p.mkdir()
            (ec / 'available_fan_modes').write_text('auto\nsilent\nadvanced\n')
            (ec / 'fw_version').write_text('16R6EMS1.104\n')
            (ec / 'fan_mode').write_text('auto\n')
            (ec / 'cooler_boost').write_text('off\n')
            (ec / 'cpu/realtime_temperature').write_text('55\n')
            (ec / 'cpu/realtime_fan_speed').write_text('42\n')
            (ec / 'gpu/realtime_temperature').write_text('0\n')
            ec_io = base / 'ec0_io'
            ec_io.write_bytes(make_fake_ec_image(cpu_temp=55, fan_mode='auto'))
            profile = base / 'profile'
            profile.write_text('balanced')
            status = runtime / 'status.json'
            config = state / 'mode.json'
            backup = state / 'ec-curve-backup.json'
            curve_cfg = state / 'curve.json'
            patches = dict(
                RUNTIME=runtime, STATE=state, EC=ec, EC_IO=ec_io,
                RAPL=base / 'rapl', RAPL_BACKUP=state / 'rapl-backup.json',
                PSTATE=base / 'pstate', CPUFREQ=base / 'cpufreq', PSTATE_BACKUP=state / 'pstate-backup.json',
                CONFIG=config, STATUS=status, EC_CURVE_BACKUP=backup, CURVE_CONFIG=curve_cfg,
                temperature=lambda: 55, gpu_temperature=lambda: None, rpm=lambda: 2500,
                lid_closed=lambda: False, battery_percent=lambda: 50,
                on_ac_power=lambda: True, cpu_freq_mhz=lambda: 2500, package_energy_uj=lambda: None,
                profile_get=lambda: profile.read_text(),
                profile_set=lambda value: profile.write_text(value),
            )

            def wait_for(predicate):
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    try:
                        value = json.loads(status.read_text())
                        if predicate(value):
                            return value
                    except (OSError, ValueError):
                        pass
                    time.sleep(.02)
                self.fail('Daemon did not reach expected state')

            # Real 5s sleep interval (unpatched time.sleep): SIGUSR1 must wake immediately.
            with patch.multiple(c, **patches):
                proc = multiprocessing.get_context('fork').Process(target=c.daemon)
                proc.start()
                try:
                    wait_for(lambda v: v.get('mode') == 'dynamic')
                    t0 = time.monotonic()
                    with patch.object(c, 'run', side_effect=AssertionError('Must not spawn systemctl')):
                        c.select_mode('quiet')
                    wait_for(lambda v: v.get('mode') == 'quiet' and v.get('profile') == 'power-saver')
                    self.assertLess(time.monotonic() - t0, 1.0)
                finally:
                    proc.terminate()
                    proc.join(timeout=3)
                    if proc.is_alive():
                        proc.kill()
                        proc.join()
                self.assertEqual(proc.exitcode, 0)


if __name__ == '__main__':
    unittest.main()
