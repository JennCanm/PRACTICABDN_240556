"""Recount INSERT tuples in respaldo6.sql and refresh ARCHIFY HTML metrics."""
from __future__ import annotations

import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SQL_PATH = ROOT / "backups" / "respaldo6.sql"


def read_sql(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # MySQL dumps exported from older Windows tools may use Windows-1252.
        return raw.decode("cp1252")


def insert_values_offsets(sql: str, table: str) -> list[int]:
    """Return VALUES offsets for every INSERT, optionally schema-qualified."""
    marker = re.search(
        r"--\s*Dumping data for table\s+`" + re.escape(table) + r"`",
        sql,
        re.IGNORECASE,
    )
    if not marker:
        return []
    section_end = sql.find("UNLOCK TABLES;", marker.end())
    if section_end < 0:
        section_end = len(sql)
    section = sql[marker.end():section_end]
    name = re.escape(table)
    target = re.compile(
        r"^[ \t]*INSERT\s+INTO\s+(?:(?:`db_test`|db_test)\s*\.\s*)?`?"
        + name
        + r"`?(?![\w$])",
        re.IGNORECASE | re.MULTILINE,
    )
    offsets: list[int] = []
    for match in target.finditer(section):
        i = match.end()
        while i < len(section) and section[i].isspace():
            i += 1
        # A column list, when present, is balanced independently. This avoids
        # a lazy regex accidentally treating later INSERT rows as column names.
        if i < len(section) and section[i] == "(":
            depth = 0
            quote: str | None = None
            while i < len(section):
                ch = section[i]
                if quote:
                    if ch == "\\":
                        i += 2
                        continue
                    if ch == quote and (i + 1 >= len(section) or section[i + 1] != quote):
                        quote = None
                    elif ch == quote:
                        i += 2
                        continue
                elif ch in ("'", '"', "`"):
                    quote = ch
                elif ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
            while i < len(section) and section[i].isspace():
                i += 1
        values = re.match(r"VALUES\b", section[i:], re.IGNORECASE)
        if values:
            offsets.append(marker.end() + i + values.end())
    return offsets


def count_values_rows(sql: str, offset: int) -> int:
    """Count top-level VALUES tuples while respecting SQL quoted text."""
    count = depth = 0
    quote: str | None = None
    i = offset
    while i < len(sql):
        ch = sql[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                # SQL also permits doubled quote characters inside a string.
                if i + 1 < len(sql) and sql[i + 1] == quote:
                    i += 2
                    continue
                quote = None
        elif ch in ("'", '"', "`"):
            quote = ch
        elif ch == "(":
            if depth == 0:
                count += 1
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == ";" and depth == 0:
            break
        i += 1
    return count


def table_names(sql: str) -> list[str]:
    return re.findall(r"CREATE\s+TABLE\s+`([^`]+)`", sql, re.IGNORECASE)


def trigger_count(sql: str) -> int:
    return len(re.findall(r"\bTRIGGER\s+`[^`]+`", sql, re.IGNORECASE))


def replace_metric_row(document: str, table: str, count: int) -> str:
    pattern = re.compile(
        r"(<tr><td><code>" + re.escape(table) + r"</code></td><td>)[\d,]+(</td>)",
        re.IGNORECASE,
    )
    return pattern.sub(lambda m: m.group(1) + f"{count:,}" + m.group(2), document)


def fix_text(document: str) -> str:
    # Restore common labels that were previously written through a lossy console encoding.
    replacements = {
        "Documentaci?n": "Documentaci\u00f3n",
        "documentaci?n": "documentaci\u00f3n",
        "t?cnica": "t\u00e9cnica",
        "T?cnica": "T\u00e9cnica",
        "relaci?n": "relaci\u00f3n",
        "relaci?n": "relaci\u00f3n",
        "?nica": "\u00fanica",
        "DOCUMENTACI?N": "DOCUMENTACI\u00d3N",
        "T?CNICA": "T\u00c9CNICA",
        "? MYSQL": "\u00b7 MYSQL",
        " ? ": " \u00b7 ",
        "Diccionario t?cnico": "Diccionario t\u00e9cnico",
        "Modelo entidad-relaci?n": "Modelo entidad-relaci\u00f3n",
        "Modelo Entidad-Relaci?n": "Modelo Entidad-Relaci\u00f3n",
        "?ndices": "\u00edndices",
        "est?n integradas": "est\u00e1n integradas",
        "cardinalidad": "cardinalidad",
        "?; AUTO_INCREMENT": "\u2014; AUTO_INCREMENT",
        "?; GENERATED ALWAYS": "\u2014; GENERATED ALWAYS",
        "?; ON UPDATE": "\u2014; ON UPDATE",
        "<code>?</code>": "<code>\u2014</code>",
        "<td>?</td>": "<td>\u2014</td>",
        "?Sin DEFAULT?": "Sin DEFAULT",
        "for?neas": "for\u00e1neas",
        "impl?cito": "impl\u00edcito",
        "Acci?n": "Acci\u00f3n",
        "acci?n": "acci\u00f3n",
        "m?ltiples": "m\u00faltiples",
        "est? protegida": "est\u00e1 protegida",
        "\ufffdndices": "\u00edndices",
        " \ufffd ": " \u00b7 ",
    }
    for old, new in replacements.items():
        document = document.replace(old, new)
    return document


def main() -> None:
    sql = read_sql(SQL_PATH)
    tables = table_names(sql)
    counts: dict[str, int] = {}
    for table in tables:
        offsets = insert_values_offsets(sql, table)
        counts[table] = sum(count_values_rows(sql, offset) for offset in offsets)
    total = sum(counts.values())
    triggers = trigger_count(sql)

    root_index = ROOT / "archify" / "index.html"
    doc_index = ROOT / "archify" / "Documentacion_BD" / "index.html"
    dictionary = ROOT / "archify" / "Documentacion_BD" / "diccionario_de_datos.html"
    for path in (root_index, doc_index, dictionary):
        text = path.read_text(encoding="utf-8-sig")
        for table, count in counts.items():
            text = replace_metric_row(text, table, count)
            if path == dictionary:
                text = re.sub(
                    r'(<section id="' + re.escape(table) + r'".*?<h2>' + re.escape(table)
                    + r'</h2><p>.*?)[\d,]+(?= filas INSERT)',
                    lambda m: m.group(1) + f"{count:,}",
                    text,
                    count=1,
                    flags=re.DOTALL,
                )
        text = text.replace("<meta charset=\"utf-8\">", '<meta charset="UTF-8">')
        text = fix_text(text)
        if path == root_index:
            text = re.sub(r"(<h2>)\s*\d+\s*(</h2><p>Tablas)", rf"\g<1>{len(tables)}\g<2>", text)
            text = re.sub(r"(<h2>)\s*\d+\s*(</h2><p>Triggers)", rf"\g<1>{triggers}\g<2>", text)
            text = re.sub(r"(<h2>)\s*[\d,]+\s*(</h2><p>Registros INSERT)", rf"\g<1>{total:,}\g<2>", text)
        elif path == doc_index:
            text = re.sub(r"declara \d+ tablas y \d+ triggers", f"declara {len(tables)} tablas y {triggers} triggers", text)
            text = re.sub(r"contienen [\d,]+ filas", f"contienen {total:,} filas", text)
        text = text.replace(
            "</style>",
            "\n.sidebar nav{display:grid;gap:10px;margin-top:22px}.sidebar nav a{display:block;padding:11px 13px;border:1px solid rgba(234,240,251,.18);border-radius:8px;color:#eaf0fb;text-decoration:none;line-height:1.35}.sidebar nav a:hover,.sidebar nav a:focus{background:#1d2c45;border-color:#60d7c1}\n.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}.cards article{min-width:0;background:var(--panel,#fff);border:1px solid var(--line,#dce4ef);border-radius:12px;padding:20px;box-shadow:0 4px 16px rgba(17,30,53,.06)}.cards article h2{font-size:clamp(24px,3vw,36px);margin:0}.cards article p{margin:5px 0 0;color:var(--muted,#66758c)}@media(max-width:760px){.cards{grid-template-columns:1fr}}\n</style>",
            1,
        )
        path.write_text(text, encoding="utf-8", newline="\n")

    # Ensure the ER document also uses the requested explicit UTF-8 declaration.
    er = ROOT / "archify" / "Documentacion_BD" / "modelo_entidad_relacion.html"
    er_text = fix_text(er.read_text(encoding="utf-8-sig")).replace(
        "<meta charset=\"utf-8\">", '<meta charset="UTF-8">'
    )
    er.write_text(er_text, encoding="utf-8", newline="\n")
    print(f"Tables: {len(tables)}; triggers: {triggers}; INSERT rows: {total:,}")
    print(f"tbd_order_items: {counts.get('tbd_order_items', 0)}")


if __name__ == "__main__":
    main()
