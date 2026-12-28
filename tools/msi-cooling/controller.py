#!/usr/bin/python3 -I
"""Fixed MSI cooling controls. No user-supplied paths or shell commands."""
import contextlib
import errno
import fcntl
import json
import math
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time
from typing import NamedTuple

MODES = ('quiet', 'balanced', 'dynamic', 'boost')
# Keep Cooler Boost out of Fn+F7/cycle so normal cycling uses non-boost presets only.
CYCLE_MODES = ('quiet', 'balanced', 'dynamic')
EC = Path('/sys/devices/platform/msi-ec')
EC_IO = Path('/sys/kernel/debug/ec/ec0/io')
RAPL = Path('/sys/class/powercap/intel-rapl:0')
PSTATE = Path('/sys/devices/system/cpu/intel_pstate')
CPUFREQ = Path('/sys/devices/system/cpu/cpufreq')
POWER_SUPPLY = Path('/sys/class/power_supply')
HWMON = Path('/sys/class/hwmon')
RUNTIME = Path('/run/msi-cooling')
STATE = Path('/var/lib/msi-cooling')
CONFIG = STATE / 'mode.json'
CURVE_CONFIG = STATE / 'curve.json'
EC_CURVE_BACKUP = STATE / 'ec-curve-backup.json'
RAPL_BACKUP = STATE / 'rapl-backup.json'
PSTATE_BACKUP = STATE / 'pstate-backup.json'
STATUS = RUNTIME / 'status.json'
DAEMON_PID = RUNTIME / 'daemon.pid'

POLL_INTERVAL_S = 5.0
POLL_FAST_INTERVAL_S = 2.0
PROFILE_CHECK_INTERVAL_S = 30.0
CURVE_VERIFY_INTERVAL_S = 60.0
EC_PROBE_RETRY_S = 60.0
LID_ROOT = Path('/proc/acpi/button/lid')
DRM = Path('/sys/class/drm')
LOW_BATTERY_PCT = 15
CLOSED_LOG_INTERVAL_S = 60.0
LID_SLEEP_DELAY_S = 60.0
CLOSED_RAPL_W = (12, 16)

# Custom 7-point heat curve for MSI GF63 Thin 11UC (6 temp thresholds -> 7 fan speeds %).
# Aluminum/metal chassis conducts heat directly to the keyboard & palm rest; ramping
# 30-60% across 36-68C plus a slow chassis-soak offset flushes body heat early
# while staying below the ~3600 RPM firmware plateau and never engaging Cooler Boost.
DEFAULT_CURVE_TEMPS = (44, 52, 60, 68, 76, 84)
DEFAULT_CURVE_SPEEDS = (30, 38, 46, 54, 60, 80, 100)
# Use the same quieter curve for idle and ordinary desktop work on AC. Changing
# EC bins on each 8–12 W crossing, brief >= 20 W burst, idle dGPU wake, or brief
# 62–66C blip made normal desktop use loud.
QUIET_AC_SPEEDS = (30, 32, 34, 40, 52, 76, 100)
QUIET_AC_STEP_PCT = 2
QUIET_AC_MAX_W = 20.0
QUIET_AC_POWER_REENTER_W = 16.0
QUIET_AC_POWER_HOLD_S = 4
QUIET_AC_EXIT_TEMP_C = 68
CURVE_HYSTERESIS_C = 3
CURVE_LOW_SPAN_C = 8
TAU_UP_S = 4.5
TAU_DOWN_S = 14.0
TAU_DOWN_FAST_S = 7.0
TAU_DOWN_FAST_GAP_MIN_C = 6.0
TAU_DOWN_FAST_GAP_MAX_C = 14.0
TAU_SOAK_S = 180.0
# Package power catches sustained heat input above idle when fan cooling holds die temperature down.
# Only apply the proxy above SOAK_POWER_BASE_W so idle power never pins soak_temp at 54C.
SOAK_POWER_BASE_W = 8.0
SOAK_POWER_BASE_C = 54.0
SOAK_POWER_GAIN_C_PER_W = 0.45
SOAK_FAN_BASE_C = 56.0
SOAK_FAN_GAIN = 0.75
SOAK_FAN_MAX_BONUS = 6
SOAK_WARM_TEMP_C = 58.5
SOAK_WARM_EXIT_TEMP_C = 55.5
# AC feedback: still warm at 55.7 on the proxy with the fan at 48%.
# Gate the chassis floor on active soak heat so idle/cool AC runs stay quiet.
CHASSIS_ENTER_C = 55.5
CHASSIS_EXIT_C = 54.8
CHASSIS_REFERENCE_C = 56.0
CHASSIS_REFERENCE_FAN = 56
CHASSIS_FAN_GAIN = 8.0
# Keep the moderate-AC chassis floor quiet (~2280–2880 RPM) for everyday
# 10–17 W work while RAPL trims burst heat; escalate on >= 68C or >= 20 W.
QUIET_CHASSIS_FAN = 38
QUIET_CHASSIS_GAIN = 2.0
QUIET_CHASSIS_MAX_FAN = 48
TEMP_RATE_TAU_S = 5.0
SPIKE_JUMP_C = 8.0
SPIKE_MAX_STEP_C = 2.0
SPIKE_WARM_BASE_C = 68.0
PREDICTIVE_LEAD_MIN_TEMP_C = 54.0
PREDICTIVE_LEAD_MIN_RATE = 0.4
PREDICTIVE_LEAD_HORIZON_S = 5.0
PREDICTIVE_LEAD_MAX_C = 7.0
FAN_STEP_DEADBAND = 2
COOL_DOWN_HOLD_S = 15

# Thermal ladder & hysteresis thresholds tuned for cool metal chassis (AC; tighter on battery).
WARM_RAPL_TEMP_C = 62
WARM_RAPL_EXIT_TEMP_C = 56
WARM_RAW_GUARD_TEMP_C = 74
WARM_RAPL_BAT_TEMP_C = 56
WARM_RAPL_BAT_EXIT_TEMP_C = 50
HOT_POWER_TEMP_C = 70
HOT_POWER_FAST_TEMP_C = 75
HOT_RAW_GUARD_TEMP_C = 78
HOT_POWER_HOLD_S = 8
COOL_POWER_TEMP_C = 62
COOL_POWER_HOLD_S = 12
TURBO_CAP_TEMP_C = 77
TURBO_CAP_FAST_TEMP_C = 82
TURBO_CAP_RAW_GUARD_TEMP_C = 83
RAW_GUARD_HOLD_S = 3
TURBO_CAP_HOLD_S = 6
TURBO_CAP_EXIT_TEMP_C = 68
TURBO_CAP_EXIT_HOLD_S = 12
GPU_CURVE_OFFSET_C = 4
# The EC GPU sensor sat at 59-62C throughout ordinary use, so 64C catches real dGPU heat.
GPU_WARM_TEMP_C = 64
GPU_HOT_TEMP_C = 72
QUIET_AC_GPU_EXIT_TEMP_C = GPU_WARM_TEMP_C
QUIET_AC_GPU_REENTER_TEMP_C = GPU_WARM_TEMP_C - 4
FAN_PLATEAU_PCT = 60
FAN_PLATEAU_MAX_RPM = 3850
FAN_FAULT_MIN_TARGET = 45
FAN_FAULT_HOLD_S = 12
RAPL_LIMITS_W = {
    'quiet': (16, 22),
    'dynamic_cool': (26, 34),
    'dynamic_warm': (20, 27),
    'dynamic_chassis': (17, 23),
    'dynamic_hot': (16, 22),
    'dynamic_throttle': (14, 19),
    'dynamic_cool_bat': (20, 26),
    'dynamic_warm_bat': (16, 22),
    'dynamic_hot_bat': (14, 18),
    'emergency': (14, 18),
}
RAPL_TAU_S = {
    'quiet': 2.0,
    'dynamic_cool': 5.0,
    'dynamic_warm': 4.0,
    'dynamic_chassis': 3.0,
    'dynamic_hot': 3.0,
    'dynamic_throttle': 2.0,
    'dynamic_cool_bat': 4.0,
    'dynamic_warm_bat': 3.0,
    'dynamic_hot_bat': 2.0,
    'emergency': 2.0,
}

# MSI EC memory layout for CONF_G2_6 / 16R6EMS1.
SUPPORTED_FW_PREFIXES = ('16R6EMS1.',)
EC_CPU_TEMP_ADDR = 0x68
EC_CPU_CURVE_TEMPS_ADDR = 0x6A
EC_CPU_CURVE_SPEEDS_ADDR = 0x72
EC_GPU_TEMP_ADDR = 0x80
EC_GPU_CURVE_TEMPS_ADDR = 0x82
EC_GPU_CURVE_SPEEDS_ADDR = 0x8A
EC_FAN_MODE_ADDR = 0xD4
EC_FAN_MODE_BYTES = {'auto': 0x0D, 'silent': 0x1D, 'advanced': 0x8D}


class Decision(NamedTuple):
    profile: str
    boost: bool
    stage: str
    fan_mode: str
    target_fan: int | None
    tier: str = 'balanced'
    epp: str | None = None
    max_perf_pct: int | None = None
    no_turbo: bool | None = None
    hwp_dynamic_boost: bool | None = None
    rapl_w: tuple[int, int] | None = None
    fan_plateau: bool = False
    rapl_tau_s: float | None = None


def validate_curve(temps, speeds):
    if len(temps) != 6 or len(speeds) != 7:
        raise ValueError('Curve requires 6 temperature thresholds and 7 fan speeds')
    temps = tuple(int(t) for t in temps)
    speeds = tuple(int(s) for s in speeds)
    if any(not 30 <= t <= 98 for t in temps):
        raise ValueError('Curve temperatures must be within 30..98°C')
    if any(temps[i] >= temps[i + 1] for i in range(5)):
        raise ValueError('Curve temperatures must be strictly increasing')
    if any(not 25 <= s <= 100 for s in speeds):
        raise ValueError('Curve speeds must be within 25..100%')
    if any(speeds[i] > speeds[i + 1] for i in range(6)):
        raise ValueError('Curve speeds must be non-decreasing')
    if speeds[-1] < 90:
        raise ValueError('Top curve speed must be at least 90% for thermal safety')
    return temps, speeds


def load_curve():
    if not CURVE_CONFIG.exists():
        return DEFAULT_CURVE_TEMPS, DEFAULT_CURVE_SPEEDS
    data = json.loads(CURVE_CONFIG.read_text())
    return validate_curve(data['temps'], data['speeds'])


def interpolate_curve(temperature, temps, speeds):
    """Smooth piecewise-linear fan target across the curve breakpoints."""
    low_temp = max(25, temps[0] - CURVE_LOW_SPAN_C)
    if temperature <= low_temp:
        return speeds[0]
    if temperature >= temps[-1]:
        return speeds[-1]
    anchors = ((low_temp, speeds[0]), *zip(temps, speeds[1:]))
    for (t0, s0), (t1, s1) in zip(anchors, anchors[1:]):
        if temperature <= t1:
            return int(round(s0 + (s1 - s0) * (temperature - t0) / (t1 - t0)))
    return speeds[-1]


class Policy:
    """Temperature thresholds and fan curves are local policy defaults, not MSI specs."""

    def __init__(self, temps=DEFAULT_CURVE_TEMPS, speeds=DEFAULT_CURVE_SPEEDS):
        self.temps, self.speeds = validate_curve(temps, speeds)
        self.quiet_ac = False
        self.quiet_gpu_hot = False
        self.quiet_power_high = False
        self.mode = None
        self.stage = 'normal'
        self.filtered_temp = None
        self.control_temp = None
        self.soak_temp = None
        self.soak_power_proxy_c = None
        self.chassis_limit = False
        self.temp_rate = 0.0
        self.last_raw_temp = None
        self.target_pct = None
        self.cool_gate_temp = None
        self.last_step_time = None
        self.warm_power = False
        self.reduce_power = False
        self.turbo_cap = False
        self.fan_fault = False
        self.emergency = False
        self.since = {}
        self.boost_since = None
        self.last = Decision('balanced', False, 'balanced', 'auto', None, tier='balanced')

    @property
    def active_speeds(self):
        return QUIET_AC_SPEEDS if self.quiet_ac else self.speeds

    def _reset_dynamic(self):
        self.quiet_ac = False
        self.quiet_gpu_hot = False
        self.quiet_power_high = False
        self.filtered_temp = None
        self.control_temp = None
        self.soak_temp = None
        self.soak_power_proxy_c = None
        self.chassis_limit = False
        self.temp_rate = 0.0
        self.last_raw_temp = None
        self.target_pct = None
        self.cool_gate_temp = None
        self.last_step_time = None
        self.since.pop('cool_settle', None)
        self.since.pop('quiet_forecast', None)
        self.since.pop('quiet_warm_raw', None)
        self.since.pop('quiet_high_power', None)

    def reset_curve(self, temps, speeds):
        self.temps, self.speeds = validate_curve(temps, speeds)
        self._reset_dynamic()

    def held(self, name, condition, seconds, now):
        if not condition:
            self.since.pop(name, None)
            return False
        return now - self.since.setdefault(name, now) >= seconds

    def _update_dynamic_target(self, temperature, now, pkg_power_w=None):
        if self.filtered_temp is None or self.target_pct is None:
            self.filtered_temp = float(temperature)
            self.control_temp = float(temperature)
            self.soak_temp = min(float(temperature), SOAK_FAN_BASE_C - 2.0)
            self.temp_rate = 0.0
            self.last_raw_temp = float(temperature)
            self.target_pct = interpolate_curve(self.control_temp, self.temps, self.active_speeds)
            self.cool_gate_temp = self.control_temp
            self.last_step_time = now
            return self.target_pct

        dt = max(0.0, now - (self.last_step_time if self.last_step_time is not None else now))
        self.last_step_time = now
        prev_raw = self.last_raw_temp if self.last_raw_temp is not None else self.filtered_temp
        prev_filtered = self.filtered_temp
        self.last_raw_temp = float(temperature)

        if temperature > self.filtered_temp:
            if temperature - prev_raw > SPIKE_JUMP_C and prev_raw < SPIKE_WARM_BASE_C:
                # Damp sharp single-tick spikes from idle/cool so brief bursts don't surge the fan,
                # while still nudging slightly so real sustained loads ramp right away.
                sample = min(float(temperature), self.filtered_temp + SPIKE_MAX_STEP_C)
                alpha = 1.0 - math.exp(-dt / TAU_UP_S) if dt > 0 else 1.0
                self.filtered_temp += alpha * (sample - self.filtered_temp)
            elif temperature >= self.temps[-1]:
                self.filtered_temp = float(temperature)
            else:
                alpha = 1.0 - math.exp(-dt / TAU_UP_S) if dt > 0 else 1.0
                self.filtered_temp += alpha * (temperature - self.filtered_temp)
        else:
            gap = self.filtered_temp - temperature
            if gap <= TAU_DOWN_FAST_GAP_MIN_C:
                tau_down = TAU_DOWN_S
            elif gap >= TAU_DOWN_FAST_GAP_MAX_C:
                tau_down = TAU_DOWN_FAST_S
            else:
                frac = (gap - TAU_DOWN_FAST_GAP_MIN_C) / (TAU_DOWN_FAST_GAP_MAX_C - TAU_DOWN_FAST_GAP_MIN_C)
                tau_down = TAU_DOWN_S - frac * (TAU_DOWN_S - TAU_DOWN_FAST_S)
            alpha = 1.0 - math.exp(-dt / tau_down) if dt > 0 else 1.0
            self.filtered_temp += alpha * (temperature - self.filtered_temp)

        if dt > 0:
            inst_rate = (self.filtered_temp - prev_filtered) / dt
            rate_alpha = 1.0 - math.exp(-dt / TEMP_RATE_TAU_S)
            self.temp_rate += rate_alpha * (inst_rate - self.temp_rate)
            soak_alpha = 1.0 - math.exp(-dt / TAU_SOAK_S)
            soak_input = self.filtered_temp
            self.soak_power_proxy_c = None
            if (pkg_power_w is not None and math.isfinite(pkg_power_w)
                    and pkg_power_w > SOAK_POWER_BASE_W):
                self.soak_power_proxy_c = min(
                    92.0,
                    SOAK_POWER_BASE_C + (pkg_power_w - SOAK_POWER_BASE_W) * SOAK_POWER_GAIN_C_PER_W,
                )
                soak_input = max(soak_input, self.soak_power_proxy_c)
            if self.soak_temp is None:
                self.soak_temp = min(soak_input, SOAK_FAN_BASE_C - 2.0)
            else:
                self.soak_temp += soak_alpha * (soak_input - self.soak_temp)

        lead = 0.0
        if self.filtered_temp >= PREDICTIVE_LEAD_MIN_TEMP_C and self.temp_rate >= PREDICTIVE_LEAD_MIN_RATE:
            lead = min(PREDICTIVE_LEAD_MAX_C, self.temp_rate * PREDICTIVE_LEAD_HORIZON_S)
        self.control_temp = self.filtered_temp + lead

        # A filtered >= 68C temperature, sustained >= 68C raw, or a confirmed rising forecast
        # takes priority over the quieter curve; brief 62–66C desktop blips stay quiet while
        # Warm/chassis RAPL limits still trim heat silently.
        sustained_60_raw = self.held('quiet_forecast', temperature >= DEFAULT_CURVE_TEMPS[2], 4, now)
        sustained_68_raw = self.held('quiet_warm_raw', temperature >= QUIET_AC_EXIT_TEMP_C, 4, now)
        if (self.filtered_temp >= QUIET_AC_EXIT_TEMP_C
                or sustained_68_raw
                or (self.control_temp >= QUIET_AC_EXIT_TEMP_C and sustained_60_raw)):
            self.quiet_ac = False

        soak_bonus = 0
        if not self.quiet_ac and self.soak_temp is not None and self.soak_temp > SOAK_FAN_BASE_C:
            soak_bonus = min(SOAK_FAN_MAX_BONUS, int(round((self.soak_temp - SOAK_FAN_BASE_C) * SOAK_FAN_GAIN)))

        desired_pct = min(self.speeds[-1], interpolate_curve(self.control_temp, self.temps, self.active_speeds) + soak_bonus)
        floor = 0
        if self.soak_temp is not None and (self.soak_temp >= CHASSIS_ENTER_C or self.chassis_limit):
            delta = self.soak_temp - CHASSIS_REFERENCE_C
            if self.quiet_ac:
                floor = min(QUIET_CHASSIS_MAX_FAN, QUIET_CHASSIS_FAN + round(QUIET_CHASSIS_GAIN * max(0.0, delta)))
            else:
                # Retain the previous release slope, battery and high-load floors.
                floor = min(FAN_PLATEAU_PCT, round(CHASSIS_REFERENCE_FAN + CHASSIS_FAN_GAIN * delta))
            desired_pct = max(desired_pct, floor)
        # Small and moderate cool-load swings should glide gently instead of jumping RPM.
        # Leave higher targets (>= 56%) and all protective floors unrestricted.
        smooth = (self.quiet_ac and self.target_pct <= DEFAULT_CURVE_SPEEDS[3]
                  and desired_pct < CHASSIS_REFERENCE_FAN)
        if (self.quiet_ac and floor > self.target_pct) or desired_pct >= self.target_pct + FAN_STEP_DEADBAND or (
            desired_pct == self.speeds[-1] and self.target_pct < self.speeds[-1]
        ):
            self.target_pct = min(desired_pct, self.target_pct + QUIET_AC_STEP_PCT) if smooth else desired_pct
            self.cool_gate_temp = self.filtered_temp
            self.since.pop('cool_settle', None)
        elif desired_pct <= self.target_pct - FAN_STEP_DEADBAND or (
            desired_pct == self.speeds[0] and self.target_pct > self.speeds[0]
        ):
            hyst_ok = self.filtered_temp <= self.cool_gate_temp - CURVE_HYSTERESIS_C
            settled = self.held('cool_settle', True, COOL_DOWN_HOLD_S, now)
            if settled or (hyst_ok and not smooth):
                self.target_pct = max(desired_pct, self.target_pct - QUIET_AC_STEP_PCT) if smooth else desired_pct
                if self.target_pct == desired_pct:
                    self.cool_gate_temp = self.filtered_temp
                    self.since.pop('cool_settle', None)
        else:
            self.since.pop('cool_settle', None)
        return self.target_pct

    def step(self, mode, temperature, now, ec_curve=True, fan_rpm=None, gpu_temp=None, on_ac=True, pkg_power_w=None,
             *, closed_undocked=False, battery_pct=None, allow_quiet_curve=True):
        if mode not in MODES:
            raise ValueError('Unknown cooling mode')
        self.quiet_ac = False
        if mode != self.mode:
            self.mode = mode
            self.stage = mode
            self._reset_dynamic()
            self.warm_power = False
            self.reduce_power = False
            self.turbo_cap = False
            # Keep emergency protection across manual mode changes.
            self.since = {k: v for k, v in self.since.items()
                          if k.startswith('emergency') or k == 'missing' or k.startswith('fan_')}

        missing = temperature is None
        sensor_failed = self.held('missing', missing, 10, now)
        fan_stalled = self.held(
            'fan_fault',
            mode != 'quiet' and fan_rpm is not None and fan_rpm == 0
            and self.last.target_fan is not None and self.last.target_fan >= FAN_FAULT_MIN_TARGET,
            FAN_FAULT_HOLD_S,
            now,
        )
        if fan_stalled:
            self.fan_fault = True
        if sensor_failed or self.fan_fault or (not missing and temperature >= 92):
            if not self.emergency:
                self.boost_since = now
            self.emergency = True
        if missing and not self.emergency:
            # Never carry a manual Boost request across a selection change.
            if self.last.boost and mode != 'boost':
                self.last = Decision('balanced', False, 'waiting for sensor',
                                     'advanced' if ec_curve else 'auto', 100 if ec_curve else None)
            return self.last

        if self.emergency:
            fan_ok = not self.fan_fault or self.held('fan_ok', fan_rpm is not None and fan_rpm > 0, 10, now)
            cool = self.held('emergency_cool', not missing and temperature <= 78, 30, now)
            if cool and fan_ok and now - self.boost_since >= 60:
                self.emergency = False
                self.fan_fault = False
                self._reset_dynamic()
                self.warm_power = False
                self.reduce_power = False
                self.turbo_cap = False
            else:
                stage = (
                    'sensor protection' if missing
                    else 'fan fault protection' if self.fan_fault
                    else 'heat protection'
                )
                # Dynamic and emergency control never request Cooler Boost.
                # On verified firmware, drive the custom EC curve to its top
                # point; otherwise leave the firmware in automatic fan mode.
                self.last = Decision(
                    'power-saver', False, stage,
                    'advanced' if ec_curve else 'auto', 100 if ec_curve else None,
                    tier='emergency', epp='power', max_perf_pct=50,
                    no_turbo=True, hwp_dynamic_boost=False,
                    rapl_w=CLOSED_RAPL_W if closed_undocked else RAPL_LIMITS_W['emergency'],
                    fan_plateau=False,
                    rapl_tau_s=RAPL_TAU_S['emergency'],
                )
                return self.last

        if mode == 'dynamic':
            if gpu_temp is None or gpu_temp <= QUIET_AC_GPU_REENTER_TEMP_C:
                self.quiet_gpu_hot = False
            elif gpu_temp >= QUIET_AC_GPU_EXIT_TEMP_C:
                self.quiet_gpu_hot = True

            power_valid = pkg_power_w is not None and math.isfinite(pkg_power_w) and pkg_power_w >= 0
            if not power_valid:
                self.since.pop('quiet_high_power', None)
                self.quiet_power_high = False
            elif self.held('quiet_high_power', pkg_power_w >= QUIET_AC_MAX_W, QUIET_AC_POWER_HOLD_S, now):
                self.quiet_power_high = True
            elif self.quiet_power_high and pkg_power_w < QUIET_AC_POWER_REENTER_W:
                self.quiet_power_high = False

            # Keep the same filter, soak history and settle hold across load changes.
            self.quiet_ac = (
                allow_quiet_curve and ec_curve and on_ac and not closed_undocked
                and not self.quiet_gpu_hot
                and temperature < WARM_RAW_GUARD_TEMP_C
                and (self.filtered_temp if self.filtered_temp is not None else temperature) < QUIET_AC_EXIT_TEMP_C
                and fan_rpm != 0
                and power_valid and not self.quiet_power_high
                and not (self.reduce_power or self.turbo_cap)
                and self.temps == DEFAULT_CURVE_TEMPS and self.speeds == DEFAULT_CURVE_SPEEDS
            )
            target_pct = self._update_dynamic_target(temperature, now, pkg_power_w)
            filtered = self.filtered_temp if self.filtered_temp is not None else float(temperature)
            control = self.control_temp if self.control_temp is not None else filtered
            warm_enter = WARM_RAPL_TEMP_C if on_ac else WARM_RAPL_BAT_TEMP_C
            warm_exit = WARM_RAPL_EXIT_TEMP_C if on_ac else WARM_RAPL_BAT_EXIT_TEMP_C
            soak = self.soak_temp if self.soak_temp is not None else filtered
            # The slow proxy already filters short bursts. Use hysteresis to
            # avoid toggling power limits while the deck is cooling.
            if soak <= CHASSIS_EXIT_C:
                self.chassis_limit = False
            elif soak >= CHASSIS_ENTER_C:
                self.chassis_limit = True
            if self.chassis_limit or control >= warm_enter or temperature >= WARM_RAW_GUARD_TEMP_C or soak >= SOAK_WARM_TEMP_C:
                self.warm_power = True
            elif filtered <= warm_exit and temperature < WARM_RAW_GUARD_TEMP_C and soak <= SOAK_WARM_EXIT_TEMP_C:
                self.warm_power = False

            if (filtered >= HOT_POWER_FAST_TEMP_C
                    or self.held('hot_power', filtered >= HOT_POWER_TEMP_C, HOT_POWER_HOLD_S, now)
                    or self.held('hot_raw_guard', temperature >= HOT_RAW_GUARD_TEMP_C, RAW_GUARD_HOLD_S, now)):
                self.reduce_power = True
                self.since.pop('cool_power', None)
            elif self.held('cool_power', filtered <= COOL_POWER_TEMP_C and temperature < HOT_RAW_GUARD_TEMP_C, COOL_POWER_HOLD_S, now):
                self.reduce_power = False
                self.since.pop('hot_power', None)
                self.since.pop('hot_raw_guard', None)

            if (filtered >= TURBO_CAP_FAST_TEMP_C
                    or self.held('turbo_cap', filtered >= TURBO_CAP_TEMP_C, TURBO_CAP_HOLD_S, now)
                    or self.held('turbo_raw_guard', temperature >= TURBO_CAP_RAW_GUARD_TEMP_C, RAW_GUARD_HOLD_S, now)):
                self.turbo_cap = True
                self.since.pop('turbo_uncap', None)
            elif self.held('turbo_uncap', filtered <= TURBO_CAP_EXIT_TEMP_C and temperature < TURBO_CAP_RAW_GUARD_TEMP_C, TURBO_CAP_EXIT_HOLD_S, now):
                self.turbo_cap = False
                self.since.pop('turbo_cap', None)
                self.since.pop('turbo_raw_guard', None)

            gpu_hot = gpu_temp is not None and gpu_temp >= GPU_HOT_TEMP_C
            gpu_warm = gpu_temp is not None and gpu_temp >= GPU_WARM_TEMP_C

            if self.turbo_cap:
                tier = 'throttle'
                profile = 'power-saver'
                epp = 'power'
                max_perf_pct = 60
                no_turbo = True
                hwp_dynamic_boost = False
                rapl_key = 'dynamic_throttle' if on_ac else 'dynamic_hot_bat'
                rapl_w = RAPL_LIMITS_W[rapl_key]
                rapl_tau_s = RAPL_TAU_S[rapl_key]
            elif self.reduce_power or gpu_hot:
                tier = 'hot'
                profile = 'power-saver'
                epp = 'power'
                max_perf_pct = 68 if on_ac else 58
                no_turbo = False
                hwp_dynamic_boost = False
                rapl_key = 'dynamic_hot' if on_ac else 'dynamic_hot_bat'
                rapl_w = RAPL_LIMITS_W[rapl_key]
                rapl_tau_s = RAPL_TAU_S[rapl_key]
            elif self.warm_power or gpu_warm or (
                    not on_ac and battery_pct is not None and battery_pct <= LOW_BATTERY_PCT):
                tier = 'warm'
                profile = 'balanced' if on_ac else 'power-saver'
                epp = 'balance_power' if on_ac else 'power'
                max_perf_pct = 78 if on_ac else 68
                no_turbo = False
                hwp_dynamic_boost = False
                rapl_key = 'dynamic_warm' if on_ac else 'dynamic_warm_bat'
                if self.chassis_limit and on_ac:
                    max_perf_pct = 74
                    rapl_key = 'dynamic_chassis'
                rapl_w = RAPL_LIMITS_W[rapl_key]
                rapl_tau_s = RAPL_TAU_S[rapl_key]
            else:
                tier = 'cool'
                profile = 'balanced'
                epp = 'balance_power' if on_ac else 'power'
                max_perf_pct = 90 if on_ac else 78
                no_turbo = False
                hwp_dynamic_boost = False
                rapl_key = 'dynamic_cool' if on_ac else 'dynamic_cool_bat'
                rapl_w = RAPL_LIMITS_W[rapl_key]
                rapl_tau_s = RAPL_TAU_S[rapl_key]

            # Apply only tighter ceilings. Emergency handling above always wins.
            if closed_undocked:
                profile, epp, no_turbo = 'power-saver', 'power', True
                max_perf_pct = min(max_perf_pct, 50)
                rapl_w = tuple(min(w, cap) for w, cap in zip(rapl_w, CLOSED_RAPL_W))
                rapl_tau_s = min(rapl_tau_s, 2.0)
                # Ramp through the last 14 points instead of jumping at 55 C.
                lid_floor = min(FAN_PLATEAU_PCT, max(46, round(46 + 2 * (temperature - 48))))
                target_pct = max(target_pct, lid_floor)
            if ec_curve:
                fan_mode = 'advanced'
                stage = f'custom {target_pct}%'
            else:
                # The fallback is the firmware's own thermal fan curve. The
                # software still manages CPU power from CPU and GPU heat.
                fan_mode = 'auto'
                stage = 'firmware auto'

            if self.chassis_limit and tier == 'warm':
                stage += ' · chassis cooling'
            if closed_undocked:
                stage += ' · lid closed'
            if no_turbo:
                stage += ' · turbo-off'
            if profile == 'power-saver' and 'power-saver' not in stage:
                stage = f'{stage} · power-saver'

            fan_plateau = (
                fan_mode == 'advanced'
                and target_pct >= FAN_PLATEAU_PCT
                and fan_rpm is not None
                and 0 < fan_rpm <= FAN_PLATEAU_MAX_RPM
            )
            self.last = Decision(
                profile, False, stage, fan_mode, target_pct if ec_curve else None,
                tier=tier, epp=epp, max_perf_pct=max_perf_pct,
                no_turbo=no_turbo, hwp_dynamic_boost=hwp_dynamic_boost,
                rapl_w=rapl_w, fan_plateau=fan_plateau, rapl_tau_s=rapl_tau_s,
            )
            return self.last

        if mode == 'quiet':
            self.last = Decision(
                'power-saver', False, 'quiet', 'silent', None,
                tier='quiet', epp='power', max_perf_pct=60,
                no_turbo=True, hwp_dynamic_boost=False,
                rapl_w=RAPL_LIMITS_W['quiet'], fan_plateau=False,
                rapl_tau_s=RAPL_TAU_S['quiet'],
            )
        elif mode == 'balanced':
            self.last = Decision('balanced', False, 'balanced', 'auto', None, tier='balanced')
        else:
            self.last = Decision('balanced', True, 'boost', 'auto', 100, tier='boost')
        return self.last


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=8).stdout.strip()


def directories():
    RUNTIME.mkdir(mode=0o755, exist_ok=True)
    STATE.mkdir(mode=0o755, exist_ok=True)
    # Previous single-toggle setup used a private runtime directory.
    RUNTIME.chmod(0o755)


@contextlib.contextmanager
def locked(name, nonblocking=False):
    with (RUNTIME / name).open('a') as f:
        fcntl.flock(f, fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0))
        yield


def save(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value) + '\n')
    tmp.chmod(0o644)
    tmp.replace(path)


def configuration():
    if not CONFIG.exists():
        return {'mode': 'dynamic', 'return_mode': 'dynamic'}
    value = json.loads(CONFIG.read_text())
    if value.get('mode') not in MODES or value.get('return_mode') not in MODES[:-1]:
        raise ValueError('Invalid saved cooling mode')
    return value


def next_configuration(value, command):
    value = dict(value)
    current = value['mode']
    if command == 'toggle':
        selected = value['return_mode'] if current == 'boost' else 'boost'
    elif command == 'cycle':
        if current in CYCLE_MODES:
            selected = CYCLE_MODES[(CYCLE_MODES.index(current) + 1) % len(CYCLE_MODES)]
        else:
            selected = 'dynamic'
    elif command in MODES:
        selected = command
    else:
        raise ValueError('Invalid mode command')
    if selected == 'boost' and current != 'boost':
        value['return_mode'] = current
    value['mode'] = selected
    return value


def _daemon_is_locked():
    lock_path = RUNTIME / 'daemon.lock'
    if not lock_path.exists():
        return False
    try:
        with lock_path.open('r+') as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
            return False
    except OSError as e:
        if e.errno in (errno.EAGAIN, errno.EACCES):
            return True
        return False


def _wake_daemon():
    try:
        pid = int((RUNTIME / 'daemon.pid').read_text().strip())
        if pid > 1:
            os.kill(pid, signal.SIGUSR1)
    except (OSError, ValueError):
        pass


def select_mode(command):
    running = _daemon_is_locked()
    if not running:
        run('/usr/bin/systemctl', 'is-active', '--quiet', 'msi-cooling.service')
    with locked('mode.lock'):
        value = next_configuration(configuration(), command)
        save(CONFIG, value)
    if running:
        _wake_daemon()
    print(value['mode'])


def number(path, divisor=1):
    try:
        return float(path.read_text()) / divisor
    except (OSError, ValueError):
        return None


_CORETEMP_DIR = None
_CORETEMP_INPUTS = ()
_WMI_FAN_INPUT = None


def _find_hwmon_dir(target_name):
    for hw in HWMON.glob('hwmon*'):
        try:
            if (hw / 'name').read_text().strip() == target_name:
                return hw
        except OSError:
            continue
    return None


def _coretemp_inputs():
    global _CORETEMP_DIR, _CORETEMP_INPUTS
    if _CORETEMP_DIR is not None and _CORETEMP_DIR.parent == HWMON:
        try:
            if (_CORETEMP_DIR / 'name').read_text().strip() == 'coretemp' and _CORETEMP_INPUTS:
                return _CORETEMP_INPUTS
        except OSError:
            pass
    hw = _find_hwmon_dir('coretemp')
    if hw is None:
        _CORETEMP_DIR = None
        _CORETEMP_INPUTS = ()
        return ()
    _CORETEMP_DIR = hw
    _CORETEMP_INPUTS = tuple(sorted(hw.glob('temp*_input')))
    return _CORETEMP_INPUTS


def _wmi_fan_input():
    global _WMI_FAN_INPUT
    if _WMI_FAN_INPUT is not None and _WMI_FAN_INPUT.parent.parent == HWMON:
        try:
            if (_WMI_FAN_INPUT.parent / 'name').read_text().strip() == 'msi_wmi_platform':
                return _WMI_FAN_INPUT
        except OSError:
            pass
    hw = _find_hwmon_dir('msi_wmi_platform')
    _WMI_FAN_INPUT = (hw / 'fan1_input') if hw is not None else None
    return _WMI_FAN_INPUT


def cpu_temperature():
    cpu = [number(p, 1000) for p in _coretemp_inputs()]
    cpu.append(number(EC / 'cpu/realtime_temperature'))
    cpu = [v for v in cpu if v is not None and 0 < v <= 130]
    return max(cpu) if cpu else None


def gpu_temperature():
    gpu = number(EC / 'gpu/realtime_temperature')
    return gpu if gpu is not None and 0 < gpu <= 130 else None


def effective_temperature(cpu, gpu):
    """Combine CPU and active GPU temperatures to reflect shared-heatsink load."""
    if cpu is None:
        return None
    if gpu is None:
        return cpu
    weighted_gpu = gpu + min(5.0, max(0.0, (gpu - 50.0) * 0.25))
    combined_bonus = min(4.0, max(0.0, (min(cpu, gpu) - 58.0) * 0.25))
    return round(max(cpu, weighted_gpu) + combined_bonus, 1)


def sample_thermal_state():
    cpu = cpu_temperature()
    gpu = gpu_temperature()
    return cpu, gpu, effective_temperature(cpu, gpu)


def sample_temperatures():
    _, gpu, effective = sample_thermal_state()
    return effective, gpu


def temperature():
    return sample_temperatures()[0]


def ec_fan_speed():
    val = number(EC / 'cpu/realtime_fan_speed')
    return int(round(val)) if val is not None and 0 <= val <= 150 else None


def rpm():
    fan_input = _wmi_fan_input()
    return number(fan_input) if fan_input is not None else None


def battery_percent():
    # Ignore Bluetooth peripherals and non-system batteries.
    for path in sorted(POWER_SUPPLY.glob('BAT*')):
        pct = number(path / 'capacity')
        if pct is not None and 0 <= pct <= 100:
            return int(pct)
    return None


def lid_closed():
    try:
        for path in LID_ROOT.glob('*/state'):
            state = path.read_text().strip().split(':')[-1].strip()
            if state in ('open', 'closed'):
                return state == 'closed'
    except OSError:
        pass
    return None


def external_display():
    # Unknown or missing connector data must never be taken as undocked.
    try:
        found = False
        for path in DRM.glob('card*-*/status'):
            if path.parent.name.split('-')[1] in ('eDP', 'LVDS', 'DSI'):
                continue
            found = True
            state = path.read_text().strip()
            if state != 'disconnected':
                return True if state == 'connected' else None
        return False if found else None
    except OSError:
        return None


def discharging():
    try:
        return (POWER_SUPPLY / 'BAT1/status').read_text().strip() == 'Discharging'
    except OSError:
        return False


def sleep_blocked():
    raw = run('/usr/bin/busctl', '--system', '--json=short', 'call',
              'org.freedesktop.login1', '/org/freedesktop/login1',
              'org.freedesktop.login1.Manager', 'ListInhibitors')
    response = json.loads(raw)
    if response['type'] != 'a(ssssuu)':
        raise ValueError('Unexpected inhibitor data')
    # logind handles delay locks (including Omarchy's screen lock) itself.
    return any('sleep' in what.split(':') and mode != 'delay'
               for what, _, _, mode, _, _ in response['data'][0])


def request_lid_suspend():
    try:
        if sleep_blocked():
            return 'inhibited'
        if (configuration()['mode'] != 'dynamic' or on_ac_power() or not discharging()
                or external_display() is not False or lid_closed() is not True):
            return 'cancelled'
        run('/usr/bin/systemctl', '--check-inhibitors=yes', '--no-ask-password',
            '--no-block', 'suspend')
        return 'requested'
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, TypeError, KeyError):
        return 'unavailable'


class LidTimer:
    """Require continuous observations and fresh grace after each resume."""
    def __init__(self):
        self.deadline = None
        self.last_check = None
        self.result = None

    def update(self, now, eligible, resumed=False):
        if (not eligible or resumed or self.last_check is None
                or now - self.last_check > 2 * POLL_INTERVAL_S):
            self.deadline = None
            self.result = None
        self.last_check = now
        if not eligible:
            return None, None
        if self.deadline is None:
            self.deadline = now + LID_SLEEP_DELAY_S
        # systemctl queues the operation. A job can fail after it is accepted.
        # If still awake, revalidate and retry at most once per minute.
        if now >= self.deadline:
            self.result = request_lid_suspend()
            self.deadline = now + LID_SLEEP_DELAY_S
        remaining = None if self.result == 'requested' else math.ceil(self.deadline - now)
        return self.result or 'pending', remaining


def sleep_delta(prev_boot, boot, prev_mono, now):
    # BOOTTIME includes suspend, MONOTONIC excludes it. Both ignore NTP steps.
    elapsed = (boot - prev_boot) - (now - prev_mono)
    return round(elapsed, 1) if elapsed >= 1.0 else 0.0


def on_ac_power():
    if not POWER_SUPPLY.exists():
        return True
    saw_mains = False
    for entry in sorted(POWER_SUPPLY.iterdir()):
        try:
            kind = (entry / 'type').read_text().strip()
        except OSError:
            continue
        if kind == 'Mains':
            saw_mains = True
            val = number(entry / 'online')
            if val is not None and val >= 1:
                return True
    if saw_mains:
        return False
    for entry in sorted(POWER_SUPPLY.iterdir()):
        try:
            if (entry / 'type').read_text().strip() == 'Battery':
                if (entry / 'status').read_text().strip() == 'Discharging':
                    return False
        except OSError:
            continue
    return True


def cpu_freq_mhz():
    freqs = []
    if CPUFREQ.exists():
        for p in sorted(CPUFREQ.glob('policy*/scaling_cur_freq')):
            val = number(p, 1000)
            if val is not None and val > 0:
                freqs.append(val)
    return int(round(sum(freqs) / len(freqs))) if freqs else None


def package_energy_uj():
    val = number(RAPL / 'energy_uj')
    return int(val) if val is not None and val >= 0 else None


def max_energy_range_uj():
    val = number(RAPL / 'max_energy_range_uj')
    return int(val) if val is not None and val > 0 else None


def compute_pkg_power_w(prev_uj, cur_uj, dt, wrap_uj=None):
    if prev_uj is None or cur_uj is None or dt < 0.2:
        return None
    delta_uj = cur_uj - prev_uj
    if delta_uj < 0 and wrap_uj:
        delta_uj += wrap_uj
    if delta_uj < 0:
        return None
    return round(delta_uj / (dt * 1_000_000), 1)


def available_fan_modes():
    try:
        return tuple((EC / 'available_fan_modes').read_text().split())
    except OSError:
        return ('auto',)


def read_control(name):
    return (EC / name).read_text().strip()


def set_control(name, value, current=None):
    path = EC / name
    if current is None:
        current = path.read_text().strip()
    if current != value:
        path.write_text(value + '\n')
        for _ in range(5):
            if path.read_text().strip() == value:
                return True
            time.sleep(0.1)
        raise RuntimeError(f'{name} did not accept {value}')
    return False


def _is_valid_curve_block(temps_bytes, speeds_bytes):
    if len(temps_bytes) != 6 or len(speeds_bytes) != 7:
        return False
    if any(not 25 <= t <= 110 for t in temps_bytes):
        return False
    if any(temps_bytes[i] > temps_bytes[i + 1] for i in range(5)):
        return False
    if any(not 0 <= s <= 150 for s in speeds_bytes):
        return False
    # Allow minor factory EC curve dips (e.g. 49 -> 48 on 16R6EMS1) while rejecting garbage.
    if any(speeds_bytes[i] - speeds_bytes[i + 1] > 5 for i in range(6)):
        return False
    if speeds_bytes[-1] < max(50, speeds_bytes[0]):
        return False
    return True


def ec_read_range(offset, length):
    with EC_IO.open('rb', buffering=0) as f:
        if offset:
            f.seek(offset)
        data = f.read(length)
    if len(data) != length:
        raise RuntimeError('Incomplete EC memory read')
    return data


def ec_read_image():
    return ec_read_range(0, 256)


def ec_write_blocks(blocks):
    if not blocks:
        return
    start = min(addr for addr, _ in blocks)
    end = max(addr + len(vals) for addr, vals in blocks)
    span = end - start
    with EC_IO.open('r+b', buffering=0) as f:
        f.seek(start)
        current = f.read(span)
        if len(current) != span:
            raise RuntimeError('Incomplete EC memory read')
        updates = {}
        for addr, values in blocks:
            for i, val in enumerate(values):
                offset = addr + i
                ival = int(val)
                if current[offset - start] != ival:
                    updates[offset] = ival
        if not updates:
            return
        for offset, val in updates.items():
            f.seek(offset)
            f.write(bytes((val,)))
        f.seek(start)
        verify = f.read(span)
        if len(verify) != span:
            raise RuntimeError('Incomplete EC memory read')
    for offset, val in updates.items():
        if verify[offset - start] != val:
            raise RuntimeError(f'EC offset {offset:#x} did not accept {val}')


def ec_write_bytes(addr, values):
    ec_write_blocks([(addr, values)])


def probe_ec_curve():
    """Verify EC layout matches CONF_G2_6 / 16R6EMS1 before allowing custom curve writes."""
    fan_modes = available_fan_modes()
    if 'advanced' not in fan_modes:
        return {'available': False, 'has_gpu_curve': False, 'fan_modes': fan_modes,
                'reason': 'advanced fan_mode unsupported'}
    if not EC_IO.exists():
        return {'available': False, 'has_gpu_curve': False, 'fan_modes': fan_modes,
                'reason': f'{EC_IO} missing'}
    try:
        fw = (EC / 'fw_version').read_text().strip()
        if not any(fw.startswith(prefix) for prefix in SUPPORTED_FW_PREFIXES):
            return {'available': False, 'has_gpu_curve': False, 'fan_modes': fan_modes,
                    'reason': f'unsupported fw {fw}'}
        fan_mode = read_control('fan_mode')
        ec_cpu_temp = int(round(float((EC / 'cpu/realtime_temperature').read_text().strip())))
        image = ec_read_image()
    except (OSError, ValueError, RuntimeError) as e:
        return {'available': False, 'has_gpu_curve': False, 'fan_modes': fan_modes,
                'reason': f'ec read error: {e}'}

    if fan_mode in EC_FAN_MODE_BYTES and image[EC_FAN_MODE_ADDR] != EC_FAN_MODE_BYTES[fan_mode]:
        return {
            'available': False,
            'has_gpu_curve': False,
            'fan_modes': fan_modes,
            'reason': f'fan_mode mismatch ({fan_mode} vs {image[EC_FAN_MODE_ADDR]:#x})',
        }
    if abs(image[EC_CPU_TEMP_ADDR] - ec_cpu_temp) > 5:
        return {
            'available': False,
            'has_gpu_curve': False,
            'fan_modes': fan_modes,
            'reason': f'cpu temp mismatch ({image[EC_CPU_TEMP_ADDR]} vs {ec_cpu_temp})',
        }

    cpu_temps = image[EC_CPU_CURVE_TEMPS_ADDR:EC_CPU_CURVE_TEMPS_ADDR + 6]
    cpu_speeds = image[EC_CPU_CURVE_SPEEDS_ADDR:EC_CPU_CURVE_SPEEDS_ADDR + 7]
    if not _is_valid_curve_block(cpu_temps, cpu_speeds):
        return {
            'available': False,
            'has_gpu_curve': False,
            'fan_modes': fan_modes,
            'reason': f'unexpected cpu curve bytes temps={list(cpu_temps)} speeds={list(cpu_speeds)}',
        }

    gpu_temps = image[EC_GPU_CURVE_TEMPS_ADDR:EC_GPU_CURVE_TEMPS_ADDR + 6]
    gpu_speeds = image[EC_GPU_CURVE_SPEEDS_ADDR:EC_GPU_CURVE_SPEEDS_ADDR + 7]
    has_gpu_curve = _is_valid_curve_block(gpu_temps, gpu_speeds)
    return {'available': True, 'has_gpu_curve': has_gpu_curve, 'fan_modes': fan_modes, 'reason': 'ok'}


def backup_ec_curve(has_gpu_curve):
    if EC_CURVE_BACKUP.exists():
        return
    span_end = (EC_GPU_CURVE_SPEEDS_ADDR + 7) if has_gpu_curve else (EC_CPU_CURVE_SPEEDS_ADDR + 7)
    base = EC_CPU_CURVE_TEMPS_ADDR
    block = ec_read_range(base, span_end - base)
    payload = {
        'cpu_temps': list(block[0:6]),
        'cpu_speeds': list(block[EC_CPU_CURVE_SPEEDS_ADDR - base:EC_CPU_CURVE_SPEEDS_ADDR - base + 7]),
    }
    if has_gpu_curve:
        payload['gpu_temps'] = list(block[EC_GPU_CURVE_TEMPS_ADDR - base:EC_GPU_CURVE_TEMPS_ADDR - base + 6])
        payload['gpu_speeds'] = list(block[EC_GPU_CURVE_SPEEDS_ADDR - base:EC_GPU_CURVE_SPEEDS_ADDR - base + 7])
    save(EC_CURVE_BACKUP, payload)


def gpu_curve_temps(temps):
    return tuple(max(30, t - GPU_CURVE_OFFSET_C) for t in temps)


def apply_ec_curve(temps, speeds, target_pct, has_gpu_curve):
    # Raise bins below target_pct so software-observed coretemp/GPU heat
    # ramps the fan immediately while higher bins still auto-scale to 100%.
    active_speeds = [max(s, target_pct) for s in speeds]
    blocks = [
        (EC_CPU_CURVE_TEMPS_ADDR, temps),
        (EC_CPU_CURVE_SPEEDS_ADDR, active_speeds),
    ]
    if has_gpu_curve:
        blocks.extend((
            (EC_GPU_CURVE_TEMPS_ADDR, gpu_curve_temps(temps)),
            (EC_GPU_CURVE_SPEEDS_ADDR, active_speeds),
        ))
    ec_write_blocks(blocks)


def restore_ec_curve():
    if not EC_CURVE_BACKUP.exists() or not EC_IO.exists():
        return
    try:
        backup = json.loads(EC_CURVE_BACKUP.read_text())
        blocks = []
        if 'cpu_temps' in backup and 'cpu_speeds' in backup:
            blocks.extend((
                (EC_CPU_CURVE_TEMPS_ADDR, backup['cpu_temps']),
                (EC_CPU_CURVE_SPEEDS_ADDR, backup['cpu_speeds']),
            ))
        if 'gpu_temps' in backup and 'gpu_speeds' in backup:
            blocks.extend((
                (EC_GPU_CURVE_TEMPS_ADDR, backup['gpu_temps']),
                (EC_GPU_CURVE_SPEEDS_ADDR, backup['gpu_speeds']),
            ))
        ec_write_blocks(blocks)
    except (OSError, ValueError, RuntimeError):
        pass


def backup_rapl():
    if RAPL_BACKUP.exists():
        return
    pl1_path = RAPL / 'constraint_0_power_limit_uw'
    pl2_path = RAPL / 'constraint_1_power_limit_uw'
    tau1_path = RAPL / 'constraint_0_time_window_us'
    if not pl1_path.exists() or not pl2_path.exists():
        return
    try:
        payload = {
            'pl1_uw': int(pl1_path.read_text().strip()),
            'pl2_uw': int(pl2_path.read_text().strip()),
        }
        if tau1_path.exists():
            payload['tau1_us'] = int(tau1_path.read_text().strip())
        save(RAPL_BACKUP, payload)
    except (OSError, ValueError):
        pass


def _write_rapl_uw(pl1_uw, pl2_uw, tau1_us=None):
    pl1_path = RAPL / 'constraint_0_power_limit_uw'
    pl2_path = RAPL / 'constraint_1_power_limit_uw'
    if not pl1_path.exists() or not pl2_path.exists():
        return
    pairs = [(pl1_path, int(pl1_uw)), (pl2_path, int(pl2_uw))]
    if tau1_us is not None:
        tau1_path = RAPL / 'constraint_0_time_window_us'
        if tau1_path.exists():
            pairs.append((tau1_path, int(tau1_us)))
    for path, val in pairs:
        try:
            cur = int(path.read_text().strip())
            if cur != val:
                path.write_text(f'{val}\n')
        except (OSError, ValueError):
            pass


def apply_rapl(pl1_w, pl2_w, tau1_s=None):
    backup_rapl()
    tau1_us = int(round(float(tau1_s) * 1_000_000)) if tau1_s is not None else None
    _write_rapl_uw(int(pl1_w) * 1_000_000, int(pl2_w) * 1_000_000, tau1_us=tau1_us)


def restore_rapl():
    if not RAPL_BACKUP.exists():
        return
    try:
        backup = json.loads(RAPL_BACKUP.read_text())
        _write_rapl_uw(backup['pl1_uw'], backup['pl2_uw'], tau1_us=backup.get('tau1_us', 27983872))
    except (OSError, ValueError, KeyError):
        pass


def _write_sysfs_if_changed(path, value):
    if not path.exists():
        return
    try:
        cur = path.read_text().strip()
        if cur != value:
            path.write_text(f'{value}\n')
    except OSError:
        pass


def _epp_paths():
    if not CPUFREQ.exists():
        return ()
    return tuple(sorted(CPUFREQ.glob('policy*/energy_performance_preference')))


def backup_pstate():
    if PSTATE_BACKUP.exists():
        return
    payload = {}
    for key in ('max_perf_pct', 'no_turbo', 'hwp_dynamic_boost'):
        p = PSTATE / key
        if p.exists():
            try:
                payload[key] = int(p.read_text().strip())
            except (OSError, ValueError):
                pass
    epp_paths = _epp_paths()
    if epp_paths:
        try:
            payload['epp'] = epp_paths[0].read_text().strip()
        except OSError:
            pass
    if payload:
        save(PSTATE_BACKUP, payload)


def apply_pstate(epp, max_perf_pct, no_turbo, hwp_dynamic_boost):
    if epp is None and max_perf_pct is None and no_turbo is None and hwp_dynamic_boost is None:
        restore_pstate()
        return
    backup_pstate()
    if max_perf_pct is not None:
        _write_sysfs_if_changed(PSTATE / 'max_perf_pct', str(int(max_perf_pct)))
    if no_turbo is not None:
        _write_sysfs_if_changed(PSTATE / 'no_turbo', '1' if no_turbo else '0')
    if hwp_dynamic_boost is not None:
        _write_sysfs_if_changed(PSTATE / 'hwp_dynamic_boost', '1' if hwp_dynamic_boost else '0')
    if epp is not None:
        for p in _epp_paths():
            avail_path = p.parent / 'energy_performance_available_preferences'
            try:
                if avail_path.exists():
                    avail = avail_path.read_text().split()
                    if epp not in avail:
                        continue
            except OSError:
                continue
            _write_sysfs_if_changed(p, str(epp))


def restore_pstate():
    if not PSTATE_BACKUP.exists():
        return
    try:
        backup = json.loads(PSTATE_BACKUP.read_text())
    except (OSError, ValueError):
        return
    for key in ('max_perf_pct', 'no_turbo', 'hwp_dynamic_boost'):
        if key in backup:
            _write_sysfs_if_changed(PSTATE / key, str(int(backup[key])))
    if 'epp' in backup:
        for p in _epp_paths():
            _write_sysfs_if_changed(p, str(backup['epp']))


def profile_get():
    # Use native busctl: Omarchy documents a Python/PyGObject shutdown race in get.
    raw = run('/usr/bin/busctl', '--system', 'get-property',
              'net.hadess.PowerProfiles', '/net/hadess/PowerProfiles',
              'net.hadess.PowerProfiles', 'ActiveProfile')
    return raw.removeprefix('s ').strip('"')


def profile_set(profile):
    run('/usr/bin/busctl', '--system', 'set-property',
        'net.hadess.PowerProfiles', '/net/hadess/PowerProfiles',
        'net.hadess.PowerProfiles', 'ActiveProfile', 's', profile)


def restore():
    # Stopping the service returns responsibility to the firmware and Omarchy.
    errors = []
    for name, value in [('cooler_boost', 'off'), ('fan_mode', 'auto')]:
        try:
            set_control(name, value)
        except Exception as e:
            errors.append(str(e))
    restore_ec_curve()
    restore_rapl()
    restore_pstate()
    try:
        profile_set('balanced')
    except Exception as e:
        errors.append(str(e))
    STATUS.unlink(missing_ok=True)
    if errors:
        raise RuntimeError('; '.join(errors))


def _file_sig(path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return None


_ORIGINAL_TEMPERATURE = temperature
_ORIGINAL_GPU_TEMPERATURE = gpu_temperature
_ORIGINAL_SLEEP = time.sleep


def _wait_with_pipe(wake_r, delay):
    deadline = time.monotonic() + delay
    woken = False
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return woken
        try:
            ready, _, _ = select.select([wake_r], [], [], remaining)
        except InterruptedError:
            continue
        if not ready:
            return woken
        woken = True
        try:
            while os.read(wake_r, 64):
                pass
        except BlockingIOError:
            pass
        return True


def daemon():
    with locked('daemon.lock', nonblocking=True):
        pid_file = RUNTIME / 'daemon.pid'
        pid_file.write_text(f'{os.getpid()}\n')
        curve_stat = _file_sig(CURVE_CONFIG)
        curve_temps, curve_speeds = load_curve()
        policy = Policy(curve_temps, curve_speeds)
        stopping = False

        def stop(*_):
            nonlocal stopping
            stopping = True

        def wake(*_):
            pass

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        signal.signal(signal.SIGUSR1, wake)

        wake_r = wake_w = prev_wakeup = None
        if time.sleep is _ORIGINAL_SLEEP:
            wake_r, wake_w = os.pipe()
            os.set_blocking(wake_r, False)
            os.set_blocking(wake_w, False)
            prev_wakeup = signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)

        config_stat = object()
        config_data = None
        last_profile_check = float('-inf')
        last_curve_verify = float('-inf')
        last_probe_check = float('-inf')
        actual_profile = None
        last_log = None
        ec_probe = None
        last_fan_mode = None
        last_ec_curve = None
        last_energy_uj = None
        last_energy_mono = None
        energy_wrap_uj = max_energy_range_uj()
        prev_mono = time.monotonic()
        prev_boot = time.clock_gettime(time.CLOCK_BOOTTIME)
        last_closed_log = float('-inf')
        lid_timer = LidTimer()
        next_tick = prev_mono
        poll_interval = POLL_INTERVAL_S

        try:
            while not stopping:
                now = time.monotonic()
                wall_now = time.time()
                # Re-sync EC curve and power profile immediately after suspend/resume.
                boot = time.clock_gettime(time.CLOCK_BOOTTIME)
                slept = sleep_delta(prev_boot, boot, prev_mono, now)
                if slept:
                    ec_probe = None
                    # Never carry a cool pre-sleep filter through a hot wake.
                    policy._reset_dynamic()
                    last_ec_curve = None
                    last_profile_check = float('-inf')
                    last_energy_uj = None
                    last_energy_mono = None
                prev_mono, prev_boot = now, boot
                poll_interval = POLL_INTERVAL_S

                status = {'updated': wall_now}
                try:
                    new_config_stat = _file_sig(CONFIG)
                    if new_config_stat != config_stat or config_data is None:
                        config_data = configuration()
                        config_stat = new_config_stat
                    mode = config_data['mode']

                    new_curve_stat = _file_sig(CURVE_CONFIG)
                    if new_curve_stat != curve_stat:
                        curve_temps, curve_speeds = load_curve()
                        policy.reset_curve(curve_temps, curve_speeds)
                        last_ec_curve = None
                        curve_stat = new_curve_stat

                    if (temperature is _ORIGINAL_TEMPERATURE
                            and gpu_temperature is _ORIGINAL_GPU_TEMPERATURE):
                        cpu_temp, gpu_temp, temp = sample_thermal_state()
                    else:
                        cpu_temp = temperature()
                        gpu_temp = gpu_temperature()
                        temp = effective_temperature(cpu_temp, gpu_temp)

                    current_rpm = rpm()
                    ac_online = on_ac_power()
                    pct = battery_percent()
                    closed = lid_closed()
                    display = external_display() if closed else None
                    guarded = mode == 'dynamic' and closed is True and display is False
                    status.update(on_ac=ac_online, lid_closed=closed, external_display=display,
                                  battery_pct=pct, lid_guard=guarded,
                                  resume_after_s=slept or None,
                                  low_battery=not ac_online and pct is not None and pct <= LOW_BATTERY_PCT)
                    if ec_probe is None or (not ec_probe['available']
                                            and now - last_probe_check >= EC_PROBE_RETRY_S):
                        ec_probe = probe_ec_curve()
                        last_probe_check = now
                    ec_curve = ec_probe['available']
                    cur_energy_uj = package_energy_uj()
                    pkg_power_w = compute_pkg_power_w(
                        last_energy_uj, cur_energy_uj,
                        (now - last_energy_mono) if last_energy_mono is not None else 0.0,
                        energy_wrap_uj,
                    )
                    if cur_energy_uj is not None:
                        last_energy_uj = cur_energy_uj
                        last_energy_mono = now
                    decision = policy.step(
                        mode, temp, now,
                        ec_curve=ec_curve, fan_rpm=current_rpm,
                        gpu_temp=gpu_temp, on_ac=ac_online, pkg_power_w=pkg_power_w,
                        closed_undocked=guarded, battery_pct=pct,
                        allow_quiet_curve=closed is False and curve_stat is None,
                    )
                    fast_poll = guarded or policy.emergency or policy.turbo_cap or (
                        mode == 'dynamic' and temp is not None and (
                            temp >= 66
                            or abs(policy.temp_rate) >= 0.5
                            or (policy.filtered_temp is not None
                                and abs(temp - policy.filtered_temp) >= 4)
                        )
                    )
                    poll_interval = POLL_FAST_INTERVAL_S if fast_poll else POLL_INTERVAL_S

                    modes_avail = ec_probe.get('fan_modes') or available_fan_modes()
                    target_fan_mode = decision.fan_mode if decision.fan_mode in modes_avail else 'auto'


                    status.update(
                        mode=mode,
                        tier=decision.tier,
                        chassis_limit=mode == 'dynamic' and decision.tier == 'warm' and policy.chassis_limit,
                        temperature=temp,
                        filtered_temperature=round(policy.filtered_temp, 1) if policy.filtered_temp is not None else None,
                        soak_temperature=round(policy.soak_temp, 1) if policy.soak_temp is not None else None,
                        soak_power_proxy_c=round(policy.soak_power_proxy_c, 1) if policy.soak_power_proxy_c is not None else None,
                        temp_rate=round(policy.temp_rate, 2) if mode == 'dynamic' else None,
                        cpu_temperature=cpu_temp,
                        gpu_temperature=gpu_temp,
                        stage=decision.stage,
                        fan_mode=target_fan_mode,
                        target_fan=decision.target_fan,
                        ec_fan=ec_fan_speed(),
                        fan_plateau=decision.fan_plateau,
                        curve_active=ec_curve and target_fan_mode == 'advanced',
                        ec_probe_reason=ec_probe.get('reason'),
                        curve_temps=list(curve_temps),
                        curve_speeds=list(policy.active_speeds),
                        cpu_freq_mhz=cpu_freq_mhz(),
                        pkg_power_w=pkg_power_w,
                    )

                    # Apply cooler_boost and custom EC curve before enabling advanced fan mode.
                    if mode == 'boost' and decision.boost:
                        if ec_curve and last_fan_mode == 'advanced':
                            restore_ec_curve()
                            last_ec_curve = None
                        set_control('fan_mode', 'auto')
                        set_control('cooler_boost', 'on')
                    else:
                        set_control('cooler_boost', 'off')
                        current_fan_mode = read_control('fan_mode')
                        if ec_curve and target_fan_mode == 'advanced' and decision.target_fan is not None:
                            backup_ec_curve(ec_probe['has_gpu_curve'])
                            programmed_speeds = tuple(max(s, decision.target_fan) for s in policy.active_speeds)
                            desired_curve = (curve_temps, programmed_speeds, ec_probe['has_gpu_curve'])
                            if (desired_curve != last_ec_curve
                                    or current_fan_mode != 'advanced'
                                    or now - last_curve_verify >= CURVE_VERIFY_INTERVAL_S):
                                apply_ec_curve(curve_temps, policy.active_speeds, decision.target_fan,
                                               ec_probe['has_gpu_curve'])
                                last_ec_curve = desired_curve
                                last_curve_verify = now
                        elif ec_curve and last_fan_mode == 'advanced' and target_fan_mode != 'advanced':
                            restore_ec_curve()
                            last_ec_curve = None
                        if current_fan_mode != target_fan_mode:
                            set_control('fan_mode', target_fan_mode, current=current_fan_mode)
                    last_fan_mode = target_fan_mode

                    if decision.profile != actual_profile or now - last_profile_check >= PROFILE_CHECK_INTERVAL_S:
                        actual_profile = profile_get()
                        if actual_profile != decision.profile:
                            profile_set(decision.profile)
                            actual_profile = profile_get()
                            if actual_profile != decision.profile:
                                raise RuntimeError('Power profile change did not take effect')
                        last_profile_check = now

                    # Apply CPU p-state & EPP after profile_set so power-profiles-daemon doesn't override EPP.
                    apply_pstate(
                        decision.epp,
                        decision.max_perf_pct,
                        decision.no_turbo,
                        decision.hwp_dynamic_boost,
                    )

                    rapl_pair = decision.rapl_w
                    if rapl_pair is not None:
                        apply_rapl(*rapl_pair, tau1_s=decision.rapl_tau_s)
                    else:
                        restore_rapl()
                    status.update(
                        profile=actual_profile,
                        boost=decision.boost,
                        rpm=current_rpm,
                        rapl_w=list(rapl_pair) if rapl_pair else None,
                        rapl_tau_s=decision.rapl_tau_s,
                        epp=decision.epp,
                        max_perf_pct=decision.max_perf_pct,
                        no_turbo=decision.no_turbo,
                    )
                except Exception as e:
                    status['error'] = str(e)
                    actual_profile = None
                    ec_probe = None
                    last_ec_curve = None

                eligible = (status.get('lid_guard') and status.get('on_ac') is False
                            and discharging())
                sleep_state, sleep_in = lid_timer.update(now, eligible, resumed=bool(slept))
                status.update(lid_sleep=sleep_state, lid_sleep_in_s=sleep_in)
                save(STATUS, status)
                log = (status.get('mode'), status.get('tier'), status.get('stage'),
                       status.get('fan_mode'), status.get('target_fan'), status.get('error'))
                log += tuple(status.get(k) for k in ('on_ac', 'lid_closed', 'lid_guard', 'low_battery', 'lid_sleep'))
                if (log != last_log or slept or
                        (status.get('lid_guard') and now - last_closed_log >= CLOSED_LOG_INTERVAL_S)):
                    last_closed_log = now
                    print(json.dumps(status), flush=True)
                    last_log = log
                if stopping:
                    break

                target = next_tick + poll_interval
                now_after = time.monotonic()
                if target <= now_after:
                    next_tick = now_after
                elif wake_r is not None:
                    woken = _wait_with_pipe(wake_r, target - now_after)
                    next_tick = time.monotonic() if woken else target
                else:
                    time.sleep(poll_interval)
                    next_tick = time.monotonic()
        finally:
            if prev_wakeup is not None:
                signal.set_wakeup_fd(prev_wakeup)
            if wake_r is not None:
                os.close(wake_r)
                os.close(wake_w)
            pid_file.unlink(missing_ok=True)


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in (*MODES, 'toggle', 'cycle', 'daemon', 'restore'):
        raise ValueError('Expected quiet, balanced, dynamic, boost, toggle, cycle, daemon or restore')
    if os.geteuid() != 0:
        raise PermissionError('Run this fixed helper through pkexec or systemd')
    directories()
    command = sys.argv[1]
    if command == 'daemon':
        daemon()
    elif command == 'restore':
        restore()
    else:
        select_mode(command)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
