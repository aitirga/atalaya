// Health Auto Export parses options in order. Never put a bearer or profile in a URL.
// https://help.healthyapps.dev/en/health-auto-export/automations/deep-link/
export const applePath = "#/casa/tools/nutrition/salud";
export const streams = {
  metrics: { name: "Atalaya · Métricas", title: "Métricas de salud" },
  workouts: { name: "Atalaya · Entrenamientos", title: "Entrenamientos" },
};

export function exportTemplate(endpoint, feed) {
  let target;
  try {
    target = new URL(endpoint);
  } catch {
    return null;
  }
  if (target.protocol !== "https:" || endpoint !== target.origin + "/api/nutrition/apple") return null;
  if (!Object.hasOwn(streams, feed)) return null;
  const metrics = feed === "metrics";
  const config = {
    url: endpoint,
    name: streams[feed].name,
    enabled: false,
    datatype: metrics ? "healthMetrics" : "workouts",
    format: "json",
    exportversion: "v2",
    period: "none", // Default date range covers yesterday and today.
    ...(metrics
      ? {
          metrics: "Active Energy,Basal Energy Burned,Weight & Body Mass",
          aggregatedata: true,
          interval: "days",
        }
      : { includeroutes: false, includeworkoutmetadata: false }),
    syncquantity: 1,
    syncinterval: "hours",
    notifyonupdate: false,
    notifywhenrun: false,
    batchrequests: false,
  };
  return (
    "com.HealthExport://automation?" +
    Object.entries(config)
      .map(([k, v]) => k + "=" + encodeURIComponent(v).replaceAll("%2C", ","))
      .join("&")
  );
}

export function receiptState(r, now = Date.now()) {
  if (!r) return { color: "open", text: "Pendiente", icon: "info" };
  if (now - Date.parse(r.received) > 48 * 3600000) return { color: "near", text: "Hace más de 48 h", icon: "clock" };
  if (!r.count) return { color: "open", text: "Envío vacío", icon: "info" };
  return { color: "met", text: r.count === 1 ? "1 registro" : r.count + " registros", icon: "check" };
}

export function delivery(receipts = {}, now = Date.now()) {
  const { metrics, workouts, active, resting } = receipts;
  if (!metrics && !workouts)
    return "Aún no ha llegado ningún envío. Pulsa «Ejecutar ahora» en cada configuración del iPhone.";
  if (!metrics) return "Han llegado entrenamientos. Falta probar el envío de métricas.";
  if (!workouts) return "Han llegado métricas. Falta probar el envío de entrenamientos.";
  if ([metrics, workouts].some((r) => receiptState(r, now).color === "near"))
    return "Algún envío lleva más de 48 h sin actualizarse. Comprueba en el iPhone si hay datos más recientes.";
  if (!metrics.count) return "Las métricas llegaron vacías. Comprueba los permisos y el intervalo de fechas.";
  if (!active || !resting)
    return "Se recibieron los dos envíos. Revisa las dos energías en «Seleccionar métricas de salud».";
  if (!workouts.count) return "Los dos envíos han llegado. Si descansaste, es normal que no haya sesiones.";
  return "Han llegado los dos envíos. Comprueba las fechas y deja ambas configuraciones activadas en el iPhone.";
}
