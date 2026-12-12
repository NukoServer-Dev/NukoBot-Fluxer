# カスタムコマンド

サーバーごとに独自のテキストコマンドを追加できる機能です。
コマンドは JSON で定義し、変数展開・Embed・引数・権限などを設定できます。

- 実装: `cogs/commands.py`
- 引数パース: `settings/commands_parse.py`（サンプル: `example/commands_parse.py`）
- 設定（上限など）: `settings/commands.py`（サンプル: `example/commands.py`）
- グローバルコマンド: `cc/*.json`
- サーバーごとのコマンド: `data/data.db` の `custom_commands` テーブル

---

## 目次

1. [セットアップ](#セットアップ)
2. [コマンド一覧](#コマンド一覧)
3. [JSON の仕様](#json-の仕様)
   - [トップレベル](#トップレベル)
   - [response](#response)
   - [embeds](#embeds)
   - [args](#args)
4. [変数](#変数)
5. [実行時の挙動](#実行時の挙動)
6. [権限](#権限)
7. [グローバルコマンド](#グローバルコマンド)
8. [サンプル](#サンプル)
9. [設定項目](#設定項目)
10. [注意事項・トラブルシューティング](#注意事項トラブルシューティング)

---

## セットアップ

1. `example/commands.py` を `settings/commands.py` にコピーします。
2. `example/commands_parse.py` を `settings/commands_parse.py` にコピーします。
3. 全サーバーで共通のコマンドを使いたい場合は、`cc/` に JSON ファイルを置きます。
   リポジトリ同梱のサンプルは `cc-example/` にあります。利用する場合は `cc/` にコピーしてください
   （`cc/` が存在しない場合は作成してください）。
4. Bot を起動（または `!.reload commands`）します。

`settings/` は `.gitignore` の対象です。新規環境では必ずコピーしてください。

---

## コマンド一覧

`!.` は Bot のプレフィックスです。`n!` / `n?` でも同じように動作します。

| コマンド | 説明 | 必要な権限 |
|---|---|---|
| `!.cc create` | JSON を添付して、このサーバーのコマンドを作成 | サーバー管理 |
| `!.cc delete <name>` | このサーバーのコマンドを削除 | サーバー管理 |
| `!.cc list` | コマンド一覧を表示（このサーバー + 全サーバー） | サーバー管理 |
| `!.cc dump [name]` | このサーバーのコマンドを JSON でダンプ | サーバー管理 |
| `!.cc <name> [args...]` | カスタムコマンドを実行 | コマンドごとの設定 |
| `!.<name> [args...]` | カスタムコマンドを実行 | コマンドごとの設定 |

### `!.cc create`

- メッセージに **`.json` ファイルを添付**して送信します（最大 1 MiB）。
- 添付がない場合は、メッセージ本文の JSON も受け付けます。
  - 例: `!.cc create {"name": "hello", "response": [{"id": 1, "type": 2, "content": "hi"}]}`
  - コードブロック（```` ```json ````）にも対応しています。
- 次のいずれかに該当する名前は作成できません。
  - 組み込みコマンドと同じ名前
  - `cc` / `create` / `delete` / `list` / `dump`（予約名）
  - 全サーバー向け（`cc/*.json`）に存在する名前
  - 同じサーバーにすでに存在する名前

### `!.cc delete <name>`

- 削除できるのは **このサーバーのコマンドだけ**です。
- 全サーバー向けのコマンドは削除できません（`cc/` のファイルを直接編集してください）。

### `!.cc list`

- このサーバーのコマンドと、全サーバー向けコマンドを Embed で表示します。
- 件数が多い場合は最大 5 個の Embed に分割されます。

### `!.cc dump [name]`

- `name` を指定すると、そのコマンド 1 件を JSON で出力します。**そのまま `!.cc create` に再アップロードできます。**
- `name` を省略すると、このサーバーの全コマンドを次の形式で出力します。

```json
{
  "guild_id": "123456789012345678",
  "commands": [
    { "name": "...", "response": [], "args": [], "description": "", "user_premissons": 0 }
  ]
}
```

> 全件ダンプは `guild_id` を含むラッパー形式のため、そのまま再アップロードはできません。
> 復元する場合は `commands` 配列の各要素を個別にアップロードしてください。

---

## JSON の仕様

### トップレベル

```json
{
  "name": "hello",
  "description": "あいさつします",
  "response": [],
  "args": [],
  "user_premissons": 0
}
```

| キー | 型 | 必須 | 説明 |
|---|---|---|---|
| `name` | string | ✅ | コマンド名。1〜32 文字。使用可能: 英数字・`_`・`-`・日本語などの Unicode 単語文字。空白や記号の一部は使用不可 |
| `description` | string | | 説明。最大 1024 文字 |
| `response` | array | ✅ | 応答の配列。1〜5 個 |
| `args` | array | | 引数の配列。最大 5 個 |
| `user_premissons` | integer | | 実行に必要な権限ビットフィールド。省略時は `8`（管理者）。`0` で全員実行可能。`user_permissions` という綴りも受け付けます |

> `user_premissons` は仕様どおりの綴りです。
> このキーが無い場合は `user_permissions` も読み取ります。

### response

配列の要素は **`id` の昇順**で実行されます（配列の並び順ではありません）。
`id` は 1〜5 で重複不可です。

```json
{
  "id": 1,
  "type": 1,
  "content": "こんにちは、{user.name} さん！",
  "embeds": []
}
```

| キー | 型 | 必須 | 説明 |
|---|---|---|---|
| `id` | integer | ✅ | 1〜5。実行順。重複不可 |
| `type` | integer | ✅ | `1` = 実行チャンネルに送信 / `2` = 実行メッセージへ返信 / `3` = 指定チャンネルに送信 |
| `content` | string | ※ | 本文。最大 2000 文字。`content` か `embeds` のどちらかは必須 |
| `embeds` | array | ※ | Embed の配列。最大 5 個 |
| `channel_id` | string / integer | type=3 のみ必須 | 送信先チャンネル ID。**同じサーバー内のチャンネルのみ** |

`content` と `embeds` の合計文字数は 6000 文字以内である必要があります。

#### type の意味

| type | 送信先 | 返信（リプライ） |
|---|---|---|
| `1` | コマンドを実行したチャンネル | なし（通常送信） |
| `2` | コマンドを実行したメッセージ | あり |
| `3` | `channel_id` のチャンネル | なし（通常送信） |

`type: 3` で指定したチャンネルが存在しない、または別サーバーの場合は送信されず、
実行メッセージに警告（⚠️）が返ります。

### embeds

Embed は fluxer の Embed 仕様に沿っています。

```json
{
  "title": "タイトル",
  "description": "説明",
  "url": "https://example.com",
  "color": 5793266,
  "timestamp": "2026-01-01T00:00:00+00:00",
  "footer": { "text": "フッター", "icon_url": "https://example.com/icon.png" },
  "image": { "url": "https://example.com/image.png" },
  "thumbnail": { "url": "https://example.com/thumb.png" },
  "author": {
    "name": "作者",
    "url": "https://example.com",
    "icon_url": "https://example.com/author.png"
  },
  "fields": [
    { "name": "フィールド名", "value": "値", "inline": true }
  ]
}
```

| キー | 制限 |
|---|---|
| `title` | 256 文字 |
| `description` | 4096 文字 |
| `url` | 2048 文字 |
| `color` | 0 〜 `0xFFFFFF` の整数 |
| `timestamp` | 64 文字（ISO 8601 文字列） |
| `footer.text` | 2048 文字（必須） |
| `footer.icon_url` | 2048 文字 |
| `author.name` | 256 文字（必須） |
| `author.url` / `author.icon_url` | 2048 文字 |
| `image.url` / `thumbnail.url` | 2048 文字（必須） |
| `fields` | 最大 25 個 |
| `fields[].name` | 256 文字（必須・空不可） |
| `fields[].value` | 1024 文字（必須・空不可） |
| `fields[].inline` | `true` / `false`（省略時 `false`） |

- `title` / `description` / `fields` / `author` / `footer` / `image` / `thumbnail` の
  いずれか 1 つ以上が必要です（空の Embed は不可）。

### args

引数は **`id` の昇順**で解釈されます。`id` は 1〜5 で重複不可です。

```json
{
  "id": 1,
  "name": "text",
  "description": "好きな文字列",
  "type": 1
}
```

| キー | 型 | 必須 | 説明 |
|---|---|---|---|
| `id` | integer | ✅ | 1〜5。引数の順番 |
| `name` | string | ✅ | 引数名。最大 100 文字。`{args.<name>}` で参照できる |
| `description` | string | | 説明。最大 256 文字 |
| `type` | integer | ✅ | `1` = テキスト / `2` = 数値 |

#### 引数の解釈

- `shlex` 形式で分割されます（`"hello world"` のような引用符に対応）。
- 引数の数が足りない場合は使用方法が返ります。
- 引数が余った場合:
  - **最後の引数がテキスト型**なら、残りをまとめて 1 つの引数として扱います。
  - **最後の引数が数値型**なら「引数が多すぎます」エラーになります。
- 数値型は整数・小数の両方を受け付けます（`inf` / `nan` は不可）。
- 1 引数あたり最大 1024 文字（超過分は `…` で切り詰め）。

---

## 変数

`content` や Embed のテキスト部分に `{名前空間.属性}` を書くと、実行時に置換されます。

| 変数 | 内容 |
|---|---|
| `{user.name}` / `{user.display_name}` | 実行者（メッセージ送信者）の表示名 |
| `{user.id}` | ユーザー ID |
| `{user.username}` | ユーザー名 |
| `{user.global_name}` | グローバル表示名 |
| `{user.discriminator}` | ディスクリミネーター |
| `{user.mention}` | メンション（`<@id>`） |
| `{user.avatar_url}` | アバター URL |
| `{user.default_avatar_url}` | デフォルトアバター URL |
| `{user.bot}` | Bot かどうか |
| `{user.created_at}` | アカウント作成日時（ISO 8601） |
| `{role.name}` | 実行者の**最上位ロール**名 |
| `{role.id}` / `{role.mention}` / `{role.color}` / `{role.position}` / `{role.hoist}` / `{role.permissions}` / `{role.created_at}` | 最上位ロールの各属性 |
| `{guild.name}` | サーバー名 |
| `{guild.id}` / `{guild.icon_url}` / `{guild.owner_id}` / `{guild.member_count}` / `{guild.created_at}` | サーバーの各属性 |
| `{channel.name}` | 実行チャンネル名 |
| `{channel.id}` / `{channel.mention}` / `{channel.topic}` / `{channel.nsfw}` / `{channel.type}` / `{channel.parent_id}` / `{channel.guild_id}` / `{channel.created_at}` | 実行チャンネルの各属性 |
| `{args.1}` | 引数 `id=1` の値 |
| `{args.<引数名>}` | その名前の引数の値 |

- 置換対象: `content`、Embed の `title` / `description` / `url` / `timestamp`、
  `author` の各項目、`footer` の各項目、`image` / `thumbnail` の `url`、
  `fields` の `name` / `value`。
- 存在しない変数は **そのまま残ります**（例: `{unknown.value}`）。
- 展開後の 1 変数あたり最大 1024 文字（超過分は `…` で切り詰め）。

---

## 実行時の挙動

- `response` は `id` の昇順で 1 つずつ送信されます。
- ある response の送信に失敗しても、残りの response は実行されます。
- エラーが発生した場合は、最後に実行メッセージへ ⚠️ の警告が返ります。
- 展開後に何も残らない response（本文も Embed も空）はスキップされます。
- `!.cc <name>` と `!.<name>` は同じ動作です。
- コマンド名の直後は、空白またはメッセージ末尾である必要があります。
  （例: `ping` コマンドに対して `!.pingx` は実行されません）

---

## 権限

### 管理操作（create / delete / list / dump）

**「サーバー管理」権限（`MANAGE_GUILD`）** が必要です。

- 管理者（`ADMINISTRATOR`）とサーバー所有者は権限チェックを通過します。
- 管理操作では、最新のメンバー情報・ロール情報を API から取得して判定します。

### 実行

`user_premissons` に設定した権限ビットフィールドが必要です。

| 値 | 意味 |
|---|---|
| `0` | 全員が実行可能 |
| `8` | 管理者（`ADMINISTRATOR`）。省略時のデフォルト |
| `32` | サーバー管理（`MANAGE_GUILD`） |
| `40` | `8`（管理者）と `32`（サーバー管理）のビット OR |

- `ADMINISTRATOR` を持つユーザーとサーバー所有者は、必要な権限を満たしていなくても実行できます。
- 実行時の権限判定はキャッシュ（メンバー 10 秒 / ロール 30 秒）を使用します。

---

## グローバルコマンド

`cc/` に置いた `*.json` は、**すべてのサーバー**で利用できるコマンドとして起動時に読み込まれます。

- ファイル名は任意です（例: `cc/hello.json`）。
- 中身は通常のコマンド JSON と同じ仕様です。
- リポジトリ同梱のサンプルは `cc-example/` にあります。実際に読み込まれるのは `cc/` だけです。
  `cc-example/example.json` は「送信・返信・指定チャンネル送信」のサンプルです。
- 読み込み時に検証され、不正なファイルは警告を出してスキップされます。
- 同じ `name` のファイルが複数ある場合、最初の 1 つだけが有効になります。
- 予約名（`cc` など）のグローバルコマンドは無視されます。

グローバルコマンドは Bot のコマンドからは作成・削除できません。ファイルを追加・編集したあと、
Bot を再起動するか `!.reload commands` を実行してください。

> サーバー側に同じ名前のコマンドが存在する場合は、そのサーバーのコマンドが優先されます。
> ただし新規作成時に名前が衝突する場合は作成が拒否されます。

---

## サンプル

### 1. あいさつ（引数なし・返信）

```json
{
  "name": "hello",
  "description": "あいさつします",
  "response": [
    {
      "id": 1,
      "type": 2,
      "content": "こんにちは、{user.name} さん！ ({guild.name})"
    }
  ],
  "user_premissons": 0
}
```

### 2. 引数と Embed

```json
{
  "name": "profile",
  "description": "プロフィールを表示します",
  "args": [
    { "id": 1, "name": "name", "description": "表示する名前", "type": 1 },
    { "id": 2, "name": "age", "description": "年齢", "type": 2 }
  ],
  "response": [
    {
      "id": 1,
      "type": 1,
      "content": "{args.name} さんのプロフィール",
      "embeds": [
        {
          "title": "{args.name}",
          "description": "年齢: {args.age}\n実行者: {user.mention}",
          "color": 5793266,
          "footer": { "text": "by {guild.name}" }
        }
      ]
    }
  ],
  "user_premissons": 0
}
```

実行例:

```
!.profile "ぬこ 太郎" 20
!.cc profile "ぬこ 太郎" 20
```

### 3. 複数の response（送信 + 返信 + 指定チャンネル）

```json
{
  "name": "announce",
  "description": "お知らせを送信します",
  "args": [
    { "id": 1, "name": "text", "description": "本文", "type": 1 }
  ],
  "response": [
    { "id": 1, "type": 2, "content": "送信しました。" },
    { "id": 2, "type": 1, "content": "📢 {args.text}" },
    {
      "id": 3,
      "type": 3,
      "channel_id": "123456789012345678",
      "content": "📢 {args.text}",
      "embeds": [
        { "description": "実行者: {user.mention}\nチャンネル: {channel.mention}" }
      ]
    }
  ],
  "user_premissons": 32
}
```

### 4. グローバルコマンド（`cc/hello.json`）

```json
{
  "name": "globalhello",
  "description": "全サーバー共通のあいさつ",
  "response": [
    { "id": 1, "type": 2, "content": "Hello, {user.name}!" }
  ],
  "user_premissons": 0
}
```

---

## 設定項目

`settings/commands.py` で上限やキャッシュ時間を変更できます。

| 設定 | 既定値 | 説明 |
|---|---|---|
| `GLOBAL_CC_DIR` | `cc` | グローバルコマンドの保存先ディレクトリ |
| `MAX_RESPONSES` | `5` | 1 コマンドあたりの response の最大数 |
| `MAX_ARGS` | `5` | 1 コマンドあたりの args の最大数 |
| `MAX_EMBEDS` | `5` | 1 response あたりの embeds の最大数 |
| `MAX_FIELDS` | `25` | 1 embed あたりの fields の最大数 |
| `MAX_UPLOAD_BYTES` | `1048576` | アップロードできる JSON の最大サイズ（1 MiB） |
| `MAX_CONTENT_LENGTH` | `2000` | response の content の最大文字数 |
| `MAX_MESSAGE_TEXT` | `6000` | content + embeds の合計文字数の上限 |
| `MAX_VARIABLE_LENGTH` | `1024` | 展開後の 1 変数あたりの最大文字数 |
| `MEMBER_CACHE_TTL` | `10.0` | メンバー情報キャッシュの有効時間（秒） |
| `ROLES_CACHE_TTL` | `30.0` | ロール情報キャッシュの有効時間（秒） |

`args` の 1 引数あたりの最大文字数（既定 1024）は `settings/commands_parse.py` の
`MAX_ARG_LENGTH` で変更できます。

---

## 注意事項・トラブルシューティング

### 「既存のコマンドと重複する」と表示される

- 組み込みコマンド、予約名（`cc` / `create` / `delete` / `list` / `dump`）と同じ名前は使用できません。
- コマンド名を変更してください。

### 「全サーバー向けのカスタムコマンドに存在する」と表示される

- `cc/` に同じ `name` のコマンドがあります。別の名前にするか、`cc/` のファイルを編集してください。

### 「このサーバーにすでに存在する」と表示される

- 同じサーバーに同名のコマンドがあります。`!.cc delete <name>` で削除するか、別名にしてください。

### グローバルコマンドが反映されない

- `cc/*.json` は起動時に読み込まれます。`!.reload commands` を実行するか再起動してください。
- JSON が不正な場合はログに警告が出ます。

### type 3 の送信先に何も届かない

- `channel_id` が正しいか確認してください。
- 別サーバーのチャンネルには送信できません。同じサーバー内のチャンネルを指定してください。

### 引数エラーになる

- 引数の数が定義と一致しているか確認してください。
- 最後の引数が数値型の場合、余分な引数は指定できません。
- 数値型の引数には数値のみを指定してください。

### 権限エラーになる

- 管理操作には「サーバー管理」権限が必要です。
- 実行時は `user_premissons` の権限が必要です（`0` なら全員実行可能）。
