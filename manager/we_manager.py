#!/usr/bin/env python3
"""Wallpaper Engine manager for KDE Plasma (catsout wallpaper-engine-kde-plugin)."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from PySide6.QtCore import (QAbstractListModel, QFileSystemWatcher, QModelIndex, QObject,
                            QRect, QRunnable, QSettings, QSize, QSortFilterProxyModel, Qt,
                            QThreadPool, QTimer, Signal, Slot)
from PySide6.QtGui import (QAction, QColor, QFont, QFontMetrics, QIcon, QImage, QImageReader,
                           QKeySequence, QMovie, QPainter, QPainterPath, QPalette, QPixmap)
from PySide6.QtCore import QThread
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListView, QMainWindow,
                               QMessageBox, QProgressDialog, QPushButton, QScrollArea, QSizePolicy,
                               QSlider, QSpinBox, QSplitter, QStyledItemDelegate, QStyle,
                               QTabWidget, QToolBar, QVBoxLayout, QWidget)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import we_backend as be  # noqa: E402
import we_props as wprops  # noqa: E402

APP_NAME = "Wallpaper Engine Manager"
THUMB_W, THUMB_H = 240, 135
CARD_W, CARD_H = THUMB_W + 12, THUMB_H + 46
CACHE_DIR = Path.home() / ".cache/we-wallpaper-manager/thumbs"

TYPE_NAMES = {"scene": "Сцена", "video": "Відео", "web": "Веб", "application": "Програма"}
COMPAT_INFO = {
    be.COMPAT_GOOD: ("Працює добре", QColor("#3daee9")),
    be.COMPAT_PARTIAL: ("Частково", QColor("#27ae60")),
    be.COMPAT_RISKY: ("Можливі проблеми", QColor("#f67400")),
    be.COMPAT_NONE: ("Не підтримується", QColor("#da4453")),
}

ROLE_WP = Qt.UserRole + 1


# ====================================================================== thumbnails
class _ThumbSignals(QObject):
    done = Signal(str, QImage)


class ThumbJob(QRunnable):
    def __init__(self, wid: str, src: Path, signals: _ThumbSignals):
        super().__init__()
        self.wid, self.src, self.signals = wid, src, signals

    def run(self):
        key = hashlib.sha1(f"{self.src}:{self.src.stat().st_mtime}".encode()).hexdigest()
        cached = CACHE_DIR / f"{key}.jpg"
        img = QImage()
        if cached.is_file():
            img.load(str(cached))
        if img.isNull():
            reader = QImageReader(str(self.src))
            reader.setAutoTransform(True)
            img = reader.read()
            if not img.isNull():
                img = img.scaled(THUMB_W, THUMB_H, Qt.KeepAspectRatioByExpanding,
                                 Qt.SmoothTransformation)
                x = max(0, (img.width() - THUMB_W) // 2)
                y = max(0, (img.height() - THUMB_H) // 2)
                img = img.copy(x, y, THUMB_W, THUMB_H).convertToFormat(QImage.Format_RGB32)
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                img.save(str(cached), "JPG", 88)
        self.signals.done.emit(self.wid, img)


# ====================================================================== model
class WallpaperModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[be.Wallpaper] = []
        self.thumbs: dict[str, QPixmap] = {}
        self.current_id: str | None = None
        self._pending: set[str] = set()
        self._signals = _ThumbSignals()
        self._signals.done.connect(self._on_thumb)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(4)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        wp = self.items[index.row()]
        if role == Qt.DisplayRole:
            return wp.title
        if role == Qt.ToolTipRole:
            return f"{wp.title}\n{TYPE_NAMES.get(wp.type, wp.type)} · {COMPAT_INFO[wp.compat][0]}"
        if role == Qt.DecorationRole:
            pm = self.thumbs.get(wp.wid)
            if pm is None and wp.preview and wp.wid not in self._pending:
                self._pending.add(wp.wid)
                self._pool.start(ThumbJob(wp.wid, wp.preview, self._signals))
            return pm
        if role == ROLE_WP:
            return wp
        return None

    def set_items(self, items):
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def set_current(self, wid):
        self.current_id = wid
        if self.items:
            self.dataChanged.emit(self.index(0), self.index(len(self.items) - 1))

    @Slot(str, QImage)
    def _on_thumb(self, wid, img):
        self._pending.discard(wid)
        if img.isNull():
            return
        self.thumbs[wid] = QPixmap.fromImage(img)
        for row, wp in enumerate(self.items):
            if wp.wid == wid:
                idx = self.index(row)
                self.dataChanged.emit(idx, idx, [Qt.DecorationRole])
                break


class FilterModel(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = ""
        self.types = {"scene", "video", "web"}
        self.compats = {be.COMPAT_GOOD, be.COMPAT_PARTIAL, be.COMPAT_RISKY}
        self.hide_mature = False
        self.sort_mode = 0  # 0 name, 1 newest, 2 compat
        self.setDynamicSortFilter(True)

    def refresh(self):
        self.invalidate()
        self.sort(0)

    def filterAcceptsRow(self, row, parent):
        wp: be.Wallpaper = self.sourceModel().items[row]
        if wp.type not in self.types and not (wp.type not in TYPE_NAMES and "other" in self.types):
            return False
        if wp.compat not in self.compats:
            return False
        if self.hide_mature and wp.is_mature:
            return False
        if self.text:
            t = self.text.lower()
            hay = " ".join([wp.title, wp.wid, " ".join(wp.tags)]).lower()
            if t not in hay:
                return False
        return True

    def lessThan(self, a, b):
        wa, wb = a.data(ROLE_WP), b.data(ROLE_WP)
        if self.sort_mode == 1:
            return wa.mtime > wb.mtime
        if self.sort_mode == 2:
            order = [be.COMPAT_GOOD, be.COMPAT_PARTIAL, be.COMPAT_RISKY, be.COMPAT_NONE]
            ka, kb = order.index(wa.compat), order.index(wb.compat)
            if ka != kb:
                return ka < kb
        return wa.title.casefold() < wb.title.casefold()


# ====================================================================== delegate
class CardDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(CARD_W, CARD_H)

    def paint(self, p: QPainter, option, index):
        wp: be.Wallpaper = index.data(ROLE_WP)
        model = index.model().sourceModel()
        pal = option.palette
        r = option.rect.adjusted(4, 4, -4, -4)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)

        selected = option.state & QStyle.State_Selected
        hover = option.state & QStyle.State_MouseOver
        bg = pal.color(QPalette.Highlight) if selected else pal.color(QPalette.AlternateBase)
        if hover and not selected:
            bg = bg.lighter(115) if pal.color(QPalette.Base).lightness() < 128 else bg.darker(105)
        path = QPainterPath()
        path.addRoundedRect(r, 8, 8)
        p.fillPath(path, bg)

        thumb_rect = QRect(r.x() + 2, r.y() + 2, r.width() - 4, THUMB_H)
        clip = QPainterPath()
        clip.addRoundedRect(thumb_rect, 6, 6)
        p.setClipPath(clip)
        pm = index.data(Qt.DecorationRole)
        if pm:
            p.drawPixmap(thumb_rect, pm)
        else:
            p.fillRect(thumb_rect, pal.color(QPalette.Base))
            p.setPen(pal.color(QPalette.PlaceholderText))
            p.drawText(thumb_rect, Qt.AlignCenter, "…")
        p.setClipping(False)

        # compatibility dot + type badge
        label, color = COMPAT_INFO[wp.compat]
        badge = TYPE_NAMES.get(wp.type, wp.type)
        f = QFont(option.font)
        f.setPointSizeF(max(7.0, f.pointSizeF() - 1.5))
        f.setBold(True)
        p.setFont(f)
        fm = QFontMetrics(f)
        bw = fm.horizontalAdvance(badge) + 22
        br = QRect(thumb_rect.x() + 6, thumb_rect.y() + 6, bw, fm.height() + 6)
        bp = QPainterPath()
        bp.addRoundedRect(br, br.height() / 2, br.height() / 2)
        p.fillPath(bp, QColor(0, 0, 0, 170))
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawEllipse(br.x() + 7, br.center().y() - 4, 8, 8)
        p.setPen(QColor("white"))
        p.drawText(br.adjusted(18, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, badge)

        if model.current_id == wp.wid:
            cur = "✓ Активні"
            cw = fm.horizontalAdvance(cur) + 14
            cr = QRect(thumb_rect.right() - cw - 6, thumb_rect.y() + 6, cw, fm.height() + 6)
            cp = QPainterPath()
            cp.addRoundedRect(cr, cr.height() / 2, cr.height() / 2)
            p.fillPath(cp, QColor("#27ae60"))
            p.drawText(cr, Qt.AlignCenter, cur)

        # title
        p.setFont(option.font)
        p.setPen(pal.color(QPalette.HighlightedText if selected else QPalette.Text))
        tr = QRect(r.x() + 8, thumb_rect.bottom() + 4, r.width() - 16, r.bottom() - thumb_rect.bottom() - 6)
        text = QFontMetrics(option.font).elidedText(wp.title, Qt.ElideRight, tr.width())
        p.drawText(tr, Qt.AlignVCenter | Qt.AlignLeft, text)
        p.restore()


# ====================================================================== details panel
class DetailsPanel(QWidget):
    apply_requested = Signal(object)
    options_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.wp: be.Wallpaper | None = None
        self.movie: QMovie | None = None
        self.setMinimumWidth(340)

        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setFixedHeight(200)
        self.preview.setStyleSheet("background: rgba(0,0,0,60); border-radius: 8px;")
        self.title = QLabel(wordWrap=True)
        tf = self.title.font()
        tf.setPointSizeF(tf.pointSizeF() + 3)
        tf.setBold(True)
        self.title.setFont(tf)
        self.title.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.info = QLabel(wordWrap=True, textFormat=Qt.RichText)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.compat = QLabel(wordWrap=True, textFormat=Qt.RichText)

        self.btn_apply = QPushButton(QIcon.fromTheme("dialog-ok-apply"), "Застосувати")
        self.btn_apply.setMinimumHeight(36)
        f = self.btn_apply.font()
        f.setBold(True)
        self.btn_apply.setFont(f)
        self.btn_apply.clicked.connect(lambda: self.wp and self.apply_requested.emit(self.wp))
        self.btn_options = QPushButton(QIcon.fromTheme("configure"), "Параметри цих шпалер…")
        self.btn_options.setToolTip("Налаштування, які передбачив автор: кольори, ефекти, годинник тощо")
        self.btn_options.clicked.connect(lambda: self.wp and self.options_requested.emit(self.wp))
        self.btn_steam = QPushButton(QIcon.fromTheme("steam"), "Сторінка в Steam")
        self.btn_steam.setToolTip("Відкрити сторінку в Steam — там можна оцінити або відписатися")
        self.btn_steam.clicked.connect(lambda: self.wp and be.open_item_in_steam(self.wp.wid))
        self.btn_folder = QPushButton(QIcon.fromTheme("folder-open"), "Відкрити теку")
        self.btn_folder.clicked.connect(lambda: self.wp and be.open_folder(self.wp.path))

        btns = QHBoxLayout()
        btns.addWidget(self.btn_steam)
        btns.addWidget(self.btn_folder)

        self.empty = QLabel("Виберіть шпалери зліва", alignment=Qt.AlignCenter)
        self.empty.setEnabled(False)

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.addWidget(self.preview)
        lay.addSpacing(6)
        lay.addWidget(self.title)
        lay.addWidget(self.info)
        lay.addSpacing(4)
        lay.addWidget(self.compat)
        lay.addStretch(1)
        lay.addWidget(self.btn_apply)
        lay.addWidget(self.btn_options)
        lay.addLayout(btns)
        self.body = body

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.addWidget(self.empty)
        outer.addWidget(body)
        self.show_wallpaper(None)

    def show_wallpaper(self, wp: be.Wallpaper | None, is_current=False):
        self.wp = wp
        if self.movie:
            self.movie.stop()
            self.movie.deleteLater()
            self.movie = None
        self.empty.setVisible(wp is None)
        self.body.setVisible(wp is not None)
        if wp is None:
            return
        self.title.setText(wp.title)
        tags = ", ".join(wp.tags) if wp.tags else "—"
        rating = {"everyone": "Для всіх", "questionable": "Сумнівний", "mature": "18+"}.get(
            wp.rating.lower(), wp.rating or "—")
        self.info.setText(
            f"<b>Тип:</b> {TYPE_NAMES.get(wp.type, wp.type)}<br>"
            f"<b>ID:</b> {wp.wid}<br><b>Теги:</b> {tags}<br><b>Рейтинг:</b> {rating}"
            + ("<br><b style='color:#27ae60'>✓ Зараз на робочому столі</b>" if is_current else ""))
        label, color = COMPAT_INFO[wp.compat]
        notes = "".join(f"<li>{n}</li>" for n in wp.compat_notes)
        self.compat.setText(f"<b style='color:{color.name()}'>● {label}</b>"
                            f"<ul style='margin-left:-20px'>{notes}</ul>")
        self.btn_apply.setEnabled(wp.compat != be.COMPAT_NONE)
        self.btn_options.setVisible(wp.type in ("scene", "web") and wprops.has_settings(wp))

        self.preview.clear()
        if wp.preview:
            if wp.preview.suffix.lower() == ".gif":
                self.movie = QMovie(str(wp.preview), parent=self)
                self.movie.setCacheMode(QMovie.CacheAll)
                self.movie.frameChanged.connect(self._movie_frame)
                self.movie.start()
            else:
                pm = QPixmap(str(wp.preview))
                self._set_preview(pm)

    def _movie_frame(self):
        if self.movie:
            self._set_preview(self.movie.currentPixmap())

    def _set_preview(self, pm: QPixmap):
        if pm.isNull():
            return
        self.preview.setPixmap(pm.scaled(self.preview.width(), self.preview.height(),
                                         Qt.KeepAspectRatio, Qt.SmoothTransformation))


# ====================================================================== download dialog
class DownloadDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Завантажити шпалери")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)

        intro = QLabel(
            "Шпалери завантажує Steam: натисніть <b>Підписатися</b> на сторінці шпалер у "
            "Workshop, і вони з'являться тут автоматично, щойно Steam їх завантажить.",
            wordWrap=True)
        lay.addWidget(intro)

        box = QFrame(frameShape=QFrame.StyledPanel)
        form = QFormLayout(box)
        self.edit = QLineEdit(placeholderText="https://steamcommunity.com/sharedfiles/filedetails/?id=…  або ID")
        self.edit.textChanged.connect(self._validate)
        self.edit.returnPressed.connect(self._open_item)
        form.addRow("Посилання або ID:", self.edit)
        self.btn_item = QPushButton(QIcon.fromTheme("steam"), "Відкрити в Steam для підписки")
        self.btn_item.setEnabled(False)
        self.btn_item.clicked.connect(self._open_item)
        form.addRow("", self.btn_item)
        lay.addWidget(box)

        lay.addWidget(QLabel("<b>Пошук нових шпалер</b>"))
        row = QHBoxLayout()
        b1 = QPushButton(QIcon.fromTheme("steam"), "Workshop у Steam")
        b1.clicked.connect(be.open_workshop_in_steam)
        b2 = QPushButton(QIcon.fromTheme("internet-web-browser"), "Workshop у браузері")
        b2.clicked.connect(be.open_workshop_in_browser)
        row.addWidget(b1)
        row.addWidget(b2)
        lay.addLayout(row)

        tip = QLabel(
            "<small>Порада: найстабільніше працюють шпалери типу <b>Video</b> — у Workshop "
            "відфільтруйте за типом «Video». Сцени зі скриптами (годинники, реакція на звук) "
            "плагін показує лише частково.</small>", wordWrap=True)
        tip.setEnabled(False)
        lay.addWidget(tip)

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        cb = QApplication.clipboard().text()
        if be.parse_workshop_id(cb) and "steamcommunity" in cb:
            self.edit.setText(cb.strip())

    def _validate(self, t):
        self.btn_item.setEnabled(be.parse_workshop_id(t) is not None)

    def _open_item(self):
        wid = be.parse_workshop_id(self.edit.text())
        if wid:
            be.open_item_in_steam(wid)



# ====================================================================== licence banner
class LicenseBanner(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)
        self.label = QLabel(wordWrap=True, textFormat=Qt.RichText)
        self.btn_install = QPushButton(QIcon.fromTheme("steam"), "Встановити в Steam")
        self.btn_install.clicked.connect(be.open_install_in_steam)
        self.btn_store = QPushButton(QIcon.fromTheme("internet-web-browser"), "Сторінка в магазині")
        self.btn_store.clicked.connect(be.open_store_page)
        self.btn_check = QPushButton(QIcon.fromTheme("view-refresh"), "Перевірити ще раз")
        lay = QHBoxLayout(self)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.btn_install)
        lay.addWidget(self.btn_store)
        lay.addWidget(self.btn_check)

    def show_license(self, lic: be.SteamLicense):
        bad = not lic.ok
        self.setStyleSheet(
            "LicenseBanner { background: rgba(218,68,83,40); border: 1px solid #da4453; border-radius: 6px; }"
            if bad else "")
        self.btn_install.setVisible(bad)
        self.btn_store.setVisible(lic.library is None)
        self.btn_check.setVisible(bad)
        self.setVisible(bad)
        if bad:
            self.label.setText(
                f"<b>⚠ Ліцензію Wallpaper Engine не підтверджено:</b> {lic.detail}.<br>"
                "Шпалери з Workshop можна використовувати лише з купленою та встановленою "
                "програмою в Steam. Застосування шпалер вимкнено, доки перевірка не пройде.")


def license_text(lic: be.SteamLicense) -> str:
    if not lic.ok:
        return f"⚠ {lic.detail}"
    who = f" · акаунт {lic.persona}" if lic.persona else ""
    return f"✓ Wallpaper Engine куплено й встановлено в Steam{who}"


# ====================================================================== GPU worker
class GpuWorker(QThread):
    finished_ok = Signal(bool, str)

    def __init__(self, mode, parent=None):
        super().__init__(parent)
        self.mode = mode

    def run(self):
        try:
            ok, msg = be.set_gpu_mode(self.mode)
        except Exception as e:  # noqa: BLE001
            ok, msg = False, str(e)
        self.finished_ok.emit(ok, msg)


# ====================================================================== settings dialog
class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Налаштування Wallpaper Engine")
        self.setMinimumWidth(560)
        self.values = be.read_plugin_settings()
        v = self.values
        tabs = QTabWidget()

        # ---- display / performance
        perf = QWidget()
        fl = QFormLayout(perf)
        self.gpu = QComboBox()
        for mode, name in be.list_gpus():
            self.gpu.addItem(name, mode)
        self.gpu.setCurrentIndex(max(0, self.gpu.findData(be.current_gpu_mode())))
        fl.addRow("Відеокарта:", self.gpu)
        dev = be.current_render_device()
        gpu_note = QLabel(
            f"<small>Зараз рендерить: <b>{dev or 'невідомо (сцена ще не завантажувалась)'}</b><br>"
            "Плагін працює всередині Plasma, тому відеокарта змінюється для всього робочого "
            "столу. Після зміни Plasma перезапуститься (екран блимне на кілька секунд). "
            "Якщо Plasma не запуститься, попередній вибір буде відновлено автоматично.<br>"
            "Дискретна NVIDIA дає плавніші важкі сцени, але помітно скорочує час роботи від батареї.</small>",
            wordWrap=True, textFormat=Qt.RichText)
        gpu_note.setEnabled(False)
        fl.addRow("", gpu_note)

        fps_row = QHBoxLayout()
        self.fps = QSlider(Qt.Horizontal, minimum=5, maximum=60, value=v["Fps"])
        self.fps_lbl = QLabel()
        self.fps_lbl.setMinimumWidth(60)
        self.fps.valueChanged.connect(lambda x: self.fps_lbl.setText(f"{x} FPS"))
        self.fps.valueChanged.emit(self.fps.value())
        fps_row.addWidget(self.fps, 1)
        fps_row.addWidget(self.fps_lbl)
        for preset in (15, 30, 60):
            b = QPushButton(str(preset))
            b.setFixedWidth(44)
            b.clicked.connect(lambda _=False, x=preset: self.fps.setValue(x))
            fps_row.addWidget(b)
        fl.addRow("Частота кадрів сцен:", fps_row)
        fps_note = QLabel("<small>Діє на сцени. Відео відтворюються з власною частотою. "
                          "Більше FPS — плавніше, але більше навантаження й нагрів.</small>",
                          wordWrap=True, textFormat=Qt.RichText)
        fps_note.setEnabled(False)
        fl.addRow("", fps_note)

        self.speed = QDoubleSpinBox(minimum=0.1, maximum=4.0, singleStep=0.1, decimals=2,
                                    value=v["Speed"], suffix="×")
        fl.addRow("Швидкість відтворення:", self.speed)
        self.display = QComboBox()
        self.display.addItems(["Вписати (чорні смуги)", "Заповнити й обрізати краї (як у Wallpaper Engine)", "Розтягнути"])
        self.display.setCurrentIndex(v["DisplayMode"])
        fl.addRow("Розміщення шпалер:", self.display)
        self.display.setToolTip("Як показувати шпалери, пропорції яких не збігаються з екраном "
                                "(наприклад, 21:9 на моніторі 16:9)")
        self.rotation = QComboBox()
        for deg in (0, 90, 180, 270):
            self.rotation.addItem(f"{deg}°", deg)
        self.rotation.setCurrentIndex(max(0, self.rotation.findData(v["Rotation"])))
        fl.addRow("Поворот:", self.rotation)
        self.backend = QComboBox()
        self.backend.addItems(["QtMultimedia", "mpv (рекомендовано)"])
        self.backend.setCurrentIndex(v["VideoBackend"])
        fl.addRow("Відеорушій:", self.backend)
        self.mouse = QCheckBox("Передавати рухи миші в шпалери", checked=v["MouseInput"])
        fl.addRow("Взаємодія:", self.mouse)
        self.scripts = QCheckBox("Скрипти сцен (експериментально)", checked=v["ExperimentalScripts"])
        self.scripts.setToolTip("Анімації, реакція на курсор і зміна шарів зі скриптів SceneScript.\n"
                                "Підтримується частково; текст, звук і медіаплеєр поки не працюють.")
        fl.addRow("Експериментальне:", self.scripts)
        tabs.addTab(perf, QIcon.fromTheme("video-display"), "Відображення")

        # ---- audio
        audio = QWidget()
        al = QFormLayout(audio)
        self.mute = QCheckBox("Вимкнути звук", checked=v["MuteAudio"])
        al.addRow(self.mute)
        vol_row = QHBoxLayout()
        self.volume = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=v["Volume"])
        vol_lbl = QLabel(f"{v['Volume']}%")
        vol_lbl.setMinimumWidth(40)
        self.volume.valueChanged.connect(lambda x: vol_lbl.setText(f"{x}%"))
        self.mute.toggled.connect(lambda m: self.volume.setEnabled(not m))
        self.volume.setEnabled(not v["MuteAudio"])
        vol_row.addWidget(self.volume, 1)
        vol_row.addWidget(vol_lbl)
        al.addRow("Гучність:", vol_row)
        tabs.addTab(audio, QIcon.fromTheme("audio-volume-high"), "Звук")

        # ---- pause / power
        pw = QWidget()
        pl = QFormLayout(pw)
        self.pause = QComboBox()
        for text, val in (("Ніколи", 0), ("Є будь-яке вікно", 1), ("Є розгорнуте вікно", 2),
                          ("Вікно у фокусі", 3), ("Вікно у фокусі або розгорнуте", 4),
                          ("Повноекранне вікно (ігри, відео)", 5)):
            self.pause.addItem(text, val)
        self.pause.setCurrentIndex(max(0, self.pause.findData(v["PauseMode"])))
        pl.addRow("Ставити на паузу, коли:", self.pause)
        self.pause_screen = QCheckBox("Враховувати лише вікна на тому ж екрані",
                                      checked=v["PauseFilterByScreen"])
        pl.addRow("", self.pause_screen)
        self.resume = QSpinBox(minimum=0, maximum=10000, singleStep=100, value=v["ResumeTime"],
                               suffix=" мс")
        pl.addRow("Затримка перед відновленням:", self.resume)
        self.lock = QCheckBox("Пауза, коли екран заблоковано або закрито кришку", checked=v["PauseOnLock"])
        pl.addRow("Сеанс:", self.lock)
        self.bat = QCheckBox("Пауза під час роботи від батареї", checked=v["PauseOnBatPower"])
        pl.addRow("Батарея:", self.bat)
        self.bat_pct = QSpinBox(minimum=0, maximum=100, value=v["PauseBatPercent"], suffix=" %")
        self.bat_pct.setSpecialValueText("не використовувати")
        pl.addRow("Пауза, коли заряд нижче:", self.bat_pct)
        tabs.addTab(pw, QIcon.fromTheme("battery-good"), "Пауза й живлення")

        # ---- random
        rnd = QWidget()
        rl = QFormLayout(rnd)
        self.random = QCheckBox("Автоматично змінювати шпалери", checked=v["RandomizeWallpaper"])
        rl.addRow(self.random)
        self.switch = QSpinBox(minimum=1, maximum=10080, value=v["SwitchTimer"], suffix=" хв")
        rl.addRow("Кожні:", self.switch)
        self.no_rand_paused = QCheckBox("Не змінювати, поки шпалери на паузі",
                                        checked=v["NoRandomWhilePaused"])
        rl.addRow(self.no_rand_paused)
        rn = QLabel("<small>Плагін вибирає шпалери з фільтра на своїй сторінці налаштувань. "
                    "Для разової зміни використовуйте кнопку «Випадкові» в головному вікні.</small>",
                    wordWrap=True, textFormat=Qt.RichText)
        rn.setEnabled(False)
        rl.addRow(rn)
        self.random.toggled.connect(self.switch.setEnabled)
        self.switch.setEnabled(v["RandomizeWallpaper"])
        tabs.addTab(rnd, QIcon.fromTheme("media-playlist-shuffle"), "Автозміна")

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        bb.button(QDialogButtonBox.Ok).setText("Застосувати")
        bb.button(QDialogButtonBox.Cancel).setText("Скасувати")
        bb.button(QDialogButtonBox.RestoreDefaults).setText("Типові")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self._defaults)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(bb)

    def _defaults(self):
        d = {k: dflt for k, (_, dflt) in be.PLUGIN_SETTINGS.items()}
        self.fps.setValue(d["Fps"]); self.speed.setValue(d["Speed"])
        self.display.setCurrentIndex(d["DisplayMode"]); self.rotation.setCurrentIndex(0)
        self.backend.setCurrentIndex(d["VideoBackend"]); self.mouse.setChecked(d["MouseInput"])
        self.mute.setChecked(d["MuteAudio"]); self.volume.setValue(d["Volume"])
        self.pause.setCurrentIndex(self.pause.findData(d["PauseMode"]))
        self.pause_screen.setChecked(d["PauseFilterByScreen"]); self.resume.setValue(d["ResumeTime"])
        self.bat.setChecked(d["PauseOnBatPower"]); self.bat_pct.setValue(d["PauseBatPercent"])
        self.random.setChecked(d["RandomizeWallpaper"]); self.switch.setValue(d["SwitchTimer"])
        self.no_rand_paused.setChecked(d["NoRandomWhilePaused"])
        self.scripts.setChecked(d["ExperimentalScripts"]); self.lock.setChecked(d["PauseOnLock"])
        self.gpu.setCurrentIndex(0)

    def result_values(self) -> dict:
        return {
            "Fps": self.fps.value(), "Speed": round(self.speed.value(), 2),
            "DisplayMode": self.display.currentIndex(), "Rotation": self.rotation.currentData(),
            "VideoBackend": self.backend.currentIndex(), "MouseInput": self.mouse.isChecked(),
            "MuteAudio": self.mute.isChecked(), "Volume": self.volume.value(),
            "ExperimentalScripts": self.scripts.isChecked(), "PauseOnLock": self.lock.isChecked(),
            "PauseMode": self.pause.currentData(), "PauseFilterByScreen": self.pause_screen.isChecked(),
            "ResumeTime": self.resume.value(), "PauseOnBatPower": self.bat.isChecked(),
            "PauseBatPercent": self.bat_pct.value(), "RandomizeWallpaper": self.random.isChecked(),
            "SwitchTimer": self.switch.value(), "NoRandomWhilePaused": self.no_rand_paused.isChecked(),
        }

    def gpu_mode(self) -> str:
        return self.gpu.currentData()


# ====================================================================== wallpaper's own settings
class ColorButton(QPushButton):
    changed = Signal()

    def __init__(self, value: str, parent=None):
        super().__init__(parent)
        self.setFixedWidth(90)
        self.set_value(value)
        self.clicked.connect(self._pick)

    def set_value(self, value):
        """value: "r g b" with components 0..1, as Wallpaper Engine stores it."""
        try:
            parts = [min(1.0, max(0.0, float(x))) for x in str(value).split()[:3]]
        except ValueError:
            parts = []
        self._value = str(value)
        self._color = QColor.fromRgbF(*parts) if len(parts) == 3 else QColor(Qt.white)
        self.setStyleSheet(f"background: {self._color.name()}; border: 1px solid palette(mid); "
                           "border-radius: 4px; min-height: 22px;")
        self.setToolTip(self._color.name())

    def value(self) -> str:
        return self._value

    def _pick(self):
        c = QColorDialog.getColor(self._color, self, "Виберіть колір")
        if c.isValid() and c != self._color:
            self.set_value(" ".join(f"{x:.5f}" for x in (c.redF(), c.greenF(), c.blueF())))
            self.changed.emit()


class SliderField(QWidget):
    changed = Signal()

    def __init__(self, p: wprops.Prop, value, parent=None):
        super().__init__(parent)
        self.integer = p.decimals == 0
        self.lo, self.step = p.minimum, p.step
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, max(1, min(100000, round((p.maximum - p.minimum) / p.step))))
        self.spin = QDoubleSpinBox(minimum=p.minimum, maximum=p.maximum, decimals=p.decimals,
                                   singleStep=p.step)
        self.spin.setMinimumWidth(90)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        self.set_value(value)

    def _from_slider(self, n):
        self.spin.setValue(min(self.spin.maximum(), self.lo + n * self.step))

    def _from_spin(self, v):
        self.slider.blockSignals(True)
        self.slider.setValue(round((v - self.lo) / self.step))
        self.slider.blockSignals(False)
        self.changed.emit()

    def set_value(self, value):
        try:
            self.spin.setValue(float(value))
        except (TypeError, ValueError):
            pass

    def value(self):
        v = round(self.spin.value(), 4)
        return int(v) if self.integer or v.is_integer() else v


class PathField(QWidget):
    changed = Signal()
    FILTERS = {"image": "Зображення (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.svg *.avif)",
               "video": "Відео (*.webm *.mp4 *.ogv *.m4v *.mkv)",
               "audio": "Аудіо (*.mp3 *.ogg *.wav *.flac *.m4a *.opus)"}

    def __init__(self, p: wprops.Prop, value, parent=None):
        super().__init__(parent)
        self.p = p
        self.edit = QLineEdit(clearButtonEnabled=True, readOnly=False, placeholderText="не вибрано")
        self.edit.textChanged.connect(lambda _: self.changed.emit())
        btn = QPushButton(QIcon.fromTheme("document-open"), "")
        btn.setToolTip("Вибрати теку" if p.type == "directory" else "Вибрати файл")
        btn.clicked.connect(self._pick)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.edit, 1)
        lay.addWidget(btn)
        self.set_value(value)

    def _pick(self):
        start = self.edit.text() or str(Path.home())
        if self.p.type == "directory":
            fn = QFileDialog.getExistingDirectory(self, self.p.label, start)
        else:
            kind = "image" if self.p.type == "scenetexture" else self.p.file_type
            filt = ";;".join(filter(None, (self.FILTERS.get(kind), "" if kind == "image" else "Усі файли (*)")))
            fn, _ = QFileDialog.getOpenFileName(self, self.p.label, start, filt)
        if fn:
            self.edit.setText(fn)

    def set_value(self, value):
        self.edit.setText(str(value or ""))

    def value(self) -> str:
        return self.edit.text().strip()


class WallpaperOptionsDialog(QDialog):
    """Editor for the properties the wallpaper's author declared in project.json."""

    def __init__(self, wp: be.Wallpaper, is_current, parent=None):
        super().__init__(parent)
        self.wp, self.is_current = wp, is_current
        self.setWindowTitle(f"Параметри: {wp.title}")
        self.resize(640, 680)
        self.props = wprops.load_properties(wp)
        self.conditions = wprops.Conditions()
        self.fields: dict[str, tuple] = {}  # name -> (getter, setter)
        self.rows: dict[str, int] = {}
        saved = wprops.read_values(wp)

        body = QWidget()
        self.form = QFormLayout(body)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        for p in self.props:
            self._add_row(p, saved.get(p.name, p.default))
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        scroll.setWidget(body)

        self.note = QLabel(wordWrap=True)
        self.note.setEnabled(False)
        self.note.setText("Зміни з'являться на робочому столі після «Застосувати»; сцена при цьому "
                          "перезавантажиться." if is_current() else
                          "Ці шпалери зараз не на робочому столі. Параметри збережуться й "
                          "подіють, коли ви їх увімкнете.")

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Apply | QDialogButtonBox.Cancel
                              | QDialogButtonBox.RestoreDefaults)
        bb.button(QDialogButtonBox.Ok).setText("Гаразд")
        bb.button(QDialogButtonBox.Apply).setText("Застосувати")
        bb.button(QDialogButtonBox.Cancel).setText("Скасувати")
        bb.button(QDialogButtonBox.RestoreDefaults).setText("Типові")
        bb.accepted.connect(lambda: self.save() and self.accept())
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Apply).clicked.connect(self.save)
        bb.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self.restore_defaults)
        lay = QVBoxLayout(self)
        lay.addWidget(scroll, 1)
        lay.addWidget(self.note)
        lay.addWidget(bb)

        # conditions may depend on any field; coalesce bursts of changes
        self._refresh = QTimer(self, singleShot=True, interval=0)
        self._refresh.timeout.connect(self.refresh_visibility)
        self.refresh_visibility()

    def _add_row(self, p: wprops.Prop, value):
        changed = lambda *_: self._refresh.start() if hasattr(self, "_refresh") else None  # noqa: E731
        self.rows[p.name] = self.form.rowCount()
        if p.type in ("group", "text"):
            w = QLabel(p.label, wordWrap=True, textFormat=Qt.PlainText)
            if p.type == "group":
                f = w.font()
                f.setBold(True)
                w.setFont(f)
                w.setContentsMargins(0, 10, 0, 2)
            self.form.addRow(w)
            return
        label = QLabel(p.label, wordWrap=True, textFormat=Qt.PlainText)
        label.setFixedWidth(230)  # wrapped labels need an explicit height in a form layout
        label.setMinimumHeight(label.heightForWidth(230))
        if p.type == "bool":
            w = QCheckBox()
            put = lambda v, w=w: w.setChecked(v is True or str(v).lower() in ("true", "1"))  # noqa: E731
            get = w.isChecked
            w.toggled.connect(changed)
        elif p.type == "combo":
            w = QComboBox()
            for text, data in p.options:
                w.addItem(text, data)

            def put(v, w=w):
                i = next((k for k in range(w.count()) if str(w.itemData(k)) == str(v)), -1)
                w.setCurrentIndex(i)
            get = w.currentData
            w.currentIndexChanged.connect(changed)
        elif p.type == "textinput":
            w = QLineEdit()
            put = lambda v, w=w: w.setText(str(v if v is not None else ""))  # noqa: E731
            get = w.text
            w.textChanged.connect(changed)
        else:
            w = {"slider": SliderField, "color": lambda _p, v: ColorButton(v)}.get(p.type, PathField)(p, value)
            put, get = w.set_value, w.value
            w.changed.connect(changed)
        put(value)
        self.form.addRow(label, w)
        # what the editor shows for the default (it may be rounded to the slider's precision)
        shown = get()
        put(p.default)
        baseline = get()
        put(value)
        self.fields[p.name] = (get, put, baseline, value, shown)

    def values(self) -> dict:
        """Only what differs from the author's defaults."""
        out = {}
        for name, (get, _put, baseline, original, shown) in self.fields.items():
            v = get()
            if wprops.same_value(v, baseline):
                continue
            # an untouched field keeps its exact stored value
            out[name] = original if wprops.same_value(v, shown) else v
        return out

    def refresh_visibility(self):
        vis = self.conditions.visible(self.props, {n: f[0]() for n, f in self.fields.items()})
        for name, row in self.rows.items():
            self.form.setRowVisible(row, vis.get(name, True))

    def restore_defaults(self):
        defaults = {p.name: p.default for p in self.props}
        for name, f in self.fields.items():
            f[1](defaults[name])

    def save(self) -> bool:
        new = self.values()
        old = wprops.read_values(self.wp)
        if new == old:
            return True
        try:
            wprops.write_values(self.wp, new)
        except OSError as e:
            QMessageBox.critical(self, "Не вдалося зберегти параметри", str(e))
            return False
        if self.is_current():
            ok, msg = wprops.notify_plugin()
            if not ok:
                QMessageBox.warning(self, "Параметри збережено",
                                    "Параметри збережено, але Plasma не відповіла, тому вони подіють після "
                                    f"наступного ввімкнення шпалер.\n\n{msg}")
        return True


# ====================================================================== main window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon.fromTheme("preferences-desktop-wallpaper"))
        self.settings = QSettings("we-wallpaper-manager", "we-wallpaper-manager")
        self.known_ids: set[str] = set()

        self.model = WallpaperModel(self)
        self.proxy = FilterModel(self)
        self.proxy.setSourceModel(self.model)

        # ---- grid
        self.view = QListView()
        self.view.setViewMode(QListView.IconMode)
        self.view.setResizeMode(QListView.Adjust)
        self.view.setMovement(QListView.Static)
        self.view.setUniformItemSizes(True)
        self.view.setSpacing(2)
        self.view.setMouseTracking(True)
        self.view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.view.verticalScrollBar().setSingleStep(30)
        self.view.setItemDelegate(CardDelegate(self.view))
        self.view.setModel(self.proxy)
        self.view.selectionModel().currentChanged.connect(self._on_current)
        self.view.doubleClicked.connect(lambda i: self.apply(i.data(ROLE_WP)))

        # ---- filters
        self.search = QLineEdit(placeholderText="Пошук за назвою, тегом або ID…", clearButtonEnabled=True)
        self.search.textChanged.connect(self._on_filters)
        self.cb_types = {}
        type_row = QHBoxLayout()
        for key in ("video", "scene", "web"):
            cb = QCheckBox(TYPE_NAMES[key], checked=True)
            cb.toggled.connect(self._on_filters)
            self.cb_types[key] = cb
            type_row.addWidget(cb)
        type_row.addStretch(1)
        self.compat_combo = QComboBox()
        self.compat_combo.addItems(["Усі сумісні", "Лише надійні (відео/веб)",
                                    "Без скриптів (надійні + частково)", "Показати й непідтримувані"])
        self.compat_combo.currentIndexChanged.connect(self._on_filters)
        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["За назвою", "Спершу нові", "За сумісністю"])
        self.sort_combo.currentIndexChanged.connect(self._on_filters)
        self.cb_mature = QCheckBox("Приховати 18+")
        self.cb_mature.toggled.connect(self._on_filters)

        filt = QWidget()
        fl = QHBoxLayout(filt)
        fl.setContentsMargins(6, 6, 6, 0)
        fl.addWidget(self.search, 3)
        fl.addLayout(type_row)
        fl.addWidget(self.compat_combo)
        fl.addWidget(self.sort_combo)
        fl.addWidget(self.cb_mature)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.banner = LicenseBanner()
        self.banner.btn_check.clicked.connect(self.check_license)
        ll.addWidget(self.banner)
        ll.addWidget(filt)
        ll.addWidget(self.view, 1)

        self.details = DetailsPanel()
        self.details.apply_requested.connect(self.apply)
        self.details.options_requested.connect(self.open_options)
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        scroll.setWidget(self.details)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(scroll)
        split.setStretchFactor(0, 1)
        split.setSizes([900, 360])
        self.setCentralWidget(split)

        # ---- toolbar
        tb = QToolBar("Головна", movable=False)
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(tb)
        a_dl = QAction(QIcon.fromTheme("download"), "Завантажити шпалери…", self)
        a_dl.triggered.connect(self.open_download)
        a_ref = QAction(QIcon.fromTheme("view-refresh"), "Оновити", self)
        a_ref.setShortcut(QKeySequence.Refresh)
        a_ref.triggered.connect(self.reload)
        a_cur = QAction(QIcon.fromTheme("go-jump"), "До активних", self)
        a_cur.triggered.connect(self.select_current)
        a_rand = QAction(QIcon.fromTheme("roll"), "Випадкові", self)
        a_rand.setToolTip("Застосувати випадкові шпалери з відфільтрованих")
        a_rand.triggered.connect(self.apply_random)
        a_off = QAction(QIcon.fromTheme("edit-undo"), "Звичайні шпалери…", self)
        a_off.setToolTip("Вимкнути Wallpaper Engine і поставити звичайне зображення")
        a_off.triggered.connect(self.disable_we)
        a_set = QAction(QIcon.fromTheme("configure"), "Налаштування…", self)
        a_set.setShortcut(QKeySequence.Preferences)
        a_set.triggered.connect(self.open_settings)
        for a in (a_dl, a_ref, a_cur, a_rand, a_set):
            tb.addAction(a)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        tb.addAction(a_off)
        find = QAction(self, shortcut=QKeySequence.Find)
        find.triggered.connect(lambda: (self.search.setFocus(), self.search.selectAll()))
        self.addAction(find)

        # ---- watch for new downloads
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _: self._debounce.start())
        self._debounce = QTimer(self, singleShot=True, interval=3000)
        self._debounce.timeout.connect(lambda: self.reload(announce=True))
        # the desktop config changes when the wallpaper changes elsewhere
        self.cfg_watcher = QFileSystemWatcher([str(be.APPLETSRC)], self)
        self.cfg_watcher.fileChanged.connect(self._on_cfg_changed)

        self.license = be.SteamLicense()
        self.lic_label = QLabel()
        self.statusBar().addPermanentWidget(self.lic_label)
        self.check_license()

        self._restore_settings()
        self.resize(self.settings.value("size", QSize(1320, 820)))
        self.reload()

    # ------------------------------------------------------------- settings
    def _restore_settings(self):
        s = self.settings
        for k, cb in self.cb_types.items():
            cb.setChecked(s.value(f"type_{k}", True, type=bool))
        self.compat_combo.setCurrentIndex(s.value("compat", 0, type=int))
        self.sort_combo.setCurrentIndex(s.value("sort", 0, type=int))
        self.cb_mature.setChecked(s.value("hide_mature", False, type=bool))

    def closeEvent(self, e):
        s = self.settings
        for k, cb in self.cb_types.items():
            s.setValue(f"type_{k}", cb.isChecked())
        s.setValue("compat", self.compat_combo.currentIndex())
        s.setValue("sort", self.sort_combo.currentIndex())
        s.setValue("hide_mature", self.cb_mature.isChecked())
        s.setValue("size", self.size())
        super().closeEvent(e)

    # ------------------------------------------------------------- data
    def reload(self, announce=False):
        sel = self.details.wp.wid if self.details.wp else None
        items = be.scan()
        new = [w for w in items if self.known_ids and w.wid not in self.known_ids]
        self.known_ids = {w.wid for w in items}
        self.model.set_items(items)
        self.model.set_current(be.current_wallpaper_id())
        self._on_filters()
        dirs = [str(d) for d in be.workshop_dirs()]
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        if dirs:
            self.watcher.addPaths(dirs)
        if not items:
            self.statusBar().showMessage(
                "Шпалер не знайдено. Підпишіться на шпалери у Workshop (кнопка «Завантажити шпалери»).")
        if announce and new:
            names = ", ".join(w.title for w in new[:3]) + ("…" if len(new) > 3 else "")
            self.statusBar().showMessage(f"Завантажено нові шпалери: {names}", 15000)
            self._select_id(new[0].wid)
        elif sel:
            self._select_id(sel)

    def _on_cfg_changed(self, path):
        if path not in self.cfg_watcher.files():
            self.cfg_watcher.addPath(path)  # file was replaced atomically
        self.model.set_current(be.current_wallpaper_id())
        if self.details.wp:
            self.details.show_wallpaper(self.details.wp, self.details.wp.wid == self.model.current_id)

    def _on_filters(self, *_):
        p = self.proxy
        p.text = self.search.text().strip()
        p.types = {k for k, cb in self.cb_types.items() if cb.isChecked()}
        ci = self.compat_combo.currentIndex()
        p.compats = [
            {be.COMPAT_GOOD, be.COMPAT_PARTIAL, be.COMPAT_RISKY},
            {be.COMPAT_GOOD},
            {be.COMPAT_GOOD, be.COMPAT_PARTIAL},
            {be.COMPAT_GOOD, be.COMPAT_PARTIAL, be.COMPAT_RISKY, be.COMPAT_NONE},
        ][ci]
        if ci == 3:
            p.types = p.types | {"other"}
        p.hide_mature = self.cb_mature.isChecked()
        p.sort_mode = self.sort_combo.currentIndex()
        p.refresh()
        total = self.model.rowCount()
        self.statusBar().showMessage(f"Показано {p.rowCount()} з {total} шпалер")

    def _on_current(self, cur, _prev):
        wp = cur.data(ROLE_WP) if cur.isValid() else None
        self.details.show_wallpaper(wp, bool(wp) and wp.wid == self.model.current_id)

    def _select_id(self, wid):
        for row in range(self.proxy.rowCount()):
            idx = self.proxy.index(row, 0)
            if idx.data(ROLE_WP).wid == wid:
                self.view.setCurrentIndex(idx)
                self.view.scrollTo(idx, QAbstractItemView.PositionAtCenter)
                return True
        return False

    def select_current(self):
        cid = self.model.current_id
        if not cid:
            self.statusBar().showMessage("Wallpaper Engine зараз не активний на робочому столі", 5000)
        elif not self._select_id(cid):
            self.statusBar().showMessage("Активні шпалери приховані фільтрами", 5000)

    # ------------------------------------------------------------- actions
    def check_license(self):
        self.license = be.check_license()
        self.banner.show_license(self.license)
        self.lic_label.setText(license_text(self.license))
        self.lic_label.setStyleSheet("" if self.license.ok else "color: #da4453;")
        self.details.btn_apply.setToolTip("" if self.license.ok else "Спершу встановіть Wallpaper Engine у Steam")

    def apply(self, wp: be.Wallpaper | None):
        if wp is None:
            return
        self.check_license()
        if not self.license.ok:
            QMessageBox.warning(self, "Ліцензію не підтверджено",
                                f"{self.license.detail}.\n\nВстановіть куплений Wallpaper Engine у Steam "
                                "(кнопка «Встановити в Steam» угорі вікна) і спробуйте ще раз.")
            return
        if wp.compat == be.COMPAT_RISKY and not self.settings.value("risky_ok", False, type=bool):
            box = QMessageBox(QMessageBox.Warning, "Можливі проблеми",
                              f"«{wp.title}» містить можливості, які плагін не підтримує:\n\n• "
                              + "\n• ".join(wp.compat_notes)
                              + "\n\nШпалери можуть відображатися частково. Застосувати?",
                              QMessageBox.Yes | QMessageBox.No, self)
            dont = QCheckBox("Більше не питати")
            box.setCheckBox(dont)
            if box.exec() != QMessageBox.Yes:
                return
            if dont.isChecked():
                self.settings.setValue("risky_ok", True)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok, msg = be.apply_wallpaper(wp)
        finally:
            QApplication.restoreOverrideCursor()
        if ok:
            self.model.set_current(wp.wid)
            self.details.show_wallpaper(wp, True)
            self.statusBar().showMessage(f"Застосовано: {wp.title}", 6000)
        else:
            QMessageBox.critical(self, "Не вдалося застосувати",
                                 f"Plasma повернула помилку:\n{msg}")

    def apply_random(self):
        import random
        n = self.proxy.rowCount()
        if not n:
            return
        cands = [self.proxy.index(r, 0) for r in range(n)]
        cands = [i for i in cands if i.data(ROLE_WP).wid != self.model.current_id] or cands
        idx = random.choice(cands)
        self.view.setCurrentIndex(idx)
        self.view.scrollTo(idx, QAbstractItemView.PositionAtCenter)
        self.apply(idx.data(ROLE_WP))

    def disable_we(self):
        start = self.settings.value("last_image", "/usr/share/wallpapers")
        fn, _ = QFileDialog.getOpenFileName(self, "Виберіть зображення для робочого столу", start,
                                            "Зображення (*.png *.jpg *.jpeg *.webp *.avif *.jxl)")
        if not fn:
            return
        self.settings.setValue("last_image", str(Path(fn).parent))
        ok, msg = be.apply_static_image(Path(fn))
        if ok:
            self.model.set_current(None)
            self.statusBar().showMessage("Wallpaper Engine вимкнено, встановлено зображення", 6000)
        else:
            QMessageBox.critical(self, "Помилка", msg)

    def open_options(self, wp: be.Wallpaper):
        WallpaperOptionsDialog(wp, lambda: self.model.current_id == wp.wid, self).exec()

    def open_download(self):
        DownloadDialog(self).exec()

    def open_settings(self):
        dlg = SettingsDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        ok, msg = be.write_plugin_settings(dlg.result_values())
        if not ok:
            QMessageBox.critical(self, "Не вдалося зберегти налаштування", msg)
            return
        self.statusBar().showMessage("Налаштування збережено", 5000)
        mode = dlg.gpu_mode()
        if mode != be.current_gpu_mode():
            if QMessageBox.question(
                    self, "Змінити відеокарту?",
                    "Щоб змінити відеокарту, Plasma перезапуститься: панель і робочий стіл зникнуть "
                    "на кілька секунд. Відкриті вікна програм залишаться.\n\nПродовжити?") != QMessageBox.Yes:
                return
            self._switch_gpu(mode)

    def _switch_gpu(self, mode):
        prog = QProgressDialog("Перезапуск Plasma з новою відеокартою…", None, 0, 0, self)
        prog.setWindowTitle("Зміна відеокарти")
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        prog.show()
        self._gpu_worker = GpuWorker(mode, self)

        def done(ok, msg):
            prog.close()
            if ok:
                QTimer.singleShot(4000, self._report_gpu)
                self.statusBar().showMessage(msg + "; перевіряю відеокарту…", 6000)
            else:
                QMessageBox.warning(self, "Відеокарту не змінено", msg)
        self._gpu_worker.finished_ok.connect(done)
        self._gpu_worker.start()

    def _report_gpu(self):
        dev = be.current_render_device()
        self.statusBar().showMessage(
            f"Сцени рендерить: {dev}" if dev else
            "Plasma перезапущено. Відеокарта визначиться, коли завантажиться сцена.", 10000)


def main():
    QApplication.setApplicationName("we-wallpaper-manager")
    QApplication.setApplicationDisplayName(APP_NAME)
    QApplication.setDesktopFileName("we-wallpaper-manager")
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
