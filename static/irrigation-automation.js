// Reuse the pump status poll; no extra sensor polling for this panel.
(() => {
    const get = id => document.getElementById(id);
    if (!get("automationState")) return;
    let pending = false;
    let lastStatus = null;
    const volume = value => Number(value || 0).toLocaleString("de-CH", {maximumFractionDigits: 1});

    function render(status) {
        lastStatus = status;
        const auto = status?.automation;
        get("automationState").textContent = auto?.message || "Automatikstatus nicht erreichbar";
        get("automationResume").disabled = pending || !status?.output_available || !auto?.paused || !!auto?.error;
        get("automationPause").disabled = pending;
        for (const id of [1, 2]) {
            const pot = auto?.pots?.find(p => p.id === id);
            get("automationPot" + id).textContent = pot
                ? pot.reason + " · Tagesbudget verwendet/reserviert: " + volume(pot.used_today_ml) + " ml"
                : "Status nicht erreichbar";
            get("automationReset" + id).disabled = pending || !auto?.paused || !pot?.fault || !!auto?.error;
        }
    }
    window.renderWateringAutomation = render;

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
            get("automationMessage").textContent = action === "resume"
                ? "Gestartet. Tankprüfung ist deaktiviert."
                : action === "pause" ? "Pausiert." : "Topfsperre zurückgesetzt; Tagesbudget bleibt erhalten.";
        } catch (error) {
            get("automationMessage").textContent = error.message;
        } finally {
            clearTimeout(timeout);
            pending = false;
            render(lastStatus);
        }
    }
    get("automationResume").addEventListener("click", () => command("resume"));
    get("automationPause").addEventListener("click", () => command("pause"));
    for (const id of [1, 2]) {
        get("automationReset" + id).addEventListener("click", () => command("reset_fault", id));
    }

    async function history() {
        if (!document.hidden) {
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), 5000);
            try {
                const response = await fetch("/api/irrigation/history", {
                    cache: "no-store", signal: controller.signal
                });
                if (!response.ok) throw new Error("Verlauf nicht erreichbar");
                const data = await response.json();
                get("wateringToday").textContent = "Heute geschätzt: Topf 1 " +
                    volume(data.today_ml[0]) + " ml · Topf 2 " + volume(data.today_ml[1]) + " ml";
                get("wateringLast").textContent = data.last
                    ? "Zuletzt: Topf " + data.last.pot_id + " · " + volume(data.last.ml) +
                      " ml · " + new Date(data.last.timestamp * 1000).toLocaleString("de-CH")
                    : "Noch keine automatischen Bewässerungen protokolliert.";
                const list = get("wateringDays");
                list.replaceChildren();
                for (const day of data.days) {
                    const item = document.createElement("li");
                    item.textContent = day.date + ": Topf 1 " + volume(day.ml[0]) +
                        " ml · Topf 2 " + volume(day.ml[1]) + " ml";
                    list.appendChild(item);
                }
            } catch (error) {
                get("wateringToday").textContent = error.message;
            } finally {
                clearTimeout(timeout);
            }
        }
        setTimeout(history, 15000);
    }
    render(null);
    history();
})();
