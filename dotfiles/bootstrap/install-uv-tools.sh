#!/bin/bash

### install the global uv tools listed in uv-tools.txt
###
### --force makes re-runs idempotent, and resolves executable-name collisions
### in favor of whichever spec is listed last.
###
### A line may list alternatives separated by `||`.  We install the first whose
### editable (`-e`) path exists on this computer, so a work-repo checkout wins
### where there is one and a PyPI release serves elsewhere.  A line with no
### such alternative is skipped.

manifest=~/tools/dotfiles/bootstrap/uv-tools.txt

# Prints the alternative's spec, `~` expanded, one word per line; fails when its
# editable path is missing.
available_spec() {
  local -a spec
  read -ra spec <<< "$1"
  for i in "${!spec[@]}"; do
    spec[i]="${spec[i]/#\~/${HOME}}"
  done
  for i in "${!spec[@]}"; do
    if [ "${spec[i]}" = "-e" ]; then
      local editable_path="${spec[i+1]%%\[*}"
      [ -d "${editable_path}" ] || return 1
    fi
  done
  printf '%s\n' "${spec[@]}"
}

while IFS= read -r line; do
  line="${line%%#*}"
  line="${line#"${line%%[![:space:]]*}"}"
  line="${line%"${line##*[![:space:]]}"}"
  [ -z "${line}" ] && continue

  spec=()
  alternatives="${line}"
  while [ -n "${alternatives}" ]; do
    alternative="${alternatives%%||*}"
    if [ "${alternative}" = "${alternatives}" ]; then
      alternatives=""
    else
      alternatives="${alternatives#*||}"
    fi
    if words=$(available_spec "${alternative}"); then
      while IFS= read -r word; do spec+=("${word}"); done <<< "${words}"
      break
    fi
  done

  if [ "${#spec[@]}" -eq 0 ]; then
    echo "- ${line} (no editable path on this computer; skipped)"
    continue
  fi

  if output=$(uv tool install --force "${spec[@]}" 2>&1); then
    echo "✔ ${spec[*]}"
  else
    echo "x ${spec[*]}"
    echo "${output}" | sed 's/^/    /'
  fi
done < "${manifest}"

echo "done"
