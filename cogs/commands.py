from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
from typing import Any, Iterable

import aiohttp
import fluxer

from settings.commands import (
    GLOBAL_CC_DIR,
    MAX_ARGS,
    MAX_CONTENT_LENGTH,
    MAX_EMBEDS,
    MAX_FIELDS,
    MAX_MESSAGE_TEXT,
    MAX_RESPONSES,
    MAX_UPLOAD_BYTES,
    MAX_VARIABLE_LENGTH,
    MEMBER_CACHE_TTL,
    ROLES_CACHE_TTL,
)
from settings.commands_parse import (
    CommandUsageError,
    format_command_usage,
    parse_command_arguments,
)

log = logging.getLogger(__name__)

# `!.cc` のサブコマンドとして予約されている名前
RESERVED_NAMES = {"cc", "create", "delete", "list", "dump"}

# コマンド名: 日本語も許可する（空白・記号の一部は不可）
NAME_RE = re.compile(r"^[\w\-]{1,32}$")

# {user.name} / {args.1} のような変数
PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*\.[^{}\s]+)\}")


class CommandValidationError(ValueError):
    """カスタムコマンドJSONの検証エラー。"""


# =============================================================================
# JSON検証・正規化
# =============================================================================


def _as_int(
    value: Any,
    field: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    if isinstance(value, bool):
        raise CommandValidationError(f"{field} は整数で指定してください。")

    if isinstance(value, str):
        text = value.strip()
        if not text or not text.lstrip("-").isdigit():
            raise CommandValidationError(f"{field} は整数で指定してください。")
        value = int(text)

    if not isinstance(value, int):
        raise CommandValidationError(f"{field} は整数で指定してください。")

    if minimum is not None and value < minimum:
        raise CommandValidationError(f"{field} は {minimum} 以上で指定してください。")
    if maximum is not None and value > maximum:
        raise CommandValidationError(f"{field} は {maximum} 以下で指定してください。")

    return value


def _as_str(
    value: Any,
    field: str,
    limit: int,
    *,
    required: bool = False,
    allow_empty: bool = True,
    strip: bool = False,
) -> str | None:
    if value is None:
        if required:
            raise CommandValidationError(f"{field} は必須です。")
        return None

    if not isinstance(value, str):
        raise CommandValidationError(f"{field} は文字列で指定してください。")

    if strip:
        value = value.strip()

    if not allow_empty and not value:
        raise CommandValidationError(f"{field} は空にできません。")

    if len(value) > limit:
        raise CommandValidationError(
            f"{field} は {limit} 文字以内で指定してください。"
        )

    return value


def _validate_command_name(value: Any) -> str:
    if not isinstance(value, str):
        raise CommandValidationError("name は文字列で指定してください。")

    name = value.strip()
    if not NAME_RE.fullmatch(name):
        raise CommandValidationError(
            "name は1〜32文字の英数字・アンダースコア・ハイフン・日本語などで指定してください。"
        )

    if name in RESERVED_NAMES:
        raise CommandValidationError(f"「{name}」は予約されている名前です。")

    return name


def _validate_id(value: Any, field: str) -> str:
    if isinstance(value, bool):
        raise CommandValidationError(f"{field} はID（数字）で指定してください。")

    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise CommandValidationError(f"{field} はID（数字）で指定してください。")

    if not text.isdigit() or not (1 <= len(text) <= 25):
        raise CommandValidationError(f"{field} はID（数字）で指定してください。")

    return text


def _embed_length(embed: dict[str, Any]) -> int:
    total = len(embed.get("title") or "")
    total += len(embed.get("description") or "")

    for field in embed.get("fields", []):
        total += len(field.get("name") or "")
        total += len(field.get("value") or "")

    footer = embed.get("footer") or {}
    total += len(footer.get("text") or "")

    author = embed.get("author") or {}
    total += len(author.get("name") or "")

    return total


def _iter_embed_texts(embed: dict[str, Any]) -> Iterable[str]:
    for key in ("title", "description", "url", "timestamp"):
        value = embed.get(key)
        if isinstance(value, str):
            yield value

    footer = embed.get("footer") or {}
    if isinstance(footer.get("text"), str):
        yield footer["text"]
    if isinstance(footer.get("icon_url"), str):
        yield footer["icon_url"]

    author = embed.get("author") or {}
    if isinstance(author.get("name"), str):
        yield author["name"]
    if isinstance(author.get("url"), str):
        yield author["url"]
    if isinstance(author.get("icon_url"), str):
        yield author["icon_url"]

    for key in ("image", "thumbnail"):
        value = embed.get(key) or {}
        if isinstance(value.get("url"), str):
            yield value["url"]

    for field in embed.get("fields", []):
        if isinstance(field.get("name"), str):
            yield field["name"]
        if isinstance(field.get("value"), str):
            yield field["value"]


def _normalize_embed(raw: Any, field: str = "embeds") -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CommandValidationError(f"{field} はオブジェクトで指定してください。")

    embed: dict[str, Any] = {}

    if raw.get("title") is not None:
        embed["title"] = _as_str(raw["title"], f"{field}.title", 256)

    if raw.get("description") is not None:
        embed["description"] = _as_str(
            raw["description"], f"{field}.description", 4096
        )

    if raw.get("url") is not None:
        embed["url"] = _as_str(raw["url"], f"{field}.url", 2048)

    if raw.get("timestamp") is not None:
        embed["timestamp"] = _as_str(
            raw["timestamp"], f"{field}.timestamp", 64
        )

    if raw.get("color") is not None:
        embed["color"] = _as_int(
            raw["color"], f"{field}.color", minimum=0, maximum=0xFFFFFF
        )

    if raw.get("footer") is not None:
        footer = raw["footer"]
        if not isinstance(footer, dict):
            raise CommandValidationError(
                f"{field}.footer はオブジェクトで指定してください。"
            )
        text = _as_str(
            footer.get("text"),
            f"{field}.footer.text",
            2048,
            required=True,
        )
        normalized_footer: dict[str, Any] = {"text": text}
        if footer.get("icon_url") is not None:
            normalized_footer["icon_url"] = _as_str(
                footer["icon_url"], f"{field}.footer.icon_url", 2048
            )
        embed["footer"] = normalized_footer

    for key in ("image", "thumbnail"):
        if raw.get(key) is None:
            continue
        value = raw[key]
        if not isinstance(value, dict):
            raise CommandValidationError(
                f"{field}.{key} はオブジェクトで指定してください。"
            )
        url = _as_str(
            value.get("url"),
            f"{field}.{key}.url",
            2048,
            required=True,
            allow_empty=False,
        )
        embed[key] = {"url": url}

    if raw.get("author") is not None:
        author = raw["author"]
        if not isinstance(author, dict):
            raise CommandValidationError(
                f"{field}.author はオブジェクトで指定してください。"
            )
        normalized_author: dict[str, Any] = {
            "name": _as_str(
                author.get("name"),
                f"{field}.author.name",
                256,
                required=True,
            )
        }
        if author.get("url") is not None:
            normalized_author["url"] = _as_str(
                author["url"], f"{field}.author.url", 2048
            )
        if author.get("icon_url") is not None:
            normalized_author["icon_url"] = _as_str(
                author["icon_url"], f"{field}.author.icon_url", 2048
            )
        embed["author"] = normalized_author

    if raw.get("fields") is not None:
        fields = raw["fields"]
        if not isinstance(fields, list):
            raise CommandValidationError(
                f"{field}.fields は配列で指定してください。"
            )
        if len(fields) > MAX_FIELDS:
            raise CommandValidationError(
                f"{field}.fields は最大 {MAX_FIELDS} 個までです。"
            )

        normalized_fields = []
        for index, item in enumerate(fields):
            if not isinstance(item, dict):
                raise CommandValidationError(
                    f"{field}.fields[{index}] はオブジェクトで指定してください。"
                )
            inline = item.get("inline", False)
            if not isinstance(inline, bool):
                raise CommandValidationError(
                    f"{field}.fields[{index}].inline は true/false で指定してください。"
                )
            normalized_fields.append(
                {
                    "name": _as_str(
                        item.get("name"),
                        f"{field}.fields[{index}].name",
                        256,
                        required=True,
                        allow_empty=False,
                    ),
                    "value": _as_str(
                        item.get("value"),
                        f"{field}.fields[{index}].value",
                        1024,
                        required=True,
                        allow_empty=False,
                    ),
                    "inline": inline,
                }
            )
        if normalized_fields:
            embed["fields"] = normalized_fields

    if not any(
        key in embed
        for key in (
            "title",
            "description",
            "fields",
            "author",
            "footer",
            "image",
            "thumbnail",
        )
    ):
        raise CommandValidationError(
            f"{field} には title・description・fields などの表示内容が必要です。"
        )

    if _embed_length(embed) > MAX_MESSAGE_TEXT:
        raise CommandValidationError(
            f"{field} の文字数が多すぎます（最大 {MAX_MESSAGE_TEXT} 文字）。"
        )

    return embed


def _normalize_response(raw: Any, index: int) -> dict[str, Any]:
    field = f"response[{index}]"
    if not isinstance(raw, dict):
        raise CommandValidationError(f"{field} はオブジェクトで指定してください。")

    response_id = _as_int(
        raw.get("id"), f"{field}.id", minimum=1, maximum=MAX_RESPONSES
    )
    response_type = _as_int(
        raw.get("type"), f"{field}.type", minimum=1, maximum=3
    )

    content = _as_str(
        raw.get("content"), f"{field}.content", MAX_CONTENT_LENGTH
    )

    raw_embeds = raw.get("embeds", [])
    if raw_embeds is None:
        raw_embeds = []
    if not isinstance(raw_embeds, list):
        raise CommandValidationError(
            f"{field}.embeds は配列で指定してください。"
        )
    if len(raw_embeds) > MAX_EMBEDS:
        raise CommandValidationError(
            f"{field}.embeds は最大 {MAX_EMBEDS} 個までです。"
        )

    embeds = [
        _normalize_embed(item, f"{field}.embeds[{i}]")
        for i, item in enumerate(raw_embeds)
    ]

    if not content and not embeds:
        raise CommandValidationError(
            f"{field} には content または embeds が必要です。"
        )

    if len(content or "") + sum(_embed_length(e) for e in embeds) > MAX_MESSAGE_TEXT:
        raise CommandValidationError(
            f"{field} の合計文字数が多すぎます（最大 {MAX_MESSAGE_TEXT} 文字）。"
        )

    response: dict[str, Any] = {
        "id": response_id,
        "type": response_type,
    }

    if content:
        response["content"] = content
    if embeds:
        response["embeds"] = embeds

    if response_type == 3:
        if raw.get("channel_id") is None:
            raise CommandValidationError(
                f"{field}.channel_id は type=3 の場合必須です。"
            )
        response["channel_id"] = _validate_id(
            raw["channel_id"], f"{field}.channel_id"
        )

    return response


def _normalize_arg(raw: Any, index: int) -> dict[str, Any]:
    field = f"args[{index}]"
    if not isinstance(raw, dict):
        raise CommandValidationError(f"{field} はオブジェクトで指定してください。")

    arg_type = _as_int(raw.get("type"), f"{field}.type", minimum=1, maximum=2)

    return {
        "id": _as_int(raw.get("id"), f"{field}.id", minimum=1, maximum=MAX_ARGS),
        "name": _as_str(
            raw.get("name"),
            f"{field}.name",
            100,
            required=True,
            allow_empty=False,
            strip=True,
        ),
        "description": _as_str(
            raw.get("description") or "", f"{field}.description", 256
        )
        or "",
        "type": arg_type,
    }


def normalize_command(raw: Any) -> dict[str, Any]:
    """カスタムコマンドJSONを検証し、保存用の形式に正規化する。"""
    if not isinstance(raw, dict):
        raise CommandValidationError("JSONのルートはオブジェクトにしてください。")

    name = _validate_command_name(raw.get("name"))
    description = (
        _as_str(raw.get("description") or "", "description", 1024) or ""
    )

    permission_value = raw.get("user_permissions")
    if permission_value is None:
        # 仕様の綴り違いにも対応する
        permission_value = raw.get("user_permissions", 8)
    permissions = _as_int(
        permission_value,
        "user_permissions",
        minimum=0,
        maximum=(1 << 63) - 1,
    )

    raw_responses = raw.get("response")
    if raw_responses is None:
        raw_responses = raw.get("responses")
    if not isinstance(raw_responses, list) or not raw_responses:
        raise CommandValidationError(
            "response は1個以上の配列で指定してください。"
        )
    if len(raw_responses) > MAX_RESPONSES:
        raise CommandValidationError(
            f"response は最大 {MAX_RESPONSES} 個までです。"
        )

    responses: list[dict[str, Any]] = []
    seen_response_ids: set[int] = set()
    for index, item in enumerate(raw_responses):
        response = _normalize_response(item, index)
        if response["id"] in seen_response_ids:
            raise CommandValidationError(
                f"response の id {response['id']} が重複しています。"
            )
        seen_response_ids.add(response["id"])
        responses.append(response)
    responses.sort(key=lambda r: r["id"])

    raw_args = raw.get("args", [])
    if raw_args is None:
        raw_args = []
    if not isinstance(raw_args, list):
        raise CommandValidationError("args は配列で指定してください。")
    if len(raw_args) > MAX_ARGS:
        raise CommandValidationError(f"args は最大 {MAX_ARGS} 個までです。")

    args: list[dict[str, Any]] = []
    seen_arg_ids: set[int] = set()
    for index, item in enumerate(raw_args):
        argument = _normalize_arg(item, index)
        if argument["id"] in seen_arg_ids:
            raise CommandValidationError(
                f"args の id {argument['id']} が重複しています。"
            )
        seen_arg_ids.add(argument["id"])
        args.append(argument)
    args.sort(key=lambda a: a["id"])

    return {
        "response": responses,
        "name": name,
        "description": description,
        "args": args,
        "user_permissions": permissions,
    }


# =============================================================================
# Cog
# =============================================================================


class CommandsCog(fluxer.Cog):
    def __init__(self, bot: fluxer.Bot):
        super().__init__(bot)

        # 全サーバー向けコマンド（cc/*.json）
        self._global_commands: dict[str, dict[str, Any]] = {}

        # サーバーごとのコマンドキャッシュ: guild_id -> {name: data}
        self._guild_command_cache: dict[int, dict[str, dict[str, Any]]] = {}

        # 動的登録した `!.<name>` のハンドラ
        self._registered_handlers: dict[str, Any] = {}
        self._registered_names: set[str] = set()
        self._builtin_commands: set[str] = set()

        # キャッシュ
        self._member_cache: dict[tuple[int, int], tuple[float, fluxer.GuildMember]] = {}
        self._roles_cache: dict[int, tuple[float, list[fluxer.Role]]] = {}

        # 排他制御
        self._write_lock = asyncio.Lock()
        self._cache_lock = asyncio.Lock()
        self._sync_lock = asyncio.Lock()

        self._session: aiohttp.ClientSession | None = None

    # -------------------------------------------------------------------------
    # ライフサイクル
    # -------------------------------------------------------------------------

    async def cog_load(self) -> None:
        await self._load_global_commands()
        self._session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=20)
        )

        # 起動後に `!.load` / `!.reload` された場合は on_ready が来ないため、
        # すでに接続済みならここで動的登録を同期する。
        if getattr(self.bot, "_user", None) is not None:
            await self._sync_dynamic_commands()

    async def cog_unload(self) -> None:
        # 動的登録したコマンドを確実に取り除く
        for name, handler in list(self._registered_handlers.items()):
            if self.bot._commands.get(name) is handler:
                self.bot._commands.pop(name, None)
        self._registered_handlers.clear()
        self._registered_names.clear()

        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    @fluxer.Cog.listener(name="on_ready")
    async def on_ready_sync_commands(self):
        try:
            await self._sync_dynamic_commands()
        except Exception:
            log.exception("カスタムコマンドの動的登録に失敗しました。")

    # -------------------------------------------------------------------------
    # メインコマンド
    # -------------------------------------------------------------------------

    @fluxer.Cog.command(name="cc")
    async def cc_command(self, msg: fluxer.Message):
        if msg.guild_id is None:
            await msg.reply("このコマンドはサーバー内でのみ使用できます。")
            return

        # 例: "!.cc create ..." -> ["!.cc", "create", "..."]
        parts = msg.content.split(maxsplit=2)
        if len(parts) < 2:
            await msg.reply(self._management_usage())
            return

        sub_command = parts[1]
        rest = parts[2] if len(parts) > 2 else ""

        if sub_command in ("create", "delete", "list", "dump"):
            if not await self._has_permissions(
                msg, fluxer.Permissions.MANAGE_GUILD, fresh=True
            ):
                await msg.reply(
                    "❌ この操作には「サーバー管理」権限が必要です。"
                )
                return

            if sub_command == "create":
                await self._create_command(msg)
            elif sub_command == "delete":
                await self._delete_command(msg, rest)
            elif sub_command == "list":
                await self._list_commands(msg)
            else:
                await self._dump_commands(msg, rest)
            return

        # `!.cc <name> <args>` はカスタムコマンドの実行
        await self._execute_named_command(msg, sub_command, rest)

    def _management_usage(self) -> str:
        return (
            "カスタムコマンドの使用方法:\n"
            "`!.cc create`\n"
            "> JSONファイルを添付して、カスタムコマンドを作成します。\n"
            "`!.cc delete <name>`\n"
            "> このカスタムコマンドを削除します。\n"
            "`!.cc list`\n"
            "> カスタムコマンドの一覧を表示します。\n"
            "`!.cc dump [name]`\n"
            "> このカスタムコマンドをJSONでダンプします。\n"
            "`!.cc <name> [args...]`\n"
            "> カスタムコマンドを実行します。\n"
            "`!.<name> [args...]`\n"
            "> カスタムコマンドを実行します。\n"
            "作成・削除・一覧・ダンプには「サーバー管理」権限が必要です。"
        )

    # -------------------------------------------------------------------------
    # create / delete / list / dump
    # -------------------------------------------------------------------------

    async def _create_command(self, msg: fluxer.Message):
        raw = await self._read_command_json(msg)
        if raw is None:
            return

        try:
            data = normalize_command(raw)
        except CommandValidationError as e:
            await msg.reply(f"❌ JSONが不正です。\n{e}")
            return

        guild_id = str(msg.guild_id)
        name = data["name"]

        async with self._write_lock:
            conflict = await self._name_conflict(guild_id, name)
            if conflict is not None:
                await msg.reply(
                    f"❌ 「{name}」は{conflict}ため作成できません。"
                )
                return

            try:
                async with self.bot.DB.execute(
                    "INSERT INTO custom_commands (guild_id, name, data) VALUES (?, ?, ?)",
                    (
                        guild_id,
                        name,
                        json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                    ),
                ):
                    pass
                await self.bot.DB.commit()
            except sqlite3.IntegrityError:
                await self.bot.DB.rollback()
                await msg.reply(f"❌ 「{name}」はすでに存在します。")
                return
            except Exception:
                await self.bot.DB.rollback()
                log.exception("カスタムコマンド「%s」の保存に失敗しました。", name)
                await msg.reply("❌ カスタムコマンドの保存に失敗しました。")
                return

            self._guild_command_cache.pop(int(msg.guild_id), None)

        await self._sync_dynamic_commands()

        await msg.reply(
            f"✅ カスタムコマンド「{name}」を作成しました。\n"
            f"`!.cc {name}` または `!.{name}` で実行できます。"
        )

    async def _delete_command(self, msg: fluxer.Message, rest: str):
        name = rest.strip().split(maxsplit=1)[0] if rest.strip() else ""
        if not name:
            await msg.reply("使用方法: `!.cc delete <name>`")
            return

        guild_id = str(msg.guild_id)

        async with self._write_lock:
            async with self.bot.DB.execute(
                "SELECT 1 FROM custom_commands WHERE guild_id = ? AND name = ?",
                (guild_id, name),
            ) as cursor:
                row = await cursor.fetchone()

            if row is None:
                await msg.reply(
                    f"❌ このサーバーに「{name}」というカスタムコマンドはありません。\n"
                    "全サーバー向けのカスタムコマンドは削除できません。"
                )
                return

            try:
                async with self.bot.DB.execute(
                    "DELETE FROM custom_commands WHERE guild_id = ? AND name = ?",
                    (guild_id, name),
                ):
                    pass
                await self.bot.DB.commit()
            except Exception:
                await self.bot.DB.rollback()
                log.exception("カスタムコマンド「%s」の削除に失敗しました。", name)
                await msg.reply("❌ カスタムコマンドの削除に失敗しました。")
                return

            self._guild_command_cache.pop(int(msg.guild_id), None)

        await self._sync_dynamic_commands()

        await msg.reply(f"🗑️ カスタムコマンド「{name}」を削除しました。")

    async def _list_commands(self, msg: fluxer.Message):
        server_commands = await self._get_guild_commands(msg.guild_id)
        global_commands = self._global_commands

        if not server_commands and not global_commands:
            await msg.reply("このサーバーにカスタムコマンドはありません。")
            return

        lines: list[str] = []

        if server_commands:
            lines.append("【このサーバー】")
            for name in sorted(server_commands):
                lines.append(self._command_list_line(server_commands[name]))
            lines.append("")

        if global_commands:
            lines.append("【全サーバー】")
            for name in sorted(global_commands):
                lines.append(self._command_list_line(global_commands[name]))

        chunks = self._chunk_lines(lines, 3800)
        embeds = []
        for index, chunk in enumerate(chunks[:5]):
            title = "カスタムコマンド一覧"
            if len(chunks) > 1:
                title += f" ({index + 1}/{min(len(chunks), 5)})"
            embeds.append(
                fluxer.Embed(title=title, description=chunk, color=5793266)
            )

        if len(chunks) > 5:
            embeds[-1].set_footer(
                text="コマンドが多すぎるため、一部のみ表示しています。"
            )

        await msg.reply(embeds=embeds)

    def _command_list_line(self, data: dict[str, Any]) -> str:
        description = data.get("description") or "説明なし"
        arg_names = " ".join(
            f"<{arg['name']}>" for arg in data.get("args", [])
        )
        usage = f"!.cc {data['name']}"
        if arg_names:
            usage += f" {arg_names}"

        line = f"・`{data['name']}` — {description}"
        if arg_names:
            line += f"\n　　`{usage}`"
        return line

    async def _dump_commands(self, msg: fluxer.Message, rest: str):
        server_commands = await self._get_guild_commands(msg.guild_id)
        name = rest.strip().split(maxsplit=1)[0] if rest.strip() else ""

        if name:
            data = server_commands.get(name)
            if data is None:
                await msg.reply(
                    f"❌ このサーバーに「{name}」というカスタムコマンドはありません。\n"
                    "ダンプできるのはサーバー内のカスタムコマンドだけです。"
                )
                return
            content = json.dumps(data, ensure_ascii=False, indent=2)
            filename = f"cc_{name}.json"
            count = 1
        else:
            if not server_commands:
                await msg.reply("このサーバーにカスタムコマンドはありません。")
                return
            payload = {
                "guild_id": str(msg.guild_id),
                "commands": [
                    server_commands[command_name]
                    for command_name in sorted(server_commands)
                ],
            }
            content = json.dumps(payload, ensure_ascii=False, indent=2)
            filename = f"cc_{msg.guild_id}.json"
            count = len(server_commands)

        await msg.reply(
            f"📦 サーバー内のカスタムコマンド {count} 件をダンプしました。",
            file=fluxer.File(content.encode("utf-8"), filename=filename),
        )

    async def _read_command_json(self, msg: fluxer.Message) -> Any | None:
        attachment = next(
            (
                item
                for item in msg.attachments
                if (item.filename or "").lower().endswith(".json")
            ),
            None,
        )

        if attachment is not None:
            if attachment.size and attachment.size > MAX_UPLOAD_BYTES:
                await msg.reply(
                    f"❌ ファイルが大きすぎます（最大 {MAX_UPLOAD_BYTES // 1024} KiB）。"
                )
                return None

            if self._session is None or self._session.closed:
                self._session = aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=20)
                )

            try:
                async with self._session.get(attachment.url) as response:
                    if response.status != 200:
                        await msg.reply(
                            f"❌ ファイルの取得に失敗しました（HTTP {response.status}）。"
                        )
                        return None
                    raw_bytes = await response.content.read(MAX_UPLOAD_BYTES + 1)
            except Exception:
                log.exception("カスタムコマンドJSONのダウンロードに失敗しました。")
                await msg.reply("❌ ファイルの取得に失敗しました。")
                return None

            if len(raw_bytes) > MAX_UPLOAD_BYTES:
                await msg.reply(
                    f"❌ ファイルが大きすぎます（最大 {MAX_UPLOAD_BYTES // 1024} KiB）。"
                )
                return None

            try:
                return json.loads(raw_bytes.decode("utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError) as e:
                await msg.reply(f"❌ JSONを読み込めませんでした。\n{e}")
                return None

        # 添付がない場合は、メッセージ内のJSONにも対応する
        parts = msg.content.split(maxsplit=2)
        inline = parts[2].strip() if len(parts) > 2 else ""
        if inline.startswith("```") and inline.endswith("```"):
            inline = inline[3:-3].strip()
            if inline.lower().startswith("json"):
                inline = inline[4:].lstrip()

        if inline.startswith("{"):
            try:
                return json.loads(inline)
            except json.JSONDecodeError as e:
                await msg.reply(f"❌ JSONを読み込めませんでした。\n{e}")
                return None

        await msg.reply(
            "使用方法: `!.cc create` にJSONファイルを添付してください。"
        )
        return None

    # -------------------------------------------------------------------------
    # カスタムコマンドの実行
    # -------------------------------------------------------------------------

    async def _execute_named_command(
        self, msg: fluxer.Message, name: str, rest: str
    ):
        data = await self._find_command(msg.guild_id, name)
        if data is None:
            await msg.reply(
                f"❌ カスタムコマンド「{name}」が見つかりません。\n"
                "`!.cc list` で一覧を確認できます。"
            )
            return

        await self._execute_command(msg, data, rest)

    async def _handle_dynamic_command(self, msg: fluxer.Message, name: str):
        if msg.author.bot or msg.guild_id is None:
            return

        prefix = await self.bot._check_prefix(msg)
        if prefix is None:
            return

        content = msg.content[len(prefix) :]
        if not content.startswith(name):
            return

        rest = content[len(name) :]
        if rest and not rest[0].isspace():
            # `!.exampleextra` のような別トークンは実行しない
            return

        data = await self._find_command(msg.guild_id, name)
        if data is None:
            return

        await self._execute_command(msg, data, rest.strip())

    async def _execute_command(
        self, msg: fluxer.Message, data: dict[str, Any], raw_args: str
    ):
        required_permissions = int(data.get("user_permissions", 0))
        if required_permissions and not await self._has_permissions(
            msg, required_permissions
        ):
            await msg.reply(
                "❌ このカスタムコマンドを実行する権限がありません。"
            )
            return

        try:
            argument_values = self._parse_arguments(data, raw_args)
        except CommandUsageError as e:
            await msg.reply(str(e))
            return

        # 使用されている変数だけを解決する
        placeholders: set[str] = set()
        for response in data.get("response", []):
            content = response.get("content")
            if isinstance(content, str):
                placeholders.update(PLACEHOLDER_RE.findall(content))
            for embed in response.get("embeds", []):
                for text in _iter_embed_texts(embed):
                    placeholders.update(PLACEHOLDER_RE.findall(text))

        values = await self._build_variable_values(
            placeholders, msg, argument_values
        )

        errors: list[str] = []

        for response in sorted(
            data.get("response", []), key=lambda item: item["id"]
        ):
            try:
                content, embeds = self._render_response(response, values)
                if content is None and not embeds:
                    continue

                response_type = response["type"]
                if response_type == 1:
                    channel = await self._current_channel(msg)
                    await channel.send(content=content, embeds=embeds or None)
                elif response_type == 2:
                    await msg.reply(content=content, embeds=embeds or None)
                elif response_type == 3:
                    channel = await self._resolve_target_channel(
                        msg.guild_id, response.get("channel_id")
                    )
                    if channel is None:
                        errors.append(
                            f"response {response['id']}: "
                            "指定されたチャンネルがこのサーバー内にありません。"
                        )
                        continue
                    await channel.send(content=content, embeds=embeds or None)
            except Exception:
                log.exception(
                    "カスタムコマンド「%s」の response %s の送信に失敗しました。",
                    data.get("name"),
                    response.get("id"),
                )
                errors.append(
                    f"response {response.get('id')}: 送信に失敗しました。"
                )

        if errors:
            try:
                await msg.reply(
                    "⚠️ カスタムコマンドの実行中にエラーが発生しました。\n"
                    + "\n".join(errors[:3])
                )
            except Exception:
                log.exception("カスタムコマンドのエラー通知に失敗しました。")

    def _parse_arguments(
        self, data: dict[str, Any], raw_args: str
    ) -> dict[str, Any]:
        return parse_command_arguments(data, raw_args)

    def _command_usage(self, data: dict[str, Any]) -> str:
        return format_command_usage(data)

    def _render_response(
        self, response: dict[str, Any], values: dict[str, str]
    ) -> tuple[str | None, list[dict[str, Any]]]:
        content = None
        if "content" in response:
            content = self._render_text(response["content"], values)
            if len(content) > MAX_CONTENT_LENGTH:
                content = content[: MAX_CONTENT_LENGTH - 1] + "…"
            if not content:
                content = None

        embeds = []
        for embed in response.get("embeds", []):
            rendered = self._trim_embed(self._render_embed(embed, values))
            if any(
                key in rendered
                for key in (
                    "title",
                    "description",
                    "fields",
                    "author",
                    "footer",
                    "image",
                    "thumbnail",
                )
            ):
                embeds.append(rendered)

        total = len(content or "") + sum(_embed_length(embed) for embed in embeds)
        while embeds and total > MAX_MESSAGE_TEXT:
            total -= _embed_length(embeds.pop())

        if total > MAX_MESSAGE_TEXT and content:
            allowed = max(0, MAX_MESSAGE_TEXT - total + len(content))
            content = content[:allowed] if allowed else None

        return content, embeds

    def _render_text(self, template: str, values: dict[str, str]) -> str:
        return PLACEHOLDER_RE.sub(
            lambda match: values.get(match.group(1), match.group(0)),
            template,
        )

    def _render_embed(
        self, embed: dict[str, Any], values: dict[str, str]
    ) -> dict[str, Any]:
        rendered: dict[str, Any] = {}

        for key in ("title", "description", "url", "timestamp"):
            if key in embed:
                rendered[key] = self._render_text(embed[key], values)

        if "color" in embed:
            rendered["color"] = embed["color"]

        footer = embed.get("footer")
        if footer:
            rendered_footer = {
                "text": self._render_text(footer["text"], values)
            }
            if "icon_url" in footer:
                rendered_footer["icon_url"] = self._render_text(
                    footer["icon_url"], values
                )
            rendered["footer"] = rendered_footer

        author = embed.get("author")
        if author:
            rendered_author = {
                "name": self._render_text(author["name"], values)
            }
            if "url" in author:
                rendered_author["url"] = self._render_text(
                    author["url"], values
                )
            if "icon_url" in author:
                rendered_author["icon_url"] = self._render_text(
                    author["icon_url"], values
                )
            rendered["author"] = rendered_author

        for key in ("image", "thumbnail"):
            value = embed.get(key)
            if value:
                rendered[key] = {
                    "url": self._render_text(value["url"], values)
                }

        if embed.get("fields"):
            rendered["fields"] = [
                {
                    "name": self._render_text(field["name"], values),
                    "value": self._render_text(field["value"], values),
                    "inline": field["inline"],
                }
                for field in embed["fields"]
            ]

        return rendered

    def _trim_embed(self, embed: dict[str, Any]) -> dict[str, Any]:
        """変数展開後に文字数が増えすぎた場合の最終調整。"""
        while _embed_length(embed) > MAX_MESSAGE_TEXT and embed.get("fields"):
            embed["fields"].pop()

        if _embed_length(embed) > MAX_MESSAGE_TEXT:
            description = embed.get("description") or ""
            other = _embed_length(embed) - len(description)
            allowed = max(0, MAX_MESSAGE_TEXT - other)
            if allowed:
                embed["description"] = description[:allowed]
            else:
                embed.pop("description", None)

        if _embed_length(embed) > MAX_MESSAGE_TEXT:
            embed.pop("title", None)
            embed.pop("author", None)
            embed.pop("footer", None)

        return embed

    # -------------------------------------------------------------------------
    # 変数
    # -------------------------------------------------------------------------

    async def _build_variable_values(
        self,
        placeholders: set[str],
        msg: fluxer.Message,
        argument_values: dict[str, Any],
    ) -> dict[str, str]:
        if not placeholders:
            return {}

        namespaces = {
            placeholder.split(".", 1)[0] for placeholder in placeholders
        }

        guild = msg.guild
        if guild is None and msg.guild_id is not None:
            guild = self.bot.get_guild(msg.guild_id)
        if guild is None and msg.guild_id is not None:
            try:
                guild = await self.bot.fetch_guild(str(msg.guild_id))
            except Exception:
                guild = None

        channel = msg.channel
        if channel is None and msg.channel_id is not None:
            try:
                channel = await self.bot.fetch_channel(str(msg.channel_id))
            except Exception:
                channel = None

        highest_role = None
        if "role" in namespaces and guild is not None:
            try:
                member = await self._get_member(guild, msg.author.id)
                roles = await self._get_roles(guild)
                role_map = {role.id: role for role in roles}

                member_roles = [
                    role_map[role_id]
                    for role_id in member.roles
                    if role_id in role_map
                ]
                if member_roles:
                    highest_role = max(
                        member_roles, key=lambda role: role.position
                    )
                else:
                    highest_role = role_map.get(guild.id)
                    if highest_role is None and roles:
                        highest_role = max(roles, key=lambda role: role.position)
            except Exception:
                log.exception("ロール変数の解決に失敗しました。")

        values: dict[str, str] = {}
        for placeholder in placeholders:
            namespace, attribute = placeholder.split(".", 1)
            value: Any = None

            if namespace == "user":
                value = self._user_attribute(msg.author, attribute)
            elif namespace == "role" and highest_role is not None:
                value = self._role_attribute(highest_role, attribute)
            elif namespace == "guild" and guild is not None:
                value = self._guild_attribute(guild, attribute)
            elif namespace == "channel" and channel is not None:
                value = self._channel_attribute(channel, attribute)
            elif namespace == "args":
                value = argument_values.get(attribute)

            if value is None:
                continue

            text = str(value)
            if len(text) > MAX_VARIABLE_LENGTH:
                text = text[: MAX_VARIABLE_LENGTH - 1] + "…"
            values[placeholder] = text

        return values

    @staticmethod
    def _user_attribute(user: fluxer.User, attribute: str) -> Any:
        if attribute in ("name", "display_name"):
            return user.display_name
        if attribute == "id":
            return user.id
        if attribute == "username":
            return user.username
        if attribute == "global_name":
            return user.global_name
        if attribute == "discriminator":
            return user.discriminator
        if attribute == "mention":
            return user.mention
        if attribute == "avatar_url":
            return user.avatar_url
        if attribute == "default_avatar_url":
            return user.default_avatar_url
        if attribute == "bot":
            return user.bot
        if attribute == "created_at":
            return user.created_at.isoformat()
        return None

    @staticmethod
    def _role_attribute(role: fluxer.Role, attribute: str) -> Any:
        if attribute == "id":
            return role.id
        if attribute == "name":
            return role.name
        if attribute == "mention":
            return role.mention
        if attribute == "color":
            return role.color
        if attribute == "position":
            return role.position
        if attribute == "hoist":
            return role.hoist
        if attribute == "permissions":
            return role.permissions
        if attribute == "created_at":
            return role.created_at.isoformat()
        return None

    @staticmethod
    def _guild_attribute(guild: fluxer.Guild, attribute: str) -> Any:
        if attribute == "id":
            return guild.id
        if attribute == "name":
            return guild.name
        if attribute == "icon_url":
            return guild.icon_url
        if attribute == "owner_id":
            return guild.owner_id
        if attribute == "member_count":
            return guild.member_count
        if attribute == "created_at":
            return guild.created_at.isoformat()
        return None

    @staticmethod
    def _channel_attribute(channel: fluxer.Channel, attribute: str) -> Any:
        if attribute == "id":
            return channel.id
        if attribute == "name":
            return channel.name
        if attribute == "mention":
            return channel.mention
        if attribute == "topic":
            return channel.topic
        if attribute == "nsfw":
            return channel.nsfw
        if attribute == "type":
            return channel.type
        if attribute == "parent_id":
            return channel.parent_id
        if attribute == "guild_id":
            return channel.guild_id
        if attribute == "created_at":
            return channel.created_at.isoformat()
        return None

    # -------------------------------------------------------------------------
    # 権限・キャッシュ
    # -------------------------------------------------------------------------

    async def _has_permissions(
        self,
        msg: fluxer.Message,
        required: int,
        *,
        fresh: bool = False,
    ) -> bool:
        if required == 0:
            return True
        if msg.guild_id is None:
            return False

        guild = msg.guild or self.bot.get_guild(msg.guild_id)
        if guild is None:
            try:
                guild = await self.bot.fetch_guild(str(msg.guild_id))
            except Exception:
                log.exception("ギルド情報の取得に失敗しました。")
                return False

        if guild.owner_id is not None and guild.owner_id == msg.author.id:
            return True

        try:
            if fresh:
                http = msg._http or self.bot._http
                member_data, roles_data = await asyncio.gather(
                    http.get_guild_member(msg.guild_id, msg.author.id),
                    http.get_guild_roles(msg.guild_id),
                )
                member_role_ids = {
                    int(role_id) for role_id in member_data.get("roles", [])
                }
                computed = 0
                for role in roles_data:
                    role_id = int(role["id"])
                    if role_id == msg.guild_id or role_id in member_role_ids:
                        computed |= int(role.get("permissions", 0))
            else:
                member = await self._get_member(guild, msg.author.id)
                roles = await self._get_roles(guild)
                member_role_ids = set(member.roles)
                computed = 0
                for role in roles:
                    if role.id == guild.id or role.id in member_role_ids:
                        computed |= role.permissions
        except Exception:
            log.exception("権限の計算に失敗しました。")
            return False

        if computed & int(fluxer.Permissions.ADMINISTRATOR):
            return True

        return (computed & required) == required

    async def _get_member(
        self, guild: fluxer.Guild, user_id: int
    ) -> fluxer.GuildMember:
        key = (guild.id, user_id)
        now = asyncio.get_running_loop().time()

        cached = self._member_cache.get(key)
        if cached is not None and cached[0] > now:
            return cached[1]

        member = await guild.fetch_member(user_id)
        self._member_cache[key] = (now + MEMBER_CACHE_TTL, member)
        self._prune_cache(self._member_cache, now)
        return member

    async def _get_roles(self, guild: fluxer.Guild) -> list[fluxer.Role]:
        now = asyncio.get_running_loop().time()

        cached = self._roles_cache.get(guild.id)
        if cached is not None and cached[0] > now:
            return cached[1]

        roles = await guild.fetch_roles()
        self._roles_cache[guild.id] = (now + ROLES_CACHE_TTL, roles)
        self._prune_cache(self._roles_cache, now)
        return roles

    @staticmethod
    def _prune_cache(cache: dict, now: float) -> None:
        if len(cache) < 5000:
            return
        for key, value in list(cache.items()):
            if value[0] <= now:
                cache.pop(key, None)

    async def _current_channel(self, msg: fluxer.Message) -> fluxer.Channel:
        if msg.channel is not None:
            return msg.channel
        return await self.bot.fetch_channel(str(msg.channel_id))

    async def _resolve_target_channel(
        self, guild_id: int | None, channel_id: Any
    ) -> fluxer.Channel | None:
        if guild_id is None or channel_id is None:
            return None

        try:
            channel_id_int = int(channel_id)
        except (TypeError, ValueError):
            return None

        cached = self.bot._channels.get(channel_id_int)
        if cached is not None and cached.guild_id == guild_id:
            return cached

        try:
            channel = await self.bot.fetch_channel(str(channel_id_int))
        except Exception:
            return None

        if channel.guild_id != guild_id:
            return None
        return channel

    # -------------------------------------------------------------------------
    # データベース・グローバルコマンド
    # -------------------------------------------------------------------------

    async def _name_conflict(self, guild_id: str, name: str) -> str | None:
        if name in self._global_commands:
            return "全サーバー向けのカスタムコマンドに存在する"

        # 動的登録分を除いた「組み込みコマンド」を再計算する
        builtins = set(self.bot._commands) - self._registered_names
        self._builtin_commands = builtins
        if name in builtins or name in RESERVED_NAMES:
            return "既存のコマンドと重複する"

        async with self.bot.DB.execute(
            "SELECT 1 FROM custom_commands WHERE guild_id = ? AND name = ?",
            (guild_id, name),
        ) as cursor:
            row = await cursor.fetchone()
        if row is not None:
            return "このサーバーにすでに存在する"

        return None

    async def _get_guild_commands(
        self, guild_id: int | None
    ) -> dict[str, dict[str, Any]]:
        if guild_id is None:
            return {}

        key = int(guild_id)
        cached = self._guild_command_cache.get(key)
        if cached is not None:
            return cached

        async with self._cache_lock:
            cached = self._guild_command_cache.get(key)
            if cached is not None:
                return cached

            commands: dict[str, dict[str, Any]] = {}
            async with self.bot.DB.execute(
                "SELECT name, data FROM custom_commands WHERE guild_id = ?",
                (str(guild_id),),
            ) as cursor:
                rows = await cursor.fetchall()

            for stored_name, raw_data in rows:
                try:
                    data = normalize_command(json.loads(raw_data))
                except Exception:
                    log.exception(
                        "保存済みカスタムコマンド「%s」の読み込みに失敗しました。",
                        stored_name,
                    )
                    continue
                commands[stored_name] = data

            self._guild_command_cache[key] = commands
            return commands

    async def _find_command(
        self, guild_id: int | None, name: str
    ) -> dict[str, Any] | None:
        commands = await self._get_guild_commands(guild_id)
        data = commands.get(name)
        if data is not None:
            return data
        return self._global_commands.get(name)

    async def _load_global_commands(self) -> None:
        def read_files() -> list[tuple[str, dict[str, Any]]]:
            results: list[tuple[str, dict[str, Any]]] = []
            if not GLOBAL_CC_DIR.is_dir():
                return results

            for path in sorted(GLOBAL_CC_DIR.glob("*.json")):
                try:
                    raw = json.loads(path.read_text(encoding="utf-8-sig"))
                    results.append((path.name, normalize_command(raw)))
                except Exception as e:
                    log.warning(
                        "グローバルカスタムコマンド「%s」の読み込みに失敗しました: %s",
                        path.name,
                        e,
                    )
            return results

        loaded = await asyncio.to_thread(read_files)

        commands: dict[str, dict[str, Any]] = {}
        for filename, data in loaded:
            name = data["name"]
            if name in commands:
                log.warning(
                    "グローバルカスタムコマンド「%s」は重複しているため、%s を無視します。",
                    name,
                    filename,
                )
                continue
            if name in RESERVED_NAMES:
                log.warning(
                    "グローバルカスタムコマンド「%s」は予約名のため無視します。",
                    name,
                )
                continue
            commands[name] = data

        self._global_commands = commands

    # -------------------------------------------------------------------------
    # 動的コマンド登録 (`!.<name>`)
    # -------------------------------------------------------------------------

    async def _sync_dynamic_commands(self) -> None:
        async with self._sync_lock:
            async with self.bot.DB.execute(
                "SELECT DISTINCT name FROM custom_commands"
            ) as cursor:
                rows = await cursor.fetchall()

            desired_names = set(self._global_commands)
            desired_names.update(row[0] for row in rows)

            builtins = set(self.bot._commands) - self._registered_names
            self._builtin_commands = builtins

            # 削除されたコマンドの登録を解除する
            for name in list(self._registered_names):
                if name in desired_names:
                    continue
                handler = self._registered_handlers.pop(name, None)
                if handler is not None and self.bot._commands.get(name) is handler:
                    self.bot._commands.pop(name, None)
                self._registered_names.discard(name)

            # 新しいコマンドを登録する
            for name in sorted(desired_names):
                if name in self._registered_names:
                    continue
                if name in builtins or name in RESERVED_NAMES:
                    continue
                self._register_dynamic_command(name)

    def _register_dynamic_command(self, name: str) -> None:
        async def handler(message: fluxer.Message):
            await self._handle_dynamic_command(message, name)

        handler.__name__ = f"custom_command_{name}"
        self.bot.command(name=name)(handler)
        self._registered_handlers[name] = handler
        self._registered_names.add(name)

    # -------------------------------------------------------------------------
    # ユーティリティ
    # -------------------------------------------------------------------------

    @staticmethod
    def _chunk_lines(lines: list[str], limit: int) -> list[str]:
        chunks: list[str] = []
        current = ""

        for line in lines:
            addition = line + "\n"
            if current and len(current) + len(addition) > limit:
                chunks.append(current.rstrip("\n"))
                current = ""
            current += addition

        if current:
            chunks.append(current.rstrip("\n"))

        return chunks or [""]


async def init_db(bot: fluxer.Bot) -> None:
    async with bot.DB.execute(
        """
        CREATE TABLE IF NOT EXISTS custom_commands (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            name TEXT NOT NULL,
            data TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (guild_id, name)
        )
        """
    ):
        pass

    async with bot.DB.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_custom_commands_guild
        ON custom_commands (guild_id)
        """
    ):
        pass

    await bot.DB.commit()


async def setup(bot: fluxer.Bot):
    await init_db(bot)
    await bot.add_cog(CommandsCog(bot))


async def teardown(bot: fluxer.Bot):
    await bot.remove_cog(CommandsCog.__name__)
