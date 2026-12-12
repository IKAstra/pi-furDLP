"""DLPC3439 I²C adapter. Importing this module does not open a device."""
from __future__ import annotations

import time


class DlpProjector:
    def __init__(self, profile, *, bus=None, irq_ready=None):
        self.profile = profile
        self.bus = bus
        self.irq_ready = irq_ready
        self.ready = False
        self.last_status = None

    def _write(self, command, data):
        self.bus.write_i2c_block_data(self.profile.i2c_address, command, data)

    def _read_status(self):
        self.last_status = self.bus.read_i2c_block_data(self.profile.i2c_address, 0xD0, 1)[0]
        return self.last_status

    def initialize(self):
        if self.bus is None:
            from smbus2 import SMBus
            self.bus = SMBus(self.profile.i2c_bus)
        try:
            deadline = time.monotonic() + self.profile.projector_ready_timeout_s
            # HOST_IRQ is preferred. Without a wired IRQ, use a documented status-read fallback.
            while True:
                try:
                    if self.irq_ready is None or self.irq_ready():
                        status = self._read_status()
                        if status & 0x6A:
                            raise RuntimeError(f"光机报告错误状态：0x{status:02X}，未自动清错后继续")
                        if status & 0x81 == 0x81 and not status & 0x6A:
                            break
                except OSError:
                    pass  # Device may still be booting; retries remain bounded.
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"光机未就绪，最后状态={self.last_status!r}")
                time.sleep(0.05)
            self.off()
            self._write(0x16, [0x01])  # Keep a black curtain while configuring.
            p = self.profile
            size = [p.resolution_x & 255, p.resolution_x >> 8, p.resolution_y & 255, p.resolution_y >> 8]
            self._write(0x2E, size)
            self._write(0x07, [0x43])
            self._write(0x12, size)
            self._write(0x05, [0])
            self._write(0x50, [0])
            current = p.blue_current
            if type(current) is not int or not 0 <= current <= 1023:
                raise ValueError("必须先配置经过验证的光源电流码")
            self._write(0x54, [0, 0, 0, 0, current & 255, current >> 8])
            if p.led_readback:
                actual = self.bus.read_i2c_block_data(p.i2c_address, 0x55, 6)
                if actual != [0, 0, 0, 0, current & 255, current >> 8]:
                    raise RuntimeError("光源电流设置读回不符")
            self._write(0x1A, [0])  # Undo any frozen frame from older utilities.
            self._write(0x16, [0])  # Allow HDMI through, LEDs still off.
            status = self._read_status()
            if status & 0x81 != 0x81 or status & 0x6A:
                raise RuntimeError(f"光机配置后状态异常：0x{status:02X}")
            self.ready = True
        except BaseException:
            try:
                self.off()
            except Exception:
                pass
            raise

    def on(self):
        if not self.ready:
            raise RuntimeError("光机尚未初始化")
        self._write(0x52, [4])
        self._verify_led(4)

    def _verify_led(self, expected):
        if self.profile.led_readback:
            actual = self.bus.read_i2c_block_data(self.profile.i2c_address, 0x53, 1)
            if len(actual) != 1 or actual[0] & 7 != expected:
                raise RuntimeError("光源使能状态读回不符")

    def off(self):
        if self.bus is not None:
            self._write(0x52, [0])
            self._verify_led(0)

    def close(self):
        if self.bus is None:
            return
        try:
            self.off()
        finally:
            self.bus.close()
            self.bus = None
            self.ready = False
