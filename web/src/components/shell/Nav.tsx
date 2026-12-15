"use client"

// The three pages: tabs in the title bar from 1024 px, a list in the menu sheet below that.
// The sheet also carries the controls the status bar has no room for on a phone.
import { ArrowRightLeft, FileText, LayoutDashboard, Moon, Sun } from "lucide-react"
import { useTheme } from "next-themes"
import Link from "next/link"
import { usePathname } from "next/navigation"
import { DrawerClose } from "@/components/Drawer"
import { useAsOf } from "@/lib/as-of"
import { dayMonth } from "@/lib/format"
import { useI18n, type Key } from "@/lib/i18n"
import { cx, focusRing } from "@/lib/utils"

export const navigation: { key: Key; href: string; icon: typeof LayoutDashboard }[] = [
  { key: "nav_desk", href: "/", icon: LayoutDashboard },
  { key: "nav_moves", href: "/moves/", icon: ArrowRightLeft },
  { key: "nav_summary", href: "/summary/", icon: FileText },
]

function useActive() {
  const pathname = usePathname()
  return (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href))
}

/** The pages as tabs beside the logo. */
export function NavTabs() {
  const { t } = useI18n()
  const isActive = useActive()
  return (
    <nav aria-label={t("nav_label")} className="hidden shrink-0 lg:block">
      <ul role="list" className="flex items-center gap-0.5">
        {navigation.map((item) => (
          <li key={item.href}>
            <Link
              href={item.href}
              aria-current={isActive(item.href) ? "page" : undefined}
              className={cx(
                "flex h-8 items-center rounded-md px-2.5 text-[13px] transition-colors",
                isActive(item.href) ? "bg-grid font-medium text-ink" : "text-mute hover:text-ink",
                focusRing,
              )}
            >
              {t(item.key)}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  )
}

/** The pages as a list, for the menu sheet. */
export function NavLinks() {
  const { t } = useI18n()
  const isActive = useActive()
  return (
    <ul role="list" className="flex flex-col gap-0.5">
      {navigation.map((item) => (
        <li key={item.href}>
          <DrawerClose asChild>
            <Link
              href={item.href}
              aria-current={isActive(item.href) ? "page" : undefined}
              className={cx(
                "flex h-9 items-center gap-2 rounded-md px-2 text-[13px] transition-colors",
                isActive(item.href) ? "bg-grid font-medium text-ink" : "text-mute hover:text-ink",
                focusRing,
              )}
            >
              <item.icon className="size-4 shrink-0" aria-hidden="true" />
              {t(item.key)}
            </Link>
          </DrawerClose>
        </li>
      ))}
    </ul>
  )
}

/** "Simulated data" and the days the data covers, or why the database cannot be reached. */
export function DataStatus({ className }: { className?: string }) {
  const { t, lang } = useI18n()
  const { range, dbError } = useAsOf()
  const status = dbError
    ? t("db_down", { why: dbError })
    : range
      ? t("data_range", { from: dayMonth(range.first, lang), to: dayMonth(range.last, lang) })
      : "…"
  return (
    <span role="status" className={cx("inline-flex min-w-0 items-center gap-2", className)}>
      <span className={cx("size-1.5 shrink-0 rounded-full", dbError ? "bg-[var(--red)]" : "bg-[var(--good)]")} aria-hidden="true" />
      <span className="truncate">
        {t("simulated")} · <span className={dbError ? "text-[var(--red)]" : ""}>{status}</span>
      </span>
    </span>
  )
}

export function LangSwitch({ className }: { className?: string }) {
  const { t, lang, setLang } = useI18n()
  return (
    <div className={cx("flex gap-0.5", className)} role="group" aria-label={t("lang")}>
      {(["th", "en"] as const).map((l) => (
        <button
          key={l}
          type="button"
          aria-pressed={lang === l}
          onClick={() => setLang(l)}
          className={cx(
            "h-6 rounded px-1.5 transition-colors",
            lang === l ? "bg-grid font-medium text-ink" : "text-faint hover:text-ink",
            focusRing,
          )}
        >
          {l === "th" ? "ไทย" : "EN"}
        </button>
      ))}
    </div>
  )
}

export function ThemeButton({ className }: { className?: string }) {
  const { t } = useI18n()
  const { resolvedTheme, setTheme } = useTheme()
  return (
    <button
      type="button"
      aria-label={t("theme")}
      className={cx("inline-flex h-6 items-center gap-1.5 rounded px-1.5 text-faint transition-colors hover:bg-grid hover:text-ink", focusRing, className)}
      onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
    >
      <Sun className="hidden size-3.5 dark:block" aria-hidden="true" />
      <Moon className="size-3.5 dark:hidden" aria-hidden="true" />
      <span>{t("theme_short")}</span>
    </button>
  )
}
