"""
main.py — AI 驱动 JMeter 性能测试工具 统一入口

支持两种运行方式：
  1. PyCharm 直接右键 Run → 交互式菜单（无需手动填参数）
  2. 命令行传参       → python main.py generate --url https://...
"""

import sys
import argparse
import textwrap


def _interactive_generate():
    """交互式：AI 生成 JMeter 脚本"""
    print("\n" + "=" * 50)
    print("  🔧 AI 生成 JMeter 压测脚本")
    print("=" * 50)

    url = input("  目标 API 地址: ").strip()
    if not url:
        print("❌ URL 不能为空")
        return

    method = input("  HTTP 方法 [GET]: ").strip().upper() or "GET"
    concurrency_str = input("  并发用户数 [100]: ").strip()
    loops_str = input("  每用户循环次数 [10]: ").strip()
    ramp_up_str = input("  Ramp-Up 时间/秒 [5]: ").strip()

    concurrency = int(concurrency_str) if concurrency_str else 100
    loops = int(loops_str) if loops_str else 10
    ramp_up = int(ramp_up_str) if ramp_up_str else 5

    from script_generator import generate_jmeter_script
    try:
        filepath = generate_jmeter_script(
            api_url=url,
            method=method,
            concurrency=concurrency,
            loops=loops,
            ramp_up=ramp_up,
        )
        print(f"\n✅ 生成成功！文件: {filepath}")
    except Exception as e:
        print(f"\n❌ 失败: {e}")


def _interactive_analyze():
    """交互式：AI 分析 JMeter 结果"""
    print("\n" + "=" * 50)
    print("  📊 AI 分析 JMeter 压测结果")
    print("=" * 50)

    jtl_path = input("  .jtl 文件路径: ").strip()
    if not jtl_path:
        print("❌ 文件路径不能为空")
        return

    sample_str = input("  采样百分比 [100]: ").strip()
    sample_percent = int(sample_str) if sample_str else 100

    save_str = input("  保存 Markdown 报告？(y/n) [n]: ").strip().lower()
    save_report = save_str in ("y", "yes")

    from result_analyzer import analyze_jtl
    try:
        analyze_jtl(
            jtl_file_path=jtl_path,
            sample_percent=sample_percent,
            save_report=save_report,
        )
    except Exception as e:
        print(f"\n❌ 失败: {e}")


def _interactive_mode():
    """交互式主菜单"""
    print("\n" + "=" * 50)
    print("  🧪 AI 驱动的 JMeter 性能测试工具")
    print("=" * 50)
    print("  [1] AI 生成 JMeter 压测脚本 (.jmx)")
    print("  [2] AI 分析 JMeter 压测结果 (.jtl)")
    print("  [0] 退出")
    print("-" * 50)

    choice = input("  请输入选项: ").strip()

    if choice == "1":
        _interactive_generate()
    elif choice == "2":
        _interactive_analyze()
    elif choice == "0":
        print("👋 再见！")
    else:
        print("❌ 无效选项，请输入 0/1/2")


def _command_mode():
    """命令行模式：通过 argparse 解析参数"""
    parser = argparse.ArgumentParser(
        description="🧪 AI 驱动的 JMeter 性能测试工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""
示例:
  python main.py generate --url https://httpbin.org/post --method POST --concurrency 50
  python main.py analyze --jtl result.jtl --sample 50 --save
        """).strip(),
    )

    subparsers = parser.add_subparsers(dest="command", title="子命令")

    gen_parser = subparsers.add_parser("generate", aliases=["gen"], help="AI 生成 JMeter 脚本")
    gen_parser.add_argument("--url", "-u", required=True, help="目标 API 地址")
    gen_parser.add_argument("--method", "-m", default="GET", choices=["GET", "POST", "PUT", "DELETE", "PATCH"])
    gen_parser.add_argument("--concurrency", "-c", type=int, default=100)
    gen_parser.add_argument("--loops", "-l", type=int, default=10)
    gen_parser.add_argument("--ramp-up", "-r", type=int, default=5)

    ana_parser = subparsers.add_parser("analyze", aliases=["ana"], help="AI 分析 JMeter 结果")
    ana_parser.add_argument("--jtl", "-j", required=True, help=".jtl 文件路径")
    ana_parser.add_argument("--sample", "-s", type=int, default=100)
    ana_parser.add_argument("--save", action="store_true", help="保存 Markdown 报告")

    args = parser.parse_args()

    if args.command is None:
        # 命令行没传子命令 → 回退到交互式
        print("💡 未提供子命令，进入交互模式...")
        _interactive_mode()
        return

    if args.command in ("generate", "gen"):
        from script_generator import generate_jmeter_script
        filepath = generate_jmeter_script(
            api_url=args.url, method=args.method,
            concurrency=args.concurrency, loops=args.loops, ramp_up=args.ramp_up,
        )
        print(f"\n✅ 生成成功！文件: {filepath}")

    elif args.command in ("analyze", "ana"):
        from result_analyzer import analyze_jtl
        analyze_jtl(
            jtl_file_path=args.jtl,
            sample_percent=args.sample,
            save_report=args.save,
        )


def main():
    """
    智能入口：
    - 如果命令行有传参数 → 命令行模式
    - 如果 PyCharm 右键直接 Run（无参数）→ 交互式菜单
    """
    # 判断是否传了命令行参数（sys.argv 只有脚本名 = 无参数）
    if len(sys.argv) <= 1:
        _interactive_mode()
    else:
        _command_mode()


if __name__ == "__main__":
    main()
