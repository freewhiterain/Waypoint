import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import { MapContainer, Marker, Polyline, Popup, TileLayer, Tooltip, useMap } from "react-leaflet";
import type { TravelPlanDraft } from "@/api/types";
import { api, type MapRouteResult, type MapTileConfig } from "@/api/client";
import { amapNavUrl } from "@/lib/export";
import { DAY_COLORS, dayRoutes, deoverlapMarkers, missingStops, pointForTitle, pointIndex, type Point } from "@/lib/places";

type FocusStopTarget = { day: number; name: string } | null;

function icon(label: string, color: string, hotel = false) {
  return L.divIcon({
    className: "",
    html: `<div class="wp-marker" style="background:${color}">${hotel ? "🏨" : label}</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  });
}

function FitBounds({ points }: { points: Point[] }) {
  const map = useMap();
  useEffect(() => {
    if (!points.length) return;
    const bounds = L.latLngBounds(points.map((p) => [p.lat, p.lng] as [number, number]));
    map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 });
  }, [map, points]);
  return null;
}

function FocusStop({ plan, target }: { plan: TravelPlanDraft; target: FocusStopTarget }) {
  const map = useMap();
  useEffect(() => {
    if (!target) return;
    const route = dayRoutes(plan).find((item) => item.day === target.day);
    if (!route) return;
    const match = pointForTitle(pointIndex(plan), target.name);
    const point = route.points.find((candidate) => candidate.name === match?.name);
    if (point) map.flyTo([point.lat, point.lng], 16, { duration: 0.5 });
  }, [map, plan, target]);
  return null;
}

function MapResizer({
  focusDay,
  containerRef,
}: {
  focusDay: number | null;
  containerRef: { current: HTMLDivElement | null };
}) {
  const map = useMap();
  useEffect(() => {
    let frame = 0;
    const invalidate = () => {
      if (frame) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => map.invalidateSize({ pan: false }));
    };

    invalidate();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(invalidate);
    if (containerRef.current) observer?.observe(containerRef.current);
    return () => {
      observer?.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, [containerRef, focusDay, map]);
  return null;
}

async function fetchDayRoute(points: Point[]): Promise<MapRouteResult> {
  if (points.length < 2) {
    return { polyline: points.map((point) => [point.lat, point.lng]), source: "straight" };
  }
  const chunks: Point[][] = [];
  for (let index = 0; index < points.length - 1; index += 14) chunks.push(points.slice(index, index + 15));

  const polyline: [number, number][] = [];
  let source: MapRouteResult["source"] = "amap";
  for (const chunk of chunks) {
    let result: MapRouteResult;
    try {
      result = await api.mapRoute(chunk.map(({ lat, lng }) => ({ lat, lng })));
    } catch {
      result = { polyline: chunk.map((point) => [point.lat, point.lng]), source: "straight" };
    }
    if (result.source !== "amap") source = "straight";
    polyline.push(...(polyline.length ? result.polyline.slice(1) : result.polyline));
  }
  return { polyline, source };
}

export function PlanMap({
  plan,
  focusDay,
  focusStop = null,
}: {
  plan: TravelPlanDraft;
  focusDay: number | null;
  focusStop?: FocusStopTarget;
}) {
  const [tiles, setTiles] = useState<MapTileConfig | null>();
  const [tileAttempt, setTileAttempt] = useState(0);
  const [routeGeometry, setRouteGeometry] = useState<Record<number, MapRouteResult>>({});
  const mapContainerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let active = true;
    setTiles(undefined);
    api.mapTiles().then(
      (config) => { if (active) setTiles(config); },
      () => { if (active) setTiles(null); },
    );
    return () => { active = false; };
  }, [tileAttempt]);
  const routes = useMemo(() => dayRoutes(plan), [plan]);
  const visible = useMemo(() => (focusDay ? routes.filter((route) => route.day === focusDay) : routes), [routes, focusDay]);
  const allPoints = useMemo(() => visible.flatMap((route) => route.points), [visible]);
  const hotel = routes[0]?.hotel;
  const markerPoints = useMemo(() => {
    const points = hotel ? [hotel] : [];
    for (const route of visible) points.push(...(route.hotel ? route.points.slice(1) : route.points));
    return deoverlapMarkers(points);
  }, [hotel, visible]);
  const missing = useMemo(() => missingStops(plan), [plan]);
  const missingLabel = missing.length > 5
    ? missing.slice(0, 5).join("、") + "等" + missing.length + "处"
    : missing.join("、");

  useEffect(() => {
    let active = true;
    const fallback = Object.fromEntries(visible.map((route) => [route.day, {
      polyline: route.points.map((point) => [point.lat, point.lng] as [number, number]),
      source: "straight" as const,
    }]));
    setRouteGeometry(fallback);
    Promise.all(visible.map(async (route) => [route.day, await fetchDayRoute(route.points)] as const)).then((results) => {
      if (active) setRouteGeometry(Object.fromEntries(results));
    });
    return () => { active = false; };
  }, [visible]);

  if (!routes.some((route) => route.points.length)) {
    return (
      <div className="flex h-full items-center justify-center rounded-2xl bg-ink-50 p-8 text-center text-sm text-ink-400 dark:bg-ink-800">
        这个城市的地点还没有坐标数据，暂时无法在地图上展示。
      </div>
    );
  }

  if (tiles === undefined || tiles === null) {
    return (
      <div className="flex h-full items-center justify-center rounded-2xl bg-ink-50 p-6 text-center dark:bg-ink-800" role={tiles === null ? "alert" : "status"}>
        <div className="space-y-3">
          <p className="text-sm text-ink-500 dark:text-ink-300">
            {tiles === null ? "无法读取底图配置，请检查连接后重试。" : "正在加载地图…"}
          </p>
          {tiles === null && <button className="btn-ghost" onClick={() => setTileAttempt((attempt) => attempt + 1)}>重试</button>}
        </div>
      </div>
    );
  }

  let markerIndex = hotel ? 1 : 0;
  return (
    <div ref={mapContainerRef} className="relative h-full w-full">
      <MapContainer className="h-full w-full" center={[allPoints[0]?.lat || 30.6, allPoints[0]?.lng || 104.06]} zoom={12} scrollWheelZoom>
        <TileLayer {...tiles} keepBuffer={4} />
        <MapResizer focusDay={focusDay} containerRef={mapContainerRef} />
        <FitBounds points={allPoints} />
        <FocusStop plan={plan} target={focusStop} />
        {hotel && (
          <Marker position={[markerPoints[0].lat, markerPoints[0].lng]} icon={icon("", "#141b2e", true)}>
            <Tooltip direction="top" offset={[0, -12]}>住宿 · {hotel.name}</Tooltip>
            <Popup>
              <div className="space-y-1">
                <strong>{hotel.name}</strong>
                <p>每日住宿 · 第 1 天起</p>
                <a href={amapNavUrl(hotel.name, plan.requirement.destination, hotel)} target="_blank" rel="noopener noreferrer">高德导航</a>
              </div>
            </Popup>
          </Marker>
        )}
        {visible.map((route) => {
          const color = DAY_COLORS[(route.day - 1) % DAY_COLORS.length];
          const stops = route.hotel ? route.points.slice(1) : route.points;
          const geometry = routeGeometry[route.day] || {
            polyline: route.points.map((point) => [point.lat, point.lng] as [number, number]),
            source: "straight" as const,
          };
          return (
            <Fragment key={route.day}>
              {geometry.polyline.length > 1 && (
                <Polyline
                  positions={geometry.polyline}
                  pathOptions={{ color, weight: 4, opacity: 0.85, ...(geometry.source === "straight" ? { dashArray: "8 8" } : {}) }}
                />
              )}
              {stops.map((point, index) => {
                const marker = markerPoints[markerIndex++];
                return (
                  <Marker key={route.day + "-" + point.name} position={[marker.lat, marker.lng]} icon={icon(String(index + 1), color)}>
                    <Tooltip direction="top" offset={[0, -12]}>第{route.day}天 · {point.name}</Tooltip>
                    <Popup>
                      <div className="space-y-1">
                        <strong>{point.name}</strong>
                        <p>第 {route.day} 天</p>
                        <a href={amapNavUrl(point.name, plan.requirement.destination, point)} target="_blank" rel="noopener noreferrer">高德导航</a>
                      </div>
                    </Popup>
                  </Marker>
                );
              })}
            </Fragment>
          );
        })}
      </MapContainer>
      {missing.length > 0 && allPoints.length > 0 && (
        <div role="status" className="absolute left-3 right-3 top-3 z-[1000] rounded-xl border border-amber-200 bg-amber-50/95 px-3 py-2 text-sm text-amber-800 shadow-sm dark:border-amber-800 dark:bg-amber-950/95 dark:text-amber-200">
          部分地点暂无坐标，未在地图标出：{missingLabel}
        </div>
      )}
    </div>
  );
}
