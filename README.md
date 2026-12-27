# deb2ipa

Kodi の iOS 用の .deb を、サイドロードで入れられる .ipa に変換します（Kodi wiki の 7-Zip の手順 Step 1〜8 と同じ結果になります）。

## 必要なもの

- Python 3.8 以上（標準ライブラリだけで動くので、追加のインストールは要りません）。Windows では python.org 版を入れると `py` で呼べます。
- 7-Zip は要りません。

## 使い方（Windows）

| やりたいこと | 操作 |
|---|---|
| 最新の安定版 Kodi を落として .ipa にする | `deb2ipa.bat` をダブルクリック |
| 手元の .deb を変換する | .deb を `deb2ipa.bat` にドラッグ＆ドロップ（複数可） |

できた .ipa は、.deb と同じフォルダに同じ名前で作られます。

## GitHub Actions で動かす

このフォルダの中身（`.github/` を含む）をリポジトリの一番上に置いて push すると、次の2通りで動きます。

### 自動（毎日 12:17 JST ごろ）

- 安定版の一番新しい版を調べ、同じ名前の Release が無いときだけ変換して Release を作ります（例: タグ `v21.3`、添付 `Kodi-v21.3.ipa`）。
- 同じ版がもうあるときは数秒で終わります。
- GitHub の混雑で起動が遅れることがあります。
- 公開リポジトリでは、60日間リポジトリに動きが無いと定期実行が止まります（止まる前にメールが来ます）。止まったら Actions タブで有効に戻してください。

### 手動（Actions タブ → deb2ipa → Run workflow）

| 入力 | 意味 |
|---|---|
| `channel` | stable（正式版）/ nightly（開発版）/ monthly |
| `branch` | nightly のときのフォルダ（master・Piers など） |
| `pre` | stable で beta・rc も選ぶ |
| `deb_url` | 好きな .deb の URL を直接変換する |
| `release` | オンで Release に載せる（既定）。オフなら 7日で消える Artifact だけ |
| `force` | もう Release があっても作り直して .ipa を差し替える |

### タグの付け方

| 元の .deb | タグ | 印 |
|---|---|---|
| `org.xbmc.kodi-ios_21.3_…deb` | `v21.3` | 正式版（Latest） |
| `org.xbmc.kodi-ios_22.0~rc2_…deb` | `v22.0-rc2` | プレリリース |
| `kodi-20261227-98a0fe95-master-844-ios64.deb` | `nightly-master-20261227-98a0fe95` | プレリリース |
| monthly の `…_22.0~a3_…deb` | `monthly-22.0-a3` | プレリリース |

公開リポジトリでは、Release の .ipa は誰でもダウンロードできます。

## コマンド

```
py deb2ipa.py file.deb [more.deb ...]
py deb2ipa.py --latest                          # 安定版（beta・rc は除く）
py deb2ipa.py --latest --pre                    # 安定版のフォルダの beta・rc も含める
py deb2ipa.py --latest --channel nightly        # 開発版（master）
py deb2ipa.py --latest --channel nightly --branch Piers
py deb2ipa.py --latest --channel monthly
py deb2ipa.py file.deb --out D:\ipa             # 出力先を指定
py deb2ipa.py --resolve                         # 最新版の名前・URL・タグだけ表示（落とさない）
```

## しくみ

1. .deb（ar 形式）の中から data.tar.* を取り出す（gz・xz・bz2 に対応。zst は Python 3.14 以上）。
2. その中の `Applications/<名前>.app` を、`Payload/<名前>.app` として zip（＝ .ipa）に書き込む。
   ディスクに展開せずに直接書くので、中間のフォルダは残りません。実行権限も保ったままにします。

## 確かめたこと（2026-12-27）

- Kodi 21.3（arm64）: 12,168 ファイル、215 MB の .ipa。`Payload/Kodi.app/Info.plist` があり、本体 `Kodi` は 755 のまま。
- nightly（master、2026-12-27 版）も同じ形で変換できた。
- .deb でないファイルを渡すとエラーを出し、終了コード 1 を返す。
