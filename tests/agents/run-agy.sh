#!/bin/sh
# The agent battery on Antigravity's CLI (agy), each task with and without the pkgpls plugin.
#   agy plugin install .          # once, from this repository
#   tests/agents/run-agy.sh OUT gemini-helium-high [task...]
# Writes OUT/<mode>/<task>/ with the task's files, events.jsonl and answer.txt, then grades.
# The plugin is enabled or disabled for all of agy, so the two modes run one after the other.
set -u
out=$1 model=$2
shift 2
here=$(cd "$(dirname "$0")" && pwd)
tasks=${*:-"a_audio b_kafka c_aio d_ssl e_qt f_docker"}
for mode in without with; do
    if [ "$mode" = with ]; then agy plugin enable pkgpls; else agy plugin disable pkgpls; fi >/dev/null
    for task in $tasks; do
        dir=$out/$mode/$task
        rm -rf "$dir" && mkdir -p "$dir"
        python3 -I "$here/cases.py" write "$task" "$dir"
        (
            cd "$dir" || exit
            start=$(date +%s)
            timeout 300 agy -p "$(python3 -I "$here/cases.py" prompt "$task")" --model "$model" \
                --mode auto --print-timeout 290s --output-format stream-json >events.jsonl 2>&1
            echo "$(($(date +%s) - start))" >seconds
            python3 -I "$here/agy_events.py" events.jsonl >answer.txt
        ) &
    done
    wait
done
for mode in without with; do
    for task in $tasks; do
        dir=$out/$mode/$task
        echo "$model $mode $task $(cat "$dir/seconds")s $(python3 -I "$here/agy_events.py" --tools \
            "$dir/events.jsonl") | $(python3 -I "$here/grade.py" "$task" "$dir/answer.txt" | head -1)"
    done
done
