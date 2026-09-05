"""Exact-size HDMI output; scaling a slice is never implicit."""
from __future__ import annotations


class PygameDisplay:
    def __init__(self, profile):
        self.profile = profile
        self.pygame = None
        self.screen = None

    def initialize(self):
        import os
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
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

    def poll(self):
        if self.pygame is None:
            return
        for event in self.pygame.event.get():
            if event.type == self.pygame.QUIT or (event.type == self.pygame.KEYDOWN and event.key == self.pygame.K_ESCAPE):
                raise KeyboardInterrupt("用户取消打印")

    def show(self, frame: bytes):
        import io
        self.poll()
        image = self.pygame.image.load(io.BytesIO(frame), "slice.png").convert()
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
        if self.pygame:
            self.pygame.display.quit()
        self.screen = None
