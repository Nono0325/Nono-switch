# ==============================================================================
#  Rack Master v5.0 - 2.8" 320×240 ILI9341 + XPT2046 SPI 驅動模組
#  零衝突實機腳位（嚴格避開既有繼電器 BCM 17 / 27 / 22）：
#    SPI0: MOSI=BCM10, MISO=BCM9, SCLK=BCM11, LCD_CS=CE0(BCM8), TOUCH_CS=CE1(BCM7)
#    CTRL: DC=BCM24, RST=BCM25, T_IRQ=BCM23, LED_PWM=BCM18 (硬體 PWM 調光)
# ==============================================================================

import time
import struct
import logging
from typing import Optional, Tuple

logger = logging.getLogger("RackMaster.TFTDriver")

PIN_DC = 24
PIN_RST = 25
PIN_T_IRQ = 23
PIN_BL_PWM = 18

WIDTH = 320
HEIGHT = 240


def pil_to_rgb565_bytes(img) -> bytes:
    """將 320×240 Pillow RGB 影像轉為 ILI9341 大端序 RGB565 位元組流"""
    rgb = img.convert("RGB")
    raw = rgb.tobytes()
    out = bytearray(len(raw) // 3 * 2)
    j = 0
    for i in range(0, len(raw), 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        val = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out[j] = (val >> 8) & 0xFF
        out[j + 1] = val & 0xFF
        j += 2
    return bytes(out)


class ILI9341TouchDriver:
    """支援 Raspberry Pi 4 硬體 SPI0 實機驅動，無硬體時自動降級為模擬模式"""

    def __init__(
        self,
        dc_pin: int = PIN_DC,
        rst_pin: int = PIN_RST,
        irq_pin: int = PIN_T_IRQ,
        bl_pin: int = PIN_BL_PWM,
        spi_speed_hz: int = 32_000_000,
    ):
        self.dc_pin = dc_pin
        self.rst_pin = rst_pin
        self.irq_pin = irq_pin
        self.bl_pin = bl_pin
        self.spi_speed_hz = spi_speed_hz
        self.hw_ready = False
        self._spi_lcd = None
        self._spi_touch = None
        self._gpio = None
        self._pwm = None
        self.brightness = 100

        # XPT2046 校準邊界（可在實體安裝後微調）
        self.cal_x_min, self.cal_x_max = 260, 3850
        self.cal_y_min, self.cal_y_max = 260, 3850

        self._try_init_hardware()

    def _try_init_hardware(self):
        try:
            import spidev
            import RPi.GPIO as GPIO

            GPIO.setwarnings(False)
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.dc_pin, GPIO.OUT, initial=GPIO.LOW)
            GPIO.setup(self.rst_pin, GPIO.OUT, initial=GPIO.HIGH)
            GPIO.setup(self.irq_pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
            GPIO.setup(self.bl_pin, GPIO.OUT, initial=GPIO.HIGH)
            self._gpio = GPIO
            self._pwm = GPIO.PWM(self.bl_pin, 1000)
            self._pwm.start(100)

            self._spi_lcd = spidev.SpiDev()
            self._spi_lcd.open(0, 0)  # SPI0 CE0 (BCM 8)
            self._spi_lcd.max_speed_hz = self.spi_speed_hz
            self._spi_lcd.mode = 0

            self._spi_touch = spidev.SpiDev()
            self._spi_touch.open(0, 1)  # SPI0 CE1 (BCM 7)
            self._spi_touch.max_speed_hz = 2_000_000
            self._spi_touch.mode = 0

            self._init_ili9341()
            self.hw_ready = True
            logger.info("✓ ILI9341 + XPT2046 SPI0 硬體初始化完成 (320×240 Landscape)")
        except Exception as e:
            self.hw_ready = False
            logger.info(f"[TFTDriver] 未偵測到 Pi SPI 硬體，切換為離線模擬模式: {e}")

    def _cmd(self, cmd: int, data: bytes = b""):
        self._gpio.output(self.dc_pin, self._gpio.LOW)
        self._spi_lcd.xfer2([cmd])
        if data:
            self._gpio.output(self.dc_pin, self._gpio.HIGH)
            self._spi_lcd.xfer2(list(data))

    def _init_ili9341(self):
        # 硬體復位
        self._gpio.output(self.rst_pin, self._gpio.LOW)
        time.sleep(0.05)
        self._gpio.output(self.rst_pin, self._gpio.HIGH)
        time.sleep(0.12)

        self._cmd(0x01)  # Software reset
        time.sleep(0.12)
        self._cmd(0x28)  # Display OFF
        self._cmd(0xCF, b"\x00\xC1\x30")
        self._cmd(0xED, b"\x64\x03\x12\x81")
        self._cmd(0xE8, b"\x85\x00\x78")
        self._cmd(0xCB, b"\x39\x2C\x00\x34\x02")
        self._cmd(0xF7, b"\x20")
        self._cmd(0xEA, b"\x00\x00")
        self._cmd(0xC0, b"\x23")        # Power Control 1
        self._cmd(0xC1, b"\x10")        # Power Control 2
        self._cmd(0xC5, b"\x3E\x28")    # VCOM 1
        self._cmd(0xC7, b"\x86")        # VCOM 2
        self._cmd(0x36, b"\x28")        # MADCTL: Landscape 320x240 BGR
        self._cmd(0x3A, b"\x55")        # Pixel Format: 16-bit RGB565
        self._cmd(0xB1, b"\x00\x18")    # Frame Rate Control
        self._cmd(0xB6, b"\x08\x82\x27")
        self._cmd(0xF2, b"\x00")        # 3Gamma disable
        self._cmd(0x26, b"\x01")        # Gamma curve selected
        self._cmd(0x11)                 # Sleep OUT
        time.sleep(0.12)
        self._cmd(0x29)                 # Display ON

    def set_backlight(self, pct: int):
        self.brightness = max(0, min(100, int(pct)))
        if self._pwm is not None:
            self._pwm.ChangeDutyCycle(self.brightness)

    def display_image(self, img):
        if not self.hw_ready:
            return
        buf = pil_to_rgb565_bytes(img)
        self._cmd(0x2A, struct.pack(">HH", 0, WIDTH - 1))
        self._cmd(0x2B, struct.pack(">HH", 0, HEIGHT - 1))
        self._cmd(0x2C)
        self._gpio.output(self.dc_pin, self._gpio.HIGH)
        chunk = 4096
        for i in range(0, len(buf), chunk):
            self._spi_lcd.writebytes2(buf[i : i + chunk])

    def read_touch(self) -> Optional[Tuple[int, int]]:
        """讀取 XPT2046 觸控點並透過 3 次中位數濾波去抖動"""
        if not self.hw_ready:
            return None
        if self._gpio.input(self.irq_pin) == self._gpio.HIGH:
            return None
        xs, ys = [], []
        for _ in range(3):
            rx = self._spi_touch.xfer2([0xD0, 0x00, 0x00])
            ry = self._spi_touch.xfer2([0x90, 0x00, 0x00])
            raw_x = ((rx[1] << 8) | rx[2]) >> 3
            raw_y = ((ry[1] << 8) | ry[2]) >> 3
            if 50 < raw_x < 4050 and 50 < raw_y < 4050:
                xs.append(raw_x)
                ys.append(raw_y)
        if not xs:
            return None
        xs.sort()
        ys.sort()
        mx, my = xs[len(xs) // 2], ys[len(ys) // 2]
        px = int((mx - self.cal_x_min) / max(1, self.cal_x_max - self.cal_x_min) * WIDTH)
        py = int((my - self.cal_y_min) / max(1, self.cal_y_max - self.cal_y_min) * HEIGHT)
        return max(0, min(WIDTH - 1, px)), max(0, min(HEIGHT - 1, py))

    def close(self):
        if self._pwm is not None:
            try:
                self._pwm.stop()
            except Exception:
                pass
        for s in (self._spi_lcd, self._spi_touch):
            if s is not None:
                try:
                    s.close()
                except Exception:
                    pass
