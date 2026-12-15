"use client"

import { createContext, useContext, useEffect, useState } from "react"
import { api, type Overview } from "@/lib/api"
import { useAsOf } from "@/lib/as-of"

type Ctx = { data: Overview | null; error: string | null; loading: boolean; reload: () => void }
const Shared = createContext<Ctx | null>(null)

/**
 * What the pages show for the chosen time, read once for the whole frame: the title bar's ticker,
 * the status bar and the page all use the same answer. Reloads when the time changes (after a
 * short pause for typing).
 */
export function OverviewProvider({ children }: { children: React.ReactNode }) {
  const { asOf } = useAsOf()
  const [data, setData] = useState<Overview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [version, setVersion] = useState(0)

  useEffect(() => {
    if (!asOf) return
    let current = true
    const timer = setTimeout(() => {
      setLoading(true)
      api
        .overview(asOf)
        .then((d) => current && (setData(d), setError(null)))
        .catch((e: Error) => current && setError(e.message))
        .finally(() => current && setLoading(false))
    }, 350)
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [asOf, version])

  return <Shared.Provider value={{ data, error, loading, reload: () => setVersion((v) => v + 1) }}>{children}</Shared.Provider>
}

export function useOverview(): Ctx {
  const ctx = useContext(Shared)
  if (!ctx) throw new Error("OverviewProvider is missing")
  return ctx
}
