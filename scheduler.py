class Scheduler:
    def __init__(self):
        self.elapsed = 0.0

    def reset(self):
        self.elapsed = 0.0

    def tick(self, seconds, enabled, running, paused, minutes):
        if not enabled or not running or paused:
            return False
        self.elapsed += max(0, seconds)
        if self.elapsed >= minutes * 60:
            self.reset()
            return True
        return False
