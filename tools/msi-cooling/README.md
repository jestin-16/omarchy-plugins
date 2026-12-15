# MSI cooling presets

Personal setup for **user `jestin` on an MSI GF63 Thin 11UC**, with Omarchy,
`msi-ec`, and power-profiles-daemon already installed. Paths, Polkit authorization,
and the keyboard hardware match deliberately target that setup.

| Mode | Behavior |
| --- | --- |
| Quiet | Power Saver profile; `silent` EC fan mode |
| Balanced | Balanced profile; `auto` firmware fan mode |
| Dynamic | Smooth CPU/GPU heat-based fan curve (`advanced` EC mode) and staged CPU power limits; Cooler Boost is never engaged automatically |
| Boost | Balanced profile; Cooler Boost on (maximum fan speed) |

The controller samples CPU temperatures (`coretemp` and `msi-ec`), fan RPM,
AC/battery state, Intel RAPL energy (`pkg_power_w`), and the active MSI GPU
temperature every 5 seconds when cool/steady, or every 2 seconds under load,
turbo capping, emergency protection, or rapid heat change (`>= 66°C`,
`|dT/dt| >= 0.5°C/s`, or `>= 4°C` shift). When the dGPU is active, it weights
GPU heat (`+0..5°C` above `50°C`) and combined CPU+GPU shared-heatsink load
(`+0..4°C` when both are `>= 58°C`), and programs GPU EC thresholds `4°C` below
CPU thresholds. In **Dynamic** mode, when the verified MSI EC debug interface
(`/sys/kernel/debug/ec/ec0/io` via `ec_sys` with `write_support=1`) is
available, it continuously interpolates a smooth fan speed target across these
curve anchors (from `30%` at `<= 36°C` to `100%` at `>= 84°C`) and programs the
EC in `fan_mode = advanced`:

| Temperature | Target fan speed |
| --- | --- |
| <= 36°C | 30% |
| 44°C | 38% |
| 52°C | 46% |
| 60°C | 54% |
| 68°C | 60% |
| 76°C | 80% (EC safety bin) |
| >= 84°C | 100% (EC safety bin) |

Because the GF63 Thin 11UC's metal chassis conducts CPU/GPU warmth to the palm
rest and keyboard deck, the curve ramps `30–60%` across `36–68°C` (reaching the
~3600 RPM non-boost ceiling smoothly at `68°C`) and retains the `80%` and `100%`
EC safety bins above. `soak_temperature` is a chassis-heat proxy, not a skin-temperature sensor: this
model exposes CPU/GPU and component sensors, but no keyboard-deck or palm-rest
sensor. It is a 3-minute EMA of the higher of filtered CPU/GPU heat and a RAPL
power-derived equivalent (`54°C + 0.45°C/W × max(0, package power − 8W)`, capped
at 92°C). That lets sustained package heat build a fan bonus and Warm tier even
when fan cooling keeps die temperature down; if RAPL power is unavailable, the
proxy falls back to filtered CPU/GPU heat. It adds up to `+6%` fan speed above
`56°C`. An asymmetric
thermal filter (`4.5s` ramp-up / adaptive `14s` → `7s` cool-down on sharp
load drops) with bounded spike damping from idle ignores brief single-core
bursts while tracking sustained loads immediately, and a predictive `dT/dt`
lead (`+0..7°C` when rising `>= 0.4°C/s` above `54°C`) pre-spins the fan ahead
of mechanical spin-up lag (`3°C` hysteresis gate, `15s` settle hold, `2%`
deadband).

### Chassis comfort on AC

At 18:46 IST on 14 December 2026 the deck felt slightly too warm with a
52°C CPU, 9.1 W package power, a suspended dGPU and 2,944 RPM. The soak
estimate was 58.0°C after a logged 62.2°C peak a few minutes earlier.
At 18:54 the deck still felt warm at 55.7°C soak, 54°C CPU, 12.2 W
and 2,874 RPM. The previous 57.5°C trigger had stayed inactive. The
laptop exposes no surface sensor, so these values are comfort references
for the internal heat estimate.

In Dynamic on AC the minimum fan target follows the soak estimate. It
requests 40% at 54°C, 48% at 55°C, 52% at 55.5°C, 56% at 56°C and
60% at 56.5°C and above, subject to the normal deadband and settling
delay. Higher curve targets still win. At 55.5°C soak, Warm uses
17 W / 23 W with a 3 s window and a 74% CPU cap. At or below 54.8°C
soak it releases that extra limit. The usual Warm exit
rules still apply. The status line shows `chassis cooling` and the JSON
field `chassis_limit` is true while this extra power limit applies.
Hot, Throttle and emergency limits take priority. On battery, the same soak thresholds activate a fan floor and the existing
16/22 W Warm limit (68% CPU). At 15% battery or less, Dynamic uses at
least the Warm power restrictions even if the CPU is cool.

### Closed lid and resume

While Linux and this service are running, Dynamic checks the lid and DRM
connectors. A closed lid with all external connectors disconnected selects
power saver, disables turbo and caps the CPU at 50% with 12/16 W package
limits. The EC target is at least 46%, rising to at least 60% from 55°C.
Hotter targets and emergency fan protection still apply. Cooler Boost remains
manual. An open lid, connected external display or another preset ends the
closed-lid policy. Unavailable lid or display data prevents automatic sleep.

On confirmed battery discharge, 60 seconds of continuously observed closed,
undocked operation triggers a suspend request. AC never triggers it. The
controller rechecks the conditions and logind inhibitors before requesting
sleep. Blocking inhibitors and unavailable checks defer the request by
another minute. Delay inhibitors run through logind. Resume starts a fresh
grace period and refreshes the EC, temperature and CPU controls. A process
that needs to remain awake should hold a sleep inhibitor.

Use `msi-cooling status` for the countdown and `journalctl -u msi-cooling.service`
for events. The service logs lid transitions, battery percentage, power,
resume duration and sleep requests along with thermal data. While guarded it
also logs at least once a minute. A request alone does not confirm suspend.

The controller cannot run at the encrypted disk prompt or during suspend.
Fully shut down and verify power-off before packing the laptop.

Because physical non-boost airflow caps at ~3600 RPM and single-core 4.5 GHz
turbo bursts bypass package RAPL limits — and stock 28-second RAPL windows let
PL2 bursts heat-soak the metal chassis — Dynamic actively manages CPU power
(`intel-rapl:0` PL1/PL2 + PL1 `tau` window) and `intel_pstate` / EPP
(`energy_performance_preference`, `max_perf_pct`, `hwp_dynamic_boost`,
`no_turbo`) across 4 cool-chassis hysteresis-guarded tiers (tightened automatically
on battery), plus fast raw-temperature guards (`>= 74°C` -> Warm immediately,
`>= 78°C` held 3s -> Hot, `>= 83°C` held 3s -> Throttle):

- **Cool** (`< 62°C` AC / `< 56°C` BAT and below the Warm entry thresholds): `balanced`, EPP `balance_power`, `90%` max clock (~4.05 GHz), dynamic boost off, RAPL `26W / 34W` (`5s` tau; `20W / 26W · 4s` BAT).
- **Warm** (AC at 62°C or 55.5°C soak, battery at 56°C or 58.5°C soak, raw at 74°C or GPU at 64°C, with release at 56°C AC or 50°C battery once the chassis limit is clear, soak is at or below 55.5°C and the GPU is below 64°C): `balanced`, EPP `balance_power`, `78%` max clock (~3.5 GHz), RAPL `20W / 27W` (`4s` tau; `16W / 22W · 3s` BAT).
- **Hot** (`>= 70°C` held 8s, raw `>= 78°C` held 3s, or `>= 75°C` filtered immediately, until `<= 62°C` held 12s, or GPU `>= 72°C`): `power-saver`, EPP `power`, `68%` max clock, RAPL `16W / 22W` (`3s` tau; `14W / 18W · 2s` BAT).
- **Throttle** (`>= 77°C` held 6s, raw `>= 83°C` held 3s, or `>= 82°C` filtered immediately, until `<= 68°C` held 12s): `power-saver`, `no_turbo=1` (`60%` base clock cap), RAPL `14W / 19W` (`2s` tau), and the top of the custom fan curve. Dynamic never switches on Cooler Boost, including during emergency protection.

If `/sys/kernel/debug/ec/ec0/io` is unavailable or fails EC layout verification,
Dynamic leaves fan control in the firmware's `auto` mode and continues to manage
CPU power from measured CPU and GPU heat. It does not step into Cooler Boost.

At 92°C, after 10 seconds without usable CPU temperature readings, or after 12
seconds of zero fan RPM while commanded `>= 45%`, every mode engages emergency
protection (`power-saver`, `no_turbo=1`, `50%` clock cap, `14W / 18W` RAPL, and
the verified custom fan curve at 100%; if unavailable, firmware `auto`). It does
not engage Cooler Boost. That override clears after at least 30 seconds at 78°C or
below (and non-zero fan RPM if a fan stall occurred) and at least 60 seconds of
protection. These are personal policy defaults, not MSI-specified thresholds or a
replacement for firmware protection.

The original EC fan curve, RAPL limits, and `intel_pstate` / EPP settings are
backed up under `/var/lib/msi-cooling/` before custom writes and restored when
switching to `balanced` or stopping the service. Root-only custom curve overrides
can optionally be placed in `/var/lib/msi-cooling/curve.json`
(`{"temps": [6 ints], "speeds": [7 ints]}`).

The selected preset owns the active power profile while the service runs. The
controller checks for profile changes every 30 seconds, including changes made
by charger/battery switching.

## Install on this machine

Back up existing files in the destinations before copying this source snapshot.
From the repository root:

```bash
mkdir -p ~/.local/share/msi-cooling ~/.local/bin
cp -a tools/msi-cooling/. ~/.local/share/msi-cooling/
install -m 0755 tools/msi-cooling/bin/msi-cooling ~/.local/bin/msi-cooling
install -m 0755 tools/msi-cooling/bin/msi-cooler-boost ~/.local/bin/msi-cooler-boost
```

Add the contents of `bindings.lua` to `~/.config/hypr/bindings.lua`, replacing any
older cooling bindings rather than duplicating them. Then run as Jestin, without
prefixing the setup command with sudo:

```bash
bash ~/.local/share/msi-cooling/setup.sh
```

The installer asks for sudo to install a root-owned controller, system service,
narrow Polkit action, and model-specific keyboard mapping. It saves replaced
system files under `/var/lib/msi-cooling/install-backup.*`, enables the service at
boot, reloads Hyprland, and checks controller health. The initial mode is Dynamic;
subsequent selections persist in `/var/lib/msi-cooling/mode.json`.

Fn+F7 maps scan `0x8a` to Linux keycode 202 (`XF86Launch3`). After first installing
that mapping, save work and log out/in once if the running desktop does not see
the new key capability. Super+F7 works without that hardware mapping.

## Shortcuts and commands

| Shortcut | Action |
| --- | --- |
| Fn+F7 or Super+F7 | Cycle Quiet → Balanced → Dynamic → Boost → Quiet |
| Super+Shift+F7 | Same cycle |
| Super+Ctrl+F7 | Select Dynamic |
| Super+Alt+F7 | Show applied mode, target fan %, EC %, RPM, and temperature |

`msi-cooling quiet`, `balanced`, `dynamic`, and `boost` select modes directly.
`msi-cooling curve` displays the active custom heat curve.
`msi-cooling toggle` temporarily selects Boost and returns to the previous preset
when repeated. `msi-cooler-boost` is retained as a compatibility command for that
toggle; the F7 bindings use `cycle` instead.

Selection notifications appear immediately and replace the recent cooling toast.
They acknowledge the saved selection; hardware follows on the next controller
tick. Temperature, target fan %, and fan RPM appear in the status view.

To stop automatic control and restore automatic fans, original EC curve, plus
Balanced power:

```bash
sudo systemctl disable --now msi-cooling.service
```

Diagnostic commands:

```bash
systemctl status msi-cooling.service
journalctl -u msi-cooling.service -n 30 --no-pager
msi-cooling status
msi-cooling curve
sudo python3 ~/.local/share/msi-cooling/check-fn-f7.py
```

The keyboard diagnostic observes only the mapped key for 12 seconds and does not
grab or change the keyboard.

## Tests

```bash
python3 tools/msi-cooling/test_controller.py
python3 tools/msi-cooling/test_frontend.py
```

Tests use simulated sensors, temporary files, and mocked notification/privilege
commands. They do not change the real laptop's fans or power profile.
