"use client"

// The desk: the shift on one screen. Four figures against their targets, the sort line from above,
// the shift minute by minute, and the next trucks. On a wide screen it fills the window without
// scrolling; on a phone the parts stack.
import { DeskKpis } from "@/components/desk/DeskKpis"
import { FloorPlan } from "@/components/desk/FloorPlan"
import { FlowChart } from "@/components/desk/FlowChart"
import { TruckList } from "@/components/desk/TruckList"
import { Loading } from "@/components/Illustrations"
import { useI18n } from "@/lib/i18n"
import { useOverview } from "@/lib/use-overview"
import { cx } from "@/lib/utils"

export default function Desk() {
  const { t } = useI18n()
  const { data, error, loading } = useOverview()

  return (
    <div className={cx("flex flex-col gap-3 p-3 lg:h-full lg:min-h-[600px] lg:px-5 lg:py-4", loading && data && "opacity-70 transition-opacity")}>
      <h1 className="sr-only">{t("nav_desk")}</h1>
      {error && (
        <p role="alert" className="rounded-lg border border-line bg-raise px-3 py-2 text-[13px] text-[var(--red)]">
          {t("failed", { why: error })}
        </p>
      )}

      <DeskKpis data={data} />

      {data ? (
        <>
          <section aria-labelledby="plan-title" className="shrink-0 rounded-xl border border-line bg-raise px-4 py-3">
            <header className="mb-2 flex flex-wrap items-baseline gap-x-2">
              <h2 id="plan-title" className="text-sm font-medium text-ink">
                {t("plan_title")}
              </h2>
            </header>
            <FloorPlan data={data} />
          </section>

          <div className="grid grid-cols-1 gap-3 lg:min-h-0 lg:flex-1 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
            <FlowChart board={data.board} className="h-[320px] lg:h-auto lg:min-h-0" />
            <TruckList trips={data.trips} inbound={data.inbound ?? []} ahead={data.queue_ahead ?? {}} late={data.summary.late_trucks ?? []} board={data.board} asOf={data.as_of} />
          </div>
        </>
      ) : (
        !error && (
          <div className="rounded-xl border border-line bg-raise p-6">
            <Loading label={t("loading")} />
          </div>
        )
      )}
    </div>
  )
}
