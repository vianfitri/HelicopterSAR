import sys
import math
import time
import asyncio
import threading
import numpy as np
import pygame

from PySide6.QtCore import Qt, QTimer, QPointF, QThread, QObject, Signal
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QSlider, QGroupBox, QGridLayout, QTextEdit
)

from pymodbus.server.async_io import StartAsyncTcpServer
from pymodbus.datastore import ModbusSlaveContext, ModbusServerContext, ModbusSequentialDataBlock

# Inisialisasi Audio Mixer Stereo 44.1 kHz
SAMPLE_RATE = 44100
pygame.mixer.init(frequency=SAMPLE_RATE, size=-16, channels=2, buffer=1024)


# ==============================================================================
# 1. HELPER & SIGNALS ADAM-5000/TCP
# ==============================================================================
def ascii_to_adam_registers(ascii_str):
    if not ascii_str.endswith('\r'):
        ascii_str += '\r'
    if len(ascii_str) % 2 != 0:
        ascii_str += '\x00'
    registers = []
    for i in range(0, len(ascii_str), 2):
        val = (ord(ascii_str[i]) << 8) | ord(ascii_str[i + 1])
        registers.append(val)
    return registers


def adam_registers_to_ascii(registers):
    ascii_chars = []
    for val in registers:
        hb, lb = (val >> 8) & 0xFF, val & 0xFF
        if hb != 0:
            ascii_chars.append(chr(hb))
        if lb != 0:
            ascii_chars.append(chr(lb))
    return "".join(ascii_chars)


class AdamServerSignals(QObject):
    ao_updated = Signal(int, int, int)    # slot, chan, raw_val (0..4095)
    do_updated = Signal(int, int, bool)   # slot, chan, state
    log_event = Signal(str)               # log koneksi & perintah diterima


adam_signals = AdamServerSignals()


class SafeDataBlock(ModbusSequentialDataBlock):
    def __init__(self, name, default_val=0, update_callback=None):
        super().__init__(0, [default_val] * 65536)
        self.name = name
        self.update_callback = update_callback
        self.paired_block = None

    def setValues(self, address, values):
        super().setValues(address, values)

        # Penanganan ASCII Mailbox ADAM-5000/TCP (Address >= 9900)
        if address >= 9900 and self.name == "HR":
            raw_str = adam_registers_to_ascii(values)
            cmd_start = -1
            for prefix in ('$', '~', '#'):
                if prefix in raw_str:
                    cmd_start = raw_str.find(prefix)
                    break

            cmd_str = raw_str[cmd_start:].strip('\r\n\x00') if cmd_start != -1 else raw_str.strip('\r\n\x00')
            if not cmd_str:
                return

            adam_signals.log_event.emit(f"[CMD ASCII] {cmd_str}")

            if cmd_str.startswith("#") and "S" in cmd_str and "C" in cmd_str:
                try:
                    s_idx = cmd_str.find("S")
                    c_idx = cmd_str.find("C")
                    slot = int(cmd_str[s_idx + 1: c_idx])
                    chan = int(cmd_str[c_idx + 1])
                    ao_val = float(cmd_str[c_idx + 2:])

                    if slot == 2:
                        v_clamped = max(0.0, min(ao_val, 10.0))
                        raw_val = int(round((v_clamped / 10.0) * 4095.0))
                    else:
                        ma_clamped = max(4.0, min(ao_val, 20.0))
                        raw_val = int(round(((ma_clamped - 4.0) / 16.0) * 4095.0))

                    reg_addr = (slot * 8) + chan + 1
                    self.values[reg_addr] = raw_val
                    if self.paired_block is not None:
                        self.paired_block.values[reg_addr] = raw_val

                    adam_signals.ao_updated.emit(slot, chan, raw_val)
                    adam_signals.log_event.emit(f"[CMD AO] Slot {slot} Ch {chan} = {raw_val}")
                    response_str = ">"
                except Exception:
                    response_str = "?01"
            else:
                response_str = "!01"
                slot = None
                if "S" in cmd_str:
                    s_idx = cmd_str.find("S")
                    if s_idx + 1 < len(cmd_str) and cmd_str[s_idx + 1].isdigit():
                        slot = int(cmd_str[s_idx + 1])

                if cmd_str == "$01M":
                    response_str = "!0115000"
                elif cmd_str in ("$01S", "$01T"):
                    response_str = "!0124242456178018FF"
                elif "S" in cmd_str and cmd_str.endswith("6") and "C" not in cmd_str:
                    response_str = "!01FF"
                elif "C" in cmd_str and cmd_str.endswith("B"):
                    if slot in (0, 1):
                        response_str = "!013100"
                    elif slot == 2:
                        response_str = "!013200"
                    elif slot == 4:
                        response_str = "!010A00"
                    elif slot == 6:
                        response_str = "!010E00"
                    else:
                        response_str = "!010C00"
                elif cmd_str.endswith("B") and "C" not in cmd_str:
                    response_str = "!010000"
                elif cmd_str.endswith("M"):
                    if slot == 3:
                        response_str = "!010000"
                elif cmd_str.endswith("B") or cmd_str.endswith("F"):
                    response_str = "!0100"

            resp_regs = ascii_to_adam_registers(response_str)
            for offset in range(50):
                self.values[address + offset] = 0
            for idx, val in enumerate(resp_regs):
                self.values[address + idx] = val

        if self.update_callback:
            self.update_callback(address, values)


class ModbusServerThread(QThread):
    """Background Server ADAM-5000/TCP (Headless, tanpa GUI ADAM terpisah)."""
    def __init__(self, host="0.0.0.0", port=502):
        super().__init__()
        self.host = host
        self.port = port
        self._active_clients = set()

    def _on_client_trace(self, connect: bool):
        # Callback sederhana untuk mencatat koneksi baru
        pass

    def run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

        hr_block = SafeDataBlock("HR", default_val=0, update_callback=self._on_hr_write)
        ir_block = SafeDataBlock("IR", default_val=0, update_callback=self._on_ir_write)
        hr_block.paired_block = ir_block
        co_block = SafeDataBlock("CO", default_val=False, update_callback=self._on_co_write)
        di_block = SafeDataBlock("DI", default_val=False)

        slave_store = ModbusSlaveContext(
            hr=hr_block, ir=ir_block, co=co_block, di=di_block, zero_mode=False
        )
        self.context = ModbusServerContext(slaves=slave_store, single=True)

        adam_signals.log_event.emit(f"[SERVER] ADAM-5000/TCP listening on {self.host}:{self.port}")

        try:
            self.loop.run_until_complete(
                StartAsyncTcpServer(
                    context=self.context,
                    address=(self.host, self.port),
                    broadcast_enable=False
                )
            )
        except Exception as e:
            adam_signals.log_event.emit(f"[SERVER ERROR] {e}")

    def update_server_datastore(self, register_type, address, value_or_values):
        """Menulis telemetri dari Marine Engine Sim ke datastore ADAM-5000 (1-based address)."""
        if not hasattr(self, 'context'):
            return
        fx_code = 3 if register_type == "HR" else (4 if register_type == "IR" else 1)
        values = value_or_values if isinstance(value_or_values, list) else [value_or_values]
        zero_based_addr = max(0, address - 1)
        self.context[0].setValues(fx_code, zero_based_addr, values)

    def _on_hr_write(self, address, values):
        if address >= 9000:
            return
        offset = address - 1 if address > 0 else 0
        for idx, val in enumerate(values):
            curr_offset = offset + idx
            slot = curr_offset // 8
            chan_offset = curr_offset % 8

            # Slot 0 & Slot 1 (ADAM-5024 AO)
            if slot in (0, 1) and chan_offset < 4:
                self.context[0].store['i'].values[address + idx] = val
                adam_signals.log_event.emit(f"[CMD HR->AO] Slot {slot} Ch {chan_offset} = {val}")
                adam_signals.ao_updated.emit(slot, chan_offset, val)

    def _on_ir_write(self, address, values):
        self._on_hr_write(address, values)

    def _on_co_write(self, address, values):
        offset = address - 1 if address > 0 else 0
        for idx, val in enumerate(values):
            curr_offset = offset + idx
            slot, chan = curr_offset // 16, curr_offset % 16
            if slot == 3 and chan < 16:
                state = bool(val)
                adam_signals.log_event.emit(f"[CMD CO->DO] Slot 3 Ch {chan} = {'ON' if state else 'OFF'}")
                adam_signals.do_updated.emit(slot, chan, state)


# ==============================================================================
# 2. AUDIO & CANVAS MARINE ENGINE
# ==============================================================================
class EngineSoundGenerator:
    """Sintesis suara diesel 6-silinder berbasis sudut engkol 720° + buzzer alarm."""
    def __init__(self, cylinder_phase_deg):
        self.running = True
        self.rpm = 0.0
        self.load_factor = 0.0
        self.intake_clog = 0.0
        self.fuel_rack_pos = 0.0
        self.state = "STOPPED"
        self.alarm_active = False

        self.num_cylinders = len(cylinder_phase_deg)
        self.cyl_fuel_enabled = [True] * self.num_cylinders
        self.cyl_phase_rad = [math.radians(deg) for deg in cylinder_phase_deg]

        self.crank_phase = 0.0
        self.alarm_phase = 0.0
        self.thread = threading.Thread(target=self._audio_loop, daemon=True)
        self.thread.start()

    def _generate_chunk(self, num_samples=2205):
        t = np.arange(num_samples) / SAMPLE_RATE
        signal = np.zeros(num_samples, dtype=np.float64)

        if self.rpm >= 15:
            cycle_freq = (self.rpm / 60.0) * 0.5
            omega_cycle = 2 * np.pi * cycle_freq
            cycle_angles = (self.crank_phase + omega_cycle * t) % (4 * np.pi)
            self.crank_phase = (self.crank_phase + omega_cycle * (num_samples / SAMPLE_RATE)) % (4 * np.pi)

            if self.state == "CRANKING":
                crank_freq = self.rpm / 60.0
                starter_whir = 0.25 * np.sin(2 * np.pi * (crank_freq * 14) * t)
                compression_pulse = 0.30 * (np.sin(3.0 * cycle_angles) ** 3)
                signal += starter_whir + compression_pulse
            else:
                load_boost = 1.0 + 0.45 * self.load_factor
                sharpness = max(0.25, 1.0 - self.intake_clog * 0.85)
                rack_gain = min(1.0, self.fuel_rack_pos / 15.0)
                combustion_wave = np.zeros(num_samples, dtype=np.float64)

                for i in range(self.num_cylinders):
                    local_angle = (cycle_angles + self.cyl_phase_rad[i]) % (4 * np.pi)
                    pumping_thump = (0.06 + 0.06 * self.intake_clog) * np.cos(local_angle)

                    if self.cyl_fuel_enabled[i] and rack_gain > 0.02:
                        fire_env = np.exp(-local_angle * 3.5) * (local_angle < 2.2)
                        pulse = fire_env * (
                            0.62 * np.sin(local_angle * 5.0)
                            + (0.34 * sharpness) * np.sin(local_angle * 10.0)
                            + 0.18 * np.random.normal(0, 0.35, num_samples)
                        )
                        combustion_wave += (load_boost * rack_gain * pulse) + pumping_thump
                    else:
                        combustion_wave += pumping_thump

                vol_scale = min(0.88, max(0.35, self.rpm / 950.0))
                signal += vol_scale * combustion_wave

        if self.alarm_active:
            beep_gate = (np.sin(2 * np.pi * 3.0 * t + self.alarm_phase) > 0).astype(np.float64)
            self.alarm_phase = (self.alarm_phase + 2 * np.pi * 3.0 * (num_samples / SAMPLE_RATE)) % (2 * np.pi)
            buzzer = 0.20 * beep_gate * np.sin(2 * np.pi * 880.0 * t)
            signal += buzzer

        signal = np.clip(signal, -1.0, 1.0)
        pcm_mono = (signal * 32767).astype(np.int16)

        mixer_info = pygame.mixer.get_init()
        channels = mixer_info[2] if mixer_info else 2
        if channels > 1:
            return np.column_stack([pcm_mono] * channels)
        return pcm_mono

    def _audio_loop(self):
        channel = pygame.mixer.Channel(0)
        while self.running:
            if not channel.get_queue():
                chunk = self._generate_chunk(2205)
                sound = pygame.sndarray.make_sound(chunk)
                channel.queue(sound)
            time.sleep(0.015)

    def stop(self):
        self.running = False


class EngineCanvasWidget(QWidget):
    """Canvas kustom QPainter untuk Air Intake, Fuel Valve, Stop Solenoid, 6 Silinder, Clutch, dan Propeller."""
    def __init__(self, sim_ref, parent=None):
        super().__init__(parent)
        self.sim = sim_ref
        self.setMinimumHeight(330)
        self.setMinimumWidth(980)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()

        painter.fillRect(0, 0, w, h, QColor("#0f1419"))
        painter.setPen(QPen(QColor("#34495e"), 2))
        painter.drawRect(1, 1, w - 2, h - 2)

        font_bold = QFont("Consolas", 9, QFont.Bold)
        font_small = QFont("Consolas", 8, QFont.Bold)
        painter.setFont(font_bold)

        scale_x = w / 1040.0
        crank_cy = int(h * 0.75)

        start_x = 195 * scale_x
        spacing = 113 * scale_x
        crank_r = 25
        rod_len = 66
        piston_h = 28
        cyl_w = int(54 * scale_x)
        top_wall = crank_cy - 135
        liner_h = 100

        # 0. Saluran Air Intake Header & Filter (Bagian Atas)
        clog = self.sim.intake_clog_pct
        header_y = int(top_wall - 68)
        header_h = 18
        manifold_start_x = int(95 * scale_x)
        manifold_end_x = int(start_x + (self.sim.num_cylinders - 1) * spacing + cyl_w / 2)

        filter_w = int(68 * scale_x)
        filter_x = manifold_start_x - filter_w
        filter_col = QColor("#c0392b") if clog >= 60 else (QColor("#d35400") if clog >= 25 else QColor("#1f618d"))

        painter.setBrush(QBrush(filter_col))
        painter.setPen(QPen(QColor("#ecf0f1"), 1))
        painter.drawRect(filter_x, header_y - 4, filter_w, header_h + 8)
        painter.setFont(font_small)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(filter_x, header_y - 4, filter_w, header_h + 8, Qt.AlignCenter, f"AIR IN\n-{int(clog)}%")

        air_col = QColor("#5dade2") if clog < 30 else (QColor("#e67e22") if clog < 60 else QColor("#922b21"))
        painter.setBrush(QBrush(air_col))
        painter.setPen(QPen(QColor("#7f8c8d"), 1))
        painter.drawRect(manifold_start_x, header_y, manifold_end_x - manifold_start_x, header_h)

        if clog > 5:
            painter.setBrush(QBrush(QColor("#111111")))
            painter.setPen(Qt.NoPen)
            block_w = int((filter_w - 6) * (clog / 100.0))
            painter.drawRect(filter_x + 3, header_y - 1, block_w, header_h + 2)

        # 0B. Shutdown Solenoid Actuator & Main Fuel Supply Valve (Slot 0 Ch 0)
        sol_x = int(22 * scale_x)
        sol_y = int(top_wall - 34)
        sol_w = int(68 * scale_x)
        sol_h = 34
        sol_active = self.sim.stop_solenoid_energized
        sol_col = QColor("#e74c3c") if sol_active else QColor("#2c3e50")

        painter.setBrush(QBrush(sol_col))
        painter.setPen(QPen(QColor("#ecf0f1"), 2))
        painter.drawRect(sol_x, sol_y, sol_w, sol_h)
        painter.setFont(font_small)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(sol_x, sol_y, sol_w, sol_h, Qt.AlignCenter, "STOP SOL\n24V ON" if sol_active else "STOP SOL\nIDLE")

        plunger_ext = int(14 * scale_x) if sol_active else int(4 * scale_x)
        rack_y = sol_y + sol_h // 2
        painter.setPen(QPen(QColor("#f1c40f") if sol_active else QColor("#95a5a6"), 4))
        painter.drawLine(QPointF(sol_x + sol_w, rack_y), QPointF(sol_x + sol_w + plunger_ext, rack_y))

        pivot_x = sol_x + sol_w + plunger_ext
        painter.setBrush(QBrush(QColor("#e74c3c") if sol_active else QColor("#2ecc71")))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(pivot_x, rack_y), 5, 5)
        painter.setPen(QColor("#ff7675") if sol_active else QColor("#2ecc71"))
        painter.drawText(int(pivot_x + 6), int(rack_y - 14), 95, 14, Qt.AlignLeft, f"RACK:{int(self.sim.fuel_rack_pos)}%")

        valve_pct = self.sim.fuel_supply_valve_pct
        v_col = QColor("#2ecc71") if valve_pct > 60 else (QColor("#f39c12") if valve_pct > 15 else QColor("#e74c3c"))
        painter.setPen(v_col)
        painter.drawText(int(pivot_x + 6), int(rack_y + 1), 95, 14, Qt.AlignLeft, f"F.VLV:{int(valve_pct)}%")

        # 1. Electric Motor Starter (Kiri Bawah) + Status Starter Power Cut (Slot 3 Ch 2)
        st_x = int(22 * scale_x)
        st_w = int(68 * scale_x)
        if self.sim.starter_power_cut:
            starter_col = QColor("#7f1d1d")
            st_label = "STARTER\nNO PWR"
        elif self.sim.state == "CRANKING":
            starter_col = QColor("#f39c12")
            st_label = "ELECTRIC\nSTARTER"
        else:
            starter_col = QColor("#34495e")
            st_label = "ELECTRIC\nSTARTER"

        painter.setBrush(QBrush(starter_col))
        painter.setPen(QPen(QColor("#ff2e2e") if self.sim.starter_power_cut else QColor("#ecf0f1"), 2))
        painter.drawRect(st_x, crank_cy - 24, st_w, 48)

        painter.setFont(font_small)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(st_x, crank_cy - 24, st_w, 48, Qt.AlignCenter, st_label)

        pinion_w = int((15 if self.sim.state == "CRANKING" else 6) * scale_x)
        painter.setBrush(QBrush(QColor("#bdc3c7")))
        painter.setPen(Qt.NoPen)
        painter.drawRect(st_x + st_w, crank_cy - 9, pinion_w, 18)

        # 2. Flywheel
        fw_x = int(105 * scale_x)
        fw_w = int(14 * scale_x)
        painter.setBrush(QBrush(QColor("#7f8c8d")))
        painter.setPen(QPen(QColor("#ecf0f1"), 1))
        painter.drawRect(fw_x, crank_cy - 54, fw_w, 108)
        painter.setPen(QColor("#95a5a6"))
        painter.drawText(fw_x - 18, crank_cy + 58, 52, 18, Qt.AlignCenter, "FLYWHEEL")

        # 3. 6 Silinder In-Line
        for i in range(self.sim.num_cylinders):
            cx = start_x + i * spacing
            deg = (self.sim.crank_angle + self.sim.cylinder_phase_deg[i]) % 720.0
            rad = math.radians(deg)
            fuel_ok = self.sim.cyl_fuel_enabled[i] and (self.sim.fuel_rack_pos > 1.0)

            painter.setPen(QPen(air_col, 4))
            painter.drawLine(QPointF(cx - 10, header_y + header_h), QPointF(cx - 10, top_wall))

            pin_x = cx + crank_r * math.sin(rad)
            pin_y = crank_cy - crank_r * math.cos(rad)
            piston_y = pin_y - math.sqrt(rod_len**2 - (pin_x - cx)**2)

            if 0 <= deg < 180:
                if sol_active:
                    stroke = "SOL STOP"
                elif self.sim.fuel_supply_valve_pct <= 5.0:
                    stroke = "VLV SHUT"
                else:
                    stroke = "POWER" if fuel_ok else "NO FUEL"
                if self.sim.state == "RUNNING" and deg < 65 and fuel_ok:
                    c_col = QColor("#b71c1c") if clog > 45 else QColor("#ff5722")
                else:
                    c_col = QColor("#212121") if (fuel_ok and clog > 45) else (QColor("#3e2723") if fuel_ok else QColor("#16202a"))
            elif 180 <= deg < 360:
                stroke = "EXH SMOKE" if (fuel_ok and clog > 45 and self.sim.state == "RUNNING") else "EXHAUST"
                c_col = QColor("#141414") if (fuel_ok and clog > 45 and self.sim.state == "RUNNING") else QColor("#3b3b3b")
            elif 360 <= deg < 540:
                stroke = "INTAKE"
                c_col = QColor("#4a235a") if clog > 50 else QColor("#1b4f72")
            else:
                stroke = "COMP"
                c_col = QColor("#5d4037") if self.sim.rpm > 20 else QColor("#1c2833")

            if piston_y > top_wall:
                painter.setBrush(QBrush(c_col))
                painter.setPen(Qt.NoPen)
                painter.drawRect(int(cx - cyl_w / 2), int(top_wall), cyl_w, int(piston_y - top_wall))

            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#7f8c8d"), 2))
            painter.drawRect(int(cx - cyl_w / 2), int(top_wall), cyl_w, liner_h)

            painter.setPen(QPen(QColor("#bdc3c7"), 4))
            painter.drawLine(QPointF(cx, piston_y + piston_h / 2), QPointF(pin_x, pin_y))

            painter.setPen(QPen(QColor("#95a5a6"), 5))
            painter.drawLine(QPointF(cx, crank_cy), QPointF(pin_x, pin_y))

            painter.setBrush(QBrush(QColor("#ecf0f1")))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(cx, crank_cy), 4, 4)

            painter.setBrush(QBrush(QColor("#e74c3c")))
            painter.drawEllipse(QPointF(pin_x, pin_y), 4, 4)

            painter.setBrush(QBrush(QColor("#d0d3d4")))
            painter.setPen(QPen(QColor("#2c3e50"), 2))
            painter.drawRect(int(cx - cyl_w / 2 + 3), int(piston_y), cyl_w - 6, piston_h)

            painter.setFont(font_bold)
            painter.setPen(QColor("#00e5ff") if fuel_ok else QColor("#e74c3c"))
            painter.drawText(int(cx - 35), int(top_wall - 36), 70, 16, Qt.AlignCenter, f"CYL #{i+1}")

            painter.setFont(font_small)
            stroke_col = QColor("#ff7675") if ("SMOKE" in stroke or "SOL" in stroke or "VLV" in stroke) else (QColor("#ecf0f1") if fuel_ok else QColor("#e74c3c"))
            painter.setPen(stroke_col)
            painter.drawText(int(cx - 38), int(top_wall - 20), 76, 16, Qt.AlignCenter, stroke)

            egt_val = self.sim.cyl_egt[i]
            egt_col = QColor("#ff2e2e") if egt_val > 580 else (QColor("#f39c12") if egt_val > 150 else QColor("#7f8c8d"))
            painter.setPen(egt_col)
            painter.drawText(int(cx - 38), crank_cy + 58, 76, 18, Qt.AlignCenter, f"EGT:{int(egt_val)}°C")

        # 4. Poros Engkol -> Clutch -> Propeller (Kanan)
        last_cx = start_x + (self.sim.num_cylinders - 1) * spacing
        clutch_x = last_cx + 55 * scale_x
        clutch_w = 42 * scale_x
        prop_x = 975 * scale_x

        painter.setPen(QPen(QColor("#95a5a6"), 6))
        painter.drawLine(QPointF(last_cx, crank_cy), QPointF(clutch_x, crank_cy))

        clutch_col = QColor("#27ae60") if self.sim.clutch_engaged else QColor("#7f8c8d")
        painter.setBrush(QBrush(clutch_col))
        painter.setPen(QPen(QColor("#ecf0f1"), 2))
        painter.drawRect(int(clutch_x), crank_cy - 24, int(clutch_w), 48)

        painter.setPen(clutch_col)
        painter.drawText(int(clutch_x - 10), crank_cy - 42, int(clutch_w + 20), 16, Qt.AlignCenter, "CLUTCH")

        gap = 0 if self.sim.clutch_engaged else 8 * scale_x
        painter.setPen(QPen(QColor("#bdc3c7"), 6))
        painter.drawLine(QPointF(clutch_x + clutch_w + gap, crank_cy), QPointF(prop_x, crank_cy))

        painter.setPen(QPen(QColor("#f39c12"), 8, Qt.SolidLine, Qt.RoundCap))
        for b in range(4):
            brad = math.radians(self.sim.prop_angle + b * 90)
            bx = prop_x + 18 * math.cos(brad)
            by = crank_cy + 46 * math.sin(brad)
            painter.drawLine(QPointF(prop_x, crank_cy), QPointF(bx, by))

        painter.setBrush(QBrush(QColor("#ecf0f1")))
        painter.setPen(QPen(QColor("#2c3e50"), 2))
        painter.drawEllipse(QPointF(prop_x, crank_cy), 8, 8)

        painter.setPen(QColor("#f39c12"))
        painter.drawText(int(prop_x - 36), crank_cy + 58, 72, 18, Qt.AlignCenter, "PROPELLER")


# ==============================================================================
# 3. MAIN WINDOW MARINE ENGINE + INTEGRASI ADAM-5000/TCP
# ==============================================================================
class MarineEngineMainWindow(QMainWindow):
    def __init__(self, modbus_server: ModbusServerThread):
        super().__init__()
        self.modbus_server = modbus_server
        self.setWindowTitle("Marine Diesel Engine 6-Cylinder Simulator — ADAM-5000/TCP Integrated")
        self.resize(1200, 860)
        self.setStyleSheet("""
            QMainWindow, QWidget { background-color: #1b2631; color: #ecf0f1; font-family: Consolas; }
            QGroupBox {
                border: 1px solid #34495e; border-radius: 6px; margin-top: 10px;
                font-weight: bold; font-size: 11px; color: #00e5ff;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
            QPushButton {
                border: 1px solid #bdc3c7; border-radius: 5px; padding: 6px;
                font-weight: bold; font-size: 11px; color: white;
            }
            QPushButton:hover { border: 2px solid #ffffff; }
        """)

        # Parameter Fisika & Konfigurasi Mesin (6-Silinder In-Line)
        self.num_cylinders = 6
        self.idle_rpm = 600.0
        self.max_rpm = 1220.0
        self.overspeed_trip_rpm = 1150.0
        self.high_egt_alarm_c = 560.0
        self.high_egt_trip_c = 640.0
        self.crank_target_rpm = 180.0
        self.ignition_threshold_rpm = 150.0

        # Firing order standar 6-silinder 4-tak: 1-5-3-6-2-4 (interval 120°)
        self.firing_order = [1, 5, 3, 6, 2, 4]
        self.cylinder_phase_deg = [0.0] * self.num_cylinders
        for step, cyl_num in enumerate(self.firing_order):
            self.cylinder_phase_deg[cyl_num - 1] = (step * (720.0 / self.num_cylinders)) % 720.0

        # State Mesin & Aktuator
        self.cyl_fuel_enabled = [True] * self.num_cylinders
        self.cyl_egt = [32.0] * self.num_cylinders
        self.state = "STOPPED"
        self.stop_reason = "NONE"
        self.stall_guard_armed = False

        # Valve Antara Fuel Supply Pump & Fuel Filter (Slot 0 Ch 0: 0=100% buka, 4096=0% tutup)
        self.fuel_supply_valve_pct = 100.0

        # Shutdown Solenoid (Energize-to-Stop DC 24V -> Zero Delivery Fuel Rack)
        self.stop_solenoid_cmd = False
        self.stop_solenoid_energized = False
        self.normal_shutdown_seq = False
        self.solenoid_energize_timer = 0.0
        self.solenoid_max_duty_sec = 30.0
        self.solenoid_thermal_lockout = False
        self.fuel_rack_pos = 0.0

        # Fault & DO Controls dari ADAM-5000 Slot 3
        self.starter_power_cut = False        # Slot 3 Ch 2
        self.high_cw_fault_active = False     # Slot 3 Ch 3
        self.oil_fault_active = False         # Slot 3 Ch 4
        self.do_ind_high_cw = False           # Slot 3 Ch 5
        self.do_ind_low_oil = False           # Slot 3 Ch 6
        self.do_room_alarm_sound = False      # Slot 3 Ch 8

        self.rpm = 0.0
        self.crank_angle = 0.0
        self.prop_angle = 0.0
        self.throttle = 0.0
        self.prop_pitch = 100.0
        self.clutch_engaged = False

        self.intake_clog_pct = 0.0
        self.boost_pressure = 0.0
        self.oil_pressure = 0.0
        self.coolant_temp = 32.0
        self.engine_load_pct = 0.0
        self.prop_power_kw = 0.0
        self.crank_timer = 0.0
        self.low_oil_timer = 0.0

        self.alarm_overspeed = False
        self.alarm_low_oil = False
        self.alarm_high_egt = False
        self.alarm_high_cw = False

        self.sound_gen = EngineSoundGenerator(self.cylinder_phase_deg)
        self._build_ui()
        self._connect_adam_signals()

        self.last_time = time.time()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_loop)
        self.timer.start(20)  # ~50 FPS

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(14, 8, 14, 8)
        main_layout.setSpacing(6)

        header_lbl = QLabel("MARINE MAIN PROPULSION ENGINE — 6-CYLINDER DIESEL + ADAM-5000/TCP SERVER")
        header_lbl.setAlignment(Qt.AlignCenter)
        header_lbl.setStyleSheet("background-color: #111820; color: #00e5ff; font-size: 14px; font-weight: bold; padding: 7px; border-radius: 4px;")
        main_layout.addWidget(header_lbl)

        self.canvas = EngineCanvasWidget(self)
        main_layout.addWidget(self.canvas)

        # Baris Tombol Injeksi Bahan Bakar Per Silinder (#1 - #6)
        cyl_bar_group = QGroupBox(" INDIVIDUAL CYLINDER FUEL INJECTION CONTROL (Manual UI / ADAM Slot 0 Ch1..Slot 1 Ch2) ")
        cyl_bar_layout = QHBoxLayout(cyl_bar_group)
        cyl_bar_layout.setContentsMargins(10, 10, 10, 6)
        self.cyl_buttons = []

        for i in range(self.num_cylinders):
            btn = QPushButton(f"CYL #{i+1}: FUEL ON")
            btn.setMinimumHeight(28)
            btn.clicked.connect(lambda checked=False, idx=i: self.toggle_single_cylinder(idx))
            cyl_bar_layout.addWidget(btn)
            self.cyl_buttons.append(btn)

        main_layout.addWidget(cyl_bar_group)

        # Panel Kontrol Bawah (4 Kolom)
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(10)

        # Kolom 1: Engine Control, Shutdown Solenoid & Preset Cut-Off
        ctrl_group = QGroupBox(" ENGINE & SHUTDOWN SOLENOID ")
        ctrl_layout = QVBoxLayout(ctrl_group)
        ctrl_layout.setSpacing(5)

        self.btn_start = QPushButton("START ENGINE (Electric Starter)")
        self.btn_start.setStyleSheet("background-color: #27ae60; font-size: 11px;")
        self.btn_start.setMinimumHeight(32)
        self.btn_start.clicked.connect(self.start_engine)
        ctrl_layout.addWidget(self.btn_start)

        self.btn_stop_solenoid = QPushButton("STOP SOLENOID (24V): OFF\n[Spring Return - Rack Open]")
        self.btn_stop_solenoid.setStyleSheet("background-color: #34495e; font-size: 11px;")
        self.btn_stop_solenoid.setMinimumHeight(40)
        self.btn_stop_solenoid.clicked.connect(self.toggle_stop_solenoid)
        ctrl_layout.addWidget(self.btn_stop_solenoid)

        self.btn_shutdown = QPushButton("NORMAL SHUTDOWN\n(Auto Stop Solenoid -> 0 RPM)")
        self.btn_shutdown.setStyleSheet("background-color: #922b21; font-size: 11px;")
        self.btn_shutdown.setMinimumHeight(36)
        self.btn_shutdown.clicked.connect(self.shutdown_engine)
        ctrl_layout.addWidget(self.btn_shutdown)

        self.btn_reset = QPushButton("RESET ALARM / TRIP / SOLENOID")
        self.btn_reset.setStyleSheet("background-color: #2980b9;")
        self.btn_reset.setMinimumHeight(28)
        self.btn_reset.clicked.connect(self.reset_alarms)
        ctrl_layout.addWidget(self.btn_reset)

        preset_row = QHBoxLayout()
        self.btn_all_on = QPushButton("ALL 6 ON")
        self.btn_cut2 = QPushButton("CUT 2 CYL")
        self.btn_cut3 = QPushButton("CUT 3 CYL")
        for b in (self.btn_all_on, self.btn_cut2, self.btn_cut3):
            b.setMinimumHeight(28)
            preset_row.addWidget(b)

        self.btn_all_on.clicked.connect(self.set_all_cylinders_on)
        self.btn_cut2.clicked.connect(lambda: self.cut_cylinders(2))
        self.btn_cut3.clicked.connect(lambda: self.cut_cylinders(3))
        ctrl_layout.addLayout(preset_row)

        bottom_layout.addWidget(ctrl_group, 2)

        # Kolom 2: Throttle & Propeller Pitch / Clutch
        prop_group = QGroupBox(" THROTTLE & PROPELLER ")
        prop_layout = QVBoxLayout(prop_group)
        sliders_hbox = QHBoxLayout()

        thr_vbox = QVBoxLayout()
        self.lbl_thr_val = QLabel("THR: 0%")
        self.lbl_thr_val.setAlignment(Qt.AlignCenter)
        self.lbl_thr_val.setStyleSheet("color: #00e5ff; font-weight: bold;")
        self.slider_throttle = QSlider(Qt.Vertical)
        self.slider_throttle.setRange(0, 100)
        self.slider_throttle.setValue(0)
        self.slider_throttle.valueChanged.connect(self._on_throttle_changed)
        thr_vbox.addWidget(self.lbl_thr_val)
        thr_vbox.addWidget(self.slider_throttle, alignment=Qt.AlignCenter)

        pitch_vbox = QVBoxLayout()
        self.lbl_pitch_val = QLabel("PITCH: 100%")
        self.lbl_pitch_val.setAlignment(Qt.AlignCenter)
        self.lbl_pitch_val.setStyleSheet("color: #f39c12; font-weight: bold;")
        self.slider_pitch = QSlider(Qt.Vertical)
        self.slider_pitch.setRange(50, 130)
        self.slider_pitch.setValue(100)
        self.slider_pitch.valueChanged.connect(self._on_pitch_changed)
        pitch_vbox.addWidget(self.lbl_pitch_val)
        pitch_vbox.addWidget(self.slider_pitch, alignment=Qt.AlignCenter)

        sliders_hbox.addLayout(thr_vbox)
        sliders_hbox.addLayout(pitch_vbox)
        prop_layout.addLayout(sliders_hbox)

        self.btn_clutch = QPushButton("CLUTCH: DISENGAGED")
        self.btn_clutch.setMinimumHeight(32)
        self.btn_clutch.clicked.connect(self.toggle_clutch)
        prop_layout.addWidget(self.btn_clutch)

        bottom_layout.addWidget(prop_group, 2)

        # Kolom 3: Engine & Propulsion Telemetry
        tele_group = QGroupBox(" ENGINE & SOLENOID TELEMETRY ")
        tele_layout = QGridLayout(tele_group)
        tele_layout.setVerticalSpacing(4)

        self.lbl_status = QLabel("STOPPED")
        self.lbl_rpm = QLabel("0.0 RPM  (Idle: 600)")
        self.lbl_solenoid_state = QLabel("DE-ENERGIZED (Rack Open)")
        self.lbl_fuel_valve = QLabel("100.0 % (OPEN)")
        self.lbl_active_cyl = QLabel("6 / 6 (NORMAL)")
        self.lbl_prop_load = QLabel("0.0 %  (0 kW)")
        self.lbl_boost = QLabel("0.00 Bar (CLEAN)")
        self.lbl_oil = QLabel("0.0 Bar")
        self.lbl_temp = QLabel("32.0 °C")
        self.lbl_stop_cause = QLabel("NONE")

        rows = [
            ("ENGINE STATUS :", self.lbl_status),
            ("ENGINE RPM    :", self.lbl_rpm),
            ("STOP SOLENOID :", self.lbl_solenoid_state),
            ("FUEL VLV S0C0 :", self.lbl_fuel_valve),
            ("ACTIVE CYL    :", self.lbl_active_cyl),
            ("PROP LOAD     :", self.lbl_prop_load),
            ("CHARGE AIR    :", self.lbl_boost),
            ("LUBE OIL      :", self.lbl_oil),
            ("COOLANT TEMP  :", self.lbl_temp),
            ("LAST EVENT    :", self.lbl_stop_cause),
        ]
        for row_idx, (title_txt, val_lbl) in enumerate(rows):
            t_lbl = QLabel(title_txt)
            t_lbl.setStyleSheet("color: #bdc3c7; font-size: 11px;")
            val_lbl.setStyleSheet("font-size: 11px; font-weight: bold;")
            tele_layout.addWidget(t_lbl, row_idx, 0)
            tele_layout.addWidget(val_lbl, row_idx, 1)

        bottom_layout.addWidget(tele_group, 3)

        # Kolom 4: Safety Alarm & Fault Injection
        alarm_group = QGroupBox(" SAFETY PROTECTION & FAULT TEST ")
        alarm_layout = QVBoxLayout(alarm_group)
        alarm_layout.setSpacing(4)

        self.ind_overspeed = QLabel("OVERSPEED (>1150 RPM)\nNORMAL")
        self.ind_overspeed.setAlignment(Qt.AlignCenter)
        self.ind_overspeed.setMinimumHeight(30)
        alarm_layout.addWidget(self.ind_overspeed)

        self.ind_low_oil = QLabel("LOW LUBE OIL (<1.8 Bar)\nNORMAL")
        self.ind_low_oil.setAlignment(Qt.AlignCenter)
        self.ind_low_oil.setMinimumHeight(30)
        alarm_layout.addWidget(self.ind_low_oil)

        self.ind_high_cw = QLabel("HIGH C.W. TEMP (>90°C)\nNORMAL")
        self.ind_high_cw.setAlignment(Qt.AlignCenter)
        self.ind_high_cw.setMinimumHeight(30)
        alarm_layout.addWidget(self.ind_high_cw)

        self.ind_high_egt = QLabel("HIGH EXH TEMP (>560°C)\nNORMAL")
        self.ind_high_egt.setAlignment(Qt.AlignCenter)
        self.ind_high_egt.setMinimumHeight(30)
        alarm_layout.addWidget(self.ind_high_egt)

        intake_box = QVBoxLayout()
        self.lbl_intake_clog = QLabel("AIR INTAKE CLOG: 0% (CLEAN)")
        self.lbl_intake_clog.setStyleSheet("color: #5dade2; font-weight: bold; font-size: 11px;")
        self.slider_intake = QSlider(Qt.Horizontal)
        self.slider_intake.setRange(0, 85)
        self.slider_intake.setValue(0)
        self.slider_intake.valueChanged.connect(self._on_intake_clog_changed)
        intake_box.addWidget(self.lbl_intake_clog)
        intake_box.addWidget(self.slider_intake)
        alarm_layout.addLayout(intake_box)

        self.btn_oil_fault = QPushButton("TEST: SIMULATE OIL LEAK")
        self.btn_oil_fault.setMinimumHeight(28)
        self.btn_oil_fault.clicked.connect(self.toggle_oil_fault)
        alarm_layout.addWidget(self.btn_oil_fault)

        bottom_layout.addWidget(alarm_group, 2)
        main_layout.addLayout(bottom_layout)

        # Panel Log Ringkas ADAM-5000/TCP (Hanya koneksi & perintah masuk)
        log_group = QGroupBox(" ADAM-5000/TCP CONNECTION & COMMAND LOG ")
        log_layout = QVBoxLayout(log_group)
        log_layout.setContentsMargins(8, 10, 8, 6)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMaximumHeight(95)
        self.log_text.setStyleSheet("background-color: #111820; color: #2ecc71; font-family: Consolas; font-size: 11px;")
        log_layout.addWidget(self.log_text)
        main_layout.addWidget(log_group)

        self._refresh_button_styles()

    # --- Event-Driven Handler dari Server ADAM-5000/TCP ---
    def _connect_adam_signals(self):
        adam_signals.ao_updated.connect(self._handle_adam_ao)
        adam_signals.do_updated.connect(self._handle_adam_do)
        adam_signals.log_event.connect(self._append_log)

    def _append_log(self, msg: str):
        self.log_text.append(msg)

    def _handle_adam_ao(self, slot: int, chan: int, raw_val: int):
        """
        Pemetaan AO ADAM-5024:
        - Slot 0 Ch 0: Valve antara fuel supply pump & fuel filter (0 = 100% buka, >=4095 = 0% tutup)
        - Slot 0 Ch 1..3 & Slot 1 Ch 0..2: Fuel cut silinder #1..#6 (0 = buka, >=2048/4095 = tutup/cut)
        """
        clamped = max(0, min(raw_val, 4096))

        if slot == 0 and chan == 0:
            # 0 -> 100% terbuka, 4096 (atau 4095) -> 0% tertutup
            if clamped >= 4095:
                self.fuel_supply_valve_pct = 0.0
            else:
                self.fuel_supply_valve_pct = max(0.0, 100.0 * (1.0 - (clamped / 4096.0)))

        elif (slot == 0 and chan in (1, 2, 3)) or (slot == 1 and chan in (0, 1, 2)):
            cyl_idx = (chan - 1) if slot == 0 else (3 + chan)
            # 0 berarti terbuka penuh (True), >= 2048 (4095/4096) tertutup / fuel cut (False)
            self.cyl_fuel_enabled[cyl_idx] = (clamped < 2048)
            self._refresh_button_styles()

    def _handle_adam_do(self, slot: int, chan: int, state: bool):
        """
        Pemetaan DO ADAM-5056 (Slot 3):
        - Ch 2: Putus arus ke motor starter jika TRUE
        - Ch 3: Simulasi High C.W. Temperature jika TRUE
        - Ch 4: Simulasi Low L.O. Pressure jika TRUE
        - Ch 5: Alarm indicator High C.W. Temperature jika TRUE
        - Ch 6: Alarm indicator Low L.O. Pressure jika TRUE
        - Ch 7: Shutdown solenoid aktif jika TRUE dan reset jika FALSE
        - Ch 8: Aktifkan suara alarm ruangan jika TRUE
        """
        if slot != 3:
            return

        if chan == 2:
            self.starter_power_cut = state
            if state and self.state == "CRANKING":
                self.state = "SHUTDOWN"
                self.stop_reason = "STARTER POWER CUT (DO3.2)"
                self._refresh_button_styles()

        elif chan == 3:
            self.high_cw_fault_active = state

        elif chan == 4:
            self.oil_fault_active = state
            self._refresh_button_styles()

        elif chan == 5:
            self.do_ind_high_cw = state

        elif chan == 6:
            self.do_ind_low_oil = state

        elif chan == 7:
            # TRUE -> aktifkan shutdown solenoid; FALSE -> lepas & reset solenoid
            if state:
                self.set_stop_solenoid(True, auto_sequence=False)
            else:
                self.solenoid_thermal_lockout = False
                self.solenoid_energize_timer = 0.0
                self.set_stop_solenoid(False, auto_sequence=False)

        elif chan == 8:
            self.do_room_alarm_sound = state

    def _push_telemetry_to_adam(self):
        """
        Kirim nilai telemetri sensor engine ke datastore ADAM-5000 (HR & IR 1-based):
        - Slot 4 Ch 0 (Reg 33): AI C.W. Temperature (0..150 °C -> 0..65535)
        - Slot 4 Ch 1 (Reg 34): AI L.O. Pressure (0..10 Bar -> 0..65535)
        - Slot 5 Ch 0 (Reg 41..42): Counter/Freq 32-bit RPM
        """
        cw_raw = int(max(0, min(65535, round((self.coolant_temp / 150.0) * 65535.0))))
        lo_raw = int(max(0, min(65535, round((self.oil_pressure / 10.0) * 65535.0))))

        # Slot 4 -> Base Reg = (4 * 8) + 1 = 33
        self.modbus_server.update_server_datastore("HR", 33, [cw_raw, lo_raw])
        self.modbus_server.update_server_datastore("IR", 33, [cw_raw, lo_raw])

        # Slot 5 Ch 0 -> Base Reg = (5 * 8) + 1 = 41 (32-bit Low Word, High Word)
        rpm_int = int(max(0, round(self.rpm)))
        low_word = rpm_int & 0xFFFF
        high_word = (rpm_int >> 16) & 0xFFFF
        self.modbus_server.update_server_datastore("HR", 41, [low_word, high_word])
        self.modbus_server.update_server_datastore("IR", 41, [low_word, high_word])

    # --- Handler Kontrol Manual UI (Independen) ---
    def set_stop_solenoid(self, energized: bool, auto_sequence: bool = False):
        if not auto_sequence:
            self.normal_shutdown_seq = False

        if self.stop_solenoid_cmd != energized:
            self.stop_solenoid_cmd = energized
            if energized:
                self.solenoid_energize_timer = 0.0
            else:
                self.solenoid_thermal_lockout = False
            self._refresh_button_styles()

    def toggle_stop_solenoid(self):
        self.set_stop_solenoid(not self.stop_solenoid_cmd, auto_sequence=False)

    def _on_throttle_changed(self, val):
        self.throttle = float(val)
        self.lbl_thr_val.setText(f"THR: {val}%")

    def _on_pitch_changed(self, val):
        self.prop_pitch = float(val)
        self.lbl_pitch_val.setText(f"PITCH: {val}%")

    def _on_intake_clog_changed(self, val):
        self.intake_clog_pct = float(val)
        if val == 0:
            self.lbl_intake_clog.setText("AIR INTAKE CLOG: 0% (CLEAN)")
            self.lbl_intake_clog.setStyleSheet("color: #5dade2; font-weight: bold; font-size: 11px;")
        elif val < 45:
            self.lbl_intake_clog.setText(f"AIR INTAKE CLOG: {val}% (DIRTY)")
            self.lbl_intake_clog.setStyleSheet("color: #f39c12; font-weight: bold; font-size: 11px;")
        else:
            self.lbl_intake_clog.setText(f"AIR INTAKE CLOG: {val}% (CHOKED!)")
            self.lbl_intake_clog.setStyleSheet("color: #ff2e2e; font-weight: bold; font-size: 11px;")

    def start_engine(self):
        if self.state == "TRIPPED":
            return
        if self.starter_power_cut:
            self.stop_reason = "START FAILED (STARTER NO POWER)"
            return
        if self.state in ("STOPPED", "SHUTDOWN") and self.rpm < 200:
            self.normal_shutdown_seq = False
            self.state = "CRANKING"
            self.stop_reason = "STARTING (SOLENOID LOCKED!)" if self.stop_solenoid_energized else "STARTING (ELECTRIC STARTER)"
            self.stall_guard_armed = False
            self.crank_timer = 0.0
            self.low_oil_timer = 0.0
            self._refresh_button_styles()

    def shutdown_engine(self):
        if self.state in ("CRANKING", "RUNNING") or self.rpm > 0.0:
            self.normal_shutdown_seq = True
            self.slider_throttle.setValue(0)
            self.clutch_engaged = False
            self.set_stop_solenoid(True, auto_sequence=True)
            self.state = "SHUTDOWN"
            self.stop_reason = "NORMAL SHUTDOWN (SOLENOID ACTIVE)"
            self._refresh_button_styles()

    def reset_alarms(self):
        self.alarm_overspeed = False
        self.alarm_low_oil = False
        self.alarm_high_egt = False
        self.alarm_high_cw = False
        self.low_oil_timer = 0.0
        self.normal_shutdown_seq = False
        self.solenoid_thermal_lockout = False
        self.solenoid_energize_timer = 0.0
        if self.state == "TRIPPED":
            self.state = "STOPPED" if self.rpm < 5 else "SHUTDOWN"
            self.stop_reason = "ALARM RESET"
        else:
            self.stop_reason = "NONE"
        self._refresh_button_styles()

    def toggle_clutch(self):
        if self.state == "RUNNING":
            self.clutch_engaged = not self.clutch_engaged
        else:
            self.clutch_engaged = False
        self._refresh_button_styles()

    def toggle_oil_fault(self):
        self.oil_fault_active = not self.oil_fault_active
        self._refresh_button_styles()

    def toggle_single_cylinder(self, idx):
        self.cyl_fuel_enabled[idx] = not self.cyl_fuel_enabled[idx]
        self._refresh_button_styles()

    def set_all_cylinders_on(self):
        self.cyl_fuel_enabled = [True] * self.num_cylinders
        self._refresh_button_styles()

    def cut_cylinders(self, num_cut):
        self.cyl_fuel_enabled = [True] * self.num_cylinders
        cut_indices = [1, 4] if num_cut == 2 else [1, 3, 5]
        for idx in cut_indices:
            self.cyl_fuel_enabled[idx] = False
        self._refresh_button_styles()

    def _trigger_auto_shutdown(self, reason):
        if self.state != "TRIPPED":
            self.normal_shutdown_seq = False
            self.state = "TRIPPED"
            self.stop_reason = reason
            self.slider_throttle.setValue(0)
            self.clutch_engaged = False
            self._refresh_button_styles()

    def _refresh_button_styles(self):
        for i, btn in enumerate(self.cyl_buttons):
            if self.cyl_fuel_enabled[i]:
                btn.setText(f"CYL #{i+1}: FUEL ON")
                btn.setStyleSheet("background-color: #27ae60; color: white;")
            else:
                btn.setText(f"CYL #{i+1}: CUT OFF")
                btn.setStyleSheet("background-color: #c0392b; color: white;")

        if self.solenoid_thermal_lockout:
            self.btn_stop_solenoid.setText("STOP SOLENOID: COIL TIMEOUT\n[Auto-Released >30s Protection]")
            self.btn_stop_solenoid.setStyleSheet("background-color: #d35400; color: white;")
        elif self.stop_solenoid_energized:
            rem = max(0.0, self.solenoid_max_duty_sec - self.solenoid_energize_timer)
            mode_lbl = "AUTO SHUTDOWN" if self.normal_shutdown_seq else "MANUAL / DO HOLD"
            self.btn_stop_solenoid.setText(f"STOP SOLENOID (24V): {mode_lbl}\n[Fuel Rack 0% | Auto-Off: {rem:4.1f}s]")
            self.btn_stop_solenoid.setStyleSheet("background-color: #e74c3c; color: white; border: 2px solid #f1c40f;")
        else:
            self.btn_stop_solenoid.setText("STOP SOLENOID (24V): OFF\n[Spring Return - Rack Open]")
            self.btn_stop_solenoid.setStyleSheet("background-color: #34495e; color: white;")

        if self.normal_shutdown_seq:
            self.btn_shutdown.setText("NORMAL SHUTDOWN ACTIVE\n(Holding Solenoid -> 0 RPM...)")
            self.btn_shutdown.setStyleSheet("background-color: #e67e22; color: white; border: 2px solid #f1c40f; font-size: 11px;")
        else:
            self.btn_shutdown.setText("NORMAL SHUTDOWN\n(Auto Stop Solenoid -> 0 RPM)")
            self.btn_shutdown.setStyleSheet("background-color: #922b21; color: white; font-size: 11px;")

        off_count = self.cyl_fuel_enabled.count(False)
        self.btn_all_on.setStyleSheet(f"background-color: {'#27ae60' if off_count == 0 else '#34495e'};")
        self.btn_cut2.setStyleSheet(f"background-color: {'#d35400' if off_count == 2 else '#34495e'};")
        self.btn_cut3.setStyleSheet(f"background-color: {'#c0392b' if off_count == 3 else '#34495e'};")

        if self.clutch_engaged:
            self.btn_clutch.setText("CLUTCH: ENGAGED (PROP ON)")
            self.btn_clutch.setStyleSheet("background-color: #27ae60;")
        else:
            self.btn_clutch.setText("CLUTCH: DISENGAGED")
            self.btn_clutch.setStyleSheet("background-color: #7f8c8d;")

        if self.oil_fault_active:
            self.btn_oil_fault.setText("OIL LEAK: ACTIVE (Click to Fix)")
            self.btn_oil_fault.setStyleSheet("background-color: #e74c3c;")
        else:
            self.btn_oil_fault.setText("TEST: SIMULATE OIL LEAK")
            self.btn_oil_fault.setStyleSheet("background-color: #8e44ad;")

    # --- Loop Fisika & Aktuator ---
    def _update_solenoid_and_rack(self, dt):
        if self.stop_solenoid_cmd and not self.solenoid_thermal_lockout:
            self.stop_solenoid_energized = True
            self.solenoid_energize_timer += dt
            if self.solenoid_energize_timer >= self.solenoid_max_duty_sec:
                self.stop_solenoid_energized = False
                self.stop_solenoid_cmd = False
                self.normal_shutdown_seq = False
                self.solenoid_thermal_lockout = True
                self.stop_reason = "SOLENOID COIL TIMEOUT (30s)"
            self._refresh_button_styles()
        else:
            self.stop_solenoid_energized = False
            if not self.stop_solenoid_cmd:
                self.solenoid_energize_timer = 0.0

        # Posisi Fuel Rack dipengaruhi Stop Solenoid & Bukaan Valve Supply Pump (Slot 0 Ch 0)
        valve_factor = self.fuel_supply_valve_pct / 100.0
        if self.stop_solenoid_energized or self.state in ("STOPPED", "SHUTDOWN", "TRIPPED") or valve_factor <= 0.02:
            target_rack = 0.0
        elif self.state == "CRANKING":
            target_rack = 45.0 * valve_factor
        else:
            raw_rack = min(100.0, 22.0 + 0.65 * self.throttle + 0.25 * self.engine_load_pct)
            target_rack = raw_rack * valve_factor

        self.fuel_rack_pos += (target_rack - self.fuel_rack_pos) * 18.0 * dt
        if self.fuel_rack_pos < 0.5:
            self.fuel_rack_pos = 0.0

    def _update_physics(self, dt):
        self._update_solenoid_and_rack(dt)

        if self.stop_solenoid_energized and self.state == "RUNNING":
            self.state = "SHUTDOWN"
            if not self.normal_shutdown_seq:
                self.stop_reason = "SHUTDOWN SOLENOID ACTIVATED"
            self.clutch_engaged = False
            self._refresh_button_styles()

        # Jika valve supply pump tertutup penuh (<= 5%), mesin kehabisan bahan bakar dan mati
        if self.fuel_supply_valve_pct <= 5.0 and self.state == "RUNNING":
            self.state = "SHUTDOWN"
            self.stop_reason = "FUEL SUPPLY VALVE CLOSED (S0C0)"
            self.clutch_engaged = False
            self._refresh_button_styles()

        active_cyls = sum(self.cyl_fuel_enabled) if self.fuel_rack_pos > 1.0 else 0
        active_ratio = active_cyls / float(self.num_cylinders)
        valve_factor = self.fuel_supply_valve_pct / 100.0
        clog_ratio = self.intake_clog_pct / 100.0

        if self.state == "RUNNING" and active_cyls < 2:
            self.state = "SHUTDOWN"
            self.stop_reason = "STALL (NO FUEL DELIVERY)"
            self.clutch_engaged = False
            self._refresh_button_styles()

        # Kalkulasi Beban Baling-Baling (Propeller Law)
        if self.clutch_engaged and self.state == "RUNNING":
            rpm_ratio = self.rpm / 1000.0
            pitch_factor = self.prop_pitch / 100.0
            self.engine_load_pct = min(100.0, (rpm_ratio ** 2) * 65.0 * pitch_factor)
            self.prop_power_kw = (rpm_ratio ** 3) * 2150.0 * pitch_factor
        else:
            self.engine_load_pct = 5.0 if self.state == "RUNNING" else 0.0
            self.prop_power_kw = 0.0

        # Tekanan Udara Bilas / Charge Air
        if self.rpm > 50:
            clean_boost = ((self.rpm / self.max_rpm) ** 1.6) * (0.6 + 1.4 * (self.engine_load_pct / 100.0))
            target_boost = clean_boost * (1.0 - clog_ratio * 1.35) - (clog_ratio * 0.35 * (self.rpm / self.max_rpm))
        else:
            target_boost = 0.0
        self.boost_pressure += (target_boost - self.boost_pressure) * 3.0 * dt

        if self.state == "STOPPED":
            self.rpm = 0.0
            self.stall_guard_armed = False

        elif self.state == "CRANKING":
            if self.starter_power_cut:
                self.state = "SHUTDOWN"
                self.stop_reason = "STARTER POWER CUT (DO3.2)"
            else:
                self.crank_timer += dt
                crank_cap = self.crank_target_rpm * (1.0 - clog_ratio * 0.35)
                self.rpm += (crank_cap - self.rpm) * 3.5 * dt
                if (
                    self.crank_timer >= 1.8
                    and self.rpm >= self.ignition_threshold_rpm
                    and active_cyls >= 3
                    and not self.stop_solenoid_energized
                    and self.fuel_supply_valve_pct > 15.0
                ):
                    self.state = "RUNNING"
                    self.stop_reason = "RUNNING NORMAL"
                    self.stall_guard_armed = False
                elif self.stop_solenoid_energized:
                    self.stop_reason = "CRANKING BLOCKED (SOLENOID ON)"
                elif self.fuel_supply_valve_pct <= 15.0:
                    self.stop_reason = "CRANKING BLOCKED (FUEL VLV CLOSED)"

        elif self.state == "RUNNING":
            air_starvation_factor = 1.0 - (clog_ratio ** 1.4) * 0.58
            valve_starvation_factor = 0.35 + 0.65 * valve_factor
            unloaded_target = (
                (self.idle_rpm + (self.throttle / 100.0) * (self.max_rpm - self.idle_rpm))
                * (0.45 + 0.55 * active_ratio)
                * air_starvation_factor
                * valve_starvation_factor
            )

            if self.clutch_engaged:
                torque_loss_mult = (1.0 + (clog_ratio ** 1.5) * 2.2) / max(0.35, valve_factor)
                prop_drag_drop = (self.engine_load_pct / 100.0) * (165.0 / max(0.35, active_ratio)) * torque_loss_mult
                target_rpm = max(250.0, unloaded_target - prop_drag_drop)
                inertia_factor = 1.1
            else:
                target_rpm = max(280.0, unloaded_target)
                inertia_factor = 2.4

            missing_cyls = self.num_cylinders - active_cyls
            choke_roughness = (clog_ratio ** 2) * 18.0 if clog_ratio > 0.4 else 0.0
            if missing_cyls > 0 or choke_roughness > 0:
                lope_freq = (self.rpm / 60.0) * 0.5
                roughness_amp = missing_cyls * 11.0 + choke_roughness
                oscillation = roughness_amp * math.sin(2 * math.pi * lope_freq * time.time())
                target_rpm += oscillation

            self.rpm += (target_rpm - self.rpm) * inertia_factor * dt

            if self.rpm >= 480.0:
                self.stall_guard_armed = True

            if self.stall_guard_armed and self.rpm < 330.0:
                self.state = "SHUTDOWN"
                self.stop_reason = "ENGINE STALL (FUEL/AIR STARVATION)" if (clog_ratio > 0.4 or valve_factor < 0.4) else "ENGINE STALL (OVERLOAD)"
                self.clutch_engaged = False
                self._refresh_button_styles()

        elif self.state in ("SHUTDOWN", "TRIPPED"):
            cut_drag = 62.0 if self.stop_solenoid_energized else 48.0
            self.rpm -= (cut_drag + self.rpm * 0.48) * dt
            if self.rpm <= 1.0:
                self.rpm = 0.0
                if self.state == "SHUTDOWN":
                    self.state = "STOPPED"
                    if self.normal_shutdown_seq:
                        self.normal_shutdown_seq = False
                        self.stop_solenoid_cmd = False
                        self.stop_solenoid_energized = False
                        self.solenoid_energize_timer = 0.0
                        self.stop_reason = "NORMAL SHUTDOWN COMPLETE"
                        self._refresh_button_styles()

        # Update sudut engkol & baling-baling
        deg_per_sec = (self.rpm / 60.0) * 360.0
        self.crank_angle = (self.crank_angle + deg_per_sec * dt) % 720.0
        if self.clutch_engaged:
            self.prop_angle = (self.prop_angle + (deg_per_sec / 3.0) * dt) % 360.0

        # Update EGT per silinder
        max_egt_current = 0.0
        for i in range(self.num_cylinders):
            if self.state == "RUNNING" and self.cyl_fuel_enabled[i] and self.fuel_rack_pos > 1.0:
                overload_comp = 1.0 + (self.num_cylinders - active_cyls) * 0.07
                base_egt = 260.0 + (self.rpm / self.max_rpm) * 140.0 + self.engine_load_pct * 1.4
                fuel_demand = 0.35 + 0.65 * (self.throttle / 100.0) + 0.4 * (self.engine_load_pct / 100.0)
                rich_mixture_heat = (clog_ratio ** 1.3) * 320.0 * fuel_demand
                target_egt = base_egt * overload_comp + rich_mixture_heat
            elif self.rpm > 20:
                target_egt = 65.0
            else:
                target_egt = 32.0

            self.cyl_egt[i] += (target_egt - self.cyl_egt[i]) * 0.8 * dt
            if self.cyl_egt[i] > max_egt_current:
                max_egt_current = self.cyl_egt[i]

        # Tekanan Oli & Suhu Pendingin (termasuk simulasi DO Slot 3 Ch 3 & Ch 4)
        normal_oil = (self.rpm / self.idle_rpm) * 3.8 if self.rpm > 10 else 0.0
        target_oil = normal_oil * 0.25 if self.oil_fault_active else normal_oil
        self.oil_pressure += (target_oil - self.oil_pressure) * 2.5 * dt

        if self.high_cw_fault_active:
            target_temp = 104.0
        elif self.state == "RUNNING":
            target_temp = 35.0 + (self.rpm / self.max_rpm) * 35.0 + (self.engine_load_pct / 100.0) * 22.0 + (clog_ratio * 14.0)
        else:
            target_temp = 32.0
        temp_rate = 1.4 if self.high_cw_fault_active else 0.15
        self.coolant_temp += (target_temp - self.coolant_temp) * temp_rate * dt

        # Evaluasi Sistem Proteksi & Alarm
        if self.rpm >= self.overspeed_trip_rpm:
            self.alarm_overspeed = True
            self._trigger_auto_shutdown("OVERSPEED TRIP (>1150 RPM)")

        if self.coolant_temp >= 90.0:
            self.alarm_high_cw = True
        if self.coolant_temp >= 102.0 and self.state == "RUNNING":
            self._trigger_auto_shutdown("HIGH C.W. TEMP TRIP (>102°C)")

        if self.state == "RUNNING":
            self.low_oil_timer += dt
            if self.low_oil_timer > 1.5:
                if self.oil_pressure < 1.8:
                    self.alarm_low_oil = True
                if self.oil_pressure < 1.2:
                    self._trigger_auto_shutdown("LOW OIL TRIP (<1.2 Bar)")

            if max_egt_current >= self.high_egt_alarm_c:
                self.alarm_high_egt = True
            if max_egt_current >= self.high_egt_trip_c:
                self._trigger_auto_shutdown(f"HIGH EGT TRIP (>{int(self.high_egt_trip_c)}°C)")

        # Kirim parameter ke Audio Generator (termasuk DO Slot 3 Ch 8 suara alarm ruangan)
        self.sound_gen.rpm = self.rpm
        self.sound_gen.state = self.state
        self.sound_gen.load_factor = self.engine_load_pct / 100.0
        self.sound_gen.intake_clog = clog_ratio
        self.sound_gen.fuel_rack_pos = self.fuel_rack_pos
        self.sound_gen.alarm_active = (
            self.alarm_overspeed
            or self.alarm_low_oil
            or self.alarm_high_egt
            or self.alarm_high_cw
            or self.do_room_alarm_sound
        )
        self.sound_gen.cyl_fuel_enabled = list(self.cyl_fuel_enabled)

    def _update_telemetry_ui(self):
        st_colors = {
            "STOPPED": "#95a5a6",
            "CRANKING": "#f39c12",
            "RUNNING": "#2ecc71",
            "SHUTDOWN": "#e67e22",
            "TRIPPED": "#ff2e2e"
        }
        self.lbl_status.setText(self.state)
        self.lbl_status.setStyleSheet(f"color: {st_colors[self.state]}; font-weight: bold; font-size: 12px;")

        self.lbl_rpm.setText(f"{self.rpm:6.1f} RPM  (Idle: 600)")
        self.lbl_rpm.setStyleSheet("color: #f1c40f; font-weight: bold; font-size: 12px;")

        if self.solenoid_thermal_lockout:
            self.lbl_solenoid_state.setText("COIL TIMEOUT (Auto-Off)")
            self.lbl_solenoid_state.setStyleSheet("color: #e67e22; font-weight: bold;")
        elif self.stop_solenoid_energized:
            self.lbl_solenoid_state.setText("ENERGIZED 24V (Rack 0%)")
            self.lbl_solenoid_state.setStyleSheet("color: #ff2e2e; font-weight: bold;")
        else:
            self.lbl_solenoid_state.setText(f"IDLE (Rack {int(self.fuel_rack_pos)}%)")
            self.lbl_solenoid_state.setStyleSheet("color: #2ecc71; font-weight: bold;")

        v_pct = self.fuel_supply_valve_pct
        v_col = "#2ecc71" if v_pct > 60 else ("#f39c12" if v_pct > 15 else "#ff2e2e")
        self.lbl_fuel_valve.setText(f"{v_pct:5.1f} % ({'OPEN' if v_pct > 50 else ('THROTTLED' if v_pct > 5 else 'CLOSED')})")
        self.lbl_fuel_valve.setStyleSheet(f"color: {v_col}; font-weight: bold;")

        active_cyls = sum(self.cyl_fuel_enabled) if self.fuel_rack_pos > 1.0 else 0
        cyl_col = "#2ecc71" if active_cyls == self.num_cylinders else ("#ff2e2e" if self.stop_solenoid_energized else "#f39c12")
        if self.stop_solenoid_energized:
            mode_tag = "ZERO DELIVERY"
        elif active_cyls == self.num_cylinders:
            mode_tag = "NORMAL"
        else:
            mode_tag = f"MISFIRE ({self.num_cylinders - active_cyls} CUT)"
        self.lbl_active_cyl.setText(f"{active_cyls} / {self.num_cylinders}  ({mode_tag})")
        self.lbl_active_cyl.setStyleSheet(f"color: {cyl_col}; font-weight: bold;")

        self.lbl_prop_load.setText(f"{self.engine_load_pct:5.1f} %  ({int(self.prop_power_kw)} kW)")
        self.lbl_prop_load.setStyleSheet("color: #1abc9c; font-weight: bold;")

        if self.boost_pressure < -0.05:
            boost_tag = "VACUUM / CLOGGED"
            boost_col = "#ff2e2e"
        elif self.intake_clog_pct >= 30:
            boost_tag = "RESTRICTED"
            boost_col = "#f39c12"
        else:
            boost_tag = "NORMAL"
            boost_col = "#5dade2"
        self.lbl_boost.setText(f"{self.boost_pressure:+5.2f} Bar ({boost_tag})")
        self.lbl_boost.setStyleSheet(f"color: {boost_col}; font-weight: bold;")

        oil_col = "#ff2e2e" if (self.oil_pressure < 1.8 and self.state == "RUNNING") else "#3498db"
        self.lbl_oil.setText(f"{self.oil_pressure:4.1f} Bar")
        self.lbl_oil.setStyleSheet(f"color: {oil_col}; font-weight: bold;")

        cw_col = "#ff2e2e" if self.coolant_temp >= 90.0 else "#e67e22"
        self.lbl_temp.setText(f"{self.coolant_temp:4.1f} °C")
        self.lbl_temp.setStyleSheet(f"color: {cw_col}; font-weight: bold;")

        event_col = "#ff2e2e" if ("TRIP" in self.stop_reason or "STALL" in self.stop_reason or "SOLENOID" in self.stop_reason or "CUT" in self.stop_reason) else "#bdc3c7"
        self.lbl_stop_cause.setText(self.stop_reason)
        self.lbl_stop_cause.setStyleSheet(f"color: {event_col}; font-weight: bold;")

        # Indikator Alarm (gabungan proteksi internal & perintah DO Slot 3 Ch 5 / Ch 6)
        if self.alarm_overspeed:
            self.ind_overspeed.setText("OVERSPEED (>1150 RPM) — ALARM / TRIP!")
            self.ind_overspeed.setStyleSheet("background-color: #c0392b; color: white; border: 1px solid #ecf0f1; border-radius: 5px; font-weight: bold;")
        else:
            self.ind_overspeed.setText("OVERSPEED (>1150 RPM) — NORMAL")
            self.ind_overspeed.setStyleSheet("background-color: #1e3d2f; color: #2ecc71; border: 1px solid #27ae60; border-radius: 5px; font-weight: bold;")

        if self.alarm_low_oil or self.do_ind_low_oil:
            self.ind_low_oil.setText("LOW LUBE OIL (<1.8 Bar) — ALARM!")
            self.ind_low_oil.setStyleSheet("background-color: #c0392b; color: white; border: 1px solid #ecf0f1; border-radius: 5px; font-weight: bold;")
        else:
            self.ind_low_oil.setText("LOW LUBE OIL (<1.8 Bar) — NORMAL")
            self.ind_low_oil.setStyleSheet("background-color: #1e3d2f; color: #2ecc71; border: 1px solid #27ae60; border-radius: 5px; font-weight: bold;")

        if self.alarm_high_cw or self.do_ind_high_cw:
            self.ind_high_cw.setText("HIGH C.W. TEMP (>90°C) — ALARM!")
            self.ind_high_cw.setStyleSheet("background-color: #c0392b; color: white; border: 1px solid #ecf0f1; border-radius: 5px; font-weight: bold;")
        else:
            self.ind_high_cw.setText("HIGH C.W. TEMP (>90°C) — NORMAL")
            self.ind_high_cw.setStyleSheet("background-color: #1e3d2f; color: #2ecc71; border: 1px solid #27ae60; border-radius: 5px; font-weight: bold;")

        if self.alarm_high_egt:
            self.ind_high_egt.setText("HIGH EXH TEMP (>560°C) — ALARM!")
            self.ind_high_egt.setStyleSheet("background-color: #c0392b; color: white; border: 1px solid #ecf0f1; border-radius: 5px; font-weight: bold;")
        else:
            self.ind_high_egt.setText("HIGH EXH TEMP (>560°C) — NORMAL")
            self.ind_high_egt.setStyleSheet("background-color: #1e3d2f; color: #2ecc71; border: 1px solid #27ae60; border-radius: 5px; font-weight: bold;")

    def _update_loop(self):
        now = time.time()
        dt = min(now - self.last_time, 0.05)
        self.last_time = now

        self._update_physics(dt)
        self._push_telemetry_to_adam()
        self._update_telemetry_ui()
        self.canvas.update()

    def closeEvent(self, event):
        self.timer.stop()
        self.sound_gen.stop()
        pygame.mixer.quit()
        if self.modbus_server.isRunning():
            self.modbus_server.terminate()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    adam_server = ModbusServerThread(host="0.0.0.0", port=502)
    adam_server.start()

    window = MarineEngineMainWindow(adam_server)
    window.show()
    sys.exit(app.exec())