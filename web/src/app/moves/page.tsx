"use client"

import { useState } from "react"
import { Approval } from "@/components/Approval"
import { Button } from "@/components/Button"
import { Section } from "@/components/Section"
import { Notice } from "@/components/Notice"
import { Outbox } from "@/components/Outbox"
import { api, type Moves } from "@/lib/api"
import { useAsOf } from "@/lib/as-of"
import { num } from "@/lib/format"
import { useI18n, type Key } from "@/lib/i18n"
import { useOverview } from "@/lib/use-overview"
import { useRequest } from "@/lib/use-request"
import { Loading } from "@/components/Illustrations"
import { MovesDiagram } from "@/components/MovesDiagram"

const stages = ["unload", "induct", "manual_sort", "load"] as const

export default function MovesPage() {
  const { t } = useI18n()
  const { asOf } = useAsOf()
  const { data } = useOverview()
  const req = useRequest<Moves>()
  const m = req.data
  const [notice, setNotice] = useState<string | null>(null)
  const [outboxVersion, setOutboxVersion] = useState(0)
  const queues = m?.queues ?? data?.summary.queues ?? {}
  const heads = m?.heads ?? data?.heads ?? {}
  const moved = (role: string) =>
    (m?.moves ?? []).reduce((n, x) => n + (x.to_role === role ? x.people : 0) - (x.from_role === role ? x.people : 0), 0)

  return (
    <div className="flex flex-col gap-6 px-4 py-6 sm:px-6 [&>*:first-child]:border-t-0 [&>*:first-child]:pt-0">
      <Notice message={notice} />

      <Section title={t("floor_title")}>
        <dl id="cards" className="grid grid-cols-2 gap-x-6 gap-y-6 xl:grid-cols-4">
          {stages.map((role) => (
            <div key={role} className="flex flex-col gap-1">
              <dt className="text-xs text-gray-500 dark:text-gray-400">
                {role === "load" ? t(`stage_${role}` as Key) : t("queue_of", { stage: t(`stage_${role}` as Key) })}
              </dt>
              <dd className="num text-2xl font-medium tracking-tight">
                {role === "load" ? num(heads[role] ?? 0) : num(queues[role] ?? 0)}
              </dd>
              {role !== "load" && (
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  {t("heads_now", { n: num(heads[role] ?? 0) })}
                  {moved(role) !== 0 && <span className="num"> ({moved(role) > 0 ? "+" : ""}{moved(role)})</span>}
                </p>
              )}
            </div>
          ))}
        </dl>
      </Section>

      <section className="grid grid-cols-1 gap-x-8 gap-y-6 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <Section title={t("suggest_moves")} info={t("suggest_hint")}>
          <Button id="plan" disabled={req.loading || !asOf} onClick={() => req.run(() => api.moves(asOf))}>
            {t("suggest_moves")}
          </Button>
          {req.loading && (
            <Loading label={t("loading")} className="mt-4" />
          )}
          {req.error && (
            <p role="alert" className="mt-4 text-[13px] text-danger">
              {t("failed", { why: req.error })}
            </p>
          )}
          {m && (
            <div id="result" className="mt-4 border-t border-gray-200 pt-4 dark:border-gray-800">
              <p id="answer" aria-live="polite" className="whitespace-pre-line text-[13px] leading-5">
                {m.text}
              </p>
              <p id="source" className="mt-2 text-xs text-gray-500 dark:text-gray-400">
                {t("figures_from")} <span className="font-mono">{m.source}</span>
              </p>
              <MovesDiagram moves={m.moves} heads={m.heads} />
              {m.draft && (
                <div className="mt-4">
                  <Approval
                    key={m.thread_id}
                    threadId={m.thread_id}
                    draft={m.draft}
                    onDone={(msg) => {
                      req.clear()
                      setNotice(msg)
                      setOutboxVersion((v) => v + 1)
                    }}
                  />
                </div>
              )}
            </div>
          )}
          </Section>
        </div>
        <Outbox version={outboxVersion} />
      </section>
    </div>
  )
}
