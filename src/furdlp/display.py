"""Exact-size HDMI output; scaling a slice is never implicit."""
from __future__ import annotations


class PygameDisplay:
    def __init__(self, profile):
        self.profile = profile
        self.pygame = None
        self.screen = self.window = None

    def initialize(self):
        import os
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        os.environ["SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS"] = "0"
        import pygame
        self.pygame = pygame
        pygame.display.init()
        p = self.profile
        sizes = pygame.display.get_desktop_sizes()
        if p.display_index >= len(sizes):
            raise ValueError(f"找不到显示器 {p.display_index}；已检测到 {sizes}")
        expected = (p.resolution_x, p.resolution_y)
        if tuple(sizes[p.display_index]) != expected:
            raise ValueError(f"光机显示器必须设为 {expected}，当前为 {sizes[p.display_index]}")
        self.screen = pygame.display.set_mode(expected, pygame.FULLSCREEN, display=p.display_index)
        pygame.mouse.set_visible(False)
        self.black()
        if p.backend == "pi5-rp1":
            from pygame._sdl2.video import Window
            self.window = Window.from_display_module()
            # Drain the normal creation transitions before watching for changes.
            pygame.event.clear([pygame.WINDOWDISPLAYCHANGED, pygame.WINDOWHIDDEN, pygame.WINDOWMINIMIZED])
            self._check_window()

    def _check_window(self):
        if self.window is not None:
            p = self.profile
            if (self.window.display_index != p.display_index
                    or not self.pygame.display.get_active()
                    or tuple(self.window.size) != (p.resolution_x, p.resolution_y)):
                raise RuntimeError("光机窗口失去原显示器、原生尺寸或可见性")

    def poll(self):
        if self.pygame is None:
            return
        for event in self.pygame.event.get():
            if event.type == self.pygame.QUIT or (event.type == self.pygame.KEYDOWN and event.key == self.pygame.K_ESCAPE):
                raise KeyboardInterrupt("用户取消打印")
            if self.window is not None and event.type in (
                self.pygame.WINDOWDISPLAYCHANGED, self.pygame.WINDOWHIDDEN,
                self.pygame.WINDOWMINIMIZED):
                raise RuntimeError("光机显示窗口被移动、隐藏或最小化")
        self._check_window()

    def show(self, frame):
        import io
        self.poll()
        if isinstance(frame, bytes):
            image = self.pygame.image.load(io.BytesIO(frame), "slice.png").convert()
        else:
            image = self.pygame.image.frombytes(frame.convert("RGB").tobytes(), frame.size, "RGB")
        if image.get_size() != self.screen.get_size():
            raise ValueError("切片尺寸与显示器不匹配")
        self.screen.blit(image, (0, 0))
        self.pygame.display.flip()

    def black(self):
        # Cleanup must still work even if an ESC event is waiting.
        if self.screen is not None:
            self.screen.fill((0, 0, 0))
            self.pygame.display.flip()

    def close(self):
        self.window = None
        if self.pygame:
            self.pygame.display.quit()
        self.screen = None
