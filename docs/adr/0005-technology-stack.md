# 分开管理实验控制程序与被测业务

Windows 上的 Python 3 控制程序编排 Docker Compose，用 SQLite 保存方案和历史，重新创建业务容器时仍能保留实验记录。被测服务使用 Java 21 和 Spring Boot，按方案启用 PostgreSQL 17、Redis 7、RabbitMQ 4、Nginx 和 MinIO，业务容器无需管理 Docker 的权限。中文页面采用 Vue 3、TypeScript、Vite、Vue Flow 和 ECharts，整合 k6 压测、Prometheus 指标和 OpenTelemetry 送至 Jaeger 的抽样链路。
