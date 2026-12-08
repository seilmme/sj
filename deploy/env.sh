#!/bin/bash
# 空气质量监测系统 - 环境变量集中设置
# 用法： source /data/env.sh
export JAVA_HOME=/usr/lib/jvm/java-11-openjdk-amd64
export SPARK_HOME=/opt/miniconda3/envs/airq/lib/python3.10/site-packages/pyspark
export PYSPARK_PYTHON=/opt/miniconda3/envs/airq/bin/python
export PYSPARK_DRIVER_PYTHON=/opt/miniconda3/envs/airq/bin/python
export PATH="/opt/miniconda3/envs/airq/bin:$PATH"
