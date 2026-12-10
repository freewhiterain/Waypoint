import { useEffect, useMemo, useState } from "react";
import L from "leaflet";
import { MapContainer, Marker, Popup, TileLayer } from "react-leaflet";
import { Loader2, MapPin, X } from "lucide-react";
import { api, type FootprintsResult, type MapTileConfig } from "@/api/client";
import { useChat } from "@/store/chat";

function cityIcon(count: number) {
  return L.divIcon({
    className: "",
    html: `<div class="wp-marker" style="background:#e28b35">${count}</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  });
}

export function FootprintModal({ onClose }: { onClose: () => void }) {
  const { notify } = useChat();
  const [data, setData] = useState<FootprintsResult | null>(null);
  const [tiles, setTiles] = useState<MapTileConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const markers = useMemo(() => (data?.cities || []).filter((city) => city.lat != null && city.lng != null), [data]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    Promise.all([api.getFootprints(), api.mapTiles().catch(() => null)]).then(([result, tileConfig]) => {
      if (!active) return;
      setData(result);
      setTiles(tileConfig);
    }).catch((error) => {
      if (active) notify((error as Error).message || "旅行足迹加载失败", true);
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [notify]);

  const tileLayer = tiles
    ? <TileLayer url={tiles.url} attribution={tiles.attribution} subdomains={tiles.subdomains} />
    : <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution="© OpenStreetMap contributors" />;

  return (
    <div className="fixed inset-0 z-[1300] flex items-center justify-center bg-ink-950/50 p-3 sm:p-5" role="dialog" aria-modal="true" aria-labelledby="footprint-title">
      <section className="max-h-[94vh] w-full max-w-5xl overflow-y-auto rounded-2xl bg-white p-4 shadow-float sm:p-6 dark:bg-ink-900">
        <header className="flex items-start justify-between gap-3">
          <div>
            <h2 id="footprint-title" className="text-lg font-semibold">旅行足迹</h2>
            <p className="mt-1 text-xs text-ink-400">已保存行程和旅行记录中的城市。</p>
          </div>
          <button className="btn-ghost h-9 w-9 p-0" onClick={onClose} aria-label="关闭旅行足迹"><X className="h-4 w-4" /></button>
        </header>

        {loading ? <div className="flex h-72 items-center justify-center text-sm text-ink-400"><Loader2 className="mr-2 h-4 w-4 animate-spin" />正在整理你的足迹…</div> : (
          <>
            <div className="mt-4 flex gap-3">
              <div className="rounded-xl bg-sun-50 px-4 py-3 dark:bg-sun-500/10"><p className="text-2xl font-semibold text-sun-700 dark:text-sun-300">{data?.total_trips ?? 0}</p><p className="text-xs text-ink-500">段旅程</p></div>
              <div className="rounded-xl bg-ink-50 px-4 py-3 dark:bg-ink-800"><p className="text-2xl font-semibold">{data?.total_cities ?? 0}</p><p className="text-xs text-ink-500">座城市</p></div>
            </div>
            <div className="mt-4 h-[min(52vh,460px)] min-h-[300px] overflow-hidden rounded-2xl">
              <MapContainer center={[35.8, 104.2]} zoom={4} scrollWheelZoom className="h-full w-full">
                {tileLayer}
                {markers.map((city) => <Marker key={city.name} position={[city.lat!, city.lng!]} icon={cityIcon(city.count)}>
                  <Popup>
                    <div className="min-w-36">
                      <strong>{city.name}</strong><p>到访 {city.count} 次</p>
                      {city.latest_date && <p>最近出发：{city.latest_date}</p>}
                      {city.titles.length > 0 && <ul className="mt-1 list-disc pl-4">{city.titles.slice(0, 4).map((title) => <li key={title}>{title}</li>)}</ul>}
                    </div>
                  </Popup>
                </Marker>)}
              </MapContainer>
            </div>
            {data?.cities.length === 0 ? <p className="mt-4 rounded-xl bg-ink-50 p-4 text-center text-sm text-ink-500 dark:bg-ink-800">保存行程后，这里会显示你的旅行足迹。</p> : (
              <ul className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {data?.cities.map((city) => <li key={city.name} className="flex items-center gap-3 rounded-xl bg-ink-50 px-3 py-2.5 dark:bg-ink-800">
                  <MapPin className="h-4 w-4 shrink-0 text-sun-600" />
                  <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{city.name}</p><p className="truncate text-xs text-ink-400">{city.titles.slice(0, 2).join("、") || "已记录"}</p></div>
                  <span className="shrink-0 text-xs text-ink-500">{city.count} 次</span>
                </li>)}
              </ul>
            )}
          </>
        )}
      </section>
    </div>
  );
}
