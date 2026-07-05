# 🧪 AI 驱动的 JMeter 性能测试工具

基于 **通义千问大模型**，自动完成 JMeter 性能测试中的两大核心环节：**脚本生成** 和 **结果分析**。

## ✨ 功能

| 功能 | 说明 | 输入 | 输出 |
|------|------|------|------|
| 🔧 脚本生成 | AI 自动生成 JMeter .jmx 脚本 | API URL + 请求方法 + 并发参数 | 标准 .jmx 文件 |
| 📊 结果分析 | AI 自动分析 JMeter .jtl 日志 | JMeter 压测结果文件 | 性能瓶颈分析 + 优化建议 |

## 🏗️ 技术栈

- **Python** 3.8+
- **通义千问 qwen-plus**（DashScope SDK）
- **lxml**（XML 格式验证，可选）
- 标准库：argparse、csv、re

## 📁 项目结构

```
jmeter-ai-tools/
├── script_generator.py    # 脚本生成模块（AI → .jmx）
├── result_analyzer.py     # 结果分析模块（.jtl + AI → 报告）
├── main.py                # 统一 CLI 入口
├── requirements.txt       # Python 依赖
└── README.md              # 本文件
```

## 🚀 安装

```bash
pip install -r requirements.txt
```

## 🔑 配置 API Key

```bash
# Linux / macOS
export DASHSCOPE_API_KEY="sk-xxxxxxxx"

# Windows PowerShell
$env:DASHSCOPE_API_KEY="sk-xxxxxxxx"
```

> 前往 [DashScope 控制台](https://dashscope.console.aliyun.com/) 申请 API Key。

---

## 📖 使用指南

### 方式一：统一入口（推荐）

```bash
# 生成 JMeter 压测脚本
python main.py generate --url https://httpbin.org/post --method POST --concurrency 50

# 分析 JMeter 压测结果
python main.py analyze --jtl result.jtl --sample 50 --save
```

### 方式二：独立模块

```bash
# 生成脚本
python script_generator.py --url https://api.example.com/login --method POST --concurrency 100 --loops 20

# 分析结果
python result_analyzer.py --jtl result.jtl --sample 50 --save
```

---

## 🔧 脚本生成 — 参数说明

| 参数 | 简写 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--url` | `-u` | ✅ | — | 目标 API 地址 |
| `--method` | `-m` | ❌ | GET | HTTP 方法 |
| `--concurrency` | `-c` | ❌ | 100 | 并发用户数 |
| `--loops` | `-l` | ❌ | 10 | 每用户循环次数 |
| `--ramp-up` | `-r` | ❌ | 5 | Ramp-Up 时间（秒） |

生成的 .jmx 文件包含：ThreadGroup、HTTP Sampler、Header Manager、Aggregate Report、View Results Tree。

## 📊 结果分析 — 参数说明

| 参数 | 简写 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--jtl` | `-j` | ✅ | — | .jtl 文件路径 |
| `--sample` | `-s` | ❌ | 100 | 采样百分比 |
| `--save` | — | ❌ | False | 保存 Markdown 报告 |

### 分析指标

- 响应时间：平均值、中位数、P90、P95、P99、最小/最大值
- 吞吐量（TPS）
- 错误率
- 请求标签分布

### AI 分析输出

1. **整体性能评估** — 优秀 / 良好 / 一般 / 较差
2. **瓶颈分析** — 数据库慢、网络延迟、代码逻辑等
3. **优化建议** — 3-5 条具体可执行建议（含优先级）

---

## 🔄 完整使用流程

```bash
# 1. 配置 API Key
export DASHSCOPE_API_KEY="sk-xxx"

# 2. 生成 JMeter 脚本
python main.py generate --url https://your-api.com/endpoint --method POST --concurrency 100

# 3. 用 JMeter 执行生成的脚本（非 GUI 模式）
jmeter -n -t jmeter_script_20250101_120000.jmx -l result.jtl

# 4. AI 分析结果
python main.py analyze --jtl result.jtl --save
```

---

## 📝 AI 生成的 JMX 示例结构

```
jmeterTestPlan
├── TestPlan（测试计划）
├── ThreadGroup（线程组：并发数、循环次数、Ramp-Up）
│   ├── HTTPSamplerProxy（HTTP 请求：URL、方法、参数）
│   ├── HeaderManager（请求头：Content-Type 等）
│   ├── ResultCollector（聚合报告）
│   └── ViewResultsFullVisualizer（查看结果树）
```

---

## ⚠️ 注意事项

1. **API Key 安全**：不要将 API Key 硬编码在代码中，使用环境变量
2. **高并发注意**：测试前确认目标服务的压测策略，避免对生产环境造成影响
3. **大文件分析**：JTL 文件超过 100MB 时建议设置 `--sample 10` 使用采样分析
4. **JMX 验证**：建议安装 `lxml` 以启用 XML 格式验证（`pip install lxml`）
5. **大模型随机性**：相同输入可能产生略有不同的输出，属于正常现象

## 📄 License

MIT
