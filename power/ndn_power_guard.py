#!/usr/bin/env python3
"""NDN power guard: keep the Orin under a watt limit (default 60 W, measured on the board's power rails).
Designed by Neural Deep Net.

Reads the INA3221 rail sensors 4 times a second and steers the GPU top clock through the root helper
/usr/local/sbin/ndn-gpu-cap (installed by power/install_gpu_cap.sh, sudo-allowed for one user):
  - 1 s average over (limit - 4 W)  -> one GPU clock step down
  - 1 s average over the limit       -> two steps down; already at the bottom -> ComfyUI back to safe (CPU) mode
  - 30 s under (limit - 15 W)        -> one step back up, never above the target in ~/.config/ndn/gpu_cap_mhz
Settings (optional): ~/.config/ndn/power_limit_w (watts), ~/.config/ndn/gpu_cap_mhz (highest clock the guard may use).
Log: ~/.local/state/ndn-power-guard.log   Status: ~/.local/state/ndn-power-guard.json
"""
import glob, json, os, subprocess, time
from collections import deque

HOME = os.path.expanduser("~")
CONF = os.path.join(HOME, ".config", "ndn")
STATE = os.path.join(HOME, ".local", "state")
LOG = os.path.join(STATE, "ndn-power-guard.log")
STATUS = os.path.join(STATE, "ndn-power-guard.json")
HELPER = "/usr/local/sbin/ndn-gpu-cap"
DEV = "/sys/class/devfreq/17000000.gpu"
CEIL_MHZ = 1122                       # same hard ceiling as the root helper (1300 MHz froze the board on 65 W)


def log(msg):
    os.makedirs(STATE, exist_ok=True)
    if os.path.exists(LOG) and os.path.getsize(LOG) > 2_000_000:
        os.replace(LOG, LOG + ".1")
    with open(LOG, "a") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def read_num(path, default):
    try:
        return float(open(path).read().strip())
    except (OSError, ValueError):
        return default


def rails():
    """[(in_path, curr_path)] for every labelled INA3221 channel except the shunt-sum one."""
    out = []
    for lab in glob.glob("/sys/bus/i2c/drivers/ina3221/*/hwmon/hwmon*/in*_label"):
        if "sum" in open(lab).read().lower():
            continue
        n = os.path.basename(lab)[2:].split("_")[0]
        d = os.path.dirname(lab)
        if os.path.exists(f"{d}/in{n}_input") and os.path.exists(f"{d}/curr{n}_input"):
            out.append((f"{d}/in{n}_input", f"{d}/curr{n}_input"))
    return out


def watts(chs):
    return sum(read_num(v, 0) * read_num(c, 0) for v, c in chs) / 1e6     # mV * mA -> W


def freqs_mhz():
    return sorted(int(f) // 1_000_000 for f in open(f"{DEV}/available_frequencies").read().split())


def cur_cap_mhz():
    return int(read_num(f"{DEV}/max_freq", 0)) // 1_000_000


def set_cap(mhz, why):
    r = subprocess.run(["sudo", "-n", HELPER, str(mhz)], capture_output=True, text=True, timeout=10)
    log(f"cap -> {mhz} MHz ({why}): {(r.stdout or r.stderr).strip()}")
    return r.returncode == 0


def comfy_safe(why):
    mode = open(os.path.join(HOME, "ComfyUI", ".mode")).read().strip() if os.path.exists(os.path.join(HOME, "ComfyUI", ".mode")) else ""
    if mode == "gpu":
        subprocess.run([os.path.join(HOME, "ComfyUI", "start.sh"), "safe"], capture_output=True, timeout=60)
        log(f"ComfyUI switched to safe (CPU) mode: {why}")


def main():
    chs = rails()
    steps = freqs_mhz()
    have_helper = os.path.exists(HELPER)
    log(f"guard up: {len(chs)} rails, limit {read_num(os.path.join(CONF, 'power_limit_w'), 60):g} W, "
        f"GPU cap now {cur_cap_mhz()} MHz, helper {'installed' if have_helper else 'MISSING (watch only)'}")
    win = deque(maxlen=4)                     # 1 s of samples
    calm_since = time.time()
    peak = 0.0
    last_status = 0.0
    while True:
        limit = read_num(os.path.join(CONF, "power_limit_w"), 60.0)
        target = int(min(read_num(os.path.join(CONF, "gpu_cap_mhz"), 816), CEIL_MHZ))
        w = watts(chs)
        win.append(w)
        peak = max(peak, w)
        avg = sum(win) / len(win)
        cap = cur_cap_mhz()
        lower = [f for f in steps if f < cap]
        if len(win) == win.maxlen and avg > limit - 4:
            have_helper = os.path.exists(HELPER)
            if avg > limit and not lower:
                comfy_safe(f"{avg:.1f} W over the {limit:g} W limit at the lowest GPU clock")
            elif have_helper and lower:
                n = 2 if avg > limit else 1
                set_cap(lower[-n] if len(lower) >= n else lower[0], f"{avg:.1f} W, limit {limit:g} W")
            elif avg > limit:
                comfy_safe(f"{avg:.1f} W over the {limit:g} W limit and no clock helper")
            win.clear()
            calm_since = time.time()
        elif avg > limit - 15:
            calm_since = time.time()
        elif time.time() - calm_since > 30 and os.path.exists(HELPER):
            if cap > target:                                     # target was lowered by hand: follow it
                set_cap(max([f for f in steps if f <= target] or [steps[0]]), "new target")
            else:
                higher = [f for f in steps if cap < f <= target]
                if higher:
                    set_cap(higher[0], f"calm at {avg:.1f} W")
            calm_since = time.time()
        if time.time() - last_status > 5:
            tmp = STATUS + ".tmp"
            json.dump({"t": int(time.time()), "watts": round(avg, 1), "peak_w": round(peak, 1), "limit_w": limit,
                       "gpu_cap_mhz": cap, "target_mhz": target, "helper": os.path.exists(HELPER)}, open(tmp, "w"))
            os.replace(tmp, STATUS)
            last_status = time.time()
        time.sleep(0.25)


if __name__ == "__main__":
    main()
