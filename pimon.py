#!/usr/bin/env python3
"""pimon - btop-like monitor for muse-pi with VideoCore GPU stats. Tokyo Night theme."""
import os
ORIG_TERM = os.environ.get("TERM", "")
BRAILLE = ORIG_TERM not in ("", "linux")
if ORIG_TERM in ("", "linux"):
    os.environ["TERM"] = "xterm-256color"  # tty console: need 256 colors
import curses, time, subprocess, collections, re, ctypes, fcntl, struct

# Tokyo Night palette (256-color approximations)
C_BG, C_FG, C_BLUE, C_CYAN, C_GREEN, C_MAGENTA, C_RED, C_YELLOW, C_DIM, C_BORDER = range(1, 11)
COLORS = {
    C_BG: (234, -1), C_FG: (189, -1), C_BLUE: (111, -1), C_CYAN: (117, -1),
    C_GREEN: (150, -1), C_MAGENTA: (176, -1), C_RED: (196, -1), C_YELLOW: (179, -1),
    C_DIM: (60, -1), C_BORDER: (59, -1),
}
BLOCKS = " ▁▂▃▄▅▆▇█"

def read_cpu():
    rows = []
    with open("/proc/stat") as f:
        for line in f:
            if line.startswith("cpu"):
                p = line.split()
                rows.append((p[0], list(map(int, p[1:8]))))
    return rows

def cpu_pcts(prev, cur):
    out = []
    for (n1, a), (n2, b) in zip(prev, cur):
        d = [y - x for x, y in zip(a, b)]
        total = sum(d) or 1
        idle = d[3] + d[4]
        out.append((n2, 100.0 * (total - idle) / total))
    return out

def read_mem():
    m = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":")
            m[k] = int(v.split()[0]) * 1024
    return m

def read_net():
    tot = [0, 0]
    with open("/proc/net/dev") as f:
        for line in f.readlines()[2:]:
            name, rest = line.split(":")
            if name.strip() == "lo":
                continue
            p = rest.split()
            tot[0] += int(p[0]); tot[1] += int(p[8])
    return tot

def gpu_engine_ns():
    """Sum drm-engine time (ns) across processes via fdinfo."""
    total = 0
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        d = f"/proc/{pid}/fdinfo"
        try:
            fds = os.listdir(d)
        except OSError:
            continue
        for fd in fds:
            try:
                with open(f"{d}/{fd}") as f:
                    for line in f:
                        if line.startswith("drm-engine-") and ":" in line:
                            v = line.split(":")[1].split()
                            if v and v[0].isdigit():
                                total += int(v[0])
            except OSError:
                pass
    return total

class V3DPerfmon:
    """Global perfmon: CLE active cycles (55) + cycle count (32)."""
    def __init__(self):
        self.fd = None; self.id = 0
        try:
            self.fd = os.open("/dev/dri/renderD128", os.O_RDWR)
            counters = bytes([32, 55]) + bytes(30)
            buf = bytearray(struct.pack("II", 0, 2) + counters)
            # DRM_IOCTL_V3D_PERFMON_CREATE = _IOWR('d', 0x40+0x08, struct{__u32,__u32,__u8[32]})
            req = (3 << 30) | (len(buf) << 16) | (ord("d") << 8) | (0x40 + 0x08)
            fcntl.ioctl(self.fd, req, buf, True)
            self.id = struct.unpack("I", buf[:4])[0]
            g = bytearray(struct.pack("II", 0, self.id))
            req2 = (1 << 30) | (len(g) << 16) | (ord("d") << 8) | (0x40 + 0x0d)
            fcntl.ioctl(self.fd, req2, g, True)
        except OSError:
            self.fd = None
    def values(self):
        if self.fd is None:
            return None
        vals = (ctypes.c_uint64 * 2)()
        buf = bytearray(struct.pack("IIQ", self.id, 0, ctypes.addressof(vals)))
        req = (3 << 30) | (len(buf) << 16) | (ord("d") << 8) | (0x40 + 0x0a)
        try:
            fcntl.ioctl(self.fd, req, buf, True)
        except OSError:
            return None
        return vals[0], vals[1]  # cycle, cle

def vcgencmd(*args):
    try:
        return subprocess.run(["vcgencmd", *args], capture_output=True, text=True, timeout=2).stdout.strip()
    except Exception:
        return ""

def gpu_info():
    def clock(name):
        m = re.search(r"=(\d+)", vcgencmd("measure_clock", name))
        return int(m.group(1)) // 1_000_000 if m else 0
    m = re.search(r"=([\d.]+)", vcgencmd("measure_temp"))
    temp = float(m.group(1)) if m else 0.0
    thr = vcgencmd("get_throttled").split("=")[-1]
    cpu_m = re.search(r"=(\d+)", vcgencmd("measure_clock", "arm"))
    return clock("core"), clock("v3d"), temp, thr, (int(cpu_m.group(1)) // 1_000_000 if cpu_m else 0)

def top_procs(n=12):
    procs = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/stat") as f:
                p = f.read().rsplit(") ", 1)
                comm = p[0].split("(", 1)[1]
                fields = p[1].split()
                utime, stime, rss = int(fields[11]), int(fields[12]), int(fields[21]) * 4096
            procs.append([int(pid), comm, utime + stime, rss])
        except (OSError, IndexError, ValueError):
            pass
    return procs

def fmt_bytes(b):
    for u in ("B", "KiB", "MiB", "GiB"):
        if b < 1024:
            return f"{b:.0f}{u}" if u == "B" else f"{b:.1f}{u}"
        b /= 1024
    return f"{b:.1f}TiB"

def safe_addstr(win, y, x, s, attr=0):
    try:
        win.addstr(y, x, s, attr)
    except curses.error:
        pass

def bar(win, y, x, w, pct, color):
    filled = int(w * min(pct, 100) / 100)
    safe_addstr(win, y, x, "━" * filled, curses.color_pair(color))
    safe_addstr(win, y, x + filled, "─" * (w - filled), curses.color_pair(C_DIM))

def box(win, y, x, h, w, title, color):
    border = C_BORDER
    win.attron(curses.color_pair(border))
    safe_addstr(win, y, x, "╭" + "─" * (w - 2) + "╮")
    for i in range(1, h - 1):
        safe_addstr(win, y + i, x, "│"); safe_addstr(win, y + i, x + w - 1, "│")
    safe_addstr(win, y + h - 1, x, "╰" + "─" * (w - 2) + "╯")
    win.attroff(curses.color_pair(border))
    safe_addstr(win, y, x + 2, f" {title} ", curses.color_pair(color) | curses.A_BOLD)

def graph(win, y, x, w, hist, color, rows=1, vmax=100.0):
    data = list(hist)[-w:]
    data = [0.0] * (w - len(data)) + data
    for r in range(rows):
        lo = vmax * (rows - 1 - r) / rows
        s = ""
        for v in data:
            frac = (v - lo) / (vmax / rows)
            s += BLOCKS[max(0, min(8, int(frac * 8)))] if frac > 0 else " "
        safe_addstr(win, y + r, x, s, curses.color_pair(color))

def mirror_graph(win, y, x, w, hist, rows, vmax=100.0):
    """btop-style mirrored graph: bars grow up/down from center, green->yellow->red."""
    data = list(hist)[-w:]
    data = [0.0] * (w - len(data)) + data
    half = rows // 2
    for r in range(rows):
        # distance from center: 0 at center rows, 1 at edges
        if r < half:
            dist = (half - r) / half          # top half, 1 at top
            thresh = vmax * (half - 1 - r) / half
            chars = []
            for v in data:
                frac = (v - thresh) / (vmax / half)
                chars.append(BLOCKS[max(0, min(8, int(frac * 8)))] if frac > 0 else " ")
        else:
            dist = (r - half + 1) / half
            thresh = vmax * (r - half) / half
            chars = []
            for v in data:
                frac = (v - thresh) / (vmax / half)
                chars.append("█" if frac >= 1 else ("▀" if frac > 0.5 else ("▔" if frac > 0 else " ")))
        color = C_GREEN if dist <= 0.55 else (C_YELLOW if dist <= 0.8 else C_RED)
        safe_addstr(win, y + r, x, "".join(chars), curses.color_pair(color))

TTY_SYMBOLS = [
    " ", "░", "░", "▒", "▒",
    "░", "░", "▒", "▒", "█",
    "░", "▒", "▒", "▒", "█",
    "▒", "▒", "▒", "█", "█",
    "▒", "█", "█", "█", "█",
]
GRADIENTS = {}
SAMPLE_COUNT = [0]
def btop_graph(win, y, x, w, hist, height, gradient, vmax=100.0, invert=False):
    """Faithful port of btop Graph::_create with tty symbols.
    Two data values per character, 0-4 level within each row band,
    row color from gradient (top row = gradient end)."""
    data = [min(100.0, v / vmax * 100) if vmax else 0 for v in hist]
    # keep (last,current) pairing stable across ticks so shapes don't jitter:
    # align pairs to absolute sample parity
    if SAMPLE_COUNT[0] % 2 == 1:
        data = data + [data[-1] if data else 0.0]
    data = data[-(w * 2):]
    data = [0.0] * (w * 2 - len(data)) + data
    steps = GRADIENTS[gradient]
    for horizon in range(height):
        cur_high = round(100.0 * (height - horizon) / height)
        cur_low = round(100.0 * (height - (horizon + 1)) / height)
        # btop row color: invert ? g[i*100/height] : g[100-((i-1)*100/height)], i=horizon+1
        gi = (horizon + 1) * 100 // height if invert else 100 - (horizon * 100 // height)
        pair = steps[min(20, gi * 20 // 100)]
        row = y + (height - 1 - horizon if invert else horizon)
        for cx in range(w):
            result = []
            for value in (data[cx * 2], data[cx * 2 + 1]):
                if value >= cur_high:
                    result.append(4)
                elif value <= cur_low:
                    result.append(0)
                else:
                    result.append(max(0, min(4, round((value - cur_low) * 4 / (cur_high - cur_low) + 0.1))))
            ch = TTY_SYMBOLS[result[0] * 5 + result[1]]
            if ch != " ":
                safe_addstr(win, row, x + cx, ch, curses.color_pair(pair))
BRAILLE_DOTS = [[0x01,0x08],[0x02,0x10],[0x04,0x20],[0x40,0x80]]
def _braille_half(win, y, x, w, hist, rows, vmax, gradient, invert):
    data = [min(100.0, v / vmax * 100) if vmax else 0 for v in hist]
    if SAMPLE_COUNT[0] % 2 == 1:
        data = data + [data[-1] if data else 0.0]
    data = data[-(w * 2):]
    data = [0.0] * (w * 2 - len(data)) + data
    steps = GRADIENTS[gradient]
    total_dots = rows * 4
    for cx in range(w):
        vals = (data[cx * 2], data[cx * 2 + 1])
        heights = [round(v / 100 * total_dots) for v in vals]
        for r in range(rows):
            bits = 0
            for col in range(2):
                h = heights[col]
                for d in range(4):
                    # dot level from center outward
                    level = (rows - 1 - r) * 4 + (3 - d) if not invert else r * 4 + d
                    if h > level:
                        bits |= BRAILLE_DOTS[d][col]
            if bits:
                gi = (rows - r) * 20 // rows if not invert else (r + 1) * 20 // rows
                pair = steps[max(0, min(20, gi))]
                safe_addstr(win, y + r, x + cx, chr(0x2800 + bits), curses.color_pair(pair))
def braille_mirror(win, y, x, w, hist, rows, vmax=100.0, hist_down=None, gradient="cpu", gradient_down=None):
    half = rows // 2
    if BRAILLE:
        if hist_down is None:
            # single-direction graph growing up from the bottom (btop style)
            _braille_half(win, y, x, w, hist, rows, vmax, gradient, invert=False)
            # gray dotted 0% baseline so idle graphs are still visible
            for cx in range(w):
                try:
                    if win.inch(y + rows - 1, x + cx) & 0xFF == 32:
                        safe_addstr(win, y + rows - 1, x + cx, "⣀", curses.color_pair(C_DIM))
                except curses.error:
                    pass
            return
        _braille_half(win, y, x, w, hist, half, vmax, gradient, invert=False)
        _braille_half(win, y + half, x, w, hist_down,
                      rows - half, vmax, gradient_down or gradient, invert=True)
        # gray 0 baselines at center for upload (bottom of upper half) and download (top of lower half)
        for cy, ch in ((y + half - 1, "⣀"), (y + half, "⠉")):
            for cx in range(w):
                try:
                    if win.inch(cy, x + cx) & 0xFF == 32:
                        safe_addstr(win, cy, x + cx, ch, curses.color_pair(C_DIM))
                except curses.error:
                    pass
    else:
        if hist_down is None:
            btop_graph(win, y, x, w, hist, rows, gradient, vmax=vmax, invert=False)
            for cx in range(w):
                try:
                    if win.inch(y + rows - 1, x + cx) & 0xFF == 32:
                        safe_addstr(win, y + rows - 1, x + cx, "_", curses.color_pair(C_DIM))
                except curses.error:
                    pass
        else:
            btop_graph(win, y, x, w, hist, half, gradient, vmax=vmax, invert=False)
            btop_graph(win, y + half, x, w, hist_down, rows - half, gradient_down or gradient, vmax=vmax, invert=True)
            for cy in (y + half - 1, y + half):
                for cx in range(w):
                    try:
                        if win.inch(cy, x + cx) & 0xFF == 32:
                            safe_addstr(win, cy, x + cx, "_", curses.color_pair(C_DIM))
                    except curses.error:
                        pass

def main(win):
    curses.curs_set(0)
    curses.start_color(); curses.use_default_colors()
    for k, (fg, bg) in COLORS.items():
        curses.init_pair(k, fg, bg)
    # btop default gradients, 21 steps each, as 256-color approximations
    global GRADIENTS
    GRADIENTS = {}
    pair_id = 20
    for name, (a, b, c) in {
        "cpu": ((0x77,0xca,0x9b),(0xcb,0xc0,0x6c),(0xca,0x7b,0x15)),
        "used": ((0x9e,0xce,0x6a),(0xe0,0xaf,0x68),(0xf7,0x76,0x8e)),
        "download": ((0x7d,0xcf,0xff),(0x7a,0xa2,0xf7),(0xbb,0x9a,0xf7)),
        "upload": ((0xbb,0x9a,0xf7),(0xf7,0x76,0x8e),(0xe0,0xaf,0x68)),
        "gpu": ((0xbb,0x9a,0xf7),(0xf7,0x76,0x8e),(0xe0,0xaf,0x68)),
    }.items():
        steps = []
        for i in range(21):
            f = i / 20
            lo, hi, ff = (a, b, f * 2) if f < 0.5 else (b, c, (f - 0.5) * 2)
            rgb = tuple(int(lo[j] + (hi[j] - lo[j]) * ff) for j in range(3))
            # nearest xterm 256 cube color
            def cube(v):
                return 0 if v < 48 else (1 if v < 115 else (v - 35) // 40)
            code = 16 + 36 * cube(rgb[0]) + 6 * cube(rgb[1]) + cube(rgb[2])
            curses.init_pair(pair_id, code, -1)
            steps.append(pair_id); pair_id += 1
        GRADIENTS[name] = steps
    win.bkgd(" ", curses.color_pair(C_FG))
    win.timeout(1000)

    prev_cpu = read_cpu(); prev_net = read_net(); prev_t = time.time()
    perfmon = V3DPerfmon(); prev_perf = perfmon.values(); prev_procs = {}
    cpu_hist = collections.deque([0]*600, 600)
    core_hist = [collections.deque([0]*600, 600) for _ in range(4)]
    gpu_hist = collections.deque([0]*600, 600)
    mem_hist = collections.deque([0]*600, 600)
    down_hist = collections.deque([0]*600, 600)
    up_hist = collections.deque([0]*600, 600)
    storage = ("-", "-", "-"); storage_t = 0
    gpu_pct = 0.0; net_rate = [0, 0]; proc_rows = []

    while True:
        if win.getch() in (ord("q"), 27):
            break
        now = time.time(); dt = max(now - prev_t, 0.01)
        cur_cpu = read_cpu(); pcts = cpu_pcts(prev_cpu, cur_cpu); prev_cpu = cur_cpu
        total_pct = pcts[0][1]; cores = pcts[1:]
        cpu_hist.append(total_pct); cpu_hist.append(total_pct); SAMPLE_COUNT[0] += 2
        for _i, (_n, _pc) in enumerate(cores[:4]):
            core_hist[_i].append(_pc); core_hist[_i].append(_pc)
        cur_net = read_net()
        net_rate = [(cur_net[i] - prev_net[i]) / dt for i in range(2)]
        prev_net = cur_net
        perf = perfmon.values()
        if perf and prev_perf:
            dcycle = perf[0] - prev_perf[0]
            gpu_pct = min(100.0, dcycle / (dt * 750e6) * 100) if dcycle >= 0 else 0.0
        else:
            gpu_pct = 0.0
        prev_perf = perf; gpu_hist.append(gpu_pct); gpu_hist.append(gpu_pct)
        core_mhz, v3d_mhz, temp, thr, arm_mhz = gpu_info()
        mem = read_mem()
        procs = top_procs()
        rows = []
        for pid, comm, t, rss in procs:
            pt = prev_procs.get(pid, t)
            rows.append((pid, comm, (t - pt) / dt, rss))  # jiffies/sec ~ % of 1 core
        prev_procs = {p[0]: p[2] for p in procs}
        proc_rows = sorted(rows, key=lambda r: -r[2])[:14]
        prev_t = now
        mv = (mem["MemTotal"] - mem["MemAvailable"]) / mem["MemTotal"] * 100; mem_hist.append(mv); mem_hist.append(mv)
        down_hist.append(net_rate[0]); down_hist.append(net_rate[0]); up_hist.append(net_rate[1]); up_hist.append(net_rate[1])
        if now - storage_t > 30:
            storage_t = now
            try:
                st = os.statvfs("/")
                disk = f"{fmt_bytes((st.f_blocks - st.f_bfree) * st.f_frsize)} / {fmt_bytes(st.f_blocks * st.f_frsize)}"
            except OSError:
                disk = "-"
            def du(path):
                try:
                    out = subprocess.run(["du", "-sh", path], capture_output=True, text=True, timeout=20).stdout
                    return out.split()[0] if out.split() else "-"
                except Exception:
                    return "-"
            storage = (disk, du(os.path.expanduser("~/Downloads")), "")

        win.erase()
        H, W = win.getmaxyx()
        lw = max(38, W * 55 // 100); rw = W - lw
        # CPU box (full width, btop-style mirrored graph)
        cpu_h = 14
        box(win, 0, 0, cpu_h, W, "cpu", C_BLUE)
        safe_addstr(win, 1, 2, f"CPU {total_pct:5.1f}%  {arm_mhz}MHz  {temp:.1f}°C", curses.color_pair(C_FG) | curses.A_BOLD)
        load = os.getloadavg()
        safe_addstr(win, 1, 34, f"Load {load[0]:.2f} {load[1]:.2f} {load[2]:.2f}", curses.color_pair(C_DIM))
        up = int(float(open("/proc/uptime").read().split()[0]))
        safe_addstr(win, 1, W - 22, f"up {up//86400}d {up%86400//3600:02d}:{up%3600//60:02d}:{up%60:02d}", curses.color_pair(C_DIM))
        clock = "┤" + time.strftime("%Y-%m-%d %H:%M:%S") + "├"
        safe_addstr(win, 0, (W - len(clock)) // 2, clock, curses.color_pair(C_FG) | curses.A_BOLD)
        braille_mirror(win, 2, 2, W - 24, cpu_hist, rows=8)
        for i, (name, pc) in enumerate(cores[:4]):
            safe_addstr(win, 3 + i * 2, W - 20, f"C{i}", curses.color_pair(C_DIM))
            if BRAILLE:
                _braille_half(win, 3 + i * 2, W - 17, 10, core_hist[i], 1, 100.0, "cpu", invert=False)
            else:
                btop_graph(win, 3 + i * 2, W - 17, 10, core_hist[i], 1, "cpu", vmax=100.0, invert=False)
            for _cx in range(10):
                try:
                    if win.inch(3 + i * 2, W - 17 + _cx) & 0xFF == 32:
                        safe_addstr(win, 3 + i * 2, W - 17 + _cx, "⣀" if BRAILLE else "_", curses.color_pair(C_DIM))
                except curses.error:
                    pass
            safe_addstr(win, 3 + i * 2, W - 6, f"{pc:4.0f}%", curses.color_pair(C_FG))
        safe_addstr(win, 11, 2, " ".join(f"C{i} {pc:.0f}%" for i, (n, pc) in enumerate(cores[:4])), curses.color_pair(C_DIM))
        try:
            _st = os.statvfs("/")
            disk_pct = (_st.f_blocks - _st.f_bfree) / _st.f_blocks * 100
        except OSError:
            disk_pct = 0
        # left column: mem / net / storage
        lw2 = W * 42 // 100; rw2 = W - lw2
        y0 = cpu_h; bh = H - y0
        mem_h = bh * 34 // 100; net_h = bh * 38 // 100; sto_h = bh - mem_h - net_h
        box(win, y0, 0, mem_h, lw2, "mem", C_GREEN)
        total, avail = mem["MemTotal"], mem["MemAvailable"]
        used = total - avail
        safe_addstr(win, y0 + 1, 2, f"Used {fmt_bytes(used)} / {fmt_bytes(total)}  {used/total*100:.1f}%", curses.color_pair(C_FG) | curses.A_BOLD)
        braille_mirror(win, y0 + 2, 2, lw2 - 4, mem_hist, rows=max(2, (mem_h - 5) // 2 * 2), gradient="used")
        swap_t, swap_f = mem.get("SwapTotal", 0), mem.get("SwapFree", 0)
        safe_addstr(win, y0 + mem_h - 2, 2, f"Swap {fmt_bytes(swap_t - swap_f)}/{fmt_bytes(swap_t)}  Cache {fmt_bytes(mem.get('Cached', 0))}", curses.color_pair(C_DIM))
        box(win, y0 + mem_h, 0, net_h, lw2, "net", C_CYAN)
        vmax = max(max(down_hist), max(up_hist), 1024)
        safe_addstr(win, y0 + mem_h + 1, 2, f"▼ {fmt_bytes(net_rate[0])}/s  ▲ {fmt_bytes(net_rate[1])}/s", curses.color_pair(C_FG) | curses.A_BOLD)
        braille_mirror(win, y0 + mem_h + 2, 2, lw2 - 4, up_hist, rows=max(2, (net_h - 5) // 2 * 2), vmax=vmax, hist_down=down_hist, gradient="upload", gradient_down="download")
        safe_addstr(win, y0 + mem_h + net_h - 2, 2, f"total ▼ {fmt_bytes(cur_net[0])}  ▲ {fmt_bytes(cur_net[1])} (since boot)", curses.color_pair(C_DIM))
        box(win, y0 + mem_h + net_h, 0, sto_h, lw2, "storage", C_YELLOW)
        safe_addstr(win, y0 + mem_h + net_h + 1, 2, f"disk {storage[0]}", curses.color_pair(C_FG) | curses.A_BOLD)
        try:
            st = os.statvfs("/")
            disk_pct = (st.f_blocks - st.f_bfree) / st.f_blocks * 100
        except OSError:
            disk_pct = 0
        bar(win, y0 + mem_h + net_h + 2, 2, lw2 - 12, disk_pct, C_YELLOW)
        safe_addstr(win, y0 + mem_h + net_h + 2, lw2 - 9, f"{disk_pct:5.1f}%", curses.color_pair(C_FG))
        safe_addstr(win, y0 + mem_h + net_h + 3, 2, f"~/Downloads {storage[1]}", curses.color_pair(C_FG))
        # right column: gpu (upper) / proc (lower)
        gpu_h = bh // 2; proc_h = bh - gpu_h
        box(win, y0, lw2, gpu_h, rw2, "gpu VideoCore VI", C_MAGENTA)
        safe_addstr(win, y0 + 1, lw2 + 2, f"GPU {gpu_pct:5.1f}%  core {core_mhz}MHz  v3d {v3d_mhz}MHz  {temp:.1f}°C  throttled {thr}",
                    curses.color_pair(C_FG) | curses.A_BOLD)
        braille_mirror(win, y0 + 2, lw2 + 2, rw2 - 4, gpu_hist, rows=max(2, (gpu_h - 4) // 2 * 2), gradient="gpu")
        box(win, y0 + gpu_h, lw2, proc_h, rw2, "proc", C_CYAN)
        safe_addstr(win, y0 + gpu_h + 1, lw2 + 2, f"{'PID':>6} {'CPU%':>6} {'MEM':>9}  NAME", curses.color_pair(C_DIM))
        for i, (pid, comm, cpu, rss) in enumerate(proc_rows[:proc_h - 3]):
            cc = C_RED if cpu > 50 else (C_YELLOW if cpu > 10 else C_GREEN)
            safe_addstr(win, y0 + gpu_h + 2 + i, lw2 + 2, f"{pid:>6} ", curses.color_pair(C_DIM))
            safe_addstr(win, y0 + gpu_h + 2 + i, lw2 + 9, f"{cpu:6.1f}", curses.color_pair(cc))
            safe_addstr(win, y0 + gpu_h + 2 + i, lw2 + 15, f" {fmt_bytes(rss):>9}  ", curses.color_pair(C_FG))
            safe_addstr(win, y0 + gpu_h + 2 + i, lw2 + 27, comm[:40], curses.color_pair(C_CYAN))
        win.refresh()

if __name__ == "__main__":
    curses.wrapper(main)
