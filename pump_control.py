"""Independent bounded outputs for two pumps with separate suction hoses."""
import threading
import time

PINS = {1: 17, 2: 27}


def open_output(pin):
    from gpiozero import DigitalOutputDevice
    return DigitalOutputDevice(pin, active_high=True, initial_value=False)


class PumpController:
    def __init__(self, tank, factory=open_output, clock=time.monotonic, require_tank=True):
        self.require_tank = require_tank
        self.tank, self.factory, self.clock = tank, factory, clock
        self.lock = threading.RLock()
        self.outputs = {}
        self.runs = {}
        self.errors = {1: None, 2: None}
        self.last_runs = {1: None, 2: None}
        self.last_run = None
        self.error = None
        self.message = "Pumpenausgänge noch nicht initialisiert"
        self.closed = False
        self.stop_event = threading.Event()
        self.thread = None

    @property
    def active(self):
        # Compatibility for older callers; new callers use active_pumps.
        with self.lock:
            return min(self.runs) if self.runs else None

    def initialize(self):
        with self.lock:
            for id, pin in PINS.items():
                try:
                    self.outputs[id] = self.factory(pin)
                except Exception as error:
                    self.errors[id] = str(error)
            self.message = "Unabhängige Pumpenausgänge bereit"
            self.thread = threading.Thread(target=self._watch, daemon=True,
                                           name="pump-watchdog")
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
            if self.closed or id not in self.outputs or self.error or self.errors[id]:
                raise RuntimeError(f"Pumpenausgang {id} nicht verfügbar")
            if id in self.runs:
                raise RuntimeError(f"Pumpe {id} läuft bereits")
            if trigger != "automatic" and self.require_tank:
                self.tank.sample()
                if not self.tank.status()["tank_ok"]:
                    raise RuntimeError("Tank leer oder Tankstatus unbekannt")
            if guard is not None and not guard():
                raise RuntimeError("Automatikfreigabe oder Bodenwert fehlt")
            now = self.clock()
            self.runs[id] = {"trigger": trigger, "guard": guard,
                             "started": now, "deadline": now + seconds}
            try:
                self.outputs[id].on()
            except Exception as error:
                self.errors[id] = str(error)
                self.stop("GPIO-Fehler", pump_id=id)
                raise RuntimeError("Pumpenausgabe fehlgeschlagen") from error
            self.message = f"Pumpe {id}: " + ("Automatik läuft" if trigger == "automatic" else "Test läuft")
            return self.status()

    def stop(self, message="Manuell gestoppt", pump_id=None):
        with self.lock:
            if pump_id is not None and (type(pump_id) is not int or pump_id not in PINS):
                raise ValueError("Pumpe 1 oder 2 erwartet")
            ids = list(PINS) if pump_id is None else [pump_id]
            for id in ids:
                reason = message
                if id in self.outputs:
                    try:
                        self.outputs[id].off()
                    except Exception as error:
                        self.errors[id] = str(error)
                        reason = "GPIO-Abschaltfehler: " + str(error)
                run = self.runs.pop(id, None)
                if run is not None:
                    result = {"pump_id": id, "trigger": run["trigger"],
                              "duration_seconds": max(0, self.clock() - run["started"]),
                              "reason": reason}
                    self.last_runs[id] = self.last_run = result
            self.message = message
            return self.status()

    def check(self):
        with self.lock:
            for id, run in list(self.runs.items()):
                try:
                    if run["guard"] is not None and not run["guard"]():
                        self.stop("Automatik gestoppt: Bodenwert oder Freigabe fehlt", pump_id=id)
                        continue
                    if run["trigger"] != "automatic" and self.require_tank:
                        self.tank.sample()
                        if not self.tank.status()["tank_ok"]:
                            self.stop("Test gestoppt: Tank leer oder unbekannt", pump_id=id)
                            continue
                    if self.clock() >= run["deadline"]:
                        self.stop("Laufzeit erreicht", pump_id=id)
                except Exception as error:
                    self.errors[id] = str(error)
                    self.stop("Pumpenfehler: " + str(error), pump_id=id)

    def _watch(self):
        while not self.stop_event.wait(0.1):
            try:
                self.check()
            except Exception as error:
                with self.lock:
                    self.error = str(error)
                    self.stop("Ausgänge wegen Systemfehler gestoppt")

    def status(self):
        with self.lock:
            def ready(id):
                return id in self.outputs and not self.closed and not self.error and not self.errors[id]
            active = sorted(self.runs)
            return {"hardware_connected": bool(self.outputs) and not self.closed,
                    "output_available": any(ready(id) for id in PINS),
                    "mode": "automatic" if any(r["trigger"] == "automatic" for r in self.runs.values()) else "manual_test",
                    "active_pump": active[0] if active else None,
                    "active_pumps": active, "parallel_allowed": True,
                    "last_run": self.last_run,
                    "test_requires_tank": self.require_tank,
                    "message": self.message, "error": self.error,
                    "pumps": [{"id": id, "gpio_bcm": pin,
                               "output_available": ready(id), "error": self.errors[id],
                               "state": "running" if id in self.runs else
                                        "error" if self.errors[id] else "idle" if ready(id) else "unavailable",
                               "trigger": self.runs.get(id, {}).get("trigger"),
                               "last_run": self.last_runs[id],
                               "remaining_seconds": max(0, self.runs[id]["deadline"] - self.clock())
                                   if id in self.runs else 0,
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
