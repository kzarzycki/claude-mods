#!/usr/bin/env bash
# Spec #53, Before merge: plugin.json is at 0.4.0 or later with backgroundAfterSeconds (number, default 30, min 0) in userConfig.
jq -e '(.version | split(".") | map(tonumber)) >= [0,4,0] and .userConfig.backgroundAfterSeconds.type == "number" and .userConfig.backgroundAfterSeconds.default == 30 and .userConfig.backgroundAfterSeconds.min == 0' plugins/code-mode/.claude-plugin/plugin.json
