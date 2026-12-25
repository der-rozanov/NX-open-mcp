"""Part variants: one parametric part and a table of values give independent new parts.

A part family (``families.py``) stores its table in the template part and saves it, and its
members stay tied to the template. ``nx_create_part_variants`` leaves the source part alone:
each variant is a copy of the source's saved file, loaded in the background, given its
expression values, updated once, checked, measured, saved and closed.

- The copy is made on disk, never with ``SaveAs``: that would rename the loaded source. The
  copy therefore holds what was last saved, so a source with unsaved changes is refused.
- Values are numbers only (with a unit if wanted). A formula could name a missing
  expression or close a dependency cycle, which NX accepts and which then opens a modal
  "Error During Update" dialog (``modeling/expression_files.py``).
- A variant fails alone: when NX cannot update it, a feature reports an error it did not
  report in the source, or a body is inconsistent, its file is deleted, its row carries the
  error, and the others are still made. Only a cancelled call, a part that cannot be closed
  or a source file that changed fails the whole call, and then every file it wrote goes.
- Expressions are edited with the copy as the work part (``Services.switch``): NX builds and
  updates in the work part.
"""

from __future__ import annotations

import contextlib
import csv
import io
import math
import re
import shutil
from pathlib import Path
from typing import Annotated, Any, NoReturn, TypedDict

from nx_mcp.core.catalogue import tool
from nx_mcp.core.errors import NXError, fail, native
from nx_mcp.core.tx import Tx
from nx_mcp.core.types import Doc, Items, PathTo, Text
from nx_mcp.domains.parts_files import _saving, families
from nx_mcp.kit import args, bodies, features, files, massprops, measure, parts, readback, result
from nx_mcp.kit import expr as kit_expr

MAX_VARIANTS = 100
MAX_COLUMNS = 30
MAX_TABLE = 1024 * 1024
MESSAGES = 5  # feature messages named per variant
SAME = 1e-9  # relative: a variant whose size and volume equal the source's
# Failures of the call, not of one variant.
FATAL = ("NX_CANCELLED", "NX_RESTORE_FAILED", "NX_ROLLBACK_FAILED")
# A table column: an expression name, with an optional unit ("length [mm]", "length (mm)").
HEADER = re.compile(
    r"^\s*([A-Za-zА-ёЁ_][A-Za-zА-ёЁ0-9_]{0,99})\s*(?:[\[(]\s*([A-Za-z]+)\s*[\])])?\s*$"
)
DECIMAL_COMMA = re.compile(r"^([-+]?\d+),(\d+)(\s*[A-Za-z]*)$")
TABLE_HINT = (
    "First line: name, then one expression name per column (a unit may follow: length [mm]); "
    "then one line per variant. An empty cell keeps the source part's value"
)

Value = float | Annotated[str, Text(100)]


class Variant(TypedDict):
    name: Annotated[str, Text(64), Doc("New part name = its file name without .prt")]
    values: Annotated[
        list[Value],
        Items(1, MAX_COLUMNS),
        Doc("One per expressions entry: a number in that expression's units, or '10 mm'"),
    ]


class Facts(TypedDict):
    values: Annotated[dict, Doc("Expression values read back from NX")]
    size: Annotated[list[float] | None, Doc("Bounding box X, Y, Z")]
    volume: float | None
    mass: Annotated[float | None, Doc("kg")]


class VariantRow(TypedDict, total=False):
    name: str
    ok: bool
    path: str
    values: dict
    size: list[float] | None
    volume: float | None
    mass: float | None
    mass_change_percent: Annotated[float | None, Doc("Against the source part")]
    warnings: list[str]
    error: Annotated[dict, Doc("Why this variant was not made (its file was removed)")]


class SourceRow(Facts):
    part: result.Row


class VariantsData(TypedDict, total=False):
    source: SourceRow
    directory: str
    expressions: list[str]
    created: int
    failed: int
    variants: list[VariantRow]
    report: str


# --- the table (no NX) -------------------------------------------------------------


def _bad_table(message: str, line: int | None = None) -> NoReturn:
    fail("NX_INVALID_ARGUMENT", f"Line {line}: {message}" if line else message,
         field="/table", hint=TABLE_HINT, details={"line": line} if line else {})  # fmt: skip


def read_table(data: bytes) -> tuple[list[str], list[tuple[str, list[str | None]]]]:
    """``(expressions, [(variant name, [value text or None])])`` of a CSV table.

    Excel's own CSV files are taken as they come: UTF-8 (with or without BOM) or Windows
    text, separated by semicolons, tabs or commas, with a ``sep=`` line. A decimal comma
    counts as a decimal point unless the comma separates the columns."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", "replace")
    lines = text.splitlines()
    skipped = 0
    if lines and re.fullmatch(r"(?i)sep=.", lines[0].strip()):
        skipped, lines = 1, lines[1:]
    head = next((line for line in lines if line.strip()), "")
    delimiter = next((d for d in ";\t" if d in head), ",")
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter)
    columns: list[tuple[str, str]] | None = None
    rows: list[tuple[str, list[str | None]]] = []
    try:
        for cells in reader:
            line = reader.line_num + skipped
            cells = [c.strip() for c in cells]
            while cells and not cells[-1]:
                cells.pop()
            if not cells:
                continue
            if columns is None:
                columns = _columns(cells[1:], line)
                continue
            if len(cells) > len(columns) + 1:
                _bad_table(f"{len(cells) - 1} values for {len(columns)} expressions", line)
            cells += [""] * (len(columns) + 1 - len(cells))
            if not cells[0]:
                _bad_table("the variant has no name", line)
            rows.append(
                (
                    cells[0],
                    [
                        _cell(c, unit, delimiter)
                        for c, (_n, unit) in zip(cells[1:], columns, strict=True)
                    ],
                )
            )
    except csv.Error as error:
        _bad_table(f"the table cannot be read: {error}", reader.line_num + skipped)
    if not columns or not rows:
        _bad_table("the table needs a header line and at least one variant")
    if len(rows) > MAX_VARIANTS:
        _bad_table(f"{len(rows)} variants; one call makes at most {MAX_VARIANTS}")
    return [name for name, _unit in columns], rows


def _columns(cells: list[str], line: int) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for cell in cells:
        match = HEADER.match(cell)
        if match is None:
            _bad_table(f"{cell!r} is not an expression name", line)
        out.append((match.group(1), match.group(2) or ""))
    if not 1 <= len(out) <= MAX_COLUMNS:
        _bad_table(f"the table needs 1 to {MAX_COLUMNS} expression columns", line)
    return out


def _cell(text: str, unit: str, delimiter: str) -> str | None:
    if not text:
        return None
    if delimiter != ",":
        text = DECIMAL_COMMA.sub(r"\1.\2\3", text)
    return f"{text} {unit}" if unit and families._plain_value(text) is not None else text


# --- arguments ---------------------------------------------------------------------


def _given_rows(tx, expressions, variants, table):
    """``(expressions, [(name, [value or None])], from_table)`` of either input form."""
    if (table is None) == (variants is None):
        fail("NX_INVALID_ARGUMENT", "Give either variants (with expressions) or table",
             field="/variants")  # fmt: skip
    if table is not None:
        if expressions is not None:
            fail("NX_INVALID_ARGUMENT", "The table's first line names the expressions",
                 field="/expressions", hint="Leave expressions out with table")  # fmt: skip
        source = Path(table)
        if source.stat().st_size > MAX_TABLE:
            _bad_table("the file is over 1 MB")
        names, rows = read_table(source.read_bytes())
        return names, rows, True
    if not expressions:
        fail("NX_INVALID_ARGUMENT", "variants needs expressions: the names their values set",
             field="/expressions")  # fmt: skip
    rows = []
    for i, variant in enumerate(variants):
        values = variant["values"]
        if len(values) != len(expressions):
            fail(
                "NX_INVALID_ARGUMENT",
                f"{variant['name']} has {len(values)} values for {len(expressions)} expressions",
                field=f"/variants/{i}/values",
                hint="Give one value per expressions entry, in the same order",
            )
        rows.append((variant["name"], list(values)))
    return list(expressions), rows, False


def _checked(rows, expressions, known, from_table: bool) -> list[tuple[str, dict[str, float]]]:
    """``[(name, {expression: number in its own units})]``; refuses bad names and values.
    Empty table cells are left out: the copy keeps the source's value."""
    seen: set[str] = set()
    out = []
    for i, (name, values) in enumerate(rows):
        at = "/table" if from_table else f"/variants/{i}/name"
        if not families.MEMBER_NAME.fullmatch(name):
            fail("NX_INVALID_ARGUMENT", f"{name!r} is not a valid variant name", field=at,
                 hint="Use letters, digits, _ and - (the file name without .prt)")  # fmt: skip
        if name.casefold() in seen:
            fail("NX_INVALID_ARGUMENT", f"Variant {name} is listed twice (names ignore case)",
                 field=at)  # fmt: skip
        seen.add(name.casefold())
        numbers = {}
        for k, (column, value) in enumerate(zip(expressions, values, strict=True)):
            if value is None:
                continue
            field = "/table" if from_table else f"/variants/{i}/values/{k}"
            numbers[column] = _variant_number(value, name, column, known[column], field)
        out.append((name, numbers))
    return out


def _variant_number(value, name: str, column: str, exp, field: str) -> float:
    number = None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
    elif isinstance(value, str):
        number = families._plain_value(families.own_units(value.strip(), column, exp, field))
    if number is None or not math.isfinite(number):
        fail(
            "NX_INVALID_ARGUMENT",
            f"{name}: {value!r} is not a number for {column}",
            field=field,
            hint="Values are numbers, alone or with a unit ('10 mm'). For a formula, set it in "
            "the source part with nx_set_expression and vary the expressions it uses",
        )
    if getattr(exp, "Type", "Number") == "Integer" and not number.is_integer():
        fail("NX_INVALID_ARGUMENT", f"{name}: {column} takes whole numbers, not {number:g}",
             field=field)  # fmt: skip
    return number


def _known(part, expressions, at: str) -> dict:
    """The source's expressions by name, each one present, numeric and editable."""
    found = {str(e.Name): e for e in part.Expressions}
    for i, name in enumerate(expressions):
        field = at.format(i)
        exp = found.get(name)
        if exp is None:
            fail("NX_NOT_FOUND", f"The part has no expression {name} (names are case-sensitive)",
                 field=field, hint="List them with nx_list_objects kind=expression")  # fmt: skip
        if getattr(exp, "Type", "Number") not in ("Number", "Integer"):
            fail("NX_INVALID_ARGUMENT", f"{name} is not a number expression", field=field)
        if not kit_expr.editable(exp):
            fail("NX_READ_ONLY", f"Expression {name} is locked or interpart", field=field)
    return found


def _source_file(tx, part) -> Path:
    """The source's saved file; refuses a part whose copy would not be the part NX shows."""
    path = Path(parts.in_workspace(tx, part))
    if getattr(getattr(part, "ComponentAssembly", None), "RootComponent", None) is not None:
        fail(
            "NX_UNSUPPORTED_OPTION",
            "The part is an assembly: variants are made from a single part",
            hint="Name the parametric component's file in part",
        )
    if getattr(part, "IsModified", False) or not path.is_file():
        fail(
            "NX_UNSAVED_PART",
            f"{path.name} has unsaved changes: variants are copies of the saved file",
            hint="Save it first with nx_save_part (an engineer's part: ask them to save it)",
        )
    return path


# --- NX ----------------------------------------------------------------------------


def _facts(tx, part, expressions) -> Facts:
    """Values, bounding box, volume and mass of ``part``, which is the work part."""
    found = {str(e.Name): e for e in part.Expressions}
    solids = [b for b in part.Bodies if getattr(b, "IsSolidBody", False)]
    size = volume = mass = None
    if solids:
        # NX's exact box follows the work coordinate system: the plain one when it is turned.
        low, high = measure.bounds(tx, solids, exact=measure.wcs_is_absolute(tx))
        size = [round(b - a, 6) for a, b in zip(low, high, strict=True)]
        props = [measure.solid_props(tx, b) for b in solids]
        volume = round(sum(p["volume"] for p in props), 6)
        mass = round(sum(p["mass"] for p in props), 9)
    values = {name: kit_expr.value(tx, found[name]) for name in expressions}
    return {"values": values, "size": size, "volume": volume, "mass": mass}


def _alerts(tx, part) -> set[tuple[str, str, str]]:
    """``{(kind, feature name, message)}`` of the part's features and faulty bodies."""
    out = set()
    for feature, pairs in features.diagnostics(tx, part).values():
        name = str(getattr(feature, "JournalIdentifier", "") or getattr(feature, "Name", ""))
        out |= {(kind, name, message) for kind, message in pairs}
    faults = len(bodies.faulty(tx, list(part.Bodies)))
    if faults:
        out.add(("error", "bodies", f"{faults} body(ies) with invalid geometry"))
    return out


def _texts(alerts, kind: str) -> list[str]:
    return [f"{name}: {text}" for k, name, text in sorted(alerts) if k == kind][:MESSAGES]


def _apply(tx, part, numbers) -> None:
    """Set the values in ``part`` (the work part), update once and read them back."""
    services = tx.services
    found = {str(e.Name): e for e in part.Expressions}
    for name, number in numbers.items():
        kit_expr.set_formula(tx, found[name], families._number_text(number))
    mark = services.set_mark("NX MCP: variant", visible=False)
    with native(default="NX_UPDATE_FAILED"):
        errors = tx.session.UpdateManager.DoUpdate(mark)
    if errors:
        fail("NX_UPDATE_FAILED", f"The model update reported {errors} error(s)")
    for name, number in numbers.items():
        readback.expect_close(kit_expr.value(tx, found[name]), number, f"value of {name}")


def _open_copy(tx, path: Path):
    with (
        native(default="NX_FILE_OPEN_FAILED"),
        parts.update_failures(tx, "accept"),
        parts.loading_as_saved(tx),
    ):
        part, status = tx.session.Parts.OpenBase(str(path))
    with contextlib.suppress(Exception):
        status.Dispose()
    return part


def _close_copy(tx, part, before: set[int]) -> None:
    """Close the copy without saving, and the parts NX loaded along with it (the source of
    a linked body); a part that stays loaded fails the call, its file cannot go."""
    try:
        _saving.close_part(tx, part, save=False)
        for other in list(tx.session.Parts):
            if int(other.Tag) not in before:
                _saving.close_part(tx, other, save=False)
    except NXError as error:
        fail("NX_RESTORE_FAILED", f"NX did not close a variant part: {error.message}",
             hint="List the loaded parts with nx_list_parts and close the variant",
             details={"cause": error.error_dict()})  # fmt: skip


def _make(tx, path: Path, numbers, expressions, known_alerts) -> tuple[Facts, list[str]]:
    """Build one variant in its copied file ``path``: ``(facts, warnings)``."""
    before = {int(p.Tag) for p in tx.session.Parts}
    part = _open_copy(tx, path)
    try:
        switch = tx.services.switch(part, "work")
        if switch is None:
            fail("NX_WRONG_PART_CONTEXT", "This NX session cannot switch parts")
        try:
            _apply(tx, part, numbers)
            alerts = _alerts(tx, part) - known_alerts
            errors = _texts(alerts, "error")
            if errors:
                fail("NX_UPDATE_FAILED", f"These values break the part: {'; '.join(errors)}",
                     details={"messages": errors})  # fmt: skip
            facts = _facts(tx, part, expressions)
            _saving.verified_save(tx, part)
        finally:
            problem = switch.restore()
            if problem:
                tx.warn("NX_UPDATE_WARNING", f"After {path.stem}: {problem}")
    finally:
        _close_copy(tx, part, before)
    return facts, _texts(alerts, "warning")


def _same(a: Facts, b: Facts) -> bool:
    """Whether two parts have the same box, volume and mass."""
    one = [*(a["size"] or []), a["volume"] or 0.0, a["mass"] or 0.0]
    two = [*(b["size"] or []), b["volume"] or 0.0, b["mass"] or 0.0]
    return len(one) == len(two) and all(
        math.isclose(x, y, rel_tol=SAME, abs_tol=SAME) for x, y in zip(one, two, strict=True)
    )


def _row(name: str, path: str, facts: Facts, source: Facts, warnings: list[str]) -> VariantRow:
    change = None
    if facts["mass"] is not None and source["mass"]:
        change = round((facts["mass"] / source["mass"] - 1.0) * 100.0, 3)
    row: VariantRow = {
        "name": name, "ok": True, "path": path, **facts, "mass_change_percent": change,
    }  # fmt: skip
    if facts["values"] != source["values"] and _same(facts, source):
        warnings = [*warnings, "Size, volume and mass equal the source part's: check that the "
                    "expressions drive the geometry"]  # fmt: skip
    if warnings:
        row["warnings"] = warnings
    return row


def csv_text(data: VariantsData, units: str) -> str:
    """The comparison as an Excel-friendly table (semicolons, as Excel reads them in CH/DE),
    the source part first."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    names = data["expressions"]
    writer.writerow(["name", "status", *names, *(f"size_{a} [{units}]" for a in "xyz"),
                     f"volume [{units}^3]", "mass [kg]", "mass change [%]", "file", "note"])  # fmt: skip

    def line(name, status, row, note=""):
        values = row.get("values") or {}
        size = row.get("size") or [None] * 3
        cells = [*(values.get(n) for n in names), *size, row.get("volume"), row.get("mass"),
                 row.get("mass_change_percent")]  # fmt: skip
        writer.writerow([name, status, *("" if c is None else c for c in cells),
                         row.get("path") or "", note])  # fmt: skip

    line(data["source"]["part"]["name"], "source", data["source"])
    for row in data["variants"]:
        note = row["error"]["message"] if "error" in row else "; ".join(row.get("warnings") or [])
        line(row["name"], "ok" if row["ok"] else "failed", row, note)
    return buffer.getvalue()


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        fail("NX_RESTORE_FAILED", f"The file of a failed variant was not removed: {error}",
             details={"file": path.name})  # fmt: skip


def _make_all(tx, source: Path, rows, paths, expressions, base: Facts, alerts) -> list[VariantRow]:
    """Every variant's row. A failure of the whole call removes the files it wrote."""
    out: list[VariantRow] = []
    written: list[Path] = []
    try:
        for i, ((name, numbers), path) in enumerate(zip(rows, paths, strict=True)):
            tx.checkpoint(i, len(rows))
            written.append(path)
            try:
                with source.open("rb") as original, path.open("xb") as copy:
                    shutil.copyfileobj(original, copy, 1024 * 1024)
                facts, warnings = _make(tx, path, numbers, expressions, alerts)
            except NXError as error:
                if error.code in FATAL:
                    raise
                _remove(path)
                written.remove(path)
                out.append({"name": name, "ok": False, "error": error.error_dict()})
                continue
            shown = files.relative(path, tx.workspace.root)
            out.append(_row(name, shown, facts, base, warnings))
        return out
    except BaseException:
        families._undo_members(tx, written)
        raise


def _summary(a, say) -> str:
    count = len(a.get("variants") or [])
    return f"Create {count} part variants" if count else f"Create variants from {say('table')}"


@tool(
    switch="work",
    effect="file",
    label="Create part variants",
    summary=_summary,
    keywords=(
        "part variants",
        "variants from table",
        "csv table",
        "design table",
        "size series",
        "compare variants",
        "parameter study",
    ),
    requires=("work_part", "no_active_sketch"),
    cost="long",
    example={
        "expressions": ["length", "wall"],
        "variants": [{"name": "bracket_100", "values": [100, 4]}],
        "report": "reports/bracket.csv",
    },
)
def nx_create_part_variants(
    tx: Tx,
    *,
    expressions: Annotated[
        list[Annotated[str, Text(100)]],
        Items(1, MAX_COLUMNS),
        Doc("With variants: the expressions their values set"),
    ]
    | None = None,
    variants: Annotated[list[Variant], Items(1, MAX_VARIANTS)] | None = None,
    table: Annotated[
        str,
        PathTo("read", ".csv"),
        Doc("CSV instead of variants: header name;expr1;expr2 [mm], one line per variant"),
    ]
    | None = None,
    directory: Annotated[
        str, PathTo("dir"), Doc("Folder for the new parts (default: <part>_variants beside it)")
    ]
    | None = None,
    report: Annotated[str, PathTo("new", ".csv"), Doc("Also write the comparison here (.csv)")]
    | None = None,
) -> VariantsData:
    """Create independent parts from the work part with other expression values, and compare
    them. Each is a copy of the saved file, updated, checked and saved as name.prt; the source
    part is not changed and files are never overwritten. A variant NX cannot build is listed
    with its error and leaves no file. Rows compare size, volume and mass with the source. For
    members tied to a table in the part use nx_create_part_family."""
    with tx.checks():
        part = tx.part
        source = _source_file(tx, part)
        names, given, from_table = _given_rows(tx, expressions, variants, table)
        args.distinct("/table" if from_table else "/expressions", names, "expressions")
        known = _known(part, names, "/table" if from_table else "/expressions/{}")
        rows = _checked(given, names, known, from_table)
        folder = Path(directory) if directory else source.parent / f"{source.stem}_variants"
        if folder.exists() and not folder.is_dir():
            fail("NX_WRONG_KIND", "The folder for the variants is a file", field="/directory")
        paths = families._member_paths(
            tx, folder, [n for n, _ in rows], "/table" if from_table else "/variants/{}/name"
        )
        alerts = _alerts(tx, part)
        errors = _texts(alerts, "error")
        if errors:
            fail("NX_INVALID_ARGUMENT", f"The source part has errors: {'; '.join(errors)}",
                 hint="Repair it first (nx_check_model)", details={"messages": errors})  # fmt: skip
        base = _facts(tx, part, names)
        saved = _saving.fingerprint(source)
        solids = [b for b in part.Bodies if getattr(b, "IsSolidBody", False)]
        bare = [b for b in solids if massprops.material_name(b) is None]
        followers = [n for n in names if families._plain_value(str(known[n].RightHandSide)) is None]
    made_folder = not folder.exists()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        out = _make_all(tx, source, rows, paths, names, base, alerts)
        failed = [r for r in out if not r["ok"]]
        if len(failed) == len(out):
            first: Any = failed[0]["error"]
            fail("NX_UPDATE_FAILED", f"NX could build none of the variants: {first['message']}",
                 hint="Check the values, or try one with nx_preview_changes",
                 details={"variants": failed[:20]})  # fmt: skip
        if getattr(part, "IsModified", False) or _saving.fingerprint(source) != saved:
            families._undo_members(tx, [p for p, r in zip(paths, out, strict=True) if r["ok"]])
            fail("NX_VERIFICATION_FAILED", f"{source.name} changed while its variants were made",
                 hint="Close it without saving and open it again, then repeat the call",
                 details={"check": "source_unchanged"})  # fmt: skip
    except BaseException:
        if made_folder:
            with contextlib.suppress(OSError):
                folder.rmdir()  # only when empty
        raise
    for path, row in zip(paths, out, strict=True):
        if row["ok"]:
            files.note_written(tx, path)
    if failed:
        tx.warn("NX_UPDATE_WARNING", f"{len(failed)} of {len(out)} variants were not made: "
                + ", ".join(r["name"] for r in failed[:10]))  # fmt: skip
    if followers:
        tx.warn("NX_NOTE", f"In the variants {', '.join(followers[:5])} hold(s) a fixed value "
                "instead of the source part's formula")  # fmt: skip
    if bare:
        tx.warn("NX_NOTE", f"{len(bare)} solid(s) have no material: their mass uses NX's default "
                "density")  # fmt: skip
    data: VariantsData = {
        "source": {"part": tx.ref(part, "part"), **base},
        "directory": files.relative(folder, tx.workspace.root),
        "expressions": names,
        "created": len(out) - len(failed),
        "failed": len(failed),
        "variants": out,
    }
    if report:
        temp = tx.files.stage(Path(report))
        temp.write_text(
            csv_text(data, tx.services.part_units(part)), encoding="utf-8-sig", newline=""
        )
        data["report"] = files.relative(tx.files.publish()[0], tx.workspace.root)
    return data
