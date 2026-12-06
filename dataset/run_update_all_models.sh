#!/bin/bash

PROJECT_DIR="/Users/andy/projects/build"
PROJECTS_DIR="/Users/andy/projects"
VENV_DIR="$PROJECT_DIR/venv"
LOG_DIR="$PROJECT_DIR/dataset/logs"
LOG_FILE="$LOG_DIR/update_all_models.log"

exec 3>&2
notify_failure() {
    local status=$?
    if [ "$status" -ne 0 ]; then
        printf '[%s] FAILED: update_all_models exit=%s. See %s\n' \
            "$(date '+%Y-%m-%d %H:%M:%S %Z')" "$status" "$LOG_FILE" >&3
    fi
}
trap notify_failure EXIT

mkdir -p "$LOG_DIR"

{
    printf '\n[%s] Starting update_all_models\n' "$(date '+%Y-%m-%d %H:%M:%S %Z')"
    cd "$PROJECT_DIR" || exit 1
    source "$VENV_DIR/bin/activate" || exit 1
    export PYTHONPATH="$PROJECTS_DIR${PYTHONPATH:+:$PYTHONPATH}"

    printf '[%s] Running update_all_models\n' "$(date '+%Y-%m-%d %H:%M:%S %Z')"
    python -u -m dataset.update_all_models
    update_status=$?
    printf '[%s] update_all_models finished with exit code %s\n' "$(date '+%Y-%m-%d %H:%M:%S %Z')" "$update_status"
    if [ "$update_status" -ne 0 ]; then
        exit "$update_status"
    fi
    exit 0
} >> "$LOG_FILE" 2>&1
