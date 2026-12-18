(() => {
  "use strict";
  const payload = JSON.parse(document.getElementById("map-data").textContent);
  const basemaps = {
    geobasis: { tiles: ["https://sgx.geodatenzentrum.de/wms_basemapde?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=de_basemapde_web_raster_farbe&STYLES=default&CRS=EPSG:3857&BBOX={bbox-epsg-3857}&WIDTH=512&HEIGHT=512&FORMAT=image/png"], attribution: "© GeoBasis-DE / BKG · CC BY 4.0" },
    imagery: { tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"], attribution: "Tiles © Esri" }
  };
  const map = new maplibregl.Map({
    container: "map",
    center: payload.center,
    zoom: payload.zoom,
    style: {
      version: 8,
      glyphs: "https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf",
      sources: {
        geobasis: { type: "raster", tileSize: 512, ...basemaps.geobasis },
        imagery: { type: "raster", tileSize: 256, ...basemaps.imagery }
      },
      layers: [
        { id: "geobasis", type: "raster", source: "geobasis" },
        { id: "imagery", type: "raster", source: "imagery", layout: { visibility: "none" } }
      ]
    }
  });
  map.addControl(new maplibregl.NavigationControl(), "top-left");
  const status = document.getElementById("status");
  const routeSelect = document.getElementById("route");
  const basemapStatus = document.getElementById("basemap-status");
  const basemapRetry = document.getElementById("basemap-retry");
  let basemapRequest = 0;
  function checkBasemap() {
    const request = ++basemapRequest;
    const selected = document.getElementById("basemap").value;
    basemapRetry.hidden = true;
    if (selected === "none") { basemapStatus.textContent = ""; return; }
    basemapStatus.textContent = "Hintergrundkarte wird geprüft …";
    const image = new Image();
    image.onload = () => { if (request === basemapRequest) basemapStatus.textContent = selected === "imagery" ? "Hintergrundkarte: Esri World Imagery" : "Hintergrundkarte: basemap.de"; };
    image.onerror = () => {
      if (request !== basemapRequest) return;
      basemapStatus.textContent = "Hintergrundkarte nicht erreichbar. Internet- oder Proxyverbindung prüfen.";
      basemapRetry.hidden = false;
    };
    image.src = selected === "imagery"
      ? "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/7/42/68"
      : "https://sgx.geodatenzentrum.de/wms_basemapde?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=de_basemapde_web_raster_farbe&STYLES=default&CRS=EPSG:3857&BBOX=1252344,6574807,1408887,6731350&WIDTH=256&HEIGHT=256&FORMAT=image/png";
  }
  basemapRetry.addEventListener("click", () => location.reload());
  checkBasemap();
  let ready = false;
  for (const name of [...new Set(payload.data.routes.features.map(feature => feature.properties.name))].sort((a, b) => a.localeCompare(b, "de"))) {
    routeSelect.add(new Option(name, name));
  }
  map.on("load", () => {
    map.addSource("routes", { type: "geojson", data: payload.data.routes });
    map.addSource("masts", { type: "geojson", data: payload.data.masts });
    map.addLayer({ id: "routes", type: "line", source: "routes", paint: { "line-color": "#202428", "line-width": 3 } });
    map.addLayer({ id: "masts", type: "circle", source: "masts", paint: { "circle-color": "#183d49", "circle-radius": 4, "circle-stroke-color": "#ffffff", "circle-stroke-width": 1 } });
    status.textContent = `${payload.data.masts.features.length.toLocaleString("de-DE")} Masten · ${new Set(payload.data.routes.features.map(feature => feature.properties.name)).size.toLocaleString("de-DE")} Trassen`;
    window.initializeMitnetzFeatures(map, payload.data);
    ready = true;
    map.on("click", "masts", event => {
      const feature = event.features[0];
      new maplibregl.Popup().setLngLat(feature.geometry.coordinates).setHTML(feature.properties.details).addTo(map);
    });
    map.on("mouseenter", "masts", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "masts", () => { map.getCanvas().style.cursor = ""; });
    document.getElementById("basemap").addEventListener("change", event => {
      const selected = event.target.value;
      for (const layer of ["geobasis", "imagery"]) {
        map.setLayoutProperty(layer, "visibility", selected === layer ? "visible" : "none");
      }
      checkBasemap();
    });
  });
  map.on("error", () => { status.textContent = "Kartenhintergrund nicht erreichbar oder Darstellungsfehler."; });
  window.mitnetz3d = {
    whenReady: () => ready ? Promise.resolve() : new Promise(resolve => map.once("load", resolve)),
    addLayer: layer => map.addLayer(layer),
    removeLayer: id => { if (map.getLayer(id)) map.removeLayer(id); }
  };
})();