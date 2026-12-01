// Structured watering controls; live status comes from the existing pump poll.
(() => {
    const get = id => document.getElementById(id);
    if (!get("automationState")) return;
    let pending = false, lastStatus = null, config = null, configError = false, configVersion = 0;
    const number = value => typeof value === "number" && Number.isFinite(value);
    const fmt = value => number(value)
        ? value.toLocaleString("de-CH", {maximumFractionDigits: 1}) : "—";

    function render(status) {
        lastStatus = status;
        const auto = status?.automation;
        const paused = auto?.paused !== false;
        const enabled = config?.pumps?.some(p => p.enabled);
        const state = !auto ? "unknown" : auto.error ? "error" : paused ? "paused" : "active";
        get("automationState").textContent = !auto ? "Status nicht erreichbar" :
            auto.error ? "Prüfung erforderlich" : paused ? "Pausiert" : "Aktiv";
        get("automationState").dataset.state = state;
        get("automationResume").hidden = !paused;
        get("automationPause").hidden = paused;
        get("automationResume").disabled = pending || !status?.output_available ||
            !auto || !enabled || !!auto.error;
        get("automationPause").disabled = pending;
        get("automationSetupNote").hidden = !!enabled;
        get("automationSetupNote").textContent = !config
            ? configError ? "Einstellungen konnten nicht geladen werden. Bitte Einrichtung öffnen."
                : "Einstellungen werden geladen …"
            : "Zum Start einen Topf freigeben und Schwelle, Gabe sowie Tageslimit speichern.";
        get("automationError").hidden = !auto?.error;
        get("automationError").textContent = auto?.error || "";
        for (const id of [1, 2]) {
            const pot = auto?.pots?.find(p => p.id === id);
            const pump = status?.pumps?.find(p => p.id === id);
            const settings = config?.pumps?.find(p => p.id === id);
            const running = pump?.state === "running";
            const fault = pot?.fault || pump?.error;
            const badge = !auto ? "Unbekannt" : fault ? "Gesperrt" :
                running ? "Pumpe läuft" : !settings?.enabled ? "Nicht freigegeben" :
                paused ? "Pausiert" : "Überwachung aktiv";
            get("automationName" + id).textContent = settings?.name || "Topf " + id;
            get("automationBadge" + id).textContent = badge;
            get("automationCard" + id).dataset.state = fault ? "error" :
                running ? "running" : paused ? "paused" : "idle";
            get("automationMoisture" + id).textContent = fmt(pot?.moisture_percent);
            const used = pot?.used_today_ml, limit = settings?.daily_limit_ml;
            get("automationBudget" + id).textContent = fmt(used) +
                (number(limit) ? " / " + fmt(limit) : "") + " ml";
            const bar = get("automationBudgetBar" + id);
            bar.hidden = !number(limit) || !number(used);
            bar.max = number(limit) && limit > 0 ? limit : 1;
            bar.value = number(used) ? Math.min(used, bar.max) : 0;
            const ready = number(settings?.threshold_percent) && number(settings?.dose_ml);
            get("automationSettings" + id).textContent = ready
                ? "Unter " + fmt(settings.threshold_percent) + " % · " +
                  fmt(settings.dose_ml) + " ml je Gabe · " + fmt(settings.pause_minutes) + " Min. Pause"
                : "Schwelle und Einzelgabe noch festlegen";
            get("automationPot" + id).textContent = fault || (running
                ? "Noch etwa " + Math.ceil(pump.remaining_seconds || 0) + " Sekunden."
                : !settings?.enabled ? "Dieser Topf wird nicht automatisch bewässert."
                : paused ? "Bereit nach dem Start der Automatik."
                : pot?.reason || "Status nicht erreichbar");
            const reset = get("automationReset" + id);
            reset.hidden = !pot?.fault;
            reset.disabled = pending || !paused || !pot?.fault || !!auto?.error;
            get("automationResetNote" + id).hidden = !pot?.fault || paused;
        }
    }
    window.renderWateringAutomation = render;

    function showConfig(value) {
        if (!Array.isArray(value?.pumps) || value.pumps.length !== 2) return;
        config = value;
        configError = false;
        render(lastStatus);
    }
    window.addEventListener("plant:irrigation-config", event => {
        configVersion++;
        showConfig(event.detail);
    });
    async function loadConfig() {
        const version = configVersion;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 5000);
        try {
            const response = await fetch("/api/irrigation/config", {cache: "no-store", signal: controller.signal});
            if (!response.ok) throw new Error("Einstellungen nicht erreichbar");
            const value = await response.json();
            if (version === configVersion) showConfig(value);
        } catch {
            if (!config) {
                configError = true;
                render(lastStatus);
            }
        } finally {
            clearTimeout(timeout);
        }
    }

    async function command(action, potId) {
        pending = true;
        render(lastStatus);
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 5000);
        try {
            const response = await fetch("/api/irrigation/automation", {
                method: "POST", headers: {"Content-Type": "application/json"},
                body: JSON.stringify({action, pot_id: potId}), signal: controller.signal
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.detail || "Befehl fehlgeschlagen");
            lastStatus = result;
            if (window.renderPumpStatus) window.renderPumpStatus(result);
            get("automationMessage").textContent = action === "resume" ? "Automatik gestartet." :
                action === "pause" ? "Automatik pausiert." : "Sperre aufgehoben. Das Tagesbudget bleibt erhalten.";
        } catch (error) {
            get("automationMessage").textContent = error.message;
        } finally {
            clearTimeout(timeout);
            pending = false;
            get("automationMessage").hidden = !get("automationMessage").textContent;
            render(lastStatus);
        }
    }
    get("automationResume").addEventListener("click", () => command("resume"));
    get("automationPause").addEventListener("click", () => command("pause"));
    get("automationSetupButton").addEventListener("click", () => {
        get("irrigationSetup").open = true;
        get("irrigationSetup").scrollIntoView({behavior: "smooth", block: "start"});
    });
    for (const id of [1, 2]) {
        get("automationReset" + id).addEventListener("click", () => command("reset_fault", id));
    }

    async function history() {
        if (!document.hidden) {
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), 5000);
            try {
                const response = await fetch("/api/irrigation/history", {cache: "no-store", signal: controller.signal});
                if (!response.ok) throw new Error("Verlauf nicht erreichbar");
                const data = await response.json();
                if (!Array.isArray(data.today_ml) || data.today_ml.length !== 2 ||
                        !data.today_ml.every(number) || !Array.isArray(data.days)) throw new Error("Verlauf nicht verfügbar");
                get("wateringToday1").textContent = fmt(data.today_ml[0]);
                get("wateringToday2").textContent = fmt(data.today_ml[1]);
                get("wateringLast").textContent = data.last
                    ? "Zuletzt: Topf " + data.last.pot_id + " · " + fmt(data.last.ml) +
                      " ml · " + new Date(data.last.timestamp * 1000).toLocaleString("de-CH")
                    : "Noch keine automatischen Gaben.";
                const empty = !data.last && !data.days.some(day => day.ml.some(v => v > 0));
                get("wateringHistoryEmpty").hidden = !empty;
                get("wateringHistoryDetails").hidden = empty;
                const body = get("wateringDays");
                body.replaceChildren();
                if (!empty) {
                    for (const day of data.days) {
                        const row = document.createElement("tr");
                        const [year, month, date] = day.date.split("-");
                        for (const text of [date + "." + month + "." + year,
                                            fmt(day.ml[0]) + " ml", fmt(day.ml[1]) + " ml"]) {
                            const cell = document.createElement("td");
                            cell.textContent = text;
                            row.appendChild(cell);
                        }
                        body.appendChild(row);
                    }
                }
            } catch (error) {
                get("wateringLast").textContent = error.message;
            } finally {
                clearTimeout(timeout);
            }
        }
        setTimeout(history, 15000);
    }
    render(null);
    loadConfig();
    history();
})();
