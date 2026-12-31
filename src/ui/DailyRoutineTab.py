from ok import og
from ok.ui.qt.Communicate import communicate
from ok.ui.qt.kit import Button, Card, ComboBox, Label, Pill, SettingGroup, SettingRow, Table, icon
from ok.ui.qt.kit.motion import paint_rounded
from ok.ui.qt.kit.theme import theme
from ok.ui.qt.tasks.config_form import ConfigForm
from ok.ui.qt.tasks.tasks_page import start_pending, start_task, stop_task
from ok.ui.qt.widget.CustomTab import CustomTab
from ok.ui.qt.widget.UpdateConfigWidgetItem import value_to_string
from PySide6.QtCore import (
    QCoreApplication,
    QEasingCurve,
    QEvent,
    QLocale,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QRectF,
    QSignalBlocker,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.tasks.daily.DailyRoutineTask import (
    ALL_WEEKDAYS,
    SCHEDULE_MODE_DAILY,
    SCHEDULE_MODE_WEEKLY,
    DailyRoutineTask,
    selection_is_complete,
)
from src.ui.foundation.widgets.cards import ElidedCaptionLabel
from src.ui.foundation.widgets.page_tabs import PageTabStrip
from src.ui.foundation.widgets.separator import Separator
from src.ui.foundation.widgets.task_actions import add_task_actions


def _task_is_active(task):
    return task is not None and (task.enabled or task.running or start_pending(task))


def _active_locale() -> QLocale:
    return QLocale(og.app.locale.name() if og.app is not None else "en_US")


def _format_weekdays(weekdays, tr) -> str:
    if not weekdays:
        return tr("未选择日期")
    loc = _active_locale()
    if loc.language() == QLocale.Language.Chinese:
        prefix = loc.dayName(1, QLocale.FormatType.ShortFormat).removesuffix(
            loc.dayName(1, QLocale.FormatType.NarrowFormat)
        )
        names = [loc.dayName(day, QLocale.FormatType.NarrowFormat) for day in weekdays]
        return f"{prefix}{'、'.join(names)}"
    sep = "、" if loc.language() == QLocale.Language.Japanese else ", "
    names = [loc.dayName(day, QLocale.FormatType.ShortFormat).rstrip(".") for day in weekdays]
    return sep.join(names)


def _detail_table(headers):
    table = Table(0, 2)
    table.setHorizontalHeaderLabels(headers)
    header = table.horizontalHeader()
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    header.setStretchLastSection(True)
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(40)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    return table


def _set_cell(table, row, column, text):
    item = table.item(row, column)
    if item is None:
        item = QTableWidgetItem()
        table.setItem(row, column, item)
    item.setText(text)
    item.setToolTip(text)
    return item


def _config_form(task, config, schema):
    return ConfigForm(
        task, config, schema.default_config, schema.config_description, schema.config_type
    )


class _WeekdayPicker(QWidget):
    """Seven checkable weekday buttons aligned to ISO weekdays (1..7)."""

    changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.buttons = {}
        loc = _active_locale()
        for day in ALL_WEEKDAYS:
            full_name = loc.dayName(day, QLocale.FormatType.LongFormat)
            button = QPushButton(loc.dayName(day, QLocale.FormatType.NarrowFormat), self)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setToolTip(full_name)
            button.setAccessibleName(full_name)
            button.clicked.connect(self.changed)
            self.buttons[day] = button
            layout.addWidget(button)
        theme.changed.connect(self._refresh_style)
        self._refresh_style()
        for button in self.buttons.values():
            button.ensurePolished()
            button.setFixedSize(
                max(32, button.fontMetrics().horizontalAdvance(button.text()) + 12), 30
            )

    def selected_weekdays(self):
        return [day for day, button in self.buttons.items() if button.isChecked()]

    def set_weekdays(self, weekdays):
        for day, button in self.buttons.items():
            button.setChecked(day in weekdays)

    def _refresh_style(self):
        tokens = theme.tokens()
        accent = theme.accent()
        hover = accent.lighter(108) if theme.is_dark() else accent.darker(108)
        self.setStyleSheet(f"""
            QPushButton {{
                background: {tokens["control"]}; color: {tokens["text"]};
                border: 1px solid {tokens["border_strong"]}; border-radius: 6px;
                padding: 0; font-size: 12px; font-weight: 500;
            }}
            QPushButton:hover {{ background: {tokens["control_hover"]}; }}
            QPushButton:checked {{
                background: {accent.name()}; color: {theme.color("on_accent").name()};
                border-color: {accent.name()};
            }}
            QPushButton:checked:hover {{
                background: {hover.name()}; border-color: {hover.name()};
            }}
            QPushButton:focus {{ border: 2px solid {accent.name()}; }}
            QPushButton:disabled {{
                color: {tokens["text_disabled"]}; border-color: {tokens["border"]};
            }}
        """)


class _TaskSchedulePanel(SettingGroup):
    schedule_changed = Signal(str, list)

    def __init__(self, tr):
        super().__init__()
        self._tr = tr
        self.setObjectName("scrollContents")
        self.card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.layout().addStretch(1)

        self.mode_combo = ComboBox([tr("每天"), tr("指定星期")])
        self.mode_combo.setAccessibleName(tr("执行周期"))
        self.mode_row = self.add_row(
            SettingRow(tr("执行周期"), tr("每天自动执行"), self.mode_combo)
        )
        self.weekday_picker = _WeekdayPicker(self.card)
        self.days_row = self.add_row(
            SettingRow(tr("执行日期"), tr("未选择日期"), self.weekday_picker, indent=True)
        )
        self.mode_combo.currentIndexChanged.connect(self._emit_schedule)
        self.weekday_picker.changed.connect(self._emit_schedule)

    def _emit_schedule(self):
        mode = SCHEDULE_MODE_WEEKLY if self.mode_combo.currentIndex() else SCHEDULE_MODE_DAILY
        self.schedule_changed.emit(mode, self.weekday_picker.selected_weekdays())

    def set_schedule(self, schedule):
        weekly = schedule["mode"] == SCHEDULE_MODE_WEEKLY
        with QSignalBlocker(self.mode_combo):
            self.mode_combo.setCurrentIndex(1 if weekly else 0)
        self.weekday_picker.set_weekdays(schedule["weekdays"])
        self.mode_row.description_label.setText(
            self._tr("仅在选中的星期执行") if weekly else self._tr("每天自动执行")
        )
        self.days_row.description_label.setText(_format_weekdays(schedule["weekdays"], self._tr))
        self.days_row.setVisible(weekly)
        self.card.layout().activate()
        self.layout().activate()


class _DragHandle(QWidget):
    """Only this handle can reorder a row; checking a task never selects it."""

    def __init__(self, row, page):
        super().__init__(row)
        self.row = row
        self.page = page
        self.press_position = None
        self.dragging = False
        self.setFixedSize(24, 30)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName(page.tr("Drag to reorder"))
        self.setToolTip(self.accessibleName())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color("text_tertiary"))
        for row in range(3):
            for column in range(2):
                painter.drawEllipse(7 + column * 6, 7 + row * 6, 3, 3)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.press_position = event.globalPosition()
            self.dragging = False
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.grabMouse()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press_position is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if (
                not self.dragging
                and (event.globalPosition() - self.press_position).manhattanLength() >= 8
            ):
                self.dragging = self.page.start_drag(self.row.task_id, self.press_position)
            if self.dragging:
                self.page.move_drag(self.row.task_id, event.globalPosition())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._end_press(commit=True)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self.press_position is not None and event.key() == Qt.Key.Key_Escape:
            self._end_press(commit=False)
            event.accept()
        else:
            super().keyPressEvent(event)

    def event(self, event):
        if (
            event.type() in (QEvent.Type.UngrabMouse, QEvent.Type.Hide)
            and self.press_position is not None
        ):
            self._end_press(commit=False)
        return super().event(event)

    def _end_press(self, *, commit):
        was_dragging = self.dragging
        self.reset_press()
        if was_dragging:
            self.page.finish_drag(commit=commit)

    def reset_press(self):
        self.press_position = None
        self.dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if QWidget.mouseGrabber() is self:
            self.releaseMouse()


class _RoutineRow(QWidget):
    picked = Signal(object)
    enabled_changed = Signal(str, bool)

    def __init__(self, task_id, name, page, parent):
        super().__init__(parent)
        self.task_id = task_id
        self.setObjectName("dailyRoutineRow")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setContentsMargins(1, 1, 1, 1)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(50)
        self.setToolTip(name)
        self.name_label = Label(name, "strong", self, word_wrap=True)
        policy = self.name_label.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        self.name_label.setSizePolicy(policy)
        self.schedule_label = ElidedCaptionLabel(parent=self)
        self.schedule_label.setObjectName("dailyRoutineSchedule")
        self.schedule_label.hide()
        text_layout = QVBoxLayout()
        text_layout.setSpacing(1)
        for label in (self.name_label, self.schedule_label):
            label.setMinimumWidth(1)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            text_layout.addWidget(label)
        self.status_label = Pill("", "neutral", self)
        self.status_label.hide()
        self.status_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 12, 6)
        layout.setSpacing(8)
        if task_id is None:
            self.calendar = Label(parent=self)
            self.calendar.setFixedWidth(24)
            self.calendar.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.calendar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(self.calendar)
            layout.addSpacing(24)
        else:
            self.drag_handle = _DragHandle(self, page)
            self.enabled_check = QCheckBox(self)
            self.enabled_check.setAccessibleName(page.tr("Include in this daily routine"))
            self.enabled_check.clicked.connect(lambda on: self.enabled_changed.emit(task_id, on))
            layout.addWidget(self.drag_handle)
            layout.addWidget(self.enabled_check)
        layout.addLayout(text_layout, 1)
        layout.addWidget(self.status_label, 0, Qt.AlignmentFlag.AlignVCenter)
        theme.changed.connect(self._refresh_style)
        self._refresh_style()

    def _refresh_style(self):
        if self.task_id is None:
            self.calendar.setPixmap(icon("calendar").pixmap(20, 20))
        tokens = theme.tokens()
        self.schedule_label.setStyleSheet(
            "QLabel#dailyRoutineSchedule {"
            f" font-size: 11px; font-weight: 400; color: {tokens['text_tertiary']}; }}"
            f"QLabel#dailyRoutineSchedule:disabled {{ color: {tokens['text_disabled']}; }}"
        )
        self.update()

    def paintEvent(self, event):
        fill = Qt.GlobalColor.transparent
        border = None
        if self.property("selected"):
            fill = theme.accent()
            fill.setAlphaF(0.12)
            border = theme.accent()
            border.setAlphaF(0.24)
        elif self.underMouse():
            fill = theme.color("control_hover")
        if self.hasFocus():
            border = theme.accent()
        if border is not None or self.underMouse():
            paint_rounded(self, QRectF(self.rect()), 10, fill, border)

    def set_item(self, item, entry, tr):
        enabled = item["enabled"]
        self.enabled_check.setChecked(enabled)
        self.name_label.setEnabled(enabled)
        self.schedule_label.setEnabled(enabled)

        self.schedule = entry.schedule_for(item)
        self.schedule_is_default = entry.schedule_is_default(self.schedule)
        text = (
            _format_weekdays(self.schedule["weekdays"], tr)
            if self.schedule["mode"] == SCHEDULE_MODE_WEEKLY
            else ""
        )
        self.schedule_label.setText(text)
        self.schedule_label.setVisible(bool(text))
        name = self.name_label.text()
        self.setToolTip(f"{name}\n{text}" if text else name)

    def set_selected(self, selected):
        if self.property("selected") != selected:
            self.setProperty("selected", selected)
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.picked.emit(self.task_id)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.picked.emit(self.task_id)
            event.accept()
        else:
            super().keyPressEvent(event)


class DailyRoutineTab(CustomTab):
    """Daily selection, settings and run controls."""

    ACTION_BAR_HEIGHT = 72
    icon = "calendar"

    def __init__(self):
        super().__init__()
        self.setObjectName("DailyRoutineTab")
        self.tr_name = self.tr("日常任务")
        self.rows = {}
        self.selected_task_id = None
        self.task_form = None
        self.routine_form = None
        self._drag_row = None
        self._drag_proxy = None
        self._drag_offset = None
        self._swap_targets = {}
        self._swaps = QParallelAnimationGroup(self)
        self._swaps.finished.connect(self._swap_targets.clear)
        self._was_active = False
        self._single_run = None
        self._info_closed = False
        self._disposed = False
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.vBoxLayout.setContentsMargins(20, 18, 20, 0)
        self.vBoxLayout.setSpacing(8)
        content = QHBoxLayout()
        content.setSpacing(16)
        list_pane = Card(self.view)
        list_pane.setMinimumWidth(220)
        list_pane.setMaximumWidth(304)
        list_layout = QVBoxLayout(list_pane)
        list_layout.setContentsMargins(8, 8, 8, 8)
        list_layout.setSpacing(2)
        self.routine_row = _RoutineRow(None, self.tr_name, self, list_pane)
        self.routine_row.picked.connect(self.select_task)
        list_layout.addWidget(self.routine_row)
        self.routine_separator = Separator(list_pane, spacing=8)
        list_layout.addWidget(self.routine_separator)
        self.list_scroll = self._scroll_area()
        self.list_contents = QWidget()
        self.list_contents.setObjectName("scrollContents")
        self.list_layout = QVBoxLayout(self.list_contents)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(2)
        self.list_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.list_layout.addStretch(1)
        self.list_scroll.setWidget(self.list_contents)
        list_layout.addWidget(self.list_scroll, 1)
        self.empty_label = Label(self.tr("No tasks available."), "secondary", word_wrap=True)
        list_layout.addWidget(self.empty_label)
        content.addWidget(list_pane, 1)

        self.detail = Card(self.view)
        detail_layout = QVBoxLayout(self.detail)
        detail_layout.setContentsMargins(24, 22, 24, 20)
        detail_layout.setSpacing(14)
        self.detail_title = Label("", "title", word_wrap=True)
        header_text = QVBoxLayout()
        header_text.setSpacing(6)
        header_text.addWidget(self.detail_title)
        self.detail_description = Label("", "secondary", word_wrap=True)
        header_text.addWidget(self.detail_description)
        self.run_button = Button(
            QCoreApplication.translate("TasksPage", "Run task"), icon="play", variant="secondary"
        )
        self.run_button.clicked.connect(self._start_item)
        header = QHBoxLayout()
        header.setSpacing(16)
        header.addLayout(header_text, 1)
        header.addWidget(self.run_button, 0, Qt.AlignmentFlag.AlignVCenter)
        detail_layout.addLayout(header)

        self.tabs = PageTabStrip()
        self.tabs.add_tab(
            "settings", QCoreApplication.translate("TasksPage", "Settings"), icon="gear"
        )
        self.tabs.add_tab("schedule", self.tr("执行计划"), icon="calendar")
        self.tabs.add_tab("info", QCoreApplication.translate("TaskTab", "Info"), icon="file")
        self.tabs.current_changed.connect(self._show_detail)
        self.reset_button = Button(
            QCoreApplication.translate("ConfigCard", "Reset Config"),
            icon="reset",
            variant="subtle",
            size="small",
        )
        self.reset_button.clicked.connect(self.reset_config)
        self.close_info_button = Button(icon="x", variant="subtle", size="small")
        self.close_info_button.setAccessibleName(self.tr("Close"))
        self.close_info_button.setToolTip(self.tr("Close"))
        self.close_info_button.clicked.connect(self._close_info)
        for button in (self.reset_button, self.close_info_button):
            self.tabs.layout().addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        detail_layout.addWidget(self.tabs)
        self.pages = QStackedWidget()
        self.task_scroll = self._scroll_area()
        self.routine_scroll = self._scroll_area()
        self.task_schedule_scroll = self._scroll_area()
        self.task_schedule_panel = _TaskSchedulePanel(self.tr)
        self.task_schedule_panel.schedule_changed.connect(self._set_schedule)
        self.task_schedule_scroll.setWidget(self.task_schedule_panel)
        self.schedule_overview = QWidget()
        overview_layout = QVBoxLayout(self.schedule_overview)
        overview_layout.setContentsMargins(0, 0, 0, 0)
        overview_layout.setSpacing(8)
        self.schedule_table = _detail_table([self.tr("任务"), self.tr("执行计划")])
        self.schedule_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.schedule_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.schedule_table.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.schedule_table.cellClicked.connect(self._on_schedule_overview_activated)
        self.schedule_table.cellActivated.connect(self._on_schedule_overview_activated)
        overview_layout.addWidget(self.schedule_table, 1)
        overview_layout.addWidget(
            Label(self.tr("点击任务行可跳转编辑其执行计划"), "secondary", word_wrap=True)
        )
        self.info_table = _detail_table(
            [QCoreApplication.translate("TaskTab", text) for text in ("Info", "Value")]
        )
        self.info_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.pages.addWidget(self.task_scroll)
        self.pages.addWidget(self.routine_scroll)
        self.pages.addWidget(self.task_schedule_scroll)
        self.pages.addWidget(self.schedule_overview)
        self.pages.addWidget(self.info_table)
        detail_layout.addWidget(self.pages, 1)
        content.addWidget(self.detail, 2)
        self.vBoxLayout.addLayout(content, 1)

        self.action_bar = QWidget(self.view)
        self.action_bar.setFixedHeight(self.ACTION_BAR_HEIGHT)
        action_layout = QHBoxLayout(self.action_bar)
        action_layout.setContentsMargins(0, 12, 0, 12)
        self.select_all_check = QCheckBox(self.tr("全选"))
        self.select_all_check.clicked.connect(self._set_all_selected)
        action_layout.addWidget(self.select_all_check)
        action_layout.addStretch(1)
        self.status_label = Label("", "secondary")
        action_layout.addWidget(self.status_label)
        self.pause_button, self.stop_button, self.start_button = add_task_actions(
            action_layout,
            pause_text=self.tr("Pause"),
            stop_text=self.tr("Stop"),
            start_text=self.tr("Start"),
        )
        self.pause_button.clicked.connect(self._pause)
        self.stop_button.clicked.connect(self._stop)
        self.start_button.clicked.connect(self._start)
        self.vBoxLayout.addWidget(self.action_bar)

        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._tick)
        communicate.task.connect(self._on_task_event)
        communicate.task_list_updated.connect(self.refresh_tasks)
        theme.changed.connect(self._fill_schedule_overview)
        self._ready = True
        self.refresh_tasks()
        self.timer.start()

    @staticmethod
    def _scroll_area():
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return scroll

    @property
    def name(self):  # type: ignore
        return self.tr_name

    @property
    def executor(self):
        return getattr(self, "_executor", None)

    @executor.setter
    def executor(self, value):
        # CustomTab sets this before our widgets exist; the host injects it later.
        self._executor = value
        if getattr(self, "_ready", False):
            self.refresh_tasks()
        else:
            self.task = None

    def _set_tab_silently(self, key):
        with QSignalBlocker(self.tabs):
            self.tabs.set_current(key)

    def refresh_tasks(self):
        if self._disposed:
            return
        self._cancel_drag()
        task = self.get_task(DailyRoutineTask) if self.executor is not None else None
        if task is not self.task:
            self.task = task
            self._was_active = False
            self._single_run = None
            self._info_closed = False
            self._set_tab_silently("settings")
        for row in self.rows.values():
            self.list_layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows.clear()
        self.routine_row.setVisible(task is not None)
        items = task.normalize_items() if task is not None else []
        for item in items:
            task_id = item["id"]
            child = task.task_for_id(task_id)
            if child is None:
                continue
            row = _RoutineRow(task_id, self.tr(child.name), self, self.list_contents)
            row.picked.connect(self.select_task)
            row.enabled_changed.connect(self._set_enabled)
            self.rows[task_id] = row
            self.list_layout.insertWidget(self.list_layout.count() - 1, row)
        self.empty_label.setVisible(not self.rows)
        self.routine_separator.setVisible(bool(self.rows))
        self.select_all_check.setEnabled(bool(self.rows))
        if self.selected_task_id is not None and self.selected_task_id not in self.rows:
            self.selected_task_id = None
            self._set_tab_silently("settings")
        self._bind_routine_form()
        self._update_selection()
        self._sync_routine_items(items)

    @staticmethod
    def _replace_form(scroll, form):
        previous = scroll.takeWidget()
        if previous is not None:
            previous.deleteLater()
        if form is not None:
            scroll.setWidget(form)

    def _bind_routine_form(self):
        routine = self.task
        self.routine_form = (
            _config_form(routine, routine.config, routine) if routine is not None else None
        )
        self._replace_form(
            self.routine_scroll,
            self.routine_form or Label(self.tr("No tasks available."), "secondary"),
        )

    def select_task(self, task_id, *, follow_running=True):
        self.detail.setUpdatesEnabled(False)
        try:
            row = self.rows.get(task_id)
            self.selected_task_id = row.task_id if row is not None else None
            self._update_selection()
            if row is not None:
                self.task_schedule_panel.set_schedule(row.schedule)
            task = self.task
            if follow_running and task is not None and task.enabled and task.running:
                show_info = (
                    not self._info_closed if row is None else row.task_id == task.current_task_key
                )
                if show_info:
                    self._set_tab_silently("info")
            self._show_detail()
        finally:
            self.detail.setUpdatesEnabled(True)

    def _update_selection(self):
        self.routine_row.set_selected(self.task is not None and self.selected_task_id is None)
        for key, row in self.rows.items():
            row.set_selected(key == self.selected_task_id)
        self._bind_task_form()

    def _bind_task_form(self):
        routine = self.task
        task_id = self.selected_task_id
        child = routine.task_for_id(task_id) if task_id is not None else None
        self.task_form = None
        if child is not None:
            schema = routine.daily_task_schema(task_id, child)
            config = routine.daily_task_config(task_id, child, schema)
            self.task_form = _config_form(child, config, schema)
        self._replace_form(self.task_scroll, self.task_form)

    def _show_detail(self):
        task_id = self.selected_task_id
        routine = self.task
        row = self.rows.get(task_id)
        selected = routine if row is None else routine.task_for_id(task_id)
        self.detail_title.setText(self.tr_name if row is None else row.name_label.text())
        info = dict(selected.info) if selected is not None else {}
        if row is None:
            has_info = (
                selected is not None and (selected.enabled or bool(info)) and not self._info_closed
            )
        else:
            single_run = self._single_run
            is_single_target = single_run is not None and single_run.task_id == task_id
            if is_single_target and not single_run.started:
                info = {}
            has_info = bool(info) or is_single_target or task_id == routine.current_task_key
        description = getattr(selected, "description", "")
        self.detail_description.setText(self.tr(description) if description else "")
        self.detail_description.setVisible(bool(description))
        self.run_button.setVisible(row is not None and selected is not None)
        self.run_button.setEnabled(row is not None and self._can_start_item(selected))
        self._show_detail_page(row, info, has_info)

    def _show_detail_page(self, row, info, has_info):
        self.tabs.item("schedule").setVisible(bool(self.rows))
        self.tabs.item("info").setVisible(has_info)
        current = self.tabs.current_key()
        if self.tabs.item(current).isHidden():
            current = "settings"
            self._set_tab_silently(current)
        if current == "info":
            self._fill_info(info)
            page = self.info_table
            show_reset = False
        elif current == "schedule":
            page = self.schedule_overview if row is None else self.task_schedule_scroll
            show_reset = row is not None and not row.schedule_is_default
        else:
            page = self.routine_scroll if row is None else self.task_scroll
            form = self.routine_form if row is None else self.task_form
            show_reset = form is not None and not form.is_empty
        self.pages.setCurrentWidget(page)
        self.reset_button.setVisible(show_reset)
        self.close_info_button.setVisible(row is None and current == "info")

    def reset_config(self):
        if self.task is None:
            return
        page = self.pages.currentWidget()
        if page is self.routine_scroll:
            # Resetting the routine also restores task order and selection.
            self.task.config.reset_to_default()
            self.refresh_tasks()
        elif page is self.task_scroll and self.task_form is not None:
            self.task_form.reset_clicked()
        elif page is self.task_schedule_scroll:
            self._sync_routine_items(self.task.reset_item_schedule(self.selected_task_id))

    def _sync_routine_items(self, items):
        entries = self.task.entries_by_id() if self.task is not None else {}
        visible = {key: entries[key] for key in self.rows if key in entries}
        visible_items = [item for item in items if item["id"] in visible]
        for item in visible_items:
            task_id = item["id"]
            row = self.rows[task_id]
            row.set_item(item, visible[task_id], self.tr)
            if task_id == self.selected_task_id:
                self.task_schedule_panel.set_schedule(row.schedule)

        complete = selection_is_complete(visible_items, visible)
        self.select_all_check.setChecked(complete)
        self.select_all_check.setText(self.tr("取消全选") if complete else self.tr("全选"))
        self._fill_schedule_overview()
        self._refresh_state()

    def _set_schedule(self, mode, weekdays):
        if self.selected_task_id is not None:
            items = self.task.set_item_schedule(self.selected_task_id, mode=mode, weekdays=weekdays)
            self._sync_routine_items(items)

    def _on_schedule_overview_activated(self, row, _column):
        task_id = self.schedule_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self.select_task(task_id, follow_running=False)

    def _fill_schedule_overview(self):
        self.schedule_table.setRowCount(len(self.rows))
        muted = theme.color("text_tertiary")
        for row_index, (task_id, row) in enumerate(self.rows.items()):
            enabled = row.enabled_check.isChecked()
            display_name = row.name_label.text()
            if not enabled:
                display_name += f" ({self.tr('未启用')})"
            summary = row.schedule_label.text() or self.tr("每天")
            for column, text in enumerate((display_name, summary)):
                cell = _set_cell(self.schedule_table, row_index, column, text)
                if column == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, task_id)
                cell.setData(Qt.ItemDataRole.ForegroundRole, None if enabled else muted)

    def _set_enabled(self, task_id, enabled):
        if self.task is not None:
            self._sync_routine_items(self.task.set_item_enabled(task_id, enabled))

    def _set_all_selected(self, selected):
        if self.task is not None:
            self._sync_routine_items(self.task.set_all_available_items_selected(selected))

    def _ordered_rows(self):
        return [self.list_layout.itemAt(i).widget() for i in range(self.list_layout.count() - 1)]

    def start_drag(self, task_id, press_position):
        row = self.rows.get(task_id)
        if row is None or self._drag_row is not None or self._disposed:
            return False
        self._settle_swaps()
        self._drag_row = row
        self._drag_offset = row.mapFromGlobal(press_position.toPoint()).y()
        proxy = QLabel(self.list_scroll.viewport())
        proxy.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        proxy.setPixmap(row.grab())
        proxy.resize(row.size())
        effect = QGraphicsOpacityEffect(proxy)
        effect.setOpacity(0.7)
        proxy.setGraphicsEffect(effect)
        self._drag_proxy = proxy
        effect = QGraphicsOpacityEffect(row)
        effect.setOpacity(0)
        row.setGraphicsEffect(effect)
        return True

    def move_drag(self, task_id, global_position):
        row = self._drag_row
        if row is None or row.task_id != task_id:
            return
        point = global_position.toPoint()
        local_y = self.list_contents.mapFromGlobal(point).y()
        self.list_scroll.ensureVisible(0, local_y, 0, 28)
        viewport = self.list_scroll.viewport()
        proxy = self._drag_proxy
        top = viewport.mapFromGlobal(point).y() - self._drag_offset
        proxy.move(row.x(), max(-proxy.height(), min(top, viewport.height())))
        proxy.raise_()
        proxy.show()

        center = self.list_contents.mapFromGlobal(point).y() - self._drag_offset + row.height() // 2
        ordered = self._ordered_rows()
        others = [candidate for candidate in ordered if candidate is not row]
        index = next(
            (
                i
                for i, candidate in enumerate(others)
                if center
                < self._swap_targets.get(candidate, candidate.pos()).y() + candidate.height() // 2
            ),
            len(others),
        )
        if ordered.index(row) != index:
            self._animate_swap(row, index, ordered)

    def _animate_swap(self, row, index, ordered):
        previous_positions = {widget: widget.pos() for widget in ordered}
        self._swaps.stop()
        self._swaps.clear()
        self._swap_targets.clear()
        self.list_layout.removeWidget(row)
        self.list_layout.insertWidget(index, row)
        self.list_layout.activate()
        for sibling in ordered:
            start = previous_positions[sibling]
            target = sibling.pos()
            if sibling is row or start == target:
                continue
            self._swap_targets[sibling] = target
            animation = QPropertyAnimation(sibling, b"pos")
            animation.setDuration(200)
            animation.setEasingCurve(QEasingCurve.Type.OutQuad)
            animation.setStartValue(start)
            animation.setEndValue(target)
            self._swaps.addAnimation(animation)
            sibling.move(start)
        if self._swap_targets:
            self._swaps.start()

    def _settle_swaps(self):
        self._swaps.stop()
        for row, target in self._swap_targets.items():
            row.move(target)
        self._swap_targets.clear()
        self._swaps.clear()

    def finish_drag(self, *, commit=True):
        row = self._drag_row
        if row is None:
            return
        self._drag_row = None
        self._drag_offset = None
        self._drag_proxy.hide()
        self._drag_proxy.deleteLater()
        self._drag_proxy = None
        row.drag_handle.reset_press()
        row.setGraphicsEffect(None)
        ordered_ids = [widget.task_id for widget in self._ordered_rows()]
        if ordered_ids == list(self.rows):
            return
        if commit and self.task is not None:
            items = self.task.set_available_item_order(ordered_ids)
            saved_order = [item["id"] for item in items if item["id"] in self.rows]
            if saved_order == ordered_ids:
                self.rows = {task_id: self.rows[task_id] for task_id in saved_order}
                self._fill_schedule_overview()
            else:
                self.refresh_tasks()
        else:
            self._settle_swaps()
            for index, widget in enumerate(self.rows.values()):
                self.list_layout.removeWidget(widget)
                self.list_layout.insertWidget(index, widget)
            self.list_layout.activate()

    def _cancel_drag(self):
        self.finish_drag(commit=False)
        self._settle_swaps()

    def _has_pending_run(self):
        return self._single_run is not None or (
            self.task is not None and self.task.has_pending_items
        )

    def _routine_is_active(self):
        # The controller drops pending entries just before it enables the tasks.
        if self._has_pending_run():
            controller = getattr(getattr(og, "app", None), "start_controller", None)
            if getattr(controller, "starting", False) is True:
                return True
        return _task_is_active(self.task)

    def _can_start_item(self, child):
        return child is not None and not self._routine_is_active() and not _task_is_active(child)

    def _start_item(self):
        task_id = self.selected_task_id
        if task_id is None or self.task is None:
            return
        child = self.task.task_for_id(task_id)
        if not self._can_start_item(child):
            return
        self._start(task_id=task_id)
        if self._single_run is not None and self.selected_task_id == task_id:
            self.tabs.set_current("info")

    def _start(self, *, task_id=None):
        task = self.task
        if task is None:
            return
        if not self._routine_is_active():
            self._clear_single_run()
            if task_id is not None:
                self._single_run = task.request_single_task(task_id)
        elif task_id is not None or not (task.enabled and task.paused):
            return
        try:
            start_task(task, self)
        finally:
            self._refresh_state()

    def _clear_single_run(self):
        if self._single_run is not None and self.task.single_task_request is self._single_run:
            self.task.single_task_request = None
        self._single_run = None

    def _stop(self):
        if self.task is not None:
            if self._single_run is not None:
                self._single_run.cancelled = True
            stop_task(self.task)
            self._refresh_state()

    def _pause(self):
        if self.task is not None:
            self.task.pause()
            self._refresh_state()

    def _refresh_state(self):
        task = self.task
        active = self._routine_is_active()
        enabled = task is not None and task.enabled
        if not active:
            self._clear_single_run()
            if task is not None:
                task.clear_unfinished_statuses()
        elif (
            task is not None
            and self._single_run is None
            and not self._was_active
            and not task.running
            and not task.has_pending_items
        ):
            task.queue_batch_status()
        if enabled and not self._was_active:
            self._info_closed = False
            if self._single_run is None:
                self.selected_task_id = None
                self._update_selection()
                self._set_tab_silently("info")
        elif not enabled and self._was_active:
            self._bind_task_form()
            if self.routine_form is not None:
                self.routine_form.update_config()
        self._was_active = enabled
        self._refresh_controls(task, active)
        self._refresh_row_statuses(task)
        self._show_detail()

    def _refresh_controls(self, task, active):
        running = active and task.enabled and task.running
        paused = active and task.enabled and task.paused
        self.start_button.setVisible(not active or paused)
        self.start_button.setText(self.tr("Resume") if paused else self.tr("Start"))
        self.start_button.setEnabled(
            paused or any(row.enabled_check.isChecked() for row in self.rows.values())
        )
        self.stop_button.setVisible(active)
        self.pause_button.setVisible(running and not paused)
        if paused:
            state = self.tr("Paused")
        elif running:
            state = self.tr("Running")
        elif active:
            state = self.tr("Queued")
        else:
            state = ""
        self.status_label.setText(state)

    def _refresh_row_statuses(self, task):
        statuses = task.task_status if task is not None else {}
        labels = {
            "pending": (self.tr("Pending"), "neutral"),
            "running": (self.tr("Running"), "success"),
            "success": (self.tr("Succeeded"), "success"),
            "failed": (self.tr("Failed"), "danger"),
            "failed_no_retry": (self.tr("Failed"), "danger"),
            "skipped": (self.tr("Skipped"), "neutral"),
        }
        for task_id, row in self.rows.items():
            text, tone = labels.get(statuses.get(task_id), ("", "neutral"))
            row.status_label.setText(text)
            row.status_label.set_tone(tone)
            row.status_label.setVisible(bool(text))

    def _fill_info(self, info):
        self.info_table.setRowCount(len(info))
        for row, (key, value) in enumerate(info.items()):
            _set_cell(self.info_table, row, 0, self.tr(key))
            _set_cell(self.info_table, row, 1, self.tr(value_to_string(value)))

    def _close_info(self):
        self._info_closed = True
        self.tabs.set_current("settings")

    def _on_task_event(self, task=None):
        if not self._disposed and (task is None or task is self.task):
            self._refresh_state()

    def _tick(self):
        if not self._disposed and (self.isVisible() or self._has_pending_run()):
            self._refresh_state()

    def showEvent(self, event):
        super().showEvent(event)
        if getattr(self, "_ready", False) and not self._disposed:
            if event.spontaneous():
                self._refresh_state()
            else:
                self.refresh_tasks()

    def hideEvent(self, event):
        self._cancel_drag()
        super().hideEvent(event)

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._cancel_drag()
        self.timer.stop()
        communicate.task.disconnect(self._on_task_event)
        communicate.task_list_updated.disconnect(self.refresh_tasks)
        theme.changed.disconnect(self._fill_schedule_overview)
