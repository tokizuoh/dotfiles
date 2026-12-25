---
name: clean-storage
description: Mac の空き容量が足りないときに、iOS・Android の開発で増えるもの（DerivedData、シミュレーター、Gradle のキャッシュ、Android エミュレーター、git worktree など）を測って整理する個人用スキル。「空き容量が足りない」「ストレージを整理して」「DerivedData を消して」「clean-storageで」などのリクエストや、ビルドや worktree の作成が容量不足で失敗したときに使用する。
---

# ストレージの整理（tokizuoh版）

目的は空き容量を増やすこと。必要な分が空いたら、候補が残っていてもそこで終える。

## 1. 測る

何も消さずに、このスキルのフォルダの `measure.sh` を実行する。

```bash
bash ~/.claude/skills/user/skills/clean-storage/measure.sh
```

- 引数に日数を渡すと、シミュレーター端末に `*` を付ける基準を変えられる（既定は 30）
- git worktree は、今いるリポジトリの数だけを出す。サイズは、Claude デスクトップアプリのセッションなら `get_storage_usage`、それ以外は worktree ごとの `du -sh` で測る
- `~/.Trash` など権限で読めない場所は、読めなかったと伝える。中身を推測しない

結果は大きい順に上位だけを伝える。全部の行は見せない。

## 2. 消す前に確かめる

- `type rm` を実行する。`rm` が alias になっていたら `/bin/rm` を使う。ゴミ箱に移す alias だと、消しても空きが増えないため
- measure.sh の「動いているビルド・エミュレーター」に出たものが使っている場所は消さない
  - `xcodebuild`: DerivedData、SwiftPM のキャッシュ
  - `GradleDaemon`: `~/.gradle/caches`。消すなら先に Gradle のプロジェクトのルートで `./gradlew --stop` を実行する
  - `qemu-system`: 起動している AVD
- 削除コマンドが権限の設定で拒否されたら、書き方を変えて通そうとしない。コマンドをユーザーに渡して実行してもらう

## 3. 確認なしで消してよいもの

消しても作り直されるだけのもの。ユーザーが整理を頼んだ時点で消してよい。

| 対象 | 消し方 |
|---|---|
| 使えなくなったシミュレーター端末 | `xcrun simctl delete unavailable` |
| DerivedData | `/bin/rm -rf ~/Library/Developer/Xcode/DerivedData`。`xcodebuild` が動いているときは「WorkspacePath 無し」のフォルダだけ |
| iOS DeviceSupport のうち最新以外の版 | `/bin/rm -rf` |
| `~/*.hprof` | `/bin/rm` |
| `~/.gradle/caches` | `./gradlew --stop` のあと `/bin/rm -rf ~/.gradle/caches` |
| CocoaPods のキャッシュ | `pod cache clean --all` |

## 4. ユーザーが決めるもの

消すと中身が失われるもの。対象とサイズを一覧にして、消すものを決めてもらう。

- **シミュレーター端末**: measure.sh で `*` が付いた端末を候補にする。`xcrun simctl erase <UDID>` は端末を残して中のアプリとデータだけを消すので、こちらを先に勧める。端末ごと消すなら `xcrun simctl delete <UDID>`
- **シミュレーターのランタイム**: measure.sh の `--outdated` と `--notUsedSinceDays 90` に出たものを候補にする。作業中のアプリの最低対応 OS の版は残す。最低対応 OS は `project.pbxproj` の `IPHONEOS_DEPLOYMENT_TARGET` か、XcodeGen を使っているなら `project.yml` の `deploymentTarget` で確かめる。消したあとに `xcrun simctl delete unavailable` を実行する
- **Android エミュレーター**: `~/.android/avd` の一覧とサイズを見せる。消すのは Android Studio の Device Manager から
- **git worktree**: マージ済みのものは cleanup-worktrees スキルで消す。Claude デスクトップアプリのセッションなら、動いていないセッションの worktree を `clean_up_worktrees` で消せる。セッションとブランチは残るが、Git が無視するファイル（`.env`、ビルド成果物）は一緒に消える
- **Android Studio の古い版のキャッシュ**: `~/Library/Caches/Google/AndroidStudio<版>`。インストールされている版のものは残す
- **Claude のセッションの一時領域**: `/private/tmp/claude-<uid>/s/<ID>`。更新日が新しいものは、動いているセッションが使っていることがあるので残す

## 5. 報告

最後に1回だけ `df -h /System/Volumes/Data` を測り、次を短く伝える。

- 空き容量（開始時 → 終了時）
- 消したもの
- 残した大きいものと、残した理由

測るときは次に注意する。

- 消した直後の `df` は空きがまだ増えていないことがある。数分おいてから測る
- 消したサイズと空きの増え方が合わなくても、頼まれない限り原因は調べない
