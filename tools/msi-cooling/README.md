# MSI cooling presets

Setup for **an MSI GF63 Thin 11UC**, with Omarchy,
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

| Temperature | Open-lid AC, moderate load (dGPU suspended or < 64°C) | Standard |
| --- | --- | --- |
| <= 36°C | 30% | 30% |
| 44°C | 32% | 38% |
| 52°C | 34% | 46% |
| 60°C | 40% | 54% |
| 68°C | 52% | 60% |
| 76°C | 76% | 80% |
| >= 84°C | 100% | 100% |

The quieter built-in AC curve covers idle and ordinary CPU work. It requests
36% at 54°C, 37% at 56°C, 38% at 58°C and 40% at 60°C before the quiet chassis
floor or predictive lead, and skips the extra soak bonus so fans stay calm when
heat soak climbs during normal multitasking. It applies to both the software
target and EC tables. Power readings above 8 W still feed the heat estimate
immediately. Crossing 8 or 12 W alone does not switch curves.

The standard curve takes over at sustained `>= 20 W` package power for 4 s
(returning below `16 W`), `68°C` filtered temperature, sustained `>= 68°C` raw
for 4 s, a confirmed rising forecast `>= 68°C` (sustained `>= 60°C` raw for
4 s), `74°C` raw temperature, active GPU temperature `>= 64°C` (returning when
suspended or `<= 60°C`), a closed or unknown lid, missing power readings, zero
fan RPM, battery operation or Hot/Throttle. Brief 62–73°C desktop bursts and
short `< 4 s` power spikes stay on the quieter curve while Warm (`62°C`) and
chassis (`55.5°C` soak) CPU power limits still trim heat silently.
Custom curve files remain authoritative. Emergency control overrides both
curves. CPU power limits, turbo settings and performance caps are unchanged.
On the quieter curve, adjustments are limited to two points per sample when
the current target is at most 54% and demand is below 56%. In that range
a decrease requires 15 seconds of lower demand even after a 3°C dip.
Further downward steps can follow while demand stays lower.
`msi-cooling curve` shows the selected curve, and `msi-cooling status`
shows the target and measured RPM.

Because the GF63 Thin 11UC's metal chassis conducts CPU/GPU warmth to the palm
rest and keyboard deck, the curve ramps `30–60%` across `36–68°C` (reaching the
~3600 RPM non-boost ceiling smoothly at `68°C`) and retains the `80%` and `100%`
EC safety bins above. `soak_temperature` is a chassis-heat proxy, not a skin-temperature sensor: this
model exposes CPU/GPU and component sensors, but no keyboard-deck or palm-rest
sensor. It is a 3-minute EMA of filtered CPU/GPU heat, raised by a RAPL
power-derived equivalent (`54°C + 0.45°C/W × (package power − 8W)`, capped
at 92°C) only when package power exceeds `8W`. At idle (`<= 8W`), the power
proxy stays inactive so `soak_temperature` decays naturally toward the cool
CPU temperature instead of pinning at `54°C`. That lets sustained package heat
build a fan bonus and Warm tier even when fan cooling keeps die temperature
down; if RAPL power is unavailable, the proxy falls back to filtered CPU/GPU
heat. It adds up to `+6%` fan speed above `56°C`. An asymmetric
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

In Dynamic the chassis fan floor engages at 55.5°C soak and releases at
54.8°C. At moderate AC loads it starts at 38% (~2,280 RPM), holds 38% through
56°C (including the cool-down window above 54.8°C so there is no step jump),
then rises gently to 39% at 56.5°C, 40% at 57°C, 42% at 58°C, 46% at 60°C and
caps at 48% (~2,880 RPM) from 61°C soak while below 68°C and 20 W. Because the
fan runs much quieter under moderate sustained load, the metal deck can feel
warmer while `17 W / 23 W` (`74%` CPU cap) limits burst heat. With the
standard curve, the stronger floor remains 52% at 55.5°C, 56% at 56°C and 60%
at 56.5°C or above. Higher temperature targets always win. The usual settling
and deadband rules apply to decreases.
At 55.5°C soak, Warm uses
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
older cooling bindings rather than duplicating them. Then run as your user, without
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
| Fn+F7 or Super+F7 | Cycle Quiet → Balanced → Dynamic → Quiet (never enables Cooler Boost) |
| Super+Shift+F7 | Same cycle |
| Super+Ctrl+F7 | Select Dynamic |
| Super+Alt+F7 | Show applied mode, target fan %, EC %, RPM, and temperature |

`msi-cooling quiet`, `balanced`, and `dynamic` select the everyday modes;
`msi-cooling boost` and `msi-cooling toggle` remain available strictly as manual
emergency Cooler Boost overrides (cycling from `boost` returns to `dynamic`).
`msi-cooling curve` displays the active custom heat curve.
`msi-cooler-boost` is retained as a compatibility command for the manual toggle;
the F7 bindings use `cycle` instead.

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
