#!/bin/zsh
set -eu
cd "${0:A:h}"
echo 'Learn Code · 可选自动联动'
echo '会在个人 Codex hooks.json 注册三个命令。只对选定仓库中以 CodeTrail 开头的任务生成导读。'
echo '输入 1 注册，输入 2 移除。其他输入退出。'
read -r action
case "$action" in
  1) verb=install ;;
  2) verb=uninstall ;;
  *) exit 0 ;;
esac
echo '把项目文件夹拖到这里，再按回车：'
read -r project
[[ -n "$project" ]] || exit 1
project=${project% }
python3 mentor.py "$verb" "${(Q)project}"
