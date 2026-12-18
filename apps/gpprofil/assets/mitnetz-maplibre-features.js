window.initializeMitnetzFeatures = (map, data) => {
  "use strict";
  const element = id => document.getElementById(id);
  const model = data.model || { lines: [], times: [], profileFiles: {}, beseilungsLegend: [] };
  const lines = new Map(model.lines.map(line => [line.name, line]));
  const consensus = new Map(Object.entries(data.consensus || {}));
  const profiles = new Map();
  const requests = new Map();
  const empty = { type: "FeatureCollection", features: [] };
  const phaseColors = { L1: "#ffff00", L2: "#007f00", L3: "#7c00a5" };
  const loadColors = ["#006400", "#008000", "#32cd32", "#9acd32", "#ffff00", "#ffd700", "#ffa500", "#ff8c00", "#ff4500", "#ff2400", "#ff0000"];
  const palette = ["#4575b4", "#74add1", "#abd9e9", "#e0f3f8", "#ffffbf", "#fee090", "#fdae61", "#f46d43", "#d73027", "#7b3294"];
  const route = element("route"), colorMode = element("line-color"), time = element("time");
  const systemSides = [...new Set(["A", "B", ...(data.systems || empty).features.map(feature => feature.properties.side)])].sort();
  let timer = null, selection = 0;
  time.max = Math.max(0, model.times.length - 1);
  element("time-label").textContent = model.times[0] || "";

  map.addSource("phases", { type: "geojson", data: data.phases || empty });
  map.addSource("phase-links", { type: "geojson", data: data.phaseLinks || empty });
  map.addSource("systems", { type: "geojson", data: data.systems || empty });
  map.addLayer({ id: "route-system-a", type: "line", source: "routes", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#202428", "line-width": 6 } }, "routes");
  map.setPaintProperty("routes", "line-width", 3);
  for (const side of systemSides) {
    map.addLayer({ id: `system-${side}`, type: "line", source: "systems", filter: ["==", ["get", "side"], side], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#808890", "line-width": 3, "line-offset": ["coalesce", ["get", "offset"], 0], "line-opacity": ["case", ["==", ["get", "system"], ""], 0.45, 1] } }, "masts");
  }
  map.addLayer({ id: "route-plan-conductor", type: "line", source: "routes", filter: ["has", "plan_conductor"], layout: { "visibility": "none", "line-cap": "butt" }, paint: { "line-color": ["coalesce", ["get", "plan_color"], "#808890"], "line-width": 3, "line-dasharray": [2, 1] } }, "masts");
  for (const [phase, color] of Object.entries(phaseColors)) map.addLayer({ id: `phase-${phase}`, type: "line", source: "phases", paint: { "line-color": color, "line-width": 2 } }, "masts");
  map.addLayer({ id: "phase-links", type: "circle", source: "phase-links", paint: { "circle-color": "#f3d45c", "circle-radius": 4 } }, "masts");
  map.addLayer({ id: "mast-labels", type: "symbol", source: "masts", minzoom: 10, layout: { "text-field": ["coalesce", ["get", "number"], ""], "text-font": ["Noto Sans Regular"], "text-size": 10, "text-offset": [0.8, -0.5], "text-anchor": "left" }, paint: { "text-color": "#182b30", "text-halo-color": "#fff", "text-halo-width": 1 } });

  function loadProfile(name) {
    if (profiles.has(name)) return Promise.resolve(profiles.get(name));
    if (requests.has(name)) return requests.get(name);
    const path = model.profileFiles && model.profileFiles[name];
    if (!path) return Promise.reject(new Error("Kein Lastgang zugeordnet."));
    const request = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = path;
      script.onload = () => {
        const values = window.__gpProfileData && window.__gpProfileData[name];
        script.remove();
        if (!Array.isArray(values)) return reject(new Error("Lastgang nicht lesbar."));
        profiles.set(name, values);
        resolve(values);
      };
      script.onerror = () => { script.remove(); reject(new Error("Lastgang nicht erreichbar.")); };
      document.head.appendChild(script);
    });
    requests.set(name, request);
    request.catch(() => requests.delete(name));
    return request;
  }
  const numeric = value => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
  function quantiles(property) {
    const values = model.lines.map(line => line.properties && line.properties[property]).filter(numeric).map(Number).sort((a, b) => a - b);
    return values.length ? Array.from({ length: 9 }, (_, index) => values[Math.floor((index + 1) * (values.length - 1) / 10)]) : [];
  }
  function lineColor(line, property, steps) {
    if (property === "route" || property === "phases") return "#202428";
    if (!line) return "#808890";
    if (property === "beseilung") return line.properties?.beseilung ? line.properties.beseilung_farbe || "#8a949e" : "#8a949e";
    let value = line.properties && line.properties[property];
    if (property === "auslastung") {
      const current = profiles.get(line.profile)?.[Number(time.value)];
      const capacity = line.properties && line.properties.Izul_Last;
      value = numeric(current) && numeric(capacity) && Number(capacity) !== 0 ? Math.abs(Number(current)) * 1e6 / (Math.sqrt(3) * 110000) / Number(capacity) * 100 : null;
    }
    if (!numeric(value)) return "#808890";
    const number = Number(value);
    if (property === "auslastung") return loadColors[Math.min(10, Math.floor(Math.max(0, Math.min(100, number)) / 10))];
    if (property === "Trassierung") return number <= 40 ? "#f1d400" : number <= 60 ? "#ff8c00" : "#d7191c";
    const index = steps.filter(boundary => number > boundary).length;
    return (property === "Auslastung Mittel 2025" || property === "Relative Auslastung Mittel" ? loadColors : palette)[index];
  }
  function legendRow(container, label, color) {
    const row = document.createElement("div"), swatch = document.createElement("span");
    row.className = "legend-row"; swatch.className = "swatch"; swatch.style.backgroundColor = color;
    row.append(swatch, document.createTextNode(label)); container.appendChild(row);
  }
  function updateColors() {
    const property = colorMode.value, steps = quantiles(property);
    function modelColor(field) {
      const expression = ["match", ["get", field]];
      for (const [name, line] of lines) if (name) expression.push(name, lineColor(line, property, steps));
      expression.push("#808890");
      return expression.length > 3 ? expression : "#808890";
    }
    function systemColor(field) {
      const expression = ["match", ["get", field]];
      for (const [name, common] of consensus) if (name) expression.push(name, lineColor(common, property, steps));
      expression.push("#808890");
      return expression.length > 3 ? expression : "#808890";
    }
    function assignedColor(modelField, systemField) {
      return ["case", ["!=", ["coalesce", ["get", modelField], ""], ""], modelColor(modelField), systemColor(systemField)];
    }
    const plain = property === "route" || property === "phases";
    const first = assignedColor("model_A", "system_A"), second = assignedColor("model_B", "system_B");
    const overviewColor = value => plain ? "#202428" : ["case", ["coalesce", ["get", "has_extra_systems"], false], "#808890", value];
    map.setPaintProperty("route-system-a", "line-color", overviewColor(first));
    map.setPaintProperty("routes", "line-color", overviewColor(second));
    const color = plain ? ["case", ["==", ["get", "system"], ""], "#808890", "#202428"] : assignedColor("model", "system");
    for (const side of systemSides) map.setPaintProperty(`system-${side}`, "line-color", color);
    element("time-controls").hidden = !element("show-routes").checked || property !== "auslastung";
    const legend = element("line-legend");
    legend.replaceChildren(); legend.hidden = !element("show-routes").checked || ["route", "phases"].includes(property);
    if (legend.hidden) return;
    if (property === "beseilung") {
      for (const item of [...(model.beseilungsLegend || [])].sort((a, b) => (a.mw ?? Infinity) - (b.mw ?? Infinity) || (a.amp ?? Infinity) - (b.amp ?? Infinity) || a.name.localeCompare(b.name))) legendRow(legend, `${item.name} · ${item.mw ?? "–"} MW · ${item.amp ?? "–"} A`, item.farbe);
      if ((data.plan_conductors || []).length) {
        const heading = document.createElement("div");
        heading.textContent = "LF-Plan · ungeprüft · Systemseite offen";
        legend.appendChild(heading);
        for (const item of data.plan_conductors) legendRow(legend, item.name, item.color);
      }
    } else if (property === "auslastung") loadColors.forEach((color, index) => legendRow(legend, `${index * 10} %`, color));
    else if (property === "Trassierung") [["40 °C", "#f1d400"], ["60 °C", "#ff8c00"], ["80 °C", "#d7191c"]].forEach(([label, color]) => legendRow(legend, label, color));
    else steps.forEach((value, index) => legendRow(legend, `Stufe ${index + 1}: ${value}`, lineColor({ properties: { [property]: value } }, property, steps)));
    legendRow(legend, "Ungeklärt oder mehr als zwei Systeme", "#808890");
    if (map.getZoom() < 11) {
      const description = document.createElement("div");
      description.textContent = "Übersicht: Rand System A, Mitte System B";
      legend.appendChild(description);
    }
  }
  function updateVisibility() {
    const selected = route.value, show = element("show-routes").checked, phaseMode = colorMode.value === "phases";
    const phaseVisible = show && phaseMode && map.getZoom() >= 13;
    const systemsVisible = show && !phaseVisible && map.getZoom() >= 11;
    const selectedFilter = property => selected ? ["==", ["get", property], selected] : ["all"];
    map.setFilter("routes", selectedFilter("name"));
    map.setFilter("route-system-a", selectedFilter("name"));
    map.setFilter("route-plan-conductor", ["all", ["has", "plan_conductor"], selectedFilter("name")]);
    map.setLayoutProperty("routes", "visibility", show && !phaseVisible && !systemsVisible ? "visible" : "none");
    map.setLayoutProperty("route-system-a", "visibility", show && !phaseVisible && !systemsVisible ? "visible" : "none");
    map.setLayoutProperty("route-plan-conductor", "visibility", show && colorMode.value === "beseilung" ? "visible" : "none");
    for (const side of systemSides) {
      map.setFilter(`system-${side}`, ["all", ["==", ["get", "side"], side], selectedFilter("name")]);
      map.setLayoutProperty(`system-${side}`, "visibility", systemsVisible ? "visible" : "none");
    }
    for (const phase of Object.keys(phaseColors)) {
      map.setFilter(`phase-${phase}`, ["all", ["==", ["get", "phase"], phase], selectedFilter("route")]);
      map.setLayoutProperty(`phase-${phase}`, "visibility", phaseVisible && element(`show-${phase}`).checked ? "visible" : "none");
    }
    map.setFilter("phase-links", selectedFilter("route"));
    map.setLayoutProperty("phase-links", "visibility", phaseVisible && element("show-links").checked ? "visible" : "none");
    element("phase-controls").hidden = !show || !phaseMode;
    const available = (data.phases || empty).features.some(feature => !selected || feature.properties.route === selected);
    element("phase-status").textContent = !available ? (selected ? "Für diese Trasse sind keine Phasen zugeordnet." : "Keine Phasen zugeordnet.") : map.getZoom() < 13 ? "Phasen ab Zoomstufe 13 sichtbar." : "";
    updateColors();
  }
  function updateMasts() {
    const column = element("mast-damage").value, visible = element("show-masts").checked;
    for (const layer of ["masts", "mast-labels"]) map.setLayoutProperty(layer, "visibility", visible ? "visible" : "none");
    const expression = column ? ["match", ["coalesce", ["get", column], ""], "sk.0", "#2ca25f", "0", "#2ca25f", "sk.1", "#f1d400", "1", "#f1d400", "sk.2", "#ff8c00", "2", "#ff8c00", "sk.3", "#d7191c", "3", "#d7191c", "#808890"] : "#183d49";
    map.setPaintProperty("masts", "circle-color", expression);
    map.setPaintProperty("masts", "circle-radius", column ? ["interpolate", ["linear"], ["zoom"], 8, 6, 9, 4.5] : 3);
    const legend = element("damage-legend"); legend.replaceChildren(); legend.hidden = !visible || !column;
    if (!legend.hidden) [["Sk.0", "#2ca25f"], ["Sk.1", "#f1d400"], ["Sk.2", "#ff8c00"], ["Sk.3", "#d7191c"]].forEach(([label, color]) => legendRow(legend, label, color));
  }
  async function showProfile(feature, lngLat) {
    const current = ++selection, line = lines.get(feature.properties.model), content = document.createElement("div");
    const heading = document.createElement("strong");
    const details = document.createElement("div");
    const chartContent = document.createElement("div");
    heading.textContent = `${feature.properties.name} · System ${feature.properties.side}`;
    details.textContent = `${feature.properties.system || "System ungeklärt"} · ${feature.properties.model || "Modellabschnitt ungeklärt"}${feature.properties.lth_tid ? ` · LTH-TID ${feature.properties.lth_tid}` : ""} · ${feature.properties.status}`;
    const commonKeys = !line ? Object.keys(consensus.get(feature.properties.system)?.properties || {}) : [];
    if (commonKeys.length) details.textContent += ` · Einheitlich im vorhandenen Knotenmodell: ${commonKeys.join(", ")}`;
    chartContent.textContent = line?.profile ? "Lastgang wird geladen …" : "Kein Lastgang zugeordnet.";
    content.append(heading, details, chartContent);
    const popup = new maplibregl.Popup({ maxWidth: "300px" }).setLngLat(lngLat).setDOMContent(content).addTo(map);
    popup.on("close", () => { selection++; });
    if (!line?.profile) return;
    try {
      const values = await loadProfile(line.profile);
      if (current !== selection) return;
      const samples = values.filter(numeric).map(Number);
      if (!samples.length) { chartContent.textContent = "Keine Lastgangwerte vorhanden."; return; }
      const minimum = Math.min(...samples), maximum = Math.max(...samples), span = maximum - minimum || 1, stride = Math.max(1, Math.ceil(samples.length / 160));
      const points = samples.filter((_, index) => index % stride === 0).map((value, index, array) => `${12 + index * 236 / Math.max(1, array.length - 1)},${110 - (value - minimum) / span * 90}`).join(" ");
      const title = document.createElement("strong"), summary = document.createElement("div"), chart = document.createElementNS("http://www.w3.org/2000/svg", "svg"), polyline = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
      title.textContent = `${line.name} · Jahreslastgang`; summary.textContent = `${line.profile} · Min ${minimum.toFixed(1)} MW · Max ${maximum.toFixed(1)} MW`;
      chart.setAttribute("viewBox", "0 0 260 120"); chart.setAttribute("width", "260");
      polyline.setAttribute("points", points); polyline.setAttribute("fill", "none"); polyline.setAttribute("stroke", "#14765e"); polyline.setAttribute("stroke-width", "2");
      chart.appendChild(polyline); chartContent.replaceChildren(title, summary, chart);
    } catch (error) { if (current === selection) chartContent.textContent = error.message; }
  }
  function showOverview(feature, lngLat) {
    const properties = feature.properties;
    const content = document.createElement("div");
    const heading = document.createElement("strong");
    heading.textContent = `${properties.name} · Mast ${properties.mast_start}–${properties.mast_end}`;
    content.appendChild(heading);
    if (properties.topology && properties.topology !== "Bestand oder bestätigt") {
      const source = document.createElement("div");
      source.textContent = properties.topology;
      content.appendChild(source);
    }
    if (properties.plan_conductor) {
      const conductor = document.createElement("div");
      const partial = String(properties.plan_status || "").includes("kandidat_plan_mastbereich_ungeprueft") ? " · Grenzmasten fehlen" : "";
      conductor.textContent = `LF-Plan: ${properties.plan_conductor} · Systemseite ungeklärt · ${properties.plan_bls ? `BL ${properties.plan_bls}` : "ohne eindeutige BL"}${partial} · ungeprüft`;
      content.appendChild(conductor);
    }
    const sides = ["A", "B", ...String(properties.extra_sides || "").split(",").filter(Boolean)];
    for (const side of sides) {
      const row = document.createElement("div");
      row.textContent = `System ${side}: ${properties[`system_${side}`] || "ungeklärt"} · ${properties[`model_${side}`] || "kein eindeutiger Modellabschnitt"}`;
      content.appendChild(row);
      if (properties[`model_${side}`]) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = `Lastgang System ${side}`;
        button.addEventListener("click", () => {
          popup.remove();
          showProfile({ properties: { name: properties.name, side, system: properties[`system_${side}`], model: properties[`model_${side}`], lth_tid: properties[`lth_tid_${side}`], status: properties[`status_${side}`] } }, lngLat);
        });
        content.appendChild(button);
      }
    }
    const popup = new maplibregl.Popup({ maxWidth: "300px" }).setLngLat(lngLat).setDOMContent(content).addTo(map);
  }
  function update380() {
    const active = element("show-380").checked;
    if (!map.getSource("power") && active) {
      const voltage = ["any", ...["voltage", "voltage_2", "voltage_3", "voltage_4"].map(field => ["==", ["get", field], 380])];
      map.addSource("power", { type: "vector", tiles: ["https://openinframap.org/map/power/{z}/{x}/{y}.pbf"], maxzoom: 17, bounds: [9.7, 49.9, 15.2, 55.0], attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap-Mitwirkende</a> · <a href="https://openinframap.org/copyright">OpenInfraMap</a>' });
      map.addLayer({ id: "power-lines", type: "line", source: "power", "source-layer": "power_line", filter: ["all", voltage, ["!=", ["get", "disused"], true], ["!=", ["get", "construction"], true], ["!=", ["get", "line"], "busbar"], ["!=", ["get", "line"], "bay"]], paint: { "line-color": "#6f42c1", "line-width": 3 } });
      map.addLayer({ id: "power-substations", type: "circle", source: "power", "source-layer": "power_substation_point", filter: voltage, paint: { "circle-radius": 4, "circle-color": "#6f42c1", "circle-stroke-color": "#fff", "circle-stroke-width": 1 } });
    }
    for (const layer of ["power-lines", "power-substations"]) if (map.getLayer(layer)) map.setLayoutProperty(layer, "visibility", active ? "visible" : "none");
    element("status-380").textContent = active ? "380 kV: OpenInfraMap / OpenStreetMap" : "";
  }
  element("show-masts").addEventListener("change", updateMasts);
  element("mast-damage").addEventListener("change", updateMasts);
  element("show-routes").addEventListener("change", updateVisibility);
  route.addEventListener("change", () => {
    const bounds = new maplibregl.LngLatBounds();
    for (const feature of data.routes.features) if (feature.properties.name === route.value) {
      const paths = feature.geometry.type === "LineString" ? [feature.geometry.coordinates] : feature.geometry.coordinates;
      for (const path of paths) for (const coordinate of path) bounds.extend(coordinate);
    }
    if (!bounds.isEmpty()) map.fitBounds(bounds, { padding: 70, maxZoom: 13 });
    updateVisibility();
  });
  for (const phase of Object.keys(phaseColors)) element(`show-${phase}`).addEventListener("change", updateVisibility);
  element("show-links").addEventListener("change", updateVisibility);
  colorMode.addEventListener("change", async () => {
    updateVisibility();
    if (colorMode.value !== "auslastung") return;
    element("time-label").textContent = "Lastgänge werden geladen …";
    const names = new Set((data.systems || empty).features.map(feature => lines.get(feature.properties.model)?.profile).filter(Boolean));
    const results = await Promise.allSettled([...names].map(loadProfile));
    if (colorMode.value !== "auslastung") return;
    element("time-label").textContent = results.some(result => result.status === "rejected") ? "Einige Lastgänge konnten nicht geladen werden." : model.times[Number(time.value)] || "";
    updateColors();
  });
  time.addEventListener("input", () => { element("time-label").textContent = model.times[Number(time.value)] || ""; updateColors(); });
  element("play").addEventListener("click", () => {
    if (timer) { clearInterval(timer); timer = null; element("play").textContent = "▶"; element("play").setAttribute("aria-label", "Wiedergabe starten"); return; }
    element("play").textContent = "Ⅱ"; element("play").setAttribute("aria-label", "Wiedergabe anhalten");
    timer = setInterval(() => { if (Number(time.max) > 0) { time.value = String((Number(time.value) + 1) % (Number(time.max) + 1)); time.dispatchEvent(new Event("input")); } }, 250);
  });
  element("show-380").addEventListener("change", update380);
  map.on("zoomend", updateVisibility);
  map.on("click", "routes", event => showOverview(event.features[0], event.lngLat));
  map.on("click", "route-plan-conductor", event => showOverview(event.features[0], event.lngLat));
  for (const side of systemSides) map.on("click", `system-${side}`, event => showProfile(event.features[0], event.lngLat));
  map.on("click", "phase-links", event => new maplibregl.Popup().setLngLat(event.features[0].geometry.coordinates).setText(event.features[0].properties.details).addTo(map));
  const hover = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
  map.on("mousemove", "routes", event => {
    const properties = event.features[0].properties;
    hover.setLngLat(event.lngLat).setText(`${properties.name} · Mast ${properties.mast_start}–${properties.mast_end}\n${properties.topology || ""}\nSystem A: ${properties.system_A || "ungeklärt"}\nSystem B: ${properties.system_B || "ungeklärt"}`).addTo(map);
    map.getCanvas().style.cursor = "pointer";
  });
  map.on("mouseleave", "routes", () => { hover.remove(); map.getCanvas().style.cursor = ""; });
  map.on("mousemove", "route-plan-conductor", event => {
    const properties = event.features[0].properties;
    const partial = String(properties.plan_status || "").includes("kandidat_plan_mastbereich_ungeprueft") ? " · Grenzmasten fehlen" : "";
    hover.setLngLat(event.lngLat).setText(`${properties.name} · Mast ${properties.mast_start}–${properties.mast_end}\nLF-Plan: ${properties.plan_conductor}\nSystemseite ungeklärt · ${properties.plan_bls ? `BL ${properties.plan_bls}` : "ohne eindeutige BL"}${partial} · ungeprüft\n${properties.plan_sources || ""}`).addTo(map);
    map.getCanvas().style.cursor = "pointer";
  });
  map.on("mouseleave", "route-plan-conductor", () => { hover.remove(); map.getCanvas().style.cursor = ""; });
  for (const side of systemSides) {
    map.on("mousemove", `system-${side}`, event => {
      const properties = event.features[0].properties;
      const common = !properties.model && properties.gemeinsame_werte ? `\nEinheitlich im vorhandenen Knotenmodell: ${properties.gemeinsame_werte}` : "";
      hover.setLngLat(event.lngLat).setText(`${properties.name} · Mast ${properties.mast_start}–${properties.mast_end}\nSystem ${side}: ${properties.system || "ungeklärt"}\nModell: ${properties.model || "ungeklärt"} · ${properties.status}${common}`).addTo(map);
      map.getCanvas().style.cursor = "pointer";
    });
    map.on("mouseleave", `system-${side}`, () => { hover.remove(); map.getCanvas().style.cursor = ""; });
  }
  for (const phase of Object.keys(phaseColors)) {
    map.on("mousemove", `phase-${phase}`, event => {
      const properties = event.features[0].properties;
      hover.setLngLat(event.lngLat).setText(`${properties.route} · System ${properties.side} · Phase ${properties.phase} (LFP-Modell)`).addTo(map);
    });
    map.on("mouseleave", `phase-${phase}`, () => hover.remove());
  }
  map.on("error", event => { if (event.sourceId === "power") element("status-380").textContent = "380-kV-Kacheln nicht erreichbar"; });
  updateMasts(); updateVisibility();
};