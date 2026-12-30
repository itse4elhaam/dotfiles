# shellcheck shell=bash
# Sourced through BASH_ENV, which scripts/t3 exports. T3's in-app updater
# relaunches the AppImage with no arguments but keeps the environment, so this
# restores the debugging port that t3-copy-mode.service (Alt+V) needs.
# Every bash script T3 starts also sources this file: it must stay silent, fast
# and do nothing outside T3's own AppRun.
# Bash has not set $0 yet at this point, so the script path comes from /proc.
if [[ -r /proc/$$/cmdline ]] && mapfile -d '' -t -n 2 _t3_cmdline < "/proc/$$/cmdline"; then
    if [[ "${_t3_cmdline[1]:-}" == */AppRun && -x "${_t3_cmdline[1]%/*}/t3code" \
          && " $* " != *" --remote-debugging-port"* ]]; then
        set -- "$@" "--remote-debugging-port=${T3_CDP_PORT:-9333}"
    fi
    unset _t3_cmdline
fi
if [[ -n "${T3_CHAINED_BASH_ENV:-}" && -r "$T3_CHAINED_BASH_ENV" ]]; then
    # shellcheck disable=SC1090
    . "$T3_CHAINED_BASH_ENV"
fi
