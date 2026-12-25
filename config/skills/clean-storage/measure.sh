#!/bin/bash
set -u

days="${1:-30}"
cutoff=$(date -u -v-"${days}"d +%Y-%m-%dT%H:%M:%SZ)
repo=$(git rev-parse --show-toplevel 2>/dev/null)

kb() { du -sk "$1" 2>/dev/null | cut -f1; }
gb() { awk -F'\t' 'BEGIN { OFS = "\t" } { $1 = sprintf("%.1fG", $1 / 1048576); print }'; }
sum() { awk -F'\t' '{ s += $1 } END { printf "%.1fG", s / 1048576 }'; }

echo "## 空き容量"
df -h /System/Volumes/Data | tail -1

echo
echo "## 動いているビルド・エミュレーター"
running=$(pgrep -lf 'xcodebuild|GradleDaemon|qemu-system' | cut -c1-160)
echo "${running:-なし}"

echo
echo "## キャッシュなど"
for p in \
  "$HOME/Library/Developer/Xcode/iOS DeviceSupport" \
  "$HOME/Library/Developer/Xcode/Archives" \
  "$HOME/Library/Developer/XCTestDevices" \
  "$HOME/Library/Caches/org.swift.swiftpm" \
  "$HOME/Library/Caches/CocoaPods" \
  "$HOME/.gradle/caches" \
  "$HOME/Library/Android/sdk" \
  "/private/tmp/claude-$(id -u)" \
  "$HOME"/Library/Caches/Google/AndroidStudio* \
  "$HOME"/.android/avd/*.avd \
  "$HOME"/*.hprof; do
  [ -e "$p" ] && printf '%s\t%s\n' "$(kb "$p")" "$p"
done | sort -rn | gb

echo
echo "## DerivedData"
derived_data=$(for d in "$HOME"/Library/Developer/Xcode/DerivedData/*/; do
  [ -d "$d" ] || continue
  workspace=$(plutil -extract WorkspacePath raw "${d}info.plist" 2>/dev/null) || workspace=""
  if [ -z "$workspace" ]; then
    state="info.plist 無し"
  elif [ -e "$workspace" ]; then
    state="WorkspacePath あり"
  else
    state="WorkspacePath 無し"
  fi
  printf '%s\t%s\t%s\t%s\n' "$(kb "$d")" "$(basename "$d")" "$state" "$workspace"
done | sort -rn)
if [ -n "$derived_data" ]; then
  echo "合計 $(echo "$derived_data" | sum)"
  echo "$derived_data" | gb
else
  echo "なし"
fi

if command -v xcrun >/dev/null; then
  echo
  echo "## シミュレーター端末"
  devices=$(for d in "$HOME"/Library/Developer/CoreSimulator/Devices/*/; do
    plist="${d}device.plist"
    [ -f "$plist" ] || continue
    used=$(plutil -extract lastUsedAt raw "$plist" 2>/dev/null) || used="未使用"
    mark="-"
    [ "$used" != "未使用" ] && [[ "$used" < "$cutoff" ]] && mark="*"
    runtime=$(plutil -extract runtime raw "$plist" 2>/dev/null | sed 's/.*SimRuntime\.//')
    name=$(plutil -extract name raw "$plist" 2>/dev/null)
    printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$(kb "$d")" "$mark" "$(basename "$d")" "${used%%T*}" "$runtime" "$name"
  done | sort -rn)
  if [ -n "$devices" ]; then
    echo "全体 $(echo "$devices" | wc -l | tr -d ' ') 台 $(echo "$devices" | sum)"
    echo "一度も使っていない $(echo "$devices" | grep -c '未使用') 台 $(echo "$devices" | grep '未使用' | sum)"
    echo "最後に使ってから ${days} 日以上（*） $(echo "$devices" | awk -F'\t' '$2 == "*"' | wc -l | tr -d ' ') 台 $(echo "$devices" | awk -F'\t' '$2 == "*"' | sum)"
    echo "$devices" | awk -F'\t' '$2 == "*"' | gb
  else
    echo "なし"
  fi

  echo
  echo "## シミュレーターのランタイム"
  xcrun simctl runtime list 2>/dev/null | grep -E ' - |Total'
  echo "--outdated: $(xcrun simctl runtime delete --outdated --dry-run 2>&1)"
  echo "--notUsedSinceDays 90: $(xcrun simctl runtime delete --notUsedSinceDays 90 --dry-run 2>&1)"
  echo "使えなくなった端末: $(xcrun simctl list devices unavailable 2>/dev/null | grep -cE '\([0-9A-F-]{36}\)') 台"
fi

if [ -n "$repo" ]; then
  echo
  echo "## git worktree"
  echo "$(($(git -C "$repo" worktree list | wc -l) - 1)) 個"
fi
