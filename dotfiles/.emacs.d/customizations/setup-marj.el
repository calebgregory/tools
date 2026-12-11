;; marj's review comments, kept in the file (docs/marj.md in ~/tools/marj/main).
(add-to-list 'load-path (string-trim (shell-command-to-string "marj editor emacs-path")))
(require 'marj)
(marj-setup)

;; <leader>c… and ]u/[u, as in the nvim client (the recipe in the client's README)
(with-eval-after-load 'marj
  (with-eval-after-load 'evil
    (evil-define-key '(normal visual) marj-mode-map
      (kbd "<leader>c") marj-command-map
      (kbd "]u") #'marj-next-unread
      (kbd "[u") #'marj-previous-unread)
    ;; the panel is read-only, so it starts in motion state
    (evil-set-initial-state 'marj-panel-mode 'motion)
    (evil-define-key '(motion visual) marj-panel-mode-map
      (kbd "<leader>c") marj-command-map
      (kbd "RET") #'marj-panel-jump   ; motion state has its own RET
      (kbd "]u") #'marj-next-unread
      (kbd "[u") #'marj-previous-unread)
    ;; and you write a comment in insert state, where C-c C-c still sends it
    (evil-set-initial-state 'marj-compose-mode 'insert)))
