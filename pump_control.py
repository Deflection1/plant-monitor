"""Bounded manual pump tests. GPIO setup does not energize either output."""
import threading
import time

PINS = {1: 17, 2: 27}


def open_output(pin):
    from gpiozero import DigitalOutputDevice
    return DigitalOutputDevice(pin, active_high=True, initial_value=False)


class PumpController:
    def __init__(self, tank, factory=open_output, clock=time.monotonic, require_tank=True):
        self.require_tank = require_tank
        self.tank = tank
        self.factory = factory
        self.clock = clock
        self.lock = threading.RLock()
        self.outputs = {}
        self.active = None
        self.trigger = None
        self.started = None
        self.guard = None
        self.last_run = None
        self.deadline = None
        self.error = None
        self.message = "Pumpenausgänge noch nicht initialisiert"
        self.closed = False
        self.stop_event = threading.Event()
        self.thread = None

    def initialize(self):
        with self.lock:
            try:
                for id, pin in PINS.items():
                    self.outputs[id] = self.factory(pin)
                self.message = "Manueller Pumpentest bereit"
            except Exception as error:
                self.error = str(error)
                for output in self.outputs.values():
                    output.close()
                self.outputs.clear()
            self.thread = threading.Thread(target=self._watch, daemon=True,
                                           name="pump-test-watchdog")
            self.thread.start()

    def start(self, id, seconds=30):
        return self._start(id, seconds, "calibration", 30)

    def start_automatic(self, id, seconds, guard):
        return self._start(id, seconds, "automatic", 600, guard)

    def _start(self, id, seconds, trigger, limit, guard=None):
        if type(id) is not int or id not in PINS:
            raise ValueError("Pumpe 1 oder 2 erwartet")
        minimum = 0.05 if trigger == "automatic" else 1
        if type(seconds) not in (int, float) or not minimum <= seconds <= limit:
            raise ValueError(f"Laufzeit muss {minimum} bis {limit} Sekunden betragen")
        with self.lock:
            if self.closed or len(self.outputs) != 2 or self.error:
                raise RuntimeError("Pumpenausgänge nicht verfügbar")
            if self.active is not None:
                raise RuntimeError("Eine Pumpe läuft bereits")
            if trigger != "automatic" and self.require_tank:
                self.tank.sample()
                if not self.tank.status()["tank_ok"]:
                    raise RuntimeError("Tank leer oder Tankstatus unbekannt")
            self.active = id
            self.trigger = trigger
            self.guard = guard
            self.started = self.clock()
            if guard is not None and not guard():
                self.active = self.trigger = self.guard = self.started = None
                raise RuntimeError("Automatikfreigabe oder Bodenwert fehlt")
            self.deadline = self.clock() + seconds
            try:
                self.outputs[id].on()
            except Exception as error:
                self.error = str(error)
                self.stop("GPIO-Fehler")
                raise RuntimeError("Pumpenausgabe fehlgeschlagen") from error
            self.message = f"Pumpe {id}: " + ("Automatik läuft" if trigger == "automatic" else "Test läuft")
            return self.status()

    def stop(self, message="Manuell gestoppt"):
        with self.lock:
            finished = self.clock()
            for output in self.outputs.values():
                try:
                    output.off()
                except Exception as error:
                    self.error = str(error)
            if self.active is not None:
                self.last_run = {"pump_id": self.active, "trigger": self.trigger,
                                 "duration_seconds": max(0, finished - self.started),
                                 "reason": message}
            self.active = self.deadline = self.trigger = self.started = self.guard = None
            self.message = message
            return self.status()

    def check(self):
        with self.lock:
            if self.active is None:
                return
            if self.guard is not None and not self.guard():
                self.stop("Automatik gestoppt: Bodenwert oder Freigabe fehlt")
                return
            if self.trigger != "automatic" and self.require_tank:
                self.tank.sample()
            if self.trigger != "automatic" and self.require_tank and not self.tank.status()["tank_ok"]:
                self.stop("Test gestoppt: Tank leer oder unbekannt")
            elif self.clock() >= self.deadline:
                self.stop("Laufzeit erreicht")

    def _watch(self):
        while not self.stop_event.wait(0.1):
            try:
                self.check()
            except Exception as error:
                with self.lock:
                    self.error = str(error)
                    self.stop("Test wegen Fehler gestoppt")

    def status(self):
        with self.lock:
            ready = len(self.outputs) == 2 and not self.closed and not self.error
            return {"hardware_connected": ready, "output_available": ready,
                    "mode": "automatic" if self.trigger == "automatic" else "manual_test",
                    "active_pump": self.active,
                    "trigger": self.trigger, "last_run": self.last_run,
                    "test_requires_tank": self.require_tank,
                    "message": self.message, "error": self.error,
                    "pumps": [{"id": id, "gpio_bcm": pin,
                               "state": "running" if self.active == id else
                                        "idle" if ready else "unavailable",
                               "remaining_seconds": max(0, self.deadline - self.clock())
                                   if self.active == id else 0,
                               "last_watered_at": None} for id, pin in PINS.items()]}

    def close(self):
        with self.lock:
            self.closed = True
            self.stop("Pumpenausgänge abgeschaltet")
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
        with self.lock:
            for output in self.outputs.values():
                output.close()
            self.outputs.clear()

