;; vim keys everywhere, with the same leader as nvim (Space), so that
;; <leader> bindings written for nvim carry over.
(setq evil-undo-system 'undo-redo) ; C-r redoes, as in vim
(require 'evil)
(evil-mode 1)
(evil-set-leader '(normal visual motion) (kbd "SPC"))
