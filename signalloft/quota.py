"""Explicit subscription reset hints, separate from expiry and refresh scheduling."""

import datetime as dt
import re

from . import util

HEADERS = ("subscription-reset", "subscription-reset-at", "subscription-reset-date",
           "subscription-reset-days", "subscription-next-reset", "subscription-reset-time")
_DATES = {"reset", "reset_at", "reset_date", "reset_time", "next_reset", "next_reset_at", "next_reset_date", "next_reset_time"}
_DAYS = {"reset_days", "days_until_reset", "next_reset_days"}
# Match the entire node label. Ignore rules, arbitrary comments and ordinary server names.
_LABEL = re.compile(
    r"^[^\w]{0,8}(?:(?:距离?)?(?:下次|下个周期)?(?:套餐)?(?:流量|额度)?(?:下次)?重置"
    r"(?:日期|时间|倒计时|还剩|剩余|还有)?|(?:next)?(?:traffic|quota)?reset(?:in|date|at)?)"
    r"[:：=｜|·]?([0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}|[0-9]{1,4}(?:天|days?|d))$",
    re.I,
)


def validate(rule):
    if isinstance(rule, dict):
        mode = rule.get("mode")
        if mode in ("auto", "never", "unset") and len(rule) == 1:
            return rule
        if mode == "month" and set(rule) == {"mode", "day"}:
            if type(rule["day"]) is int and 0 <= rule["day"] <= 31:
                return rule
        if mode == "cycle" and set(rule) == {"mode", "anchor", "interval"}:
            interval, anchor = rule["interval"], rule["anchor"]
            if (type(interval) is int and interval >= 1
                    and isinstance(anchor, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", anchor)):
                base = dt.date.fromisoformat(anchor)
                today = util.now().date()
                steps = max(0, (today - base).days // interval + 1)
                if base.toordinal() + steps * interval <= dt.date.max.toordinal():
                    return rule
    raise ValueError("流量重置规则无效")


def rule_for(src):
    try:
        return validate(src.get("reset_rule", {"mode": "auto"}))
    except ValueError:
        return {"mode": "unset"}


def _date(value):
    if re.fullmatch(r"[0-9]{10}(?:[0-9]{3})?", value):
        return dt.datetime.fromtimestamp(int(value[:10]), util.TZ).date()
    if re.fullmatch(r"[0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}", value):
        return dt.date(*map(int, re.split("[-/]", value)))
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9:.]+(?:Z|[+-]\d\d:\d\d)?", value):
        stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone(util.TZ).date() if stamp.tzinfo else stamp.date()
    return None


def detect(headers, names):
    """Anchor countdowns once, at fetch time. Never advance old hints to a new period."""
    today = util.now().date()
    dates = set()

    def add(key, value):
        try:
            if key in _DAYS and re.fullmatch(r"[0-9]{1,4}", value):
                day = today + dt.timedelta(days=int(value))
            elif key in _DATES:
                day = _date(value)
            else:
                return
            if day:
                dates.add(day)
        except (ValueError, OSError, OverflowError):
            pass

    for key, value in headers.items():
        key = key.lower()
        if key == "subscription-userinfo":
            for part in value.split(";"):
                field, _, content = part.partition("=")
                add(field.strip().lower().replace("-", "_"), content.strip())
        elif key in HEADERS:
            add(key.removeprefix("subscription-").replace("-", "_"), value.strip())
    for name in names:
        if not isinstance(name, str) or len(name) > 128:
            continue
        match = _LABEL.fullmatch("".join(name.split()))
        if match:
            value = match[1]
            digits = re.fullmatch(r"([0-9]+)(?:天|days?|d)", value, re.I)
            if digits:
                add("reset_days", digits[1])
            else:
                add("reset", value)
    if len(dates) == 1:
        day = dates.pop()
        if day > today:
            return day.isoformat()
    return None
