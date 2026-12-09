import time
import logging
import shutil
import subprocess

logger = logging.getLogger("RackMaster.GPIO")

try:
    import RPi.GPIO as GPIO
    IS_RPI_GPIO = True
except (ImportError, RuntimeError):
    IS_RPI_GPIO = False

HAS_PINCTRL = bool(shutil.which("pinctrl"))
HAS_GPIOSET = bool(shutil.which("gpioset"))

logger.info(f"GPIO 驅動偵測: RPi.GPIO={IS_RPI_GPIO}, pinctrl={HAS_PINCTRL}, gpioset={HAS_GPIOSET}")

class GPIOController:
    def __init__(self, config: dict):
        self.enabled = config.get("enabled", True)
        self.short_press = config.get("press_duration_short", 0.5)
        self.long_press = config.get("press_duration_long", 5.0)
        self.pins = config.get("pins", {})

        if self.enabled:
            for dev, pin in self.pins.items():
                logger.info(f"GPIO 初始化配置: 設備 {dev} -> BCM Pin {pin}")
                if HAS_PINCTRL:
                    try:
                        pin_i = int(pin)
                        # 初始設置為輸入高阻態 (或 op dh)，確保繼電器釋放
                        subprocess.run(["pinctrl", "set", str(pin_i), "ip", "pn"], check=False)
                    except Exception as e:
                        logger.warning(f"pinctrl 初始化 Pin {pin} 失敗: {e}")
                elif IS_RPI_GPIO:
                    try:
                        GPIO.setwarnings(False)
                        GPIO.setmode(GPIO.BCM)
                        GPIO.setup(pin, GPIO.OUT, initial=GPIO.HIGH)
                    except Exception as e:
                        logger.warning(f"RPi.GPIO 初始化 Pin {pin} 失敗: {e}")

    def pulse(self, device_id: str, duration: float) -> bool:
        """觸發特定設備的電源排針繼電器 (閉路吸合並於指定秒數後釋放)"""
        pin = self.pins.get(device_id)
        if pin is None:
            logger.warning(f"設備 {device_id} 未配置對應的 GPIO 引腳")
            return False

        logger.info(f"觸發 {device_id} (BCM Pin {pin}) 電源繼電器: 持續 {duration} 秒")

        if not self.enabled:
            time.sleep(duration)
            logger.info(f"[Disabled] 設備 {device_id} 模擬觸發完畢")
            return True

        if HAS_PINCTRL:
            try:
                pin_i = int(pin)
                # 繼電器通常低電平吸合 (op dl)，脈衝結束後恢復輸入高阻 (ip pn) 避免持續通電
                r1 = subprocess.run(["pinctrl", "set", str(pin_i), "op", "dl"], timeout=3)
                time.sleep(max(0.05, float(duration)))
                r2 = subprocess.run(["pinctrl", "set", str(pin_i), "ip", "pn"], timeout=3)
                return r1.returncode == 0 and r2.returncode == 0
            except Exception as e:
                logger.error(f"pinctrl 觸發 Pin {pin} 失敗: {e}")
                return False

        if IS_RPI_GPIO:
            try:
                GPIO.output(pin, GPIO.LOW)   # 繼電器吸合 (按下按鍵)
                time.sleep(duration)
                GPIO.output(pin, GPIO.HIGH)  # 繼電器釋放 (放開按鍵)
                return True
            except Exception as e:
                logger.error(f"RPi.GPIO 觸發 Pin {pin} 失敗: {e}")
                return False

        time.sleep(duration)
        logger.info(f"[Mock] 設備 {device_id} 電源鍵已模擬完成 (系統無原生 GPIO 工具)")
        return True

    def short_power_press(self, device_id: str) -> bool:
        """模擬點按開機鍵 (0.5 秒)"""
        return self.pulse(device_id, self.short_press)

    def long_power_press(self, device_id: str) -> bool:
        """模擬長按強制斷電 (5 秒)"""
        return self.pulse(device_id, self.long_press)
