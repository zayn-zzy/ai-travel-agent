"use client";

import { useCallback, useMemo, useState } from "react";

import { ItineraryMap } from "./itinerary-map";
import type { GoogleMapsLoader } from "./google-maps";
import type {
  PlanDay,
  PlanItem,
  PlanSource,
  PlanVersion,
  PlanWeather,
} from "./types";

type PlanResultsProps = Readonly<{
  mapLoader?: GoogleMapsLoader | undefined;
  version: PlanVersion;
}>;

const WARNING_MESSAGES: Readonly<Record<string, string>> = {
  budget_at_risk: "费用估算可能接近预算上限，请预留额外余量。",
  opening_hours: "部分地点缺少可靠营业时间，请在出发前向场所确认。",
  opening_hours_unknown: "部分地点缺少可靠营业时间，请在出发前向场所确认。",
  place_details_unavailable: "部分地点详情暂时不可用，请在出发前再次核实。",
  place_search_unavailable: "部分地点检索暂时不可用，当前行程可能缺少备选项。",
  routing_degraded: "部分交通路线只能提供降级估算，请在出发前核对。",
  walking_route_caution: "步行路线可能包含不适宜路段，请结合现场情况判断。",
  weather_outside_supported_window: "出行日期超出天气预报范围，当前仅供行程准备参考。",
  weather_range: "远期日期仅提供气候参考值，请在临近出发时再次确认天气。",
  weather_unavailable: "天气信息暂时不可用，请在临近出发时再次确认。",
};
const UNKNOWN_WARNING_MESSAGE = "部分信息暂时无法核实，请在出发前再次确认。";

export function PlanResults({ mapLoader, version }: PlanResultsProps) {
  const [selectedDayId, setSelectedDayId] = useState(version.days[0]?.id ?? null);
  const selectedDay =
    version.days.find((day) => day.id === selectedDayId) ?? version.days[0] ?? null;
  const selectItem = useCallback((itemId: string) => {
    document.getElementById(`plan-item-${itemId}`)?.focus();
  }, []);

  if (selectedDay === null) {
    return (
      <section className="rounded-3xl border border-white/10 bg-white/5 p-6" role="status">
        <h2 className="text-xl font-semibold">当前版本没有可展示的日程</h2>
        <p className="mt-2 text-sm text-slate-300">规划已完成，但没有生成每日项目。</p>
      </section>
    );
  }

  return (
    <div className="space-y-8">
      {version.summary ? (
        <p className="max-w-4xl text-base leading-7 text-slate-300">{version.summary}</p>
      ) : null}

      <section aria-labelledby="day-selector-title">
        <h2 className="sr-only" id="day-selector-title">选择行程日期</h2>
        <div className="flex gap-2 overflow-x-auto pb-2" role="toolbar" aria-label="选择行程日期">
          {version.days.map((day) => (
            <button
              aria-pressed={day.id === selectedDay.id}
              className={`min-h-11 shrink-0 rounded-full px-5 py-2 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-cyan-200 ${
                day.id === selectedDay.id
                  ? "bg-cyan-300 text-slate-950"
                  : "border border-white/15 bg-white/5 text-slate-200 hover:bg-white/10"
              }`}
              key={day.id}
              onClick={() => setSelectedDayId(day.id)}
              type="button"
            >
              第 {day.ordinal} 天 · {formatLocalDate(day.localDate)}
            </button>
          ))}
        </div>
      </section>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1.05fr)_minmax(22rem,0.95fr)]">
        <DayTimeline day={selectedDay} timezone={version.timezone} />
        <ItineraryMap day={selectedDay} loader={mapLoader} onSelectItem={selectItem} />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <BudgetSummary version={version} />
        <Warnings warnings={version.warnings} />
      </div>
      <Sources sources={version.sources} />
    </div>
  );
}

function DayTimeline({
  day,
  timezone,
}: Readonly<{ day: PlanDay; timezone: string }>) {
  return (
    <section
      aria-labelledby={`day-${day.id}-title`}
      className="rounded-3xl border border-white/10 bg-white/5 p-5 sm:p-7"
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <p className="text-xs font-semibold tracking-[0.16em] text-cyan-300 uppercase">
            第 {day.ordinal} 天 · {formatLocalDate(day.localDate)}
          </p>
          <h2 className="mt-2 text-2xl font-semibold" id={`day-${day.id}-title`}>
            {day.theme ?? "当日行程"}
          </h2>
          {day.notes ? <p className="mt-2 text-sm leading-6 text-slate-300">{day.notes}</p> : null}
          {day.warnings.map((warning) => (
            <p className="mt-2 text-sm leading-6 text-amber-100" key={`${warning.code}:${warning.message}`}>
              {warningMessage(warning.code)}
            </p>
          ))}
        </div>
        {day.weather ? <WeatherSummary weather={day.weather} /> : null}
      </div>

      {day.items.length > 0 ? (
        <ol className="mt-7 space-y-0">
          {day.items.map((item, index) => (
            <TimelineItem
              hasPrevious={index > 0}
              item={item}
              key={item.id}
              showConnector={index < day.items.length - 1}
              timezone={timezone}
            />
          ))}
        </ol>
      ) : (
        <p className="mt-6 rounded-2xl bg-slate-950/50 p-4 text-sm text-slate-300">
          当天暂时没有安排。
        </p>
      )}
      <TransportSegments day={day} />
    </section>
  );
}

function TransportSegments({ day }: Readonly<{ day: PlanDay }>) {
  const segments = day.items.flatMap((destination, index) => {
    const origin = day.items[index - 1];
    return origin === undefined ||
      (destination.transportMode === null && destination.travelMinutes === null)
      ? []
      : [{ destination, origin }];
  });
  if (segments.length === 0) {
    return null;
  }
  return (
    <section aria-labelledby={`transport-${day.id}-title`} className="mt-6 border-t border-white/10 pt-5">
      <h3 className="text-sm font-semibold text-cyan-100" id={`transport-${day.id}-title`}>交通段</h3>
      <ul className="mt-3 flex flex-wrap gap-2 text-xs text-slate-300">
        {segments.map(({ destination, origin }) => (
          <li className="rounded-full bg-cyan-950/70 px-3 py-2" key={`${origin.id}:${destination.id}`}>
            {origin.sequence}→{destination.sequence} · {transportLabel(destination.transportMode).trim()}
            {destination.travelMinutes === null ? "" : ` · 约 ${destination.travelMinutes} 分钟`}
          </li>
        ))}
      </ul>
    </section>
  );
}

function TimelineItem({
  hasPrevious,
  item,
  showConnector,
  timezone,
}: Readonly<{
  hasPrevious: boolean;
  item: PlanItem;
  showConnector: boolean;
  timezone: string;
}>) {
  const transport = transportLabel(item.transportMode);
  return (
    <li
      className="grid scroll-mt-6 grid-cols-[2.75rem_minmax(0,1fr)] gap-3 rounded-2xl focus:outline-none focus:ring-2 focus:ring-cyan-200"
      id={`plan-item-${item.id}`}
      tabIndex={-1}
    >
      <div className="flex flex-col items-center" aria-hidden="true">
        <span className="flex h-10 w-10 items-center justify-center rounded-full bg-cyan-300 font-bold text-slate-950">
          {item.sequence}
        </span>
        {showConnector ? <span className="min-h-10 w-px flex-1 bg-cyan-300/30" /> : null}
      </div>
      <article className="mb-4 rounded-2xl border border-white/10 bg-slate-950/55 p-4">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <p className="text-xs font-semibold text-cyan-200 uppercase">{item.kind}</p>
            <h3 className="mt-1 text-lg font-semibold text-slate-100">{item.name}</h3>
          </div>
          <time className="shrink-0 text-sm font-medium text-slate-300">
            {formatLocalTimeRange(item.startAt, item.endAt, timezone)}
          </time>
        </div>
        {item.notes ? <p className="mt-3 text-sm leading-6 text-slate-300">{item.notes}</p> : null}
        <div className="mt-3 flex flex-wrap gap-2 text-xs text-slate-300">
          {item.durationMinutes !== null ? (
            <span className="rounded-full bg-white/5 px-3 py-1">停留约 {item.durationMinutes} 分钟</span>
          ) : null}
          {hasPrevious && item.travelMinutes !== null ? (
            <span className="rounded-full bg-cyan-950/70 px-3 py-1 text-cyan-100">
              从上一站：{transport}约 {item.travelMinutes} 分钟
            </span>
          ) : null}
        </div>
      </article>
    </li>
  );
}

function WeatherSummary({ weather }: Readonly<{ weather: PlanWeather }>) {
  const title = {
    climate_estimate: "远期气候估计",
    forecast: "天气预报",
    unavailable: "天气暂不可用",
  }[weather.kind];
  return (
    <aside className="max-w-xs rounded-2xl border border-sky-300/20 bg-sky-950/30 p-3 text-sm">
      <p className="font-semibold text-sky-100">{title}</p>
      {weather.condition ? <p className="mt-1 text-sky-50/90">{weather.condition}</p> : null}
      {weather.temperatureMinC !== null || weather.temperatureMaxC !== null ? (
        <p className="mt-1 text-sky-50/80">
          {formatTemperatureRange(weather.temperatureMinC, weather.temperatureMaxC)}
        </p>
      ) : null}
      {weather.precipitationProbability !== null ? (
        <p className="mt-1 text-sky-50/80">
          降水概率 {Math.round(weather.precipitationProbability)}%
        </p>
      ) : null}
      {weather.warning ? <p className="mt-2 text-amber-100">{weather.warning}</p> : null}
    </aside>
  );
}

function BudgetSummary({ version }: Readonly<{ version: PlanVersion }>) {
  const categories = useMemo(() => groupCosts(version), [version]);
  const statusLabel = {
    at_risk: "可能接近预算上限",
    incomplete: "估算不完整",
    over: "预计超出预算",
    unknown: "范围估算（未提供预算上限对比）",
    within: "预计在预算内",
  }[version.budget.status];
  return (
    <section aria-labelledby="budget-title" className="rounded-3xl border border-white/10 bg-white/5 p-5 sm:p-7">
      <p className="text-xs font-semibold tracking-[0.16em] text-emerald-300 uppercase">可重算预算</p>
      <h2 className="mt-2 text-2xl font-semibold" id="budget-title">费用估算</h2>
      <p className="mt-3 text-sm text-slate-300">{statusLabel}</p>
      <p className="mt-3 text-2xl font-semibold text-emerald-200">
        {formatMoneyRange(
          version.budget.totalMinMinor,
          version.budget.totalMaxMinor,
          version.budget.currency,
        )}
      </p>
      {categories.length > 0 ? (
        <dl className="mt-5 divide-y divide-white/10">
          {categories.map((category) => (
            <div className="flex items-center justify-between gap-4 py-3 text-sm" key={category.name}>
              <dt className="text-slate-300">{category.name}</dt>
              <dd className="font-medium text-slate-100">
                {formatMoneyRange(category.minimum, category.maximum, category.currency)}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="mt-5 text-sm text-slate-400">暂无逐项费用。</p>
      )}
      {version.costItems.length > 0 ? (
        <div className="mt-6 border-t border-white/10 pt-5">
          <h3 className="text-sm font-semibold text-emerald-100">逐项费用与计价口径</h3>
          <ul className="mt-3 space-y-3">
            {version.costItems.map((item) => (
              <li className="rounded-2xl bg-slate-950/45 p-3 text-sm" key={item.id}>
                <div className="flex flex-col gap-1 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
                  <span className="font-medium text-slate-100">{item.label}</span>
                  <span className="shrink-0 text-emerald-200">
                    {formatMoneyRange(item.amountMinMinor, item.amountMaxMinor, item.currency)}
                  </span>
                </div>
                <p className="mt-1 text-xs text-slate-400">
                  计价口径：{pricingBasisLabel(item.pricingBasis)} × {item.quantity}
                  {item.confidence === null ? "" : ` · 置信度 ${confidenceLabel(item.confidence)}`}
                </p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

function Warnings({ warnings }: Readonly<{ warnings: PlanVersion["warnings"] }>) {
  return (
    <section aria-labelledby="warnings-title" className="rounded-3xl border border-amber-300/20 bg-amber-950/20 p-5 sm:p-7">
      <p className="text-xs font-semibold tracking-[0.16em] text-amber-300 uppercase">执行前核实</p>
      <h2 className="mt-2 text-2xl font-semibold text-amber-50" id="warnings-title">提示与降级</h2>
      {warnings.length > 0 ? (
        <ul className="mt-5 space-y-3">
          {warnings.map((warning) => (
            <li className="rounded-2xl bg-slate-950/35 p-4 text-sm leading-6 text-amber-50/90" key={`${warning.code}:${warning.message}`}>
              {warningMessage(warning.code)}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-5 text-sm leading-6 text-amber-50/80">当前没有额外警告；营业时间和价格仍应在出发前复核。</p>
      )}
    </section>
  );
}

function Sources({ sources }: Readonly<{ sources: readonly PlanSource[] }>) {
  return (
    <section aria-labelledby="sources-title" className="rounded-3xl border border-white/10 bg-white/5 p-5 sm:p-7">
      <p className="text-xs font-semibold tracking-[0.16em] text-violet-300 uppercase">事实可追溯</p>
      <h2 className="mt-2 text-2xl font-semibold" id="sources-title">来源与署名</h2>
      {sources.length > 0 ? (
        <ul className="mt-5 grid grid-cols-1 gap-3 md:grid-cols-2">
          {sources.map((source) => (
            <li className="rounded-2xl border border-white/10 bg-slate-950/50 p-4" key={source.id}>
              <p className="font-semibold text-slate-100">{source.provider}</p>
              {source.attributions.map((attribution) => (
                <p className="mt-2 text-sm text-slate-300" key={`${source.id}:${attribution.text}`}>
                  {attribution.url ? (
                    <a className="text-cyan-200 underline decoration-cyan-300/40 underline-offset-4" href={attribution.url} rel="noreferrer" target="_blank">
                      {attribution.text}
                    </a>
                  ) : attribution.text}
                </p>
              ))}
              {source.url ? (
                <a className="mt-3 inline-flex min-h-11 items-center text-sm font-semibold text-cyan-200 underline decoration-cyan-300/40 underline-offset-4" href={source.url} rel="noreferrer" target="_blank">
                  查看来源
                </a>
              ) : null}
              {source.retrievedAt ? (
                <p className="mt-2 text-xs text-slate-400">获取于 {formatTimestamp(source.retrievedAt)}</p>
              ) : null}
              {source.expiresAt ? (
                <p className="mt-1 text-xs text-slate-400">有效期至 {formatTimestamp(source.expiresAt)}</p>
              ) : null}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-5 text-sm text-slate-300">当前版本没有可展示的外部来源。</p>
      )}
    </section>
  );
}

function groupCosts(version: PlanVersion) {
  const groups = new Map<string, { currency: string; maximum: number; minimum: number; name: string }>();
  for (const item of version.costItems) {
    const existing = groups.get(item.category);
    groups.set(item.category, {
      currency: item.currency,
      maximum: (existing?.maximum ?? 0) + item.amountMaxMinor,
      minimum: (existing?.minimum ?? 0) + item.amountMinMinor,
      name: item.category,
    });
  }
  return [...groups.values()];
}

function formatMoneyRange(minimum: number, maximum: number, currency: string): string {
  const lower = formatMinorMoney(minimum, currency);
  return minimum === maximum ? lower : `${lower}–${formatMinorMoney(maximum, currency)}`;
}

function formatMinorMoney(amountMinor: number, currency: string): string {
  try {
    const formatter = new Intl.NumberFormat("zh-CN", { currency, style: "currency" });
    const digits = formatter.resolvedOptions().maximumFractionDigits ?? 0;
    return formatter.format(amountMinor / 10 ** digits);
  } catch {
    return `${currency} ${amountMinor.toLocaleString("zh-CN")}（最小货币单位）`;
  }
}

function formatLocalDate(value: string): string {
  const parsed = /^\d{4}-(\d{2})-(\d{2})$/.exec(value);
  return parsed === null ? value : `${Number(parsed[1])} 月 ${Number(parsed[2])} 日`;
}

function formatLocalTimeRange(
  startAt: string | null,
  endAt: string | null,
  timezone: string,
): string {
  const start = localWallTime(startAt, timezone);
  const end = localWallTime(endAt, timezone);
  if (start === null && end === null) {
    return "时间待定";
  }
  return end === null ? (start ?? "时间待定") : `${start ?? "待定"}–${end}`;
}

function localWallTime(value: string | null, timezone: string): string | null {
  if (value === null) {
    return null;
  }
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) {
    return null;
  }
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      hour: "2-digit",
      hourCycle: "h23",
      minute: "2-digit",
      timeZone: timezone,
    }).format(date);
  } catch {
    return null;
  }
}

function formatTimestamp(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function formatTemperatureRange(minimum: number | null, maximum: number | null): string {
  if (minimum !== null && maximum !== null) {
    return `${Math.round(minimum)}–${Math.round(maximum)}°C`;
  }
  return `${Math.round(minimum ?? maximum ?? 0)}°C`;
}

function transportLabel(mode: string | null): string {
  return {
    driving: "驾车",
    transit: "公共交通",
    walking: "步行",
  }[mode ?? ""] ?? (mode ? `${mode} ` : "交通 ");
}

function pricingBasisLabel(value: string | null): string {
  return {
    fixed: "固定费用",
    per_day: "每天",
    per_night: "每晚",
    per_occurrence: "每次",
    per_party: "每组",
    per_person: "每人",
    per_person_night: "每人每晚",
    per_use: "每次",
  }[value ?? ""] ?? "未说明";
}

function confidenceLabel(value: string): string {
  return {
    deterministic: "规则引擎重算",
    estimated: "估算",
    high: "高",
    low: "低",
    medium: "中",
  }[value] ?? "未标注";
}

function warningMessage(code: string): string {
  return WARNING_MESSAGES[code] ?? UNKNOWN_WARNING_MESSAGE;
}
