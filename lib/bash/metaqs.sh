# Standalone zero-dependency MetaQS v2 JSONL collector for interactive Bash.
# Source from ~/.bashrc:
#   export METAQS_ROOT="$HOME/src/wmh/etc/qs/input/host"
#   source /path/to/qs/lib/bash/metaqs.sh

case "$-" in
  *i*) ;;
  *) return 0 2>/dev/null || exit 0 ;;
esac

if [[ -n "${_METAQS_V2_LOADED:-}" ]]; then
  return 0 2>/dev/null || exit 0
fi
_METAQS_V2_LOADED=1

METAQS_ROOT="${METAQS_ROOT:-${WMC_QS_HOST_RAW_DIR:-$HOME/src/wmh/etc/qs/input/host}}"
METAQS_HOST="${METAQS_HOST:-$(hostname -s 2>/dev/null || hostname)}"
METAQS_SHELL="${METAQS_SHELL:-${EMACS_SHELL_NAME:-Default}}"
METAQS_GZIP_PRIOR_MONTHS="${METAQS_GZIP_PRIOR_MONTHS:-0}"

_METAQS_IN_PROMPT=0
_METAQS_CMD_ARMED=0
_METAQS_INIT_DONE=0
_METAQS_LAST_HISTCMD=""
_METAQS_LAST_MONTH=""
_METAQS_START_TS=""
_METAQS_START_ISO=""
_METAQS_START_MONTH=""
_METAQS_CMD_PWD=""
_METAQS_FALLBACK_CMD=""

_metaqs_json_escape() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//$'\n'/\\n}"
  s="${s//$'\r'/\\r}"
  s="${s//$'\t'/\\t}"
  s="${s//$'\b'/\\b}"
  s="${s//$'\f'/\\f}"
  s="${s//$'\x1b'/\\u001b}"
  printf -v "$2" '%s' "$s"
}

_metaqs_now() {
  local ts_var="$1" iso_var="$2" month_var="$3"
  local ts_val="" iso_val="" month_val=""
  local has_printf_t=0
  if (( ${BASH_VERSINFO[0]:-0} > 4 || (${BASH_VERSINFO[0]:-0} == 4 && ${BASH_VERSINFO[1]:-0} >= 2) )); then
    has_printf_t=1
  fi

  if [[ -n "${EPOCHREALTIME:-}" ]]; then
    ts_val="${EPOCHREALTIME/,/.}"
  else
    local raw_ns=""
    raw_ns="$(date -u +%s.%N 2>/dev/null)"
    if [[ -n "$raw_ns" && "$raw_ns" != *N* && "$raw_ns" == *.* ]]; then
      local s_part="${raw_ns%%.*}" f_part="${raw_ns#*.}"
      f_part="${f_part}000000"
      ts_val="${s_part}.${f_part:0:6}"
    else
      ts_val="$(date -u +%s).000000"
    fi
  fi

  if (( has_printf_t )); then
    printf -v iso_val '%(%Y-%m-%dT%H:%M:%S%z)T' -1
    TZ=UTC printf -v month_val '%(%Y-%m)T' -1
  else
    iso_val="$(date +%Y-%m-%dT%H:%M:%S%z)"
    month_val="$(date -u +%Y-%m)"
  fi

  printf -v "$ts_var" '%s' "$ts_val"
  printf -v "$iso_var" '%s' "$iso_val"
  printf -v "$month_var" '%s' "$month_val"
}

_metaqs_ts_to_ms() {
  local raw="${1/,/.}" sec frac ms
  if [[ "$raw" == *.* ]]; then
    sec="${raw%%.*}"
    frac="${raw#*.}"
  else
    sec="$raw"
    frac="000"
  fi
  frac="${frac}000"
  ms="${frac:0:3}"
  [[ -z "$sec" ]] && sec="0"
  printf -v "$2" '%d' "$(( 10#$sec * 1000 + 10#$ms ))"
}

_metaqs_rotate_if_needed() {
  local dir="$1" cur_month="$2"
  if [[ "$cur_month" == "$_METAQS_LAST_MONTH" && -d "$dir" ]]; then
    return 0
  fi
  mkdir -p "$dir" 2>/dev/null || return 1
  if [[ "${METAQS_GZIP_PRIOR_MONTHS:-0}" == "1" ]] && command -v gzip >/dev/null 2>&1; then
    local f base cur_name="${cur_month}.jsonl"
    for f in "$dir"/[0-9][0-9][0-9][0-9]-[0-9][0-9].jsonl; do
      [[ -f "$f" ]] || continue
      base="${f##*/}"
      if [[ "$base" < "$cur_name" ]]; then
        ( gzip -q "$f" 2>/dev/null )
      fi
    done
  fi
  _METAQS_LAST_MONTH="$cur_month"
}

_metaqs_write_line() {
  local month="$1" line="$2"
  local dir="${METAQS_ROOT}/${METAQS_HOST}/bash/${METAQS_SHELL}"
  _metaqs_rotate_if_needed "$dir" "$month" || return 0
  printf '%s\n' "$line" >> "${dir}/${month}.jsonl" 2>/dev/null
}

_metaqs_emit_record() {
  local ev="$1" ts="$2" iso="$3" month="$4" rc="$5" dur_ms="$6" pwd_val="$7" cmd_val="$8"
  local j_ev j_iso j_host j_shell j_user j_pwd j_cmd j_emacs j_ssh
  local ssh_raw="${SSH_CONNECTION:-${SSH_CLIENT:-}}"
  _metaqs_json_escape "$ev" j_ev
  _metaqs_json_escape "$iso" j_iso
  _metaqs_json_escape "$METAQS_HOST" j_host
  _metaqs_json_escape "$METAQS_SHELL" j_shell
  _metaqs_json_escape "${USER:-$(id -un 2>/dev/null || echo unknown)}" j_user
  _metaqs_json_escape "$pwd_val" j_pwd
  _metaqs_json_escape "$cmd_val" j_cmd
  _metaqs_json_escape "${INSIDE_EMACS:-}" j_emacs
  _metaqs_json_escape "$ssh_raw" j_ssh

  local line
  line="{\"v\":2,\"event\":\"${j_ev}\",\"ts\":${ts},\"iso\":\"${j_iso}\""
  line+=",\"host\":\"${j_host}\",\"shell\":\"${j_shell}\",\"user\":\"${j_user}\""
  line+=",\"pid\":$$,\"rc\":${rc},\"dur_ms\":${dur_ms},\"pwd\":\"${j_pwd}\""
  if [[ "$ev" == "cmd" ]]; then
    line+=",\"cmd\":\"${j_cmd}\""
  fi
  if [[ -n "$j_emacs" ]]; then
    line+=",\"inside_emacs\":\"${j_emacs}\""
  fi
  if [[ -n "$j_ssh" ]]; then
    line+=",\"ssh\":\"${j_ssh}\""
  fi
  line+="}"
  _metaqs_write_line "$month" "$line"
}

_metaqs_last_history_cmd() {
  local hline cmd
  hline="$(HISTTIMEFORMAT='' builtin history 1 2>/dev/null)"
  hline="${hline#"${hline%%[![:space:]]*}"}"
  if [[ "$hline" == *[[:space:]]* ]]; then
    cmd="${hline#*[[:space:]]}"
    cmd="${cmd#"${cmd%%[![:space:]]*}"}"
  else
    cmd="$_METAQS_FALLBACK_CMD"
  fi
  printf -v "$1" '%s' "$cmd"
}

_metaqs_preexec() {
  (( _METAQS_IN_PROMPT )) && return 0
  [[ -z "${BASH_COMMAND:-}" ]] && return 0
  case "$BASH_COMMAND" in
    _metaqs_*|PROMPT_COMMAND*) return 0 ;;
  esac
  if (( _METAQS_CMD_ARMED == 0 )); then
    _METAQS_CMD_ARMED=1
    _metaqs_now _METAQS_START_TS _METAQS_START_ISO _METAQS_START_MONTH
    _METAQS_CMD_PWD="$PWD"
    _METAQS_FALLBACK_CMD="$BASH_COMMAND"
  fi
}

_metaqs_precmd() {
  local rc=$?
  _METAQS_IN_PROMPT=1
  local cur_histcmd="${HISTCMD:-}"
  local end_ts="" end_iso="" end_month=""
  _metaqs_now end_ts end_iso end_month

  if (( _METAQS_INIT_DONE == 0 )); then
    _METAQS_INIT_DONE=1
    _METAQS_LAST_HISTCMD="$cur_histcmd"
    _METAQS_CMD_ARMED=0
    _metaqs_emit_record "session_start" "$end_ts" "$end_iso" "$end_month" 0 0 "$PWD" ""
    _METAQS_IN_PROMPT=0
    return "$rc"
  fi

  if (( _METAQS_CMD_ARMED == 1 )); then
    _METAQS_CMD_ARMED=0
    if [[ -n "$cur_histcmd" && "$cur_histcmd" != "$_METAQS_LAST_HISTCMD" ]]; then
      _METAQS_LAST_HISTCMD="$cur_histcmd"
      local cmd_txt=""
      _metaqs_last_history_cmd cmd_txt
      if [[ -n "$cmd_txt" ]]; then
        local st_ts="${_METAQS_START_TS:-$end_ts}"
        local st_iso="${_METAQS_START_ISO:-$end_iso}"
        local st_month="${_METAQS_START_MONTH:-$end_month}"
        local start_ms=0 end_ms=0 dur_ms=0
        _metaqs_ts_to_ms "$st_ts" start_ms
        _metaqs_ts_to_ms "$end_ts" end_ms
        dur_ms=$(( end_ms - start_ms ))
        (( dur_ms < 0 )) && dur_ms=0
        _metaqs_emit_record "cmd" "$st_ts" "$st_iso" "$st_month" "$rc" "$dur_ms" "${_METAQS_CMD_PWD:-$PWD}" "$cmd_txt"
      fi
    fi
  fi

  _METAQS_IN_PROMPT=0
  return "$rc"
}

_metaqs_on_exit() {
  local rc=$?
  _METAQS_IN_PROMPT=1
  local ts="" iso="" month=""
  _metaqs_now ts iso month
  _metaqs_emit_record "session_end" "$ts" "$iso" "$month" "$rc" 0 "$PWD" ""
  return "$rc"
}

_metaqs_install_hooks() {
  trap '_metaqs_preexec' DEBUG
  trap '_metaqs_on_exit' EXIT
  case ";${PROMPT_COMMAND:-};" in
    *";_metaqs_precmd;"*) ;;
    *)
      if [[ -n "${PROMPT_COMMAND:-}" ]]; then
        PROMPT_COMMAND="_metaqs_precmd; ${PROMPT_COMMAND}"
      else
        PROMPT_COMMAND="_metaqs_precmd"
      fi
      ;;
  esac
}

_metaqs_install_hooks
