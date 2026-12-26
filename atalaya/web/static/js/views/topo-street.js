import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { prepareMapLocation } from "../location.js";

// Only the visible area requests tiles. The offline diagram never depends on Leaflet or the tile server.
export function StreetMap({ stops, select, selected }) {
  const host = useRef(null);
  const scene = useRef(null);
  const [unavailable, setUnavailable] = useState(false);
  const [tracking, track] = useState(false);
  const [status, say] = useState("");
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let disposed = false;
    import("../../vendor/leaflet/leaflet.js").then(() => {
      if (disposed) return;
      const L = window.L;
      const map = L.map(host.current, { attributionControl: false, zoomControl: false, scrollWheelZoom: false });
      const overview = () => map.fitBounds(stops.map(stop => stop.point), { padding: [40, 52], maxZoom: 16, animate: false });
      overview();
      const position = map.createPane("phone");
      position.style.zIndex = "630";
      position.style.pointerEvents = "none";
      L.control.zoom({ position: "topleft" }).addTo(map);
      L.control.attribution({ prefix: false }).addTo(map);
      const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19, referrerPolicy: "origin",
        attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',
      }).addTo(map);
      tiles.on("tileerror", () => setUnavailable(true));
      tiles.on("load", () => setUnavailable(!host.current?.querySelector(".leaflet-tile-loaded")));
      L.polyline(stops.slice(1).map(stop => stop.point), { color: "#1252bd", weight: 5, opacity: .8 }).addTo(map);
      const markers = stops.map((stop, i) => {
        const marker = L.marker(stop.point, {
          icon: L.divIcon({ className: "topo-pin", html: i ? "T" : "P", iconSize: [30, 30] }),
          title: stop.name, riseOnHover: true,
        }).addTo(map);
        marker.getElement().setAttribute("aria-label", stop.name);
        marker.bindTooltip(i ? stop.name : "Parking", {
          permanent: true, direction: i === 1 || i === 3 ? "bottom" : "top",
          offset: [i === 1 ? 14 : i === 2 ? -32 : 0, i === 1 || i === 3 ? 15 : -15],
        });
        marker.on("click", () => select(i));
        return marker;
      });
      const resize = new ResizeObserver(() => map.invalidateSize());
      resize.observe(host.current);
      scene.current = { map, markers, overview, resize };
      setReady(true);
    }).catch(() => { if (!disposed) setUnavailable(true); });
    return () => {
      disposed = true;
      scene.current?.resize.disconnect();
      scene.current?.map.remove();
      scene.current = null;
    };
  }, [stops]);

  useEffect(() => {
    scene.current?.markers.forEach((marker, i) => {
      marker.getElement().classList.toggle("chosen", i === selected);
      marker.setZIndexOffset(i === selected ? 1000 : 0);
    });
  }, [ready, selected]);

  useEffect(() => {
    if (!tracking || !ready) return;
    const { map } = scene.current;
    const L = window.L;
    let watch, dot, radius, follow = true;
    const pause = () => { follow = false; };
    const stop = () => {
      if (watch != null) navigator.geolocation.clearWatch(watch);
      watch = null;
    };
    const resume = () => {
      stop();
      if (document.hidden) return;
      say("Buscando señal…");
      watch = navigator.geolocation.watchPosition(({ coords }) => {
        if (watch == null) return;
        const point = [coords.latitude, coords.longitude];
        radius ??= L.circle(point, { interactive: false, color: "#0074ff", weight: 1, fillOpacity: .12 }).addTo(map);
        radius.setLatLng(point).setRadius(coords.accuracy);
        dot ??= L.circleMarker(point, { pane: "phone", interactive: false, radius: 8, color: "white", weight: 3, fillColor: "#0074ff", fillOpacity: 1 }).addTo(map);
        dot.setLatLng(point);
        if (follow) map.setView(point, Math.max(map.getZoom(), 16), { animate: false });
        say("Tu posición · ±" + Math.round(coords.accuracy) + " m");
      }, error => {
        if (watch == null) return;
        if (error.code === 1) {
          say("Permite la ubicación en el navegador para verte en el mapa.");
          track(false);
        } else say("Sin señal GPS. Buscando de nuevo…");
      }, { enableHighAccuracy: true, maximumAge: 10000, timeout: 15000 });
    };
    scene.current.center = () => {
      follow = true;
      if (dot) map.setView(dot.getLatLng(), 16);
    };
    map.on("dragstart", pause);
    document.addEventListener("visibilitychange", resume);
    resume();
    return () => {
      stop();
      document.removeEventListener("visibilitychange", resume);
      map.off("dragstart", pause);
      dot?.remove();
      radius?.remove();
    };
  }, [tracking, ready]);

  function locate() {
    if (tracking) {
      track(false);
      say("");
      scene.current.overview();
    } else if (!window.isSecureContext || !navigator.geolocation) {
      say("Abre Atalaya por HTTPS para usar la ubicación.");
    } else {
      prepareMapLocation();
      track(true);
    }
  }

  return html`<div class="topo-street" ref=${host} aria-label="Callejero de Donostia"></div>
    <div class="topo-location">
      <button class="btn small" disabled=${!ready} onClick=${locate}>${tracking ? "Parar GPS" : "Mi ubicación"}</button>
      ${tracking && html`<button class="btn small" onClick=${() => scene.current.center()}>Centrar</button>`}
      <small role="status">${status || "Tramo orientativo"}</small>
      ${unavailable && html`<small>Falta cartografía. Usa «Plano» sin conexión.</small>`}
    </div>`;
}
