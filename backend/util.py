import datetime
import json
import re
import secrets
import string


def now():
    return datetime.datetime.now().replace(microsecond=0).isoformat(sep=" ")


def today():
    return datetime.date.today().isoformat()


def parse_time(value):
    if not value:
        return None
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(value, pattern)
        except ValueError:
            pass
    raise ValueError("时间格式应为 YYYY-MM-DD 或 YYYY-MM-DD HH:MM:SS")


def money(value, field="金额"):
    try:
        result = round(float(value), 2)
    except (TypeError, ValueError):
        raise ValueError(field + "必须为数字")
    if result < 0 or result > 100000000:
        raise ValueError(field + "超出允许范围")
    return result


def integer(value, field="数量", minimum=0, maximum=100000000):
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise ValueError(field + "必须为整数")
    if result < minimum or result > maximum:
        raise ValueError(field + "超出允许范围")
    return result


def text(value, field, maximum=200, required=True):
    result = "" if value is None else str(value).strip()
    if required and not result:
        raise ValueError(field + "不能为空")
    if len(result) > maximum:
        raise ValueError(field + "不能超过%d个字符" % maximum)
    return result


def enum(value, choices, field):
    if value not in choices:
        raise ValueError(field + "只能是：" + "、".join(choices))
    return value


def page_args(query):
    page = integer(query.get("page", 1), "页码", 1, 100000)
    size = integer(query.get("size", 20), "每页条数", 1, 100)
    return page, size, (page - 1) * size


def make_code(prefix):
    alphabet = string.ascii_uppercase + string.digits
    token = "".join(secrets.choice(alphabet) for _ in range(8))
    stamp = datetime.datetime.now().strftime("%y%m%d%H%M")
    return prefix + stamp + token


def json_dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def json_load(value, fallback=None):
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def clean_search(value):
    value = text(value, "搜索内容", 80, False)
    return re.sub(r"[\x00-\x1f%_]", "", value)


def csv_cell(value):
    value = "" if value is None else str(value)
    if value.startswith(("=", "+", "-", "@")):
        value = "'" + value
    return '"' + value.replace('"', '""') + '"'


def date_range(start, end):
    left = parse_time(start) if start else None
    right = parse_time(end) if end else None
    if left and right and left > right:
        raise ValueError("开始时间不能晚于结束时间")
    return left, right


def clamp(value, low, high):
    return max(low, min(high, value))


def percent(part, whole):
    return round(part * 100 / whole, 1) if whole else 0.0
