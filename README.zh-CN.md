# `openapideck`
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-chuanfeng-he-openapideck-de1a36db/badge.svg)](https://www.tensorblock.co/mcp/servers/github-chuanfeng-he-openapideck-de1a36db)


<p align="center">
  <img src="assets/badge.svg" alt="openapideck badge" />
</p>

> **零外部依赖的 OpenAPI 3.0 / 3.1 全栈飞行甲板（Flight-Deck）**：即时有状态本地 Mock REST 服务器、破坏性契约变更审计引擎、暗黑模式交互式 API 浏览器与策略受控的 `stdio` MCP 桥接器。

**[English](README.md) | [简体中文](README.zh-CN.md)**

<p align="center">
  <img src="assets/demo.svg" alt="openapideck 暗黑模式飞行甲板总览" width="880" />
</p>

---

## 核心特性

`openapideck`（别名 `oasdeck`）基于纯 Python（`>=3.10`）标准库构建，**在 Python 3.11+ 上零外部运行时依赖**，将四大核心 API 工程工作流合二为一：

1. **零依赖 OpenAPI 3.0 / 3.1 加载与循环 `$ref` 解析（`spec_loader.py`）** — 原生解析 JSON、带注释与尾随逗号的 JSONC 以及缩进子集 YAML，内置 `$ref` 循环引用保护（防止递归 Schema 栈溢出）。
2. **破坏性契约演进对比与规范体检（`openapideck diff` / `openapideck lint`）** — 覆盖 `OAS001`–`OAS008` 八大规则，精准捕获接口删除、新增必填参数/属性、不兼容类型/枚举/可空性漂移、`2xx` 响应字段丢失、鉴权范围收紧及 AI Agent 未受限输入，并输出终端报告、JSON、PR Markdown 评论及 `880x520` 暗黑玻璃质感矢量 SVG。
3. **有状态 Schema 感知本地 Mock 服务器（`openapideck mock`）** — 基于 Schema 确定性合成逼真数据（`uuid`、`email`、`date-time`、`uri`、`enum`、语义字段名），自动在内存中持久化 `POST` / `GET` / `PATCH` / `PUT` / `DELETE` CRUD 集合状态，对违约请求返回结构化 **`422` 契约校验诊断**，并支持 `--chaos-rate` 与 `--latency-ms` 混沌故障注入。
4. **零构建暗黑模式交互式浏览器与策略受控 MCP 服务（`openapideck studio` / `openapideck mcp`）** — 本地 `127.0.0.1` 实时交互调试（或 `--export-html deck.html` 导出单文件纯静态离线交互页面），并通过默认只读（仅允许 `GET`）、内置 SSRF 防护与鉴权请求头自动脱敏的 `stdio` MCP 服务安全对接 Claude Code、Cursor 与 Codex。

---

## 快速上手

```bash
pip install openapideck

# 一键运行内置 Acme Cloud Fleet API v1.0 / v2.0 演示审计
openapideck --demo

# 对比两个 OpenAPI 版本并导出 Markdown 与 880x520 矢量 SVG 报告
openapideck diff --demo --format markdown --svg contract-map.svg

# 启动有状态本地 CRUD Mock 服务器（可选混沌注入与延迟模拟）
openapideck mock --demo --port 8000 --chaos-rate 0.1 --latency-ms 50

# 启动暗黑模式交互式 API 飞行甲板（或导出单文件离线 HTML）
openapideck studio --demo --port 8080
openapideck studio --demo --export-html deck.html

# 启动默认只读策略受控的 stdio MCP 服务器
openapideck mcp --demo
```

---

## 规则目录（`OAS001`–`OAS008`）

| 规则 ID | 严重级别 | 类型 | 检测说明 |
| :--- | :--- | :--- | :--- |
| `OAS001` | **CRITICAL** | 破坏性变更 | 删除已文档化的 HTTP 路径或 HTTP 方法。 |
| `OAS002` | **CRITICAL** | 破坏性变更 | 新增必填（`required`）查询/请求头/路径参数，或新增必填 `requestBody` JSON 属性。 |
| `OAS003` | **HIGH** | 破坏性变更 | 请求或响应字段发生不兼容类型变更（如 `integer` -> `string`）、请求 `enum` 收窄或响应字段变为 `nullable`。 |
| `OAS004` | **HIGH** | 破坏性变更 | 删除已文档化的 `2xx` 成功响应状态码或移除 `2xx` 响应 JSON 字段。 |
| `OAS005` | **MEDIUM** | 破坏性变更 | 为原先公开的接口新增强制鉴权方案，或收紧 OAuth2/OIDC 权限 Scope。 |
| `OAS006` | **LOW** | 规范体检 | 缺失或重复 `operationId`（影响 SDK 与 MCP 工具确定性命名）。 |
| `OAS007` | **MEDIUM** | Agent 安全 | 请求中的 `string`（缺少 `maxLength`/`enum`）或 `array`（缺少 `maxItems`）未设上限。 |
| `OAS008` | **LOW** | 规范体检 | 未声明任何 `4xx`/`5xx`/`default` 结构化错误响应 Schema。 |

---

## 开源许可

基于 [MIT License](LICENSE) 开源发布。
