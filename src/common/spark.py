# -*- coding: utf-8 -*-
"""
SparkSession 公共构建器（设计文档 §3.4 公共支撑层）

原先 02 / 03 / 04 / 05 四个脚本各写一遍 builder 链，参数还不一致
（05 多设了时区，03 没开 arrow），这里收敛为统一入口：

    from common.spark import build_spark
    spark = build_spark("AirTrain")
    spark = build_spark("AirRecentPipeline", conf={"spark.sql.session.timeZone": "Asia/Shanghai"})

注意：默认配置**不设置** spark.sql.session.timeZone。
历史链路（01→02→03→04）的 Parquet 是在 JVM 默认时区（UTC）下写成的，
贸然统一改成 Asia/Shanghai 会让存量时间戳整体偏移 8 小时；
只有近期管线（05）的历史口径本来就是 Asia/Shanghai，才显式传入。
"""
DEFAULT_CONF = {
    "spark.driver.memory": "2g",
    "spark.sql.shuffle.partitions": "4",
    "spark.sql.execution.arrow.pyspark.enabled": "true",
    # 关掉控制台进度条，量化日志更干净（与 logging 输出不打架）
    "spark.ui.showConsoleProgress": "false",
}


def build_spark(app_name, master="local[*]", log_level="WARN", conf=None):
    """创建（或复用）SparkSession 并统一设置日志级别。"""
    # 延迟导入：本模块被无 pyspark 的环境（如本地 Windows 调试）import 时不报错
    from pyspark.sql import SparkSession

    merged = dict(DEFAULT_CONF)
    if conf:
        merged.update(conf)

    builder = SparkSession.builder.appName(app_name).master(master)
    for k, v in merged.items():
        builder = builder.config(k, str(v))
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel(log_level)
    return spark
