class TendaDiagnosticsCard extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `
      <style>
        :host, ha-card, button { display: block; height: 100%; }
        ha-card { box-sizing: border-box; }
        button {
          appearance: none;
          background: none;
          border: 0;
          border-radius: inherit;
          color: var(--primary-text-color);
          cursor: pointer;
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          gap: 4px;
          font: inherit;
          font-weight: 500;
          padding: 8px;
          width: 100%;
        }
        button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -3px; }
        button:disabled { color: var(--secondary-text-color); cursor: default; }
        ha-icon { --mdc-icon-size: 24px; }
        .status { font-size: 0.8em; font-weight: 400; font-variant-numeric: tabular-nums; }
      </style>
      <ha-card>
        <button type="button" disabled>
          <ha-icon icon="mdi:refresh" aria-hidden="true"></ha-icon>
          <span class="name"></span>
          <span class="status" hidden></span>
        </button>
      </ha-card>`;
    this.button = root.querySelector("button");
    this.name = root.querySelector(".name");
    this.status = root.querySelector(".status");
    this.button.addEventListener("click", () => this.refresh());
  }

  setConfig(config) {
    if (!config.entity) throw new Error("Seleziona il pulsante della diagnostica");
    this.entity = config.entity;
    this.confirmation = config.confirmation;
    this.reboot = config.reboot === true;
    this.shadowRoot.querySelector("ha-icon").setAttribute("icon", config.icon || "mdi:refresh");
    this.name.textContent = config.name || "Aggiorna diagnostica";
    this.render();
  }

  set hass(hass) {
    this.homeAssistant = hass;
    this.render();
  }

  connectedCallback() {
    this.render();
  }

  disconnectedCallback() {
    clearTimeout(this.timer);
  }

  getGridOptions() {
    return { columns: 6, rows: 2, min_columns: 3, min_rows: 2 };
  }

  render() {
    clearTimeout(this.timer);
    if (!this.isConnected) return;
    const state = this.homeAssistant?.states[this.entity];
    const attributes = state?.attributes;
    const milliseconds = Date.parse(attributes?.ready_at) - Date.now();
    const seconds = Math.max(0, Math.ceil(milliseconds / 1000)) || 0;

    let status = "";
    if (seconds && (this.reboot || !attributes.reboot_in_progress && !attributes.refresh_pending && !this.requesting)) {
      status = "Disponibile tra " + seconds + " s";
      this.timer = setTimeout(() => this.render(), milliseconds - (seconds - 1) * 1000);
    } else if (attributes?.reboot_in_progress) {
      status = "Modem in riavvio";
    } else if (!state || state.state === "unavailable" || !Object.hasOwn(attributes, "ready_at")) {
      status = "Non disponibile";
    } else if (this.requesting || attributes.refresh_pending) {
      status = this.reboot ? "Invio comando…" : "Aggiornamento in corso";
    }

    this.button.disabled = Boolean(status);
    this.status.textContent = status || this.error || "";
    this.status.hidden = !this.status.textContent;
  }

  async refresh() {
    if (this.button.disabled) return;
    if (this.confirmation && !globalThis.confirm(this.confirmation)) return;
    this.error = "";
    this.requesting = true;
    this.render();
    try {
      await this.homeAssistant.callService("button", "press", { entity_id: this.entity });
    } catch (error) {
      this.error = error.message || (this.reboot ? "Riavvio non riuscito" : "Aggiornamento non riuscito");
    } finally {
      this.requesting = false;
      this.render();
    }
  }
}

customElements.define("tenda-diagnostics-card", TendaDiagnosticsCard);

class TendaEqualStack extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = `
      <style>
        :host { display: block; }
        #cards {
          display: grid;
          grid-auto-rows: minmax(0, 1fr);
          gap: var(--vertical-stack-card-gap, 8px);
          height: 100%;
        }
        #cards > * { min-width: 0; min-height: 0; }
      </style>
      <div id="cards"></div>`;
    this.stackBody = this.shadowRoot.querySelector("#cards");
  }

  async setConfig(config) {
    this.config = config;
    const helpers = await globalThis.loadCardHelpers();
    if (this.config !== config) return;
    this.stackBody.replaceChildren(...config.cards.map(card => helpers.createCardElement(card)));
    if (this.homeAssistant) this.hass = this.homeAssistant;
  }

  set hass(hass) {
    this.homeAssistant = hass;
    for (const card of this.stackBody.children) card.hass = hass;
  }

  getCardSize() {
    return 2;
  }
}

customElements.define("tenda-equal-stack", TendaEqualStack);

class TendaStatusPill extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = `
      <style>
        :host { display: block; transform: translate(-50%, -50%); }
        .pill { align-items: center; background: var(--ha-card-background, var(--card-background-color)); border: 1px solid var(--divider-color); border-radius: 999px; box-shadow: var(--ha-card-box-shadow); color: var(--primary-text-color); display: flex; gap: 8px; padding: 6px 12px; white-space: nowrap; }
        .pill.icon-only { background: transparent; border: 0; box-shadow: none; padding: 0; }
        .pill.icon-only ha-icon { --mdc-icon-size: 18px; }
        ha-icon { color: var(--state-color, var(--primary-color)); --mdc-icon-size: 22px; }
        .label { font-size: 14px; font-weight: 600; }
        .online { --state-color: var(--success-color, #43a047); }
        .offline { --state-color: var(--error-color); }
        .unknown { --state-color: var(--secondary-text-color); }
      </style>
      <div class="pill unknown"><ha-icon></ha-icon><span class="label">Non disponibile</span></div>`;
    this.pill = this.shadowRoot.querySelector(".pill");
    this.icon = this.shadowRoot.querySelector("ha-icon");
    this.label = this.shadowRoot.querySelector(".label");
  }

  setConfig(config) {
    this.entity = config.entity;
    this.kind = config.kind || "connection";
    this.iconOnly = config.icon_only === true;
    this.render();
  }

  set hass(hass) {
    this.homeAssistant = hass;
    this.render();
  }

  render() {
    const state = this.homeAssistant?.states[this.entity];
    const connected = this.kind === "cloud" ? state?.state === "on" : state?.state === "connected";
    const offline = this.kind === "cloud" ? state?.state === "off" : state?.state === "disconnected";
    this.pill.className = `pill ${connected ? "online" : offline ? "offline" : "unknown"}${this.iconOnly ? " icon-only" : ""}`;
    this.icon.setAttribute("icon", this.kind === "cloud" ? "mdi:cloud-check" : "mdi:circle");
    this.label.hidden = this.iconOnly;
    this.label.textContent = connected ? (this.kind === "cloud" ? "Connesso" : "Collegato") : offline ? "Non connesso" : "Non disponibile";
  }
}

customElements.define("tenda-status-pill", TendaStatusPill);

class TendaInfoLabel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = `
      <style>
        :host { display: block; }
        .info { align-items: center; background: color-mix(in srgb, var(--ha-card-background, #202124) 88%, transparent); border-radius: 8px; color: var(--primary-text-color); display: flex; gap: 5px; justify-content: center; padding: 4px 8px; white-space: nowrap; }
        ha-icon { color: var(--secondary-text-color); --mdc-icon-size: 18px; }
        .label { font-size: 11px; opacity: .8; }
        .value { font-size: 13px; font-weight: 600; }
        .compact { background: transparent; gap: 4px; padding: 0; }
        .compact ha-icon { --mdc-icon-size: 16px; }
        .compact .value { font-size: 12px; }
      </style>
      <div class="info"><ha-icon></ha-icon><span class="label"></span><span class="value">—</span></div>`;
    this.icon = this.shadowRoot.querySelector("ha-icon");
    this.label = this.shadowRoot.querySelector(".label");
    this.value = this.shadowRoot.querySelector(".value");
  }

  setConfig(config) {
    this.entity = config.entity;
    this.label.textContent = config.label || "";
    this.icon.setAttribute("icon", config.icon || "mdi:information-outline");
    this.compact = config.compact === true;
    this.shadowRoot.querySelector(".info").classList.toggle("compact", this.compact);
    this.label.hidden = this.compact;
    this.render();
  }

  set hass(hass) {
    this.homeAssistant = hass;
    this.render();
  }

  render() {
    const state = this.homeAssistant?.states[this.entity];
    this.value.textContent = state && !["unknown", "unavailable"].includes(state.state) ? state.state : "—";
  }

  getCardSize() {
    return 1;
  }
}

customElements.define("tenda-info-label", TendaInfoLabel);

class TendaSpeedTile extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = `
      <style>
        :host { display: block; height: 100%; }
        ha-card { height: 100%; }
        .tile { align-items: center; display: flex; gap: 12px; min-height: 64px; padding: 12px 16px; }
        ha-icon { color: var(--tile-color, var(--primary-color)); --mdc-icon-size: 30px; }
        .text { display: flex; flex-direction: column; min-width: 0; }
        .name { font-size: 16px; font-weight: 600; }
        .value { font-size: 16px; margin-top: 2px; white-space: nowrap; }
        .upload ha-icon { animation: upload 1.4s ease-in-out infinite; }
        .download ha-icon { animation: download 1.4s ease-in-out infinite; }
        @keyframes upload { 0%, 100% { transform: translateY(3px); } 50% { transform: translateY(-3px); } }
        @keyframes download { 0%, 100% { transform: translateY(-3px); } 50% { transform: translateY(3px); } }
      </style>
      <ha-card><div class="tile"><ha-icon></ha-icon><div class="text"><span class="name"></span><span class="value">—</span></div></div></ha-card>`;
    this.tile = this.shadowRoot.querySelector(".tile");
    this.icon = this.shadowRoot.querySelector("ha-icon");
    this.name = this.shadowRoot.querySelector(".name");
    this.value = this.shadowRoot.querySelector(".value");
  }

  setConfig(config) {
    this.entity = config.entity;
    this.name.textContent = config.name || "";
    this.icon.setAttribute("icon", config.icon || "mdi:swap-vertical");
    this.tile.classList.add((config.name || "").toLowerCase() === "upload" ? "upload" : "download");
    const colors = { teal: "#009688", "light-blue": "#03a9f4" };
    this.style.setProperty("--tile-color", colors[config.color] || "var(--primary-color)");
    this.render();
  }

  set hass(hass) {
    this.homeAssistant = hass;
    this.render();
  }

  render() {
    const state = this.homeAssistant?.states[this.entity];
    this.value.textContent = state && !["unknown", "unavailable"].includes(state.state)
      ? `${state.state} ${state.attributes?.unit_of_measurement || ""}`.trim() : "—";
  }

  getCardSize() {
    return 2;
  }
}

customElements.define("tenda-speed-tile", TendaSpeedTile);
