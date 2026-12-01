"""Compare two proportions at the pooled stratum mix. Read aggregate counts from CSV on stdin."""
import csv
import json
import sys

FIELDS = ["stratum", "a_success", "a_total", "b_success", "b_total"]


def compare(source):
    rows = csv.DictReader(source, strict=True)
    if rows.fieldnames != FIELDS:
        raise ValueError("CSV 首行须为 " + ",".join(FIELDS))
    strata = {}
    for row in rows:
        name = row["stratum"].strip()
        if not name or name in strata or None in row or None in row.values():
            raise ValueError(f"第 {rows.line_num} 行字段缺失、多余或分层名称重复")
        try:
            a, n, b, m = (int(row[k]) for k in FIELDS[1:])
        except ValueError:
            raise ValueError(f"第 {rows.line_num} 行的四项计数须为整数") from None
        if not (0 <= a <= n and 0 <= b <= m):
            raise ValueError(f"第 {rows.line_num} 行成功数须在 0 与对应总数之间")
        strata[name] = a, n, b, m
    if not strata:
        raise ValueError("没有分层记录")

    a, n, b, m = map(sum, zip(*strata.values()))
    if not n or not m:
        raise ValueError("两组各自至少需要一个观察对象")
    result = {"raw": {"a": a / n, "b": b / m, "b_minus_a_pp": 100 * (b / m - a / n)}}
    weights = {name: (n_i + m_i) / (n + m) for name, (_, n_i, _, m_i) in strata.items()}
    missing = [name for name, (_, n_i, _, m_i) in strata.items() if weights[name] and not (n_i and m_i)]
    result.update(pooled_weights=weights, missing_support=missing, standardized=None)
    if not missing:
        ra = sum(weights[k] * a_i / n_i for k, (a_i, n_i, _, _) in strata.items() if n_i)
        rb = sum(weights[k] * b_i / m_i for k, (_, _, b_i, m_i) in strata.items() if m_i)
        result["standardized"] = {"a": ra, "b": rb, "b_minus_a_pp": 100 * (rb - ra)}
    return result


if __name__ == "__main__":
    try:
        report = compare(sys.stdin)
    except (ValueError, csv.Error) as exc:
        sys.exit(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(2 if report["missing_support"] else 0)
