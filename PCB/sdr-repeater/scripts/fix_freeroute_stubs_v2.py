#!/usr/bin/env python3
"""layout-v1: real Freerouting pass (mp=30) + SH1 ladder netclass + plot colours.

Continues from aae8ca3. Shorts and tracks_crossing must stay 0.
- Restore RF_50_LONG for SH1 LPF ladder nets Net-(C29/C31-Pad2)
- Plot by netclass: RF_50*/RF_LOCAL green, PA_MATCH orange, ctrl blue, pwr red
- Lock RF_50/RF_50_LONG/RF_LOCAL/PA_MATCH tracks+vias, fence vias, all zones
- Leave GND/+3V3 out of freerouting network (planes/zones only)
- Export DSN, nohup Freerouting -mp 30, poll until SES, import
- One via per remaining GND/+3V3 pad (keep-if-better)
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

os.environ.setdefault("WX_LOG_LEVEL", "0")
import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
REPO = ROOT.parents[1]
NOTES = REPO / "docs" / "layout-notes.md"
IMG = REPO / "docs" / "img" / "layout"
WORK = Path("/tmp/sdr-freeroute")
WORK.mkdir(parents=True, exist_ok=True)
SNAP = WORK / "snap.kicad_pcb"

JAVA = Path(
    "/home/haaken/.cursor/extensions/redhat.java-1.58.0-linux-x64/"
    "jre/25.0.4.1-linux-x86_64/bin/java"
)
# System java is 21; jar needs classfile 69 (Java 25).
FR_JAR = Path(
    "/home/haaken/.local/share/kicad/9.0/3rdparty/plugins/"
    "app_freerouting_kicad-plugin/jar/freerouting-2.4.1.jar"
)

CANS = {
    "SH1": (141.07, 51.92),
    "SH2": (94.32, 51.92),
    "SH3": (95.07, 104.68),
    "SH4": (141.20, 104.68),
}
HALF = 22.185

VIA_DRILL = 0.20
VIA_SIZE = 0.45
FENCE_CLEAR_MM = 1.60  # lock GND vias within this of RF copper

PA_MATCH_NETS = [
    "Net-(C1-Pad2)",
    "Net-(C3-Pad2)",
    "Net-(C6-Pad2)",
    "Net-(C10-Pad2)",
    "Net-(C15-Pad2)",
    "Net-(C17-Pad2)",
    "Net-(C20-Pad2)",
    "Net-(C24-Pad2)",
    "Net-(C26-Pad2)",
]

ASSIGN_RF50_LONG = [
    "RF_OUT",
    "RF_IN",
    "RF2",
    "RF1",
    "RF-antenna",
    "UHF",
    "VHF",
    "VHF{slash}UHF-OUT",
    "PA_UHF_IN",
    "PA_UHF_OUT",
    "PA_VHF_IN",
    "PA_VHF_OUT",
    "Net-(U5-RFC)",
    "Net-(L14-Pad2)",
    "Net-(C36-Pad2)",
    "Net-(R11-Pad2)",
    # SH1 VHF LPF ladder (between VHF and VHF{slash}UHF-OUT)
    "Net-(C29-Pad2)",
    "Net-(C31-Pad2)",
]
ASSIGN_RF_LOCAL = [
    "/Attunators/att-rf",
    "/RFIC/rf",
    "RF_IN_ATT",
    "RFC",
]

RF_LOCK_CLASS_SUBSTR = ("RF_50", "RF_50_LONG", "RF_LOCAL", "PA_MATCH")
RF_LOCK_NAME_KEYS = (
    "RF",
    "VHF",
    "UHF",
    "PA_",
    "antenna",
    "Att",
    "RFC",
    "/RFIC",
    "Net-(C1-Pad2)",
    "Net-(C3-Pad2)",
    "Net-(C6-Pad2)",
    "Net-(C10-Pad2)",
    "Net-(C15-Pad2)",
    "Net-(C17-Pad2)",
    "Net-(C20-Pad2)",
    "Net-(C24-Pad2)",
    "Net-(C26-Pad2)",
    "Net-(L14-Pad2)",
    "Net-(U5-RFC)",
    "Net-(C36-Pad2)",
    "Net-(C29-Pad2)",
    "Net-(C31-Pad2)",
)

POWER_EXCLUDE = ("GND", "+3V3")


def log(*a):
    print(*a, flush=True)


def mm(v):
    return pcbnew.FromMM(v)


def to_mm(v):
    return pcbnew.ToMM(v)


def V(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def hypot(x0, y0, x1, y1):
    return math.hypot(x1 - x0, y1 - y0)


def any_can(x, y, half=HALF):
    return any(abs(x - c[0]) <= half and abs(y - c[1]) <= half for c in CANS.values())


@contextmanager
def quiet_wx():
    dn = open(os.devnull, "w")
    old = os.dup(2)
    try:
        os.dup2(dn.fileno(), 2)
        yield
    finally:
        os.dup2(old, 2)
        os.close(old)
        dn.close()


def LoadBoard():
    with quiet_wx():
        return pcbnew.LoadBoard(str(PCB))


def pro_restore():
    bak = WORK / "pro.edited"
    if bak.exists():
        shutil.copy2(bak, PRO)


def save(board):
    board.Save(str(PCB))
    pro_restore()


def snap_save():
    shutil.copy2(PCB, SNAP)
    shutil.copy2(PRO, WORK / "pro.snap")


def snap_restore():
    shutil.copy2(SNAP, PCB)
    shutil.copy2(WORK / "pro.snap", PRO)


def drc(tag, refill=True, save_board=False):
    out = WORK / f"{tag}.json"
    cmd = ["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--output", str(out)]
    if refill:
        cmd.append("--refill-zones")
    if save_board:
        cmd.append("--save-board")
    cmd.append(str(PCB))
    log("DRC", tag, " ".join(cmd))
    subprocess.run(cmd, check=False, capture_output=True, text=True)
    data = json.loads(out.read_text())
    counts = Counter(v["type"] for v in data.get("violations", []))
    counts["unconnected_items"] = len(data.get("unconnected_items", []))
    for k in (
        "shorting_items",
        "tracks_crossing",
        "courtyards_overlap",
        "clearance",
        "track_width",
        "solder_mask_bridge",
    ):
        counts.setdefault(k, 0)
    return data, counts


def is_rf_lock_net(name: str, class_name: str = "") -> bool:
    if not name:
        return False
    if any(s in (class_name or "") for s in RF_LOCK_CLASS_SUBSTR):
        return True
    return any(k in name for k in RF_LOCK_NAME_KEYS)


def apply_netclasses_on_board(b):
    """Force board NETINFO netclasses to match intended assignments."""
    ncs = b.GetNetClasses()
    mapping = {}
    for n in ASSIGN_RF50_LONG:
        mapping[n] = "RF_50_LONG"
    for n in ASSIGN_RF_LOCAL:
        mapping[n] = "RF_LOCAL"
    for n in PA_MATCH_NETS:
        mapping[n] = "PA_MATCH"
    n = 0
    for name, cls in mapping.items():
        ni = b.GetNetInfo().GetNetItem(name)
        if ni is None:
            continue
        try:
            ni.SetNetClass(ncs[cls])
            n += 1
        except Exception as e:
            log(f"  SetNetClass fail {name}: {e}")
    log(f"board netclasses applied: {n}")


def restore_netclasses():
    """Rewrite .kicad_pro assignments; include SH1 LPF ladder as RF_50_LONG."""
    pro = json.loads(PRO.read_text())
    assign = pro["net_settings"].setdefault("netclass_assignments", {})
    for n in ASSIGN_RF50_LONG:
        assign[n] = ["RF_50_LONG"]
    for n in ASSIGN_RF_LOCAL:
        assign[n] = ["RF_LOCAL"]
    for n in PA_MATCH_NETS:
        assign[n] = ["PA_MATCH"]
    patterns = pro["net_settings"].setdefault("netclass_patterns", [])
    want_patterns = [
        ("RF_LOCAL", "/Attunators/att-rf"),
        ("RF_LOCAL", "/RFIC/rf"),
        ("RF_LOCAL", "RF_IN_ATT"),
        ("RF_LOCAL", "RFC"),
        ("RF_50_LONG", "RF_IN.*"),
        ("RF_50_LONG", "RF_OUT"),
        ("RF_50_LONG", "RF2"),
        ("RF_50_LONG", "RF1"),
        ("RF_50_LONG", "PA_[UV]HF_(IN|OUT)"),
        ("RF_50_LONG", "UHF"),
        ("RF_50_LONG", "VHF.*"),
        ("RF_50_LONG", "RF-antenna"),
        ("RF_50_LONG", r"Net-\(U5-RFC\)"),
        ("RF_50_LONG", r"Net-\(L14-Pad2\)"),
        ("RF_50_LONG", r"Net-\(C29-Pad2\)"),
        ("RF_50_LONG", r"Net-\(C31-Pad2\)"),
        ("RF_50_LONG", r"Net-\(C36-Pad2\)"),
    ]
    have = {(p.get("netclass"), p.get("pattern")) for p in patterns}
    for nc, pat in want_patterns:
        if (nc, pat) not in have:
            patterns.append({"netclass": nc, "pattern": pat})
    for n in PA_MATCH_NETS:
        pat = n.replace("(", r"\(").replace(")", r"\)")
        if ("PA_MATCH", pat) not in have:
            patterns.append({"netclass": "PA_MATCH", "pattern": pat})
    PRO.write_text(json.dumps(pro, indent=2) + "\n")
    shutil.copy2(PRO, WORK / "pro.edited")
    log("netclasses: restored RF_50_LONG / RF_LOCAL / PA_MATCH (+ ladder C29/C31)")


def sh1_netclass_table(board):
    """Return rows for SH1 / LPF / FL1 related nets."""
    refs = {"FL1", "L11", "L12", "L13", "C28", "C29", "C30", "C31", "C32", "C33", "C34"}
    nets = set()
    for fp in board.GetFootprints():
        if fp.GetReference() in refs:
            for p in fp.Pads():
                n = p.GetNetname()
                if n and n != "GND":
                    nets.add(n)
    for n in ("VHF{slash}UHF-OUT", "UHF", "VHF", "RF-antenna", "RF1", "RF2"):
        nets.add(n)
    pro = json.loads(PRO.read_text())
    assign = pro["net_settings"].get("netclass_assignments", {})
    rows = []
    for n in sorted(nets):
        ni = board.GetNetInfo().GetNetItem(n)
        cls = ni.GetNetClassName() if ni else "?"
        pro_a = assign.get(n, ["(pattern/default)"])
        rows.append({"net": n, "board": cls, "pro": pro_a})
    return rows


def add_via(b, net, x, y):
    ni = b.GetNetInfo().GetNetItem(net)
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(V(x, y))
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetDrill(mm(VIA_DRILL))
    v.SetWidth(mm(VIA_SIZE))
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    if ni:
        v.SetNet(ni)
    try:
        v.SetFrontTentingMode(pcbnew.TENTING_MODE_TENTED)
        v.SetBackTentingMode(pcbnew.TENTING_MODE_TENTED)
    except Exception:
        pass
    b.Add(v)
    return v


def rf_segment_points(board):
    """Collect endpoints/mids of RF copper for fence-via proximity."""
    pts = []
    for t in board.GetTracks():
        name = t.GetNetname()
        cls = ""
        try:
            cls = t.GetNet().GetNetClassName() if t.GetNet() else ""
        except Exception:
            pass
        if not is_rf_lock_net(name, cls):
            continue
        if t.Type() == pcbnew.PCB_VIA_T:
            pts.append((to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)))
            continue
        a, e = t.GetStart(), t.GetEnd()
        x0, y0 = to_mm(a.x), to_mm(a.y)
        x1, y1 = to_mm(e.x), to_mm(e.y)
        pts.append((x0, y0))
        pts.append((x1, y1))
        pts.append(((x0 + x1) / 2, (y0 + y1) / 2))
    return pts


def near_rf(x, y, rf_pts, clearance=FENCE_CLEAR_MM):
    c2 = clearance * clearance
    for px, py in rf_pts:
        if (x - px) * (x - px) + (y - py) * (y - py) <= c2:
            return True
    return False


def lock_for_freeroute(b):
    """Lock RF copper, fence vias (GND near RF), and all zones."""
    rf_pts = rf_segment_points(b)
    n_tr = n_via = n_fence = n_zone = 0
    for t in b.GetTracks():
        name = t.GetNetname()
        cls = ""
        try:
            cls = t.GetNet().GetNetClassName() if t.GetNet() else ""
        except Exception:
            pass
        lock = is_rf_lock_net(name, cls)
        if t.Type() == pcbnew.PCB_VIA_T and name == "GND":
            x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
            if near_rf(x, y, rf_pts):
                lock = True
                n_fence += 1
        if not lock:
            continue
        t.SetLocked(True)
        if t.Type() == pcbnew.PCB_VIA_T:
            n_via += 1
        else:
            n_tr += 1
    # Lock ALL zones (planes + RF keepouts) so freerouting cannot rip them
    for z in b.Zones():
        z.SetLocked(True)
        n_zone += 1
    # Also lock existing GND/+3V3 tracks so planes stay authoritative
    n_pwr = 0
    for t in b.GetTracks():
        if t.GetNetname() in POWER_EXCLUDE:
            if not t.IsLocked():
                t.SetLocked(True)
                n_pwr += 1
    log(f"locked RF tracks={n_tr} RF/fence vias={n_via} (fence~{n_fence}) zones={n_zone} pwr_extra={n_pwr}")
    return {"tracks": n_tr, "vias": n_via, "fence": n_fence, "zones": n_zone, "pwr": n_pwr}


def strip_power_nets_from_dsn(dsn_path: Path):
    """Remove GND/+3V3 from network so freerouting will not route them.

    Planes remain in the placement/wiring sections; only (net ...) pin lists go.
    """
    text = dsn_path.read_text(errors="replace")
    # Replace network pin lists for excluded nets with empty nets (keep name for planes)
    for net in POWER_EXCLUDE:
        # quoted or bare
        patterns = [
            rf'(\(net {re.escape(net)}\s*)\(pins[\s\S]*?\)\s*\)',
            rf'(\(net "{re.escape(net)}"\s*)\(pins[\s\S]*?\)\s*\)',
        ]
        for pat in patterns:
            text2, n = re.subn(pat, r"\1)", text, count=1)
            if n:
                text = text2
                log(f"DSN: stripped pins for net {net}")
                break
        else:
            log(f"DSN: warning — could not strip pins for {net}")
    # Force remaining GND/+3V3 wires/vias to type fix (already locked, but belt+suspenders)
    def fix_type(m):
        s = m.group(0)
        if "(type fix)" in s:
            return s
        return s.replace("(type route)", "(type fix)")

    text = re.sub(
        r'\((?:wire|via)[^\n]*\(net (?:GND|\+3V3|"GND"|"\+3V3")\)[^\n]*\)',
        fix_type,
        text,
    )
    dsn_path.write_text(text)


def strip_ses_placement(ses_path: Path) -> Path:
    s = ses_path.read_text()
    i = s.find("(placement")
    if i < 0:
        return ses_path
    depth, j = 0, i
    while j < len(s):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                j += 1
                break
        j += 1
    out = ses_path.with_name(ses_path.stem + "_routes.ses")
    out.write_text(s[:i] + s[j:])
    return out


def export_dsn(b) -> Path:
    dsn = WORK / "board.dsn"
    if dsn.exists():
        dsn.unlink()
    ok = pcbnew.ExportSpecctraDSN(b, str(dsn))
    log(f"ExportSpecctraDSN -> {dsn} ok={ok} size={dsn.stat().st_size if dsn.exists() else 0}")
    if not ok or not dsn.exists():
        raise RuntimeError("DSN export failed")
    # light sanitize like plugin
    txt = dsn.read_text(errors="replace")
    txt = re.sub("[ΩµΦ]", "", txt)
    dsn.write_text(txt)
    strip_power_nets_from_dsn(dsn)
    return dsn


def run_freerouting(dsn: Path, ses: Path, mp: int = 30) -> dict:
    if not JAVA.exists():
        return {"ok": False, "reason": f"Java25 missing at {JAVA}"}
    if not FR_JAR.exists():
        return {"ok": False, "reason": f"jar missing at {FR_JAR}"}
    if ses.exists():
        ses.unlink()
    log_path = WORK / "freeroute.log"
    pid_path = WORK / "freeroute.pid"
    # User-requested shape: nohup java -jar ... -mp 30 (Java 25 required for this jar)
    cmd = (
        f"nohup {JAVA} -Djava.awt.headless=true -Xmx6g -jar {FR_JAR} "
        f"-de {dsn} -do {ses} -mp {mp} -mt 4 -l en "
        f"> {log_path} 2>&1 & echo $!"
    )
    log("starting Freerouting:", cmd)
    t0 = time.time()
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, cwd=str(WORK))
    pid = (r.stdout or "").strip().splitlines()[-1] if r.stdout else ""
    if not pid.isdigit():
        return {"ok": False, "reason": f"nohup pid fail: {r.stdout!r} {r.stderr!r}"}
    pid_path.write_text(pid + "\n")
    log(f"Freerouting pid={pid}; polling until exit (no timeout kill)")
    # Poll until process gone
    while True:
        alive = Path(f"/proc/{pid}").exists()
        elapsed = time.time() - t0
        ses_ok = ses.exists() and ses.stat().st_size > 100
        if int(elapsed) % 30 < 2:
            log(f"  ... t={elapsed:.0f}s alive={alive} ses={ses_ok} size={ses.stat().st_size if ses.exists() else 0}")
        if not alive:
            break
        time.sleep(5)
    elapsed = time.time() - t0
    # Wait a moment for SES flush
    for _ in range(20):
        if ses.exists() and ses.stat().st_size > 100:
            break
        time.sleep(0.5)
    log_tail = ""
    if log_path.exists():
        lines = log_path.read_text(errors="replace").splitlines()
        log_tail = "\n".join(lines[-30:])
    (WORK / "freeroute.tail.txt").write_text(log_tail)
    ok = ses.exists() and ses.stat().st_size > 100
    return {
        "ok": ok,
        "pid": pid,
        "elapsed_s": round(elapsed, 1),
        "ses_size": ses.stat().st_size if ses.exists() else 0,
        "log": str(log_path),
        "tail": log_tail[-1500:],
    }


def import_ses(ses: Path) -> dict:
    ses2 = strip_ses_placement(ses)
    b = LoadBoard()
    before = len(list(b.GetTracks()))
    ok_imp = pcbnew.ImportSpecctraSES(b, str(ses2))
    log(f"ImportSpecctraSES ok={ok_imp} tracks_before={before}")
    if not ok_imp:
        return {"ok": False, "reason": "ses import failed"}

    fcu = b.GetLayerID("F.Cu")
    in2 = b.GetLayerID("In2.Cu")
    in3 = b.GetLayerID("In3.Cu")
    allowed = {fcu, in3}
    removed = 0
    for t in list(b.GetTracks()):
        if t.Type() == pcbnew.PCB_VIA_T:
            continue
        name = t.GetNetname()
        cls = ""
        try:
            cls = t.GetNet().GetNetClassName() if t.GetNet() else ""
        except Exception:
            pass
        if is_rf_lock_net(name, cls):
            continue
        if name in POWER_EXCLUDE:
            continue
        layer = t.GetLayer()
        a, e = t.GetStart(), t.GetEnd()
        x0, y0 = to_mm(a.x), to_mm(a.y)
        x1, y1 = to_mm(e.x), to_mm(e.y)
        mid = ((x0 + x1) / 2, (y0 + y1) / 2)
        if layer == in2 and any_can(*mid):
            b.Delete(t)
            removed += 1
            continue
        if layer not in allowed and layer != in2:
            b.Delete(t)
            removed += 1
            continue
    after = len(list(b.GetTracks()))
    save(b)
    return {"ok": True, "tracks_before": before, "tracks_after": after, "scrubbed": removed}


def add_power_vias_keep_if_better(max_each=30):
    added = {"GND": 0, "+3V3": 0}
    for net in ("GND", "+3V3"):
        b = LoadBoard()
        candidates = []
        for fp in b.GetFootprints():
            for p in fp.Pads():
                if p.GetNetname() != net:
                    continue
                x, y = to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
                near = False
                for t in b.GetTracks():
                    if t.Type() != pcbnew.PCB_VIA_T or t.GetNetname() != net:
                        continue
                    vx, vy = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
                    if hypot(x, y, vx, vy) < 0.55:
                        near = True
                        break
                if near:
                    continue
                hit = False
                for t in b.GetTracks():
                    if t.GetNetname() != net or t.Type() == pcbnew.PCB_VIA_T:
                        continue
                    if p.HitTest(t.GetStart()) or p.HitTest(t.GetEnd()):
                        hit = True
                        break
                candidates.append((x, y, fp.GetReference(), p.GetNumber(), hit))
        candidates.sort(key=lambda t: (t[4], t[0], t[1]))
        for x, y, ref, pnum, hit in candidates[: max_each * 3]:
            if added[net] >= max_each:
                break
            snap_save()
            b = LoadBoard()
            add_via(b, net, x, y)
            save(b)
            d, c = drc(f"via_{net}_{added[net]}", refill=True)
            if c["shorting_items"] > 0 or c["tracks_crossing"] > 0:
                log(f"  drop via {net} {ref}.{pnum} @({x:.2f},{y:.2f})")
                snap_restore()
                continue
            added[net] += 1
            log(f"  keep via {net} {ref}.{pnum} @({x:.2f},{y:.2f})")
            snap_save()
    return added


def is_rf_name(name: str) -> bool:
    return any(k in (name or "") for k in ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC"))


def plot_cans():
    """Plot can crops; colour by netclass first (fixes blue RF ladder)."""
    from PIL import Image, ImageDraw

    board = LoadBoard()
    apply_netclasses_on_board(board)
    fcu = board.GetLayerID("F.Cu")
    SCALE, MARGIN = 18, 3.0

    def net_color(net):
        if not net:
            return (80, 80, 80)
        if net == "GND":
            return (60, 60, 60)
        if net.startswith("+") or net.startswith("VR_"):
            return (220, 60, 60)  # pwr red
        ni = board.GetNetInfo().GetNetItem(net)
        cls = (ni.GetNetClassName() if ni else "") or ""
        if "PA_MATCH" in cls or net in PA_MATCH_NETS:
            return (240, 160, 40)  # orange
        if any(s in cls for s in ("RF_50", "RF_LOCAL")) or is_rf_name(net):
            return (40, 200, 80)  # green
        return (80, 140, 220)  # ctrl blue

    segs, vias, pads, parts = [], [], [], []
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            try:
                w = to_mm(t.GetWidth(fcu))
            except TypeError:
                w = to_mm(t.GetWidth())
            vias.append((to_mm(t.GetPosition().x), to_mm(t.GetPosition().y), w, t.GetNetname()))
            continue
        if t.GetLayer() != fcu:
            continue
        a, e = t.GetStart(), t.GetEnd()
        segs.append(
            (to_mm(a.x), to_mm(a.y), to_mm(e.x), to_mm(e.y), to_mm(t.GetWidth()), t.GetNetname())
        )
    for fp in board.GetFootprints():
        bb = fp.GetBoundingBox(False, False)
        parts.append(
            (to_mm(bb.GetLeft()), to_mm(bb.GetTop()), to_mm(bb.GetRight()), to_mm(bb.GetBottom()))
        )
        for p in fp.Pads():
            pads.append(
                (
                    to_mm(p.GetPosition().x),
                    to_mm(p.GetPosition().y),
                    to_mm(p.GetSize().x),
                    to_mm(p.GetSize().y),
                    p.GetNetname(),
                )
            )

    def in_box(x, y, xmin, xmax, ymin, ymax, pad=2.0):
        return xmin - pad <= x <= xmax + pad and ymin - pad <= y <= ymax + pad

    def mm_to_px(x, y, xmin, ymin):
        return int((x - xmin) * SCALE), int((y - ymin) * SCALE)

    written = []
    IMG.mkdir(parents=True, exist_ok=True)
    for name, (cx, cy) in CANS.items():
        xmin, xmax = cx - HALF - MARGIN, cx + HALF + MARGIN
        ymin, ymax = cy - HALF - MARGIN, cy + HALF + MARGIN
        W = int((xmax - xmin) * SCALE) + 1
        H = int((ymax - ymin) * SCALE) + 1
        img = Image.new("RGB", (W, H), (18, 18, 22))
        draw = ImageDraw.Draw(img)
        draw.rectangle(
            [mm_to_px(cx - HALF, cy - HALF, xmin, ymin), mm_to_px(cx + HALF, cy + HALF, xmin, ymin)],
            outline=(180, 180, 100),
            width=2,
        )
        for l, t, r, bot in parts:
            if in_box(l, t, xmin, xmax, ymin, ymax) or in_box(r, bot, xmin, xmax, ymin, ymax):
                draw.rectangle(
                    [mm_to_px(l, t, xmin, ymin), mm_to_px(r, bot, xmin, ymin)],
                    outline=(70, 70, 90),
                    width=1,
                )
        for wx, wy, sx, sy, net in pads:
            if not in_box(wx, wy, xmin, xmax, ymin, ymax):
                continue
            hw, hh = sx / 2 * SCALE, sy / 2 * SCALE
            px, py = mm_to_px(wx, wy, xmin, ymin)
            draw.rectangle([px - hw, py - hh, px + hw, py + hh], fill=net_color(net))
        for vx, vy, sz, net in vias:
            if not in_box(vx, vy, xmin, xmax, ymin, ymax):
                continue
            px, py = mm_to_px(vx, vy, xmin, ymin)
            r = max(2, sz / 2 * SCALE)
            draw.ellipse([px - r, py - r, px + r, py + r], outline=(200, 200, 200), width=1)
        for x0s, y0s, x1s, y1s, w, net in segs:
            if not (
                in_box(x0s, y0s, xmin, xmax, ymin, ymax)
                or in_box(x1s, y1s, xmin, xmax, ymin, ymax)
                or (
                    min(x0s, x1s) <= xmax
                    and max(x0s, x1s) >= xmin
                    and min(y0s, y1s) <= ymax
                    and max(y0s, y1s) >= ymin
                )
            ):
                continue
            draw.line(
                [mm_to_px(x0s, y0s, xmin, ymin), mm_to_px(x1s, y1s, xmin, ymin)],
                fill=net_color(net),
                width=max(1, int(w * SCALE)),
            )
        draw.text((8, 8), f"{name} F.Cu  center=({cx:.1f},{cy:.1f})", fill=(240, 240, 240))
        draw.text((8, 24), "green=RF  orange=PA_MATCH  blue=ctrl  red=pwr", fill=(160, 160, 160))
        out = IMG / f"can_{name}_FCu.png"
        img.save(out)
        written.append(str(out))
        log("wrote", out)
    return written


def unconnected_by_net(drc_json):
    by = Counter()
    for u in drc_json.get("unconnected_items", []):
        nets = set()
        for it in u.get("items") or []:
            m = re.search(r"\[([^\]]+)\]", it.get("description", ""))
            if m:
                nets.add(m.group(1))
        for n in nets or ["UNKNOWN"]:
            by[n] += 1
    return by


def update_notes(c0, cf, table, fr, vias, plots, by, lock_counts):
    marker = "## Freerouting stubs (from `aae8ca3`)"
    lines = [
        "",
        marker,
        "",
        "Goal: SH1 ladder netclass + plot colours; lock RF/fence/zones; real Freerouting",
        "`-mp 30` (nohup, no kill); GND/+3V3 out of autoroute; shorts/`tracks_crossing` stay **0**.",
        "",
        "### SH1 netclass table",
        "",
        "| Net | Board class | `.kicad_pro` |",
        "|-----|-------------|--------------|",
    ]
    for r in table:
        lines.append(f"| `{r['net']}` | **{r['board']}** | {', '.join(r['pro'])} |")
    lines += [
        "",
        "- Restored **`Net-(C29-Pad2)`** / **`Net-(C31-Pad2)`** (VHF LPF ladder) → **RF_50_LONG**",
        "  (were Default → blue in plots).",
        "- `VHF{slash}UHF-OUT`, `UHF`, `VHF`, FL1 RF pads already **RF_50_LONG**.",
        "- Plot colouring now prefers **netclass**: RF_50*/RF_LOCAL **green**, PA_MATCH **orange**,",
        "  ctrl blue, pwr red (name fallback retained).",
        "",
        "### Freerouting",
        "",
        f"- Jar: `{FR_JAR}`",
        f"- Java: `{JAVA}` (system java 21 cannot load classfile 69)",
        f"- Locked: {lock_counts}",
        "- DSN: RF copper + fence vias + all zones fixed; **GND/+3V3 pins stripped** from network",
        f"- Result: {fr}",
        "- Layer policy after import: keep F.Cu + In3; In2 only outside cans; scrub others",
        "",
        f"### Power vias kept: GND={vias.get('GND', 0)} +3V3={vias.get('+3V3', 0)}",
        "",
        "### DRC (refill-zones --save-board)",
        "",
        "| Type | Before | After |",
        "|------|-------:|------:|",
    ]
    for k in (
        "shorting_items",
        "tracks_crossing",
        "unconnected_items",
        "courtyards_overlap",
        "clearance",
        "track_width",
        "solder_mask_bridge",
    ):
        lines.append(f"| {k} | {c0.get(k, 0)} | {cf.get(k, 0)} |")
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    lines += ["", "### Unconnected by net (excl. GND / +3V3)", "", "| Count | Net |", "|------:|-----|"]
    for n, c in sig:
        if c >= 2:
            lines.append(f"| {c} | `{n}` |")
    ones = [n for n, c in sig if c == 1]
    if ones:
        lines.append(f"| 1 | ({len(ones)} nets) |")
    lines += [
        "",
        f"GND **{by.get('GND', 0)}**; +3V3 **{by.get('+3V3', 0)}**.",
        "",
        "Script: `PCB/sdr-repeater/scripts/fix_freeroute_stubs_v2.py`.",
        "Plots: " + ", ".join(f"`{Path(p).relative_to(REPO)}`" for p in plots) + ".",
        "",
    ]
    text = NOTES.read_text()
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))
    log("updated", NOTES)


def main():
    shutil.copy2(PRO, WORK / "pro.edited")
    snap_save()
    d0, c0 = drc("before", refill=False)
    log("BEFORE", dict(c0))

    restore_netclasses()
    b = LoadBoard()
    apply_netclasses_on_board(b)
    save(b)
    restore_netclasses()

    b = LoadBoard()
    apply_netclasses_on_board(b)
    table = sh1_netclass_table(b)
    log("SH1 netclass table:")
    for r in table:
        log(f"  {r['net']!r:40} board={r['board']} pro={r['pro']}")

    lock_counts = lock_for_freeroute(b)
    dsn = export_dsn(b)
    save(b)
    restore_netclasses()
    shutil.copy2(dsn, WORK / "board_locked.dsn")

    ses = WORK / "board.ses"
    fr = run_freerouting(dsn, ses, mp=30)
    log("FREEROUTE", fr)
    if not fr.get("ok"):
        log("Freerouting failed — abort import (document failure)")
        plots = plot_cans()
        df, cf = drc("final_no_ses", refill=True, save_board=True)
        by = unconnected_by_net(df)
        update_notes(c0, cf, table, fr, {"GND": 0, "+3V3": 0}, plots, by, lock_counts)
        (WORK / "summary.json").write_text(
            json.dumps({"before": dict(c0), "final": dict(cf), "freeroute": fr, "table": table}, indent=2)
        )
        raise SystemExit(4)

    snap_save()
    imp = import_ses(ses)
    log("IMPORT", imp)
    d2, c2 = drc("after_freeroute", refill=True)
    log("AFTER FREEROUTE", dict(c2))
    if c2["shorting_items"] or c2["tracks_crossing"]:
        log("freerouting raised shorts/crossings — REVERT")
        snap_restore()
        d2, c2 = drc("after_freeroute_reverted", refill=True)
        fr["reverted"] = True
        fr["import"] = imp
    else:
        fr["import"] = imp
        snap_save()

    vias = add_power_vias_keep_if_better(max_each=25)
    # Final DRC with refill + save-board as requested
    df, cf = drc("final", refill=True, save_board=True)
    log("FINAL", dict(cf))
    if cf["shorting_items"] or cf["tracks_crossing"]:
        log("final vias broke DRC — restore pre-via")
        snap_restore()
        df, cf = drc("final2", refill=True, save_board=True)

    restore_netclasses()
    b = LoadBoard()
    apply_netclasses_on_board(b)
    table = sh1_netclass_table(b)
    by = unconnected_by_net(df)
    plots = plot_cans()
    # Persist ladder netclass assignment in pro (pcbnew save may have rewritten it)
    restore_netclasses()
    update_notes(c0, cf, table, fr, vias, plots, by, lock_counts)
    (WORK / "summary.json").write_text(
        json.dumps(
            {
                "before": dict(c0),
                "final": dict(cf),
                "freeroute": fr,
                "vias": vias,
                "table": table,
                "unconnected": dict(by),
            },
            indent=2,
        )
    )
    log("done")


if __name__ == "__main__":
    main()
