"""
NOVA Live Chat Control Panel
Chat-first PyQt6 UI with live thought/action stream, minimize control, and settings.
"""
from __future__ import annotations

import sys


class ConversationInput:
    def __init__(self, submit_callback):
        from PyQt6.QtWidgets import QPlainTextEdit

        class _Input(QPlainTextEdit):
            def keyPressEvent(inner_self, event):
                from PyQt6.QtCore import Qt

                if (
                    event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                    and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                ):
                    submit_callback()
                    return
                super().keyPressEvent(event)

        self.widget = _Input()
        self.widget.setPlaceholderText("Tell NOVA what to do...")
        self.widget.setFixedHeight(92)

    def text(self) -> str:
        return self.widget.toPlainText()

    def clear(self) -> None:
        self.widget.clear()


class NovaOverlay:
    def __init__(self, controller=None):
        self.controller = controller
        self._app = None
        self._window = None
        self._stop_callback = None

    def set_stop_callback(self, callback):
        self._stop_callback = callback

    def start(self, initial_goal: str = ""):
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication(sys.argv)
        self._app = app
        self._window = _NovaWindow(self.controller, self._stop_callback)
        app.aboutToQuit.connect(self._shutdown)
        self._window.show()
        if initial_goal:
            self._window.send_message(initial_goal)
        app.exec()

    def _shutdown(self):
        if self.controller:
            self.controller.shutdown()


class _NovaWindow:
    def __init__(self, controller, stop_callback=None):
        from PyQt6.QtCore import Qt, QTimer
        from PyQt6.QtGui import QFont
        from PyQt6.QtWidgets import (
            QCheckBox,
            QFrame,
            QGridLayout,
            QGroupBox,
            QHBoxLayout,
            QLabel,
            QListWidget,
            QListWidgetItem,
            QPushButton,
            QSplitter,
            QVBoxLayout,
            QWidget,
        )

        self.controller = controller
        self.stop_callback = stop_callback
        self._QListWidgetItem = QListWidgetItem
        self._message_ids: list[str] = []
        self._task_ids: list[str] = []
        self._tool_event_ids: list[str] = []
        self._updating_settings = False

        self._win = QWidget()
        self._win.setWindowTitle("NOVA")
        self._win.resize(1280, 820)
        self._win.setMinimumSize(1040, 700)

        self._win.setStyleSheet("""
            QWidget {
                background: #09111f;
                color: #edf2ff;
                font-family: "DejaVu Sans";
                font-size: 12px;
            }
            QWidget#shell {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0b1324, stop:1 #111d35);
                border: 1px solid #253a63;
                border-radius: 18px;
            }
            QGroupBox {
                border: 1px solid #213559;
                border-radius: 14px;
                margin-top: 12px;
                padding-top: 16px;
                font-weight: bold;
                background: rgba(12, 22, 38, 0.88);
            }
            QListWidget, QPlainTextEdit {
                background: #0d1729;
                border: 1px solid #203152;
                border-radius: 14px;
                padding: 8px;
            }
            QPushButton {
                background: #1d4ed8;
                border: none;
                border-radius: 10px;
                padding: 10px 14px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: #2563eb;
            }
            QPushButton#ghost_btn {
                background: #16243d;
                border: 1px solid #28406b;
            }
            QPushButton#stop_btn {
                background: #c92a2a;
            }
            QPushButton#stop_btn:hover {
                background: #e03131;
            }
            QLabel#muted {
                color: #8ea0c2;
            }
            QLabel#hero {
                color: #9fd0ff;
                font-weight: bold;
            }
            QLabel#panel_value {
                color: #dbeafe;
                font-weight: bold;
            }
        """)

        outer = QVBoxLayout(self._win)
        outer.setContentsMargins(12, 12, 12, 12)
        shell = QFrame()
        shell.setObjectName("shell")
        outer.addWidget(shell)

        root = QVBoxLayout(shell)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(14)

        header = QHBoxLayout()
        title_block = QVBoxLayout()
        title = QLabel("NOVA")
        title.setFont(QFont("DejaVu Sans Mono", 20, QFont.Weight.Bold))
        subtitle = QLabel("Live autonomous desktop agent")
        subtitle.setObjectName("muted")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        header.addLayout(title_block)
        header.addStretch()

        self.live_badge = QLabel("Ready")
        self.live_badge.setObjectName("hero")
        header.addWidget(self.live_badge)

        self.min_btn = QPushButton("Minimize")
        self.min_btn.setObjectName("ghost_btn")
        self.min_btn.clicked.connect(self._win.showMinimized)
        header.addWidget(self.min_btn)
        root.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(12)

        cockpit = QGroupBox("Live Cockpit")
        cockpit_layout = QGridLayout(cockpit)
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("panel_value")
        self.cost_label = QLabel("$0.0000")
        self.cost_label.setObjectName("panel_value")
        self.step_label = QLabel("")
        self.step_label.setWordWrap(True)
        self.step_label.setObjectName("panel_value")
        self.thinking_label = QLabel("")
        self.thinking_label.setWordWrap(True)
        self.thinking_label.setObjectName("panel_value")
        self.browser_label = QLabel("")
        self.browser_label.setWordWrap(True)
        self.browser_label.setObjectName("panel_value")
        self.policy_label = QLabel("")
        self.policy_label.setWordWrap(True)
        self.policy_label.setObjectName("panel_value")
        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setObjectName("panel_value")
        cockpit_layout.addWidget(QLabel("Status"), 0, 0)
        cockpit_layout.addWidget(self.status_label, 0, 1)
        cockpit_layout.addWidget(QLabel("Cost"), 1, 0)
        cockpit_layout.addWidget(self.cost_label, 1, 1)
        cockpit_layout.addWidget(QLabel("Doing"), 2, 0)
        cockpit_layout.addWidget(self.step_label, 2, 1)
        cockpit_layout.addWidget(QLabel("Thinking"), 3, 0)
        cockpit_layout.addWidget(self.thinking_label, 3, 1)
        cockpit_layout.addWidget(QLabel("Browser"), 4, 0)
        cockpit_layout.addWidget(self.browser_label, 4, 1)
        cockpit_layout.addWidget(QLabel("Policy"), 5, 0)
        cockpit_layout.addWidget(self.policy_label, 5, 1)
        cockpit_layout.addWidget(QLabel("Result"), 6, 0)
        cockpit_layout.addWidget(self.result_label, 6, 1)
        left_layout.addWidget(cockpit)

        chat_group = QGroupBox("Conversation")
        chat_layout = QVBoxLayout(chat_group)
        self.chat_list = QListWidget()
        chat_layout.addWidget(self.chat_list)
        left_layout.addWidget(chat_group, stretch=5)

        composer_box = QGroupBox("Message")
        composer_layout = QVBoxLayout(composer_box)
        self.input = ConversationInput(self._handle_send)
        composer_layout.addWidget(self.input.widget)
        composer_actions = QHBoxLayout()
        self.send_btn = QPushButton("Send")
        self.send_btn.clicked.connect(self._handle_send)
        composer_actions.addWidget(self.send_btn)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("stop_btn")
        self.stop_btn.clicked.connect(self._handle_stop)
        composer_actions.addWidget(self.stop_btn)
        composer_actions.addStretch()
        composer_layout.addLayout(composer_actions)
        left_layout.addWidget(composer_box)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        self.task_list = QListWidget()
        task_group = QGroupBox("Task Queue")
        task_layout = QVBoxLayout(task_group)
        task_layout.addWidget(self.task_list)
        right_layout.addWidget(task_group, stretch=2)

        self.log_list = QListWidget()
        log_group = QGroupBox("Live Actions")
        log_layout = QVBoxLayout(log_group)
        log_layout.addWidget(self.log_list)
        right_layout.addWidget(log_group, stretch=3)

        diagnostics = QGroupBox("Diagnostics")
        diagnostics_layout = QGridLayout(diagnostics)
        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setObjectName("muted")
        self.health_label = QLabel("")
        self.health_label.setWordWrap(True)
        self.health_label.setObjectName("muted")
        diagnostics_layout.addWidget(QLabel("Last Error"), 0, 0)
        diagnostics_layout.addWidget(self.error_label, 0, 1)
        diagnostics_layout.addWidget(QLabel("Health"), 1, 0)
        diagnostics_layout.addWidget(self.health_label, 1, 1)
        right_layout.addWidget(diagnostics)

        settings_group = QGroupBox("Settings")
        settings_layout = QVBoxLayout(settings_group)
        self.voice_input_toggle = QCheckBox("Voice Input")
        self.voice_output_toggle = QCheckBox("Voice Output")
        self.wake_word_toggle = QCheckBox("Wake Word")
        self.vision_toggle = QCheckBox("Vision")
        self.browser_headless_toggle = QCheckBox("Browser Headless")
        self.always_on_top_toggle = QCheckBox("Always On Top")
        self.autonomy_label = QLabel("")
        self.autonomy_label.setObjectName("muted")

        for toggle, key in [
            (self.voice_input_toggle, "voice_input_enabled"),
            (self.voice_output_toggle, "voice_output_enabled"),
            (self.wake_word_toggle, "wake_word_enabled"),
            (self.vision_toggle, "vision_enabled"),
            (self.browser_headless_toggle, "browser_headless"),
            (self.always_on_top_toggle, "always_on_top"),
        ]:
            toggle.toggled.connect(lambda value, k=key: self._handle_setting_change(k, value))
            settings_layout.addWidget(toggle)

        settings_layout.addWidget(self.autonomy_label)
        right_layout.addWidget(settings_group, stretch=2)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        self._timer = QTimer(self._win)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(220)

    def show(self):
        self._win.show()

    def refresh(self):
        if not self.controller:
            return
        snapshot = self.controller.snapshot()
        status = snapshot.get("status", "Ready")
        self.status_label.setText(status)
        self.live_badge.setText(status)
        self.cost_label.setText(snapshot.get("cost_status", "$0.0000"))
        self.step_label.setText(snapshot.get("current_step", "Waiting for work..."))
        self.thinking_label.setText(snapshot.get("current_thinking", ""))
        self.error_label.setText(snapshot.get("last_error", ""))
        browser_line = (
            f"{snapshot.get('active_browser', snapshot.get('default_browser', 'chromium'))} | "
            f"{snapshot.get('browser_mode', 'idle')} | {snapshot.get('browser_progress', 'idle')}"
        )
        if snapshot.get("browser_preflight"):
            browser_line += f"\n{snapshot.get('browser_preflight', '')}"
        self.browser_label.setText(browser_line)
        answer_flags = snapshot.get("answer_source", "pending")
        if snapshot.get("headless_used"):
            answer_flags += " | headless"
        if snapshot.get("web_verification_used"):
            answer_flags += " | verified"
        self.policy_label.setText(f"{snapshot.get('task_policy', 'waiting')}\n{answer_flags}")
        last_result = snapshot.get("last_result", {}) or {}
        if last_result.get("summary"):
            prefix = ""
            if last_result.get("task_policy"):
                prefix += f"{last_result.get('task_policy')} | "
            if last_result.get("answer_source"):
                prefix += f"{last_result.get('answer_source')} | "
            if last_result.get("active_browser"):
                prefix += f"{last_result.get('active_browser')} | "
            if last_result.get("browser_preflight"):
                prefix += f"{last_result.get('browser_preflight')} | "
            self.result_label.setText(f"{last_result.get('state', 'done')} | {prefix}{last_result.get('summary', '')[:220]}")
        else:
            self.result_label.setText("")
        self._refresh_messages(snapshot.get("messages", []))
        self._refresh_tasks(snapshot.get("tasks", []))
        self._refresh_tool_events(snapshot.get("tool_events", []))
        self._refresh_settings(snapshot.get("settings", {}))
        self._refresh_health(snapshot.get("health", {}))

    def _refresh_messages(self, messages):
        message_ids = [m["id"] for m in messages]
        if message_ids == self._message_ids:
            return
        self._message_ids = message_ids
        self.chat_list.clear()
        for message in messages[-120:]:
            role = "You" if message["role"] == "user" else "NOVA"
            badge = {
                "done": "done",
                "failed": "failed",
                "cancelled": "cancelled",
                "streaming": "thinking",
            }.get(message.get("status", "done"), message.get("status", "done"))
            text = f"{role}  [{badge}]  {message['timestamp'][11:19]}\n{message['content']}"
            self.chat_list.addItem(self._QListWidgetItem(text))
        self.chat_list.scrollToBottom()

    def _refresh_tasks(self, tasks):
        task_ids = [task["task_id"] + task["state"] + task.get("summary", "") for task in tasks]
        if task_ids == self._task_ids:
            return
        self._task_ids = task_ids
        self.task_list.clear()
        for task in tasks[-30:]:
            line = f"{task['task_id']}  [{task['state']}]  {task['mode']}\n{task['goal']}"
            if task.get("summary"):
                line += f"\n{task['summary']}"
            self.task_list.addItem(self._QListWidgetItem(line))

    def _refresh_tool_events(self, events):
        ids = [f"{event['timestamp']}{event['tool']}{event['function']}{event.get('message','')}" for event in events]
        if ids == self._tool_event_ids:
            return
        self._tool_event_ids = ids
        self.log_list.clear()
        for event in events[-80:]:
            status = "..." if event["success"] is None else ("ok" if event["success"] else "fail")
            line = f"{event['timestamp'][11:19]}  {event['tool']}.{event['function']}  [{status}]"
            if event.get("message"):
                line += f"\n{event['message']}"
            if event.get("output_preview"):
                line += f"\n{event['output_preview']}"
            if event.get("error"):
                line += f"\nerror: {event['error']}"
            self.log_list.addItem(self._QListWidgetItem(line))
        self.log_list.scrollToBottom()

    def _refresh_settings(self, settings):
        self._updating_settings = True
        try:
            self.voice_input_toggle.setChecked(settings.get("voice_input_enabled", False))
            self.voice_output_toggle.setChecked(settings.get("voice_output_enabled", False))
            self.wake_word_toggle.setChecked(settings.get("wake_word_enabled", False))
            self.vision_toggle.setChecked(settings.get("vision_enabled", False))
            self.browser_headless_toggle.setChecked(settings.get("browser_headless", False))
            self.always_on_top_toggle.setChecked(settings.get("always_on_top", True))
            self.autonomy_label.setText(
                f"Autonomy: {settings.get('autonomy_mode', 'unknown')} | Cost cap: ${settings.get('session_cost_limit_usd', 0):.2f}"
            )
            self._apply_window_flags(settings.get("always_on_top", True))
        finally:
            self._updating_settings = False

    def _refresh_health(self, health):
        if not health:
            self.health_label.setText("Health check pending...")
            return
        parts = [f"{k}:{'ok' if v else 'skip' if v is None else 'fail'}" for k, v in health.items()]
        self.health_label.setText("  ".join(parts))

    def _apply_window_flags(self, always_on_top: bool):
        from PyQt6.QtCore import Qt

        flags = self._win.windowFlags()
        has_flag = bool(flags & Qt.WindowType.WindowStaysOnTopHint)
        if always_on_top and not has_flag:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        elif not always_on_top and has_flag:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        else:
            return
        self._win.setWindowFlags(flags)
        self._win.show()

    def _handle_send(self):
        text = self.input.text().strip()
        if not text or not self.controller:
            return
        self.send_message(text)

    def send_message(self, text: str):
        self.input.widget.setPlainText(text)
        text = self.input.text().strip()
        if not text:
            return
        self.controller.submit_message(text)
        self.input.clear()

    def _handle_stop(self):
        if self.stop_callback:
            self.stop_callback()
            return
        if self.controller:
            self.controller.stop_active_task()

    def _handle_setting_change(self, key: str, value: bool):
        if self._updating_settings or not self.controller:
            return
        self.controller.update_setting(key, value)


class DummyOverlay:
    def start(self, *args, **kwargs):
        pass

    def update_status(self, s):
        pass

    def update_step(self, c, t, d):
        pass

    def update_thinking(self, t):
        pass

    def update_cost(self, c):
        pass

    def update_goal(self, g):
        pass

    def add_log(self, tool, fn, reason=""):
        pass

    def set_stop_callback(self, cb):
        pass

    def hide(self):
        pass
