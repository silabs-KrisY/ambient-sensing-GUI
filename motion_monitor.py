#!/usr/bin/env python3
"""Cross-platform Qt serial movement-score monitor."""

from __future__ import annotations

import math
import queue
import sys
import threading
import time
from collections import deque
from typing import Deque, Dict, Optional, Tuple

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError as exc:
    raise SystemExit(
        "PySide6 is required. Install dependencies with:\n"
        "  python -m pip install -r requirements.txt"
    ) from exc

from monitor_core import BulbController, parse_source_score


class SerialReader(threading.Thread):
    """Read serial lines in a background thread."""

    def __init__(
        self,
        port: str,
        baudrate: int,
        messages: "queue.Queue[Tuple[str, str]]",
    ) -> None:
        super().__init__(daemon=True)
        self.port = port
        self.baudrate = baudrate
        self.messages = messages
        self.stop_event = threading.Event()
        self.commands: "queue.Queue[str]" = queue.Queue()

    def send_command(self, command: str) -> None:
        self.commands.put(command)

    def stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:
        connection = None
        try:
            connection = serial.Serial(self.port, self.baudrate, timeout=0.2)
            self.messages.put(("connected", self.port))
            while not self.stop_event.is_set():
                try:
                    command = self.commands.get_nowait()
                    connection.write((command + "\r\n").encode("utf-8"))
                except queue.Empty:
                    pass
                raw_line = connection.readline()
                if raw_line:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if line:
                        self.messages.put(("line", line))
        except Exception as exc:  # PySerial errors vary by operating system.
            self.messages.put(("error", str(exc)))
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
            self.messages.put(("disconnected", self.port))


class ScoreGraph(QtWidgets.QWidget):
    """Scrolling 60-second score graph drawn with QPainter."""

    HISTORY_SECONDS = 60.0

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.samples: Dict[str, Deque[Tuple[float, float]]] = {}
        self.colors = (
            "#4fc3f7", "#ff8a65", "#aed581", "#ba68c8",
            "#ffd54f", "#4db6ac", "#f06292", "#90a4ae",
        )
        self.threshold = 0.5
        self.setMinimumSize(430, 260)

    def add_sample(self, source: str, timestamp: float, score: float) -> None:
        self.samples.setdefault(source, deque()).append((timestamp, score))
        self._discard_old(timestamp)
        self.update()

    def set_threshold(self, threshold: float) -> None:
        self.threshold = threshold
        self.update()

    def advance(self, now: float) -> None:
        self._discard_old(now)
        self.update()

    def _discard_old(self, now: float) -> None:
        cutoff = now - self.HISTORY_SECONDS
        for samples in self.samples.values():
            while samples and samples[0][0] < cutoff:
                samples.popleft()

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QtGui.QColor("#101820"))

        width, height = self.width(), self.height()
        left, right, top, bottom = 52.0, 16.0, 20.0, 34.0
        plot_width = max(1.0, width - left - right)
        plot_height = max(1.0, height - top - bottom)
        now = time.monotonic()

        values = [value for samples in self.samples.values() for _, value in samples]
        upper = math.ceil(max([1.0, self.threshold, *values]) * 10.0) / 10.0
        lower = min([0.0, self.threshold, *values])
        if upper <= lower:
            upper = lower + 1.0

        def x_position(timestamp: float) -> float:
            age = min(self.HISTORY_SECONDS, max(0.0, now - timestamp))
            return left + plot_width * (1.0 - age / self.HISTORY_SECONDS)

        def y_position(value: float) -> float:
            return top + plot_height * (upper - value) / (upper - lower)

        painter.setFont(QtGui.QFont(self.font().family(), 9))
        for index in range(5):
            fraction = index / 4.0
            y = top + plot_height * fraction
            value = upper - (upper - lower) * fraction
            painter.setPen(QtGui.QPen(QtGui.QColor("#263943"), 1))
            painter.drawLine(QtCore.QPointF(left, y), QtCore.QPointF(width - right, y))
            painter.setPen(QtGui.QColor("#b0bec5"))
            painter.drawText(
                QtCore.QRectF(0, y - 9, left - 7, 18),
                QtCore.Qt.AlignmentFlag.AlignRight
                | QtCore.Qt.AlignmentFlag.AlignVCenter,
                f"{value:.2f}",
            )

        for seconds_ago in (60, 45, 30, 15, 0):
            x = left + plot_width * (1.0 - seconds_ago / self.HISTORY_SECONDS)
            painter.setPen(QtGui.QPen(QtGui.QColor("#1d3039"), 1))
            painter.drawLine(QtCore.QPointF(x, top), QtCore.QPointF(x, height - bottom))
            painter.setPen(QtGui.QColor("#b0bec5"))
            label = f"-{seconds_ago}s" if seconds_ago else "now"
            painter.drawText(
                QtCore.QRectF(x - 25, height - bottom + 5, 50, 20),
                QtCore.Qt.AlignmentFlag.AlignCenter,
                label,
            )

        threshold_y = y_position(self.threshold)
        threshold_pen = QtGui.QPen(QtGui.QColor("#ffb74d"), 2)
        threshold_pen.setStyle(QtCore.Qt.PenStyle.DashLine)
        painter.setPen(threshold_pen)
        painter.drawLine(
            QtCore.QPointF(left, threshold_y),
            QtCore.QPointF(width - right, threshold_y),
        )
        painter.setPen(QtGui.QColor("#ffcc80"))
        painter.drawText(
            QtCore.QRectF(left, threshold_y - 24, plot_width - 4, 20),
            QtCore.Qt.AlignmentFlag.AlignRight,
            f"threshold {self.threshold:g}",
        )

        for index, (source, samples) in enumerate(self.samples.items()):
            color = QtGui.QColor(self.colors[index % len(self.colors)])
            if len(samples) >= 2:
                path = QtGui.QPainterPath()
                timestamp, value = samples[0]
                path.moveTo(x_position(timestamp), y_position(value))
                for timestamp, value in list(samples)[1:]:
                    path.lineTo(x_position(timestamp), y_position(value))
                painter.setPen(QtGui.QPen(color, 2))
                painter.drawPath(path)
            elif samples:
                timestamp, value = samples[0]
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawEllipse(
                    QtCore.QPointF(x_position(timestamp), y_position(value)), 3, 3
                )
            painter.setFont(QtGui.QFont(self.font().family(), 8))
            painter.setPen(color)
            painter.drawText(
                QtCore.QRectF(left + 4, top + 20 + (index % 4) * 15, 125, 14),
                source,
            )

        title_font = QtGui.QFont(self.font())
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QtGui.QColor("#eceff1"))
        painter.drawText(
            QtCore.QRectF(left, top, plot_width, 20),
            QtCore.Qt.AlignmentFlag.AlignLeft,
            "Score (last 60 seconds)",
        )


class BulbView(QtWidgets.QWidget):
    """Virtual light bulb rendered without image-file dependencies."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.is_on = False
        self.setFixedSize(150, 180)

    def set_state(self, is_on: bool) -> None:
        if is_on != self.is_on:
            self.is_on = is_on
            self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), self.palette().window())
        scale = 0.75
        painter.translate((self.width() - 190 * scale) / 2, (self.height() - 225 * scale) / 2)
        painter.scale(scale, scale)
        center_x = 95.0

        if self.is_on:
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QColor("#fff3b0"))
            painter.drawEllipse(QtCore.QPointF(center_x, 89), 74, 74)
            painter.setBrush(QtGui.QColor("#ffe082"))
            painter.drawEllipse(QtCore.QPointF(center_x, 89), 61, 61)
            painter.setPen(QtGui.QPen(QtGui.QColor("#f9a825"), 3))
            for angle in range(0, 360, 45):
                radians = math.radians(angle)
                painter.drawLine(
                    QtCore.QPointF(
                        center_x + math.cos(radians) * 78,
                        89 + math.sin(radians) * 78,
                    ),
                    QtCore.QPointF(
                        center_x + math.cos(radians) * 91,
                        89 + math.sin(radians) * 91,
                    ),
                )

        fill = QtGui.QColor("#ffd54f" if self.is_on else "#cfd8dc")
        outline = QtGui.QColor("#f9a825" if self.is_on else "#78909c")
        painter.setPen(QtGui.QPen(outline, 3))
        painter.setBrush(fill)
        painter.drawEllipse(QtCore.QRectF(center_x - 48, 40, 96, 97))
        neck = QtGui.QPainterPath()
        neck.moveTo(center_x - 31, 116)
        neck.lineTo(center_x + 31, 116)
        neck.lineTo(center_x + 24, 165)
        neck.lineTo(center_x - 24, 165)
        neck.closeSubpath()
        painter.drawPath(neck)

        painter.setPen(QtGui.QPen(QtGui.QColor("#455a64"), 2))
        painter.setBrush(QtGui.QColor("#607d8b"))
        painter.drawRect(QtCore.QRectF(center_x - 24, 157, 48, 23))
        painter.setPen(QtGui.QPen(QtGui.QColor("#b0bec5"), 1))
        for y in (162, 169, 176):
            painter.drawLine(
                QtCore.QPointF(center_x - 24, y),
                QtCore.QPointF(center_x + 24, y),
            )

        status_font = QtGui.QFont(self.font())
        status_font.setBold(True)
        status_font.setPointSize(13)
        painter.setFont(status_font)
        painter.setPen(QtGui.QColor("#2e7d32" if self.is_on else "#546e7a"))
        painter.drawText(
            QtCore.QRectF(0, 190, self.width(), 30),
            QtCore.Qt.AlignmentFlag.AlignCenter,
            "ON" if self.is_on else "OFF",
        )


class MotionMonitorWindow(QtWidgets.QMainWindow):
    """Main application window and serial/event coordinator."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Movement Score Monitor")
        self.resize(900, 600)
        self.setMinimumSize(820, 560)
        self.messages: "queue.Queue[Tuple[str, str]]" = queue.Queue()
        self.reader: Optional[SerialReader] = None
        self.controller = BulbController()
        self.latest_scores: Dict[str, float] = {}
        self.serial_output_lines = deque(maxlen=5)
        self.last_graph_redraw = 0.0
        self.status_request_deadline: Optional[float] = None
        self.status_request_pending = False
        self._build_ui()
        self.refresh_ports()
        self.poll_timer = QtCore.QTimer(self)
        self.poll_timer.timeout.connect(self._poll)
        self.poll_timer.start(50)

    def _build_ui(self) -> None:
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        connection_group = QtWidgets.QGroupBox("Serial connection")
        connection = QtWidgets.QGridLayout(connection_group)
        self.port_box = QtWidgets.QComboBox()
        self.port_box.setEditable(True)
        self.refresh_button = QtWidgets.QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh_ports)
        self.baud_box = QtWidgets.QComboBox()
        self.baud_box.setEditable(True)
        self.baud_box.addItems(
            ["9600", "19200", "38400", "57600", "115200", "230400"]
        )
        self.baud_box.setCurrentText("115200")
        self.connect_button = QtWidgets.QPushButton("Connect")
        self.connect_button.clicked.connect(self.toggle_connection)
        self.connection_label = QtWidgets.QLabel("Disconnected")
        self.status_button = QtWidgets.QPushButton("Get Status")
        self.status_button.clicked.connect(self.request_status)
        self.start_button = QtWidgets.QPushButton("Start Measurement")
        self.start_button.clicked.connect(self.start_plugin)
        self.stop_button = QtWidgets.QPushButton("Stop Measurement")
        self.stop_button.clicked.connect(self.stop_plugin)
        self.stop_button.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.status_box = QtWidgets.QLineEdit("Unknown")
        self.status_box.setReadOnly(True)
        connection.addWidget(QtWidgets.QLabel("Port"), 0, 0)
        connection.addWidget(self.port_box, 0, 1)
        connection.addWidget(self.refresh_button, 0, 2)
        connection.addWidget(QtWidgets.QLabel("Baud"), 0, 3)
        connection.addWidget(self.baud_box, 0, 4)
        connection.addWidget(self.connect_button, 0, 5)
        connection.addWidget(self.connection_label, 1, 0, 1, 6)
        connection.addWidget(self.status_button, 2, 0)
        connection.addWidget(self.status_box, 2, 1, 1, 5)
        connection.addWidget(self.start_button, 3, 0)
        connection.addWidget(self.stop_button, 3, 1)
        connection.setColumnStretch(1, 1)
        outer.addWidget(connection_group)

        settings_group = QtWidgets.QGroupBox("Detection settings")
        settings = QtWidgets.QGridLayout(settings_group)
        self.threshold_box = QtWidgets.QDoubleSpinBox()
        self.threshold_box.setDecimals(4)
        self.threshold_box.setRange(-1_000_000.0, 1_000_000.0)
        self.threshold_box.setSingleStep(0.05)
        self.threshold_box.setValue(0.5)
        self.off_delay_box = QtWidgets.QDoubleSpinBox()
        self.off_delay_box.setDecimals(1)
        self.off_delay_box.setRange(0.0, 3600.0)
        self.off_delay_box.setSingleStep(0.5)
        self.off_delay_box.setSuffix(" s")
        self.off_delay_box.setValue(5.0)
        apply_button = QtWidgets.QPushButton("Apply")
        apply_button.clicked.connect(self.apply_settings)
        settings.addWidget(QtWidgets.QLabel("Threshold"), 0, 0)
        settings.addWidget(self.threshold_box, 0, 1)
        settings.addWidget(QtWidgets.QLabel("Turn-off delay"), 0, 2)
        settings.addWidget(self.off_delay_box, 0, 3)
        settings.addWidget(apply_button, 0, 4)
        settings.addWidget(
            QtWidgets.QLabel(
                "Bulb turns on when any source score is strictly greater than Threshold."
            ),
            1,
            0,
            1,
            5,
        )
        outer.addWidget(settings_group)

        content = QtWidgets.QHBoxLayout()
        self.graph = ScoreGraph()
        content.addWidget(self.graph, 1)
        light_group = QtWidgets.QGroupBox("Virtual light")
        light_layout = QtWidgets.QVBoxLayout(light_group)
        self.bulb = BulbView()
        self.score_label = QtWidgets.QLabel("Scores: —")
        self.score_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft)
        self.score_label.setWordWrap(True)
        self.bulb_status_label = QtWidgets.QLabel("Waiting for score data")
        self.bulb_status_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.bulb_status_label.setWordWrap(True)
        light_layout.addWidget(self.bulb, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        light_layout.addWidget(self.score_label)
        light_layout.addWidget(self.bulb_status_label)
        light_group.setFixedWidth(220)
        content.addWidget(light_group)
        outer.addLayout(content, 1)

        self.raw_line_output = QtWidgets.QPlainTextEdit("Serial: —")
        self.raw_line_output.setReadOnly(True)
        self.raw_line_output.setMaximumBlockCount(5)
        self.raw_line_output.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.raw_line_output.setFixedHeight(120)
        outer.addWidget(self.raw_line_output)

    @QtCore.Slot()
    def refresh_ports(self) -> None:
        current = self.port_box.currentText().strip()
        self.port_box.clear()
        if list_ports is None:
            self.connection_label.setText("PySerial is not installed")
            return

        def port_priority(port: object) -> Tuple[bool, str]:
            device = str(port.device)
            description = str(port.description)
            text = f"{device} {description}".lower()
            # Prefer physical USB/J-Link devices over Bluetooth/debug pseudo
            # ports while retaining a stable alphabetical fallback.
            preferred = any(
                marker in text
                for marker in ("usb", "j-link", "ttyacm", "ttyusb")
            )
            return (not preferred, device.lower())

        ports = [port.device for port in sorted(list_ports.comports(), key=port_priority)]
        self.port_box.addItems(ports)
        if current and current not in ports:
            self.port_box.addItem(current)
        if current:
            self.port_box.setCurrentText(current)

    @QtCore.Slot()
    def toggle_connection(self) -> None:
        if self.reader is not None:
            self.reader.stop()
            self.connection_label.setText("Disconnecting…")
            return
        if serial is None:
            QtWidgets.QMessageBox.critical(
                self,
                "Missing dependency",
                "PySerial is not installed. Run:\n"
                "python -m pip install -r requirements.txt",
            )
            return
        port = self.port_box.currentText().strip()
        if not port:
            QtWidgets.QMessageBox.warning(
                self, "Serial port", "Select or enter a serial port."
            )
            return
        try:
            baudrate = int(self.baud_box.currentText())
            if baudrate <= 0:
                raise ValueError
        except ValueError:
            QtWidgets.QMessageBox.warning(
                self, "Baud rate", "Baud rate must be a positive integer."
            )
            return
        self.reader = SerialReader(port, baudrate, self.messages)
        self.reader.start()
        self.connection_label.setText(f"Opening {port}…")
        self.connect_button.setText("Disconnect")
        for widget in (self.port_box, self.baud_box, self.refresh_button):
            widget.setEnabled(False)

    def _set_disconnected(self) -> None:
        self.reader = None
        self.connect_button.setText("Connect")
        for widget in (self.port_box, self.baud_box, self.refresh_button):
            widget.setEnabled(True)

    @QtCore.Slot()
    def request_status(self) -> None:
        if self.reader is not None:
            self.status_request_pending = True
            self.status_request_deadline = time.monotonic() + 3.0
            self.reader.send_command("plugin as-zigbee status")

    @QtCore.Slot()
    def start_plugin(self) -> None:
        if self.reader is not None:
            self.reader.send_command("plugin as-zigbee start 0 0")

    @QtCore.Slot()
    def stop_plugin(self) -> None:
        if self.reader is not None:
            self.reader.send_command("plugin as-zigbee stop")

    @QtCore.Slot()
    def apply_settings(self) -> None:
        now = time.monotonic()
        threshold = self.threshold_box.value()
        self.controller.configure(threshold, self.off_delay_box.value(), now)
        self.graph.set_threshold(threshold)
        self.bulb.set_state(self.controller.is_on)
        self._update_bulb_status(now)

    def _handle_line(self, line: str) -> None:
        self.serial_output_lines.append(line)
        self.raw_line_output.setPlainText("\n".join(self.serial_output_lines))
        self.raw_line_output.verticalScrollBar().setValue(
            self.raw_line_output.verticalScrollBar().maximum()
        )
        if line.startswith("AS-Zigbee CLI | status |"):
            import re
            fields = re.search(r"\b(session=\S+\s+state=\S+\s+sources=\S+)", line)
            if fields:
                self.status_box.setText(fields.group(1))
                self.status_request_pending = False
                self.status_request_deadline = None
        parsed = parse_source_score(line)
        if parsed is None:
            return
        source, score = parsed
        now = time.monotonic()
        self.latest_scores[source] = score
        combined_score = max(self.latest_scores.values())
        self.controller.observe(combined_score, now)
        self.graph.add_sample(source, now, score)
        self.score_label.setText(
            "\n".join(
                f"{vid} {value:.3f}" for vid, value in self.latest_scores.items()
            )
        )
        self.bulb.set_state(self.controller.is_on)
        self._update_bulb_status(now)

    def _update_bulb_status(self, now: float) -> None:
        countdown = self.controller.off_countdown(now)
        if countdown is not None:
            text = f"Below threshold — off in {countdown:.1f}s"
        elif self.controller.is_on:
            text = "Above threshold"
        elif self.controller.last_score is None:
            text = "Waiting for score data"
        else:
            text = "Below threshold"
        self.bulb_status_label.setText(text)

    @QtCore.Slot()
    def _poll(self) -> None:
        now = time.monotonic()
        if self.status_request_pending and self.status_request_deadline is not None and now >= self.status_request_deadline:
            self.status_box.setText("get status error")
            self.status_request_pending = False
            self.status_request_deadline = None
        self.controller.tick(now)
        self.bulb.set_state(self.controller.is_on)
        self._update_bulb_status(now)
        while True:
            try:
                kind, payload = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "line":
                self._handle_line(payload)
            elif kind == "connected":
                self.connection_label.setText(f"Connected to {payload}")
                self.request_status()
            elif kind == "error":
                self.connection_label.setText(f"Serial error: {payload}")
                QtWidgets.QMessageBox.critical(self, "Serial connection", payload)
            elif kind == "disconnected":
                self.connection_label.setText("Disconnected")
                self._set_disconnected()
        if now - self.last_graph_redraw >= 0.1:
            self.graph.advance(now)
            self.last_graph_redraw = now

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self.reader is not None:
            self.reader.stop()
            self.reader.join(timeout=0.5)
        event.accept()


def main() -> int:
    application = QtWidgets.QApplication(sys.argv)
    application.setApplicationName("Movement Score Monitor")
    application.setOrganizationName("Silicon Labs")
    window = MotionMonitorWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
