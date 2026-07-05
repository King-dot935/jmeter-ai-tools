"""
result_analyzer.py — AI 自动分析 JMeter 压测结果

功能：
- 读取 JMeter 生成的 .jtl 日志文件（CSV 格式）
- 提取关键性能指标（响应时间、错误率、吞吐量等）
- 调用通义千问大模型分析性能瓶颈并给出优化建议

使用方式：
    命令行：python result_analyzer.py --jtl result.jtl --sample 50
    代码调用：analyze_jtl("result.jtl", sample_percent=50)
"""

import os
import re
import sys
import csv
import math
import random
import argparse
import logging
import textwrap
from datetime import datetime
from collections import defaultdict
from typing import List, Dict, Tuple, Optional

# DashScope SDK
import dashscope

# ============================================================
# 日志配置
# ============================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# ============================================================
# API Key 配置（从环境变量读取）
# ============================================================
DASHSCOPE_API_KEY = os.environ.get("DASHSCOPE_API_KEY", "")

# ============================================================
# 最大 Token 限制（避免超出大模型上下文窗口）
# ============================================================
MAX_SAMPLES_FOR_AI = 200  # 发送给 AI 的最大样本行数


def _parse_jtl(jtl_file_path: str, sample_percent: int = 100) -> Dict:
    """
    解析 JMeter .jtl 文件，提取关键性能指标。

    参数：
    - jtl_file_path: .jtl 文件路径
    - sample_percent: 采样百分比（1-100），用于大文件分析

    返回：
    - 包含原始数据和统计指标的字典：
      {
        "file_path": str,
        "total_samples": int,
        "sampled_count": int,
        "error_count": int,
        "error_rate": float,
        "elapsed_times": [float, ...],
        "labels": {label: count, ...},
        "stats": {
          "avg": float, "median": float, "p90": float,
          "p95": float, "p99": float, "min": float, "max": float,
          "throughput": float, "total_bytes": int,
        },
        "error_samples": [(label, code, msg), ...],
        "sample_rows": [dict, ...],  # 抽样后的原始行（供 AI 分析用）
      }
    """
    if not os.path.isfile(jtl_file_path):
        raise FileNotFoundError(f"文件不存在: {jtl_file_path}")

    if not 1 <= sample_percent <= 100:
        raise ValueError(f"sample_percent 必须在 1~100 之间，当前值: {sample_percent}")

    logger.info("=" * 60)
    logger.info(f"📂 正在解析 JTL 文件: {jtl_file_path}")
    logger.info(f"   采样比例: {sample_percent}%")

    # ---- 第一遍：读取所有行，获取总行数 ----
    all_rows = []
    with open(jtl_file_path, 'r', encoding='utf-8', errors='replace') as f:
        reader = csv.DictReader(f)
        for row in reader:
            all_rows.append(row)

    total_samples = len(all_rows)
    logger.info(f"   总样本数: {total_samples}")

    if total_samples == 0:
        raise ValueError("JTL 文件为空，没有样本数据")

    # ---- 采样 ----
    if sample_percent < 100:
        sample_size = max(1, int(total_samples * sample_percent / 100))
        sampled_rows = random.sample(all_rows, sample_size)
        logger.info(f"   采样后数量: {len(sampled_rows)}")
    else:
        sampled_rows = all_rows

    # ---- 第二遍：计算指标 ----
    elapsed_times = []
    error_count = 0
    total_bytes = 0
    label_counts = defaultdict(int)
    error_samples = []  # 保存前 10 个错误样本
    success_count = 0

    # JMeter 可能使用不同的列名，尝试适配
    # 常见列名: timeStamp, elapsed, label, responseCode, responseMessage, success, bytes, ...
    for row in sampled_rows:
        try:
            elapsed = float(row.get('elapsed', 0))
            elapsed_times.append(elapsed)
        except (ValueError, KeyError):
            continue

        # 判断成功/失败
        success_val = row.get('success', 'true').lower().strip()
        if success_val in ('false', 'f', '0', 'no'):
            error_count += 1
            if len(error_samples) < 10:
                error_samples.append((
                    row.get('label', 'Unknown'),
                    row.get('responseCode', 'N/A'),
                    row.get('responseMessage', 'N/A')[:200],
                ))
        else:
            success_count += 1

        # 字节数
        try:
            total_bytes += int(row.get('bytes', 0))
        except (ValueError, KeyError):
            pass

        # 标签统计
        label = row.get('label', 'Unknown')
        label_counts[label] += 1

    sampled_count = len(elapsed_times)
    if sampled_count == 0:
        raise ValueError("无法从 JTL 文件中解析出有效的 elapsed 数据")

    # ---- 计算统计指标 ----
    elapsed_times.sort()
    n = len(elapsed_times)

    avg = sum(elapsed_times) / n
    median = elapsed_times[n // 2] if n % 2 == 1 else (
        elapsed_times[n // 2 - 1] + elapsed_times[n // 2]) / 2
    p90_idx = int(n * 0.9)
    p95_idx = int(n * 0.95)
    p99_idx = int(n * 0.99)
    p90 = elapsed_times[min(p90_idx, n - 1)]
    p95 = elapsed_times[min(p95_idx, n - 1)]
    p99 = elapsed_times[min(p99_idx, n - 1)]
    min_val = elapsed_times[0]
    max_val = elapsed_times[-1]

    # 吞吐量 TPS = 总请求数 / 总时间
    # 总时间 = 最后一个请求的时间戳 - 第一个请求的时间戳（近似）
    total_duration_ms = max_val - min_val if n > 1 else 1000
    total_duration_s = max(total_duration_ms / 1000, 0.001)
    throughput = n / total_duration_s  # 每秒请求数

    error_rate = (error_count / sampled_count * 100) if sampled_count > 0 else 0

    stats = {
        "avg": round(avg, 2),
        "median": round(median, 2),
        "p90": round(p90, 2),
        "p95": round(p95, 2),
        "p99": round(p99, 2),
        "min": round(min_val, 2),
        "max": round(max_val, 2),
        "throughput": round(throughput, 2),
        "total_bytes": total_bytes,
    }

    # ---- 从原始数据中抽样给 AI 的样本行 ----
    ai_sample = sampled_rows[:MAX_SAMPLES_FOR_AI]

    result = {
        "file_path": jtl_file_path,
        "total_samples": total_samples,
        "sampled_count": sampled_count,
        "error_count": error_count,
        "error_rate": round(error_rate, 2),
        "elapsed_times_count": n,
        "labels": dict(label_counts),
        "stats": stats,
        "error_samples": error_samples,
        "sample_rows": ai_sample,
    }

    logger.info("   ✅ 解析完成")
    logger.info(f"   平均响应时间: {stats['avg']}ms")
    logger.info(f"   中位数: {stats['median']}ms")
    logger.info(f"   90% 响应时间: {stats['p90']}ms")
    logger.info(f"   吞吐量: {stats['throughput']} req/s")
    logger.info(f"   错误率: {error_rate:.2f}%")

    return result


def _build_analysis_prompt(metrics: Dict) -> str:
    """
    构建发送给 AI 的性能分析 Prompt。

    参数：
    - metrics: _parse_jtl 返回的指标字典

    返回：
    - Prompt 字符串
    """
    stats = metrics["stats"]

    # 整理请求标签分布
    label_info = "\n".join(
        f"  - {label}: {count} 次"
        for label, count in sorted(
            metrics["labels"].items(), key=lambda x: x[1], reverse=True
        )[:10]
    )

    # 整理错误样本
    error_info = ""
    if metrics["error_samples"]:
        error_info = "\n".join(
            f"  - 标签: {s[0]}, 响应码: {s[1]}, 消息: {s[2]}"
            for s in metrics["error_samples"][:5]
        )
    else:
        error_info = "  无错误"

    prompt = textwrap.dedent(f"""
你是一名资深的性能测试专家，拥有丰富的系统性能调优经验。

请根据以下 JMeter 压测结果数据，进行全面的性能分析。

=== 压测概览 ===
- 总请求数: {metrics['total_samples']}
- 分析样本数: {metrics['sampled_count']}
- 错误数: {metrics['error_count']}
- 错误率: {metrics['error_rate']}%

=== 响应时间指标（单位：毫秒） ===
- 平均值 (Avg): {stats['avg']}ms
- 中位数 (Median): {stats['median']}ms
- 最小值 (Min): {stats['min']}ms
- 最大值 (Max): {stats['max']}ms
- 90% 响应时间 (P90): {stats['p90']}ms
- 95% 响应时间 (P95): {stats['p95']}ms
- 99% 响应时间 (P99): {stats['p99']}ms

=== 吞吐量 ===
- TPS（每秒事务数）: {stats['throughput']} req/s
- 总传输字节: {stats['total_bytes']} bytes

=== 请求标签分布 ===
{label_info}

=== 错误详情（前 5 条） ===
{error_info}

=== 分析要求 ===
请按以下结构输出分析结果：

【整体性能评估】
- 用一句话给出总体评价（优秀 / 良好 / 一般 / 较差 / 严重问题）
- 分析响应时间的分布特征（如 P99 与平均值差距大的原因）

【瓶颈分析】
- 列出 2-4 个可能的性能瓶颈
- 每个瓶颈说明具体的判断依据（基于数据中的哪些指标）

【优化建议】
- 给出 3-5 条具体可执行的优化建议
- 每条建议包含：优先级（高/中/低）、具体措施、预期效果
- 建议要可落地，避免泛泛而谈
""").strip()

    return prompt


def analyze_jtl(jtl_file_path: str, sample_percent: int = 100,
                save_report: bool = False) -> str:
    """
    分析 JMeter .jtl 日志文件，输出 AI 性能分析结果。

    参数：
    - jtl_file_path: JMeter .jtl 文件路径（必填）
    - sample_percent: 采样百分比（1-100），大文件建议设 10-50
    - save_report: 是否保存 Markdown 报告文件

    返回：
    - AI 分析结果的文本

    异常：
    - FileNotFoundError: JTL 文件不存在
    - ValueError: API Key 未配置或参数无效
    - RuntimeError: API 调用失败
    """
    # ---- 参数校验 ----
    if not DASHSCOPE_API_KEY:
        raise ValueError(
            "DashScope API Key 未配置！"
            "请设置环境变量: export DASHSCOPE_API_KEY='sk-xxx'"
        )

    if not 1 <= sample_percent <= 100:
        raise ValueError(f"sample_percent 必须在 1~100 之间，当前值: {sample_percent}")

    # ---- 解析 JTL 文件 ----
    logger.info("📊 正在解析 JTL 文件...")
    metrics = _parse_jtl(jtl_file_path, sample_percent)

    # ---- 构建 Prompt 并调用 AI ----
    prompt = _build_analysis_prompt(metrics)
    dashscope.api_key = DASHSCOPE_API_KEY

    logger.info("📡 正在调用通义千问 API (qwen-plus) 进行性能分析...")

    try:
        response = dashscope.Generation.call(
            model="qwen-plus",
            messages=[{"role": "user", "content": prompt}],
            result_format="message",
            max_tokens=2048,
            temperature=0.3,
        )

        if response.status_code != 200:
            raise RuntimeError(
                f"API 返回错误 (code={response.status_code}): {response.message}"
            )

        analysis = response.output.choices[0].message.content
        logger.info(f"✅ AI 分析完成，返回 {len(analysis)} 字符")

    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"API 调用异常: {type(e).__name__}: {str(e)}") from e

    # ---- 组装完整输出 ----
    stats = metrics["stats"]
    full_report = textwrap.dedent(f"""
{'=' * 60}
📊 JMeter 性能测试分析报告
{'=' * 60}

--- 原始统计数据 ---
文件: {jtl_file_path}
总样本数: {metrics['total_samples']}
分析样本数: {metrics['sampled_count']}（采样 {sample_percent}%）
错误数: {metrics['error_count']}（错误率: {metrics['error_rate']}%）

响应时间 (ms):
  平均: {stats['avg']} | 中位数: {stats['median']}
  P90: {stats['p90']} | P95: {stats['p95']} | P99: {stats['p99']}
  最小: {stats['min']} | 最大: {stats['max']}

吞吐量: {stats['throughput']} req/s

--- AI 性能分析 ---
{analysis}
{'=' * 60}
""").strip()

    # ---- 输出到终端 ----
    print(full_report)

    # ---- 保存 Markdown 报告（可选） ----
    if save_report:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_path = os.path.join(os.getcwd(), f"perf_report_{timestamp}.md")
        with open(report_path, 'w', encoding='utf-8') as f:
            f.write(f"# JMeter 性能测试分析报告\n\n")
            f.write(f"**文件**: `{jtl_file_path}`  \n")
            f.write(f"**总样本数**: {metrics['total_samples']}  \n")
            f.write(f"**错误率**: {metrics['error_rate']}%  \n\n")
            f.write(f"## 统计数据\n\n")
            f.write(f"| 指标 | 值 |\n|------|----|\n")
            f.write(f"| 平均响应时间 | {stats['avg']}ms |\n")
            f.write(f"| 中位数 | {stats['median']}ms |\n")
            f.write(f"| P90 | {stats['p90']}ms |\n")
            f.write(f"| P95 | {stats['p95']}ms |\n")
            f.write(f"| P99 | {stats['p99']}ms |\n")
            f.write(f"| 最小 | {stats['min']}ms |\n")
            f.write(f"| 最大 | {stats['max']}ms |\n")
            f.write(f"| 吞吐量 | {stats['throughput']} req/s |\n\n")
            f.write(f"## AI 分析\n\n{analysis}\n")
        logger.info(f"💾 报告已保存: {report_path}")

    return full_report


# ============================================================
# 命令行入口
# ============================================================

def main():
    """命令行入口函数"""
    parser = argparse.ArgumentParser(
        description="📊 AI 自动分析 JMeter 压测结果",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""
示例用法:
  python result_analyzer.py --jtl result.jtl
  python result_analyzer.py --jtl result.jtl --sample 50
  python result_analyzer.py --jtl result.jtl --sample 10 --save
        """).strip(),
    )

    parser.add_argument(
        "--jtl", "-j",
        required=True,
        help="JMeter 生成的 .jtl 文件路径（必填）",
    )
    parser.add_argument(
        "--sample", "-s",
        type=int,
        default=100,
        help="采样百分比 1-100（默认 100%% 全量分析，大文件建议 10-50）",
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="是否保存 Markdown 报告文件",
    )

    args = parser.parse_args()

    try:
        analyze_jtl(
            jtl_file_path=args.jtl,
            sample_percent=args.sample,
            save_report=args.save,
        )
    except FileNotFoundError as e:
        print(f"\n❌ 文件错误: {e}", file=sys.stderr)
        sys.exit(1)
    except ValueError as e:
        print(f"\n❌ 参数错误: {e}", file=sys.stderr)
        sys.exit(1)
    except RuntimeError as e:
        print(f"\n❌ 执行失败: {e}", file=sys.stderr)
        sys.exit(2)
    except Exception as e:
        print(f"\n❌ 未知错误: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()
