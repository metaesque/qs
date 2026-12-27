;;; metaqs.el --- Standalone zero-dependency MetaQS v2 JSONL collector -*- lexical-binding: t; -*-

;;; Commentary:
;; Zero-dependency Emacs telemetry collector emitting single-line JSONL records
;; rotated by UTC month under <metaqs-root>/<metaqs-host>/emacs/YYYY-MM.jsonl.
;; Tracks buffer/window focus switches, idle/resume transitions, frame focus
;; blur/focus, kill-emacs exits, buffer-chars-modified-tick edit deltas,
;; password-free TRAMP remote metadata, and current Org headings.

;;; Code:

(declare-function org-get-heading "org" (&optional no-tags no-todo no-priority no-comment))
(declare-function frame-focus-state "frame.c" (&optional frame))
(defvar after-focus-change-function)

(defgroup metaqs nil
  "Quantified Self MetaQS v2 JSONL telemetry collector."
  :group 'convenience
  :prefix "metaqs-")

(defcustom metaqs-root
  (or (getenv "METAQS_ROOT")
      (getenv "WMC_QS_HOST_RAW_DIR")
      (expand-file-name "~/src/wmh/etc/qs/input/host"))
  "Root host raw directory containing <host>/emacs/YYYY-MM.jsonl files."
  :type 'directory
  :group 'metaqs)

(defcustom metaqs-host
  (or (getenv "METAQS_HOST")
      (car (split-string (system-name) "\\.")))
  "Canonical host name used to partition MetaQS v2 Emacs JSONL logs."
  :type 'string
  :group 'metaqs)

(defcustom metaqs-idle-seconds 300
  "Idle threshold in seconds before emitting an idle_start record."
  :type 'integer
  :group 'metaqs)

(defcustom metaqs-gzip-prior-months nil
  "When non-nil, gzip closed prior-month YYYY-MM.jsonl files on month rollover."
  :type 'boolean
  :group 'metaqs)

(defcustom metaqs-log-minibuffer t
  "When non-nil, emit focus events for minibuffer buffers."
  :type 'boolean
  :group 'metaqs)

(defvar metaqs--active-buffer nil)
(defvar metaqs--active-tick nil)
(defvar metaqs--is-idle nil)
(defvar metaqs--frame-focused t)
(defvar metaqs--idle-timer nil)
(defvar metaqs--last-month nil)

(defun metaqs--json-escape (str)
  "Escape STR for embedding inside a double-quoted JSON string."
  (let ((out (or str "")))
    (setq out (replace-regexp-in-string "\\\\" "\\\\\\\\" out t t))
    (setq out (replace-regexp-in-string "\"" "\\\\\"" out t t))
    (setq out (replace-regexp-in-string "\n" "\\\\n" out t t))
    (setq out (replace-regexp-in-string "\r" "\\\\r" out t t))
    (setq out (replace-regexp-in-string "\t" "\\\\t" out t t))
    (setq out (replace-regexp-in-string "\b" "\\\\b" out t t))
    (setq out (replace-regexp-in-string "\f" "\\\\f" out t t))
    (replace-regexp-in-string
     "[\x00-\x1f]"
     (lambda (ch) (format "\\u%04x" (aref ch 0)))
     out t t)))

(defun metaqs--json-encode-value (val)
  "Serialize scalar or alist VAL into a compact JSON literal."
  (cond
   ((eq val nil) "null")
   ((eq val :false) "false")
   ((eq val t) "true")
   ((integerp val) (number-to-string val))
   ((floatp val) (format "%.6f" val))
   ((stringp val) (concat "\"" (metaqs--json-escape val) "\""))
   ((consp val) (metaqs--json-encode-object val))
   (t (concat "\"" (metaqs--json-escape (format "%s" val)) "\""))))

(defun metaqs--json-encode-object (alist)
  "Serialize ALIST of (key . value) pairs into a single-line JSON object."
  (let (parts)
    (dolist (pair alist)
      (unless (eq (cdr pair) :omit)
        (push (concat "\"" (metaqs--json-escape (car pair)) "\":"
                      (metaqs--json-encode-value (cdr pair)))
              parts)))
    (concat "{" (mapconcat #'identity (nreverse parts) ",") "}")))

(defun metaqs--strip-tramp-password (path)
  "Mask any embedded password in a TRAMP remote prefix inside PATH."
  (if (and (stringp path) (file-remote-p path))
      (replace-regexp-in-string
       "\\(/[a-zA-Z0-9_+-]+:[^:@/[:space:]]+\\):[^@/[:space:]]+@"
       "\\1@"
       path t)
    path))

(defun metaqs--parse-tramp (path)
  "Extract password-free TRAMP metadata alist from PATH or return nil."
  (when (and (stringp path) (file-remote-p path))
    (let* ((remote (file-remote-p path))
           (localname (or (file-remote-p path 'localname) ""))
           (trimmed (replace-regexp-in-string "^/+" "" (or remote "")))
           (trimmed (replace-regexp-in-string ":$" "" trimmed))
           (hops (split-string trimmed "|"))
           (last-hop (car (last hops)))
           (method "")
           (user "")
           (host ""))
      (when (and last-hop (string-match "\\`\\([^:]+\\):\\(.*\\)\\'" last-hop))
        (setq method (match-string 1 last-hop))
        (let ((rest (match-string 2 last-hop)))
          (if (string-match "\\`\\([^@]+\\)@\\(.*\\)\\'" rest)
              (let ((user-part (match-string 1 rest)))
                (setq user (car (split-string user-part ":")))
                (setq host (match-string 2 rest)))
            (setq host rest))))
      (list (cons "method" method)
            (cons "user" user)
            (cons "host" host)
            (cons "localname" localname)))))

(defun metaqs--org-heading (buf)
  "Return plain current Org heading text in BUF or nil outside headings."
  (when (buffer-live-p buf)
    (with-current-buffer buf
      (when (and (derived-mode-p 'org-mode) (fboundp 'org-get-heading))
        (let ((raw (ignore-errors (org-get-heading t t t t))))
          (when (and (stringp raw) (> (length raw) 0))
            (substring-no-properties raw)))))))

(defun metaqs--consume-edit-ticks (buf)
  "Compute non-negative buffer-chars-modified-tick delta for BUF."
  (if (and (buffer-live-p buf) (integerp metaqs--active-tick))
      (let* ((cur (buffer-chars-modified-tick buf))
             (delta (max 0 (- cur metaqs--active-tick))))
        (setq metaqs--active-tick cur)
        delta)
    0))

(defun metaqs--rotate-prior-months (dir cur-month)
  "Optionally gzip closed prior-month YYYY-MM.jsonl files in DIR."
  (when (and metaqs-gzip-prior-months (executable-find "gzip"))
    (let ((cur-name (concat cur-month ".jsonl")))
      (dolist (fname (ignore-errors (directory-files dir nil "\\`[0-9]\\{4\\}-[0-9]\\{2\\}\\.jsonl\\'")))
        (when (string< fname cur-name)
          (ignore-errors
            (call-process "gzip" nil nil nil "-q" (expand-file-name fname dir))))))))

(defun metaqs--log-path (now)
  "Return active UTC-month JSONL log path for NOW and ensure parent dir."
  (let* ((month (format-time-string "%Y-%m" now t))
         (dir (expand-file-name (format "%s/emacs" metaqs-host) metaqs-root))
         (path (expand-file-name (format "%s.jsonl" month) dir)))
    (unless (and (equal month metaqs--last-month) (file-directory-p dir))
      (make-directory dir t)
      (metaqs--rotate-prior-months dir month)
      (setq metaqs--last-month month))
    path))

(defun metaqs--emit (event buf &optional edit-ticks prev-buf prev-ticks)
  "Append one MetaQS v2 JSONL EVENT line for BUF silently."
  (ignore-errors
    (let* ((now (current-time))
           (ts (float-time now))
           (iso (format-time-string "%Y-%m-%dT%H:%M:%S%z" now))
           (live-buf (and (buffer-live-p buf) buf))
           (buf-name (if live-buf (buffer-name live-buf) ""))
           (mode-name (if live-buf
                          (with-current-buffer live-buf (symbol-name major-mode))
                        ""))
           (raw-file (if live-buf (or (buffer-file-name live-buf) "") ""))
           (raw-cwd (if live-buf
                        (with-current-buffer live-buf (or default-directory ""))
                      ""))
           (clean-file (metaqs--strip-tramp-password raw-file))
           (clean-cwd (metaqs--strip-tramp-password raw-cwd))
           (tramp (or (metaqs--parse-tramp raw-file)
                      (metaqs--parse-tramp raw-cwd)))
           (org-h (metaqs--org-heading live-buf))
           (rec (list (cons "v" 2)
                      (cons "event" event)
                      (cons "ts" ts)
                      (cons "iso" iso)
                      (cons "host" metaqs-host)
                      (cons "pid" (emacs-pid))
                      (cons "buffer" buf-name)
                      (cons "major_mode" mode-name)
                      (cons "file_path" clean-file)
                      (cons "cwd" clean-cwd)
                      (cons "edit_ticks" (or edit-ticks 0))
                      (cons "prev_buffer" (if prev-buf prev-buf :omit))
                      (cons "prev_edit_ticks" (if prev-ticks prev-ticks :omit))
                      (cons "tramp" (if tramp tramp :omit))
                      (cons "org_heading" (if org-h org-h :omit))))
           (line (concat (metaqs--json-encode-object rec) "\n"))
           (path (metaqs--log-path now))
           (inhibit-message t)
           (coding-system-for-write 'utf-8-unix))
      (write-region line nil path t 'silent))))

(defun metaqs--on-window-change (&optional _frame-or-window)
  "Record buffer_switch focus transition with switch-out edit_ticks delta."
  (when metaqs-mode
    (let ((buf (window-buffer (selected-window))))
      (when (and (buffer-live-p buf)
                 (not (eq buf metaqs--active-buffer))
                 (or metaqs-log-minibuffer (not (minibufferp buf))))
        (let* ((prev-buf metaqs--active-buffer)
               (prev-name (and (buffer-live-p prev-buf) (buffer-name prev-buf)))
               (delta (metaqs--consume-edit-ticks prev-buf)))
          (setq metaqs--active-buffer buf)
          (setq metaqs--active-tick (buffer-chars-modified-tick buf))
          (metaqs--emit "buffer_switch" buf delta prev-name (and prev-name delta)))))))

(defun metaqs--on-idle ()
  "Record idle_start when Emacs remains idle for metaqs-idle-seconds."
  (when (and metaqs-mode (not metaqs--is-idle))
    (setq metaqs--is-idle t)
    (let* ((buf (or metaqs--active-buffer (current-buffer)))
           (delta (metaqs--consume-edit-ticks buf)))
      (metaqs--emit "idle_start" buf delta))))

(defun metaqs--on-resume ()
  "Record idle_end on first user command following an idle_start event."
  (when (and metaqs-mode metaqs--is-idle)
    (setq metaqs--is-idle nil)
    (let ((buf (window-buffer (selected-window))))
      (setq metaqs--active-buffer buf)
      (when (buffer-live-p buf)
        (setq metaqs--active-tick (buffer-chars-modified-tick buf)))
      (metaqs--emit "idle_end" buf 0))))

(defun metaqs--any-frame-focused-p ()
  "Return non-nil when any live Emacs frame currently has OS focus."
  (if (fboundp 'frame-focus-state)
      (let ((focused nil))
        (dolist (fr (frame-list) focused)
          (when (frame-focus-state fr)
            (setq focused t))))
    t))

(defun metaqs--on-focus-change ()
  "Record focus_out (blur) and focus_in transitions across Emacs frames."
  (when metaqs-mode
    (let ((now-focused (metaqs--any-frame-focused-p))
          (buf (or metaqs--active-buffer (current-buffer))))
      (cond
       ((and metaqs--frame-focused (not now-focused))
        (setq metaqs--frame-focused nil)
        (metaqs--emit "focus_out" buf (metaqs--consume-edit-ticks buf)))
       ((and (not metaqs--frame-focused) now-focused)
        (setq metaqs--frame-focused t)
        (when (buffer-live-p buf)
          (setq metaqs--active-tick (buffer-chars-modified-tick buf)))
        (metaqs--emit "focus_in" buf 0))))))

(defun metaqs--on-kill-emacs ()
  "Record session_end with final edit_ticks delta before Emacs exits."
  (when metaqs-mode
    (let* ((buf (or metaqs--active-buffer (current-buffer)))
           (delta (metaqs--consume-edit-ticks buf)))
      (metaqs--emit "session_end" buf delta))))

;;;###autoload
(define-minor-mode metaqs-mode
  "Global minor mode logging MetaQS v2 Emacs focus telemetry to JSONL."
  :global t
  :group 'metaqs
  (if metaqs-mode
      (let ((buf (window-buffer (selected-window))))
        (setq metaqs--active-buffer buf)
        (setq metaqs--active-tick (and (buffer-live-p buf) (buffer-chars-modified-tick buf)))
        (setq metaqs--is-idle nil)
        (setq metaqs--frame-focused (metaqs--any-frame-focused-p))
        (add-hook 'window-selection-change-functions #'metaqs--on-window-change)
        (add-hook 'window-buffer-change-functions #'metaqs--on-window-change)
        (add-hook 'pre-command-hook #'metaqs--on-resume)
        (add-hook 'kill-emacs-hook #'metaqs--on-kill-emacs)
        (when (boundp 'after-focus-change-function)
          (add-function :after after-focus-change-function #'metaqs--on-focus-change))
        (when (timerp metaqs--idle-timer)
          (cancel-timer metaqs--idle-timer))
        (setq metaqs--idle-timer
              (run-with-idle-timer metaqs-idle-seconds t #'metaqs--on-idle))
        (metaqs--emit "session_start" buf 0))
    (remove-hook 'window-selection-change-functions #'metaqs--on-window-change)
    (remove-hook 'window-buffer-change-functions #'metaqs--on-window-change)
    (remove-hook 'pre-command-hook #'metaqs--on-resume)
    (remove-hook 'kill-emacs-hook #'metaqs--on-kill-emacs)
    (when (boundp 'after-focus-change-function)
      (remove-function after-focus-change-function #'metaqs--on-focus-change))
    (when (timerp metaqs--idle-timer)
      (cancel-timer metaqs--idle-timer)
      (setq metaqs--idle-timer nil))
    (setq metaqs--is-idle nil)))

(provide 'metaqs)
;;; metaqs.el ends here
