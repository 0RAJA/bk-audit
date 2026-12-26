"""按内部 scene 登记执行点。分区裁剪为 None 表示取决于配置、输入或表类型。"""
from dataclasses import dataclass


@dataclass(frozen=True)
class QueryChainSpec:
    chain_id: str
    module: str
    entry_points: str
    engine: str
    routing_mode: str
    table_source: str
    time_boundary_mode: str
    has_thedate_pruning: bool | None
    sort_and_pagination: str
    permission_boundary: str
    redaction_mode: str


# 每项三行依次描述入口与路由、表与时间范围、结果处理与授权。
# fmt: off
QUERY_CHAINS = (
    QueryChainSpec(
        "risk_event_detail", "risk", "Web/APIGW/MCP/Celery", "doris", "prefer_storage",
        "命名空间事件表", "含末秒或精确毫秒，支持排除上界", True,
        "时间和事件 ID 默认倒序，分页及计数", "风险访问权限或内部调用", "SearchDataParser",
    ),
    QueryChainSpec(
        "risk_event_mcp_batch", "risk", "MCP", "doris", "prefer_storage",
        "各风险所属命名空间事件表", "逐风险精确毫秒闭区间", True,
        "按风险独立倒序分页及计数", "逐风险授权与重叠排除", "SearchDataParser 和策略投影",
    ),
    QueryChainSpec(
        "risk_list", "risk", "Web/APIGW/MCP/Celery", "doris", "table_suffix",
        "风险表及关联事件表", "风险事件窗口含末秒", True,
        "请求排序及时间倒序，分页及计数", "风险列表数据权限", "无",
    ),
    QueryChainSpec(
        "risk_report_event_count", "risk", "Web/Celery", "doris", "table_suffix",
        "命名空间事件表", "风险事件窗口含末秒", True,
        "事件计数", "报告所属风险", "无",
    ),
    QueryChainSpec(
        "risk_report_event_aggregate", "risk", "Web/Celery", "doris", "table_suffix",
        "命名空间事件表", "风险事件窗口含末秒", True,
        "按函数聚合，首末值按时间排序", "报告所属风险", "无",
    ),
    QueryChainSpec(
        "risk_subscription", "risk", "Web/APIGW", "doris", "table_suffix",
        "事件、风险及策略关联表", "毫秒闭区间", True,
        "时间倒序，分页及计数", "启用的订阅令牌及订阅条件", "无",
    ),
    QueryChainSpec(
        "risk_manual_status", "risk", "Celery", "doris", "table_suffix",
        "风险表", "无时间过滤", False,
        "按风险 ID 分批核对", "内部同步任务", "无",
    ),
    QueryChainSpec(
        "risk_event_search", "risk", "Web/Celery", "es", "bk_log_index_set",
        "事件索引集", "ES 保留期截断", False,
        "按页查询或打开滚动游标", "手工事件核对及模型补拉", "SearchDataParser",
    ),
    QueryChainSpec(
        "risk_event_scroll", "risk", "Celery", "es", "bk_log_index_set",
        "事件索引集", "沿用首批时间窗口", False,
        "滚动游标", "模型补拉任务", "无",
    ),
    QueryChainSpec(
        "log_search", "query", "Web/Celery", "doris", "prefer_storage",
        "命名空间采集插件结果表", "毫秒闭区间", True,
        "请求排序，分页及计数", "系统日志检索权限或内部调用", "SearchDataParser",
    ),
    QueryChainSpec(
        "log_statistics", "query", "Web", "doris", "prefer_storage",
        "命名空间采集插件结果表", "毫秒闭区间", True,
        "统计、Top 5 及时间序列", "系统日志检索权限或内部调用", "无",
    ),
    QueryChainSpec(
        "log_es_search", "query", "Web/Celery", "es", "bk_log_index_set",
        "命名空间日志索引集", "检索按保留期和创建时间截断，巡检按上报时间", False,
        "ES 排序分页或巡检聚合", "日志检索权限或内部巡检", "检索使用 SearchDataParser，巡检无",
    ),
    QueryChainSpec(
        "ai_log_search", "query", "Web", "doris", "prefer_storage",
        "采集插件结果表", "毫秒闭区间", True,
        "请求排序，分页及计数", "用户授权系统范围", "SearchDataParser",
    ),
    QueryChainSpec(
        "ai_field_sample", "query", "Web", "doris", "prefer_storage",
        "采集插件结果表", "采样回溯窗口，毫秒闭区间", True,
        "最新 N 条", "已授权的单个系统", "无",
    ),
    QueryChainSpec(
        "log_tool_search", "query", "MCP", "doris", "prefer_storage",
        "采集插件结果表", "毫秒闭区间", True,
        "请求排序，分页及计数", "用户授权系统范围", "SearchDataParser",
    ),
    QueryChainSpec(
        "log_tool_field_metadata", "query", "Web/MCP", "doris", "prefer_storage",
        "采集插件结果表", "采样时间窗口，毫秒闭区间", True,
        "首屏采样", "用户授权系统范围", "SearchDataParser",
    ),
    QueryChainSpec(
        "log_tool_aggregation", "query", "MCP", "doris", "prefer_storage",
        "采集插件结果表", "毫秒闭区间", True,
        "分组、时序及 Top N", "系统授权及敏感字段前置校验", "无",
    ),
    QueryChainSpec(
        "log_subscription", "log_subscription", "Web/APIGW", "dynamic", "table_suffix",
        "订阅数据源结果表", "配置时间字段毫秒闭区间", False,
        "时间倒序，分页及计数", "订阅令牌及数据源范围", "字段黑名单",
    ),
    QueryChainSpec(
        "snapshot_storage_count", "databus", "Celery", "dynamic", "prefer_storage",
        "快照结果表", "无时间过滤", False,
        "全表计数", "内部快照校验任务", "无",
    ),
    QueryChainSpec(
        "log_flow_watermark", "databus", "Celery", "doris", "prefer_storage",
        "采集插件结果表", "按本地日期回溯，毫秒闭区间", True,
        "按采集器聚合水位", "内部采集检查任务", "无",
    ),
    QueryChainSpec(
        "strategy_rt_preview", "strategy_v2", "Web", "dynamic", "prefer_storage",
        "预览结果表元数据", "非资产表限定当天", None,
        "非资产按时间倒序，限制行数", "RTPreviewPermission 及系统范围", "无",
    ),
    QueryChainSpec(
        "sql_data_search", "tool", "Web/APIGW/MCP", "dynamic", "user_sql",
        "用户 SQL", "用户 SQL", None,
        "用户排序，分页及计数", "工具执行权限", "无",
    ),
    QueryChainSpec(
        "smart_page_sql", "tool", "Web/APIGW/MCP", "dynamic", "user_sql",
        "页面 SQL 模板", "模板指定", None,
        "模板指定", "工具执行权限", "无",
    ),
    QueryChainSpec(
        "api_tool_candidate", "tool", "Web/APIGW", "dynamic", "user_sql",
        "候选 SQL 模板", "模板指定", None,
        "模板指定", "已授权的候选来源", "仅投影候选值和标签",
    ),
)
# fmt: on
