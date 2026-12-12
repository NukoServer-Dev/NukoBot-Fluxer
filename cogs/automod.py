import asyncio
import re

import fluxer

from settings.automod import AUTOMODS


class AutoModCog(fluxer.Cog):
    def __init__(self, bot: fluxer.Bot):
        super().__init__(bot)

        self.AUTOMODS = AUTOMODS
        self.AUTOMOD_IDS = list(AUTOMODS)
        self.ACTION_IDS = ["none", "send_message"]
        self.PATTERNS = {
            automod_id: self.compile_patterns(config)
            for automod_id, config in AUTOMODS.items()
        }

    @staticmethod
    def compile_patterns(config: dict):
        patterns = config.get("patterns", config.get("regex", []))
        if isinstance(patterns, (str, re.Pattern)):
            patterns = [patterns]

        return [
            re.compile(pattern) if isinstance(pattern, str) else pattern
            for pattern in patterns
        ]

    def usage_text(self):
        automod_list_text = ", ".join(self.AUTOMOD_IDS)
        return (
            "使用方法:\n"
            "`!.automod create <automod_id>`\n"
            "`!.automod delete <automod_id>`\n"
            "`!.automod punishment <count> <action>`\n"
            "`!.automod punishments`\n\n"
            f"AutoModのID一覧: {automod_list_text}"
        )

    def invalid_automod_text(self):
        automod_list_text = ", ".join(self.AUTOMOD_IDS)
        return f"不正なAutoModのIDです。\n使用可能なID一覧: {automod_list_text}"

    @fluxer.Cog.command(name="automod")
    @fluxer.has_permission(fluxer.Permissions.MANAGE_GUILD)
    async def automod(self, msg: fluxer.Message):
        split_message = msg.content.split()
        if len(split_message) < 2:
            await msg.reply(self.usage_text())
            return

        sub_command_name = split_message[1]

        if sub_command_name == "create":
            if len(split_message) < 3:
                await msg.reply("使用方法: `!.automod create <automod_id>`")
                return

            automod_id = split_message[2]
            if automod_id not in self.AUTOMOD_IDS:
                await msg.reply(self.invalid_automod_text())
                return

            await self.bot.CURSUR.execute(
                "SELECT guild_id, automod_id FROM automod WHERE guild_id = ? AND automod_id = ?",
                (
                    str(msg.guild_id),
                    str(automod_id),
                ),
            )
            setting = await self.bot.CURSUR.fetchone()

            if setting:
                await msg.reply(f"そのAutoModはすでに有効です。")
                return

            await self.bot.CURSUR.execute(
                "INSERT INTO automod (guild_id, automod_id) VALUES (?, ?)",
                (str(msg.guild_id), automod_id),
            )
            await self.bot.DB.commit()

            await msg.reply(f"「{automod_id}」というAutoModを有効にしました。")
        elif sub_command_name == "delete":
            if len(split_message) < 3:
                await msg.reply("使用方法: `!.automod delete <automod_id>`")
                return

            automod_id = split_message[2]
            if automod_id not in self.AUTOMOD_IDS:
                await msg.reply(self.invalid_automod_text())
                return

            await self.bot.CURSUR.execute(
                "SELECT guild_id, automod_id FROM automod WHERE guild_id = ? AND automod_id = ?",
                (
                    str(msg.guild_id),
                    str(automod_id),
                ),
            )
            setting = await self.bot.CURSUR.fetchone()

            if not setting:
                await msg.reply(f"そのAutoModはすでに無効です。")
                return

            await self.bot.CURSUR.execute(
                "DELETE FROM automod WHERE guild_id = ? AND automod_id = ?",
                (
                    str(msg.guild_id),
                    automod_id,
                ),
            )
            await self.bot.DB.commit()

            await msg.reply(f"「{automod_id}」というAutoModを無効にしました。")
        elif sub_command_name == "punishment":
            if len(split_message) < 4:
                await msg.reply(
                    "使用方法: `!.automod punishment <count> <action>`"
                )
                return

            count = split_message[2]
            try:
                count = int(count)
            except ValueError:
                await msg.reply("不正な数字です。")
                return

            action = split_message[3]
            if action not in self.ACTION_IDS:
                action_list_text = ", ".join(self.ACTION_IDS)
                await msg.reply(
                    f"不正なアクションIDです。\n使用可能なID一覧: {action_list_text}"
                )
                return

            await self.bot.CURSUR.execute(
                "SELECT count, action, guild_id FROM punishments WHERE guild_id = ? AND count = ?",
                (
                    str(msg.guild_id),
                    count,
                ),
            )
            setting = await self.bot.CURSUR.fetchone()

            if not setting:
                await self.bot.CURSUR.execute(
                    "INSERT INTO punishments (count, action, guild_id) VALUES (?, ?, ?)",
                    (count, action, str(msg.guild_id)),
                )
                await self.bot.DB.commit()
            else:
                await self.bot.CURSUR.execute(
                    "UPDATE punishments SET action = ? WHERE guild_id = ? AND count = ?",
                    (
                        action,
                        str(msg.guild_id),
                        count,
                    ),
                )
                await self.bot.DB.commit()

            await msg.reply(f"{count}回目の警告で、{action}を実行するようにしました。")
        elif sub_command_name == "punishments":
            await self.bot.CURSUR.execute(
                "SELECT count, action, guild_id FROM punishments WHERE guild_id = ?",
                (str(msg.guild_id),),
            )
            rows = await self.bot.CURSUR.fetchall()
            text = ""
            for r in sorted(rows):
                if r[1] == "none":
                    continue
                text += f"{r[0]}回目: {r[1]}\n"
            await msg.reply(
                embed=fluxer.Embed(description=text, title="何回目の警告で何をするか")
            )

    @fluxer.Cog.command(name="clear_warn")
    @fluxer.has_permission(fluxer.Permissions.MANAGE_GUILD)
    async def clear_warn(self, msg: fluxer.Message):
        split_message = msg.content.split()
        if len(split_message) != 2:
            await msg.reply("使用方法: `!.clear_warn <user_id>`")
            return
        try:
            user_id = int(split_message[1])
            user = await msg.guild.fetch_member(user_id)

            if not user:
                await msg.reply("不明なユーザーIDです。")
                return
        except:
            await msg.reply("不明なユーザーIDです。")
            return

        await self.bot.CURSUR.execute(
            "SELECT count, guild_id, user_id FROM warns WHERE guild_id = ? AND user_id = ?",
            (
                str(msg.guild_id),
                str(user.user.id),
            ),
        )
        setting = await self.bot.CURSUR.fetchone()
        count = 0
        if not setting:
            await self.bot.CURSUR.execute(
                "INSERT INTO warns (guild_id, user_id, count) VALUES (?, ?, ?)",
                (
                    str(msg.guild_id),
                    str(user.user.id),
                    count,
                ),
            )
            await self.bot.DB.commit()
        else:
            await self.bot.CURSUR.execute(
                "UPDATE warns SET count = ? WHERE guild_id = ? AND user_id = ?",
                (
                    count,
                    str(msg.guild_id),
                    str(user.user.id),
                ),
            )
            await self.bot.DB.commit()
        await msg.reply(f"{user.user.display_name} の警告を削除しました。")

    async def warn(self, guild_id: str, user_id: str):
        await self.bot.CURSUR.execute(
            "SELECT count, guild_id, user_id FROM warns WHERE guild_id = ? AND user_id = ?",
            (
                str(guild_id),
                str(user_id),
            ),
        )
        setting = await self.bot.CURSUR.fetchone()
        count = 1
        if not setting:
            await self.bot.CURSUR.execute(
                "INSERT INTO warns (guild_id, user_id, count) VALUES (?, ?, ?)",
                (
                    str(guild_id),
                    str(user_id),
                    count,
                ),
            )
            await self.bot.DB.commit()
        else:
            count = setting[0] + 1
            await self.bot.CURSUR.execute(
                "UPDATE warns SET count = ? WHERE guild_id = ? AND user_id = ?",
                (
                    count,
                    str(guild_id),
                    str(user_id),
                ),
            )
            await self.bot.DB.commit()

        return count

    async def execute_punishment_message(
        self, message: fluxer.Message, action: str, memo: str, count: int
    ):
        if action == "send_message":
            await message.channel.send(
                embed=fluxer.Embed(
                    description=f"{message.author.mention}が{memo}ため、処罰されました。\n\nこれは{count}回目の警告です。"
                )
            )

    async def get_enabled_automods(self, guild_id: str):
        await self.bot.CURSUR.execute(
            "SELECT automod_id FROM automod WHERE guild_id = ?",
            (str(guild_id),),
        )
        rows = await self.bot.CURSUR.fetchall()
        return {row[0] for row in rows}

    async def process_automod(self, message: fluxer.Message, automod_id: str):
        config = self.AUTOMODS[automod_id]

        matched = any(
            pattern.search(message.content)
            for pattern in self.PATTERNS[automod_id]
        )
        if not matched:
            return False

        if config.get("delete", True):
            await message.delete()

        count = await self.warn(str(message.guild_id), str(message.author.id))

        await self.bot.CURSUR.execute(
            "SELECT count, action, guild_id FROM punishments WHERE guild_id = ? AND count = ?",
            (
                str(message.guild_id),
                count,
            ),
        )
        setting = await self.bot.CURSUR.fetchone()
        if not setting:
            return True

        memo = (
            config.get("punishment")
            or config.get("description")
            or config.get("name")
            or automod_id
        )
        await self.execute_punishment_message(message, setting[1], memo, count)

        return True

    @fluxer.Cog.listener(name="on_message")
    async def on_message_automod(self, message: fluxer.Message):
        if message.author.id == self.bot.user.id:
            return

        enabled_automods = await self.get_enabled_automods(message.guild_id)

        for automod_id in self.AUTOMOD_IDS:
            if automod_id not in enabled_automods:
                continue
            if await self.process_automod(message, automod_id):
                return


async def init_db(bot: fluxer.Bot):
    await bot.CURSUR.execute(
        """
        CREATE TABLE IF NOT EXISTS automod (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            automod_id TEXT NOT NULL
        )
        """
    )

    # 警告
    await bot.CURSUR.execute(
        """
        CREATE TABLE IF NOT EXISTS warns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            count INTEGER NOT NULL
        )
        """
    )

    # 警告と処罰
    await bot.CURSUR.execute(
        """
        CREATE TABLE IF NOT EXISTS punishments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            action TEXT NOT NULL,
            count INTEGER NOT NULL
        )
        """
    )


async def setup(bot: fluxer.Bot):
    await bot.add_cog(AutoModCog(bot))

    asyncio.create_task(init_db(bot))


async def teardown(bot: fluxer.Bot):
    await bot.remove_cog(AutoModCog(bot).__class__.__name__)
