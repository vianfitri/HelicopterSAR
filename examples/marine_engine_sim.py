import sys
import math
import time
import threading
import numpy as np
import pygame

# Inisialisasi Pygame & Audio Mixer Stereo 44.1 kHz
SAMPLE_RATE = 44100
pygame.init()
pygame.mixer.quit()
pygame.mixer.init(frequency=SAMPLE_RATE, size=-16, channels=2, buffer=1024)

WIDTH, HEIGHT = 1080, 720
screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("Marine Diesel Engine 7-Cylinder Simulator — Selectable Cylinder Fuel Control")
clock = pygame.time.Clock()

FONT_TITLE = pygame.font.SysFont("consolas", 17, bold=True)
FONT_BOLD = pygame.font.SysFont("consolas", 14, bold=True)
FONT_REG = pygame.font.SysFont("consolas", 13)
FONT_SMALL = pygame.font.SysFont("consolas", 11, bold=True)


class EngineSoundGenerator:
    """Sintesis suara diesel 7-silinder berbasis sudut engkol 720° per silinder."""
    def __init__(self, cylinder_phase_deg):
        self.running = True
        self.rpm = 0.0
        self.load_factor = 0.0
        self.state = "STOPPED"
        self.alarm_active = False

        self.cyl_fuel_enabled = [True] * 7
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
                compression_pulse = 0.30 * (np.sin(3.5 * cycle_angles) ** 3)
                signal += starter_whir + compression_pulse
            else:
                load_boost = 1.0 + 0.45 * self.load_factor
                combustion_wave = np.zeros(num_samples, dtype=np.float64)

                for i in range(7):
                    local_angle = (cycle_angles + self.cyl_phase_rad[i]) % (4 * np.pi)
                    pumping_thump = 0.05 * np.cos(local_angle)

                    if self.cyl_fuel_enabled[i]:
                        fire_env = np.exp(-local_angle * 3.5) * (local_angle < 2.2)
                        pulse = fire_env * (
                            0.60 * np.sin(local_angle * 5.0)
                            + 0.32 * np.sin(local_angle * 10.0)
                            + 0.18 * np.random.normal(0, 0.35, num_samples)
                        )
                        combustion_wave += load_boost * pulse + pumping_thump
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


class MarineEnginePygameSim:
    def __init__(self):
        self.num_cylinders = 7
        self.idle_rpm = 600.0
        self.max_rpm = 1220.0
        self.overspeed_trip_rpm = 1150.0
        self.crank_target_rpm = 180.0
        self.ignition_threshold_rpm = 150.0
        self.stall_guard_armed = False

        # Firing order 7-silinder 4-tak: 1-3-5-7-6-4-2
        self.firing_order = [1, 3, 5, 7, 6, 4, 2]
        self.cylinder_phase_deg = [0.0] * 7
        for step, cyl_num in enumerate(self.firing_order):
            self.cylinder_phase_deg[cyl_num - 1] = (step * (720.0 / 7.0)) % 720.0

        # Semua 7 silinder aktif secara default (tidak ada yang terputus otomatis)
        self.cyl_fuel_enabled = [True] * 7
        self.cyl_egt = [32.0] * 7
        self.cyl_btn_rects = []

        self.state = "STOPPED"
        self.rpm = 0.0
        self.crank_angle = 0.0
        self.prop_angle = 0.0
        self.throttle = 0.0
        self.prop_pitch = 100.0
        self.clutch_engaged = False

        self.oil_pressure = 0.0
        self.oil_fault_active = False
        self.coolant_temp = 32.0
        self.engine_load_pct = 0.0
        self.prop_power_kw = 0.0
        self.crank_timer = 0.0
        self.low_oil_timer = 0.0

        self.alarm_overspeed = False
        self.alarm_low_oil = False
        self.trip_reason = "NONE"

        # UI Hitboxes
        self.btn_start = pygame.Rect(30, 425, 195, 44)
        self.btn_shutdown = pygame.Rect(30, 478, 195, 44)
        self.btn_reset = pygame.Rect(30, 531, 195, 40)

        # 3 Tombol Mode Silinder: ALL ON | CUT 3 | CUT 4
        self.btn_all_on = pygame.Rect(30, 582, 62, 46)
        self.btn_cut3 = pygame.Rect(96, 582, 62, 46)
        self.btn_cut4 = pygame.Rect(162, 582, 63, 46)

        self.btn_clutch = pygame.Rect(245, 582, 215, 46)
        self.btn_oil_fault = pygame.Rect(820, 582, 225, 46)

        self.slider_throttle = pygame.Rect(280, 435, 24, 125)
        self.slider_pitch = pygame.Rect(380, 435, 24, 125)
        self.dragging_slider = None

        self.sound_gen = EngineSoundGenerator(self.cylinder_phase_deg)

    def start_engine(self):
        if self.state == "TRIPPED":
            return
        if self.state in ("STOPPED", "SHUTDOWN") and self.rpm < 200:
            # Pastikan saat start semua 7 silinder aktif agar running normal terlebih dahulu
            self.cyl_fuel_enabled = [True] * 7
            self.state = "CRANKING"
            self.crank_timer = 0.0
            self.low_oil_timer = 0.0

    def shutdown_engine(self):
        if self.state in ("CRANKING", "RUNNING"):
            self.state = "SHUTDOWN"
            self.throttle = 0.0
            self.clutch_engaged = False

    def toggle_clutch(self):
        if self.state == "RUNNING":
            self.clutch_engaged = not self.clutch_engaged
        else:
            self.clutch_engaged = False

    def reset_alarms(self):
        self.alarm_overspeed = False
        self.alarm_low_oil = False
        self.trip_reason = "NONE"
        self.low_oil_timer = 0.0
        if self.state == "TRIPPED":
            self.state = "STOPPED" if self.rpm < 5 else "SHUTDOWN"

    def _trigger_auto_shutdown(self, reason):
        if self.state != "TRIPPED":
            self.state = "TRIPPED"
            self.trip_reason = reason
            self.throttle = 0.0
            self.clutch_engaged = False

    def set_all_cylinders_on(self):
        """Mengaktifkan bahan bakar untuk semua 7 silinder."""
        self.cyl_fuel_enabled = [True] * 7

    def cut_cylinders(self, num_cut):
        """Memutus pasokan bahan bakar pada sejumlah silinder tertentu (3 atau 4)."""
        self.cyl_fuel_enabled = [True] * 7
        cut_indices = [1, 3, 5] if num_cut == 3 else [1, 2, 4, 6]
        for idx in cut_indices:
            self.cyl_fuel_enabled[idx] = False

    def handle_events(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.sound_gen.stop()
                pygame.quit()
                sys.exit()

            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                pos = event.pos
                # Toggle individual per silinder
                for idx, rect in enumerate(self.cyl_btn_rects):
                    if rect.collidepoint(pos):
                        self.cyl_fuel_enabled[idx] = not self.cyl_fuel_enabled[idx]

                if self.btn_start.collidepoint(pos):
                    self.start_engine()
                elif self.btn_shutdown.collidepoint(pos):
                    self.shutdown_engine()
                elif self.btn_reset.collidepoint(pos):
                    self.reset_alarms()
                elif self.btn_all_on.collidepoint(pos):
                    self.set_all_cylinders_on()
                elif self.btn_cut3.collidepoint(pos):
                    self.cut_cylinders(3)
                elif self.btn_cut4.collidepoint(pos):
                    self.cut_cylinders(4)
                elif self.btn_clutch.collidepoint(pos):
                    self.toggle_clutch()
                elif self.btn_oil_fault.collidepoint(pos):
                    self.oil_fault_active = not self.oil_fault_active
                elif self.slider_throttle.inflate(20, 10).collidepoint(pos):
                    self.dragging_slider = "throttle"
                    self._update_slider_from_mouse(pos[1])
                elif self.slider_pitch.inflate(20, 10).collidepoint(pos):
                    self.dragging_slider = "pitch"
                    self._update_slider_from_mouse(pos[1])

            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                self.dragging_slider = None

            elif event.type == pygame.MOUSEMOTION and self.dragging_slider:
                self._update_slider_from_mouse(event.pos[1])

            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_UP:
                    self.throttle = min(100.0, self.throttle + 5.0)
                elif event.key == pygame.K_DOWN:
                    self.throttle = max(0.0, self.throttle - 5.0)
                elif event.key == pygame.K_c:
                    self.toggle_clutch()
                elif event.key == pygame.K_0:
                    self.set_all_cylinders_on()
                elif pygame.K_1 <= event.key <= pygame.K_7:
                    idx = event.key - pygame.K_1
                    self.cyl_fuel_enabled[idx] = not self.cyl_fuel_enabled[idx]

    def _update_slider_from_mouse(self, mouse_y):
        if self.dragging_slider == "throttle":
            ratio = 1.0 - (mouse_y - self.slider_throttle.top) / self.slider_throttle.height
            self.throttle = max(0.0, min(100.0, ratio * 100.0))
        elif self.dragging_slider == "pitch":
            ratio = 1.0 - (mouse_y - self.slider_pitch.top) / self.slider_pitch.height
            self.prop_pitch = 50.0 + max(0.0, min(1.0, ratio)) * 80.0

    def update_physics(self, dt):
        active_cyls = sum(self.cyl_fuel_enabled)
        active_ratio = active_cyls / 7.0

        # Stall jika kurang dari 2 silinder menyala saat RUNNING
        if self.state == "RUNNING" and active_cyls < 2:
            self.state = "SHUTDOWN"
            self.clutch_engaged = False

        if self.clutch_engaged and self.state == "RUNNING":
            rpm_ratio = self.rpm / 1000.0
            pitch_factor = self.prop_pitch / 100.0
            self.engine_load_pct = min(100.0, (rpm_ratio ** 2) * 65.0 * pitch_factor)
            self.prop_power_kw = (rpm_ratio ** 3) * 2500.0 * pitch_factor
        else:
            self.engine_load_pct = 5.0 if self.state == "RUNNING" else 0.0
            self.prop_power_kw = 0.0

        if self.state == "STOPPED":
            self.rpm = 0.0
            self.stall_guard_armed = False

        elif self.state == "CRANKING":
            self.crank_timer += dt
            self.rpm += (self.crank_target_rpm - self.rpm) * 3.5 * dt
            if self.crank_timer >= 1.8 and self.rpm >= self.ignition_threshold_rpm and active_cyls >= 3:
                self.state = "RUNNING"
                self.stall_guard_armed = False  # Belum aktif sampai RPM mencapai idle

        elif self.state == "RUNNING":
            unloaded_target = (self.idle_rpm + (self.throttle / 100.0) * (self.max_rpm - self.idle_rpm)) * (0.45 + 0.55 * active_ratio)

            if self.clutch_engaged:
                prop_drag_drop = (self.engine_load_pct / 100.0) * (165.0 / max(0.35, active_ratio))
                target_rpm = max(300.0, unloaded_target - prop_drag_drop)
                inertia_factor = 1.1
            else:
                target_rpm = max(360.0, unloaded_target)
                inertia_factor = 2.4

            missing_cyls = 7 - active_cyls
            if missing_cyls > 0:
                lope_freq = (self.rpm / 60.0) * 0.5
                roughness_amp = missing_cyls * 9.5
                oscillation = roughness_amp * math.sin(2 * math.pi * lope_freq * time.time())
                target_rpm += oscillation

            self.rpm += (target_rpm - self.rpm) * inertia_factor * dt

            # Aktifkan proteksi stall hanya setelah mesin berhasil naik melewati 480 RPM
            if self.rpm >= 480.0:
                self.stall_guard_armed = True

            # Mesin mati (stall) hanya jika sudah melewati fase start dan RPM jatuh di bawah 330 RPM
            if self.stall_guard_armed and self.rpm < 330.0:
                self.state = "SHUTDOWN"
                self.clutch_engaged = False

        elif self.state in ("SHUTDOWN", "TRIPPED"):
            self.rpm -= (48.0 + self.rpm * 0.45) * dt
            if self.rpm <= 1.0:
                self.rpm = 0.0
                if self.state == "SHUTDOWN":
                    self.state = "STOPPED"

        deg_per_sec = (self.rpm / 60.0) * 360.0
        self.crank_angle = (self.crank_angle + deg_per_sec * dt) % 720.0
        if self.clutch_engaged:
            self.prop_angle = (self.prop_angle + (deg_per_sec / 3.0) * dt) % 360.0

        # Update suhu gas buang (EGT) per silinder
        for i in range(7):
            if self.state == "RUNNING" and self.cyl_fuel_enabled[i]:
                overload_comp = 1.0 + (7 - active_cyls) * 0.06
                target_egt = (260.0 + (self.rpm / self.max_rpm) * 140.0 + self.engine_load_pct * 1.4) * overload_comp
            elif self.rpm > 20:
                target_egt = 65.0
            else:
                target_egt = 32.0
            self.cyl_egt[i] += (target_egt - self.cyl_egt[i]) * 0.8 * dt

        normal_oil = (self.rpm / self.idle_rpm) * 3.8 if self.rpm > 10 else 0.0
        target_oil = normal_oil * 0.25 if self.oil_fault_active else normal_oil
        self.oil_pressure += (target_oil - self.oil_pressure) * 2.5 * dt

        if self.state == "RUNNING":
            target_temp = 35.0 + (self.rpm / self.max_rpm) * 35.0 + (self.engine_load_pct / 100.0) * 22.0
        else:
            target_temp = 32.0
        self.coolant_temp += (target_temp - self.coolant_temp) * 0.15 * dt

        if self.rpm >= self.overspeed_trip_rpm:
            self.alarm_overspeed = True
            self._trigger_auto_shutdown("OVERSPEED (>1150 RPM)")

        if self.state == "RUNNING":
            self.low_oil_timer += dt
            if self.low_oil_timer > 1.5:
                if self.oil_pressure < 1.8:
                    self.alarm_low_oil = True
                if self.oil_pressure < 1.2:
                    self._trigger_auto_shutdown("LOW OIL (<1.2 Bar)")

        self.sound_gen.rpm = self.rpm
        self.sound_gen.state = self.state
        self.sound_gen.load_factor = self.engine_load_pct / 100.0
        self.sound_gen.alarm_active = (self.alarm_overspeed or self.alarm_low_oil)
        self.sound_gen.cyl_fuel_enabled = list(self.cyl_fuel_enabled)

    def draw_button(self, rect, text, bg_color, border_col=(236, 240, 241)):
        pygame.draw.rect(screen, bg_color, rect, border_radius=5)
        pygame.draw.rect(screen, border_col, rect, 2, border_radius=5)
        lines = text.split("\n")
        for idx, line in enumerate(lines):
            surf = FONT_SMALL.render(line, True, (255, 255, 255))
            y_offset = (idx - (len(lines) - 1) / 2) * 14
            screen.blit(surf, surf.get_rect(center=(rect.centerx, rect.centery + y_offset)))

    def draw(self):
        screen.fill((27, 38, 49))

        # Header
        pygame.draw.rect(screen, (17, 24, 32), (0, 0, WIDTH, 42))
        title = FONT_TITLE.render("MARINE 7-CYLINDER DIESEL SIMULATOR — SELECTABLE FUEL INJECTION", True, (0, 229, 255))
        screen.blit(title, title.get_rect(center=(WIDTH // 2, 21)))

        # Area Visualisasi Mesin
        engine_box = pygame.Rect(20, 52, WIDTH - 40, 355)
        pygame.draw.rect(screen, (15, 20, 25), engine_box)
        pygame.draw.rect(screen, (52, 73, 94), engine_box, 2)

        # Electric Starter & Flywheel
        starter_col = (243, 156, 18) if self.state == "CRANKING" else (52, 73, 94)
        pygame.draw.rect(screen, starter_col, (35, 215, 65, 48))
        pygame.draw.rect(screen, (236, 240, 241), (35, 215, 65, 48), 2)
        screen.blit(FONT_SMALL.render("STARTER", True, (255, 255, 255)), (44, 232))
        pinion_w = 14 if self.state == "CRANKING" else 5
        pygame.draw.rect(screen, (189, 195, 199), (100, 230, pinion_w, 18))

        pygame.draw.rect(screen, (127, 140, 141), (114, 185, 14, 108))
        screen.blit(FONT_SMALL.render("FLYWHEEL", True, (149, 165, 166)), (95, 300))

        # 7 Silinder
        start_x = 180
        spacing = 100
        crank_cy = 242
        crank_r = 26
        rod_len = 68
        piston_h = 30
        cyl_w = 50
        self.cyl_btn_rects = []

        for i in range(self.num_cylinders):
            cx = start_x + i * spacing
            deg = (self.crank_angle + self.cylinder_phase_deg[i]) % 720.0
            rad = math.radians(deg)
            fuel_ok = self.cyl_fuel_enabled[i]

            pin_x = cx + crank_r * math.sin(rad)
            pin_y = crank_cy - crank_r * math.cos(rad)
            piston_y = pin_y - math.sqrt(rod_len**2 - (pin_x - cx)**2)

            if 0 <= deg < 180:
                stroke = "POWER" if fuel_ok else "NO FUEL"
                if self.state == "RUNNING" and deg < 65 and fuel_ok:
                    c_col = (255, 87, 34)
                else:
                    c_col = (44, 30, 28) if fuel_ok else (22, 32, 42)
            elif 180 <= deg < 360:
                stroke = "EXHAUST"
                c_col = (59, 59, 59)
            elif 360 <= deg < 540:
                stroke = "INTAKE"
                c_col = (27, 79, 114)
            else:
                stroke = "COMP"
                c_col = (93, 64, 55) if self.rpm > 20 else (28, 40, 51)

            top_wall = 98
            if piston_y > top_wall:
                pygame.draw.rect(screen, c_col, (cx - cyl_w // 2, top_wall, cyl_w, piston_y - top_wall))
            pygame.draw.rect(screen, (127, 140, 141), (cx - cyl_w // 2, top_wall, cyl_w, 108), 2)

            pygame.draw.line(screen, (189, 195, 199), (cx, piston_y + piston_h // 2), (pin_x, pin_y), 4)
            pygame.draw.line(screen, (149, 165, 166), (cx, crank_cy), (pin_x, pin_y), 5)
            pygame.draw.circle(screen, (236, 240, 241), (cx, crank_cy), 4)
            pygame.draw.circle(screen, (231, 76, 60), (int(pin_x), int(pin_y)), 4)

            pygame.draw.rect(screen, (208, 211, 212), (cx - cyl_w // 2 + 3, piston_y, cyl_w - 6, piston_h))
            pygame.draw.rect(screen, (44, 62, 80), (cx - cyl_w // 2 + 3, piston_y, cyl_w - 6, piston_h), 2)

            lbl_col = (0, 229, 255) if fuel_ok else (231, 76, 60)
            screen.blit(FONT_SMALL.render(f"CYL #{i+1}", True, lbl_col), (cx - 22, 62))
            screen.blit(FONT_SMALL.render(stroke, True, (236, 240, 241) if fuel_ok else (231, 76, 60)), (cx - 24, 78))

            egt_col = (243, 156, 18) if self.cyl_egt[i] > 150 else (127, 140, 141)
            screen.blit(FONT_SMALL.render(f"EGT:{int(self.cyl_egt[i])}C", True, egt_col), (cx - 26, 322))

            btn_rect = pygame.Rect(cx - 34, 342, 68, 26)
            self.cyl_btn_rects.append(btn_rect)
            b_col = (39, 174, 96) if fuel_ok else (192, 57, 43)
            b_txt = "FUEL: ON" if fuel_ok else "CUT OFF"
            self.draw_button(btn_rect, b_txt, b_col)

        # Poros, Clutch & Propeller
        last_cx = start_x + (self.num_cylinders - 1) * spacing
        clutch_x = last_cx + 55
        prop_x = 980

        pygame.draw.line(screen, (149, 165, 166), (last_cx, crank_cy), (clutch_x, crank_cy), 6)
        clutch_col = (39, 174, 96) if self.clutch_engaged else (127, 140, 141)
        pygame.draw.rect(screen, clutch_col, (clutch_x, 218, 44, 48))
        pygame.draw.rect(screen, (236, 240, 241), (clutch_x, 218, 44, 48), 2)
        screen.blit(FONT_SMALL.render("CLUTCH", True, clutch_col), (clutch_x + 2, 200))

        gap = 0 if self.clutch_engaged else 8
        pygame.draw.line(screen, (189, 195, 199), (clutch_x + 44 + gap, crank_cy), (prop_x, crank_cy), 6)

        for b in range(4):
            brad = math.radians(self.prop_angle + b * 90)
            bx = prop_x + 18 * math.cos(brad)
            by = crank_cy + 48 * math.sin(brad)
            pygame.draw.line(screen, (243, 156, 18), (prop_x, crank_cy), (bx, by), 8)
        pygame.draw.circle(screen, (236, 240, 241), (prop_x, crank_cy), 8)
        screen.blit(FONT_SMALL.render("PROPELLER", True, (243, 156, 18)), (prop_x - 32, 300))

        # Panel Bawah: Kontrol Utama & Mode Silinder
        self.draw_button(self.btn_start, "START ENGINE\n(All 7 Cyls On)", (39, 174, 96))
        self.draw_button(self.btn_shutdown, "NORMAL SHUTDOWN\n(Fuel Cut-Off)", (192, 57, 43))
        self.draw_button(self.btn_reset, "RESET ALARM / TRIP", (41, 128, 185))

        off_count = self.cyl_fuel_enabled.count(False)
        self.draw_button(self.btn_all_on, "ALL 7\nON", (39, 174, 96) if off_count == 0 else (52, 73, 94))
        self.draw_button(self.btn_cut3, "CUT 3\nCYL", (211, 84, 0) if off_count == 3 else (52, 73, 94))
        self.draw_button(self.btn_cut4, "CUT 4\nCYL", (192, 57, 43) if off_count == 4 else (52, 73, 94))

        # Sliders & Clutch
        pygame.draw.rect(screen, (15, 20, 25), self.slider_throttle, border_radius=4)
        th_fill_h = int((self.throttle / 100.0) * self.slider_throttle.height)
        pygame.draw.rect(screen, (0, 229, 255), (self.slider_throttle.x, self.slider_throttle.bottom - th_fill_h, self.slider_throttle.width, th_fill_h), border_radius=4)
        screen.blit(FONT_SMALL.render(f"THR:{int(self.throttle)}%", True, (0, 229, 255)), (268, 415))

        pygame.draw.rect(screen, (15, 20, 25), self.slider_pitch, border_radius=4)
        pt_fill_h = int(((self.prop_pitch - 50.0) / 80.0) * self.slider_pitch.height)
        pygame.draw.rect(screen, (243, 156, 18), (self.slider_pitch.x, self.slider_pitch.bottom - pt_fill_h, self.slider_pitch.width, pt_fill_h), border_radius=4)
        screen.blit(FONT_SMALL.render(f"PITCH:{int(self.prop_pitch)}%", True, (243, 156, 18)), (364, 415))

        c_btn_text = "CLUTCH: ENGAGED (PROP ON)" if self.clutch_engaged else "CLUTCH: DISENGAGED"
        c_btn_col = (39, 174, 96) if self.clutch_engaged else (127, 140, 141)
        self.draw_button(self.btn_clutch, c_btn_text, c_btn_col)

        # Panel Telemetri
        tele_box = pygame.Rect(480, 420, 320, 212)
        pygame.draw.rect(screen, (21, 30, 39), tele_box, border_radius=6)
        pygame.draw.rect(screen, (52, 73, 94), tele_box, 2, border_radius=6)

        active_cyls = sum(self.cyl_fuel_enabled)
        st_cols = {"STOPPED": (149, 165, 166), "CRANKING": (243, 156, 18), "RUNNING": (46, 204, 113), "SHUTDOWN": (230, 126, 34), "TRIPPED": (255, 46, 46)}
        screen.blit(FONT_BOLD.render(f"STATUS     : {self.state}", True, st_cols[self.state]), (495, 434))
        screen.blit(FONT_BOLD.render(f"RPM        : {self.rpm:6.1f} RPM", True, (241, 196, 15)), (495, 465))

        cyl_col = (46, 204, 113) if active_cyls == 7 else (243, 156, 18)
        mode_tag = "NORMAL" if active_cyls == 7 else f"MISFIRE ({7 - active_cyls} CUT)"
        screen.blit(FONT_BOLD.render(f"ACTIVE CYL : {active_cyls}/7 ({mode_tag})", True, cyl_col), (495, 495))
        screen.blit(FONT_REG.render(f"PROP LOAD  : {self.engine_load_pct:5.1f}% ({int(self.prop_power_kw)} kW)", True, (26, 188, 156)), (495, 525))

        oil_col = (255, 46, 46) if (self.oil_pressure < 1.8 and self.state == "RUNNING") else (52, 152, 219)
        screen.blit(FONT_REG.render(f"LUBE OIL   : {self.oil_pressure:4.1f} Bar", True, oil_col), (495, 555))
        screen.blit(FONT_REG.render(f"COOLANT    : {self.coolant_temp:4.1f} C", True, (230, 126, 34)), (495, 585))

        # Panel Safety Alarm
        ov_col = (192, 57, 43) if self.alarm_overspeed else (30, 61, 47)
        ov_txt = "OVERSPEED (>1150)\nALARM / TRIP!" if self.alarm_overspeed else "OVERSPEED (>1150)\nNORMAL"
        self.draw_button(pygame.Rect(820, 420, 225, 50), ov_txt, ov_col)

        lo_col = (192, 57, 43) if self.alarm_low_oil else (30, 61, 47)
        lo_txt = "LOW OIL (<1.8 Bar)\nALARM / TRIP!" if self.alarm_low_oil else "LOW OIL (<1.8 Bar)\nNORMAL"
        self.draw_button(pygame.Rect(820, 480, 225, 50), lo_txt, lo_col)

        trip_col = (255, 46, 46) if self.trip_reason != "NONE" else (189, 195, 199)
        screen.blit(FONT_SMALL.render(f"TRIP: {self.trip_reason}", True, trip_col), (820, 550))

        fault_txt = "OIL LEAK: ACTIVE (Fix)" if self.oil_fault_active else "TEST: SIMULATE OIL LEAK"
        fault_col = (231, 76, 60) if self.oil_fault_active else (142, 68, 173)
        self.draw_button(self.btn_oil_fault, fault_txt, fault_col)

        # Bantuan Kontrol
        hint = FONT_SMALL.render("Mode Silinder: [ALL 7 ON] / [CUT 3 CYL] / [CUT 4 CYL] atau klik [FUEL: ON/CUT OFF] tiap silinder (Key 0 = All On, Key 1-7 = Toggle)", True, (149, 165, 166))
        screen.blit(hint, (30, 665))

        pygame.display.flip()

    def run(self):
        while True:
            dt = min(clock.tick(50) / 1000.0, 0.05)
            self.handle_events()
            self.update_physics(dt)
            self.draw()


if __name__ == "__main__":
    sim = MarineEnginePygameSim()
    sim.run()