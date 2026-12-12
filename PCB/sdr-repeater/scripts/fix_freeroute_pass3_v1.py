#!/usr/bin/env python3
"""layout-v1: Freerouting pass 3 (from 12cd0be).

1. Move R15/R11/R13 into SH3 next to R17 (TX pi-pad); route RF_OUT + Net-(R11-Pad2)
2. Add In2 track keepouts inside each can; verify In1 RF keepouts export to DSN
3. Freerouting pass 3 (all existing copper fixed; GND/+3V3 excluded)
4. +3V3: In3 0.3 mm tracks when vias short; GND/+5V zone-island stitches
5. DRC, plots, layout-notes
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import time
from collections import Counter, defaultdict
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
WORK = Path("/tmp/sdr-freeroute-pass3")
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
# Keepout inset so can wall pads stay stitchable on In2 outside keepout if needed
CAN_KEEPOUT_INSET = 0.8
VIA_DRILL = 0.20
VIA_SIZE = 0.45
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

# TX pi-pad next to R17 in SH3
PLACE = {
    "R15": (99.20, 105.70, 0.0),  # south of U12 CLK_OUT at y≈104.93
    "R11": (98.70, 107.10, 0.0),
    "R13": (107.20, 106.68, 0.0),  # next to C35
}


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


def fp_by_ref(board, ref):
    for fp in board.GetFootprints():
        if fp.GetReference() == ref:
            return fp
    raise KeyError(ref)


def pad_xy(board, ref, num):
    fp = fp_by_ref(board, ref)
    for p in fp.Pads():
        if p.GetNumber() == str(num):
            return to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
    raise KeyError((ref, num))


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


def delete_tracks_on_net_near(board, net, x, y, rad=3.0):
    n = 0
    for t in list(board.GetTracks()):
        if t.GetNetname() != net:
            continue
        if t.Type() == pcbnew.PCB_VIA_T:
            vx, vy = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
            if hypot(x, y, vx, vy) < rad:
                board.Delete(t)
                n += 1
            continue
        a, e = t.GetStart(), t.GetEnd()
        pts = [
            (to_mm(a.x), to_mm(a.y)),
            (to_mm(e.x), to_mm(e.y)),
            ((to_mm(a.x) + to_mm(e.x)) / 2, (to_mm(a.y) + to_mm(e.y)) / 2),
        ]
        if any(hypot(x, y, px, py) < rad for px, py in pts):
            # only delete if outside SH3 (old exterior stubs)
            mid = pts[2]
            if not (abs(mid[0] - CANS["SH3"][0]) <= HALF and abs(mid[1] - CANS["SH3"][1]) <= HALF):
                board.Delete(t)
                n += 1
    return n


def place_pi_pad(board):
    """Move R15/R11/R13 into SH3 next to R17; route RF_OUT and Net-(R11-Pad2)."""
    meta = {}
    for ref, (x, y, ang) in PLACE.items():
        fp = fp_by_ref(board, ref)
        old = (to_mm(fp.GetPosition().x), to_mm(fp.GetPosition().y), fp.GetOrientationDegrees())
        fp.SetPosition(V(x, y))
        fp.SetOrientation(pcbnew.EDA_ANGLE(ang, pcbnew.DEGREES_T))
        meta[ref] = {"from": old, "to": (x, y, ang)}
        log(f"move {ref} {old} -> {(x, y, ang)}")

    # Clear old exterior stubs for these nets near former positions
    for ox, oy in [(141.0, 34.0), (141.0, 31.5), (146.0, 31.5)]:
        delete_tracks_on_net_near(board, "RF_OUT", ox, oy, rad=4.0)
        delete_tracks_on_net_near(board, "Net-(R11-Pad2)", ox, oy, rad=4.0)
        delete_tracks_on_net_near(board, "Net-(C35-Pad1)", ox, oy, rad=2.5)

    fcu = board.GetLayerID("F.Cu")
    in3 = board.GetLayerID("In3.Cu")

    r15_1 = pad_xy(board, "R15", 1)  # Net-(R11-Pad2)
    r15_2 = pad_xy(board, "R15", 2)  # RF_OUT
    r11_1 = pad_xy(board, "R11", 1)  # GND
    r11_2 = pad_xy(board, "R11", 2)  # Net-(R11-Pad2)
    r13_1 = pad_xy(board, "R13", 1)  # Net-(R11-Pad2)
    r13_2 = pad_xy(board, "R13", 2)  # Net-(C35-Pad1)
    r17_1 = pad_xy(board, "R17", 1)  # RF_OUT
    c35_1 = pad_xy(board, "C35", 1)

    meta["pads"] = {
        "R15.1": r15_1,
        "R15.2": r15_2,
        "R11.1": r11_1,
        "R11.2": r11_2,
        "R13.1": r13_1,
        "R13.2": r13_2,
        "R17.1": r17_1,
        "C35.1": c35_1,
    }

    # RF_OUT: R17.1 <-> R15.2 (R17 already tied to U12 via In3)
    add_track(board, "RF_OUT", fcu, r17_1[0], r17_1[1], r15_2[0], r15_2[1], 0.25)

    # Net-(R11-Pad2): R15.1 <-> R11.2 local, then corridor to R13.1
    add_track(board, "Net-(R11-Pad2)", fcu, r15_1[0], r15_1[1], r11_2[0], r11_2[1], 0.25)
    # F.Cu dogleg east along y=106.55 then to R13
    mid_x = 103.5
    add_track(board, "Net-(R11-Pad2)", fcu, r11_2[0], r11_2[1], mid_x, r11_2[1], 0.25)
    add_track(board, "Net-(R11-Pad2)", fcu, mid_x, r11_2[1], mid_x, r13_1[1], 0.25)
    add_track(board, "Net-(R11-Pad2)", fcu, mid_x, r13_1[1], r13_1[0], r13_1[1], 0.25)

    # R13.2 -> C35.1 (Net-(C35-Pad1))
    add_track(board, "Net-(C35-Pad1)", fcu, r13_2[0], r13_2[1], c35_1[0], c35_1[1], 0.25)

    # R11.1 GND via to plane
    add_via(board, "GND", r11_1[0], r11_1[1])
    meta["routed"] = ["RF_OUT R17.1-R15.2", "Net-(R11-Pad2) R15-R11-R13", "Net-(C35-Pad1) R13-C35", "GND via@R11.1"]
    return meta


def add_in2_can_keepouts(board):
    """Track keepouts on In2 inside each can (freerouting must not route In2 in-can)."""
    in2 = board.GetLayerID("In2.Cu")
    # Remove prior pass3 keepouts if re-run
    for z in list(board.Zones()):
        if z.GetIsRuleArea() and (z.GetZoneName() or "").startswith("IN2_CAN_TRACK_KEEPOUT_"):
            board.Remove(z)
    added = []
    for name, (cx, cy) in CANS.items():
        h = HALF - CAN_KEEPOUT_INSET
        pts = [
            (cx - h, cy - h),
            (cx + h, cy - h),
            (cx + h, cy + h),
            (cx - h, cy + h),
        ]
        z = pcbnew.ZONE(board)
        z.SetIsRuleArea(True)
        z.SetDoNotAllowTracks(True)
        z.SetDoNotAllowVias(False)
        z.SetDoNotAllowPads(False)
        z.SetDoNotAllowFootprints(False)
        try:
            z.SetDoNotAllowCopperPour(False)
        except Exception:
            pass
        z.SetLayer(in2)
        z.SetZoneName(f"IN2_CAN_TRACK_KEEPOUT_{name}")
        chain = pcbnew.SHAPE_LINE_CHAIN()
        for x, y in pts:
            chain.Append(V(x, y))
        chain.SetClosed(True)
        z.AddPolygon(chain)
        board.Add(z)
        added.append(z.GetZoneName())
        log(f"keepout {z.GetZoneName()} In2 tracks=not_allowed bbox half={h:.3f}")
    return added


def ensure_in1_keepouts_block_tracks(board):
    """In1 RF pour keepouts currently allow tracks — set not_allowed so DSN exports them."""
    in1 = board.GetLayerID("In1.Cu")
    n = 0
    for z in board.Zones():
        if not z.GetIsRuleArea():
            continue
        try:
            layers = list(z.GetLayerSet().Seq())
        except Exception:
            layers = [z.GetLayer()]
        if in1 not in layers:
            continue
        # Only convert pour-only RF cutouts (tracks currently allowed)
        if z.GetDoNotAllowTracks():
            continue
        # Identify pour keepouts
        try:
            pour_blocked = z.GetDoNotAllowCopperPour()
        except Exception:
            pour_blocked = True
        if not pour_blocked:
            continue
        z.SetDoNotAllowTracks(True)
        if not (z.GetZoneName() or ""):
            z.SetZoneName(f"IN1_RF_KEEPOUT_{n}")
        n += 1
    log(f"In1 RF keepouts now tracks=not_allowed: {n}")
    return n


def lock_everything(b):
    n_tr = n_via = n_zone = 0
    for t in b.GetTracks():
        t.SetLocked(True)
        if t.Type() == pcbnew.PCB_VIA_T:
            n_via += 1
        else:
            n_tr += 1
    for z in b.Zones():
        z.SetLocked(True)
        n_zone += 1
    log(f"locked tracks={n_tr} vias={n_via} zones={n_zone}")
    return {"tracks": n_tr, "vias": n_via, "zones": n_zone}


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
    text2, nfix = re.subn(r"\(type route\)", "(type fix)", text)
    text = text2
    log(f"DSN: forced type fix replacements={nfix}")
    dsn_path.write_text(text)


def analyze_dsn_keepouts(dsn_path: Path) -> dict:
    text = dsn_path.read_text(errors="replace")
    # Specctra keepouts: (keepout ... (layer ...) (polygon|rect|path|circle ...))
    keepouts = []
    i = 0
    while True:
        j = text.find("(keepout", i)
        if j < 0:
            break
        # crude end
        depth = 0
        k = j
        while k < len(text):
            if text[k] == "(":
                depth += 1
            elif text[k] == ")":
                depth -= 1
                if depth == 0:
                    k += 1
                    break
            k += 1
        block = text[j:k]
        lay = re.search(r"\b(F\.Cu|In1\.Cu|In2\.Cu|In3\.Cu|In4\.Cu|B\.Cu)\b", block)
        kind = "polygon" if "polygon" in block else (
            "rect" if "rect" in block else ("circle" if "circle" in block else "other")
        )
        keepouts.append({"layer": lay.group(1) if lay else "?", "kind": kind, "len": len(block)})
        i = k
    by = Counter((k["layer"], k["kind"]) for k in keepouts)
    # Also check for can keepout names embedded (KiCad sometimes puts name)
    in2_can = len(re.findall(r"IN2_CAN_TRACK_KEEPOUT", text))
    in1_rf = len(re.findall(r"IN1_RF_KEEPOUT", text))
    report = {
        "total_keepouts": len(keepouts),
        "by_layer_kind": {f"{a}/{b}": c for (a, b), c in by.items()},
        "named_IN2_CAN": in2_can,
        "named_IN1_RF": in1_rf,
        "in2_keepouts": sum(1 for k in keepouts if k["layer"] == "In2.Cu"),
        "in1_keepouts": sum(1 for k in keepouts if k["layer"] == "In1.Cu"),
    }
    log("DSN keepouts:", report)
    return report


def inject_dsn_keepouts(dsn_path: Path, board) -> dict:
    """KiCad Specctra export omits zone rule-areas — inject In2 can + In1 RF polygons."""
    SCALE = 1000.0  # mm -> DSN units (matches KiCad um/10 export coords)

    def poly_keepout(layer, pts, name=""):
        coords = " ".join(f"{int(round(x * SCALE))} {int(round(-y * SCALE))}" for x, y in pts)
        nm = f'"{name}"' if name else '""'
        return f"    (keepout {nm} (polygon {layer} 0  {coords}))\n"

    blocks = []
    h = HALF - CAN_KEEPOUT_INSET
    for name, (cx, cy) in CANS.items():
        pts = [
            (cx - h, cy - h),
            (cx + h, cy - h),
            (cx + h, cy + h),
            (cx - h, cy + h),
            (cx - h, cy - h),
        ]
        blocks.append(poly_keepout("In2.Cu", pts, f"IN2_CAN_TRACK_KEEPOUT_{name}"))

    in1 = board.GetLayerID("In1.Cu")
    n_in1 = 0
    for z in board.Zones():
        if not z.GetIsRuleArea() or not z.GetDoNotAllowTracks():
            continue
        try:
            layers = list(z.GetLayerSet().Seq())
        except Exception:
            continue
        if in1 not in layers:
            continue
        outline = z.Outline()
        if outline is None:
            continue
        for oi in range(outline.OutlineCount()):
            chain = outline.Outline(oi)
            pts = [
                (to_mm(chain.CPoint(pi).x), to_mm(chain.CPoint(pi).y))
                for pi in range(chain.PointCount())
            ]
            if len(pts) < 3:
                continue
            pts.append(pts[0])
            nm = z.GetZoneName() or f"IN1_RF_KEEPOUT_{n_in1}"
            blocks.append(poly_keepout("In1.Cu", pts, nm))
            n_in1 += 1

    text = dsn_path.read_text(errors="replace")
    # drop prior injected copies
    text = re.sub(
        r'    \(keepout "IN2_CAN_TRACK_KEEPOUT_[^"]+" \(polygon In2\.Cu 0  [^)]+\)\)\n',
        "",
        text,
    )
    text = re.sub(
        r'    \(keepout "IN1_RF_KEEPOUT_[^"]*" \(polygon In1\.Cu 0  [^)]+\)\)\n',
        "",
        text,
    )
    idx = text.find("  (placement")
    if idx < 0:
        raise RuntimeError("DSN has no (placement) to inject keepouts before")
    dsn_path.write_text(text[:idx] + "".join(blocks) + text[idx:])
    report = {"in2_cans": 4, "in1_rf": n_in1, "total_injected": len(blocks)}
    log("DSN injected keepouts", report)
    return report


def export_dsn(b) -> Path:
    dsn = WORK / "board.dsn"
    if dsn.exists():
        dsn.unlink()
    ok = pcbnew.ExportSpecctraDSN(b, str(dsn))
    log(f"ExportSpecctraDSN ok={ok} size={dsn.stat().st_size if dsn.exists() else 0}")
    if not ok or not dsn.exists():
        raise RuntimeError("DSN export failed")
    txt = dsn.read_text(errors="replace")
    txt = re.sub("[ΩµΦ]", "", txt)
    dsn.write_text(txt)
    strip_power_nets_from_dsn(dsn)
    inject_dsn_keepouts(dsn, b)
    return dsn


def run_freerouting(dsn: Path, ses: Path, mp: int = 30) -> dict:
    if not JAVA.exists():
        return {"ok": False, "reason": f"Java25 missing at {JAVA}"}
    if not FR_JAR.exists():
        return {"ok": False, "reason": f"jar missing at {FR_JAR}"}
    if ses.exists():
        ses.unlink()
    log_path = WORK / "freeroute_pass3.log"
    pid_path = WORK / "freeroute.pid"
    cmd = (
        f"cd {WORK} && setsid nohup {JAVA} -Djava.awt.headless=true -Xmx6g -jar {FR_JAR} "
        f"-de {dsn} -do {ses} -mp {mp} "
        f"> {log_path} 2>&1 < /dev/null & echo $!"
    )
    log("starting Freerouting:", cmd)
    t0 = time.time()
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    pid = (r.stdout or "").strip().splitlines()[-1] if r.stdout else ""
    if not pid.isdigit():
        return {"ok": False, "reason": f"nohup pid fail: {r.stdout!r} {r.stderr!r}"}
    pid_path.write_text(pid + "\n")
    log(f"Freerouting pid={pid}; polling until exit")
    while Path(f"/proc/{pid}").exists():
        elapsed = time.time() - t0
        if int(elapsed) % 60 < 6:
            log(
                f"  ... t={elapsed:.0f}s ses_size="
                f"{ses.stat().st_size if ses.exists() else 0}"
            )
        time.sleep(5)
    elapsed = time.time() - t0
    for _ in range(40):
        if ses.exists() and ses.stat().st_size > 100:
            break
        time.sleep(0.5)
    ok = ses.exists() and ses.stat().st_size > 100
    return {
        "ok": ok,
        "pid": pid,
        "elapsed_s": round(elapsed, 1),
        "ses_size": ses.stat().st_size if ses.exists() else 0,
        "log": str(log_path),
    }


def parse_runtime_from_log() -> float | None:
    log_path = WORK / "freeroute_pass3.log"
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
            wires, vias = [], []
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
                            vias.append(
                                (abs(int(vm.group(1))) / SES_SCALE, abs(int(vm.group(2))) / SES_SCALE)
                            )
                    else:
                        pm = re.search(r"\(path\s+(\S+)\s+(\d+)\s+([\d\s.\-]+)\)", item)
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


def merge_net_copper(board, net, copper, allowed_layers, tag_new=None):
    added_w = added_v = skipped = 0
    for layer_name, w, pts in copper["wires"]:
        if layer_name not in allowed_layers:
            skipped += 1
            continue
        lid = board.GetLayerID(layer_name)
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


def unconnected_one_liners(drc_json, limit=120):
    lines = []
    for u in drc_json.get("unconnected_items", []):
        items = u.get("items") or []
        nets, descs = [], []
        for it in items:
            d = it.get("description", "")
            descs.append(d)
            m = re.search(r"\[([^\]]+)\]", d)
            if m:
                nets.append(m.group(1))
        net = "/".join(dict.fromkeys(nets)) or "UNKNOWN"
        lines.append(f"{net}: {' | '.join(descs[:2])}")
        if len(lines) >= limit:
            break
    return lines


def merge_ses_pass(ses_path: Path, unc0: int):
    ses_text = ses_path.read_text(errors="replace")
    copper = parse_ses_new_copper(ses_text)
    log(f"SES nets with new copper: {len(copper)}")
    skip = set(POWER_EXCLUDE) | {"+5V", "+12V_PA"}
    candidates = sorted(n for n in copper if n not in skip and not is_rf_net(n))
    d0, _ = drc("merge_base", refill=False)
    by0 = unconnected_by_net(d0)
    candidates.sort(key=lambda n: (-by0.get(n, 0), n))
    log(f"merge candidates: {len(candidates)}")

    kept, rejected = [], []
    short_fix = {"removed_items": 0, "nets_partial": [], "nets_full_reject": []}
    unc = unc0
    for net in candidates:
        snap_save()
        b = LoadBoard()
        new_ids = set()
        aw, av, sk = merge_net_copper(b, net, copper[net], ALLOWED_LAYERS, tag_new=new_ids)
        if aw == 0 and av == 0:
            log(f"  SKIP {net!r}")
            rejected.append(net)
            snap_restore()
            continue
        save(b)
        d, c = drc(f"merge_{len(kept)}", refill=True)
        if c["shorting_items"] == 0 and c["tracks_crossing"] == 0 and c["unconnected_items"] <= unc:
            log(f"  KEEP {net!r} +w={aw} +v={av} unc {unc}->{c['unconnected_items']}")
            kept.append(net)
            unc = c["unconnected_items"]
            snap_save()
            continue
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
                    log(f"  PARTIAL KEEP {net!r} removed {nrem}")
                    kept.append(net)
                    short_fix["nets_partial"].append(net)
                    unc = c2["unconnected_items"]
                    snap_save()
                    continue
        log(
            f"  REJECT {net!r} +w={aw} +v={av} shorts={c['shorting_items']} "
            f"cross={c['tracks_crossing']} unc={c['unconnected_items']}"
        )
        rejected.append(net)
        snap_restore()
    return kept, rejected, short_fix, unc


def zone_bboxes(board, net, layer_id):
    out = []
    for z in board.Zones():
        if z.GetIsRuleArea() or z.GetNetname() != net:
            continue
        try:
            layers = list(z.GetLayerSet().Seq())
        except Exception:
            layers = [z.GetLayer()]
        if layer_id not in layers:
            continue
        bb = z.GetBoundingBox()
        out.append(
            (
                z,
                to_mm(bb.GetLeft()),
                to_mm(bb.GetTop()),
                to_mm(bb.GetRight()),
                to_mm(bb.GetBottom()),
                to_mm(bb.GetCenter().x),
                to_mm(bb.GetCenter().y),
            )
        )
    return out


def add_3v3_in3_tracks(max_n=30):
    """When via shorts: 0.3 mm In3 track from +3V3 zone toward pad."""
    added = 0
    in3 = None
    d0, c0 = drc("p3v3_base", refill=True)
    unc0 = c0["unconnected_items"]
    if c0["shorting_items"] or c0["tracks_crossing"]:
        return added

    b = LoadBoard()
    in3 = b.GetLayerID("In3.Cu")
    fcu = b.GetLayerID("F.Cu")
    zones = zone_bboxes(b, "+3V3", in3)
    if not zones:
        log("+3V3: no In3 zones")
        return 0

    pads = []
    for fp in b.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname() != "+3V3":
                continue
            x, y = to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
            # skip if already has nearby via
            near = any(
                t.Type() == pcbnew.PCB_VIA_T
                and t.GetNetname() == "+3V3"
                and hypot(x, y, to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)) < 0.55
                for t in b.GetTracks()
            )
            if near:
                continue
            pads.append((x, y, fp.GetReference(), p.GetNumber()))

    for x, y, ref, pn in pads:
        if added >= max_n:
            break
        # pick nearest zone centre
        zones_sorted = sorted(zones, key=lambda z: hypot(x, y, z[5], z[6]))
        zx0, zy0, zx1, zy1 = zones_sorted[0][1], zones_sorted[0][2], zones_sorted[0][3], zones_sorted[0][4]
        # clamp target to zone bbox edge toward pad
        tx = min(max(x, zx0 + 0.2), zx1 - 0.2)
        ty = min(max(y, zy0 + 0.2), zy1 - 0.2)
        snap_save()
        b = LoadBoard()
        in3 = b.GetLayerID("In3.Cu")
        fcu = b.GetLayerID("F.Cu")
        # via at pad + short In3 to zone point; if via shorts, try In3-only from nearby via
        # Prefer: F stub if needed is 0 — place via at pad then In3 track; if shorts, remove via and
        # place track from nearest existing +3V3 via on In3.
        add_via(b, "+3V3", x, y)
        add_track(b, "+3V3", in3, x, y, tx, ty, 0.30)
        save(b)
        d, c = drc(f"p3v3_via_{added}", refill=True)
        if c["shorting_items"] == 0 and c["tracks_crossing"] == 0 and c["unconnected_items"] <= unc0:
            added += 1
            unc0 = c["unconnected_items"]
            log(f"  +3V3 via+In3 {ref}.{pn} -> ({tx:.2f},{ty:.2f}) unc={unc0}")
            snap_save()
            continue
        snap_restore()
        # In3-only from nearest +3V3 via
        b = LoadBoard()
        in3 = b.GetLayerID("In3.Cu")
        vias = [
            (to_mm(t.GetPosition().x), to_mm(t.GetPosition().y))
            for t in b.GetTracks()
            if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == "+3V3"
        ]
        if not vias:
            log(f"  +3V3 skip {ref}.{pn} — no via target")
            continue
        vx, vy = min(vias, key=lambda p: hypot(x, y, p[0], p[1]))
        # track on In3 between via and zone; plus F stub pad->via only if via close
        snap_save()
        b = LoadBoard()
        in3 = b.GetLayerID("In3.Cu")
        fcu = b.GetLayerID("F.Cu")
        if hypot(x, y, vx, vy) < 2.5:
            add_track(b, "+3V3", fcu, x, y, vx, vy, 0.25)
        add_track(b, "+3V3", in3, vx, vy, tx, ty, 0.30)
        save(b)
        d, c = drc(f"p3v3_trk_{added}", refill=True)
        if c["shorting_items"] == 0 and c["tracks_crossing"] == 0 and c["unconnected_items"] <= unc0:
            added += 1
            unc0 = c["unconnected_items"]
            log(f"  +3V3 In3-track {ref}.{pn} via=({vx:.2f},{vy:.2f}) unc={unc0}")
            snap_save()
        else:
            log(f"  +3V3 drop {ref}.{pn}")
            snap_restore()
    return added


def stitch_zone_islands(net: str, max_n=25):
    """Stitch zone fragments of net to nearest via / other zone with vias."""
    added = 0
    d0, c0 = drc(f"stitch_{net}_base", refill=True)
    unc0 = c0["unconnected_items"]
    if c0["shorting_items"] or c0["tracks_crossing"]:
        return added

    b = LoadBoard()
    # Prefer F.Cu / In1 / In3 depending on net
    layer_prefs = {
        "GND": ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"],
        "+5V": ["In3.Cu", "F.Cu"],
    }
    cands = []
    for lname in layer_prefs.get(net, ["F.Cu"]):
        lid = b.GetLayerID(lname)
        for z, x0, y0, x1, y1, cx, cy in zone_bboxes(b, net, lid):
            # candidate stitch point = zone centre
            cands.append((cx, cy, lname, x1 - x0, y1 - y0))
    # Prefer smaller fragments first (likely islands)
    cands.sort(key=lambda t: t[3] * t[4])

    for cx, cy, lname, w, h in cands:
        if added >= max_n:
            break
        # skip huge board planes
        if w * h > 2000:
            continue
        # already have via nearby?
        b = LoadBoard()
        near = any(
            t.Type() == pcbnew.PCB_VIA_T
            and t.GetNetname() == net
            and hypot(cx, cy, to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)) < 1.2
            for t in b.GetTracks()
        )
        if near:
            continue
        snap_save()
        b = LoadBoard()
        add_via(b, net, cx, cy)
        save(b)
        d, c = drc(f"stitch_{net}_{added}", refill=True)
        if c["shorting_items"] == 0 and c["tracks_crossing"] == 0 and c["unconnected_items"] <= unc0:
            added += 1
            unc0 = c["unconnected_items"]
            log(f"  stitch via {net} @({cx:.2f},{cy:.2f}) on {lname} unc={unc0}")
            snap_save()
        else:
            snap_restore()
    return added


def plot_cans():
    from PIL import Image, ImageDraw

    board = LoadBoard()
    ncs = board.GetNetClasses()
    for n in ("Net-(C29-Pad2)", "Net-(C31-Pad2)", "VHF{slash}UHF-OUT", "UHF", "VHF", "RF_OUT", "Net-(R11-Pad2)"):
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


def update_notes(c0, cf, fr, lock_counts, keepout_dsn, place_meta, kept, rejected, short_fix, pwr, by, ones, plots):
    marker = "## Freerouting pass 3 (from `12cd0be`)"
    lines = [
        "",
        marker,
        "",
        "TX pi-pad (R15/R11/R13) moved into **SH3** next to R17; In2 track keepouts in all",
        "four cans so Freerouting respects “In2 outside cans only”; In1 RF keepouts set to",
        "tracks=not_allowed so they export into the DSN. Pass 3 autoroute on remaining",
        "non-GND/+3V3 nets; +3V3 In3 0.3 mm fallback; GND/+5V island stitches.",
        "",
        "### Placement / RF_OUT",
        "",
        f"- R15 → `{PLACE['R15']}`; R11 → `{PLACE['R11']}`; R13 → `{PLACE['R13']}`",
        f"- Routed: {place_meta.get('routed')}",
        "",
        "### Keepouts / DSN",
        "",
        f"- In2 can track keepouts: SH1–SH4 (inset {CAN_KEEPOUT_INSET} mm)",
        f"- DSN keepout report: {keepout_dsn}",
        "",
        "### Freerouting",
        "",
        f"- Runtime: **{fr.get('elapsed_s', '?')} s**",
        f"- SES size: {fr.get('ses_size', 0)}",
        f"- Locked: {lock_counts}",
        f"- Nets kept: **{len(kept)}** — " + ", ".join(f"`{n}`" for n in kept[:40]),
        f"- Rejected: **{len(rejected)}**",
        f"- Shorts fixed: {short_fix}",
        "",
        f"### Power: {pwr}",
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
        "Script: `PCB/sdr-repeater/scripts/fix_freeroute_pass3_v1.py`.",
        "Plots: " + ", ".join(f"`{Path(p).relative_to(REPO)}`" for p in plots) + ".",
        "",
    ]
    text = NOTES.read_text()
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))
    log("updated", NOTES)


def phase_place_keepouts():
    shutil.copy2(PRO, WORK / "pro.edited")
    snap_save()
    d0, c0 = drc("before_place", refill=True)
    log("BEFORE_PLACE", dict(c0))

    b = LoadBoard()
    place_meta = place_pi_pad(b)
    keepouts = add_in2_can_keepouts(b)
    n_in1 = ensure_in1_keepouts_block_tracks(b)
    save(b)
    d1, c1 = drc("after_place", refill=True, save_board=True)
    log("AFTER_PLACE", dict(c1))
    if c1["shorting_items"] or c1["tracks_crossing"]:
        log("placement introduced shorts — attempting local RF track trim")
        # keep placement; strip only new shorting track UUIDs if possible
        bad = short_uuids(d1)
        b = LoadBoard()
        # don't delete footprints; only tracks/vias
        nrem = remove_items_by_uuid(b, bad)
        save(b)
        d1, c1 = drc("after_place_strip", refill=True, save_board=True)
        log("AFTER_PLACE_STRIP", dict(c1), "removed", nrem)
        place_meta["short_strip"] = nrem
    place_meta["keepouts"] = keepouts
    place_meta["in1_track_block"] = n_in1
    (WORK / "place_meta.json").write_text(json.dumps(place_meta, indent=2))
    return d0, c0, d1, c1, place_meta


def main():
    import sys

    merge_only = "--merge-only" in sys.argv
    place_only = "--place-only" in sys.argv

    shutil.copy2(PRO, WORK / "pro.edited")

    if not merge_only:
        d0, c0, d1, c1, place_meta = phase_place_keepouts()
        if place_only:
            plots = plot_cans()
            (WORK / "summary_place.json").write_text(
                json.dumps({"before": dict(c0), "after_place": dict(c1), "place": place_meta, "plots": plots}, indent=2)
            )
            return
    else:
        place_meta = json.loads((WORK / "place_meta.json").read_text()) if (WORK / "place_meta.json").exists() else {}
        d0, c0 = drc("before_merge", refill=True)

    # Ensure unlocked baseline for freeroute lock/export
    b = LoadBoard()
    for t in b.GetTracks():
        t.SetLocked(False)
    for z in b.Zones():
        z.SetLocked(False)

    lock_counts = lock_everything(b)
    dsn = export_dsn(b)
    # unlock board file for later merge (locks only needed for DSN type fix)
    for t in b.GetTracks():
        t.SetLocked(False)
    for z in b.Zones():
        z.SetLocked(False)
    save(b)
    shutil.copy2(dsn, WORK / "board_locked.dsn")
    keepout_dsn = analyze_dsn_keepouts(dsn)
    (WORK / "dsn_keepouts.json").write_text(json.dumps(keepout_dsn, indent=2))
    shutil.copy2(PCB, WORK / "pre_merge.kicad_pcb")
    shutil.copy2(PRO, WORK / "pre_merge.kicad_pro")
    snap_save()

    ses = WORK / "board.ses"
    if merge_only and ses.exists() and ses.stat().st_size > 100:
        rt = parse_runtime_from_log()
        fr = {
            "ok": True,
            "elapsed_s": round(rt, 1) if rt else None,
            "ses_size": ses.stat().st_size,
            "reused": True,
        }
    else:
        fr = run_freerouting(dsn, ses, mp=30)
        if fr.get("elapsed_s") and parse_runtime_from_log():
            fr["elapsed_s"] = round(parse_runtime_from_log(), 1)

    log("FREEROUTE", fr)
    if not fr.get("ok"):
        plots = plot_cans()
        df, cf = drc("final_no_ses", refill=True, save_board=True)
        by = unconnected_by_net(df)
        ones = unconnected_one_liners(df)
        update_notes(c0, cf, fr, lock_counts, keepout_dsn, place_meta, [], [], {}, {}, by, ones, plots)
        raise SystemExit(4)

    shutil.copy2(WORK / "pre_merge.kicad_pcb", PCB)
    if (WORK / "pre_merge.kicad_pro").exists():
        shutil.copy2(WORK / "pre_merge.kicad_pro", PRO)
    snap_save()

    # baseline unc after place
    d_base, c_base = drc("pre_merge_drc", refill=True)
    kept, rejected, short_fix, unc = merge_ses_pass(ses, c_base["unconnected_items"])
    log("MERGE", len(kept), rejected[:10], short_fix)

    d1, c1 = drc("after_merge", refill=True)
    if c1["shorting_items"] or c1["tracks_crossing"]:
        b = LoadBoard()
        nrem = remove_items_by_uuid(b, short_uuids(d1))
        save(b)
        short_fix["final_strip"] = nrem
        d1, c1 = drc("after_merge_strip", refill=True)
        if c1["shorting_items"] or c1["tracks_crossing"]:
            shutil.copy2(WORK / "pre_merge.kicad_pcb", PCB)
            kept, rejected = [], rejected + kept
            short_fix["reverted"] = True

    snap_save()
    n3v3 = add_3v3_in3_tracks(max_n=25)
    n_gnd = stitch_zone_islands("GND", max_n=20)
    n_5v = stitch_zone_islands("+5V", max_n=15)
    pwr = {"+3V3_in3": n3v3, "GND_stitch": n_gnd, "+5V_stitch": n_5v}

    df, cf = drc("final", refill=True, save_board=True)
    log("FINAL", dict(cf))
    if cf["shorting_items"] or cf["tracks_crossing"]:
        snap_restore()
        df, cf = drc("final2", refill=True, save_board=True)

    pro_restore()
    by = unconnected_by_net(df)
    ones = unconnected_one_liners(df)
    plots = plot_cans()
    update_notes(c0, cf, fr, lock_counts, keepout_dsn, place_meta, kept, rejected, short_fix, pwr, by, ones, plots)
    summary = {
        "before": dict(c0),
        "final": dict(cf),
        "freeroute": fr,
        "kept_nets": kept,
        "rejected": rejected,
        "short_fix": short_fix,
        "power": pwr,
        "keepout_dsn": keepout_dsn,
        "place": place_meta,
        "unconnected": dict(by),
        "unconnected_oneliners": ones,
        "plots": plots,
    }
    (WORK / "summary.json").write_text(json.dumps(summary, indent=2))
    (WORK / "unconnected_oneliners.txt").write_text("\n".join(ones) + "\n")
    log("done unc", c0["unconnected_items"], "->", cf["unconnected_items"], "kept", len(kept))
    if cf["shorting_items"] or cf["tracks_crossing"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
