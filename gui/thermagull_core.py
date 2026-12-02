#!/usr/bin/python3
"""
thermagull_core.py - everything the Thermagull GUI does, without any GUI code.

Keeping this separate means it can be tested without a screen, and the GUI
file only has to deal with windows and buttons.

What is in here:
  * finding our own files (works from the git folder and inside the AppImage)
  * running system tools (lpstat, lpadmin, lp, cupsfilter, pkexec)
  * reading queue status and default options
  * install / remove / change IP / repair / save defaults (via pkexec)
  * the preview pipeline: file -> CUPS raster -> our filter -> picture
"""

import getpass
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Our own files. The layout is the same in the repo and in the AppImage:
#   <root>/gui/thermagull_core.py, <root>/filter/..., <root>/ppd/..., <root>/install.sh
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
FILTER = ROOT / "filter" / "rastertothermagull"
PPD_UTF8 = ROOT / "ppd" / "thermagull-tm-t88v.ppd"
INSTALL_SH = ROOT / "install.sh"
UNINSTALL_SH = ROOT / "uninstall.sh"
ICON = ROOT / "packaging" / "thermagull.png"

# Where install.sh puts the PPD (CUPS model folder)
INSTALLED_PPD = Path("/usr/share/cups/model/thermagull/thermagull-tm-t88v.ppd")

PRINTER_DPI = 180
DEFAULT_QUEUE = "Thermagull"

# The options our PPD offers, in the order the GUI shows them
OPTION_CHOICES = {
    "CutMode": ["Page", "Job", "None"],
    "DitherMode": ["FloydSteinberg", "Threshold"],
    "TrimMode": ["Both", "Bottom", "None"],
    "PageSize": ["80xAuto", "80x100mm", "80x200mm", "80x297mm", "80x1000mm"],
}
OPTION_DEFAULTS = {"CutMode": "Page", "DitherMode": "FloydSteinberg",
                   "TrimMode": "Both", "PageSize": "80x297mm"}

IP_RE = re.compile(r"^[0-9]{1,3}(\.[0-9]{1,3}){3}$")
QUEUE_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def valid_ip(ip):
    """True for something that looks like an IPv4 address (1.2.3.4)."""
    return bool(IP_RE.match(ip)) and all(int(p) <= 255 for p in ip.split("."))


def valid_queue(name):
    return bool(QUEUE_RE.match(name))


# ---------------------------------------------------------------------------
# Running commands
# ---------------------------------------------------------------------------
def host_env():
    """Environment for system tools.

    Inside an AppImage some variables point into the bundled Python. System
    programs like lpstat must not see them, or they may load the wrong libs.
    """
    env = dict(os.environ)
    for key in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONHOME", "PYTHONPATH",
                "TCL_LIBRARY", "TK_LIBRARY", "TKPATH"):
        env.pop(key, None)
    env["LC_ALL"] = "C"            # English, predictable output we can parse
    return env


def find_tool(name):
    """Find a program, also in /usr/sbin (not always in a normal user's PATH)."""
    path = shutil.which(name)
    if path:
        return path
    for folder in ("/usr/sbin", "/sbin", "/usr/bin"):
        candidate = Path(folder) / name
        if candidate.exists():
            return str(candidate)
    return None


def run(cmd, input_bytes=None, timeout=300, env=None):
    """Run a command and return (exit_code, output_text).

    stdout and stderr are combined, because we show both in the log.
    A missing program gives exit code 127, like the shell does.
    """
    try:
        proc = subprocess.run(cmd, input=input_bytes, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=timeout,
                              env=env if env is not None else host_env())
        return proc.returncode, proc.stdout.decode("utf-8", "replace")
    except FileNotFoundError:
        return 127, f"command not found: {cmd[0]}\n"
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout} s: {' '.join(cmd)}\n"


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------
def parse_ip(uri):
    """'socket://192.168.1.50:9100' -> '192.168.1.50' (or None)."""
    match = re.search(r"socket://([^:/]+)", uri or "")
    return match.group(1) if match else None


def queue_info(queue):
    """Collect what we know about the queue: exists, uri, ip, state text."""
    info = {"exists": False, "uri": None, "ip": None, "state": ""}
    code, out = run(["lpstat", "-v", queue])
    if code != 0 or "device for" not in out:
        return info
    info["exists"] = True
    # Output looks like: "device for Thermagull: socket://192.168.1.50:9100"
    info["uri"] = out.split(":", 1)[1].strip() if ":" in out else None
    info["ip"] = parse_ip(info["uri"])
    code, out = run(["lpstat", "-p", queue])
    info["state"] = out.strip().splitlines()[0] if out.strip() else ""
    return info


def port_open(ip, port=9100, timeout=2.0):
    """Can we open a TCP connection to the printer?"""
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def filter_dir():
    """The CUPS filter folder (ask cups-config, fall back to Fedora's)."""
    code, out = run(["cups-config", "--serverbin"])
    base = out.strip() if code == 0 and out.strip() else "/usr/lib/cups"
    return Path(base) / "filter"


def driver_installed():
    return (filter_dir() / "rastertothermagull").exists() and INSTALLED_PPD.exists()


def parse_lpoptions(text):
    """Parse 'lpoptions -l' output into {option: current_default}.

    A line looks like:  CutMode/Cut: *Page Job None
    The value with a * in front is the current default.
    """
    result = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        name_part, values = line.split(":", 1)
        name = name_part.split("/", 1)[0].strip()
        for value in values.split():
            if value.startswith("*"):
                result[name] = value[1:]
    return result


def read_defaults(queue):
    """Current default options of the queue (missing ones use our defaults)."""
    code, out = run(["lpoptions", "-p", queue, "-l"])
    found = parse_lpoptions(out) if code == 0 else {}
    return {key: found.get(key, OPTION_DEFAULTS[key]) for key in OPTION_CHOICES}


# ---------------------------------------------------------------------------
# Things that need root. We use pkexec, which shows a graphical password box.
# ---------------------------------------------------------------------------
def stage_for_root():
    """Copy our install files to a temp folder.

    The AppImage is mounted with FUSE, and root cannot read inside that
    mount. So we copy the few files root needs to /tmp first.
    """
    tmp = Path(tempfile.mkdtemp(prefix="thermagull-"))
    for name in ("install.sh", "uninstall.sh"):
        shutil.copy2(ROOT / name, tmp / name)
    for folder in ("filter", "ppd"):
        shutil.copytree(ROOT / folder, tmp / folder)
    os.chmod(tmp, 0o755)
    return tmp


def as_root(script, *args):
    """Run a small bash script as root via pkexec. Arguments become $1, $2 ...

    Passing values as arguments (not pasting them into the script text)
    means an odd queue name can never break or inject into the command.
    """
    pkexec = find_tool("pkexec")
    if not pkexec:
        return 127, "pkexec not found (install polkit)\n"
    return run([pkexec, "bash", "-c", script, "thermagull"] + [str(a) for a in args])


def install(ip, queue):
    tmp = stage_for_root()
    try:
        return as_root('bash "$1/install.sh" "$2" "$3"', tmp, ip, queue)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def uninstall(queue):
    tmp = stage_for_root()
    try:
        return as_root('bash "$1/uninstall.sh" "$2"', tmp, queue)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def repair(queue):
    """Reinstall the driver files, keep the queue's IP, and wake the queue up."""
    info = queue_info(queue)
    if not info["ip"]:
        return 1, "could not read the printer IP from the queue\n"
    tmp = stage_for_root()
    try:
        return as_root('bash "$1/install.sh" "$2" "$3" && cupsenable "$3"; cupsaccept "$3"',
                       tmp, info["ip"], queue)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def set_ip(queue, ip):
    return as_root('lpadmin -p "$1" -v "socket://$2:9100"', queue, ip)


def save_defaults(queue, values):
    """Save default options, e.g. {'CutMode': 'Job'} -> lpadmin -o CutMode-default=Job."""
    args = []
    for key, value in values.items():
        args += ["-o", f"{key}-default={value}"]
    # "$@" after shift = all the -o arguments, each one kept whole
    return as_root('q="$1"; shift; lpadmin -p "$q" "$@"', queue, *args)


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------
def test_receipt_text(queue):
    import datetime
    return "\n".join([
        "      THERMAGULL TEST",
        "  riding the thermals",
        "------------------------",
        f"Host:  {socket.gethostname()}",
        f"Date:  {datetime.datetime.now():%Y-%m-%d %H:%M}",
        f"Queue: {queue}",
        "------------------------",
        "  ÆØÅ æøå  0123456789",
        "", ""])


def print_test(queue):
    return run(["lp", "-d", queue, "-t", "Thermagull test"],
               input_bytes=test_receipt_text(queue).encode("utf-8"))


def print_file(queue, path, options):
    cmd = ["lp", "-d", queue]
    for key, value in options.items():
        cmd += ["-o", f"{key}={value}"]
    return run(cmd + [str(path)])


# ---------------------------------------------------------------------------
# Preview: file -> CUPS raster (cupsfilter) -> our filter -> ESC/POS -> picture
# ---------------------------------------------------------------------------
def latin1_ppd():
    """A PPD that CUPS tools can read (ISO-8859-1).

    Use the installed one when it exists, else convert our UTF-8 copy.
    """
    if INSTALLED_PPD.exists():
        return INSTALLED_PPD
    tmp = Path(tempfile.gettempdir()) / f"thermagull-preview-{os.getuid()}.ppd"
    text = PPD_UTF8.read_text(encoding="utf-8")
    tmp.write_bytes(text.encode("latin-1"))
    return tmp


def decode_escpos(data):
    """Turn our filter's ESC/POS output back into rows of bits.

    Returns (rows, cuts, width_in_dots). cuts = row numbers where the
    printer would cut. Only understands the commands our filter sends.
    """
    rows, cuts, i, width = [], [], 0, 512
    while i < len(data):
        if data[i:i + 2] == b"\x1b@":                    # ESC @  init
            i += 2
        elif data[i:i + 3] == b"\x1dv0":                 # GS v 0  image band
            _mode, xl, xh, yl, yh = data[i + 3:i + 8]
            bytes_per_row = xl + xh * 256
            width = bytes_per_row * 8
            i += 8
            for _ in range(yl + yh * 256):
                rows.append(data[i:i + bytes_per_row])
                i += bytes_per_row
        elif data[i:i + 2] == b"\x1dV":                  # GS V 66 0  cut
            cuts.append(len(rows))
            i += 4
        elif data[i:i + 2] == b"\x1bd":                  # ESC d n  feed
            i += 3
        else:
            raise ValueError(f"unknown ESC/POS bytes at {i}: {data[i:i + 4]!r}")
    return rows, cuts, width


def rows_to_pgm(rows, width):
    """Rows of bits -> PGM picture bytes (Tk can show PGM without extra libs)."""
    # Lookup: one byte of 8 dots -> 8 gray pixels. Much faster than bit by bit.
    table = [bytes(0 if (b >> (7 - k)) & 1 else 255 for k in range(8)) for b in range(256)]
    body = b"".join(b"".join(table[b] for b in row) for row in rows)
    return f"P5 {width} {len(rows)} 255\n".encode() + body


def run_filter(raster_path, options, ppd_path):
    """Run our filter on a raster file, return (exit_code, escpos_bytes, log)."""
    opts = " ".join(f"{k}={v}" for k, v in options.items() if k != "PageSize")
    env = dict(os.environ, PPD=str(ppd_path))
    proc = subprocess.run([sys.executable, str(FILTER), "1", getpass.getuser(),
                           "preview", "1", opts, str(raster_path)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    return proc.returncode, proc.stdout, proc.stderr.decode("utf-8", "replace")


def make_preview(path, options):
    """Build a preview of how `path` will print.

    Returns a dict: pgm (bytes), rows, cuts, length_mm, log.
    Raises RuntimeError with a readable message when a step fails.
    """
    cupsfilter = find_tool("cupsfilter")
    if not cupsfilter:
        raise RuntimeError("cupsfilter not found (it is part of the 'cups' package)")
    ppd = latin1_ppd()
    with tempfile.TemporaryDirectory(prefix="thermagull-") as tmp:
        raster = Path(tmp) / "page.ras"
        # 1. Let CUPS turn the file into raster, exactly like a real print job
        cmd = [cupsfilter, "-p", str(ppd), "-m", "application/vnd.cups-raster"]
        for key, value in options.items():
            cmd += ["-o", f"{key}={value}"]
        with open(raster, "wb") as out:
            proc = subprocess.run(cmd + [str(path)], stdout=out,
                                  stderr=subprocess.PIPE, env=host_env())
        cups_log = proc.stderr.decode("utf-8", "replace")
        if proc.returncode != 0 or raster.stat().st_size == 0:
            # Only show the real errors, not CUPS' many DEBUG lines
            errors = [l for l in cups_log.splitlines() if not l.startswith("DEBUG")]
            raise RuntimeError("cupsfilter failed:\n" + "\n".join(errors[-15:]))
        # 2. Our filter, same as CUPS would run it
        code, escpos, filter_log = run_filter(raster, options, ppd)
        if code != 0:
            raise RuntimeError("rastertothermagull failed:\n" + filter_log)
    # 3. ESC/POS back to a picture
    rows, cuts, width = decode_escpos(escpos)
    return {
        "pgm": rows_to_pgm(rows, width) if rows else None,
        "rows": len(rows),
        "cuts": cuts,
        "length_mm": round(len(rows) / PRINTER_DPI * 25.4),
        "log": filter_log,
    }
