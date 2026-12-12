カスタムコマンド機能をcogs/commands.pyに、作成してください。
また、example/commands_parse.pyにサンプルのパースコードを書き、
settings/commands_parse.pyに置くようにしてください。

サーバーの管理権限を必要にしてください。
また、コマンドはサーバーごとに分けてください。
`!.cc create` jsonをアップロードして作成
`!.cc delete <name>` コマンドを削除
`!.cc list` コマンドリストを出力
`!.cc dump` コマンドをダンプ
`!.cc <name> <args>` カスタムコマンドを実行（1）
`!.<name> <args>` カスタムコマンドを実行（2）

また、コードはjson形式で、以下の仕様を使用してください。
```
{
    "response": [
        {
            "id": 1,
            "type": 1,
            "content": "サンプルの送信です。"
        },
        {
            "id": 2,
            "type": 2,
            "content": "サンプルの返信です。"
        },
        {
            "id": 3,
            "type": 3,
            "content": "サーバー内のチャンネルに送信",
            "channel_id": "チャンネルid"
        }
    ],
    "name": "example",
    "description": "サンプルコマンド",
    "args": [
        {
            "id": 1,
            "name": "引数1（テキスト）",
            "description": "引数1",
            "type": 1
        },
        {
            "id": 2,
            "name": "引数2（数字）",
            "description": "引数2",
            "type": 2
        }
    ],
    "user_premissons": 8
}
```
responseのidは、1 -> 2 -> 3..のように実行し、最大5個まで。
responseのtypeは以下のようになる。
- 1 .. 実行チャンネルに送信
- 2 .. 実行コマンドに返信
- 3 .. 指定チャンネルに送信（実行したサーバー内だけ）

nameはコマンド名、
descriptionはコマンドの説明。

argsはコマンドに必要な引数一覧で、
argsのidは、1 -> 2 -> 3..のように解釈し、最大5個まで引数を持てるように。

responseにはcontentやembedsを追加し、
contentはメッセージの内容、embedsはメッセージの埋め込み（最大5個）
embedsはfluxerの仕様に合わせ、
contentやembedsなどでテキストを指定するところには変数を使用できるようにする。

変数は、
user、role、guild、channelが使えて、
{user.name}や、{role.name}のように、する。

※すべてのサーバーに適用するカスタムコマンドは、jsonとして「cc」フォルダ、
サーバーごとのカスタムコマンドはデータベースにjsonとして保存するようにしてください。
また、同じ名前がサーバー内、もしくはすべてのサーバー向けにある場合は作成できないようにしてください。
さらに、作成コマンドや削除コマンド、ダンプできるコマンドはサーバー内のコマンドだけにしてください。

またコードはすべて非同期で実行し、
本場環境で耐えられるようにしてください。