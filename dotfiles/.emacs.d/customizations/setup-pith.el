;; pith's review comments, kept in the file (docs/pith.md in lemonaid).  While the
;; client is in review it lives in the emacs-client worktree; once it merges, use
;; (string-trim (shell-command-to-string "pith editor emacs-path")) instead.
(add-to-list 'load-path (expand-file-name "~/tools/lemonaid/emacs-client/src/pith/lsp/emacs"))
(require 'pith)
(pith-setup)

;; <leader>c… and ]u/[u, as in the nvim client (the recipe in the client's README)
(with-eval-after-load 'pith
  (with-eval-after-load 'evil
    (evil-define-key '(normal visual) pith-mode-map
      (kbd "<leader>c") pith-command-map
      (kbd "]u") #'pith-next-unread
      (kbd "[u") #'pith-previous-unread)
    ;; the panel is read-only, so it starts in motion state
    (evil-set-initial-state 'pith-panel-mode 'motion)
    (evil-define-key '(motion visual) pith-panel-mode-map
      (kbd "<leader>c") pith-command-map
      (kbd "RET") #'pith-panel-jump   ; motion state has its own RET
      (kbd "]u") #'pith-next-unread
      (kbd "[u") #'pith-previous-unread)
    ;; and you write a comment in insert state, where C-c C-c still sends it
    (evil-set-initial-state 'pith-compose-mode 'insert)))
