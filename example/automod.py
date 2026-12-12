import re

# AutoModの設定
#
# キーがAutoModのIDになります。
# ここに項目を追加するだけで、コマンド・ヘルプ・自動検出に反映されます。
#
# name        : ヘルプなどに表示する名前
# description : ヘルプなどに表示する説明
# patterns    : 検出する正規表現（文字列 / re.Pattern / そのリスト）
# punishment  : 処罰メッセージに表示する文言
# delete      : 検出したメッセージを削除するか（省略時: True）
#
# `patterns`の代わりに`regex`というキーでも指定できます。
AUTOMODS = {
    "invite": {
        "name": "Fluxer招待リンク",
        "description": "Fluxerの招待リンクを検出します。",
        "patterns": [
            re.compile(r"fluxer\.gg/.+"),
        ],
        "punishment": "招待リンクを送信した",
    },
    "discord_invite": {
        "name": "Discord招待リンク",
        "description": "Discordの招待リンクを検出します。",
        "patterns": [
            re.compile(r"(discord\.(gg|com/invite|app\.com/invite)[/\\][\w-]+)"),
        ],
        "punishment": "Discord招待リンクを送信した",
    },

    # 追加のサンプル: 「ng_word」というAutoModを追加する場合
    # "ng_word": {
    #     "name": "NGワード",
    #     "description": "NGワードを含むメッセージを検出します。",
    #     "patterns": [
    #         r"ngword1",
    #         re.compile(r"ngword2", re.IGNORECASE),
    #     ],
    #     "punishment": "NGワードを送信した",
    #     "delete": False,  # メッセージを削除したくない場合はFalse
    # },
}
