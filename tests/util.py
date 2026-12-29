"""Test utilities for cellblock: a minimal OOXML workbook builder (stdlib
only) and a CLI runner. Tests stay hermetic - fixtures are written into
temp directories, and no fixture ever carries a real credential."""

import os
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(ROOT, "cellblock.py")
sys.path.insert(0, ROOT)

NS_MAIN = ("http://schemas.openxmlformats.org/"
           "spreadsheetml/2006/main")
NS_R = ("http://schemas.openxmlformats.org/"
        "officeDocument/2006/relationships")
NS_REL = ("http://schemas.openxmlformats.org/"
          "package/2006/relationships")
NS_CP = ("http://schemas.openxmlformats.org/"
         "package/2006/relationships/metadata/core-properties")
NS_DC = "http://purl.org/dc/elements/1.1/"
NS_DCT = "http://purl.org/dc/terms/"

XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
ZIP_TS = (2026, 1, 1, 0, 0, 0)


def esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


class MiniXlsx:
    """Build a small, engine-parseable workbook. Sheets are lists of cell
    dicts: {"r": "A1", "t": "s"|"str"|"inlineStr"|"e"|None, "s": styleIdx,
    "f": "SUM(A1:A2)", "v": "3", "is": "inline text"}."""

    def __init__(self):
        self.sheets = []          # {"name", "hidden", "rows": [cells]}
        self.sst = []
        self.fonts = []           # rgb or None per font
        self.fills = []           # (patternType, rgb or None)
        self.xfs = []             # (fontId, fillId)
        self.external_targets = []          # external link targets
        self.sheet_hyperlinks = {}           # sheet name -> [targets]
        self.docprops = {}         # creator/lastModifiedBy/modified
        self.macro = False
        self.extra_entries = []    # (name, bytes) written verbatim
        self.skip_parts = set()    # part names to omit (corruption tests)

    def sheet(self, name, rows, hidden=False, very_hidden=False):
        self.sheets.append({"name": name, "rows": rows,
                            "hidden": hidden,
                            "very_hidden": very_hidden})

    def _sheet_xml(self, rows):
        cells = []
        for c in rows:
            attrs = []
            if c.get("r") is not None:
                attrs.append(f'r="{esc(c["r"])}"')
            if c.get("t") is not None:
                attrs.append(f't="{esc(c["t"])}"')
            if c.get("s") is not None:
                attrs.append(f's="{esc(c["s"])}"')
            inner = ""
            if c.get("f") is not None:
                inner += f"<f>{esc(c["f"])}</f>"
            if c.get("v") is not None:
                inner += f"<v>{esc(c["v"])}</v>"
            if c.get("is") is not None:
                inner += f"<is><t>{esc(c["is"])}</t></is>"
            cells.append(f'<c {" ".join(attrs)}>{inner}</c>')
        return (XML_DECL +
                f'<worksheet xmlns="{NS_MAIN}">'
                f'<sheetData><row r="1">{"".join(cells)}</row></sheetData>'
                f'</worksheet>')

    def parts(self):
        parts = {}
        n = len(self.sheets)
        overrides = [f'<Override PartName="/xl/workbook.xml" ContentType='
                     f'"application/vnd.openxmlformats-officedocument.'
                     f'spreadsheetml.sheet.main+xml"/>']
        rels = []
        for i, sh in enumerate(self.sheets, 1):
            state = ""
            if sh["hidden"]:
                state = ' state="hidden"'
            if sh["very_hidden"]:
                state = ' state="veryHidden"'
            parts[f"xl/worksheets/sheet{i}.xml"] = self._sheet_xml(
                sh["rows"]).encode()
            overrides.append(
                f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                f'ContentType="application/vnd.openxmlformats-'
                f'officedocument.spreadsheetml.worksheet+xml"/>')
            rels.append(f'<Relationship Id="rId{i}" Type="{NS_R}/worksheet" '
                        f'Target="worksheets/sheet{i}.xml"/>')
        next_rid = n + 1

        if self.sst:
            items = "".join(
                f"<si><t>{esc(s)}</t></si>" for s in self.sst)
            parts["xl/sharedStrings.xml"] = (
                XML_DECL +
                f'<sst xmlns="{NS_MAIN}" count="{len(self.sst)}" '
                f'uniqueCount="{len(self.sst)}">{items}</sst>').encode()
            overrides.append(
                '<Override PartName="/xl/sharedStrings.xml" ContentType='
                '"application/vnd.openxmlformats-officedocument.'
                'spreadsheetml.sharedStrings+xml"/>')
            rels.append(f'<Relationship Id="rId{next_rid}" Type='
                        f'"{NS_R}/sharedStrings" Target="sharedStrings.xml"/>')
            next_rid += 1

        if self.xfs:
            fonts_xml = "".join(
                f'<font><color rgb="{esc(rgb)}"/></font>'
                if rgb else "<font/>"
                for rgb in self.fonts)
            fills_xml = "".join(
                f'<fill><patternFill patternType="{esc(pt)}">'
                f'<fgColor rgb="{esc(rgb)}"/></patternFill></fill>'
                if rgb else
                f'<fill><patternFill patternType="{esc(pt) or "none"}"/>'
                f'</fill>'
                for pt, rgb in self.fills)
            xfs_xml = "".join(
                f'<xf fontId="{fid}" fillId="{flid}"/>'
                for fid, flid in self.xfs)
            parts["xl/styles.xml"] = (
                XML_DECL +
                f'<styleSheet xmlns="{NS_MAIN}">'
                f'<fonts count="{len(self.fonts)}">{fonts_xml}</fonts>'
                f'<fills count="{len(self.fills)}">{fills_xml}</fills>'
                f'<cellXfs count="{len(self.xfs)}">{xfs_xml}</cellXfs>'
                f'</styleSheet>').encode()
            overrides.append(
                '<Override PartName="/xl/styles.xml" ContentType='
                '"application/vnd.openxmlformats-officedocument.'
                'spreadsheetml.styles+xml"/>')
            rels.append(f'<Relationship Id="rId{next_rid}" Type='
                        f'"{NS_R}/styles" Target="styles.xml"/>')
            next_rid += 1

        if self.external_targets:
            parts["xl/externalLinks/externalLink1.xml"] = (
                XML_DECL + f'<externalLink xmlns="{NS_MAIN}"/>').encode()
            overrides.append(
                '<Override PartName="/xl/externalLinks/externalLink1.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.'
                'spreadsheetml.externalLink+xml"/>')
            erels = "".join(
                f'<Relationship Id="rId{i}" Type="{NS_R}/externalLink" '
                f'Target="{esc(t)}" TargetMode="External"/>'
                for i, t in enumerate(self.external_targets, 1))
            parts["xl/externalLinks/_rels/externalLink1.xml.rels"] = (
                XML_DECL +
                f'<Relationships xmlns="{NS_REL}">{erels}</Relationships>'
            ).encode()
            rels.append(f'<Relationship Id="rId{next_rid}" Type='
                        f'"{NS_R}/externalLink" '
                        f'Target="externalLinks/externalLink1.xml"/>')

        for i, sh in enumerate(self.sheets, 1):
            targets = self.sheet_hyperlinks.get(sh["name"])
            if targets:
                hrels = "".join(
                    f'<Relationship Id="rId{i}" Type="{NS_R}/hyperlink" '
                    f'Target="{esc(t)}" TargetMode="External"/>'
                    for i, t in enumerate(targets, 1))
                parts[f"xl/worksheets/_rels/sheet{i}.xml.rels"] = (
                    XML_DECL +
                    f'<Relationships xmlns="{NS_REL}">{hrels}'
                    f'</Relationships>').encode()

        if self.macro:
            parts["xl/vbaProject.bin"] = b"fake-vba-binary-marker"

        if self.docprops:
            dp = self.docprops
            fields = ""
            if dp.get("creator") is not None:
                fields += f'<dc:creator>{esc(dp["creator"])}</dc:creator>'
            if dp.get("lastModifiedBy") is not None:
                fields += (f'<cp:lastModifiedBy>{esc(dp["lastModifiedBy"])}'
                           f'</cp:lastModifiedBy>')
            if dp.get("modified") is not None:
                fields += (f'<dcterms:modified xsi:type="dcterms:W3CDTF">'
                           f'{esc(dp["modified"])}</dcterms:modified>')
            parts["docProps/core.xml"] = (
                XML_DECL +
                f'<cp:coreProperties xmlns:cp="{NS_CP}" xmlns:dc="{NS_DC}" '
                f'xmlns:dcterms="{NS_DCT}" '
                f'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f'{fields}</cp:coreProperties>').encode()
            overrides.append(
                '<Override PartName="/docProps/core.xml" ContentType='
                '"application/vnd.openxmlformats-officedocument.'
                'extended-properties+xml"/>')
            parts["_rels/.rels"] = (
                XML_DECL +
                f'<Relationships xmlns="{NS_REL}">'
                f'<Relationship Id="rId1" Type="{NS_R}/officeDocument" '
                f'Target="xl/workbook.xml"/>'
                f'<Relationship Id="rId2" Type="{NS_CP}" '
                f'Target="docProps/core.xml"/></Relationships>').encode()
        else:
            parts["_rels/.rels"] = (
                XML_DECL +
                f'<Relationships xmlns="{NS_REL}">'
                f'<Relationship Id="rId1" Type="{NS_R}/officeDocument" '
                f'Target="xl/workbook.xml"/></Relationships>').encode()

        def _state(sh):
            if sh.get("very_hidden"):
                return ' state="veryHidden"'
            if sh.get("hidden"):
                return ' state="hidden"'
            return ""

        sheets_xml = "".join(
            f'<sheet name="{esc(sh["name"])}" sheetId="{i}"{_state(sh)} '
            f'r:id="rId{i}"/>'
            for i, sh in enumerate(self.sheets, 1))
        parts["xl/workbook.xml"] = (
            XML_DECL +
            f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_R}">'
            f'<sheets>{sheets_xml}</sheets></workbook>').encode()
        parts["xl/_rels/workbook.xml.rels"] = (
            XML_DECL +
            f'<Relationships xmlns="{NS_REL}">{"".join(rels)}'
            f'</Relationships>').encode()

        parts["[Content_Types].xml"] = (
            XML_DECL +
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
            'content-types">'
            '<Default Extension="rels" ContentType="application/vnd.'
            'openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            + ("" if not self.macro else
               '<Default Extension="bin" ContentType="application/vnd.'
               'openxmlformats-officedocument.spreadsheetml.sheet"/>')
            + "".join(overrides) + "</Types>").encode()

        for skip in self.skip_parts:
            parts.pop(skip, None)
        return parts

    def write(self, path):
        parts = self.parts()
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in list(parts.items()) + self.extra_entries:
                zi = zipfile.ZipInfo(name, date_time=ZIP_TS)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(zi, data)
        return path


def tmp_file(name="wb.xlsx", content=None):
    d = tempfile.mkdtemp(prefix="cellblock-t-")
    path = os.path.join(d, name)
    if content is not None:
        with open(path, "wb") as fh:
            fh.write(content)
    return path


def run_cli(*args, **kwargs):
    env = dict(os.environ)
    proc = subprocess.run(
        [sys.executable, ENGINE, *args],
        capture_output=True, text=True, env=env, **kwargs)
    return proc.returncode, proc.stdout, proc.stderr
