"use client"

import { useState } from "react"
import { Button } from "@/components/Button"
import { Section } from "@/components/Section"
import { Notice } from "@/components/Notice"
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRoot, TableRow } from "@/components/Table"
import { hhmm, num } from "@/lib/format"
import { useI18n, type Key } from "@/lib/i18n"
import { useOverview } from "@/lib/use-overview"
import { Loading } from "@/components/Illustrations"
import { InfoTip } from "@/components/InfoTip"
import { FloorMap } from "@/components/FloorMap"

const stages = ["unload", "induct", "manual_sort"] as const

export default function SummaryPage() {
  const { t } = useI18n()
  const { data, error, loading } = useOverview()
  const [copied, setCopied] = useState<string | null>(null)
  const s = data?.summary
  const role = (r: string) => t(`stage_${r}` as Key)

  return (
    <div className="flex flex-col gap-6 px-4 py-6 sm:px-6">
      <Notice message={copied} />
      {error && (
        <p role="alert" className="text-[13px] text-danger">
          {t("failed", { why: error })}
        </p>
      )}
      {!s && !error && (
        <Loading label={t("loading")} />
      )}
      {s && (
        <div id="result" className={loading ? "flex flex-col gap-6 opacity-60 transition" : "flex flex-col gap-6 transition"}>
          <dl id="cards" className="grid grid-cols-2 gap-x-6 gap-y-6 xl:grid-cols-4">
            {[
              [t("k_in"), s.received, t("k_in_note")],
              [t("k_out"), s.dispatched, t("k_out_note")],
              [t("k_backlog"), s.backlog, t("k_backlog_note")],
              [t("k_late"), s.late_trucks.length, t("k_late_note")],
            ].map(([label, value, note]) => (
              <div key={label as string} className="flex flex-col gap-1">
                <div className="flex items-center gap-1.5">
                  <dt className="text-xs text-gray-500 dark:text-gray-400">{label}</dt>
                  <InfoTip text={note as string} />
                </div>
                <dd className="num text-2xl font-medium tracking-tight">{num(value as number)}</dd>
              </div>
            ))}
          </dl>

          <Section title={t("backlog_by_stage")}>
            <FloorMap queues={s.queues} heads={data?.heads ?? {}} bare />
            <p id="answer" className="sr-only">
              {stages.map((r) => (
                <span key={r}>
                  {role(r)} <b className="num">{num(s.queues[r] ?? 0)}</b> {t("parcels")}
                </span>
              ))}
            </p>
          </Section>

          <Section title={t("late_title")}>
            {s.late_trucks.length === 0 ? (
              <p className="text-[13px] text-gray-500 dark:text-gray-400">{t("no_late")}</p>
            ) : (
              <TableRoot>
                <Table>
                  <TableHead>
                    <TableRow>
                      <TableHeaderCell>{t("col_dest")}</TableHeaderCell>
                      <TableHeaderCell>{t("col_planned")}</TableHeaderCell>
                      <TableHeaderCell>{t("col_departed")}</TableHeaderCell>
                      <TableHeaderCell className="text-right">{t("col_late")}</TableHeaderCell>
                      <TableHeaderCell>{t("col_causes")}</TableHeaderCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {s.late_trucks.map((l) => (
                      <TableRow key={l.trip_id}>
                        <TableCell className="font-medium text-gray-900 dark:text-gray-50">{l.destination}</TableCell>
                        <TableCell className="num">{hhmm(l.planned_departure)}</TableCell>
                        <TableCell className="num">{l.departed_at ? hhmm(l.departed_at) : t("not_left")}</TableCell>
                        <TableCell className="num text-right">
                          {num(l.late_minutes)}
                        </TableCell>
                        <TableCell className="whitespace-normal">
                          <ul className="space-y-1">
                            {l.causes.length ? (
                              l.causes.map((c, i) => <li key={i}>{c.text}</li>)
                            ) : (
                              <li className="text-gray-500 dark:text-gray-400">{t("no_cause")}</li>
                            )}
                          </ul>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableRoot>
            )}
          </Section>

          <section className="grid grid-cols-1 gap-x-8 gap-y-6 lg:grid-cols-2">
            <Section title={t("staffing_title")}>
              <p className="text-[13px]">
                {s.staffing_gaps.length ? s.staffing_gaps.join(" · ") : "—"}
              </p>
            </Section>
            <Section title={s.confirmations > 0 ? `${t("moves_title")} · ${t("moves_count", { n: s.confirmations })}` : t("moves_title")}>
              {s.moves.length === 0 ? (
                <p className="text-[13px] text-gray-500 dark:text-gray-400">{t("moves_none")}</p>
              ) : (
                <ul className="space-y-1 text-[13px]">
                  {s.moves.map((m, i) => (
                    <li key={i}>
                      {role(m.from_role)} → {role(m.to_role)} · <span className="num">{t("people", { n: m.people })}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Section>
          </section>

          <Section
            title={t("full_text")}
            actions={
              <Button variant="secondary" onClick={() => navigator.clipboard.writeText(s.text).then(() => setCopied(t("copied")))}>
                {t("copy")}
              </Button>
            }
          >
            <pre className="whitespace-pre-wrap font-sans text-[13px] leading-5 text-gray-600 dark:text-gray-400">{s.text}</pre>
          </Section>

          <p id="source" className="text-xs text-gray-500 dark:text-gray-400">
            {t("sources")}: <span className="font-mono">{s.sources.join(", ")}</span>
          </p>
        </div>
      )}
    </div>
  )
}
