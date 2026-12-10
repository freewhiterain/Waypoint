import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import { MapContainer, Marker, Polyline, Popup, TileLayer, Tooltip, useMap } from "react-leaflet";
import { ChevronDown, Loader2, MapPin, Plus, Search } from "lucide-react";
import type { Period, TravelPlanDraft } from "@/api/types";
import { api, type MapNearbyPlace, type MapRouteResult, type MapTileConfig } from "@/api/client";
import { amapNavUrl } from "@/lib/export";
import { DAY_COLORS, dayRoutes, deoverlapMarkers, missingStops, pointForTitle, pointIndex, type Point } from "@/lib/places";
import { useChat } from "@/store/chat";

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
  readOnly = false,
  conversationId,
}: {
  plan: TravelPlanDraft;
  focusDay: number | null;
  focusStop?: FocusStopTarget;
  readOnly?: boolean;
  conversationId?: string | null;
}) {
  const { currentId, updateActivePlan, notify } = useChat();
  const [tiles, setTiles] = useState<MapTileConfig | null>();
  const [tileAttempt, setTileAttempt] = useState(0);
  const [routeGeometry, setRouteGeometry] = useState<Record<number, MapRouteResult>>({});
  const [nearbyOpen, setNearbyOpen] = useState(false);
  const [nearbyKeyword, setNearbyKeyword] = useState("餐厅");
  const [nearbyPeriod, setNearbyPeriod] = useState<Period>("lunch");
  const [anchorKey, setAnchorKey] = useState("");
  const [targetDay, setTargetDay] = useState(1);
  const [nearbyPlaces, setNearbyPlaces] = useState<MapNearbyPlace[]>([]);
  const [nearbyLoading, setNearbyLoading] = useState(false);
  const [nearbyError, setNearbyError] = useState("");
  const [addingPlace, setAddingPlace] = useState("");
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
  const anchors = useMemo(() => {
    const points: (Point & { id: string; day: number; label: string })[] = [];
    const hotelPoint = routes[0]?.hotel;
    if (hotelPoint) points.push({ ...hotelPoint, id: `hotel|${hotelPoint.name}`, day: plan.itinerary[0]?.day || 1, label: `住宿 · ${hotelPoint.name}` });
    const index = pointIndex(plan);
    for (const day of plan.itinerary) {
      for (const slot of day.slots) {
        const point = pointForTitle(index, slot.title);
        if (!point) continue;
        const id = `${day.day}|${slot.title}`;
        if (!points.some((candidate) => candidate.id === id)) {
          points.push({ ...point, id, day: day.day, label: `第${day.day}天 · ${slot.title}` });
        }
      }
    }
    return points;
  }, [plan, routes]);
  const activeAnchorKey = anchors.some((anchor) => anchor.id === anchorKey) ? anchorKey : anchors[0]?.id || "";
  const activeAnchor = anchors.find((anchor) => anchor.id === activeAnchorKey);
  const activeTargetDay = plan.itinerary.find((day) => day.day === targetDay)?.day || plan.itinerary[0]?.day || 1;
  const previewPoints = useMemo(() => nearbyPlaces.map((place) => ({ name: place.name, lat: place.lat, lng: place.lng, category: place.category })), [nearbyPlaces]);
  const markerPoints = useMemo(() => {
    const points = hotel ? [hotel] : [];
    for (const route of visible) points.push(...(route.hotel ? route.points.slice(1) : route.points));
    return deoverlapMarkers(points);
  }, [hotel, visible]);
  const missing = useMemo(() => missingStops(plan), [plan]);
  const missingLabel = missing.length > 5
    ? missing.slice(0, 5).join("、") + "等" + missing.length + "处"
    : missing.join("、");

  const searchNearby = async () => {
    if (!activeAnchor) return;
    setNearbyLoading(true);
    setNearbyError("");
    try {
      const places = await api.mapNearby(activeAnchor.lat, activeAnchor.lng, nearbyKeyword, plan.requirement.destination, 1000);
      setNearbyPlaces(places);
      if (!places.length) setNearbyError("附近 1 公里没有匹配地点，可以换个关键词试试。");
    } catch (error) {
      setNearbyError((error as Error).message || "周边搜索失败");
    } finally {
      setNearbyLoading(false);
    }
  };

  const addNearbyStop = async (place: MapNearbyPlace) => {
    const foodPlace = /餐|美食|restaurant|food|cafe/i.test(`${place.category} ${nearbyKeyword}`);
    setAddingPlace(place.name);
    try {
      const updated = await api.mutatePlan(plan, "add_custom_stop", {
        day: activeTargetDay,
        period: nearbyPeriod,
        name: place.name,
        description: place.category,
        address: place.address,
        latitude: place.lat,
        longitude: place.lng,
        worker: foodPlace ? "food" : "attractions",
        category: place.category,
      }, conversationId || currentId || undefined);
      updateActivePlan(updated);
      setNearbyPlaces((items) => items.filter((item) => item.name !== place.name));
      notify(`已加入第${activeTargetDay}天：${place.name}`);
    } catch (error) {
      notify((error as Error).message || "添加地点失败", true);
    } finally {
      setAddingPlace("");
    }
  };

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
    <div ref={mapContainerRef} className="flex h-full min-h-0 w-full flex-col gap-2">
      {!readOnly && (
        <section className="shrink-0 rounded-xl border border-ink-100 bg-white p-2.5 dark:border-ink-700 dark:bg-ink-900">
          <button className="flex w-full items-center justify-between gap-2 text-left text-sm font-medium" aria-expanded={nearbyOpen} onClick={() => setNearbyOpen((open) => !open)}>
            <span className="flex items-center gap-2"><MapPin className="h-4 w-4 text-sun-500" />周边探索 / 加点</span>
            <ChevronDown className={`h-4 w-4 transition-transform ${nearbyOpen ? "rotate-180" : ""}`} />
          </button>
          {nearbyOpen && (
            <div className="mt-2 space-y-2">
              <div className="grid gap-2 sm:grid-cols-2">
                <label className="sr-only" htmlFor="nearby-anchor">搜索中心</label>
                <select id="nearby-anchor" className="input py-1.5 text-xs" value={activeAnchorKey} onChange={(event) => setAnchorKey(event.target.value)} disabled={!anchors.length}>
                  {anchors.length ? anchors.map((anchor) => <option key={anchor.id} value={anchor.id}>{anchor.label}</option>) : <option value="">行程地点暂无坐标</option>}
                </select>
                <div className="flex gap-2">
                  <select aria-label="周边地点类型" className="input min-w-0 flex-1 py-1.5 text-xs" value={nearbyKeyword} onChange={(event) => {
                    setNearbyKeyword(event.target.value);
                    setNearbyPeriod(event.target.value === "餐厅" ? "lunch" : "afternoon");
                  }}>
                    <option value="餐厅">餐厅</option><option value="地铁站">地铁站</option><option value="景点">景点</option>
                  </select>
                  <button className="btn-ghost h-9 shrink-0 gap-1 px-2 text-xs" disabled={!activeAnchor || nearbyLoading} onClick={() => void searchNearby()}>
                    {nearbyLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}搜索 1km
                  </button>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="text-xs text-ink-400" htmlFor="nearby-day">加入</label>
                <select id="nearby-day" className="input w-auto py-1 text-xs" value={activeTargetDay} onChange={(event) => setTargetDay(Number(event.target.value))}>
                  {plan.itinerary.map((day) => <option key={day.day} value={day.day}>第{day.day}天</option>)}
                </select>
                <select aria-label="新增地点时段" className="input w-auto py-1 text-xs" value={nearbyPeriod} onChange={(event) => setNearbyPeriod(event.target.value as Period)}>
                  <option value="morning">上午</option><option value="lunch">中午</option><option value="afternoon">下午</option>
                  <option value="late_afternoon">傍晚</option><option value="evening">晚上</option><option value="night">夜间</option>
                </select>
              </div>
              {nearbyError && <p className="text-xs text-ink-500 dark:text-ink-300" role="status">{nearbyError}</p>}
              {nearbyPlaces.length > 0 && (
                <ul className="max-h-36 space-y-1 overflow-y-auto">
                  {nearbyPlaces.map((place) => (
                    <li key={`${place.name}-${place.lat}-${place.lng}`} className="flex items-center gap-2 rounded-lg bg-ink-50 px-2.5 py-2 text-xs dark:bg-ink-800">
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-medium">{place.name}<span className="ml-1 font-normal text-ink-400">{place.distance_m < 1000 ? `${place.distance_m}m` : `${(place.distance_m / 1000).toFixed(1)}km`}</span></p>
                        <p className="truncate text-ink-400">{place.address || place.category}</p>
                      </div>
                      <button className="btn-ghost h-7 shrink-0 gap-1 px-2 text-xs" disabled={!!addingPlace} onClick={() => void addNearbyStop(place)}>
                        {addingPlace === place.name ? <Loader2 className="h-3 w-3 animate-spin" /> : <Plus className="h-3 w-3" />}
                        加入第{activeTargetDay}天
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>
      )}
      <div className="relative min-h-[300px] min-w-0 flex-1">
      <MapContainer className="absolute inset-0 h-full w-full" center={[allPoints[0]?.lat || 30.6, allPoints[0]?.lng || 104.06]} zoom={12} scrollWheelZoom>
        <TileLayer {...tiles} keepBuffer={4} />
        <MapResizer focusDay={focusDay} containerRef={mapContainerRef} />
        <FitBounds points={[...allPoints, ...(activeAnchor ? [activeAnchor] : []), ...previewPoints]} />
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
        {nearbyPlaces.map((place) => (
          <Marker key={`nearby-${place.name}-${place.lat}-${place.lng}`} position={[place.lat, place.lng]} icon={icon("+", "#ea580c")}>
            <Tooltip direction="top" offset={[0, -12]}>周边 · {place.name}</Tooltip>
            <Popup>
              <div className="space-y-1">
                <strong>{place.name}</strong>
                <p>{place.address || place.category} · {place.distance_m} 米</p>
                {!readOnly && <button className="rounded bg-orange-600 px-2 py-1 text-white" disabled={!!addingPlace} onClick={() => void addNearbyStop(place)}>+ 加入第{activeTargetDay}天</button>}
              </div>
            </Popup>
          </Marker>
        ))}
      </MapContainer>
      {missing.length > 0 && allPoints.length > 0 && (
        <div role="status" className="absolute left-3 right-3 top-3 z-[1000] rounded-xl border border-amber-200 bg-amber-50/95 px-3 py-2 text-sm text-amber-800 shadow-sm dark:border-amber-800 dark:bg-amber-950/95 dark:text-amber-200">
          部分地点暂无坐标，未在地图标出：{missingLabel}
        </div>
      )}
      </div>
    </div>
  );
}
