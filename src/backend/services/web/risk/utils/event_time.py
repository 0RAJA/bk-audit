"""风险事件查询使用毫秒半开窗口，分区按项目本地日期计算。"""
from datetime import datetime

from django.utils import timezone

from core.utils.time import mstimestamp_to_date_string


def risk_event_bounds(risk) -> tuple[int, int]:
    """列表 JOIN 使用风险资产的秒级时间列。只在这里扩展末秒，避免展示时间向上取整后再次扩窗。"""
    end = risk.event_end_time or timezone.now()
    return int(risk.event_time.timestamp()) * 1000, (int(end.timestamp()) + 1) * 1000


def format_event_time(event: dict) -> str:
    """详情与工单均优先展示查询窗口使用的落库时间。"""
    timestamp = event.get("dtEventTimeStamp")
    if timestamp is None:
        timestamp = event.get("event_time")
    try:
        return mstimestamp_to_date_string(int(timestamp))
    except (ValueError, TypeError, OSError, OverflowError):
        return ""


def event_partition_dates(start_ms: int, end_ms: int) -> tuple[str, str]:
    """参数为实际可能命中的首、末毫秒，包含两端。"""
    zone = timezone.get_default_timezone()
    return (
        datetime.fromtimestamp(start_ms / 1000, zone).strftime("%Y%m%d"),
        datetime.fromtimestamp(end_ms / 1000, zone).strftime("%Y%m%d"),
    )
