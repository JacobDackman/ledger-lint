"""Screen-record LibreOffice Calc opening a Ledger Lint workbook, on a virtual display (Xvfb), driven over UNO.

The workbook is opened from a throwaway copy and closed without saving. The script may widen columns to fit their text (as a person would
when reading); cell contents are untouched. Run with the system python3 (it has the `uno` module).

    python3 lo_record.py workbook.xlsx out.mp4 actions.json stills_dir
actions.json: [{"sheet": "Ledger", "wait": 2},
               {"sheet": "Audit trail", "fit": true, "select": "A1", "wait": 1},
               {"select": "F17", "wait": 2.5, "still": "audit-trail-F17.png"}, ...]
"""
import json, os, shutil, subprocess, sys, tempfile, time

import uno
from com.sun.star.beans import PropertyValue

W, H, DISPLAY, PORT = 1280, 800, ":77", 2002
XCU = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="ShowTipOfTheDay" oor:op="fuse"><value>false</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="FirstRun" oor:op="fuse"><value>false</value></prop></item>
<item oor:path="/org.openoffice.Setup/Office"><prop oor:name="ooSetupInstCompleted" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Setup/Product"><prop oor:name="ooSetupLastVersion" oor:op="fuse"><value>24.2</value></prop></item>
<item oor:path="/org.openoffice.Office.UI.ToolbarMode"><prop oor:name="ActiveCalc" oor:op="fuse"><value>Default</value></prop></item>
</oor:items>
"""


def connect(timeout=60):
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
    t = time.time()
    while True:
        try:
            return resolver.resolve(f"uno:socket,host=localhost,port={PORT};urp;StarOffice.ComponentContext")
        except Exception:
            if time.time() - t > timeout:
                raise
            time.sleep(0.5)


def main(xlsx, out_mp4, actions_path, stills_dir):
    actions = json.load(open(actions_path))
    os.makedirs(stills_dir, exist_ok=True)
    tmp = tempfile.mkdtemp()
    copy = os.path.join(tmp, os.path.basename(xlsx))
    shutil.copy(xlsx, copy)
    prof = os.path.join(tmp, "profile")
    os.makedirs(os.path.join(prof, "user"))
    open(os.path.join(prof, "user", "registrymodifications.xcu"), "w").write(XCU)
    env = dict(os.environ, DISPLAY=DISPLAY)
    xvfb = subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", f"{W}x{H}x24", "-nolisten", "tcp"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    office = subprocess.Popen(["soffice", f"-env:UserInstallation=file://{prof}", "--norestore", "--nologo",
                               "--nodefault", "--nolockcheck", f"--accept=socket,host=localhost,port={PORT};urp;"],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rec = None
    try:
        ctx = connect()
        smgr = ctx.ServiceManager
        desktop = smgr.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
        disp = smgr.createInstanceWithContext("com.sun.star.frame.DispatchHelper", ctx)
        doc = desktop.loadComponentFromURL(uno.systemPathToFileUrl(copy), "_blank", 0,
                                           (PropertyValue("ReadOnly", 0, False, 0),))
        ctrl = doc.getCurrentController()
        frame = ctrl.getFrame()
        frame.getContainerWindow().setPosSize(0, 0, W, H, 15)
        time.sleep(2.5)
        rec = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "x11grab", "-framerate", "12",
                                "-video_size", f"{W}x{H}", "-i", f"{DISPLAY}.0", "-c:v", "libx264", "-crf", "18",
                                "-pix_fmt", "yuv420p", out_mp4], stdin=subprocess.PIPE, env=env)
        time.sleep(0.8)
        for a in actions:
            if "sheet" in a:
                sh = doc.getSheets().getByName(a["sheet"])
                ctrl.setActiveSheet(sh)
            sh = ctrl.getActiveSheet()
            if a.get("fit"):
                cols = sh.getColumns()
                for c in range(a.get("fit_cols", 12)):
                    col = cols.getByIndex(c)
                    col.OptimalWidth = True
                    if a.get("max_width") and col.Width > a["max_width"]:
                        col.Width = a["max_width"]  # 1/100 mm
            for letter, width in a.get("widths", {}).items():  # set a column's width (1/100 mm) after fitting
                sh.getColumns().getByName(letter).Width = width
            if "zoom" in a:
                ctrl.ZoomValue = a["zoom"]
            if "select" in a:
                ctrl.select(sh.getCellRangeByName(a["select"]))
            if "dispatch" in a:
                disp.executeDispatch(frame, a["dispatch"], "", 0, ())
            time.sleep(a.get("wait", 1.0))
            if a.get("still"):
                subprocess.run(["import", "-display", DISPLAY, "-window", "root", os.path.join(stills_dir, a["still"])],
                               check=True)
        time.sleep(0.5)
        doc.close(True)
    finally:
        if rec:
            rec.communicate(b"q", timeout=30)
        office.terminate()
        try:
            office.wait(timeout=15)
        except subprocess.TimeoutExpired:
            office.kill()
        xvfb.terminate()
        shutil.rmtree(tmp, ignore_errors=True)
    print(out_mp4, os.path.getsize(out_mp4) // 1024, "KB")


if __name__ == "__main__":
    main(*sys.argv[1:5])
