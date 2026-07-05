"""
script_generator.py — AI 自动生成 JMeter 压测脚本

功能：
- 根据用户提供的 API 信息，调用通义千问大模型
- 生成符合 JMeter 规范的 .jmx 脚本文件（XML 格式）
- 自动验证 XML 格式并提供修复建议

使用方式：
    命令行：python script_generator.py --url https://api.example.com/test --method POST --concurrency 50
    代码调用：generate_jmeter_script("https://api.example.com/test", method="GET", concurrency=100)
"""

import os
import re
import sys
import time
import argparse
import logging
import textwrap
from datetime import datetime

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


def _build_jmx_prompt(api_url: str, method: str, concurrency: int,
                      loops: int, ramp_up: int) -> str:
    """
    构建发送给大模型的 Prompt，要求生成 JMX 脚本。

    参数：
    - api_url: 目标 API 地址
    - method: HTTP 请求方法
    - concurrency: 并发用户数
    - loops: 每个用户循环次数
    - ramp_up: 启动所有线程的时长（秒）

    返回：
    - 构造好的 Prompt 字符串
    """
    # 解析 URL 的各个部分
    from urllib.parse import urlparse
    parsed = urlparse(api_url)
    domain = parsed.hostname or "example.com"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    protocol = parsed.scheme or "https"
    path = parsed.path or "/"

    prompt = textwrap.dedent(f"""
你是一名资深的性能测试工程师，精通 Apache JMeter。

请根据以下参数，生成一个完整的、可用的 JMeter .jmx 脚本文件（XML 格式）。

=== 测试参数 ===
- 目标域名/服务器: {domain}
- 端口号: {port}
- 协议: {protocol}
- 请求路径: {path}
- 完整 URL: {api_url}
- HTTP 方法: {method}
- 并发用户数（线程数）: {concurrency}
- 每个用户循环次数: {loops}
- Ramp-Up 时间（秒）: {ramp_up}
- 总请求量: {concurrency} × {loops} = {concurrency * loops}

=== 必须包含的 JMeter 组件 ===
1. TestPlan（测试计划，名称：AI 生成的压测计划）
2. ThreadGroup（线程组）:
   - num_threads: {concurrency}
   - ramp_time: {ramp_up}
   - loops: {loops}
   - scheduler: false（不开启调度器）
3. HTTPSamplerProxy（HTTP 请求采样器）:
   - domain: {domain}
   - port: {port}
   - protocol: {protocol}
   - path: {path}
   - method: {method}
   - 名称: {method} {path}
4. HeaderManager（HTTP 信息头管理器）:
   - 至少包含 Content-Type: application/json
   - 如果 method 是 POST/PUT，还要包含 Accept: application/json
5. ResultCollector（聚合报告监听器）:
   - 名称: 聚合报告
   - 保存到文件: result_{domain}.jtl
6. ViewResultsFullVisualizer（查看结果树监听器）:
   - 名称: 查看结果树

=== XML 格式要求 ===
- 输出完整可解析的 XML，从 <?xml version="1.0" encoding="UTF-8"?> 开始
- 根元素为 <jmeterTestPlan>，包含版本号 5.4.1
- 使用 JMeter 标准元素标签和属性
- 所有元素的 guiclass 和 testclass 属性要正确
- enabled 属性默认为 "true"
- 不要省略任何必需的嵌套 hashTree

=== 重要 ===
- 只输出 XML 内容，不要有任何解释、注释、前言或结语
- 不要使用 Markdown 代码块标记（不要用 ``` 包裹）
- 直接从 <?xml version="1.0" encoding="UTF-8"?> 开始输出
""").strip()

    return prompt


def _validate_and_repair_xml(xml_content: str) -> tuple:
    """
    验证 XML 内容是否合法，如果不合法则尝试修复。

    参数：
    - xml_content: 原始 XML 字符串

    返回：
    - (is_valid: bool, repaired_content: str, error_msg: str | None)
    """
    # 去除可能的 Markdown 代码块标记
    content = xml_content.strip()
    # 去掉开头的 ```xml 或 ```
    content = re.sub(r'^```(?:xml)?\s*\n?', '', content)
    # 去掉结尾的 ```
    content = re.sub(r'\n?```\s*$', '', content)

    # 确保以 <?xml 开头
    if not content.startswith('<?xml'):
        # 尝试找到 <?xml 的位置
        xml_start = content.find('<?xml')
        if xml_start > 0:
            content = content[xml_start:]
            logger.warning("⚠️  检测到 XML 前有多余内容，已自动截取")

    # 尝试使用 lxml 验证
    try:
        from lxml import etree
        parser = etree.XMLParser()
        etree.fromstring(content.encode('utf-8'), parser)
        return True, content, None
    except ImportError:
        # lxml 未安装，做基本检查
        logger.info("💡 lxml 未安装，跳过严格 XML 验证（pip install lxml 可启用验证）")
        if content.startswith('<?xml') and '<jmeterTestPlan' in content:
            return True, content, None
        return False, content, "XML 可能不完整（缺少 jmeterTestPlan 标签）"
    except Exception as e:
        logger.warning(f"⚠️  XML 格式有问题: {e}")
        # 尝试修复常见问题
        repaired = _attempt_repair(content)
        if repaired != content:
            try:
                from lxml import etree
                etree.fromstring(repaired.encode('utf-8'))
                logger.info("✅ XML 已自动修复")
                return True, repaired, None
            except Exception:
                pass
        return False, content, str(e)


def _attempt_repair(xml_content: str) -> str:
    """
    尝试修复常见的 XML 问题。

    参数：
    - xml_content: 原始 XML 字符串

    返回：
    - 修复后的 XML 字符串
    """
    content = xml_content

    # 确保闭合 hashTree 标签
    open_hashtree = len(re.findall(r'<hashTree\b', content))
    close_hashtree = len(re.findall(r'</hashTree>', content))
    if open_hashtree > close_hashtree:
        logger.info(f"🔧 添加 {open_hashtree - close_hashtree} 个缺失的 </hashTree> 标签")
        content += '\n' + '</hashTree>\n' * (open_hashtree - close_hashtree)

    # 确保 jmeterTestPlan 闭合
    if '<jmeterTestPlan' in content and '</jmeterTestPlan>' not in content:
        logger.info("🔧 添加缺失的 </jmeterTestPlan> 标签")
        content += '\n</jmeterTestPlan>\n'

    return content


def generate_jmeter_script(api_url: str, method: str = "GET",
                           concurrency: int = 100, loops: int = 10,
                           ramp_up: int = 5) -> str:
    """
    调用大模型生成 JMeter 压测脚本 (.jmx 文件)。

    参数：
    - api_url: 目标 API 地址（必填）
    - method: HTTP 方法（GET/POST/PUT/DELETE），默认 GET
    - concurrency: 并发用户数，默认 100
    - loops: 每个用户循环次数，默认 10
    - ramp_up: 启动所有线程的时长（秒），默认 5

    返回：
    - 生成的文件路径

    异常：
    - ValueError: API Key 未配置或参数无效
    - RuntimeError: API 调用失败
    - Exception: 其他错误
    """
    # ---- 参数校验 ----
    if not api_url or not api_url.startswith(('http://', 'https://')):
        raise ValueError("api_url 必须以 http:// 或 https:// 开头")

    method = method.upper()
    if method not in ('GET', 'POST', 'PUT', 'DELETE', 'PATCH'):
        raise ValueError(f"不支持的 HTTP 方法: {method}，支持: GET/POST/PUT/DELETE/PATCH")

    if not DASHSCOPE_API_KEY:
        raise ValueError(
            "DashScope API Key 未配置！"
            "请设置环境变量: export DASHSCOPE_API_KEY='sk-xxx'"
        )

    # ---- 设置 SDK ----
    dashscope.api_key = DASHSCOPE_API_KEY

    # ---- 构建 Prompt 并调用 API ----
    prompt = _build_jmx_prompt(api_url, method, concurrency, loops, ramp_up)

    logger.info("=" * 60)
    logger.info(f"🚀 开始生成 JMeter 脚本")
    logger.info(f"   API: {method} {api_url}")
    logger.info(f"   并发: {concurrency} 用户 × {loops} 次 = {concurrency * loops} 请求")
    logger.info(f"   Ramp-Up: {ramp_up}s")
    logger.info("=" * 60)

    try:
        logger.info("📡 正在调用通义千问 API (qwen-plus)...")
        response = dashscope.Generation.call(
            model="qwen-plus",
            messages=[{"role": "user", "content": prompt}],
            result_format="message",
            max_tokens=4096,
            temperature=0.3,  # 低温度，让输出更稳定
        )

        if response.status_code != 200:
            raise RuntimeError(
                f"API 返回错误 (code={response.status_code}): {response.message}"
            )

        xml_content = response.output.choices[0].message.content
        logger.info(f"✅ API 调用成功，返回内容长度: {len(xml_content)} 字符")

    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"API 调用异常: {type(e).__name__}: {str(e)}") from e

    # ---- 验证并修复 XML ----
    is_valid, xml_content, error_msg = _validate_and_repair_xml(xml_content)

    if not is_valid:
        logger.error(f"❌ XML 验证失败: {error_msg}")
        logger.warning("⚠️  生成的 XML 可能不合法，但仍会保存文件，请手动检查")
        # 不中断，让用户手动查看

    # ---- 保存文件 ----
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"jmeter_script_{timestamp}.jmx"
    filepath = os.path.join(os.getcwd(), filename)

    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(xml_content)

    logger.info(f"💾 脚本已保存: {filepath}")
    logger.info(f"   📂 文件大小: {len(xml_content)} 字符")

    if is_valid:
        logger.info("   ✅ XML 格式验证通过，可直接用 JMeter GUI 打开")
    else:
        logger.warning(f"   ⚠️  XML 可能有问题: {error_msg}，请用 JMeter GUI 检查")

    return filepath


# ============================================================
# 命令行入口
# ============================================================

def main():
    """命令行入口函数"""
    parser = argparse.ArgumentParser(
        description="🧪 AI 自动生成 JMeter 压测脚本",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""
示例用法:
  python script_generator.py --url https://api.example.com/login --method POST --concurrency 50
  python script_generator.py --url https://api.example.com/health --concurrency 200 --loops 20
  python script_generator.py --url https://httpbin.org/get
        """).strip(),
    )

    parser.add_argument(
        "--url", "-u",
        required=True,
        help="目标 API 地址（必填，以 http:// 或 https:// 开头）",
    )
    parser.add_argument(
        "--method", "-m",
        default="GET",
        choices=["GET", "POST", "PUT", "DELETE", "PATCH"],
        help="HTTP 请求方法（默认: GET）",
    )
    parser.add_argument(
        "--concurrency", "-c",
        type=int,
        default=100,
        help="并发用户数 / 线程数（默认: 100）",
    )
    parser.add_argument(
        "--loops", "-l",
        type=int,
        default=10,
        help="每个用户的循环次数（默认: 10）",
    )
    parser.add_argument(
        "--ramp-up", "-r",
        type=int,
        default=5,
        help="启动所有线程的时长，单位秒（默认: 5）",
    )

    args = parser.parse_args()

    try:
        filepath = generate_jmeter_script(
            api_url=args.url,
            method=args.method,
            concurrency=args.concurrency,
            loops=args.loops,
            ramp_up=args.ramp_up,
        )
        print(f"\n✅ 生成成功！文件路径: {filepath}")
        print("💡 使用 JMeter GUI 打开该文件即可执行压测")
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
