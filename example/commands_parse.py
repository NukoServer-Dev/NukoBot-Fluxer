"""カスタムコマンドの引数パース処理。

`cogs/commands.py` から読み込まれる設定兼サンプルコードです。
`example/commands_parse.py` と同じ内容になっています。

args の仕様:
    id          : 1 -> 2 -> 3.. の順で解釈（最大5個）
    name        : 引数名（`{args.<name>}` で参照できる）
    description : 引数の説明
    type        : 1 = テキスト, 2 = 数字

引数の個数が足りない場合や、数字引数に数字以外が渡された場合は
`CommandUsageError` を送出します。
"""

from __future__ import annotations

import math
import shlex
from typing import Any

# 1つの引数として受け付ける最大文字数
MAX_ARG_LENGTH = 1024


class CommandUsageError(ValueError):
    """カスタムコマンドの引数エラー。"""


def format_command_usage(data: dict[str, Any]) -> str:
    """コマンドの使用方法を組み立てる。"""
    args_text = " ".join(f"<{arg['name']}>" for arg in data.get("args", []))
    usage = f"!.cc {data['name']}"
    if args_text:
        usage += f" {args_text}"

    lines = [f"使用方法: `{usage}`"]

    for arg in data.get("args", []):
        kind = "テキスト" if arg["type"] == 1 else "数字"
        description = arg.get("description") or arg["name"]
        lines.append(f"・{arg['id']}: {arg['name']} ({kind}) — {description}")

    return "\n".join(lines)


def parse_command_arguments(
    data: dict[str, Any], raw_args: str
) -> dict[str, Any]:
    """コマンド本文の引数を解析し、変数解決用の辞書を返す。

    返り値は `{"1": 値, "<引数名>": 値, ...}` の形式です。
    最後の引数がテキスト型の場合は、余ったトークンをまとめて
    1つの引数として扱います。
    """
    definitions = data.get("args", [])
    if not definitions:
        return {}

    raw_args = (raw_args or "").strip()
    if not raw_args:
        raise CommandUsageError(
            "引数が足りません。\n" + format_command_usage(data)
        )

    try:
        tokens = shlex.split(raw_args)
    except ValueError:
        # 引用符が閉じていない場合などは空白区切りで解釈する
        tokens = raw_args.split()

    if len(tokens) > len(definitions):
        # 最後の引数がテキストなら、残りをまとめて1つの引数として扱う
        if definitions[-1]["type"] == 1:
            tokens = tokens[: len(definitions) - 1] + [
                " ".join(tokens[len(definitions) - 1 :])
            ]
        else:
            raise CommandUsageError(
                "引数が多すぎます。\n" + format_command_usage(data)
            )

    if len(tokens) < len(definitions):
        raise CommandUsageError(
            "引数が足りません。\n" + format_command_usage(data)
        )

    values: dict[str, Any] = {}
    for definition, token in zip(definitions, tokens):
        if definition["type"] == 2:
            try:
                value: Any = int(token)
            except ValueError:
                try:
                    value = float(token)
                    if not math.isfinite(value):
                        raise ValueError
                except ValueError:
                    raise CommandUsageError(
                        f"引数「{definition['name']}」は数字で指定してください。"
                    ) from None
        else:
            value = token

        text = str(value)
        if len(text) > MAX_ARG_LENGTH:
            text = text[: MAX_ARG_LENGTH - 1] + "…"
            value = text

        values[str(definition["id"])] = value
        values[definition["name"]] = value

    return values
