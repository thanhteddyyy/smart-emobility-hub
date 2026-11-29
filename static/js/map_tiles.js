/* Bộ nạp bản đồ tin cậy 3 lớp cho E-Hub:
   1. Dual-CDN Leaflet (jsDelivr chính + unpkg dự phòng tự động).
   2. Tự động chuyển đổi nhiều máy chủ bản đồ miễn phí không cần API key (OSM -> OSM DE -> Esri Street -> Esri Topo) + chế độ Ảnh vệ tinh (Esri World Imagery + nhãn đường).
   3. Lớp nền vector nội bộ khu vực ĐHQG-HCM hiển thị ngay dưới tilePane (không bao giờ xám trắng) + hỗ trợ vẽ đường bám phố qua OSRM. */
(function () {
  const PROVIDER_KEY = "ehub-map-provider-v4";
  const MODE_KEY = "ehub-map-mode-v1";
  const routeCache = new Map();

  const TILE_PROVIDERS = [
    {
      name: "OpenStreetMap",
      url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
      options: {
        maxZoom: 19,
        attribution: "© OpenStreetMap contributors",
      },
    },
    {
      name: "OpenStreetMap DE",
      url: "https://tile.openstreetmap.de/{z}/{x}/{y}.png",
      options: {
        maxZoom: 19,
        attribution: "© OpenStreetMap contributors",
      },
    },
    {
      name: "Esri World Street Map",
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
      options: {
        maxZoom: 19,
        attribution: "Tiles © Esri",
      },
    },
    {
      name: "Esri World Topo Map",
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
      options: {
        maxZoom: 19,
        attribution: "Tiles © Esri",
      },
    },
  ];

  const SATELLITE_LAYERS = [
    {
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      options: {
        maxZoom: 19,
        attribution: "Tiles © Esri",
      },
    },
    {
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}",
      options: {
        maxZoom: 19,
        opacity: 0.75,
      },
    },
    {
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
      options: {
        maxZoom: 19,
      },
    },
  ];

  const readyQueue = [];
  const errorQueue = [];
  let fallbackTried = false;
  let failedAll = false;

  function flushQueue(queue) {
    const callbacks = queue.splice(0, queue.length);
    callbacks.forEach(function (fn) {
      try {
        fn();
      } catch (err) {
        console.error("[EHubMap] callback error:", err);
      }
    });
  }

  function _notifyReady() {
    if (!window.L) return;
    errorQueue.length = 0;
    flushQueue(readyQueue);
  }

  function _loadFallbackLeaflet() {
    if (window.L) {
      _notifyReady();
      return;
    }
    if (fallbackTried) {
      failedAll = true;
      readyQueue.length = 0;
      flushQueue(errorQueue);
      return;
    }
    fallbackTried = true;
    const script = document.createElement("script");
    script.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
    script.onload = _notifyReady;
    script.onerror = function () {
      failedAll = true;
      readyQueue.length = 0;
      flushQueue(errorQueue);
    };
    document.head.appendChild(script);
  }

  function onReady(cb, onError) {
    if (window.L) {
      if (typeof cb === "function") {
        try {
          cb();
        } catch (err) {
          console.error("[EHubMap] init error:", err);
        }
      }
      return;
    }
    if (failedAll) {
      if (typeof onError === "function") onError();
      return;
    }
    if (typeof cb === "function") readyQueue.push(cb);
    if (typeof onError === "function") errorQueue.push(onError);
  }

  function readToken(name, fallback) {
    try {
      const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      return value || fallback;
    } catch (e) {
      return fallback;
    }
  }

  function addCampusUnderlay(map) {
    if (!map || !window.L || map._ehubUnderlayAdded) return;
    map._ehubUnderlayAdded = true;

    const pane = map.getPane("ehubCampusUnderlay") || map.createPane("ehubCampusUnderlay");
    pane.style.zIndex = "150";
    pane.style.pointerEvents = "none";

    const gridLayers = [];
    const parkLayers = [];
    const waterLayers = [];
    const roadCasingLayers = [];
    const roadCoreLayers = [];
    const metroLayers = [];

    function getMapPalette() {
      return {
        park: readToken("--map-park", "#d6ecd9"),
        parkStroke: readToken("--map-park-stroke", "#b7dcc0"),
        water: readToken("--map-water", "#bfe0f7"),
        waterStroke: readToken("--map-water-stroke", "#8ec2eb"),
        road: readToken("--map-road", "#ffffff"),
        roadCasing: readToken("--map-road-casing", "#cbd5e1"),
        metro: readToken("--map-metro", "#49beff"),
        grid: readToken("--map-grid", "rgba(42, 53, 71, 0.08)"),
      };
    }

    const palette = getMapPalette();

    // 1. Lưới tọa độ nhẹ bao phủ KĐT ĐHQG-HCM
    for (let lat = 10.858; lat <= 10.8921; lat += 0.004) {
      gridLayers.push(
        L.polyline(
          [
            [lat, 106.772],
            [lat, 106.818],
          ],
          { pane: "ehubCampusUnderlay", interactive: false, color: palette.grid, weight: 1 }
        ).addTo(map)
      );
    }
    for (let lng = 106.772; lng <= 106.8181; lng += 0.004) {
      gridLayers.push(
        L.polyline(
          [
            [10.858, lng],
            [10.892, lng],
          ],
          { pane: "ehubCampusUnderlay", interactive: false, color: palette.grid, weight: 1 }
        ).addTo(map)
      );
    }

    // 2. Các phân khu khuôn viên xanh (BK CS2, KTX Khu A, KTX Khu B, NVH Sinh viên)
    const campusZones = [
      [[10.8792, 106.8035], [10.8826, 106.8035], [10.8826, 106.8078], [10.8792, 106.8078]],
      [[10.8764, 106.8042], [10.8790, 106.8042], [10.8790, 106.8086], [10.8764, 106.8086]],
      [[10.8808, 106.7802], [10.8848, 106.7802], [10.8848, 106.7852], [10.8808, 106.7852]],
      [[10.8736, 106.7988], [10.8768, 106.7988], [10.8768, 106.8028], [10.8736, 106.8028]],
    ];
    campusZones.forEach(function (coords) {
      parkLayers.push(
        L.polygon(coords, {
          pane: "ehubCampusUnderlay",
          interactive: false,
          color: palette.parkStroke,
          weight: 1.5,
          fillColor: palette.park,
          fillOpacity: 0.9,
        }).addTo(map)
      );
    });

    // 3. Hồ Đá
    waterLayers.push(
      L.polygon(
        [
          [10.8812, 106.7938],
          [10.8838, 106.7955],
          [10.8832, 106.7988],
          [10.8800, 106.7992],
          [10.8788, 106.7962],
        ],
        {
          pane: "ehubCampusUnderlay",
          interactive: false,
          color: palette.waterStroke,
          weight: 1.5,
          fillColor: palette.water,
          fillOpacity: 0.92,
        }
      ).addTo(map)
    );

    // 4. Các trục đường chính nối 5 Hub
    const roads = [
      {
        coords: [[10.8615, 106.7840], [10.8648, 106.7950], [10.8664, 106.8010], [10.8688, 106.8085], [10.8725, 106.8155]],
        casingWeight: 10,
        coreWeight: 6.5,
      },
      {
        coords: [[10.8664, 106.8010], [10.8710, 106.8005], [10.8752, 106.8007], [10.8783, 106.8063], [10.8806, 106.8054], [10.8845, 106.8050]],
        casingWeight: 7,
        coreWeight: 4.5,
      },
      {
        coords: [[10.8752, 106.8007], [10.8772, 106.7955], [10.8795, 106.7895], [10.8826, 106.7825], [10.8855, 106.7775]],
        casingWeight: 7,
        coreWeight: 4.5,
      },
      {
        coords: [[10.8806, 106.8054], [10.8822, 106.8005], [10.8842, 106.7935], [10.8826, 106.7825]],
        casingWeight: 6,
        coreWeight: 3.5,
      },
      {
        coords: [[10.8826, 106.7825], [10.8745, 106.7855], [10.8648, 106.7950]],
        casingWeight: 6,
        coreWeight: 3.5,
      },
    ];

    roads.forEach(function (road) {
      roadCasingLayers.push(
        L.polyline(road.coords, {
          pane: "ehubCampusUnderlay",
          interactive: false,
          color: palette.roadCasing,
          weight: road.casingWeight,
          lineCap: "round",
          lineJoin: "round",
        }).addTo(map)
      );
      roadCoreLayers.push(
        L.polyline(road.coords, {
          pane: "ehubCampusUnderlay",
          interactive: false,
          color: palette.road,
          weight: road.coreWeight,
          lineCap: "round",
          lineJoin: "round",
        }).addTo(map)
      );
    });

    // Tuyến Metro số 1 chạy song song phía bắc Xa lộ Hà Nội
    metroLayers.push(
      L.polyline(
        [
          [10.8619, 106.7840],
          [10.8652, 106.7950],
          [10.8668, 106.8010],
          [10.8692, 106.8085],
          [10.8729, 106.8155],
        ],
        {
          pane: "ehubCampusUnderlay",
          interactive: false,
          color: palette.metro,
          weight: 3,
          dashArray: "8 6",
        }
      ).addTo(map)
    );

    // 5. Nhãn khu vực nội bộ (song ngữ VN/EN)
    const underlayLabelSpecs = [
      { pos: [10.8814, 106.7966], vi: "Hồ Đá", en: "Stone Lake" },
      { pos: [10.8768, 106.7960], vi: "KĐT ĐHQG-HCM", en: "VNU-HCM Urban Campus" },
      { pos: [10.8654, 106.8008], vi: "Xa lộ Hà Nội · Metro #1", en: "Hanoi Hwy · Metro #1" },
    ];
    const underlayLabels = underlayLabelSpecs.map(function (item) {
      const isEn = (document.documentElement.lang || "vi").toLowerCase().startsWith("en");
      const marker = L.marker(item.pos, {
        pane: "ehubCampusUnderlay",
        interactive: false,
        keyboard: false,
        icon: L.divIcon({
          className: "ehub-map-label",
          iconSize: null,
          html: isEn ? item.en : item.vi,
        }),
      }).addTo(map);
      return { marker: marker, spec: item };
    });

    function syncUnderlayLabels() {
      const isEn = (document.documentElement.lang || "vi").toLowerCase().startsWith("en");
      underlayLabels.forEach(function (entry) {
        const el = entry.marker.getElement();
        if (el) el.textContent = isEn ? entry.spec.en : entry.spec.vi;
      });
    }
    document.addEventListener("ehub:langchange", syncUnderlayLabels);

    // Đồng bộ màu nền vector khi đổi Sáng/Tối
    if (typeof MutationObserver !== "undefined") {
      const themeObserver = new MutationObserver(function () {
        const next = getMapPalette();
        gridLayers.forEach(function (l) { l.setStyle({ color: next.grid }); });
        parkLayers.forEach(function (l) { l.setStyle({ color: next.parkStroke, fillColor: next.park }); });
        waterLayers.forEach(function (l) { l.setStyle({ color: next.waterStroke, fillColor: next.water }); });
        roadCasingLayers.forEach(function (l) { l.setStyle({ color: next.roadCasing }); });
        roadCoreLayers.forEach(function (l) { l.setStyle({ color: next.road }); });
        metroLayers.forEach(function (l) { l.setStyle({ color: next.metro }); });
      });
      themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
      map.on("unload", function () {
        themeObserver.disconnect();
        document.removeEventListener("ehub:langchange", syncUnderlayLabels);
      });
    } else {
      map.on("unload", function () {
        document.removeEventListener("ehub:langchange", syncUnderlayLabels);
      });
    }
  }

  function injectControlStyles() {
    if (document.getElementById("ehub-map-mode-style")) return;
    const style = document.createElement("style");
    style.id = "ehub-map-mode-style";
    style.textContent = [
      ".ehub-map-mode-ctrl{display:inline-flex;gap:2px;padding:3px;border-radius:999px;background:var(--color-surface,#ffffff);border:1px solid var(--color-border,#cbd5e1);box-shadow:0 2px 8px rgba(15,23,42,.18);backdrop-filter:blur(6px)}",
      ".ehub-map-mode-btn{border:0;background:transparent;color:var(--color-text,#1e293b);font:600 11px/1.2 'Be Vietnam Pro',system-ui,sans-serif;padding:5px 10px;border-radius:999px;cursor:pointer;white-space:nowrap;transition:background-color .15s,color .15s}",
      ".ehub-map-mode-btn:hover{background:rgba(148,163,184,.18)}",
      ".ehub-map-mode-btn.is-active{background:var(--color-primary,#2563eb);color:#ffffff}",
    ].join("");
    document.head.appendChild(style);
  }

  function fetchStreetRoute(start, end, profile) {
    if (!Array.isArray(start) || !Array.isArray(end) || start.length < 2 || end.length < 2) {
      return Promise.resolve(null);
    }
    const allowed = { foot: "foot", bike: "bike", driving: "driving" };
    const osrmProfile = allowed[profile] || "foot";
    const lat1 = Number(start[0]);
    const lng1 = Number(start[1]);
    const lat2 = Number(end[0]);
    const lng2 = Number(end[1]);
    if ([lat1, lng1, lat2, lng2].some(function (n) { return !isFinite(n); })) {
      return Promise.resolve(null);
    }

    const key = [
      osrmProfile,
      lat1.toFixed(5) + "," + lng1.toFixed(5),
      lat2.toFixed(5) + "," + lng2.toFixed(5),
    ].join(":");
    if (routeCache.has(key)) {
      return Promise.resolve(routeCache.get(key));
    }

    const url =
      "https://router.project-osrm.org/route/v1/" +
      osrmProfile +
      "/" +
      lng1 +
      "," +
      lat1 +
      ";" +
      lng2 +
      "," +
      lat2 +
      "?overview=full&geometries=geojson";

    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = controller ? setTimeout(function () { controller.abort(); }, 2500) : null;

    return fetch(url, controller ? { signal: controller.signal } : undefined)
      .then(function (res) {
        if (!res || !res.ok) return null;
        return res.json();
      })
      .then(function (data) {
        const raw =
          data &&
          data.routes &&
          data.routes[0] &&
          data.routes[0].geometry &&
          data.routes[0].geometry.coordinates;
        if (!Array.isArray(raw) || raw.length < 2) return null;
        const coords = raw.map(function (pt) { return [pt[1], pt[0]]; });
        routeCache.set(key, coords);
        return coords;
      })
      .catch(function () {
        return null;
      })
      .finally(function () {
        if (timer) clearTimeout(timer);
      });
  }

  function attachBaseLayer(map) {
    if (!map || !window.L) return;

    injectControlStyles();
    addCampusUnderlay(map);

    let savedIdx = 0;
    try {
      const raw = parseInt(sessionStorage.getItem(PROVIDER_KEY), 10);
      if (!isNaN(raw) && raw >= 0 && raw < TILE_PROVIDERS.length) {
        savedIdx = raw;
      }
    } catch (e) {}

    let currentMode = "street";
    try {
      const savedMode = localStorage.getItem(MODE_KEY);
      if (savedMode === "street" || savedMode === "satellite") {
        currentMode = savedMode;
      }
    } catch (e) {}

    let activeLayer = null;
    let satelliteLayers = [];
    let watchdog = null;
    let recoveryTimer = null;
    let exhausted = false;
    let tileLoadedCount = 0;
    let unloaded = false;
    let streetBtn = null;
    let satBtn = null;

    function clearStreetLayer() {
      clearTimeout(watchdog);
      clearTimeout(recoveryTimer);
      if (activeLayer) {
        map.removeLayer(activeLayer);
        activeLayer = null;
      }
    }

    function clearSatelliteLayers() {
      satelliteLayers.forEach(function (layer) {
        if (map.hasLayer(layer)) map.removeLayer(layer);
      });
      satelliteLayers = [];
    }

    function syncModeButtons() {
      const isEn = (document.documentElement.lang || "vi").toLowerCase().startsWith("en");
      if (streetBtn) {
        streetBtn.textContent = isEn ? "Map" : "Bản đồ";
        streetBtn.classList.toggle("is-active", currentMode === "street");
        streetBtn.setAttribute("aria-pressed", String(currentMode === "street"));
      }
      if (satBtn) {
        satBtn.textContent = isEn ? "Satellite" : "Vệ tinh";
        satBtn.classList.toggle("is-active", currentMode === "satellite");
        satBtn.setAttribute("aria-pressed", String(currentMode === "satellite"));
      }
    }

    function tryProvider(startIdx, attemptCount) {
      if (unloaded || currentMode !== "street") return;

      clearTimeout(watchdog);
      clearTimeout(recoveryTimer);

      if (attemptCount >= TILE_PROVIDERS.length) {
        if (activeLayer) {
          map.removeLayer(activeLayer);
          activeLayer = null;
        }
        exhausted = true;
        if (navigator.onLine !== false) {
          recoveryTimer = setTimeout(function () {
            if (!unloaded && exhausted && currentMode === "street") tryProvider(0, 0);
          }, 20000);
        }
        return;
      }

      exhausted = false;
      const idx = (startIdx + attemptCount) % TILE_PROVIDERS.length;
      const provider = TILE_PROVIDERS[idx];

      if (activeLayer) {
        map.removeLayer(activeLayer);
      }

      const layer = L.tileLayer(
        provider.url,
        Object.assign({}, provider.options, {
          keepBuffer: 4,
          updateWhenIdle: false,
          updateWhenZooming: false,
        })
      );
      activeLayer = layer;

      let loaded = 0;
      let errors = 0;
      let switched = false;

      function failover() {
        if (unloaded || switched || activeLayer !== layer || currentMode !== "street") return;
        switched = true;
        clearTimeout(watchdog);
        tryProvider(startIdx, attemptCount + 1);
      }

      layer.on("tileload", function () {
        loaded += 1;
        tileLoadedCount = loaded;
        clearTimeout(watchdog);
        try {
          sessionStorage.setItem(PROVIDER_KEY, String(idx));
        } catch (e) {}
      });

      layer.on("tileerror", function (ev) {
        if (unloaded || switched || activeLayer !== layer || currentMode !== "street") return;
        const img = ev && ev.tile;
        if (loaded > 0 && img && img.src) {
          const tries = Number(img.dataset.ehubRetry || 0);
          if (tries < 2) {
            img.dataset.ehubRetry = String(tries + 1);
            const delay = tries === 0 ? 600 : 1800;
            const cleanSrc = img.src.replace(/([?&])ehub_r=\d+/g, "").replace(/[?&]$/, "");
            setTimeout(function () {
              if (!unloaded && activeLayer === layer && currentMode === "street") {
                img.src = cleanSrc + (cleanSrc.indexOf("?") >= 0 ? "&" : "?") + "ehub_r=" + (tries + 1);
              }
            }, delay);
          } else {
            img.style.opacity = "0";
          }
          return;
        }
        errors += 1;
        if (errors >= 2) failover();
      });

      watchdog = setTimeout(function () {
        if (!unloaded && activeLayer === layer && loaded === 0 && currentMode === "street") failover();
      }, 5500);

      layer.addTo(map);
    }

    function applyMode(nextMode) {
      if (unloaded) return;
      currentMode = nextMode === "satellite" ? "satellite" : "street";
      try {
        localStorage.setItem(MODE_KEY, currentMode);
      } catch (e) {}

      if (currentMode === "satellite") {
        clearStreetLayer();
        clearSatelliteLayers();
        SATELLITE_LAYERS.forEach(function (spec) {
          const layer = L.tileLayer(
            spec.url,
            Object.assign({}, spec.options, {
              keepBuffer: 4,
              updateWhenIdle: false,
              updateWhenZooming: false,
            })
          ).addTo(map);
          satelliteLayers.push(layer);
        });
      } else {
        clearSatelliteLayers();
        tryProvider(savedIdx, 0);
      }
      syncModeButtons();
    }

    const ModeControl = L.Control.extend({
      options: { position: "bottomright" },
      onAdd: function () {
        const container = L.DomUtil.create("div", "ehub-map-mode-ctrl");
        container.setAttribute("role", "group");
        container.setAttribute("aria-label", "Map layer switcher");

        streetBtn = L.DomUtil.create("button", "ehub-map-mode-btn", container);
        streetBtn.type = "button";
        streetBtn.addEventListener("click", function () {
          if (currentMode !== "street") applyMode("street");
        });

        satBtn = L.DomUtil.create("button", "ehub-map-mode-btn", container);
        satBtn.type = "button";
        satBtn.addEventListener("click", function () {
          if (currentMode !== "satellite") applyMode("satellite");
        });

        L.DomEvent.disableClickPropagation(container);
        L.DomEvent.disableScrollPropagation(container);
        syncModeButtons();
        return container;
      },
    });
    const modeControl = new ModeControl();
    modeControl.addTo(map);

    applyMode(currentMode);

    function refreshSize() {
      if (unloaded || !map || !map._container) return;
      try {
        map.invalidateSize({ animate: false });
      } catch (e) {}
    }

    function onViewChange() {
      refreshSize();
      if (typeof requestAnimationFrame === "function") requestAnimationFrame(refreshSize);
      setTimeout(refreshSize, 200);
    }

    function onOnline() {
      if (!unloaded && currentMode === "street" && (exhausted || tileLoadedCount === 0)) {
        tryProvider(0, 0);
      }
    }

    let resizeObserver = null;
    if (typeof ResizeObserver !== "undefined" && map.getContainer()) {
      resizeObserver = new ResizeObserver(refreshSize);
      resizeObserver.observe(map.getContainer());
    }

    window.addEventListener("ehub:viewchange", onViewChange);
    window.addEventListener("resize", refreshSize);
    window.addEventListener("load", refreshSize);
    window.addEventListener("online", onOnline);
    document.addEventListener("ehub:langchange", syncModeButtons);

    map.on("unload", function () {
      unloaded = true;
      clearStreetLayer();
      clearSatelliteLayers();
      try {
        map.removeControl(modeControl);
      } catch (e) {}
      if (resizeObserver) resizeObserver.disconnect();
      window.removeEventListener("ehub:viewchange", onViewChange);
      window.removeEventListener("resize", refreshSize);
      window.removeEventListener("load", refreshSize);
      window.removeEventListener("online", onOnline);
      document.removeEventListener("ehub:langchange", syncModeButtons);
    });
  }

  window.EHubMap = {
    TILE_PROVIDERS: TILE_PROVIDERS,
    SATELLITE_LAYERS: SATELLITE_LAYERS,
    onReady: onReady,
    addCampusUnderlay: addCampusUnderlay,
    attachBaseLayer: attachBaseLayer,
    fetchStreetRoute: fetchStreetRoute,
    _notifyReady: _notifyReady,
    _loadFallbackLeaflet: _loadFallbackLeaflet,
  };
})();

