#!/bin/bash
# Validates Dockerfile invariants with zero external dependencies: every
# external FROM image is pinned by @sha256: digest, and the runtime stage (plus
# any stage derived from it, and the final stage) executes as a non-root USER.
set -euo pipefail

DOCKERFILE="${1:-Dockerfile}"

if [[ ! -f "$DOCKERFILE" ]]; then
    echo "error: Dockerfile not found: $DOCKERFILE" >&2
    exit 1
fi

stage_names=()
stage_users=()
stage_is_runtime=()
current_stage_idx=-1
errors=0

# find_stage_index prints the index of a previously declared stage
# (case-insensitive) and returns 0, or returns 1 if not found.
find_stage_index() {
    local target="$1"
    local i
    local count="${#stage_names[@]}"
    shopt -s nocasematch
    for ((i = 0; i < count; i++)); do
        if [[ "${stage_names[$i]}" == "$target" ]]; then
            shopt -u nocasematch
            printf '%s\n' "$i"
            return 0
        fi
    done
    shopt -u nocasematch
    return 1
}

# is_root_user returns 0 when the USER spec is unset, contains a variable
# reference (unverifiable statically), root, or UID 0.
is_root_user() {
    local spec="$1"
    local user="${spec%%:*}"
    if [[ -z "$user" ]] || [[ "$spec" == *'$'* ]]; then
        return 0
    fi
    if [[ "$user" =~ ^0+$ ]]; then
        return 0
    fi
    shopt -s nocasematch
    if [[ "$user" == "root" ]]; then
        shopt -u nocasematch
        return 0
    fi
    shopt -u nocasematch
    return 1
}

# check_instruction inspects one logical Dockerfile instruction starting at
# line_no for FROM digest-pinning and USER tracking.
check_instruction() {
    local line="$1"
    local line_no="$2"
    local -a tokens=()
    read -r -a tokens <<< "$line"
    if (( ${#tokens[@]} == 0 )); then
        return 0
    fi

    local instr="${tokens[0]}"
    local is_from=0
    local is_user=0
    shopt -s nocasematch
    if [[ "$instr" == "from" ]]; then
        is_from=1
    elif [[ "$instr" == "user" ]]; then
        is_user=1
    fi
    shopt -u nocasematch

    if (( is_from )); then
        local idx=1
        local token_count="${#tokens[@]}"
        while (( idx < token_count )) && [[ "${tokens[$idx]}" == --* ]]; do
            idx=$((idx + 1))
        done
        if (( idx >= token_count )); then
            echo "error: $DOCKERFILE:$line_no: malformed FROM instruction" >&2
            errors=$((errors + 1))
            return 0
        fi

        local image="${tokens[$idx]}"
        local stage_name=""
        if (( idx + 2 < token_count )); then
            shopt -s nocasematch
            if [[ "${tokens[$((idx + 1))]}" == "as" ]]; then
                stage_name="${tokens[$((idx + 2))]}"
            fi
            shopt -u nocasematch
        fi

        local current_user=""
        local is_runtime_derived=0
        local parent_idx=""
        if parent_idx=$(find_stage_index "$image"); then
            current_user="${stage_users[$parent_idx]}"
            is_runtime_derived="${stage_is_runtime[$parent_idx]}"
        else
            local is_scratch=0
            shopt -s nocasematch
            if [[ "$image" == "scratch" ]]; then
                is_scratch=1
            fi
            shopt -u nocasematch
            if (( ! is_scratch )) && [[ ! "$image" =~ @sha256:[0-9a-f]{64}$ ]]; then
                echo "error: $DOCKERFILE:$line_no: external FROM image must be pinned by @sha256: digest: $image" >&2
                errors=$((errors + 1))
            fi
        fi

        shopt -s nocasematch
        if [[ "$stage_name" == "runtime" ]]; then
            is_runtime_derived=1
        fi
        shopt -u nocasematch

        current_stage_idx="${#stage_names[@]}"
        stage_names+=("${stage_name:-<stage-$current_stage_idx>}")
        stage_users+=("$current_user")
        stage_is_runtime+=("$is_runtime_derived")
    elif (( is_user )); then
        if (( current_stage_idx < 0 )); then
            echo "error: $DOCKERFILE:$line_no: USER before FROM" >&2
            errors=$((errors + 1))
            return 0
        fi
        stage_users[current_stage_idx]="${tokens[1]:-}"
    fi
}

logical_line=""
logical_start=0
line_no=0

while IFS= read -r raw_line || [[ -n "$raw_line" ]]; do
    line_no=$((line_no + 1))
    raw_line="${raw_line%$'\r'}"

    # Strip leading whitespace to detect comments and blank lines.
    trimmed="${raw_line#"${raw_line%%[![:space:]]*}"}"
    if [[ -z "$logical_line" ]]; then
        if [[ -z "$trimmed" || "$trimmed" == \#* ]]; then
            continue
        fi
        logical_start="$line_no"
    else
        # Skip comment lines embedded inside a line continuation (BuildKit syntax).
        if [[ "$trimmed" == \#* ]]; then
            continue
        fi
    fi

    if [[ "$raw_line" == *\\ ]]; then
        logical_line+="${trimmed%\\} "
        continue
    fi

    logical_line+="$trimmed"
    check_instruction "$logical_line" "$logical_start"
    logical_line=""
    logical_start=0
done < "$DOCKERFILE"

if [[ -n "$logical_line" ]]; then
    check_instruction "$logical_line" "$logical_start"
fi

stage_count="${#stage_names[@]}"
if (( stage_count == 0 )); then
    echo "error: $DOCKERFILE: no FROM stages found" >&2
    exit 1
fi

for ((i = 0; i < stage_count; i++)); do
    if (( stage_is_runtime[i] )) || (( i == stage_count - 1 )); then
        if is_root_user "${stage_users[$i]}"; then
            echo "error: $DOCKERFILE: stage '${stage_names[$i]}' must run as a non-root USER (got '${stage_users[$i]:-<unset>}')" >&2
            errors=$((errors + 1))
        fi
    fi
done

if (( errors > 0 )); then
    exit 1
fi

echo "dockerfile-check: $DOCKERFILE ok ($stage_count stages)"
