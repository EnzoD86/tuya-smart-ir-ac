const DOMAIN = "tuya_smart_ir_ac";
const PRESET_ORDER = ["home", "sleep", "eco", "comfort", "away"];
const PRESET_ICONS = {
  home: "mdi:home",
  sleep: "mdi:sleep",
  eco: "mdi:leaf",
  comfort: "mdi:sofa",
  away: "mdi:walk",
};
const HVAC_MODES = ["cool", "heat"];
const FAN_MODES = ["auto", "low", "medium", "high"];

class TuyaGlobalPresetsPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._entries = [];
    this._defaultPresets = null;
    this._translations = null;
    this._selectedEntryId = "";
    this._presets = null;
    this._presetsByEntry = new Map();
    this._resetToDefaults = new Set();
    this._loading = false;
    this._saving = false;
    this._error = "";
    this._notice = "";
    this._loadStarted = false;
    this.shadowRoot.addEventListener("change", (event) =>
      this._handleChange(event),
    );
    this.shadowRoot.addEventListener("input", (event) =>
      this._handleInput(event),
    );
    this.shadowRoot.addEventListener("click", (event) =>
      this._handleClick(event),
    );
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._loadStarted) {
      this._loadStarted = true;
      this._load();
    }
  }

  get _text() {
    return this._translations || {};
  }

  async _load() {
    this._loading = true;
    this._render();
    try {
      const language = (this._hass.language || "en")
        .replaceAll("_", "-")
        .toLowerCase();
      const localeByLanguage = {
        de: "de-DE",
        "de-de": "de-DE",
        en: "en",
        fr: "fr-FR",
        "fr-fr": "fr-FR",
        it: "it",
        nl: "nl-NL",
        "nl-nl": "nl-NL",
        "pt-br": "pt-BR",
        "pt-pt": "pt-PT",
        tr: "tr",
        "zh-hant": "zh-Hant",
      };
      const locale = localeByLanguage[language] || "en";
      const translationResponse = await fetch(
        `/${DOMAIN}/translations/${locale}.json`,
      );
      if (!translationResponse.ok) {
        throw new Error(
          `Unable to load ${locale} translations (HTTP ${translationResponse.status}).`,
        );
      }
      const translationCatalog = await translationResponse.json();
      this._translations = translationCatalog.global_presets;
      if (!this._translations) {
        throw new Error(
          `The ${locale} translation catalog is missing the global_presets namespace.`,
        );
      }
      const result = await this._hass.callWS({
        type: "tuya_smart_ir_ac/get_global_presets",
      });
      this._defaultPresets = result.defaults;
      this._entries = result.entries;
      const requestedEntryId = new URLSearchParams(
        window.location.search,
      ).get("entry_id");
      const requestedEntry = this._entries.find(
        (entry) => entry.entry_id === requestedEntryId,
      );
      if (requestedEntryId && !requestedEntry) {
        this._error = this._text.entryNotFound;
        return;
      }
      this._selectedEntryId =
        requestedEntry?.entry_id || this._entries[0]?.entry_id || "";
      this._selectEntry(this._selectedEntryId);
    } catch (error) {
      const message = error.message || String(error);
      this._error = this._text.loadError
        ? `${this._text.loadError} ${message}`
        : message;
    } finally {
      this._loading = false;
      this._render();
    }
  }

  _selectEntry(entryId) {
    if (this._selectedEntryId && this._presets) {
      this._presetsByEntry.set(
        this._selectedEntryId,
        structuredClone(this._presets),
      );
    }
    this._selectedEntryId = entryId;
    const url = new URL(window.location.href);
    if (entryId) {
      url.searchParams.set("entry_id", entryId);
    } else {
      url.searchParams.delete("entry_id");
    }
    window.history.replaceState(window.history.state, "", url);
    const entry = this._entries.find((item) => item.entry_id === entryId);
    this._presets = entry
      ? structuredClone(
          this._presetsByEntry.get(entryId) || entry.presets,
        )
      : null;
    this._notice = "";
    this._error = "";
  }

  _handleChange(event) {
    const target = event.target;
    if (target.dataset.entrySelect !== undefined) {
      this._selectEntry(target.value);
      this._render();
      return;
    }

    if (target.dataset.fan !== undefined) {
      const { preset, mode } = target.dataset;
      this._presets[preset][mode].fan = target.value;
      this._notice = "";
    }
  }

  _handleInput(event) {
    const target = event.target;
    if (target.dataset.temperature === undefined) {
      return;
    }
    const { preset, mode } = target.dataset;
    this._presets[preset][mode].temp = target.value;
    this._notice = "";
  }

  async _handleClick(event) {
    if (event.target.dataset.back !== undefined) {
      window.history.back();
      return;
    }

    if (event.target.dataset.reset !== undefined) {
      this._presets = structuredClone(this._defaultPresets);
      this._presetsByEntry.set(
        this._selectedEntryId,
        structuredClone(this._presets),
      );
      this._resetToDefaults.add(this._selectedEntryId);
      this._error = "";
      this._notice = this._text.resetNotice;
      this._render();
      return;
    }

    if (event.target.dataset.save === undefined) {
      return;
    }

    const temperatures = [
      ...this.shadowRoot.querySelectorAll("input[data-temperature]"),
    ];
    if (temperatures.some((input) => !input.validity.valid)) {
      this._error = this._text.invalid;
      this._render();
      return;
    }

    this._saving = true;
    this._error = "";
    this._notice = "";
    this._render();
    const presets = {};
    for (const preset of PRESET_ORDER) {
      presets[preset] = {};
      for (const mode of HVAC_MODES) {
        presets[preset][mode] = {
          temp: Number(this._presets[preset][mode].temp),
          fan: this._presets[preset][mode].fan,
        };
      }
    }

    try {
      await this._hass.callWS({
        type: "tuya_smart_ir_ac/save_global_presets",
        entry_id: this._selectedEntryId,
        reset_to_defaults: this._resetToDefaults.has(this._selectedEntryId),
        presets,
      });
      this._resetToDefaults.delete(this._selectedEntryId);
      this._notice = this._text.saved;
    } catch (error) {
      this._error = error.message || String(error);
    } finally {
      this._saving = false;
      this._render();
    }
  }

  _render() {
    const text = this._text;
    const style = document.createElement("style");
    style.textContent = `
      :host {
        display: block;
        box-sizing: border-box;
        padding: 24px;
        color: var(--primary-text-color);
        --table-surface: var(--secondary-background-color);
        --row-hover-surface: var(--secondary-background-color);
        --cooling-header-surface: color-mix(
          in srgb,
          var(--info-color, var(--primary-color)) 12%,
          var(--table-surface)
        );
        --heating-header-surface: color-mix(
          in srgb,
          var(--warning-color, var(--accent-color)) 12%,
          var(--table-surface)
        );
        --cooling-divider: color-mix(
          in srgb,
          var(--info-color, var(--primary-color)) 40%,
          var(--divider-color)
        );
        --heating-divider: color-mix(
          in srgb,
          var(--warning-color, var(--accent-color)) 40%,
          var(--divider-color)
        );
      }
      @supports (background-color: color-mix(in srgb, red 50%, white)) {
        :host {
          --table-surface: color-mix(
            in srgb,
            var(--secondary-background-color) 45%,
            var(--card-background-color)
          );
          --row-hover-surface: color-mix(
            in srgb,
            var(--secondary-background-color) 65%,
            var(--card-background-color)
          );
        }
      }
      ha-card { max-width: 1180px; margin: 0 auto; }
      .card-content { padding: 16px 24px 24px; }
      p { color: var(--secondary-text-color); margin-top: 0; }
      .table-wrap { overflow-x: auto; margin: 20px 0 24px; }
      table { width: 100%; border-collapse: collapse; min-width: 720px; }
      th, td { padding: 12px; text-align: left; }
      thead th {
        background: var(--table-surface);
        border-bottom: 1px solid var(--divider-color);
      }
      thead tr:first-child th:first-child { border-start-start-radius: 8px; }
      thead tr:first-child th:last-child { border-start-end-radius: 8px; }
      tbody tr { border-bottom: 1px solid var(--divider-color); }
      tbody tr:hover { background: var(--row-hover-surface); }
      tbody th { font-weight: 500; }
      th[scope="colgroup"] { text-align: center; }
      .mode-group-label {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
      }
      .mode-column-label {
        display: inline-flex;
        width: 100%;
        align-items: center;
        justify-content: center;
        gap: 6px;
      }
      .mode-group-label ha-icon {
        --mdc-icon-size: 18px;
        color: var(--secondary-text-color);
      }
      .mode-column-label ha-icon {
        --mdc-icon-size: 16px;
        color: var(--secondary-text-color);
      }
      .preset-label {
        display: inline-flex;
        align-items: center;
        gap: 8px;
      }
      .preset-label ha-icon {
        --mdc-icon-size: 18px;
        color: var(--secondary-text-color);
      }
      th.mode-group.mode-cool {
        background-color: var(--cooling-header-surface);
        background-image: linear-gradient(
          110deg,
          color-mix(
            in srgb,
            var(--info-color, var(--primary-color)) 14%,
            var(--table-surface)
          ),
          color-mix(
            in srgb,
            var(--info-color, var(--primary-color)) 6%,
            var(--table-surface)
          )
        );
      }
      th.mode-group.mode-heat {
        background-color: var(--heating-header-surface);
        background-image: linear-gradient(
          110deg,
          color-mix(
            in srgb,
            var(--warning-color, var(--accent-color)) 14%,
            var(--table-surface)
          ),
          color-mix(
            in srgb,
            var(--warning-color, var(--accent-color)) 6%,
            var(--table-surface)
          )
        );
      }
      th.mode-group.mode-cool .mode-group-label ha-icon {
        color: var(--info-color, var(--primary-color));
      }
      th.mode-group.mode-heat .mode-group-label ha-icon {
        color: var(--warning-color, var(--accent-color));
      }
      th[scope="col"].mode-cool {
        background-color: color-mix(
          in srgb,
          var(--info-color, var(--primary-color)) 8%,
          var(--table-surface)
        );
      }
      th[scope="col"].mode-heat {
        background-color: color-mix(
          in srgb,
          var(--warning-color, var(--accent-color)) 8%,
          var(--table-surface)
        );
      }
      th[scope="col"].mode-cool .mode-column-label ha-icon {
        color: var(--info-color, var(--primary-color));
      }
      th[scope="col"].mode-heat .mode-column-label ha-icon {
        color: var(--warning-color, var(--accent-color));
      }
      .mode-cool-start { border-inline-start: 2px solid var(--cooling-divider); }
      .mode-heat-start { border-inline-start: 2px solid var(--heating-divider); }
      tbody tr:hover > th {
        background-color: var(--row-hover-surface);
      }
      tbody tr:hover > .mode-cool,
      tbody tr:hover .mode-cool {
        background-color: var(--row-hover-surface);
        background-size: 200% 100%;
      }
      tbody tr:hover > .mode-heat,
      tbody tr:hover .mode-heat {
        background-color: var(--row-hover-surface);
        background-size: 200% 100%;
      }
      tbody tr:hover .mode-temperature { background-position: left center; }
      tbody tr:hover .mode-fan { background-position: right center; }
      @supports (background-color: color-mix(in srgb, red 18%, white)) {
        tbody tr:hover > .mode-cool,
        tbody tr:hover .mode-cool {
          background-color: color-mix(
            in srgb,
            var(--info-color, var(--primary-color)) 18%,
            var(--row-hover-surface)
          );
          background-image: linear-gradient(
            110deg,
            color-mix(
              in srgb,
              var(--info-color, var(--primary-color)) 22%,
              var(--row-hover-surface)
            ),
            color-mix(
              in srgb,
              var(--info-color, var(--primary-color)) 10%,
              var(--row-hover-surface)
            )
          );
        }
        tbody tr:hover > .mode-heat,
        tbody tr:hover .mode-heat {
          background-color: color-mix(
            in srgb,
            var(--warning-color, var(--accent-color)) 18%,
            var(--row-hover-surface)
          );
          background-image: linear-gradient(
            110deg,
            color-mix(
              in srgb,
              var(--warning-color, var(--accent-color)) 22%,
              var(--row-hover-surface)
            ),
            color-mix(
              in srgb,
              var(--warning-color, var(--accent-color)) 10%,
              var(--row-hover-surface)
            )
          );
        }
      }
      input, select {
        box-sizing: border-box;
        width: 100%;
        min-width: 105px;
        min-height: 40px;
        padding: 0 12px;
        color: var(--primary-text-color);
        background: var(--card-background-color);
        border: 1px solid var(--input-idle-line-color, var(--divider-color));
        border-radius: var(--ha-border-radius-md, 4px);
        font: inherit;
      }
      input:focus, select:focus { outline: 2px solid var(--primary-color); }
      button {
        min-height: 40px;
        padding: 0 20px;
        color: var(--text-primary-color);
        background: var(--primary-color);
        border: 0;
        border-radius: var(--ha-border-radius-pill, 20px);
        font: inherit;
        font-weight: 500;
        cursor: pointer;
        transition: box-shadow 120ms ease, filter 120ms ease;
      }
      button:hover:not(:disabled) {
        filter: brightness(1.06);
        box-shadow: var(--ha-button-box-shadow, 0 2px 4px rgb(0 0 0 / 20%));
      }
      button:disabled { opacity: 0.6; cursor: default; }
      .actions { display: flex; justify-content: flex-end; gap: 8px; }
      button.secondary {
        color: var(--primary-color);
        background: transparent;
        border: 1px solid var(--divider-color);
      }
      button.secondary:hover:not(:disabled) {
        background: var(--row-hover-surface);
        filter: none;
        box-shadow: none;
      }
      .status { min-height: 1.5em; }
      .error { color: var(--error-color); }
      .notice { color: var(--success-color, var(--primary-color)); }
      @media (max-width: 600px) { :host { padding: 16px 8px; } }
    `;

    const card = document.createElement("ha-card");
    card.header = text.title || "";
    const container = document.createElement("main");
    container.className = "card-content";

    const description = document.createElement("p");
    description.textContent = text.description || "";
    container.append(description);

    if (this._loading) {
      const loading = document.createElement("p");
      loading.textContent = text.loading || "";
      container.append(loading);
    } else if (this._entries.length === 0 && !this._error) {
      const empty = document.createElement("p");
      empty.textContent = text.noHubs || "";
      container.append(empty);
    } else if (this._presets) {
      if (this._entries.length > 1) {
        const hubLabel = document.createElement("label");
        hubLabel.textContent = `${text.hub}: `;
        const hubSelect = document.createElement("select");
        hubSelect.dataset.entrySelect = "";
        hubSelect.disabled = this._saving;
        for (const entry of this._entries) {
          const option = document.createElement("option");
          option.value = entry.entry_id;
          option.textContent = entry.title;
          option.selected = entry.entry_id === this._selectedEntryId;
          hubSelect.append(option);
        }
        hubLabel.append(hubSelect);
        container.append(hubLabel);
      }

      container.append(this._createTable(text));
    }

    const actions = document.createElement("div");
    actions.className = "actions";
    const back = document.createElement("button");
    back.type = "button";
    back.className = "secondary";
    back.dataset.back = "";
    back.textContent = text.back;
    actions.append(back);
    if (this._presets) {
      const save = document.createElement("button");
      const reset = document.createElement("button");
      save.type = "button";
      save.dataset.save = "";
      save.disabled = this._saving;
      save.textContent = this._saving ? text.saving : text.save;
      reset.type = "button";
      reset.className = "secondary";
      reset.dataset.reset = "";
      reset.disabled = this._saving;
      reset.textContent = text.reset;
      actions.append(reset);
      actions.append(save);
    }
    container.append(actions);

    if (this._error || this._notice) {
      const status = document.createElement("p");
      status.className = `status ${this._error ? "error" : "notice"}`;
      status.setAttribute("role", this._error ? "alert" : "status");
      status.textContent = this._error || this._notice;
      container.append(status);
    }

    card.append(container);
    this.shadowRoot.replaceChildren(style, card);
  }

  _createTable(text) {
    const wrapper = document.createElement("div");
    wrapper.className = "table-wrap";
    const table = document.createElement("table");
    const head = document.createElement("thead");
    const groups = document.createElement("tr");
    const presetHeader = document.createElement("th");
    presetHeader.scope = "col";
    presetHeader.rowSpan = 2;
    presetHeader.textContent = text.preset;
    groups.append(presetHeader);

    for (const mode of HVAC_MODES) {
      const group = document.createElement("th");
      group.scope = "colgroup";
      group.colSpan = 2;
      group.classList.add("mode-group", `mode-${mode}`);
      if (mode === "cool") {
        group.classList.add("mode-cool-start");
      }
      if (mode === "heat") {
        group.classList.add("mode-heat-start");
      }
      const label = document.createElement("span");
      label.className = "mode-group-label";
      const icon = document.createElement("ha-icon");
      icon.setAttribute(
        "icon",
        mode === "cool" ? "mdi:snowflake" : "mdi:radiator",
      );
      icon.setAttribute("aria-hidden", "true");
      const title = document.createElement("span");
      title.textContent = text[mode];
      label.append(icon, title);
      group.append(label);
      groups.append(group);
    }
    head.append(groups);

    const columns = document.createElement("tr");
    for (const mode of HVAC_MODES) {
      for (const field of ["temperature", "fan"]) {
        const column = document.createElement("th");
        column.scope = "col";
        column.classList.add(`mode-${mode}`);
        if (mode === "cool" && field === "temperature") {
          column.classList.add("mode-cool-start");
        }
        if (mode === "heat" && field === "temperature") {
          column.classList.add("mode-heat-start");
        }
        const label = document.createElement("span");
        label.className = "mode-column-label";
        const icon = document.createElement("ha-icon");
        icon.setAttribute(
          "icon",
          field === "temperature" ? "mdi:thermometer" : "mdi:fan",
        );
        icon.setAttribute("aria-hidden", "true");
        const title = document.createElement("span");
        title.textContent = text[field];
        label.append(icon, title);
        column.append(label);
        columns.append(column);
      }
    }
    head.append(columns);
    table.append(head);

    const body = document.createElement("tbody");
    for (const preset of PRESET_ORDER) {
      const row = document.createElement("tr");
      const name = document.createElement("th");
      name.scope = "row";
      const label = document.createElement("span");
      label.className = "preset-label";
      const icon = document.createElement("ha-icon");
      icon.setAttribute("icon", PRESET_ICONS[preset]);
      icon.setAttribute("aria-hidden", "true");
      const title = document.createElement("span");
      title.textContent = text.presets[preset];
      label.append(icon, title);
      name.append(label);
      row.append(name);

      for (const mode of HVAC_MODES) {
        const temperatureCell = document.createElement("td");
        temperatureCell.classList.add(`mode-${mode}`);
        temperatureCell.classList.add("mode-temperature");
        if (mode === "cool") {
          temperatureCell.classList.add("mode-cool-start");
        }
        if (mode === "heat") {
          temperatureCell.classList.add("mode-heat-start");
        }
        const temperature = document.createElement("input");
        temperature.type = "number";
        temperature.min = "16";
        temperature.max = "30";
        temperature.step = "1";
        temperature.required = true;
        temperature.disabled = this._saving;
        temperature.value = this._presets[preset][mode].temp;
        temperature.dataset.temperature = "";
        temperature.dataset.preset = preset;
        temperature.dataset.mode = mode;
        temperature.classList.add("mode-temperature");
        temperature.classList.add(`mode-${mode}`);
        temperature.setAttribute(
          "aria-label",
          `${text.presets[preset]} - ${text[mode]} - ${text.temperature}`,
        );
        temperatureCell.append(temperature);
        row.append(temperatureCell);

        const fanCell = document.createElement("td");
        fanCell.classList.add(`mode-${mode}`);
        fanCell.classList.add("mode-fan");
        const fan = document.createElement("select");
        fan.disabled = this._saving;
        fan.dataset.fan = "";
        fan.dataset.preset = preset;
        fan.dataset.mode = mode;
        fan.classList.add("mode-fan");
        fan.classList.add(`mode-${mode}`);
        fan.setAttribute(
          "aria-label",
          `${text.presets[preset]} - ${text[mode]} - ${text.fan}`,
        );
        for (const fanMode of FAN_MODES) {
          const option = document.createElement("option");
          option.value = fanMode;
          option.textContent = text.fans[fanMode];
          option.selected = this._presets[preset][mode].fan === fanMode;
          fan.append(option);
        }
        fanCell.append(fan);
        row.append(fanCell);
      }
      body.append(row);
    }
    table.append(body);
    wrapper.append(table);
    return wrapper;
  }
}

customElements.define("tuya-smart-ir-ac-presets", TuyaGlobalPresetsPanel);
