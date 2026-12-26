"""风险详情、对外查询、导出和工单共用的 Doris 事件查询。"""
import json

from django.conf import settings
from django.utils.translation import gettext
from rest_framework import serializers

from api.bk_base.constants import StorageType
from apps.exceptions import MetaConfigNotExistException
from apps.meta.constants import ConfigLevelChoices
from apps.meta.models import GlobalMetaConfig
from apps.meta.utils.fields import FIELD_TYPE_LONG
from core.constants import OrderTypeChoices
from core.sql.builder.identifiers import IDENTIFIER_PATTERN
from core.sql.constants import Operator
from services.web.bkbase import query as bkbase_query
from services.web.databus.constants import DORIS_EVENT_BKBASE_RT_ID_KEY
from services.web.query.search_data import SearchDataParser
from services.web.query.utils.doris import DorisQuerySQLBuilder
from services.web.query.utils.time_range import parse_log_time
from services.web.risk.constants import (
    ES_SEARCH_ORIGIN_FIELDS,
    IGNORE_SEARCH_ALL_FILTER_FIELDS,
    EventMappingFields,
)
from services.web.risk.utils.event_time import event_partition_dates, risk_event_bounds


class RiskEventDorisQueryService:
    """仅接受事件表的顶层字段。SQL 的标识符校验和字符串转义复用日志查询构造器。"""

    fields = {field.field_name: field.field_type for field in EventMappingFields().fields}

    @staticmethod
    def _table(namespace: str) -> str:
        table = GlobalMetaConfig.get(
            config_key=DORIS_EVENT_BKBASE_RT_ID_KEY,
            config_level=ConfigLevelChoices.NAMESPACE.value,
            instance_key=namespace or settings.DEFAULT_NAMESPACE,
        )
        table = table.strip().removesuffix(".doris") if isinstance(table, str) else ""
        if not IDENTIFIER_PATTERN.fullmatch(table):
            raise MetaConfigNotExistException(message=gettext("风险事件 Doris 结果表配置无效。"))
        return table

    @staticmethod
    def _condition(name, operator, values):
        return {"field": {"raw_name": name}, "operator": operator, "filters": values}

    @classmethod
    def _filters(cls, fields: dict) -> list:
        conditions = []
        for name, value in fields.items():
            if name in IGNORE_SEARCH_ALL_FILTER_FIELDS or (name == "query_string" and value == ""):
                continue
            if name not in cls.fields or type(value) not in (str, int):
                raise serializers.ValidationError({name: gettext("不支持的事件筛选字段或取值。")})
            values = [str(value)] if name in ES_SEARCH_ORIGIN_FIELDS else [v for v in str(value).split(",") if v]
            if not values:
                raise serializers.ValidationError({name: gettext("事件筛选值不能为空。")})
            if cls.fields[name] == FIELD_TYPE_LONG:
                try:
                    values = [int(v) for v in values]
                except ValueError as exc:
                    raise serializers.ValidationError({name: gettext("事件筛选值必须是整数。")}) from exc
            conditions.append(cls._condition(name, Operator.EQ if len(values) == 1 else Operator.INCLUDE, values))
        return conditions

    @classmethod
    def _order(cls, sort_list: str) -> list:
        if not isinstance(sort_list, str):
            raise serializers.ValidationError({"sort_list": gettext("排序参数必须是逗号分隔的字段名。")})
        order = {}
        for item in sort_list.split(","):
            if not item:
                continue
            field = item.removeprefix("-")
            if field != "dtEventTimeStamp" and field not in cls.fields:
                raise serializers.ValidationError({"sort_list": gettext("不支持的事件排序字段。")})
            order[field] = OrderTypeChoices.DESC if item.startswith("-") else OrderTypeChoices.ASC
        order.setdefault("dtEventTimeStamp", OrderTypeChoices.DESC)
        order.setdefault("event_id", order["dtEventTimeStamp"])
        return [{"order_field": name, "order_type": direction} for name, direction in order.items()]

    @classmethod
    def search(
        cls,
        namespace,
        start_time,
        end_time,
        page,
        page_size,
        *,
        include_end_time=True,
        sort_list="",
        risk=None,
        **fields
    ):
        try:
            start, end = parse_log_time(start_time), parse_log_time(end_time)
        except (ValueError, TypeError, OverflowError) as exc:
            raise serializers.ValidationError(gettext("时间格式不合法。")) from exc
        start_ms = int(start.timestamp() * 1000)
        stop_ms = int(end.timestamp() * 1000)
        if serializers.BooleanField().run_validation(include_end_time):
            stop_ms += 1 if end.microsecond else 1000
        if risk is not None:
            risk_start, risk_stop = risk_event_bounds(risk)
            start_ms, stop_ms = max(start_ms, risk_start), min(stop_ms, risk_stop)

        filters = cls._filters(fields)
        order = cls._order(sort_list)
        if start > end or start_ms >= stop_ms:
            return {"page": page, "num_pages": 0, "total": 0, "results": []}

        builder = cls.build_query(cls._table(namespace), start_ms, stop_ms, page, page_size, filters, order)
        data, count = bkbase_query.query_sync_bulk(
            [
                {"sql": sql, "prefer_storage": StorageType.DORIS.value}
                for sql in (builder.build_data_sql(), builder.build_count_sql())
            ],
            scene="risk_event_detail",
        )
        counts = count.get("list") or []
        total = int(counts[0]["count"]) if counts else 0
        rows = data.get("list") or []
        cls.normalize_rows(rows)
        results = SearchDataParser().parse_data(rows)
        return {"page": page, "num_pages": (total + page_size - 1) // page_size, "total": total, "results": results}

    @classmethod
    def build_query(cls, table, start_ms, stop_ms, page, page_size, filters, order):
        """单风险及批量查询共用分区和毫秒半开窗口。"""
        start_date, end_date = event_partition_dates(start_ms, stop_ms - 1)
        conditions = [
            cls._condition("thedate", Operator.GTE, [start_date]),
            cls._condition("thedate", Operator.LTE, [end_date]),
            cls._condition("dtEventTimeStamp", Operator.GTE, [start_ms]),
            cls._condition("dtEventTimeStamp", Operator.LT, [stop_ms]),
            *filters,
        ]
        return DorisQuerySQLBuilder(table, conditions, order, page, page_size)

    @staticmethod
    def normalize_rows(rows):
        for row in rows:
            if "dteventtimestamp" in row:
                row["dtEventTimeStamp"] = row.pop("dteventtimestamp")
            # 在嵌套字段脱敏前统一对象类型，非法 JSON 不能作为未遮罩的原文返回。
            if "event_data" in row:
                value = row["event_data"]
                if isinstance(value, str):
                    try:
                        value = json.loads(value)
                    except ValueError:
                        value = None
                row["event_data"] = value if isinstance(value, dict) else {}
