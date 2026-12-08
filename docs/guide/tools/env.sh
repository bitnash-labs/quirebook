# Sourced inside tools/ns.sh: the shell then points Quirebook at the sandbox (/home/demo),
# never at your real data.
GUIDE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
export HOME=/home/demo USER=demo LOGNAME=demo
unset CLAUDE_CONFIG_DIR QUIREBOOK_CLAUDE_DIR CBS_CLAUDE_DIR XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME
export PATH="$GUIDE/tools/fake-bin:$PATH"
export GIT_CONFIG_GLOBAL="$HOME/.gitconfig"
cd "$HOME"
