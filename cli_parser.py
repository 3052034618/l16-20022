"""
命令行参数解析引擎
支持: 短选项、长选项、带值选项、短选项合并、子命令、自动帮助文本
"""

from __future__ import annotations

import sys
import textwrap
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


class ParseError(Exception):
    pass


class UnknownOptionError(ParseError):
    pass


class MissingRequiredOptionError(ParseError):
    pass


class MissingOptionValueError(ParseError):
    pass


class UnknownSubcommandError(ParseError):
    pass


@dataclass
class Option:
    short: Optional[str] = None
    long: Optional[str] = None
    help: str = ""
    takes_value: bool = False
    required: bool = False
    default: Any = None
    value_name: str = "VALUE"

    def __post_init__(self):
        if self.short is not None and not self.short.startswith("-"):
            self.short = f"-{self.short}"
        if self.long is not None and not self.long.startswith("--"):
            self.long = f"--{self.long}"
        if not self.takes_value:
            self.default = False

    @property
    def name(self) -> str:
        if self.long:
            return self.long.lstrip("-")
        if self.short:
            return self.short.lstrip("-")
        raise ValueError("Option must have at least short or long name")

    @property
    def display(self) -> str:
        parts = []
        if self.short:
            parts.append(self.short)
        if self.long:
            parts.append(self.long)
        header = ", ".join(parts)
        if self.takes_value:
            header += f" <{self.value_name}>"
        return header


@dataclass
class ParseResult:
    options: Dict[str, Any] = field(default_factory=dict)
    positional: List[str] = field(default_factory=list)
    subcommand: Optional[str] = None
    subcommand_result: Optional["ParseResult"] = None


class Parser:
    def __init__(
        self,
        name: str = "",
        description: str = "",
        allow_positional: bool = True,
    ):
        self.name = name
        self.description = description
        self.allow_positional = allow_positional
        self._options: List[Option] = []
        self._short_map: Dict[str, Option] = {}
        self._long_map: Dict[str, Option] = {}
        self._subcommands: Dict[str, Parser] = {}

    def add_option(self, option: Option) -> "Parser":
        if option.short:
            if option.short in self._short_map:
                raise ValueError(f"Duplicate short option: {option.short}")
            self._short_map[option.short] = option
        if option.long:
            if option.long in self._long_map:
                raise ValueError(f"Duplicate long option: {option.long}")
            self._long_map[option.long] = option
        self._options.append(option)
        return self

    def add_subcommand(self, name: str, parser: "Parser") -> "Parser":
        if name in self._subcommands:
            raise ValueError(f"Duplicate subcommand: {name}")
        parser.name = name
        self._subcommands[name] = parser
        return self

    def _find_option_by_short(self, s: str) -> Optional[Option]:
        return self._short_map.get(s)

    def _find_option_by_long(self, s: str) -> Optional[Option]:
        return self._long_map.get(s)

    def _apply_defaults(self, result: ParseResult) -> None:
        for opt in self._options:
            if opt.name not in result.options:
                if opt.default is not None:
                    result.options[opt.name] = opt.default
                elif not opt.takes_value:
                    result.options[opt.name] = False

    def _validate_required(self, result: ParseResult) -> None:
        for opt in self._options:
            if opt.required and opt.name not in result.options:
                display = opt.long or opt.short
                raise MissingRequiredOptionError(
                    f"Required option missing: {display}"
                )

    def parse(self, args: List[str] | None = None) -> ParseResult:
        if args is None:
            args = sys.argv[1:]

        result = ParseResult()
        i = 0
        positional_only = False

        while i < len(args):
            arg = args[i]

            if positional_only:
                result.positional.append(arg)
                i += 1
                continue

            if arg == "--":
                positional_only = True
                i += 1
                continue

            if arg.startswith("--"):
                i = self._parse_long_option(args, i, result)
            elif arg.startswith("-") and arg != "-":
                i = self._parse_short_option(args, i, result)
            else:
                if self._subcommands and arg in self._subcommands and not result.positional:
                    result.subcommand = arg
                    sub_result = self._subcommands[arg].parse(args[i + 1 :])
                    result.subcommand_result = sub_result
                    break
                else:
                    result.positional.append(arg)
                    i += 1

        self._apply_defaults(result)
        self._validate_required(result)
        return result

    def _parse_long_option(self, args: List[str], i: int, result: ParseResult) -> int:
        arg = args[i]

        if "=" in arg:
            name_eq, value = arg.split("=", 1)
            opt = self._find_option_by_long(name_eq)
            if opt is None:
                raise UnknownOptionError(f"Unknown option: {name_eq}")
            if not opt.takes_value:
                raise ParseError(f"Option {name_eq} does not take a value")
            result.options[opt.name] = value
            return i + 1

        opt = self._find_option_by_long(arg)
        if opt is None:
            raise UnknownOptionError(f"Unknown option: {arg}")

        if opt.takes_value:
            if i + 1 >= len(args) or args[i + 1].startswith("-"):
                raise MissingOptionValueError(
                    f"Option {arg} requires a value"
                )
            result.options[opt.name] = args[i + 1]
            return i + 2

        result.options[opt.name] = True
        return i + 1

    def _parse_short_option(self, args: List[str], i: int, result: ParseResult) -> int:
        arg = args[i]
        flags = arg[1:]

        if len(flags) == 1:
            opt = self._find_option_by_short(f"-{flags}")
            if opt is None:
                raise UnknownOptionError(f"Unknown option: -{flags}")
            if opt.takes_value:
                if i + 1 >= len(args) or args[i + 1].startswith("-"):
                    raise MissingOptionValueError(
                        f"Option -{flags} requires a value"
                    )
                result.options[opt.name] = args[i + 1]
                return i + 2
            result.options[opt.name] = True
            return i + 1

        for j, ch in enumerate(flags):
            opt = self._find_option_by_short(f"-{ch}")
            if opt is None:
                raise UnknownOptionError(f"Unknown option: -{ch}")
            if opt.takes_value:
                if j == len(flags) - 1:
                    if i + 1 < len(args) and not args[i + 1].startswith("-"):
                        result.options[opt.name] = args[i + 1]
                        return i + 2
                    else:
                        raise MissingOptionValueError(
                            f"Option -{ch} requires a value"
                        )
                else:
                    rest = flags[j + 1 :]
                    if rest:
                        result.options[opt.name] = rest
                    else:
                        if i + 1 < len(args) and not args[i + 1].startswith("-"):
                            result.options[opt.name] = args[i + 1]
                            return i + 2
                        else:
                            raise MissingOptionValueError(
                                f"Option -{ch} requires a value"
                            )
                    return i + 1
            result.options[opt.name] = True

        return i + 1

    def format_help(self, indent: int = 0) -> str:
        lines: List[str] = []
        prefix = " " * indent

        if self.description:
            lines.append(textwrap.fill(self.description, width=78))
            lines.append("")

        usage_parts = []
        usage_parts.append(self.name if self.name else "PROGRAM")
        if self._options:
            usage_parts.append("[OPTIONS]")
        if self._subcommands:
            usage_parts.append("<SUBCOMMAND>")
        if self.allow_positional:
            usage_parts.append("[ARGS]...")
        lines.append(f"{prefix}USAGE:")
        lines.append(f"{prefix}    {' '.join(usage_parts)}")
        lines.append("")

        if self._options:
            lines.append(f"{prefix}OPTIONS:")
            max_width = max(len(opt.display) for opt in self._options)
            col = max(max_width + 4, 20)
            for opt in self._options:
                header = opt.display
                if opt.required:
                    header += " (required)"
                if opt.default is not None and opt.takes_value:
                    header += f" [default: {opt.default}]"
                padding = " " * (col - len(opt.display))
                help_line = opt.help
                lines.append(f"{prefix}    {header}")
                if help_line:
                    wrapped = textwrap.fill(
                        help_line, width=78, initial_indent=prefix + " " * (col + 4), subsequent_indent=prefix + " " * (col + 4)
                    )
                    lines.append(wrapped)
            lines.append("")

        if self._subcommands:
            lines.append(f"{prefix}SUBCOMMANDS:")
            max_name = max(len(name) for name in self._subcommands)
            col = max(max_name + 4, 16)
            for name, sub in self._subcommands.items():
                desc = sub.description.split("\n")[0] if sub.description else ""
                padding = " " * (col - len(name))
                lines.append(f"{prefix}    {name}{padding}{desc}")
            lines.append("")

        return "\n".join(lines)

    def print_help(self) -> None:
        print(self.format_help())


def build_sample_cli() -> Parser:
    root = Parser(
        name="myapp",
        description="MyApp - 一个功能丰富的命令行工具示例",
    )

    root.add_option(Option(short="-v", long="--verbose", help="启用详细输出"))
    root.add_option(Option(short="-q", long="--quiet", help="静默模式，只输出错误"))
    root.add_option(
        Option(
            short="-o",
            long="--output",
            help="指定输出文件路径",
            takes_value=True,
            value_name="FILE",
            default="output.txt",
        )
    )
    root.add_option(
        Option(
            short="-j",
            long="--jobs",
            help="并行任务数",
            takes_value=True,
            value_name="N",
        )
    )

    build_cmd = Parser(
        name="build",
        description="编译项目",
    )
    build_cmd.add_option(
        Option(
            short="-r",
            long="--release",
            help="以 release 模式编译（默认 debug）",
        )
    )
    build_cmd.add_option(
        Option(
            short="-t",
            long="--target",
            help="目标平台三元组",
            takes_value=True,
            value_name="TRIPLE",
        )
    )
    build_cmd.add_option(
        Option(
            long="--outdir",
            help="输出目录（必填）",
            takes_value=True,
            value_name="DIR",
            required=True,
        )
    )
    build_cmd.allow_positional = True

    test_cmd = Parser(
        name="test",
        description="运行测试",
    )
    test_cmd.add_option(
        Option(
            short="-a",
            long="--all",
            help="运行所有测试（包括集成测试）",
        )
    )
    test_cmd.add_option(
        Option(
            short="-f",
            long="--filter",
            help="按名称过滤测试用例",
            takes_value=True,
            value_name="PATTERN",
        )
    )
    test_cmd.allow_positional = True

    deploy_cmd = Parser(
        name="deploy",
        description="部署到远程环境",
    )
    deploy_cmd.add_option(
        Option(
            short="-e",
            long="--env",
            help="目标环境（必填）",
            takes_value=True,
            value_name="ENV",
            required=True,
        )
    )
    deploy_cmd.add_option(
        Option(
            long="--dry-run",
            help="只打印将要执行的操作，不实际执行",
        )
    )
    deploy_cmd.add_option(
        Option(
            short="-k",
            long="--key",
            help="SSH 密钥路径",
            takes_value=True,
            value_name="PATH",
        )
    )
    deploy_cmd.allow_positional = True

    root.add_subcommand("build", build_cmd)
    root.add_subcommand("test", test_cmd)
    root.add_subcommand("deploy", deploy_cmd)

    return root


def main():
    cli = build_sample_cli()

    demo_cases = [
        {
            "desc": "短选项合并 + 带值选项",
            "args": ["-vqo", "result.txt", "build", "--release", "--outdir", "./dist", "main", "utils"],
        },
        {
            "desc": "长选项等号赋值",
            "args": ["--output=out.txt", "build", "--outdir=build/", "--target", "x86_64-pc-windows-msvc"],
        },
        {
            "desc": "-- 分隔: 后续全部视为位置参数",
            "args": ["-v", "--", "--not-an-option", "-x", "file.txt"],
        },
        {
            "desc": "deploy 子命令 (含必填选项)",
            "args": ["deploy", "--env", "production", "--dry-run"],
        },
        {
            "desc": "触发错误: 缺少必填选项",
            "args": ["deploy", "--dry-run"],
        },
        {
            "desc": "触发错误: 未知选项",
            "args": ["--unknown", "test"],
        },
        {
            "desc": "触发错误: 带值选项缺少值",
            "args": ["-o"],
        },
    ]

    for case in demo_cases:
        print("=" * 60)
        print(f">>> 场景: {case['desc']}")
        print(f"    命令: myapp {' '.join(case['args'])}")
        print()
        try:
            result = cli.parse(case["args"])
            _print_result(result)
        except ParseError as e:
            print(f"    [解析错误] {type(e).__name__}: {e}")
        print()

    print("=" * 60)
    print(">>> 自动生成的帮助文本:")
    print()
    cli.print_help()
    print()
    print("=" * 60)
    print(">>> build 子命令帮助文本:")
    print()
    build_parser = cli._subcommands["build"]
    build_parser.format_help(indent=0)
    print(build_parser.format_help())


def _print_result(result: ParseResult, indent: int = 4) -> None:
    pad = " " * indent
    if result.options:
        print(f"{pad}选项:")
        for k, v in result.options.items():
            print(f"{pad}  {k} = {v!r}")
    if result.positional:
        print(f"{pad}位置参数: {result.positional}")
    if result.subcommand:
        print(f"{pad}子命令: {result.subcommand}")
        if result.subcommand_result:
            _print_result(result.subcommand_result, indent=indent + 4)


if __name__ == "__main__":
    main()
