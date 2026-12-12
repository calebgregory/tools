#!/bin/bash

### set up ~/tools's command-line tools on a computer, new or not:
###   1. install `wt` (gent) from PyPI if it isn't on PATH yet,
###   2. make the wt clones that live beside ~/tools's own files, if missing,
###   3. install the uv tools in uv-tools.txt (./install-uv-tools.sh).
###
### Safe to rerun: an existing clone is left as it is.  On a computer with the
### work repo, step 3 replaces the PyPI `wt` with the work repo's editable one.

set -euo pipefail

tools_dir=~/tools

if ! command -v wt > /dev/null; then
  echo "installing wt from PyPI"
  uv tool install thds.gent
fi

# clone_wt <directory> <origin url> [<upstream url>]
clone_wt() {
  local directory="$1" origin_url="$2" upstream_url="${3:-}"
  if [ -d "${tools_dir}/${directory}/.bare" ]; then
    echo "✔ ${directory} is already cloned"
    return
  fi
  (cd "${tools_dir}" && wt clone "${origin_url}" --directory "${directory}")
  if [ -n "${upstream_url}" ]; then
    git -C "${tools_dir}/${directory}/.bare" remote add upstream "${upstream_url}"
  fi
}

# lemonaid: Caleb's fork, with PRs going to the upstream repository
clone_wt lemonaid git@github.com:calebgregory/lemonaid.git git@github.com:petergaultney/lemonaid.git
clone_wt marj git@github.com:calebgregory/marj.git

"$(dirname "$0")/install-uv-tools.sh"
