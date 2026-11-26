(() => {
    const element = (id) => document.getElementById(id);
    const toggles = ["enabled", "increment", "time", "weather"];
    const input = element("minutes");
    const interval = element("interval");
    const state = element("state");
    const commandEvent = "msfs.autosave.command";
    const statusEvent = "msfs.autosave.status";
    let sendCommand;
    let lastResponse = 0;
    let lastRequest = 0;

    function send(command) {
        if (!sendCommand) return;
        try {
            Promise.resolve(sendCommand(command)).catch(() => {});
        } catch (error) {
            // The connection can become available on a later poll.
        }
    }

    function showInterval() {
        const minutes = Number(input.value);
        interval.textContent = minutes === 1 ? "Every minute" : "Every " + minutes + " minutes";
    }

    function render(message) {
        let data;
        try {
            data = JSON.parse(message.replace(/\0+$/, ""));
        } catch (error) {
            return;
        }
        if (!data || typeof data.state !== "string") return;
        lastResponse = Date.now();
        for (const id of toggles) element(id).checked = data[id];
        if (document.activeElement !== input) {
            input.value = data.minutes;
            showInterval();
        }
        element("settings").disabled = false;
        state.textContent = /^Next autosave in \d+:\d{2}$/.test(data.state) ? data.state : "";
    }

    for (const id of toggles) {
        element(id).addEventListener("change", (event) => {
            send(id + "=" + Number(event.target.checked));
        });
    }
    input.addEventListener("input", showInterval);
    input.addEventListener("change", () => send("minutes=" + input.value));
    element("AutosavePanel").addEventListener("panelActive", () => send("status"));

    try {
        let listener;
        if (typeof RegisterCommBusListener === "function") {
            listener = RegisterCommBusListener();
        } else if (typeof RegisterViewListener === "function") {
            listener = RegisterViewListener("JS_LISTENER_COMM_BUS");
        }
        if (!listener) return;
        listener.on(statusEvent, render);
        if (typeof listener.callWasm === "function") {
            sendCommand = (command) => listener.callWasm(commandEvent, command);
        } else {
            sendCommand = (command) => listener.call("COMM_BUS_WASM_CALLBACK", commandEvent, command);
        }
    } catch (error) {
        return;
    }

    lastRequest = Date.now();
    send("status");
    setInterval(() => {
        const now = Date.now();
        if (now - lastResponse > 4000 && now - lastRequest > 1500) {
            element("settings").disabled = true;
            state.textContent = "";
            lastRequest = now;
            send("status");
        }
    }, 1000);
})();
