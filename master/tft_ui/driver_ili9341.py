# ==============================================================================
#  Rack Master v5.0 - 2.8" 320×240 ILI9341 + XPT2046 雙獨立 SPI 驅動模組
#  100% 全腳位分開零共用、嚴格避開既有繼電器 (BCM 17 / 27 / 22)：
#    LCD  (獨立 SPI0 /dev/spidev0.0, 32 MHz):
#      CS=BCM8(Pin24), SDI/MOSI=BCM10(Pin19), SDO/MISO=BCM9(Pin21), SCK=BCM11(Pin23)
#      DC=BCM24(Pin18), RST=BCM25(Pin22), LED_PWM=BCM12(Pin32, 硬體 PWM0)
#    觸控 (獨立 SPI1 /dev/spidev1.0,  2 MHz, 需 dtoverlay=spi1-1cs):
#      T_CS=BCM18(Pin12), T_DO/MISO=BCM19(Pin35), T_DIN/MOSI=BCM20(Pin38),
#      T_CLK=BCM21(Pin40), T_IRQ=BCM23(Pin16)
# ==============================================================================

import os
import json
import time
import struct
import logging
from typing import Optional, Tuple

CAL_FILE = os.path.expanduser("~/.rack-tft-cal.json")

logger = logging.getLogger("RackMaster.TFTDriver")

# LCD 顯示獨立腳位 (SPI0 /dev/spidev0.0)
LCD_SPI_BUS = 0
LCD_SPI_DEV = 0
PIN_LCD_CS = 8       # Pin 24 (SPI0_CE0)
PIN_LCD_MISO = 9     # Pin 21 (SPI0_MISO / SDO)
PIN_LCD_MOSI = 10    # Pin 19 (SPI0_MOSI / SDI)
PIN_LCD_SCLK = 11    # Pin 23 (SPI0_SCLK / SCK)
PIN_DC = 24          # Pin 18 (DC / RS)
PIN_RST = 25         # Pin 22 (RESET)
PIN_BL_PWM = 12      # Pin 32 (LED 背光硬體 PWM0，避開 SPI1_CE0 BCM18)

# Touch 觸控獨立腳位 (SPI1 /dev/spidev1.0 — 需於 config.txt 啟用 dtoverlay=spi1-1cs)
TOUCH_SPI_BUS = 1
TOUCH_SPI_DEV = 0
PIN_TOUCH_CS = 18    # Pin 12 (SPI1_CE0 / T_CS)
PIN_TOUCH_MISO = 19  # Pin 35 (SPI1_MISO / T_DO)
PIN_TOUCH_MOSI = 20  # Pin 38 (SPI1_MOSI / T_DIN)
PIN_TOUCH_SCLK = 21  # Pin 40 (SPI1_SCLK / T_CLK)
PIN_T_IRQ = 23       # Pin 16 (T_IRQ 低電平中斷)

ALL_LCD_PINS = (PIN_LCD_CS, PIN_LCD_MISO, PIN_LCD_MOSI, PIN_LCD_SCLK, PIN_DC, PIN_RST, PIN_BL_PWM)
ALL_TOUCH_PINS = (PIN_TOUCH_CS, PIN_TOUCH_MISO, PIN_TOUCH_MOSI, PIN_TOUCH_SCLK, PIN_T_IRQ)

WIDTH = 320
HEIGHT = 240


def pil_to_rgb565_bytes(img) -> bytes:
    """將 320×240 Pillow RGB 影像轉為 ILI9341 大端序 RGB565 位元組流"""
    rgb = img.convert("RGB")
    try:
        import numpy as np
        arr = np.asarray(rgb, dtype=np.uint16)
        r = (arr[:, :, 0] & 0xF8) << 8
        g = (arr[:, :, 1] & 0xFC) << 3
        b = arr[:, :, 2] >> 3
        rgb565 = (r | g | b).astype(">u2")
        return rgb565.tobytes()
    except Exception:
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
    """支援 Raspberry Pi 4 雙獨立硬體匯流排 (LCD=SPI0, Touch=SPI1)，無硬體時自動降級模擬模式"""

    def __init__(
        self,
        dc_pin: int = PIN_DC,
        rst_pin: int = PIN_RST,
        irq_pin: int = PIN_T_IRQ,
        bl_pin: int = PIN_BL_PWM,
        lcd_spi_bus: int = LCD_SPI_BUS,
        lcd_spi_dev: int = LCD_SPI_DEV,
        touch_spi_bus: int = TOUCH_SPI_BUS,
        touch_spi_dev: int = TOUCH_SPI_DEV,
        spi_speed_hz: int = 32_000_000,
    ):
        self.dc_pin = dc_pin
        self.rst_pin = rst_pin
        self.irq_pin = irq_pin
        self.bl_pin = bl_pin
        self.lcd_spi_bus = lcd_spi_bus
        self.lcd_spi_dev = lcd_spi_dev
        self.touch_spi_bus = touch_spi_bus
        self.touch_spi_dev = touch_spi_dev
        self.spi_speed_hz = spi_speed_hz
        self.hw_ready = False
        self._spi_lcd = None
        self._spi_touch = None
        self._gpio = None
        self._pwm = None
        self.brightness = 100

        # XPT2046 橫向 (MADCTL=0x28, 320×240 Landscape) 座標映射與校準邊界
        # 紅板 2.8" ILI9341 轉橫向 90° 後：0x90 為橫向 X、0xD0 為縱向 Y
        self.swap_xy = True
        self.invert_x = True
        self.invert_y = True
        self.cal_x_min, self.cal_x_max = 240, 3880
        self.cal_y_min, self.cal_y_max = 240, 3880
        self._load_calibration()

        self._try_init_hardware()

    def _load_calibration(self):
        try:
            if os.path.isfile(CAL_FILE):
                with open(CAL_FILE, "r", encoding="utf-8") as f:
                    c = json.load(f)
                self.cal_x_min = int(c.get("cal_x_min", self.cal_x_min))
                self.cal_x_max = int(c.get("cal_x_max", self.cal_x_max))
                self.cal_y_min = int(c.get("cal_y_min", self.cal_y_min))
                self.cal_y_max = int(c.get("cal_y_max", self.cal_y_max))
                self.swap_xy = bool(c.get("swap_xy", self.swap_xy))
                self.invert_x = bool(c.get("invert_x", self.invert_x))
                self.invert_y = bool(c.get("invert_y", self.invert_y))
        except Exception:
            pass

    def save_calibration(self):
        try:
            with open(CAL_FILE, "w", encoding="utf-8") as f:
                json.dump({
                    "cal_x_min": self.cal_x_min,
                    "cal_x_max": self.cal_x_max,
                    "cal_y_min": self.cal_y_min,
                    "cal_y_max": self.cal_y_max,
                    "swap_xy": self.swap_xy,
                    "invert_x": self.invert_x,
                    "invert_y": self.invert_y,
                }, f, indent=2)
        except Exception:
            pass

    def apply_4point_calibration(self, pts: list):
        """由 4 角落實測原始座標 [TL, TR, BR, BL] 精算邊界與方向並寫入檔案"""
        if len(pts) != 4:
            return
        tl, tr, br, bl = pts
        left_x = (tl[0] + bl[0]) / 2.0
        right_x = (tr[0] + br[0]) / 2.0
        top_y = (tl[1] + tr[1]) / 2.0
        bot_y = (bl[1] + br[1]) / 2.0
        self.invert_x = left_x > right_x
        self.invert_y = top_y > bot_y
        # 十字準星位於距邊緣 24px (約 8%~10%)，外推至完整 0..320 / 0..240 邊界
        dx = abs(right_x - left_x)
        dy = abs(bot_y - top_y)
        pad_x = dx * 0.085
        pad_y = dy * 0.115
        self.cal_x_min = max(50, int(min(left_x, right_x) - pad_x))
        self.cal_x_max = min(4050, int(max(left_x, right_x) + pad_x))
        self.cal_y_min = max(50, int(min(top_y, bot_y) - pad_y))
        self.cal_y_max = min(4050, int(max(top_y, bot_y) + pad_y))
        self.save_calibration()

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
            self._spi_lcd.open(self.lcd_spi_bus, self.lcd_spi_dev)  # 獨立 SPI0 CE0 (BCM 8/9/10/11)
            self._spi_lcd.max_speed_hz = self.spi_speed_hz
            self._spi_lcd.mode = 0

            self._spi_touch = spidev.SpiDev()
            self._spi_touch.open(self.touch_spi_bus, self.touch_spi_dev)  # 獨立 SPI1 CE0 (BCM 18/19/20/21)
            self._spi_touch.max_speed_hz = 2_000_000
            self._spi_touch.mode = 0

            self._init_ili9341()
            self.hw_ready = True
            logger.info("✓ ILI9341 (SPI0) + XPT2046 (SPI1) 獨立匯流排硬體初始化完成 (320×240 Landscape)")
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

    def read_raw_touch(self) -> Optional[Tuple[int, int]]:
        """讀取 XPT2046 經 3 次中位數濾波與 swap_xy 後的原始座標 (ux, uy)"""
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
        return (my, mx) if self.swap_xy else (mx, my)

    def read_touch(self) -> Optional[Tuple[int, int]]:
        """讀取 XPT2046 觸控點並映射為 320×240 畫面像素座標"""
        raw = self.read_raw_touch()
        if not raw:
            return None
        ux, uy = raw
        nx = (ux - self.cal_x_min) / max(1, self.cal_x_max - self.cal_x_min)
        ny = (uy - self.cal_y_min) / max(1, self.cal_y_max - self.cal_y_min)
        if self.invert_x:
            nx = 1.0 - nx
        if self.invert_y:
            ny = 1.0 - ny
        px = int(nx * WIDTH)
        py = int(ny * HEIGHT)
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
