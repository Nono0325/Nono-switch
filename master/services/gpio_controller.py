import time
import logging

logger = logging.getLogger("RackMaster.GPIO")

try:
    import RPi.GPIO as GPIO
    IS_RPI = True
except (ImportError, RuntimeError):
    IS_RPI = False
    logger.info("非樹莓派原生環境或未安裝 RPi.GPIO，GPIO 控制將使用 Mock 模擬模式")

class GPIOController:
    def __init__(self, config: dict):
        self.enabled = config.get("enabled", True)
        self.short_press = config.get("press_duration_short", 0.5)
        self.long_press = config.get("press_duration_long", 5.0)
        self.pins = config.get("pins", {})

        if IS_RPI and self.enabled:
            GPIO.setwarnings(False)
            GPIO.setmode(GPIO.BCM)
            for dev, pin in self.pins.items():
                # 繼電器通常高電平未觸發，低電平吸合閉路
                GPIO.setup(pin, GPIO.OUT, initial=GPIO.HIGH)
                logger.info(f"GPIO 初始化: 設備 {dev} -> BCM Pin {pin}")

    def pulse(self, device_id: str, duration: float) -> bool:
        """觸發特定設備的電源排針繼電器 (短路並於指定秒數後放開)"""
        pin = self.pins.get(device_id)
        if not pin:
            logger.warning(f"設備 {device_id} 未配置對應的 GPIO 引腳")
            return False

        logger.info(f"觸發 {device_id} (BCM {pin}) 實體電源鍵: 持續 {duration} 秒")

        if IS_RPI and self.enabled:
            GPIO.output(pin, GPIO.LOW)  # 繼電器吸合 (按下電源鍵)
            time.sleep(duration)
            GPIO.output(pin, GPIO.HIGH) # 繼電器釋放 (放開電源鍵)
        else:
            time.sleep(duration)
            logger.info(f"[Mock] 設備 {device_id} 電源鍵已模擬觸發完畢")

        return True

    def short_power_press(self, device_id: str) -> bool:
        """模擬點按開機鍵 (0.5 秒)"""
        return self.pulse(device_id, self.short_press)

    def long_power_press(self, device_id: str) -> bool:
        """模擬長按強制斷電 (5 秒)"""
        return self.pulse(device_id, self.long_press)
