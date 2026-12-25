#!/bin/zsh

set -eu

BASEDIR=$(dirname $0)
cd $BASEDIR

for f in .??*; do
    [ "$f" = ".git" ] && continue
    # .claude はこのリポジトリ用の設定で、$HOME に置くものではない。リンクすると、~/.claude が無い
    # マシンでは ~/.claude がリポジトリを指し、Claude Code の履歴や設定がリポジトリの中に書かれる。
    # ~/.claude に置くものは、下で1つずつリンクしている。
    [ "$f" = ".claude" ] && continue
    ln -sfnv ${PWD}/${f} $HOME/${f}
done

# Homebrew
if test `uname -m` = "arm64"; then
    if ! type "brew" > /dev/null 2>&1; then
        /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    fi
else
    if [ ! -e /opt/homebrew-x86_64 ]; then
        sudo mkdir /opt/homebrew-x86_64
        sudo chown `whoami`:staff /opt/homebrew-x86_64
        curl -L https://github.com/Homebrew/brew/tarball/master | tar xz --strip 1 -C /opt/homebrew-x86_64
    fi
fi
brew bundle

# mise
mise_config_path=${HOME}/.config/mise
if [ ! -d "$mise_config_path" ]; then
  mkdir -p "$mise_config_path"
fi
ln -sfnv ${PWD}/mise/config.toml ${mise_config_path}/config.toml
mise install

# markitdown (PDF/Office -> Markdown) via uv tool
# Note: the [all] extra is required. PDF conversion depends on
# pdfminer.six / pdfplumber, which live in the optional `pdf` extra.
# markitdown 0.1.6 depends on a pre-release of azure-ai-contentunderstanding,
# which uv rejects by default.
# Python is pinned because uv otherwise picks the newest python3 on PATH
# (Homebrew's, pulled in by pipx), and onnxruntime may not ship wheels for it yet.
mise exec -- uv tool install --python 3.14 --prerelease=allow 'markitdown[all]==0.1.6'

# trash-cli
mise exec -- uv tool install 'trash-cli==0.24.5.26'

# Visual Studio Code
ln -sfnv ${PWD}/.vscode/settings.json ~/Library/Application\ Support/Code/User/settings.json
ln -sfnv ${PWD}/.vscode/keybindings.json ~/Library/Application\ Support/Code/User/keybindings.json

# Xcode
ln -sfnv ${PWD}/.xcode/IDETemplateMacros.plist ~/Library/Developer/Xcode/UserData/IDETemplateMacros.plist

# .gitconfig
ln -sfnv ${PWD}/.gitconfig ~/.gitconfig

# .gitignore_global
git_config_path=${HOME}/.config/git
if [ ! -d "$git_config_path" ]; then
  mkdir -p "$git_config_path"
  touch ${git_config_path}/ignore
fi
ln -sfnv ${PWD}/.gitignore_global ${git_config_path}/ignore

# AI agent instructions
agents_md=${PWD}/AGENTS.md

claude_config_path=${HOME}/.claude
if [ ! -d "$claude_config_path" ]; then
  mkdir -p "$claude_config_path"
fi
ln -sfnv ${agents_md} ${claude_config_path}/CLAUDE.md

# Claude settings & statusline
ln -sfnv ${PWD}/claude/statusline.sh ${claude_config_path}/statusline.sh
ln -sfnv ${PWD}/claude/settings.json ${claude_config_path}/settings.json
mkdir -p ${claude_config_path}/hooks
ln -sfnv ${PWD}/claude/hooks/prompt-size-guard.py ${claude_config_path}/hooks/prompt-size-guard.py

codex_config_path=${HOME}/.codex
if [ ! -d "$codex_config_path" ]; then
  mkdir -p "$codex_config_path"
fi
ln -sfnv ${agents_md} ${codex_config_path}/AGENTS.md

# Claude plugins (skills-dir auto-load)
if [ ! -d "${claude_config_path}/skills" ]; then
  mkdir -p "${claude_config_path}/skills"
fi
ln -sfnv ${PWD}/config ${claude_config_path}/skills/user
ln -sfnv ${PWD}/claude/mods/sebone ${claude_config_path}/skills/sebone
