"""The text rules of a dashboard's SQL, as the cabinet applies them before a query runs (frontend `fillDates`,
`withFilters`, and the scan that tells code from strings and comments). The platform keeps the same scan as `code_of`
in backend/src/domain/analyst_dashboard.py; change them together."""

import re
from datetime import date, timedelta

from samovar_agent.domain.errors import DashboardRejected

DATES = ("from", "to", "prev_from", "prev_to")
FILTER_ID = r"[a-z][a-z0-9_]*"
FILTER_USE = re.compile(rf"\{{({FILTER_ID}):([^{{}} \t\r\n\f\v]*)\}}")
FILTER_COLUMN = re.compile(r"[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?")
OWN_DATE = re.compile(r"\bDATE\s*'|\d{4}-\d{2}-\d{2}", re.IGNORECASE)
_DOLLAR_TAG = re.compile(r"\$[A-Za-z0-9_]*\$")


def code_of(sql: str) -> str:
    """The SQL with what DuckDB reads as text blanked out (same length): strings, quoted names, dollar quotes and
    comments (block comments nest). Unclosed, they run to the end."""
    n = len(sql)
    out: list[str] = []
    i = 0
    while i < n:
        c = sql[i]
        end = i
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end < 0 else end
        elif sql.startswith("/*", i):
            depth, end = 1, i + 2
            while end < n and depth > 0:
                if sql.startswith("/*", end):
                    depth, end = depth + 1, end + 2
                elif sql.startswith("*/", end):
                    depth, end = depth - 1, end + 2
                else:
                    end += 1
        elif c in "'\"":
            word_before = re.fullmatch(r"[A-Za-z0-9_]", sql[i - 2 : i - 1])
            escapes = c == "'" and sql[i - 1 : i] in ("e", "E") and not word_before
            end = i + 1
            while end < n:
                if escapes and sql[end] == "\\":
                    end += 2
                elif sql[end] != c:
                    end += 1
                elif sql[end + 1 : end + 2] == c:
                    end += 2
                else:
                    break
            end = min(end + 1, n)
        elif c == "$" and (tag := _DOLLAR_TAG.match(sql, i)):
            close = sql.find(tag.group(), tag.end())
            end = n if close < 0 else close + len(tag.group())
        if end > i:
            out.append(" " * (end - i))
            i = end
        else:
            out.append(c)
            i += 1
    return "".join(out)


def filter_uses(sql: str) -> list[re.Match[str]]:
    """The `{id:column}` placeholders in the code of the SQL (not inside strings or comments)."""
    return list(FILTER_USE.finditer(code_of(sql)))


def raw_filter_uses(sql: str) -> list[re.Match[str]]:
    """The placeholders anywhere in the text: where the platform looks for those a list or a dataset must not hold."""
    return list(FILTER_USE.finditer(sql))


def hidden_filter_uses(sql: str) -> list[re.Match[str]]:
    """The placeholders inside a string or a comment: the cabinet refuses those of a declared list."""
    in_code = {match.start() for match in filter_uses(sql)}
    return [match for match in raw_filter_uses(sql) if match.start() not in in_code]


def utf16_length(text: str) -> int:
    """The length the cabinet counts (JavaScript counts UTF-16 units)."""
    return len(text.encode("utf-16-le")) // 2


def reads_dataset(sql: str, dataset_id: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9_.]){dataset_id}(?![A-Za-z0-9_])", code_of(sql), re.IGNORECASE) is not None


def period_dates(end: date, days: int) -> dict[str, date]:
    """`days` days ending on `end`, and as many before them."""
    start = end - timedelta(days=days - 1)
    return {"from": start, "to": end, "prev_from": start - timedelta(days=days), "prev_to": start - timedelta(days=1)}


def fill_dates(sql: str, dates: dict[str, date]) -> str:
    """The placeholders as whole DATE literals (a date the author wrote would not move with the period), and the text
    without a closing `;`, which would break the query it is put into."""
    if OWN_DATE.search(sql):
        raise DashboardRejected("own dates in sql are not allowed: write {from}, {to}, {prev_from}, {prev_to}")
    filled = re.sub(r"\{(" + "|".join(DATES) + r")\}", lambda match: f"DATE '{dates[match.group(1)]}'", sql)
    code = code_of(filled).rstrip()
    while code.endswith(";"):  # also one followed by a comment
        filled = filled[: len(code) - 1] + filled[len(code) :]
        code = code_of(filled).rstrip()
    return filled.strip()


def no_filter_chosen(sql: str) -> str:
    """Each `{id:column}` as TRUE: what the cabinet puts when nothing is chosen in the list."""
    out, at = "", 0
    for match in filter_uses(sql):
        out += sql[at : match.start()] + "TRUE"
        at = match.end()
    return out + sql[at:]
