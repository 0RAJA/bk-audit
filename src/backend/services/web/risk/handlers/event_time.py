"""风险事件查询使用毫秒半开窗口，分区按项目本地日期计算。"""
from datetime import datetime

from django.utils import timezone


def risk_event_bounds(risk) -> tuple[int, int]:
    """与列表的 [event_time, event_end_time + 1s) 一致，避免展示时间向上取整后再次扩窗。"""
    start = int(risk.event_time.timestamp() * 1000)
    if risk.event_end_time is None:
        return start, int(timezone.now().timestamp() * 1000) + 1
    return start, int(risk.event_end_time.timestamp() * 1000) + 1000


def event_partition_dates(start_ms: int, end_ms: int) -> tuple[str, str]:
    """参数为实际可能命中的首、末毫秒，包含两端。"""
    zone = timezone.get_default_timezone()
    return (
        datetime.fromtimestamp(start_ms / 1000, zone).strftime("%Y%m%d"),
        datetime.fromtimestamp(end_ms / 1000, zone).strftime("%Y%m%d"),
    )
