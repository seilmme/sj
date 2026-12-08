# 基于 Spark 的城市空气质量监测预测系统

Spark 3.3.2 + Spark MLlib + Flask + ECharts + MySQL 8 + Parquet + APScheduler
运行形态：**Windows 宿主管入口，WSL2 Ubuntu 内跑 MySQL 与 Flask**。

## 快速启动（已部署环境）

```cmd
:: 1. 双击 start.cmd，或执行：
wsl -u root bash /data/start_services.sh
```

等待日志出现 `MySQL ready` 与 `Flask 服务启动` 后，浏览器打开 <http://localhost:5000>，
用 `admin / admin123` 登录。**窗口保持打开，Ctrl+C 即停止服务。**

## 改完代码后

```cmd
wsl -u root bash /mnt/e/gingz/biyesheji/deploy/sync.sh --start
```

`sync.sh` 把 `src/` 与 `deploy/*.sh` 同步进 WSL 的 `/data`，做语法校验后可直接启动。

## 首次部署

1. 确认 WSL2 + JDK11 + Miniconda `airq`(3.10) + MySQL 8.4 就绪；
2. 把 `PRSA_data_2010.1.1-2014.12.31.csv` 放进 `/data/raw/`；
3. `wsl -u root bash /data/run_pipeline.sh`（建库 → ETL → 特征 → 训练 → 预测）；
4. `python scripts/06_setup_auth.py`，再 `wsl -u root bash /data/run_recent.sh`（近期真实数据）；
5. `wsl -u root bash /data/verify.sh`，末尾应为 `ALL_APIS_OK`。

## 完整说明

- 部署、启动、停止、定时任务、故障排查：**`docs/服务启动说明书.md`**
- 模块与目录详解：`docs/空气质量监测系统-系统运行指南.md`
- 设计文档：`docs/开发设计文档.md`

## 关键约束

- `02_feature.py` 会 TRUNCATE `ads_pm25_trend` / `ads_calendar`，重跑后必须紧接 `05_recent_pipeline.py`；
- WSL 无 systemd，MySQL 只能由脚本 `setsid mysqld` 拉起，不要 `service mysql start`；
- 前端静态资源改动后需更新 `templates/index.html` 中三处 `v='YYYYMMDDHH'`。
