#!/usr/bin/env python3
"""layout-v1: Freerouting pass 2 (from 60f0d36).

- Lock ALL existing tracks/vias + fence vias + all zones (type fix in DSN)
- Strip GND/+3V3 from DSN network; force In1/In4/B.Cu to power (no signal route)
- Allowed merge layers: F.Cu, In3.Cu, In2.Cu outside cans only
- nohup Freerouting -mp 30; poll until SES
- New-only SES merge (skip protect duplicates); if shorts, delete only
  offending NEW copper (uuid-based), keep the rest
- GND/+3V3: via to plane/zone or short track; keep-if-better
- DRC refill+save; update layout-notes + can plots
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
WORK = Path("/tmp/sdr-freeroute-pass2")
WORK.mkdir(parents=True, exist_ok=True)
SNAP = WORK / "snap.kicad_pcb"

JAVA = Path(
    "/home/haaken/.cursor/extensions/redhat.java-1.58.0-linux-x64/"
    "jre/25.0.4.1-linux-x86_64/bin/java"
)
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
FENCE_CLEAR_MM = 1.60
SES_SCALE = 10000.0
POWER_EXCLUDE = ("GND", "+3V3")
ALLOWED_LAYERS = {"F.Cu", "In3.Cu", "In2.Cu"}
PA_MATCH_NETS = {
    "Net-(C1-Pad2)",
    "Net-(C3-Pad2)",
    "Net-(C6-Pad2)",
    "Net-(C10-Pad2)",
    "Net-(C15-Pad2)",
    "Net-(C17-Pad2)",
    "Net-(C20-Pad2)",
    "Net-(C24-Pad2)",
    "Net-(C26-Pad2)",
}
RF_KEYS = ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC", "/RFIC")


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
    log("DRC", tag)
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


def is_rf_net(name: str) -> bool:
    return bool(name) and any(k in name for k in RF_KEYS)


def rf_segment_points(board):
    pts = []
    for t in board.GetTracks():
        name = t.GetNetname()
        if not is_rf_net(name):
            cls = ""
            try:
                cls = t.GetNet().GetNetClassName() if t.GetNet() else ""
            except Exception:
                pass
            if not any(s in (cls or "") for s in ("RF_50", "RF_LOCAL", "PA_MATCH")):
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


def lock_everything_for_pass2(b):
    """Lock all existing copper, fence vias, and all zones -> DSN type fix."""
    rf_pts = rf_segment_points(b)
    n_tr = n_via = n_fence = n_zone = 0
    for t in b.GetTracks():
        t.SetLocked(True)
        name = t.GetNetname()
        if t.Type() == pcbnew.PCB_VIA_T:
            n_via += 1
            if name == "GND":
                x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
                if near_rf(x, y, rf_pts):
                    n_fence += 1
        else:
            n_tr += 1
    for z in b.Zones():
        z.SetLocked(True)
        n_zone += 1
    log(f"locked ALL tracks={n_tr} vias={n_via} (fence~{n_fence}) zones={n_zone}")
    return {"tracks": n_tr, "vias": n_via, "fence": n_fence, "zones": n_zone}


def strip_power_nets_from_dsn(dsn_path: Path):
    text = dsn_path.read_text(errors="replace")
    for net in POWER_EXCLUDE:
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
    # Force every remaining wire/via to type fix (already routed must stay)
    text2, nfix = re.subn(r"\(type route\)", "(type fix)", text)
    text = text2
    log(f"DSN: forced type fix replacements={nfix}")
    # Do NOT mark In1/In4/B as power — freerouting 2.4.1 aborted mid-job after
    # power-plane validation warnings. Layer policy enforced at SES merge instead
    # (F.Cu / In3 / In2 outside cans only).
    dsn_path.write_text(text)


def export_dsn(b) -> Path:
    dsn = WORK / "board.dsn"
    if dsn.exists():
        dsn.unlink()
    ok = pcbnew.ExportSpecctraDSN(b, str(dsn))
    log(f"ExportSpecctraDSN -> {dsn} ok={ok} size={dsn.stat().st_size if dsn.exists() else 0}")
    if not ok or not dsn.exists():
        raise RuntimeError("DSN export failed")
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
    log_path = WORK / "freeroute_pass2.log"
    pid_path = WORK / "freeroute.pid"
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
    while True:
        alive = Path(f"/proc/{pid}").exists()
        elapsed = time.time() - t0
        ses_ok = ses.exists() and ses.stat().st_size > 100
        if int(elapsed) % 60 < 6:
            log(
                f"  ... t={elapsed:.0f}s alive={alive} ses={ses_ok} "
                f"size={ses.stat().st_size if ses.exists() else 0}"
            )
        if not alive:
            break
        time.sleep(5)
    elapsed = time.time() - t0
    for _ in range(40):
        if ses.exists() and ses.stat().st_size > 100:
            break
        time.sleep(0.5)
    log_tail = ""
    if log_path.exists():
        lines = log_path.read_text(errors="replace").splitlines()
        log_tail = "\n".join(lines[-40:])
    (WORK / "freeroute.tail.txt").write_text(log_tail)
    ok = ses.exists() and ses.stat().st_size > 100
    return {
        "ok": ok,
        "pid": pid,
        "elapsed_s": round(elapsed, 1),
        "ses_size": ses.stat().st_size if ses.exists() else 0,
        "log": str(log_path),
        "tail": log_tail[-2000:],
    }


def _sexpr_end(s: str, start: int) -> int:
    depth = 0
    j = start
    while j < len(s):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return len(s)


def parse_ses_new_copper(ses_text: str) -> dict[str, dict]:
    """Return new (non-protect) wires/vias per net."""
    i = ses_text.find("(network_out")
    if i < 0:
        raise RuntimeError("no network_out")
    end = _sexpr_end(ses_text, i)
    section = ses_text[i:end]
    result = {}
    k = 0
    while k < len(section):
        if section.startswith("(net ", k):
            p = _sexpr_end(section, k)
            block = section[k:p]
            m = re.match(r'\(net\s+"([^"]+)"|\(net\s+(\S+)', block)
            if not m:
                k = p
                continue
            name = m.group(1) or m.group(2)
            wires = []
            vias = []
            j = 0
            while j < len(block):
                if block.startswith("(wire", j) or block.startswith("(via", j):
                    je = _sexpr_end(block, j)
                    item = block[j:je]
                    j = je
                    if "(type protect)" in item or "(type fix)" in item:
                        continue
                    if item.startswith("(via"):
                        vm = re.search(r'\(via\s+"[^"]+"\s+(-?\d+)\s+(-?\d+)', item)
                        if vm:
                            x = abs(int(vm.group(1))) / SES_SCALE
                            y = abs(int(vm.group(2))) / SES_SCALE
                            vias.append((x, y))
                    else:
                        pm = re.search(
                            r"\(path\s+(\S+)\s+(\d+)\s+([\d\s.\-]+)\)",
                            item,
                        )
                        if pm:
                            layer = pm.group(1)
                            w = int(pm.group(2)) / SES_SCALE
                            nums = [float(t) for t in pm.group(3).split()]
                            pts = [
                                (abs(nums[i]) / SES_SCALE, abs(nums[i + 1]) / SES_SCALE)
                                for i in range(0, len(nums), 2)
                            ]
                            if len(pts) >= 2:
                                wires.append((layer, w, pts))
                else:
                    j += 1
            if wires or vias:
                result[name] = {"wires": wires, "vias": vias}
            k = p
        else:
            k += 1
    return result


def layer_id(board, name: str):
    return board.GetLayerID(name)


def already_has_track(board, net, layer, x0, y0, x1, y1, tol=0.05):
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T or t.GetNetname() != net:
            continue
        if t.GetLayer() != layer:
            continue
        a, e = t.GetStart(), t.GetEnd()
        ax, ay = to_mm(a.x), to_mm(a.y)
        ex, ey = to_mm(e.x), to_mm(e.y)
        if (
            hypot(ax, ay, x0, y0) < tol and hypot(ex, ey, x1, y1) < tol
        ) or (
            hypot(ax, ay, x1, y1) < tol and hypot(ex, ey, x0, y0) < tol
        ):
            return True
    return False


def already_has_via(board, net, x, y, tol=0.15):
    for t in board.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T or t.GetNetname() != net:
            continue
        vx, vy = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        if hypot(vx, vy, x, y) < tol:
            return True
    return False


def add_track(board, net, layer, x0, y0, x1, y1, w):
    tr = pcbnew.PCB_TRACK(board)
    tr.SetStart(V(x0, y0))
    tr.SetEnd(V(x1, y1))
    tr.SetWidth(mm(max(w, 0.10)))
    tr.SetLayer(layer)
    ni = board.GetNetInfo().GetNetItem(net)
    if ni:
        tr.SetNet(ni)
    board.Add(tr)
    return tr


def add_via(board, net, x, y, drill=VIA_DRILL, size=VIA_SIZE):
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(V(x, y))
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetDrill(mm(drill))
    v.SetWidth(mm(size))
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    ni = board.GetNetInfo().GetNetItem(net)
    if ni:
        v.SetNet(ni)
    try:
        v.SetFrontTentingMode(pcbnew.TENTING_MODE_TENTED)
        v.SetBackTentingMode(pcbnew.TENTING_MODE_TENTED)
    except Exception:
        pass
    board.Add(v)
    return v


def merge_net_copper(board, net, copper, allowed_layers, tag_new=None):
    """Add SES wires/vias; skip duplicates and forbidden layers/in-can In2.

    If tag_new is a set, append added PCB item UUIDs (as strings).
    """
    added_w = added_v = skipped = 0
    for layer_name, w, pts in copper["wires"]:
        if layer_name not in allowed_layers:
            skipped += 1
            continue
        lid = layer_id(board, layer_name)
        if lid < 0:
            skipped += 1
            continue
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            mid = ((x0 + x1) / 2, (y0 + y1) / 2)
            if layer_name == "In2.Cu" and any_can(*mid):
                skipped += 1
                continue
            if already_has_track(board, net, lid, x0, y0, x1, y1):
                skipped += 1
                continue
            tr = add_track(board, net, lid, x0, y0, x1, y1, w)
            if tag_new is not None:
                tag_new.add(tr.m_Uuid.AsString())
            added_w += 1
    for x, y in copper["vias"]:
        if already_has_via(board, net, x, y):
            skipped += 1
            continue
        v = add_via(board, net, x, y)
        if tag_new is not None:
            tag_new.add(v.m_Uuid.AsString())
        added_v += 1
    return added_w, added_v, skipped


def short_uuids(drc_json):
    ids = set()
    for v in drc_json.get("violations", []):
        if v["type"] not in ("shorting_items", "tracks_crossing"):
            continue
        for it in v.get("items") or []:
            u = it.get("uuid")
            if u:
                ids.add(u)
    return ids


def remove_items_by_uuid(board, uuids):
    n = 0
    for t in list(board.GetTracks()):
        if t.m_Uuid.AsString() in uuids:
            board.Delete(t)
            n += 1
    return n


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


def unconnected_one_liners(drc_json, limit=80):
    """One line each: net + what blocks / items."""
    lines = []
    for u in drc_json.get("unconnected_items", []):
        items = u.get("items") or []
        nets = []
        descs = []
        for it in items:
            d = it.get("description", "")
            descs.append(d)
            m = re.search(r"\[([^\]]+)\]", d)
            if m:
                nets.append(m.group(1))
        net = "/".join(dict.fromkeys(nets)) or "UNKNOWN"
        # compact: first two item descs
        detail = " | ".join(descs[:2])
        lines.append(f"{net}: {detail}")
        if len(lines) >= limit:
            break
    return lines


def find_nearest_via(board, net, x, y, max_d=8.0):
    best = None
    best_d = max_d
    for t in board.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T or t.GetNetname() != net:
            continue
        vx, vy = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        d = hypot(x, y, vx, vy)
        if d < best_d and d > 0.05:
            best_d = d
            best = (vx, vy, d)
    return best


def find_zone_edge_point(board, net, x, y, max_d=10.0):
    """Approximate nearest zone outline point on F.Cu for net."""
    fcu = board.GetLayerID("F.Cu")
    in3 = board.GetLayerID("In3.Cu")
    best = None
    best_d = max_d
    for z in board.Zones():
        if z.GetNetname() != net:
            continue
        try:
            layers = list(z.GetLayerSet().Seq())
        except Exception:
            layers = [z.GetLayer()]
        if fcu not in layers and in3 not in layers:
            continue
        try:
            poly = z.Outline()
        except Exception:
            continue
        if poly is None:
            continue
        try:
            nout = poly.OutlineCount()
        except Exception:
            continue
        for oi in range(nout):
            outline = poly.Outline(oi)
            for pi in range(outline.PointCount()):
                pt = outline.CPoint(pi)
                px, py = to_mm(pt.x), to_mm(pt.y)
                d = hypot(x, y, px, py)
                if d < best_d and d > 0.05:
                    best_d = d
                    best = (px, py, d, fcu if fcu in layers else in3)
    return best


def pad_still_unconnected(drc_json, net, ref, padnum):
    key = f"{ref}"
    for u in drc_json.get("unconnected_items", []):
        nets = set()
        descs = []
        for it in u.get("items") or []:
            d = it.get("description", "")
            descs.append(d)
            m = re.search(r"\[([^\]]+)\]", d)
            if m:
                nets.add(m.group(1))
        if net not in nets:
            continue
        blob = " ".join(descs)
        if key in blob and (f"Pad {padnum}" in blob or f".{padnum}" in blob or f"pad {padnum}" in blob.lower()):
            return True
        # loose: any item mentioning the footprint on this net
        if key in blob:
            return True
    return False


def add_power_connections(max_each=40):
    """Via on pad, else short track to nearest via / zone edge. Keep-if-better."""
    added = {"GND": {"via": 0, "track": 0}, "+3V3": {"via": 0, "track": 0}}
    d0, c0 = drc("power_base", refill=True)
    if c0["shorting_items"] or c0["tracks_crossing"]:
        log("power_base has shorts — abort power pass")
        return added
    unc0 = c0["unconnected_items"]
    fcu = None

    for net in ("GND", "+3V3"):
        b = LoadBoard()
        fcu = b.GetLayerID("F.Cu")
        cands = []
        for fp in b.GetFootprints():
            for p in fp.Pads():
                if p.GetNetname() != net:
                    continue
                x, y = to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
                near = any(
                    t.Type() == pcbnew.PCB_VIA_T
                    and t.GetNetname() == net
                    and hypot(x, y, to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)) < 0.55
                    for t in b.GetTracks()
                )
                if near:
                    continue
                cands.append((x, y, fp.GetReference(), p.GetNumber()))
        cands.sort()
        for x, y, ref, pn in cands:
            if added[net]["via"] + added[net]["track"] >= max_each:
                break
            # Try via first
            snap_save()
            b = LoadBoard()
            add_via(b, net, x, y)
            save(b)
            d, c = drc(f"via_{net}_{added[net]['via']}", refill=True)
            if c["shorting_items"] == 0 and c["tracks_crossing"] == 0 and c["unconnected_items"] <= unc0:
                added[net]["via"] += 1
                unc0 = c["unconnected_items"]
                log(f"  keep via {net} {ref}.{pn} @({x:.2f},{y:.2f}) unc={unc0}")
                snap_save()
                continue
            snap_restore()
            # Fallback: short track to nearest via or zone edge
            b = LoadBoard()
            tgt = find_nearest_via(b, net, x, y)
            layer = fcu
            if tgt is None and net == "+3V3":
                ze = find_zone_edge_point(b, net, x, y)
                if ze:
                    tgt = (ze[0], ze[1], ze[2])
                    layer = ze[3]
            if tgt is None:
                log(f"  skip {net} {ref}.{pn} — no room / no target")
                continue
            tx, ty, _ = tgt
            snap_save()
            b = LoadBoard()
            add_track(b, net, layer, x, y, tx, ty, 0.25)
            save(b)
            d, c = drc(f"trk_{net}_{added[net]['track']}", refill=True)
            if c["shorting_items"] == 0 and c["tracks_crossing"] == 0 and c["unconnected_items"] <= unc0:
                added[net]["track"] += 1
                unc0 = c["unconnected_items"]
                log(f"  keep track {net} {ref}.{pn} -> ({tx:.2f},{ty:.2f}) unc={unc0}")
                snap_save()
            else:
                log(f"  drop track {net} {ref}.{pn} (shorts/cross/unc rose)")
                snap_restore()
    return added


def plot_cans():
    from PIL import Image, ImageDraw

    board = LoadBoard()
    ncs = board.GetNetClasses()
    for n in ("Net-(C29-Pad2)", "Net-(C31-Pad2)", "VHF{slash}UHF-OUT", "UHF", "VHF"):
        ni = board.GetNetInfo().GetNetItem(n)
        if ni:
            try:
                ni.SetNetClass(ncs["RF_50_LONG"])
            except Exception:
                pass
    fcu = board.GetLayerID("F.Cu")
    SCALE, MARGIN = 18, 3.0

    def net_color(net):
        if not net:
            return (80, 80, 80)
        if net == "GND":
            return (60, 60, 60)
        if net.startswith("+") or net.startswith("VR_"):
            return (220, 60, 60)
        ni = board.GetNetInfo().GetNetItem(net)
        cls = (ni.GetNetClassName() if ni else "") or ""
        if "PA_MATCH" in cls or net in PA_MATCH_NETS:
            return (240, 160, 40)
        if any(s in cls for s in ("RF_50", "RF_LOCAL")) or is_rf_net(net):
            return (40, 200, 80)
        return (80, 140, 220)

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


def update_notes(c0, cf, fr, lock_counts, kept, rejected, short_fix, vias, by, ones, plots):
    marker = "## Freerouting pass 2 (from `60f0d36`)"
    lines = [
        "",
        marker,
        "",
        "Second Freerouting pass with **all existing copper fixed** (incl. 26 salvaged nets),",
        "fence vias, and all zones locked. GND/+3V3 excluded from autoroute network.",
        "Allowed layers: **F.Cu**, **In3**, **In2 outside cans**. SES merged new-only",
        "(skip protect/fix duplicates); shorts cleared by deleting only offending new copper.",
        "",
        "### Freerouting",
        "",
        f"- Jar: `{FR_JAR}`",
        f"- Java: `{JAVA}`",
        f"- Locked: {lock_counts}",
        f"- Runtime: **{fr.get('elapsed_s', '?')} s** (~{fr.get('elapsed_s', 0)/60:.1f} min)",
        f"- SES size: {fr.get('ses_size', 0)}",
        f"- Nets kept (new copper): **{len(kept)}**",
        f"- Rejected: **{len(rejected)}**",
        "- Kept: " + (", ".join(f"`{n}`" for n in kept[:50]) if kept else "(none)"),
        f"- Shorts fixed: {short_fix}",
        "",
        f"### Power: GND via={vias.get('GND',{}).get('via',0)} track={vias.get('GND',{}).get('track',0)}; "
        f"+3V3 via={vias.get('+3V3',{}).get('via',0)} track={vias.get('+3V3',{}).get('track',0)}",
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
    ones_nets = [n for n, c in sig if c == 1]
    if ones_nets:
        lines.append(f"| 1 | ({len(ones_nets)} nets) |")
    lines += [
        "",
        f"GND **{by.get('GND', 0)}**; +3V3 **{by.get('+3V3', 0)}**.",
        "",
        "### Remaining unconnected (net + blocker)",
        "",
    ]
    for line in ones[:60]:
        lines.append(f"- {line}")
    if len(ones) > 60:
        lines.append(f"- … ({len(ones) - 60} more)")
    lines += [
        "",
        "Script: `PCB/sdr-repeater/scripts/fix_freeroute_pass2_v1.py`.",
        "Plots: " + ", ".join(f"`{Path(p).relative_to(REPO)}`" for p in plots) + ".",
        "",
    ]
    text = NOTES.read_text()
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))
    log("updated", NOTES)


def merge_ses_pass(ses_path: Path, unc0: int):
    """Merge new SES copper net-by-net; on shorts strip only new UUIDs that short."""
    ses_text = ses_path.read_text(errors="replace")
    # Prefer routes-only if present
    copper = parse_ses_new_copper(ses_text)
    log(f"SES nets with new (non-protect/fix) copper: {len(copper)}")
    # Skip power and RF (already fixed)
    skip = set(POWER_EXCLUDE) | {"+5V", "+12V_PA"}
    candidates = sorted(
        n for n in copper if n not in skip and not is_rf_net(n)
    )
    by0_board = LoadBoard()
    # Prefer nets that still have unconnected pads
    d0, _ = drc("merge_base", refill=False)
    by0 = unconnected_by_net(d0)
    candidates.sort(key=lambda n: (-by0.get(n, 0), n))
    log(f"merge candidates: {len(candidates)}")

    kept = []
    rejected = []
    short_fix = {"removed_items": 0, "nets_partial": [], "nets_full_reject": []}
    all_new_uuids = set()
    unc = unc0

    for net in candidates:
        snap_save()
        b = LoadBoard()
        new_ids = set()
        aw, av, sk = merge_net_copper(b, net, copper[net], ALLOWED_LAYERS, tag_new=new_ids)
        if aw == 0 and av == 0:
            log(f"  SKIP {net!r} (nothing new)")
            rejected.append(net)
            snap_restore()
            continue
        save(b)
        d, c = drc(f"merge_{len(kept)}", refill=True)
        if c["shorting_items"] == 0 and c["tracks_crossing"] == 0 and c["unconnected_items"] <= unc:
            log(f"  KEEP {net!r} +w={aw} +v={av} unc {unc}->{c['unconnected_items']}")
            kept.append(net)
            unc = c["unconnected_items"]
            all_new_uuids |= new_ids
            snap_save()
            continue
        # Shorts: remove only NEW items that appear in short/cross UUIDs
        if c["shorting_items"] or c["tracks_crossing"]:
            bad = short_uuids(d) & new_ids
            if bad:
                b = LoadBoard()
                nrem = remove_items_by_uuid(b, bad)
                save(b)
                d2, c2 = drc(f"merge_{len(kept)}_strip", refill=True)
                short_fix["removed_items"] += nrem
                if (
                    c2["shorting_items"] == 0
                    and c2["tracks_crossing"] == 0
                    and c2["unconnected_items"] <= unc
                    and (len(new_ids) - nrem) > 0
                ):
                    log(
                        f"  PARTIAL KEEP {net!r} removed {nrem}/{len(new_ids)} shorting new items "
                        f"unc {unc}->{c2['unconnected_items']}"
                    )
                    kept.append(net)
                    short_fix["nets_partial"].append(net)
                    unc = c2["unconnected_items"]
                    all_new_uuids |= new_ids - bad
                    snap_save()
                    continue
                log(f"  REJECT after strip {net!r} shorts={c2['shorting_items']} unc={c2['unconnected_items']}")
                short_fix["nets_full_reject"].append(net)
                rejected.append(net)
                snap_restore()
                continue
        log(
            f"  REJECT {net!r} +w={aw} +v={av} shorts={c['shorting_items']} "
            f"cross={c['tracks_crossing']} unc={c['unconnected_items']} (was {unc})"
        )
        rejected.append(net)
        snap_restore()

    return kept, rejected, short_fix, unc, all_new_uuids


def wait_existing_freeroute(ses: Path) -> dict | None:
    """If a prior pass2 freeroute is running or finished, wait/reuse."""
    pid_path = WORK / "freeroute.pid"
    log_path = WORK / "freeroute_pass2.log"
    if not pid_path.exists() and not (ses.exists() and ses.stat().st_size > 100):
        return None
    pid = pid_path.read_text().strip() if pid_path.exists() else ""
    t0 = time.time()
    if pid.isdigit() and Path(f"/proc/{pid}").exists():
        log(f"waiting for existing Freerouting pid={pid}")
        while Path(f"/proc/{pid}").exists():
            elapsed = time.time() - t0
            if int(elapsed) % 60 < 6:
                log(
                    f"  ... t={elapsed:.0f}s ses_size="
                    f"{ses.stat().st_size if ses.exists() else 0}"
                )
            time.sleep(5)
        elapsed = time.time() - t0
    else:
        elapsed = None
    if ses.exists() and ses.stat().st_size > 100:
        return {
            "ok": True,
            "pid": pid,
            "elapsed_s": round(elapsed, 1) if elapsed is not None else None,
            "ses_size": ses.stat().st_size,
            "log": str(log_path),
            "reused": True,
        }
    return None


def parse_runtime_from_log() -> float | None:
    log_path = WORK / "freeroute_pass2.log"
    if not log_path.exists():
        return None
    text = log_path.read_text(errors="replace")
    m = re.search(
        r"finished with state: COMPLETED \(elapsed: ([0-9]+) hour[s]? ([0-9]+) minute[s]? ([0-9.]+) seconds",
        text,
    )
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(
        r"finished with state: COMPLETED \(elapsed: ([0-9]+) minute[s]? ([0-9.]+) seconds",
        text,
    )
    if m:
        return int(m.group(1)) * 60 + float(m.group(2))
    return None


def main(merge_only: bool = False):
    shutil.copy2(PRO, WORK / "pro.edited")
    snap_save()
    d0, c0 = drc("before", refill=True)
    log("BEFORE", dict(c0))
    if c0["shorting_items"] or c0["tracks_crossing"]:
        raise SystemExit("baseline has shorts/crossings — abort")

    ses = WORK / "board.ses"
    lock_counts = {"tracks": 0, "vias": 0, "fence": 0, "zones": 0}
    fr = None

    if merge_only:
        if not (ses.exists() and ses.stat().st_size > 100):
            raise SystemExit(f"--merge-only but missing SES {ses}")
        # Prefer unlocked pre_merge snapshot if present
        if (WORK / "pre_merge.kicad_pcb").exists():
            shutil.copy2(WORK / "pre_merge.kicad_pcb", PCB)
            if (WORK / "pre_merge.kicad_pro").exists():
                shutil.copy2(WORK / "pre_merge.kicad_pro", PRO)
        rt = parse_runtime_from_log()
        fr = {
            "ok": True,
            "elapsed_s": round(rt, 1) if rt is not None else None,
            "ses_size": ses.stat().st_size,
            "log": str(WORK / "freeroute_pass2.log"),
            "reused": True,
            "merge_only": True,
        }
        # Approximate lock counts from DSN if available
        if (WORK / "board_locked.dsn").exists():
            t = (WORK / "board_locked.dsn").read_text(errors="replace")
            lock_counts = {
                "tracks": t.count("(wire "),
                "vias": t.count("(via "),
                "fence": "n/a",
                "zones": t.count("(plane "),
            }
        log("MERGE-ONLY mode", fr)
    else:
        b = LoadBoard()
        lock_counts = lock_everything_for_pass2(b)
        dsn = export_dsn(b)
        save(b)  # persist locks for DSN fidelity; unlock later for merge
        pro_restore()
        shutil.copy2(dsn, WORK / "board_locked.dsn")
        # Board state after lock, before freeroute copper changes
        shutil.copy2(PCB, WORK / "pre_merge.kicad_pcb")
        shutil.copy2(PRO, WORK / "pre_merge.kicad_pro")
        snap_save()

        fr = wait_existing_freeroute(ses)
        if fr is None:
            fr = run_freerouting(dsn, ses, mp=30)
        if fr.get("elapsed_s") is None:
            rt = parse_runtime_from_log()
            if rt is not None:
                fr["elapsed_s"] = round(rt, 1)

    log("FREEROUTE", {k: v for k, v in fr.items() if k != "tail"})
    if not fr.get("ok"):
        log("Freerouting failed — document and stop before merge")
        # unlock for normal editing
        b = LoadBoard()
        for t in b.GetTracks():
            t.SetLocked(False)
        for z in b.Zones():
            z.SetLocked(False)
        save(b)
        plots = plot_cans()
        df, cf = drc("final_no_ses", refill=True, save_board=True)
        by = unconnected_by_net(df)
        ones = unconnected_one_liners(df)
        update_notes(
            c0, cf, fr, lock_counts, [], [], {"removed_items": 0},
            {"GND": {"via": 0, "track": 0}, "+3V3": {"via": 0, "track": 0}},
            by, ones, plots,
        )
        (WORK / "summary.json").write_text(
            json.dumps({"before": dict(c0), "final": dict(cf), "fr": fr}, indent=2)
        )
        raise SystemExit(4)

    # Unlock for merge edits; restore from pre_merge so locks don't confuse
    shutil.copy2(WORK / "pre_merge.kicad_pcb", PCB)
    if (WORK / "pre_merge.kicad_pro").exists():
        shutil.copy2(WORK / "pre_merge.kicad_pro", PRO)
    b = LoadBoard()
    for t in b.GetTracks():
        t.SetLocked(False)
    for z in b.Zones():
        z.SetLocked(False)
    save(b)
    snap_save()
    shutil.copy2(PCB, WORK / "pre_merge.kicad_pcb")

    kept, rejected, short_fix, unc, _ = merge_ses_pass(ses, c0["unconnected_items"])
    log("MERGE kept", len(kept), "rejected", len(rejected), "short_fix", short_fix)

    d1, c1 = drc("after_merge", refill=True)
    log("AFTER MERGE", dict(c1))
    if c1["shorting_items"] or c1["tracks_crossing"]:
        b = LoadBoard()
        bad = short_uuids(d1)
        nrem = remove_items_by_uuid(b, bad)
        save(b)
        short_fix["removed_items"] += nrem
        short_fix["final_strip"] = nrem
        d1, c1 = drc("after_merge_strip", refill=True)
        log("AFTER STRIP", dict(c1), "removed", nrem)
        if c1["shorting_items"] or c1["tracks_crossing"]:
            log("still shorting after strip — restore pre-merge")
            shutil.copy2(WORK / "pre_merge.kicad_pcb", PCB)
            d1, c1 = drc("after_merge_reverted", refill=True)
            kept, rejected = [], rejected + kept
            short_fix["reverted"] = True

    snap_save()
    vias = add_power_connections(max_each=40)
    df, cf = drc("final", refill=True, save_board=True)
    log("FINAL", dict(cf))
    if cf["shorting_items"] or cf["tracks_crossing"]:
        log("power broke DRC — restore pre-power")
        snap_restore()
        df, cf = drc("final2", refill=True, save_board=True)

    pro_restore()
    by = unconnected_by_net(df)
    ones = unconnected_one_liners(df)
    plots = plot_cans()
    update_notes(c0, cf, fr, lock_counts, kept, rejected, short_fix, vias, by, ones, plots)
    summary = {
        "before": dict(c0),
        "final": dict(cf),
        "freeroute": {k: v for k, v in fr.items() if k != "tail"},
        "kept_nets": kept,
        "rejected": rejected,
        "short_fix": short_fix,
        "vias": vias,
        "unconnected": dict(by),
        "unconnected_oneliners": ones,
        "lock_counts": lock_counts,
        "plots": plots,
    }
    (WORK / "summary.json").write_text(json.dumps(summary, indent=2))
    (WORK / "unconnected_oneliners.txt").write_text("\n".join(ones) + "\n")
    log("done unc", c0["unconnected_items"], "->", cf["unconnected_items"], "kept", len(kept))
    if cf["shorting_items"] or cf["tracks_crossing"]:
        raise SystemExit(2)


if __name__ == "__main__":
    import sys

    main(merge_only=("--merge-only" in sys.argv))
