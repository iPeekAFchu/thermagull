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


# ---------------------------------------------------------------------------
# TM-i "intelligent" printers (like the TM-T88V-i) have a small built-in
# computer with two web services we can talk to:
#
#   * ePOS-Print: http://<ip>/cgi-bin/epos/service.cgi
#     Accepts print jobs as XML. An EMPTY job prints nothing, but the answer
#     still contains the printer status (paper, cover, errors). No login.
#
#   * TMNet WebConfig: the printer's settings web pages (needs login, the
#     default user and password are both "epson"). We read the information
#     tables from it (firmware, serial number, MAC address ...).
#
# Plain printers without the "-i" have neither; these functions then just
# report that the printer did not answer.
# ---------------------------------------------------------------------------
import html.parser
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

EPOS_NS = "http://www.epson-pos.com/schemas/2011/03/epos-print"

# Status bits from Epson's ePOS-Print documentation: (bit, name, level).
# level: "good" = fine, "info" = just so you know, "warn" = act soon, "bad" = problem
STATUS_BITS = [
    (0x00000001, "no_response", "bad"),        # printer part does not answer
    (0x00000002, "print_success", "good"),     # last job printed / spooled
    (0x00000004, "drawer_kick", "info"),       # cash drawer connector pin 3 is high
    (0x00000008, "offline", "bad"),
    (0x00000020, "cover_open", "bad"),
    (0x00000040, "paper_feed", "info"),        # feed button is feeding paper
    (0x00000200, "panel_switch", "info"),      # feed button is held down
    (0x00000400, "mechanical_err", "bad"),
    (0x00000800, "autocutter_err", "bad"),
    (0x00002000, "unrecover_err", "bad"),
    (0x00004000, "autorecover_err", "bad"),
    (0x00020000, "receipt_near_end", "warn"),  # paper roll almost empty
    (0x00080000, "receipt_end", "bad"),        # paper roll empty
    (0x01000000, "buzzer", "info"),
    (0x80000000, "spooler_stopped", "bad"),
]


def decode_status(status):
    """Turn the status number into a list of (name, level) for the bits that are set."""
    return [(name, level) for bit, name, level in STATUS_BITS if status & bit]


def _lan_opener(*handlers):
    """A urllib opener that ignores proxy settings (the printer is on the LAN)."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), *handlers)


def epos_status(ip, timeout=5, device_id="local_printer"):
    """Ask the printer for its status with an empty ePOS-Print job.

    Returns a dict:
      reachable  True if the printer answered at all
      success    the printer's own "success" flag
      code       error code text, e.g. "EPTR_COVER_OPEN" (empty when fine)
      status     the raw status number
      flags      decode_status(status)
      error      text when something went wrong (reachable is then False)
    """
    # device_id is the name the printer is registered under in WebConfig
    # (Configuration > Device Admin > Device Registration > Printer)
    query = urllib.parse.urlencode({"devid": device_id, "timeout": int(timeout * 1000)})
    url = f"http://{ip}/cgi-bin/epos/service.cgi?{query}"
    soap = ('<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            f'<s:Body><epos-print xmlns="{EPOS_NS}"></epos-print></s:Body>'
            '</s:Envelope>').encode("utf-8")
    request = urllib.request.Request(url, data=soap, method="POST", headers={
        "Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""'})
    try:
        with _lan_opener().open(request, timeout=timeout + 3) as reply:
            body = reply.read()
    except (urllib.error.URLError, OSError) as err:
        return {"reachable": False, "error": str(err)}
    try:
        root = ET.fromstring(body)
    except ET.ParseError as err:
        return {"reachable": False, "error": f"unexpected answer: {err}"}
    # The <response> element sits inside the SOAP body
    response = next((el for el in root.iter() if el.tag.endswith("response")), None)
    if response is None:
        return {"reachable": False, "error": "no <response> in the answer"}
    status = int(response.get("status", "0") or 0)
    return {"reachable": True,
            "success": response.get("success") == "true",
            "code": response.get("code", ""),
            "status": status,
            "flags": decode_status(status)}


class _InfoParser(html.parser.HTMLParser):
    """Collect (section, label, value) rows from WebConfig's HTML tables.

    WebConfig shows information as two-column tables: label | value.
    A row with only one cell is a section heading ("Wired", "Wireless").
    Frames and iframes are collected too, because the real content
    usually lives in a frame.
    """

    def __init__(self):
        super().__init__()
        self.rows, self.frames = [], []
        self.section = ""
        self._cells = None          # cells of the current <tr>, or None
        self._text = None           # text of the current cell, or None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("frame", "iframe") and attrs.get("src"):
            self.frames.append(attrs["src"])
        elif tag == "tr":
            self._cells = []
        elif tag in ("td", "th") and self._cells is not None:
            self._text = []

    def handle_data(self, data):
        if self._text is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._text is not None and self._cells is not None:
            self._cells.append(" ".join("".join(self._text).split()))
            self._text = None
        elif tag == "tr" and self._cells is not None:
            cells = [c for c in self._cells if c]
            if len(cells) == 1:
                self.section = cells[0]
            elif len(cells) == 2:
                self.rows.append((self.section, cells[0], cells[1]))
            self._cells = None


def webconfig_info(ip, user="epson", password="", max_pages=12):
    """Read the information tables from the printer's WebConfig pages.

    Starts at the two known WebConfig addresses and follows frames on the
    same printer. Returns {"rows": [(section, label, value)], "pages": [...]}.
    Raises RuntimeError with a readable message on failure.
    """
    base = f"http://{ip}"
    passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    passwords.add_password(None, base + "/", user, password)
    opener = _lan_opener(urllib.request.HTTPDigestAuthHandler(passwords),
                         urllib.request.HTTPBasicAuthHandler(passwords))

    todo = [base + "/PrinterConfigurationPage/", base + "/webconfig/"]
    seen, pages, rows, login_failed = set(), [], [], False
    while todo and len(seen) < max_pages:
        url = todo.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            with opener.open(url, timeout=8) as reply:
                text = reply.read().decode("utf-8", "replace")
            pages.append((url, "ok"))
        except urllib.error.HTTPError as err:
            pages.append((url, f"HTTP {err.code}"))
            login_failed |= err.code == 401
            continue
        except (urllib.error.URLError, OSError) as err:
            pages.append((url, str(err)))
            continue
        parser = _InfoParser()
        parser.feed(text)
        rows += [r for r in parser.rows if r not in rows]
        for src in parser.frames:
            link = urllib.parse.urljoin(url, src)
            if link.startswith(base):          # never leave the printer
                todo.append(link)
    if not rows:
        if login_failed:
            raise RuntimeError("WebConfig login failed (check user name and password)")
        raise RuntimeError("no information found on: " +
                           ", ".join(f"{u} ({s})" for u, s in pages))
    return {"rows": rows, "pages": pages}


# ---------------------------------------------------------------------------
# WebConfig API: read and CHANGE the printer's own settings.
#
# From Epson's "TM-i WebConfig API User's Manual" (TM-i firmware 4.x):
#   read:   GET  http://<ip>/webconfig/config_<thing>.cgi?format=ini
#   change: POST http://<ip>/webconfig/set_<thing>.cgi?format=ini
#   older firmware uses /PrinterConfigurationPage/ instead of /webconfig/.
#   Login is HTTP digest auth, user name "epson".
#   When changing, ALL parameters of that set_*.cgi must be sent, so we
#   always read the current values first and only replace what changed.
#
# The ini answer looks like:
#   [response]
#   success="true"
#   [WiredNetwork]
#   IPAddress="192.168.1.106"
# ---------------------------------------------------------------------------

# The parameters each set_*.cgi expects (from the manual)
SET_PARAMS = {
    "set_administrator.cgi": ["Administrator", "Location"],
    "set_time.cgi": ["Year", "Month", "Day", "Hour", "Minute", "UseTimeServer",
                     "TimeServerSettingMethod", "TimeServer", "TimeZone"],
    "set_tcpip_wired.cgi": ["IPAddressSettingMethod", "APIPA", "IPAddress", "SubnetMask",
                            "Gateway", "DNSServerSettingMethod", "DNSServerIPAddress1",
                            "DNSServerIPAddress2", "DNSServerIPAddress3"],
    "set_password.cgi": ["NewPassword"],
}
# Which config_*.cgi holds the current values for each set_*.cgi
CONFIG_FOR = {
    "set_administrator.cgi": "config_administrator.cgi",
    "set_time.cgi": "config_time.cgi",
    "set_tcpip_wired.cgi": "config_tcpip_wired.cgi",
}


def parse_ini(text):
    """Parse WebConfig's ini answer into {section: {key: value}}."""
    current = "root"                 # lines before the first [section]
    sections = {current: {}}
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections.setdefault(current, {})
        elif "=" in line:
            key, value = line.split("=", 1)
            sections[current][key.strip()] = value.strip().strip('"').strip("”“")
    return sections


class WebConfigError(RuntimeError):
    pass


class WebConfig:
    """A logged-in connection to the printer's WebConfig API.

    The password only lives in this object (in memory), never on disk.
    """

    def __init__(self, ip, user="epson", password=""):
        self.ip = ip
        self.base_url = f"http://{ip}"
        passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        passwords.add_password(None, self.base_url + "/", user, password)
        self._passwords = passwords
        self.user = user
        self._password = password   # kept so Info and a new IP can reuse the login
        self.opener = _lan_opener(urllib.request.HTTPDigestAuthHandler(passwords),
                                  urllib.request.HTTPBasicAuthHandler(passwords))
        self.prefix = None          # "/webconfig/" or "/PrinterConfigurationPage/", found by login()

    def _request(self, path, data=None):
        url = self.base_url + path
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        request = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET")
        if body is not None:
            request.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with self.opener.open(request, timeout=10) as reply:
                return reply.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as err:
            if err.code == 401:
                raise WebConfigError("login failed (wrong user name or password)") from None
            raise WebConfigError(f"HTTP {err.code} for {path}") from None
        except (urllib.error.URLError, OSError) as err:
            raise WebConfigError(f"cannot reach the printer: {err}") from None

    def login(self):
        """Check the login and find out which URL prefix this firmware uses."""
        last_error = None
        for prefix in ("/webconfig/", "/PrinterConfigurationPage/"):
            try:
                answer = parse_ini(self._request(prefix + "config_administrator.cgi?format=ini"))
            except WebConfigError as err:
                if "login failed" in str(err):
                    raise
                last_error = err
                continue
            if answer.get("response", {}).get("success", "true") == "true":
                self.prefix = prefix
                return True
        raise WebConfigError(f"WebConfig API not found ({last_error})")

    def read(self, cgi):
        """Read config_*.cgi and return all keys in one flat dict."""
        if self.prefix is None:
            self.login()
        answer = parse_ini(self._request(self.prefix + cgi + "?format=ini"))
        result = answer.get("response", {})
        if result.get("success", "true") != "true":
            raise WebConfigError(f"{cgi}: {result.get('code', 'failed')}")
        flat = {}
        for section, values in answer.items():
            if section not in ("response", "root"):
                flat.update(values)
        return flat

    def change(self, set_cgi, changes):
        """Change settings: read the current values, apply `changes`, send all.

        Returns the dict that was sent (without passwords), so the GUI can log it.
        """
        params = SET_PARAMS[set_cgi]
        current = {}
        if set_cgi in CONFIG_FOR:
            try:
                current = self.read(CONFIG_FOR[set_cgi])
            except WebConfigError:
                current = {}          # time settings may not be readable on all firmware
        values = {key: current.get(key, "") for key in params}
        values.update({k: v for k, v in changes.items() if k in params})
        if self.prefix is None:
            self.login()
        answer = parse_ini(self._request(self.prefix + set_cgi + "?format=ini", values))
        result = answer.get("response", {})
        if result.get("success") != "true":
            raise WebConfigError(f"{set_cgi}: {result.get('code', 'the printer said no')}")
        return {k: ("***" if "Password" in k else v) for k, v in values.items()}

    def device_ids(self):
        """The printers registered for ePOS on this TM-i: [(device_id, ip, model)].

        Read from config_epos_print.cgi, where each printer is a section
        called "Devices-<device id>". The printer inside the TM-i itself has
        an empty IP address (on the TM-T88V-i its device ID is "local").
        """
        if self.prefix is None:
            self.login()
        answer = parse_ini(self._request(self.prefix + "config_epos_print.cgi?format=ini"))
        devices = []
        for section, values in answer.items():
            if section.startswith("Devices-"):
                devices.append((section[len("Devices-"):], values.get("IPAddress", ""),
                                values.get("Model", "")))
        return devices

    def set_password(self, new_password):
        """Change the WebConfig password (max 20 letters/digits) and keep using it."""
        if not re.fullmatch(r"[A-Za-z0-9]{0,20}", new_password):
            raise WebConfigError("password: only letters and digits, max 20")
        self.change("set_password.cgi", {"NewPassword": new_password})
        # From now on log in with the new password
        self._passwords.add_password(None, self.base_url + "/", self.user, new_password)
        self._password = new_password

    def credentials(self):
        """(user, password) of this login, e.g. to open a second connection."""
        return self.user, self._password


def time_now_params():
    """The PC's current local time in the format set_time.cgi wants."""
    import datetime
    now = datetime.datetime.now()
    return {"Year": str(now.year), "Month": str(now.month), "Day": str(now.day),
            "Hour": str(now.hour), "Minute": str(now.minute)}


# ---------------------------------------------------------------------------
# Image library: a folder of pictures the user keeps and can reprint.
#
# The pictures live in a data folder (survives app restarts). We can add a
# copy of any picture, delete one, and make a small PNG thumbnail for the
# grid. Thumbnails use an external converter (ImageMagick / GraphicsMagick)
# when there is one; Tk itself can only show PNG/GIF, so other formats fall
# back to a placeholder in the GUI.
# ---------------------------------------------------------------------------
import shutil

# Formats we let into the library (CUPS can print all of these)
IMAGE_EXTS = {".png", ".gif", ".jpg", ".jpeg", ".bmp", ".webp",
              ".tif", ".tiff", ".ppm", ".pgm"}
# Formats Tk's PhotoImage can show on its own, without a converter
TK_NATIVE_EXTS = {".png", ".gif", ".ppm", ".pgm"}


def _xdg_dir(var, default_sub):
    base = os.environ.get(var) or str(Path.home() / default_sub)
    return Path(base)


def images_dir():
    """The folder where kept pictures live (created on first use)."""
    folder = _xdg_dir("XDG_DATA_HOME", ".local/share") / "thermagull" / "images"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def notes_dir():
    """The folder where saved Text-tab notes live (created on first use)."""
    folder = _xdg_dir("XDG_DATA_HOME", ".local/share") / "thermagull" / "notes"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def thumbs_dir():
    folder = _xdg_dir("XDG_CACHE_HOME", ".cache") / "thermagull" / "thumbs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def list_images():
    """Every kept picture, newest first (so a freshly added one shows on top)."""
    pics = [p for p in images_dir().iterdir()
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
    return sorted(pics, key=lambda p: p.stat().st_mtime, reverse=True)


def add_image(src):
    """Copy a picture into the library. Returns the new path.

    Never overwrites: if the name is taken, a number is added (cat-1.png).
    """
    src = Path(src)
    if src.suffix.lower() not in IMAGE_EXTS:
        raise ValueError(f"unsupported image type: {src.suffix}")
    folder = images_dir()
    dest = folder / src.name
    count = 1
    while dest.exists():
        dest = folder / f"{src.stem}-{count}{src.suffix}"
        count += 1
    shutil.copy2(src, dest)
    return dest


def delete_image(path):
    """Delete a picture, but only inside the library (never anywhere else)."""
    path = Path(path).resolve()
    if path.parent != images_dir().resolve():
        raise ValueError("refusing to delete a file outside the image library")
    path.unlink()


def rename_image(path, new_name):
    """Rename a library picture to a name the user chose. Returns the new path.

    The file extension is kept (so it still prints), odd characters in the
    name are turned into '-', and a number is added if the name is taken.
    Works only inside the library, never on files elsewhere.
    """
    path = Path(path).resolve()
    folder = images_dir().resolve()
    if path.parent != folder:
        raise ValueError("refusing to rename a file outside the image library")
    # Take the name as plain text, not a path. Drop a trailing image extension
    # if the user typed one (so "Zombie.png" doesn't become "Zombie.png.png").
    raw = str(new_name).strip()
    base, ext = os.path.splitext(raw)
    if ext.lower() in IMAGE_EXTS:
        raw = base
    # Allow letters (any language), numbers, space, dash, underscore; rest -> '-'
    cleaned = "".join(c if (c.isalnum() or c in " -_") else "-" for c in raw).strip(" -")
    while "--" in cleaned:                      # tidy up runs of dashes
        cleaned = cleaned.replace("--", "-")
    if not cleaned:
        raise ValueError("please type a name")
    dest = folder / f"{cleaned}{path.suffix}"
    count = 1
    while dest.exists() and dest != path:
        dest = folder / f"{cleaned}-{count}{path.suffix}"
        count += 1
    if dest != path:
        path.rename(dest)
    return dest


def _converter():
    """The first image converter we can find, or None."""
    for tool in ("magick", "convert", "gm"):
        found = find_tool(tool)
        if found:
            return (found, tool)
    return None


def make_thumbnail(src, max_px=150):
    """Return a path to a small PNG preview of `src`, or None if we can't make one.

    PNG/GIF can be shown by Tk directly, so they are returned as-is. For other
    formats we shell out to a converter and cache the result in thumbs_dir().
    """
    src = Path(src)
    if src.suffix.lower() in TK_NATIVE_EXTS:
        return src                      # Tk can show these without help
    tool = _converter()
    if not tool:
        return None
    path, name = tool
    cache = thumbs_dir() / f"{src.stem}-{int(src.stat().st_mtime)}.png"
    if cache.exists():
        return cache
    if name == "gm":
        cmd = [path, "convert", str(src), "-thumbnail", f"{max_px}x{max_px}", str(cache)]
    else:                               # magick / convert
        cmd = [path, str(src), "-thumbnail", f"{max_px}x{max_px}", str(cache)]
    code, _ = run(cmd, timeout=20)
    return cache if code == 0 and cache.exists() else None


# Full printable width of the TM-T88V head in dots (72 mm at 180 dpi)
PRINTER_WIDTH_DOTS = 512


def print_image(queue, path):
    """Print a picture at full 80 mm width, upright.

    Two things go wrong if we just hand a photo to `lp`:
      * it comes out small, because CUPS prints it at the photo's own size;
      * it can come out rotated, usually from the phone's EXIF orientation flag.

    So when a converter (ImageMagick / GraphicsMagick) is available we first
    make a copy that is exactly the print-head width (512 px) and tagged as
    180 dpi, with the EXIF rotation already applied. CUPS then prints that at
    its natural size: full width, right way up, and - with the 80xAuto page
    size - only as tall as the picture. We do NOT use 'fit-to-page', because
    with 80xAuto the page is 3 m tall and the picture would be blown up huge.
    """
    source = Path(path)
    tool = _converter()
    to_print, temp = source, None
    if tool:
        exe, name = tool
        temp = thumbs_dir().parent / f"print-{os.getpid()}-{source.stem}.png"
        prefix = [exe, "convert"] if name == "gm" else [exe]
        cmd = prefix + [str(source), "-auto-orient",
                        "-resize", f"{PRINTER_WIDTH_DOTS}x",
                        "-density", str(PRINTER_DPI), "-units", "PixelsPerInch",
                        str(temp)]
        code, _ = run(cmd, timeout=30)
        if code == 0 and temp.exists():
            to_print = temp
        else:
            temp = None
    try:
        # orientation-requested=3 (portrait) stops CUPS re-rotating the image
        return run(["lp", "-d", queue, "-o", "orientation-requested=3", str(to_print)])
    finally:
        if temp and temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# MTG tokens
# ---------------------------------------------------------------------------
# The token generator (tools/mtgtoken.py) needs Pillow. We import it lazily so
# the rest of the GUI still works on a system without Pillow; in the AppImage
# Pillow is bundled under ROOT/vendor.
TOOLS_DIR = ROOT / "tools"
VENDOR_DIR = ROOT / "vendor"          # bundled third-party packages (Pillow) in the AppImage
_mtg_module = None


def _mtg():
    """Import and cache tools/mtgtoken.py, or raise a friendly error."""
    global _mtg_module
    if _mtg_module is not None:
        return _mtg_module
    for path in (VENDOR_DIR, TOOLS_DIR):          # vendor first so bundled Pillow wins
        if path.is_dir() and str(path) not in sys.path:
            sys.path.insert(0, str(path))
    try:
        import mtgtoken                           # type: ignore
    except ImportError as err:
        # Almost always "No module named 'PIL'"
        raise RuntimeError(f"MTG tokens need Pillow (python3-pillow): {err}") from err
    _mtg_module = mtgtoken
    return mtgtoken


def mtg_available():
    """True if the token generator (and Pillow) can be loaded."""
    try:
        _mtg()
        return True
    except RuntimeError:
        return False


def mtg_presets():
    """List of ready-made token keys, in a sensible order."""
    return list(_mtg().PRESETS.keys())


def mtg_preset(key):
    """(name, type_line, pt, color, text) for one preset key, or None."""
    return _mtg().PRESETS.get(key.lower())


def mtg_colors():
    return list(_mtg().COLORS)


def mtg_symbols():
    """The help text listing every {symbol} usable in the rules text."""
    return _mtg().SYMBOL_HELP


def mtg_symbol_png(code, size=26):
    """Render one symbol (e.g. "{T}" or "T") to a cached PNG; return its path or None.

    Used by the GUI's symbol picker to show the drawn symbol instead of the code.
    """
    label = code.strip("{}")
    safe = "".join(c if c.isalnum() else "_" for c in label) or "x"
    cache = thumbs_dir() / f"sym-ui-{safe}-{size}.png"       # transparent, for the dark UI
    if cache.exists():
        return cache
    try:
        _mtg().render_symbol(label, size=size, ui=True).save(str(cache))
        return cache
    except Exception:
        return None


# --- Default picture for a ready-made token ---------------------------------
# These reuse the generator's art folder (mtgtoken.ART_DIR). A picture saved
# there as "<preset>.<ext>" is used automatically whenever that token is drawn,
# by the GUI and by the command line alike (mtgtoken.find_art).
def mtg_art_dir():
    """The folder where per-token default pictures live (created on first use)."""
    folder = Path(_mtg().ART_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def mtg_default_art(key):
    """The default picture path for a preset, or None if it has none."""
    mtg = _mtg()
    preset = mtg.PRESETS.get(key.lower())
    name = preset[0] if preset else None
    return mtg.find_art(key, name)


def mtg_set_default_art(key, src):
    """Make `src` the default picture for a preset. Returns the stored path.

    The picture is copied into the art folder as "<preset>.<ext>", replacing any
    earlier default for that token. From then on the token draws with it unless
    you choose a different picture for a single print.
    """
    key = key.lower()
    src = Path(src)
    if src.suffix.lower() not in IMAGE_EXTS:
        raise ValueError(f"unsupported image type: {src.suffix}")
    folder = mtg_art_dir()
    mtg_clear_default_art(key)                 # drop any old default first
    dest = folder / f"{key}{src.suffix.lower()}"
    shutil.copy2(src, dest)
    return dest


def mtg_clear_default_art(key):
    """Remove a preset's default picture, if it has one."""
    key = key.lower()
    folder = mtg_art_dir()
    for ext in IMAGE_EXTS:
        candidate = folder / f"{key}{ext}"
        if candidate.exists():
            candidate.unlink()


# A token is described by five explicit fields plus an optional art path. The
# GUI is the single source of truth: "Use preset" just fills the fields in, so
# what you see is exactly what gets drawn and what the shown command says.
def _norm(fields):
    """Fill in a sensible type line and clean up the five text fields."""
    name = (fields.get("name") or "").strip()
    if not name:
        raise RuntimeError("Give the token a name first.")
    type_line = (fields.get("type_line") or "").strip() or f"Token Creature - {name}"
    return {
        "name": name,
        "type_line": type_line,
        "pt": (fields.get("pt") or "").strip(),
        "color": (fields.get("color") or "").strip(),
        "text": (fields.get("text") or "").strip(),
        "art": (fields.get("art") or "").strip() or None,
    }


def _mtg_card(fields):
    """Render one card image straight from the five fields."""
    mtg = _mtg()
    f = _norm(fields)
    return mtg.render(f["name"], f["type_line"], f["pt"], f["color"], f["text"], f["art"])


def mtg_render_png(fields, path):
    """Render a token card and save it as a PNG (used for the live preview)."""
    _mtg_card(fields).save(str(path))
    return path


def mtg_print(queue, ip, fields, copies=1, cut=True):
    """Render the card and send it to the printer. Returns (0, message)."""
    mtg = _mtg()
    card = _mtg_card(fields)
    data = mtg.escpos_bytes([card] * max(1, copies), cut=cut)
    address = mtg.resolve_ip(ip or None, queue or DEFAULT_QUEUE)
    if not address:
        raise RuntimeError("Could not find the printer (no IP from the queue). "
                           "Set the printer IP on the Control panel tab.")
    mtg.send(address, data)
    return (0, f"Sent {max(1, copies)} card(s) to {address}")


def _matching_preset(f):
    """If the fields exactly match a preset (so we can show the short command)."""
    for key, base in _mtg().PRESETS.items():
        bname, btype, bpt, bcolor, btext = base
        if (f["name"] == bname and f["type_line"] == btype and f["pt"] == bpt
                and f["color"] == bcolor and f["text"] == btext):
            return key
    return None


def mtg_command(fields, copies=1, cut=True):
    """The equivalent command line, so the user can make the same tokens by hand."""
    f = _norm(fields)
    parts = ["python3", "tools/mtgtoken.py"]
    preset = None if f["art"] else _matching_preset(f)
    if preset:                                    # unchanged preset -> short command
        parts.append(preset)
    else:                                         # spell out every field that is set
        parts += ["--name", _shell_quote(f["name"])]
        parts += ["--type", _shell_quote(f["type_line"])]
        parts += ["--pt", _shell_quote(f["pt"])]          # always shown ('' means no P/T)
        if f["color"]:
            parts += ["--color", _shell_quote(f["color"])]
        if f["text"]:
            parts += ["--text", _shell_quote(f["text"])]
        if f["art"]:
            parts += ["--art", _shell_quote(f["art"])]
    if copies and copies > 1:
        parts += ["-a", str(copies)]
    if not cut:
        parts.append("--no-cut")
    return " ".join(parts)


def _shell_quote(value):
    """Wrap a value in single quotes for the shown command if it needs it."""
    if value and all(c.isalnum() or c in "-_./" for c in value):
        return value
    return "'" + value.replace("'", "'\\''") + "'"
