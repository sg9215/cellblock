#!/usr/bin/env python3
"""cellblock - pre-trial screening for untrusted spreadsheets.

A zero-dependency, offline, read-only auditor for .xlsx/.xlsm/.xltx/.xlam
workbooks. It never opens Excel, never touches the network, never executes
a formula: it reads the OOXML package as a zip of XML parts and reports
what a workbook would do *if* it were trusted.

Exit codes:
    0  audited, no findings
    1  audited, findings present
    2  refused (opaque/encrypted, not a workbook, or a budget was blown -
       fail-closed: an audit that did not happen is never reported as one)
    3  usage or write error

Every text value found inside a workbook is DATA: it is masked when
credential-shaped, escaped when rendered, and never followed as an
instruction. Formulas are reported as *shapes* (DDE pipe forms, web-call
functions, HYPERLINK concatenations), never evaluated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
import zipfile
import xml.etree.ElementTree as ET

VERSION = "1.0.0"
SKILL_NAME = "cellblock"

# ---------------------------------------------------------------------------
# Budgets (fail-closed: a violation refuses the audit rather than hanging it)
# ---------------------------------------------------------------------------

MAX_ZIP_ENTRIES = 4096          # parts in the package
MAX_TOTAL_UNCOMPRESSED = 268435456   # 256 MiB across all parts
MAX_PART_UNCOMPRESSED = 268435456    # 256 MiB for a single part
MAX_COMPRESSION_RATIO = 200     # per entry; real sheets sit far below this
MAX_CELLS = 2_000_000          # cells scanned per workbook
MAX_FORMULA_LEN = 8192          # characters in one <f>
MAX_SST_STRINGS = 1_000_000     # shared strings
MAX_FINDINGS = 200              # findings rendered (overflow is reported)

CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"   # encrypted OLE wrapper

# Credential shapes are masked in every surface (reports, logs, stdout).
SECRET_SHAPES = [
    re.compile(r"ghp_[A-Za-z0-9]{16,}"),
    re.compile(r"gho_[A-Za-z0-9]{16,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)Bearer\s+[A-Za-z0-9._-]{20,}"),
    re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}"),
]

# DDE / command-launching formula shapes (reported, never executed).
DDE_NAME = re.compile(r"(?i)\b(cmd|command|powershell|wscript|cscript|msexcel)\s*\|")
DDE_PIPE = re.compile(r"\|\s*'[^']*'\s*!")
DDE_FUNCS = re.compile(r"(?i)\b(EXEC|REGISTER(?:\.ID)?|CALL)\s*\(")
WEBCALL = re.compile(
    r"(?i)\b(WEBSERVICE|FILTERXML|RTD|IMPORTXML|IMPORTFEED|IMPORTDATA|IMPORTANGE)\s*\(")
HYPERLINK_FN = re.compile(r"(?i)\bHYPERLINK\s*\(")
EXT_INDEX = re.compile(r"\[\d+\]")          # [1]Sheet1!A1 external book ref
SECRET_URL = re.compile(
    r"(?i)[?&](token|key|api[_-]?key|pass(?:word)?|secret|sig|auth|credential)=",)
URL_IN_TEXT = re.compile(r"(?i)\bhttps?://[^\s'\"<>]+")

# Text that becomes a formula when re-exported or re-entered (CSV injection
# shape inside the workbook's own data).
SPAWN_PREFIX = ("=", "+", "-", "@")

CELL_REF = re.compile(r"^([A-Za-z]+)(\d+)$")

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}


def column_index(letters: str) -> int:
    n = 0
    for ch in letters:
        if not ("a" <= ch <= "z" or "A" <= ch <= "Z"):
            raise ValueError("bad column letter")
        n = n * 26 + (ord(ch.upper()) - 64)
    return n


# ---------------------------------------------------------------------------
# Masking: every surface that renders workbook content goes through this
# ---------------------------------------------------------------------------

def mask_text(text: str, limit: int = 160) -> str:
    """Truncate, strip control/format characters, and mask credential
    shapes (invisible-direction overrides become \\u escapes)."""
    if text is None:
        return ""
    text = str(text)
    kept = []
    for ch in text:
        cat = unicodedata.category(ch)
        if ch >= " " and ch != "\t" and not cat.startswith("C"):
            kept.append(ch)
        else:
            kept.append("\\u%04x" % ord(ch))
    text = "".join(kept)
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    for pattern in SECRET_SHAPES:
        text = pattern.sub(_masked, text)
    return text


def _masked(match: "re.Match[str]") -> str:
    digest = hashlib.sha256(match.group(0).encode("utf-8")).hexdigest()[:8]
    return f"<masked:{digest}>"


def md_escape(text: str) -> str:
    """Render untrusted text as inert Markdown data."""
    text = text.replace("\\", "\\\\").replace("|", "\\|")
    text = text.replace("[", "\\[").replace("`", "'")
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace("\n", " ")
    return text


# ---------------------------------------------------------------------------
# Finding record
# ---------------------------------------------------------------------------

class Finding:
    __slots__ = ("code", "severity", "title", "location", "evidence", "note")

    def __init__(self, code, severity, title, location, evidence, note=""):
        self.code = code
        self.severity = severity
        self.title = title
        self.location = location
        self.evidence = mask_text(evidence)
        self.note = note

    def as_dict(self):
        return {"code": self.code, "severity": self.severity,
                "title": self.title, "location": self.location,
                "evidence": self.evidence, "note": self.note}


# ---------------------------------------------------------------------------
# XML guard: workbooks never legitimately carry DTDs or entity definitions.
# Refusing them removes the XML-entity expansion class entirely.
# ---------------------------------------------------------------------------

class Refused(Exception):
    def __init__(self, reason, code):
        super().__init__(reason)
        self.reason = reason
        self.code = code


def parse_xml(name: str, data: bytes, budget: int):
    if len(data) > budget:
        raise Refused(f"part {name} exceeds the {budget}-byte XML budget", "BUDGET")
    for bad in (b"<!ENTITY", b"<!DOCTYPE", b"<!ELEMENT", b"<!ATTLIST"):
        if bad in data:
            raise Refused(f"part {name} carries DTD/entity declarations - "
                          "refused (workbooks never legitimately need them)",
                          "CB-002")
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise Refused(f"part {name} is not well-formed XML: {exc}", "CB-002") from exc


# ---------------------------------------------------------------------------
# Audit engine
# ---------------------------------------------------------------------------

class Audit:
    def __init__(self, path: str):
        self.path = path
        self.findings: list[Finding] = []
        self.refused: str | None = None
        self.refusal_code: str | None = None
        self.stats = {"sheets": 0, "visible_sheets": 0, "hidden_sheets": 0,
                      "cells_scanned": 0, "formulas": 0, "shared_strings": 0,
                      "external_links": 0, "hyperlink_rels": 0, "zip_entries": 0}
        self.provenance = {}

    # -- helpers -----------------------------------------------------------

    def add(self, code, severity, title, location, evidence, note=""):
        if len(self.findings) < MAX_FINDINGS:
            self.findings.append(
                Finding(code, severity, title, location, evidence, note))

    def refuse(self, reason, code="CB-002"):
        self.refused = reason
        self.refusal_code = code
        raise Refused(reason, code)

    # -- top level ----------------------------------------------------------

    def run(self):
        with open(self.path, "rb") as fh:
            head = fh.read(8)
        if head == CFB_MAGIC:
            self.refuse("workbook is an encrypted OLE container "
                        "(CFB magic) - its content is opaque, so an honest "
                        "audit is impossible", "CB-002")
        if not zipfile.is_zipfile(self.path):
            self.refuse("file is not a zip package - not an OOXML workbook",
                        "CB-002")
        try:
            zf = zipfile.ZipFile(self.path, "r")
        except (zipfile.BadZipFile, OSError) as exc:
            self.refuse(f"zip container failed to open: {exc}", "CB-002")
        with zf:
            self._check_zip_budget(zf)
            infos = zf.infolist()
            self._check_zip_names([i.filename for i in infos])
            parts = {info.filename: zf.read(info.filename)
                     for info in infos}
        self._dispatch(parts)

    # -- container layer ----------------------------------------------------

    def _check_zip_budget(self, zf):
        infos = zf.infolist()
        self.stats["zip_entries"] = len(infos)
        if len(infos) > MAX_ZIP_ENTRIES:
            self.refuse(f"package has {len(infos)} entries "
                        f"(budget {MAX_ZIP_ENTRIES})", "BUDGET")
        total = 0
        for info in infos:
            size = info.file_size
            total += size
            if size > MAX_PART_UNCOMPRESSED:
                self.refuse(f"part {info.filename} claims {size} bytes "
                            f"uncompressed (budget {MAX_PART_UNCOMPRESSED})",
                            "BUDGET")
            if size > 0 and info.compress_size > 0:
                ratio = size / info.compress_size
                if ratio > MAX_COMPRESSION_RATIO:
                    self.refuse(f"part {info.filename} has a {ratio:.0f}:1 "
                                f"compression ratio (budget "
                                f"{MAX_COMPRESSION_RATIO}:1) - bomb-shaped",
                                "BUDGET")
        if total > MAX_TOTAL_UNCOMPRESSED:
            self.refuse(f"package claims {total} bytes uncompressed "
                        f"(budget {MAX_TOTAL_UNCOMPRESSED})", "BUDGET")

    def _check_zip_names(self, names):
        seen = set()
        dups = []
        for name in names:
            if name in seen and name not in dups:
                dups.append(name)
            seen.add(name)
        if dups:
            self.add("CB-001", "MEDIUM",
                     "duplicate entry names make the package ambiguous",
                     f"{self.path}", "; ".join(dups),
                     "readers may disagree about which copy wins")
        for name in names:
            norm = name.replace("\\", "/")
            parts_of = norm.split("/")
            if name.startswith("/") or ".." in parts_of or re.match(
                    r"^[A-Za-z]:", norm):
                self.add("CB-001", "HIGH",
                         "entry name escapes the package (path traversal)",
                         f"{self.path}", name,
                         "classic zip-slip shape; nothing is extracted by "
                         "cellblock, but other tooling may not be as careful")

    # -- OOXML layer -------------------------------------------------------

    def _dispatch(self, parts):
        if "[Content_Types].xml" not in parts:
            self.refuse("missing [Content_Types].xml - not an OOXML package",
                        "CB-002")
        if "xl/workbook.xml" not in parts:
            self.refuse("missing xl/workbook.xml - not a workbook", "CB-002")
        try:
            wb = parse_xml("xl/workbook.xml", parts["xl/workbook.xml"],
                           MAX_PART_UNCOMPRESSED)
        except Refused as exc:
            if exc.code == "CB-002" and "DTD" in exc.reason:
                self.add("CB-002", "HIGH", "workbook.xml carries DTD constructs",
                         f"{self.path}!xl/workbook.xml", "DTD/entity present",
                         "refused parse; treated as hostile shape")
                return
            raise
        rels = self._parse_rels(parts, "xl/_rels/workbook.xml.rels")
        by_rid = {r.get("Id"): r for r in rels}

        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
              "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
        sheets = wb.findall("m:sheets/m:sheet", ns)
        if not sheets:
            self.refuse("workbook declares no sheets - not a spreadsheet",
                        "CB-002")

        names_seen = {}
        for sh in sheets:
            name = sh.get("name") or "<unnamed>"
            if name in names_seen:
                self.add("CB-004", "MEDIUM", "duplicate sheet name",
                         f"{self.path}!{name}",
                         f"sheets {names_seen[name]} and {sh.get('sheetId')}",
                         "Excel refuses this on open; if it parsed for you, "
                         "it was tampered with")
            else:
                names_seen[name] = sh.get("sheetId")
            rid = sh.get(f"{{{ns['r']}}}id")
            target = None
            if rid and rid in by_rid:
                target = by_rid[rid].get("Target", "")
            if rid is None or rid not in by_rid:
                self.add("CB-003", "HIGH",
                         "sheet relationship is missing from workbook rels",
                         f"{self.path}!{name}", f"r:id {rid}",
                         "the workbook references a part that does not exist")
            else:
                part = "xl/" + target.lstrip("/").removeprefix("xl/")
                if part not in parts and target not in parts:
                    self.add("CB-003", "HIGH", "sheet part is absent",
                             f"{self.path}!{name}", target,
                             "referenced part missing from the package")

        self.stats["sheets"] = len(sheets)
        self._scan_external_links(parts)
        if any(n == "xl/vbaProject.bin" or n.startswith("xl/vbaProjects/")
               for n in parts):
            self.add("CB-015", "HIGH",
                     "binary VBA project present (macro workbook)",
                     f"{self.path}!xl/vbaProject.bin",
                     "vbaProject.bin: binary code cellblock cannot read",
                     "macros are executable code and can call out; a "
                     "static audit cannot vouch for them - treat as "
                     "untrusted until checked in a sandbox")

        sst = self._parse_sst(parts)
        styles = self._parse_styles(parts)
        self._scan_sheets(parts, sheets, ns, by_rid, sst, styles)
        self._scan_docprops(parts)
        self._scan_sheet_rels(parts, sheets, ns, by_rid)

    def _parse_rels(self, parts, relpath):
        if relpath not in parts:
            return []
        try:
            root = parse_xml(relpath, parts[relpath], 1 << 20)
        except Refused as exc:
            self.add("CB-003", "HIGH", "relationship part is unparseable",
                     f"{self.path}!{relpath}", exc.reason,
                     "the relationships are ignored rather than trusted - "
                     "targets named there cannot be relied on")
            return []
        rel_ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"
        out = []
        for rel in root.findall(f"{rel_ns}Relationship"):
            out.append({k: v for k, v in rel.attrib.items()})
        return out

    def _parse_sst(self, parts):
        if "xl/sharedStrings.xml" not in parts:
            return []
        root = parse_xml("xl/sharedStrings.xml",
                         parts["xl/sharedStrings.xml"], MAX_PART_UNCOMPRESSED)
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        strings = []
        for si in root.findall("m:si", ns):
            text = "".join(t.text or "" for t in si.findall(".//m:t", ns))
            strings.append(text)
        if len(strings) > MAX_SST_STRINGS:
            self.refuse(f"shared string table holds {len(strings)} entries "
                        f"(budget {MAX_SST_STRINGS})", "BUDGET")
        self.stats["shared_strings"] = len(strings)
        return strings

    def _parse_styles(self, parts):
        if "xl/styles.xml" not in parts:
            return None
        try:
            root = parse_xml("xl/styles.xml", parts["xl/styles.xml"],
                             MAX_PART_UNCOMPRESSED)
        except Refused:
            return None
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        fonts = []
        for f in root.findall("m:fonts/m:font", ns):
            color = f.find("m:color", ns)
            fonts.append((color.get("rgb") if color is not None else None))
        fills = []
        for f in root.findall("m:fills/m:fill", ns):
            pf = f.find("m:patternFill", ns)
            fg = pf.find("m:fgColor", ns) if pf is not None else None
            fills.append((pf.get("patternType") if pf is not None else None,
                          fg.get("rgb") if fg is not None else None))
        xfs = []
        for xf in root.findall("m:cellXfs/m:xf", ns):
            xfs.append((int(xf.get("fontId", 0)), int(xf.get("fillId", 0))))
        return {"fonts": fonts, "fills": fills, "xfs": xfs}

    # -- sheet scan ---------------------------------------------------------

    def _scan_sheets(self, parts, sheets, ns, by_rid, sst, styles):
        r_ns = ns["r"]
        for sh in sheets:
            name = sh.get("name") or "<unnamed>"
            rid = sh.get(f"{{{r_ns}}}id")
            rel = by_rid.get(rid)
            if rel is None:
                continue
            target = rel.get("Target", "")
            part = "xl/" + target.lstrip("/").removeprefix("xl/")
            if part not in parts:
                continue
            hidden = (sh.get("state") in ("hidden", "veryHidden"))
            try:
                root = parse_xml(part, parts[part], MAX_PART_UNCOMPRESSED)
            except Refused as exc:
                self.add("CB-002", "HIGH", "sheet part is unparseable",
                         f"{self.path}!{name}", exc.reason,
                         "fail-closed for this sheet; it is not audited "
                         "and must not be trusted")
                continue
            if hidden:
                self.stats["hidden_sheets"] += 1
            else:
                self.stats["visible_sheets"] += 1
            self._scan_sheet(part, name, root, hidden, sst, styles)

    def _scan_sheet(self, partname, sheetname, root, hidden, sst, styles):
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        loc_sheet = f"{self.path}!{sheetname}"
        content_refs = set()
        for cell in root.iter(f"{{{ns['m']}}}c"):
            self.stats["cells_scanned"] += 1
            if self.stats["cells_scanned"] > MAX_CELLS:
                self.refuse(f"sheet {sheetname} exceeds the cell budget "
                            f"({MAX_CELLS})", "BUDGET")
            ref = cell.get("r") or "<no ref>"
            ctype = cell.get("t")
            style_idx = cell.get("s")
            formula_el = cell.find("m:f", ns)
            value_el = cell.find("m:v", ns)
            inline_el = cell.find("m:is", ns)
            loc = f"{loc_sheet}!{ref}"

            # -- structural: ref sanity
            valid_ref = True
            if ref != "<no ref>":
                m = CELL_REF.match(ref)
                if not m or column_index(m.group(1)) > 16384 or \
                        int(m.group(2)) > 1048576 or int(m.group(2)) < 1:
                    self.add("CB-006", "MEDIUM",
                             "cell reference outside sheet geometry",
                             loc, ref,
                             "beyond the 16384x1048576 grid - readers "
                             "disagree on what these mean")
                    valid_ref = False

            # -- formula audit
            if formula_el is not None and (formula_el.text or "").strip():
                formula = (formula_el.text or "").strip()
                self.stats["formulas"] += 1
                if len(formula) > MAX_FORMULA_LEN:
                    self.add("CB-007", "MEDIUM",
                             "oversized single formula", loc,
                             f"{len(formula)} characters (budget "
                             f"{MAX_FORMULA_LEN})",
                             "parser-abuse shape; not evaluated here, "
                             "flagged so downstream tooling bounds it")
                else:
                    self._classify_formula(loc, formula)

            # -- value text (inline, cached, or shared)
            text = None
            if ctype == "s" and value_el is not None and value_el.text:
                idx = value_el.text.strip()
                if idx.isdigit():
                    if int(idx) >= len(sst):
                        self.add("CB-005", "MEDIUM",
                                 "shared-string index out of range", loc,
                                 f"t=\"s\" v={idx} but SST holds "
                                 f"{len(sst)} entries",
                                 "corrupt or hand-tampered workbook")
                    else:
                        text = sst[int(idx)]
            elif ctype == "inlineStr" and inline_el is not None:
                text = "".join(t.text or "" for t in
                               inline_el.findall(".//m:t", ns))
            elif ctype in ("str", "e") and value_el is not None:
                text = value_el.text
            # any payload (numeric, formula, text, inline) is content
            if valid_ref and (value_el is not None or formula_el is not None
                              or inline_el is not None):
                content_refs.add(ref)
            if text not in (None, ""):
                stripped = text.strip()
                if stripped.startswith(SPAWN_PREFIX) and \
                        formula_el is None:
                    self.add("CB-012", "MEDIUM",
                             "text value shaped like a formula",
                             loc, stripped,
                             "starts with =/+/-/@ : becomes executable when "
                             "re-exported to CSV or retyped - the OWASP "
                             "CSV-injection shape living inside the book")

            # -- invisible style
            if styles and style_idx is not None and text not in (None, ""):
                try:
                    fid, flid = styles["xfs"][int(style_idx)]
                except (IndexError, ValueError):
                    fid, flid = None, None
                if fid is not None and fid < len(styles["fonts"]) and \
                        flid < len(styles["fills"]):
                    font_rgb = styles["fonts"][fid]
                    ptype, fill_rgb = styles["fills"][flid]
                    if font_rgb and fill_rgb and ptype not in (None, "none") \
                            and font_rgb.upper() == fill_rgb.upper():
                        self.add("CB-014", "HIGH",
                                 "invisible value: font color equals fill "
                                 "color", loc,
                                 f"font #{font_rgb} on fill #{fill_rgb} "
                                 f"holding value {stripped!r}",
                                 "reads as blank until selected - the "
                                 "classic white-on-white ledger trick")

        if hidden and content_refs:
            self.add("CB-013", "HIGH",
                     "hidden sheet carries live data", loc_sheet,
                     f"{len(content_refs)} non-empty cells in a hidden "
                     f"sheet (e.g. {', '.join(sorted(content_refs)[:4])})",
                     "shadow data: hidden sheets travel with the file and "
                     "survive 'delete the tab' edits made by casual users")

    def _classify_formula(self, loc, formula):
        if DDE_NAME.search(formula) or DDE_PIPE.search(formula) or \
                DDE_FUNCS.search(formula):
            self.add("CB-008", "CRITICAL",
                     "DDE / command-launching formula", loc, formula,
                     "spawns or calls OS-level commands when the book opens "
                     "and Excel allows it - the 2017 Microsoft-advisory "
                     "attack class")
            return
        if HYPERLINK_FN.search(formula):
            concat = "&" in formula or "CONCAT" in formula.upper() or \
                "TEXTJOIN" in formula.upper()
            severity = "HIGH" if concat else "MEDIUM"
            title = ("HYPERLINK exfil shape" if concat
                     else "external hyperlink formula")
            note = ("URL is built from other cells: values leave this "
                    "workbook through the link target"
                    if concat else
                    "clickable external URL; target is data, never "
                    "followed by cellblock")
            self.add("CB-010", severity, title, loc, formula, note)
            for url in URL_IN_TEXT.findall(formula):
                if SECRET_URL.search(url):
                    self.add("CB-017", "HIGH",
                             "external URL carries a credential-shaped "
                             "parameter", loc, mask_text(url),
                             "secret-bearing URL: leaks a token if fetched")
            return
        if WEBCALL.search(formula):
            self.add("CB-009", "MEDIUM",
                     "web-call function in formula", loc, formula,
                     "WEBSERVICE/RTD/IMPORT-family: pulls remote content "
                     "into the book whenever it recalculates")
            return
        if EXT_INDEX.search(formula):
            self.add("CB-011", "MEDIUM",
                     "formula references an external workbook index",
                     loc, formula,
                     "resolves through xl/externalLinks at open time")

    # -- other parts ---------------------------------------------------------

    def _scan_external_links(self, parts):
        for name in sorted(parts):
            if not re.match(r"^xl/externalLinks/externalLink\d+\.xml$", name):
                continue
            self.stats["external_links"] += 1
            relpath = f"xl/externalLinks/_rels/{name.split('/')[-1]}.rels"
            targets = []
            for rel in self._parse_rels(parts, relpath):
                if rel.get("TargetMode") == "External":
                    targets.append(rel.get("Target", ""))
            http = [t for t in targets if t.lower().startswith("http")]
            severity = "HIGH" if http else "MEDIUM"
            self.add("CB-011", severity,
                     "external workbook link part present",
                     f"{self.path}!{name.split('/')[-1]}",
                     "; ".join(targets) or "(file-path target)",
                     "the workbook pulls cells from these locations on "
                     "open - remote values become formulas' results")

    def _scan_sheet_rels(self, parts, sheets, ns, by_rid):
        r_ns = ns["r"]
        for sh in sheets:
            name = sh.get("name") or "<unnamed>"
            rid = sh.get(f"{{{r_ns}}}id")
            rel = by_rid.get(rid)
            if rel is None:
                continue
            target = rel.get("Target", "")
            part = "xl/" + target.lstrip("/").removeprefix("xl/")
            relpath = ("xl/worksheets/_rels/" +
                       part.split("/")[-1] + ".rels")
            for r in self._parse_rels(parts, relpath):
                if r.get("Type", "").endswith("/hyperlink"):
                    if r.get("TargetMode") == "External":
                        self.stats["hyperlink_rels"] += 1
                        t = r.get("Target", "")
                        sev = "HIGH" if SECRET_URL.search(t) else "LOW"
                        code = "CB-017" if SECRET_URL.search(t) else "CB-016"
                        self.add(code, sev,
                                 "clickable external hyperlink on sheet",
                                 f"{self.path}!{name}", t,
                                 "opens in a browser when clicked "
                                 "(cellblock never follows it)")

    def _scan_docprops(self, parts):
        if "docProps/core.xml" not in parts:
            return
        try:
            core = parse_xml("docProps/core.xml", parts["docProps/core.xml"],
                             1 << 20)
        except Refused:
            return
        def txt(tag):
            el = core.find(f"{{*}}{tag}")
            return el.text if el is not None and el.text else None
        creator = txt("creator")
        modified_by = txt("lastModifiedBy")
        modified = txt("modified")
        if creator or modified_by or modified:
            self.provenance = {"creator": creator,
                               "lastModifiedBy": modified_by,
                               "modified": modified}
            ev = ", ".join(f"{k}={mask_text(v)}"
                           for k, v in self.provenance.items() if v)
            self.add("CB-018", "INFO",
                     "provenance trace in document properties",
                     f"{self.path}!docProps/core.xml", ev,
                     "authorship claims are not verified facts, but they "
                     "are evidence for phishing triage")


# ---------------------------------------------------------------------------
# Report rendering (deterministic: no wall-clock, sorted, stable order)
# ---------------------------------------------------------------------------

def verdict_of(audit: Audit) -> str:
    if audit.refused:
        return "REFUSED - FAIL-CLOSED"
    if not audit.findings:
        return "CLEAN"
    worst = min(audit.findings, key=lambda f: SEVERITY_ORDER[f.severity])
    return f"QUARANTINE ({worst.severity})" if worst.severity in (
        "CRITICAL", "HIGH") else f"FLAGGED ({worst.severity})"


def render_json(audit: Audit, path: str):
    payload = {
        "skill": SKILL_NAME, "version": VERSION, "file": audit.path,
        "verdict": verdict_of(audit),
        "refused": audit.refused is not None,
        "refusal_reason": audit.refused,
        "refusal_code": audit.refusal_code,
        "finding_count": len(audit.findings),
        "findings": [f.as_dict() for f in audit.findings],
        "overflow": len(audit.findings) >= MAX_FINDINGS,
        "stats": audit.stats,
        "provenance": audit.provenance,
    }
    _atomic_write(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def render_md(audit: Audit, path: str):
    lines = []
    lines.append(f"## cellblock report - {audit.path}")
    lines.append("")
    lines.append(f"**Verdict: {verdict_of(audit)}**")
    lines.append("")
    if audit.refused:
        lines.append("The audit was **refused** and nothing was verified. "
                     "A refused audit must not be treated as a clean one:")
        lines.append("")
        lines.append("> " + audit.refused)
        lines.append("")
    lines.append("### stats")
    lines.append("")
    lines.append("| sheets | visible | hidden | cells | formulas | "
                 "SST | ext-links | link-rels | zip-entries |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    s = audit.stats
    lines.append(f"| {s['sheets']} | {s['visible_sheets']} | "
                 f"{s['hidden_sheets']} | {s['cells_scanned']} | "
                 f"{s['formulas']} | {s['shared_strings']} | "
                 f"{s['external_links']} | {s['hyperlink_rels']} | "
                 f"{s['zip_entries']} |")
    if audit.findings:
        lines.append("")
        lines.append("### findings")
        lines.append("")
        for i, f in enumerate(audit.findings, 1):
            lines.append(f"**{i}. {f.code} {f.severity} - {f.title}**")
            lines.append("")
            lines.append(f"- location: `{f.location}`")
            ev = md_escape(f.evidence)
            lines.append(f"- evidence: `{ev}`")
            if f.note:
                lines.append(f"- note: {md_escape(f.note)}")
            lines.append("")
    else:
        lines.append("")
        lines.append("### findings")
        lines.append("")
        lines.append("None. Every scanned surface was inside budget and "
                     "carried no formula-injection, exfil, "
                     "hidden-data or corruption shape.")
    if len(audit.findings) >= MAX_FINDINGS:
        lines.append("")
        lines.append(f"(finding list capped at {MAX_FINDINGS}; the file may "
                     "hold more)")
    lines.append("")
    _atomic_write(path, "\n".join(lines))


def _atomic_write(path: str, content: str):
    """Write output atomically; refuse symlink targets and parents."""
    parent = os.path.dirname(os.path.abspath(path)) or "."
    if os.path.islink(path):
        raise SystemExit(f"refusing to write through symlink: {path}")
    if not os.path.isdir(parent):
        raise SystemExit(f"output directory does not exist: {parent}")
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".cellblock-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None):
    global MAX_FINDINGS
    ap = argparse.ArgumentParser(
        prog="cellblock",
        description="Pre-trial screening for untrusted spreadsheets. "
                    "Read-only, offline, zero dependencies.")
    ap.add_argument("--version", action="version",
                    version=f"cellblock {VERSION}")
    sub = ap.add_subparsers(dest="cmd")
    audit_p = sub.add_parser("audit", help="audit one or more workbooks")
    audit_p.add_argument("files", nargs="+")
    audit_p.add_argument("--json", metavar="PATH",
                         help="write a JSON report")
    audit_p.add_argument("--md", metavar="PATH", help="write a Markdown report")
    audit_p.add_argument("--max-findings", type=int, default=MAX_FINDINGS)
    args = ap.parse_args(argv)

    if args.cmd != "audit":
        ap.print_help()
        return 3

    if args.max_findings > 0:
        MAX_FINDINGS = args.max_findings

    worst_exit = 0
    audits = []
    for path in args.files:
        if os.path.islink(path):
            print(f"refused: {path} is a symlink", file=sys.stderr)
            return 3
        if not os.path.isfile(path):
            print(f"error: {path} is not a file", file=sys.stderr)
            return 3
        audit = Audit(path)
        try:
            audit.run()
        except Refused as exc:
            if audit.refused is None:
                audit.refused = exc.reason
                audit.refusal_code = exc.code
            worst_exit = max(worst_exit, 2)
        except OSError as exc:
            print(f"error reading {path}: {exc}", file=sys.stderr)
            return 3
        if not audit.refused:
            worst_exit = max(worst_exit, 1 if audit.findings else 0)
        audits.append(audit)
        sev = ("REFUSED" if audit.refused else verdict_of(audit))
        print(f"{path}: {sev} "
              f"({len(audit.findings)} findings, "
              f"{audit.stats['cells_scanned']} cells scanned)")

    if args.json:
        try:
            render_json(audits[-1], args.json)
        except SystemExit as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 3
        print(f"json report: {args.json}")
    if args.md:
        try:
            render_md(audits[-1], args.md)
        except SystemExit as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 3
        print(f"markdown report: {args.md}")
    return worst_exit


if __name__ == "__main__":
    sys.exit(main())
