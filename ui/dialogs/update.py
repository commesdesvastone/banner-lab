"""Вікно оновлень BANNER LAB."""
from ..icons import ico_export, ico_zip, ico_update
import sys
from PySide6.QtWidgets import (QDialog, QLineEdit, QHBoxLayout, QPushButton, QVBoxLayout,
                               QLabel, QProgressBar)


class UpdateDialog(QDialog):
    """Вікно перевірки та встановлення оновлень BANNER LAB через GitHub Releases або .zip."""
    def __init__(self, parent, current_repo: str, app_dir: str, initial_result: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("Оновлення BANNER LAB")
        self.setMinimumWidth(460)
        self.app_dir = app_dir
        self._result = initial_result
        self.on_repo_changed = None
        self.on_update_ready = None
        from core.updater import APP_VERSION, DEFAULT_REPO
        lay = QVBoxLayout(self); lay.setSpacing(10); lay.setContentsMargins(16, 16, 16, 16)

        hdr = QLabel(f"<b>BANNER LAB</b> · Поточна версія: <span style='color:#ff5c85;'>v{APP_VERSION}</span>")
        hdr.setStyleSheet("font-size:14px;")
        lay.addWidget(hdr)

        row_repo = QHBoxLayout(); row_repo.setSpacing(6)
        row_repo.addWidget(QLabel("GitHub репозиторій:"))
        self.ed_repo = QLineEdit(current_repo or DEFAULT_REPO)
        self.ed_repo.setPlaceholderText("username/BANNER-LAB")
        self.b_check = QPushButton("Перевірити")
        self.b_check.clicked.connect(self.check_now)
        row_repo.addWidget(self.ed_repo, 1); row_repo.addWidget(self.b_check)
        lay.addLayout(row_repo)

        self.lbl_status = QLabel("Натисніть «Перевірити», щоб знайти нову версію.")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("background:#0f0d14; border:1px solid #262130; border-radius:8px; padding:10px; color:#d6d3e0;")
        lay.addWidget(self.lbl_status)

        self.pb = QProgressBar(); self.pb.setRange(0, 100); self.pb.setValue(0); self.pb.hide()
        lay.addWidget(self.pb)

        note = QLabel("Усі твої профілі плашок, пресети й налаштування зберігаються окремо та не затираються при оновленні.")
        note.setWordWrap(True); note.setStyleSheet("color:#8b8798; font-size:11px;")
        lay.addWidget(note)

        bot = QHBoxLayout(); bot.setSpacing(6)
        self.b_zip = QPushButton("З .zip файлу…"); self.b_zip.setIcon(ico_zip())
        self.b_zip.setToolTip("Оновити програму з локального архіву .zip")
        self.b_zip.clicked.connect(self.install_from_zip)
        self.b_apply = QPushButton("Завантажити та оновити"); self.b_apply.setIcon(ico_export("#ffffff"))
        self.b_apply.setObjectName("primary")
        self.b_apply.setEnabled(False)
        self.b_apply.clicked.connect(self.install_from_github)
        b_close = QPushButton("Закрити"); b_close.clicked.connect(self.reject)
        bot.addWidget(self.b_zip); bot.addStretch(1); bot.addWidget(b_close); bot.addWidget(self.b_apply)
        lay.addLayout(bot)

        from PySide6.QtCore import QObject, Signal
        class _Sig(QObject):
            checked = Signal(object)
            prog = Signal(int)
            ready = Signal(object)
            err = Signal(str)
        self._sig = _Sig(self)
        self._sig.checked.connect(self._on_checked)
        self._sig.prog.connect(self.pb.setValue)
        self._sig.ready.connect(self._finish_update)
        self._sig.err.connect(self._fail_update)

        if initial_result:
            self._apply_result(initial_result)

    def _save_repo(self) -> str:
        from core.updater import clean_repo_slug
        slug = clean_repo_slug(self.ed_repo.text())
        self.ed_repo.setText(slug)
        if self.on_repo_changed:
            self.on_repo_changed(slug)
        return slug

    def check_now(self):
        import threading
        from core.updater import check_github_release, APP_VERSION
        slug = self._save_repo()
        self.b_check.setEnabled(False); self.b_apply.setEnabled(False)
        self.lbl_status.setText(f"Перевіряю {slug}…")

        def run():
            res = check_github_release(slug, APP_VERSION)
            self._sig.checked.emit(res)

        threading.Thread(target=run, daemon=True).start()

    def _on_checked(self, res: dict):
        self.b_check.setEnabled(True)
        self._apply_result(res)

    def _apply_result(self, res: dict):
        self._result = res
        if not res.get("ok"):
            self.lbl_status.setText(f"{res.get('error', 'Помилка перевірки')}")
            self.b_apply.setEnabled(False)
            return
        lat = res.get("latest_version", "")
        cur = res.get("current_version", "")
        if res.get("has_update"):
            notes = res.get("notes") or ""
            notes_txt = f"\n\n{notes[:300]}" if notes else ""
            self.lbl_status.setText(f"Доступне оновлення: {lat} (у тебе v{cur})\nФайл: {res.get('asset_name', 'update.zip')}{notes_txt}")
            self.b_apply.setEnabled(True)
            self.b_apply.setText(f"Оновити до {lat}"); self.b_apply.setIcon(ico_export("#ffffff"))
        else:
            self.lbl_status.setText(f"✓ У тебе вже найновіша версія ({lat or ('v' + cur)}).")
            self.b_apply.setEnabled(True)
            self.b_apply.setText(f"Перевстановити {lat}"); self.b_apply.setIcon(ico_update("#ffffff"))

    def install_from_github(self):
        if not self._result or not self._result.get("download_url"):
            return
        import threading
        from core.updater import download_and_prepare_update
        url = self._result["download_url"]
        self.b_apply.setEnabled(False); self.b_check.setEnabled(False); self.b_zip.setEnabled(False)
        self.pb.show(); self.pb.setValue(5)
        self.lbl_status.setText("Завантажую оновлення з GitHub…")

        def prog(pct):
            self._sig.prog.emit(pct)

        frozen = getattr(sys, "frozen", False)
        res = self._result

        def run():
            try:
                if frozen and res.get("setup_url"):
                    # встановлена версія (.exe): ставимо новий інсталятор поверх
                    from core.updater import download_installer
                    self._sig.ready.emit(download_installer(res["setup_url"], res.get("setup_sha256", ""), prog))
                    return
                bat = download_and_prepare_update(url, self.app_dir, progress_cb=prog, tag=self._result.get("latest_version"),
                                                  sha256=self._result.get("sha256", ""))
                self._sig.ready.emit(bat)
            except Exception as e:
                self._sig.err.emit(str(e))

        threading.Thread(target=run, daemon=True).start()

    def install_from_zip(self):
        from PySide6.QtWidgets import QFileDialog
        from core.updater import prepare_update_from_zip
        zp, _ = QFileDialog.getOpenFileName(self, "Оберіть архів оновлення", "", "ZIP архіви (*.zip)")
        if not zp:
            return
        try:
            bat = prepare_update_from_zip(zp, self.app_dir)
            self._finish_update(bat)
        except Exception as e:
            self._fail_update(str(e))

    def _fail_update(self, err: str):
        self.pb.hide()
        self.b_apply.setEnabled(True); self.b_check.setEnabled(True); self.b_zip.setEnabled(True)
        self.lbl_status.setText(f"✕ Не вдалося оновити: {err}")

    def _finish_update(self, bat_path):
        from core.updater import launch_updater_script, launch_installer
        self.pb.setValue(100)
        self.lbl_status.setText("✓ Оновлення готове! Перезапускаю BANNER LAB…")
        if str(bat_path).lower().endswith(".exe"):
            launch_installer(bat_path)
        else:
            launch_updater_script(bat_path)
        if self.on_update_ready:
            self.on_update_ready()
        self.accept()
